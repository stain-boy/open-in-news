#!/usr/bin/env python3
"""Update an existing systemd-user relay from immutable Git release tags.

Runtime state, credentials, run.sh, service overrides and proxies stay outside
the versioned application. No root access, Docker or new signer build is needed.
"""

import argparse
from contextlib import contextmanager
import fcntl
from http.client import HTTPConnection, HTTPException
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from uuid import uuid4

REPOSITORY = "https://github.com/stain-boy/open-in-news.git"
TAG = re.compile(r"relay-v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z")
SOURCE = "apple-news-relay-kit/apple-news-search-relay"


def run(args, *, cwd=None, timeout=120):
    process = subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout)
    if process.returncode:
        # Subprocess diagnostics can contain credential-bearing remote URLs.
        raise RuntimeError(f"{Path(args[0]).name} failed (exit {process.returncode}); no credentials were printed.")
    return process.stdout


def atomic_json(path, value):
    temporary = path.with_name(path.name + "." + uuid4().hex)
    try:
        with temporary.open("x") as output:
            os.chmod(temporary, 0o600)
            json.dump(value, output, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class Updater:
    def __init__(self, destination, repository=REPOSITORY, port=None, wait=180):
        self.dest = Path(destination).expanduser().resolve()
        self.repo_url = repository
        self.app = self.dest / "apple-news-search-relay"
        self.private = self.dest / ".update"
        self.releases = self.dest / "releases"
        self.repo = self.private / "repository.git"
        self.state_file = self.private / "state.json"
        self.pending = self.private / "pending.json"
        self.wait = wait
        self.port = port or self.installed_port()
        self.advertised = {}

    def installed_port(self):
        path = self.dest / "run.sh"
        if not path.is_file():
            return 8765
        match = re.search(r'^export PORT=["\']?(\d+)["\']?\s*$', path.read_text(), re.M)
        if not match:
            raise RuntimeError("Cannot read the installed port from run.sh; supply --port.")
        return int(match[1])

    @contextmanager
    def locked(self):
        if not (self.dest / "run.sh").is_file() or not self.app.is_dir():
            if not self.pending.is_file():
                raise RuntimeError("No installed relay found. Run install.sh first, or set DEST to its existing directory.")
        self.private.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.releases.mkdir(mode=0o700, exist_ok=True)
        self.private.chmod(0o700)
        self.releases.chmod(0o700)
        with (self.private / "lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Another relay update is running.") from None
            yield

    def service(self, action):
        try:
            run(["systemctl", "--user", action, "applenewsrelay.service"], timeout=30)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            if action != "reset-failed":
                raise

    def preflight(self, check_health=True):
        if not 1 <= self.port <= 65535 or not 1 <= self.wait <= 300:
            raise ValueError("Invalid port or health-check timeout.")
        command = run(["systemctl", "--user", "show", "--property=ExecStart", "--value", "applenewsrelay.service"]).decode()
        match = re.search(r"(?:^|\{)\s*path=([^;]+?)\s*;", command)
        script = re.sub(r"\\x([0-9a-fA-F]{2})", lambda item: chr(int(item[1], 16)), match[1]) if match else ""
        if not script or Path(script).resolve() != (self.dest / "run.sh").resolve():
            raise RuntimeError("The systemd service does not start this installation's run.sh. Check --dest before updating.")
        if (self.app / "data").exists():
            raise RuntimeError("Runtime data is inside the application folder. Keep it outside versioned releases before adopting updates.")
        if check_health:
            try:
                self.health()  # Detect a wrong custom token before stopping a working service.
            except (OSError, HTTPException, ValueError):
                pass  # A currently stopped service can still be repaired by updating.

    def git(self, *args):
        return run(["git", "--git-dir", str(self.repo), *args])

    def fetch(self):
        if not self.repo.exists():
            temporary = self.private / (".repository-" + uuid4().hex)
            try:
                run(["git", "init", "--bare", "--quiet", str(temporary)])
                run(["git", "--git-dir", str(temporary), "remote", "add", "origin", self.repo_url])
                temporary.rename(self.repo)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)
        configured = self.git("remote", "get-url", "origin").decode().strip()
        if configured != self.repo_url:
            raise RuntimeError("The updater repository differs from its saved origin. Check RELAY_REPO_URL.")
        self.advertised = {}
        for line in self.git("ls-remote", "--tags", "--refs", "origin", "refs/tags/relay-v*").decode().splitlines():
            object_id, ref = line.split()
            tag = ref.removeprefix("refs/tags/")
            if TAG.fullmatch(tag):
                self.advertised[tag] = object_id
        # No force: a moved release tag must fail rather than silently change an installed version.
        self.git("fetch", "--quiet", "--no-tags", "origin", "refs/tags/relay-v*:refs/tags/relay-v*")

    def select(self, requested):
        if requested:
            tag = requested if requested.startswith("relay-v") else "relay-v" + requested
            if not TAG.fullmatch(tag):
                raise ValueError("Use a version such as 0.1.3 or relay-v0.1.3.")
        else:
            tags = self.advertised
            releases = [(tuple(map(int, match.groups())), tag) for tag in tags if (match := TAG.fullmatch(tag))]
            if not releases:
                raise RuntimeError("No stable relay release tags have been published yet.")
            tag = max(releases)[1]
        if tag not in self.advertised:
            raise RuntimeError("That release is not currently published by the configured repository.")
        object_id = self.git("rev-parse", "--verify", "refs/tags/" + tag).decode().strip()
        if object_id != self.advertised[tag]:
            raise RuntimeError("A published release tag changed. Refusing to replace its saved identity.")
        commit = self.git("rev-parse", "--verify", tag + "^{commit}").decode().strip()
        return tag, commit

    def prepare(self, tag, commit):
        release = self.releases / (tag + "-" + commit[:12])
        if release.exists():
            metadata = json.loads((release / "release.json").read_text())
            if metadata.get("commit") != commit:
                raise RuntimeError("Existing release metadata differs from the requested commit.")
            self.check_source(release / "app", tag)
            return release / "app"
        temporary = Path(tempfile.mkdtemp(prefix=".stage-", dir=self.releases))
        try:
            app = temporary / "app"
            app.mkdir()
            archive = self.git("archive", "--format=tar", commit, SOURCE)
            with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                total = 0
                for member in tar:
                    path = PurePosixPath(member.name)
                    try:
                        relative = path.relative_to(SOURCE)
                    except ValueError:
                        continue
                    if not relative.parts or member.isdir():
                        continue
                    if ".." in relative.parts or not member.isfile():
                        raise ValueError("Unexpected release archive entry.")
                    total += member.size
                    if total > 20 * 1024 * 1024:
                        raise ValueError("Oversized relay release archive.")
                    target = app.joinpath(*relative.parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as source, target.open("wb") as output:
                        shutil.copyfileobj(source, output)
            self.check_source(app, tag)
            atomic_json(temporary / "release.json", {"tag": tag, "commit": commit})
            temporary.rename(release)
            return release / "app"
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)

    def loopback(self, app):
        relay = app / "relay.py"
        text = relay.read_text()
        public = 'ThreadingHTTPServer(("0.0.0.0", port)'
        local = 'ThreadingHTTPServer(("127.0.0.1", port)'
        if public in text:
            relay.write_text(text.replace(public, local))
        elif local not in text:
            raise RuntimeError("Cannot verify a loopback-only listening address.")

    def check_source(self, app, tag):
        if (app / "VERSION").read_text().strip() != tag.removeprefix("relay-v"):
            raise RuntimeError("Release tag does not match its VERSION file.")
        self.loopback(app)
        if not (app / "tests").is_dir():
            raise RuntimeError("Release is missing its regression tests.")
        run([sys.executable, "-m", "compileall", "-q", str(app)], timeout=30)
        run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=app, timeout=60)

    def version(self, app):
        path = app / "VERSION"
        return path.read_text().strip() if path.is_file() else None

    def health(self, expected=None):
        token = os.environ.get("RELAY_TOKEN", "").strip()
        token_file = self.dest / "data" / "relay-token"
        if not token and token_file.is_file():
            token = token_file.read_text().strip()
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        # A loopback bearer token must never follow a redirect or an HTTP proxy.
        connection = HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            connection.request("POST", "/health", body=b"{}", headers=headers)
            response = connection.getresponse()
            if response.status == 401:
                raise RuntimeError("Local health check rejected the token. Set RELAY_TOKEN to the same custom value as the service override, then retry.")
            if response.status != 200:
                return False
            result = json.loads(response.read(16384))
        finally:
            connection.close()
        return result.get("status") == "ready" and result.get("api") == 1 and (expected is None or result.get("version") == expected)

    def wait_ready(self, expected=None):
        deadline = time.monotonic() + self.wait
        while time.monotonic() < deadline:
            try:
                if self.health(expected):
                    return
            except (OSError, HTTPException, ValueError):
                pass
            time.sleep(1)
        raise RuntimeError("The relay did not pass its health/version check in time.")

    def state(self):
        return json.loads(self.state_file.read_text()) if self.state_file.is_file() else {}

    def checked_path(self, value):
        path = Path(value).resolve()
        if not path.is_relative_to(self.releases) or not path.is_dir():
            raise RuntimeError("Invalid installed release path.")
        return path

    def point(self, target):
        target = self.checked_path(str(target))
        self.loopback(target)
        temporary = self.dest / (".relay-link-" + uuid4().hex)
        try:
            temporary.symlink_to(target, target_is_directory=True)
            os.replace(temporary, self.app)
        finally:
            temporary.unlink(missing_ok=True)

    def recover(self):
        if not self.pending.is_file():
            return False
        pending = json.loads(self.pending.read_text())
        old = self.checked_path(pending["old"])
        self.service("stop")
        if self.app.exists() and not self.app.is_symlink():
            self.app.rename(self.private / ("original-" + uuid4().hex))
        self.point(old)
        self.service("reset-failed")
        self.service("start")
        self.wait_ready(self.version(old))
        atomic_json(self.state_file, pending["state"])
        self.pending.unlink()
        return True

    def activate(self, target):
        previous_state = self.state()
        if self.app.is_symlink():
            old = self.checked_path(str(self.app.resolve()))
        else:
            baseline = self.releases / ("before-updates-" + uuid4().hex[:12])
            old = baseline / "app"
            shutil.copytree(self.app, old, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            self.loopback(old)
            previous_state = {"current": str(old), "previous": None}
        if old == target:
            self.wait_ready(self.version(target))
            print(f"Already running relay {self.version(target)}.")
            return
        atomic_json(self.pending, {"old": str(old), "new": str(target), "state": previous_state})
        try:
            self.service("stop")
            if not self.app.is_symlink():
                # Keep the original directory intact too. No code/data deletion.
                self.app.rename(self.private / ("original-" + uuid4().hex))
            self.point(target)
            self.service("reset-failed")
            self.service("start")
            self.wait_ready(self.version(target))
            atomic_json(self.state_file, {"current": str(target), "previous": str(old)})
            self.pending.unlink()
        except BaseException:
            print("Update failed; restoring the previous installation.", file=sys.stderr)
            try:
                self.recover()
            except Exception:
                raise RuntimeError("Automatic restoration failed. The recovery journal and previous release are retained; rerun with --rollback.") from None
            raise

    def execute(self, requested=None, rollback=False):
        with self.locked():
            self.preflight(check_health=not rollback and not self.pending.is_file())
            if self.recover():
                print("Recovered an interrupted update. Run the command again to choose a release.")
                return
            if rollback:
                previous = self.state().get("previous")
                if not previous:
                    raise RuntimeError("No previous installation has been saved yet.")
                target = self.checked_path(previous)
            else:
                print("Checking published relay versions…", flush=True)
                self.fetch()
                tag, commit = self.select(requested)
                print(f"Staging {tag} ({commit[:12]}) and running its tests…", flush=True)
                target = self.prepare(tag, commit)
            self.activate(target)
            print("Relay ready. Runtime data, token, signer, run.sh, service overrides and proxy settings were preserved.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", nargs="?", help="Version or relay-vX.Y.Z tag; omitted means newest stable tag")
    parser.add_argument("--rollback", action="store_true", help="Restore the previous installation without fetching GitHub")
    parser.add_argument("--dest", default=os.environ.get("DEST", "~/apple-news-relay"))
    parser.add_argument("--repo", default=os.environ.get("RELAY_REPO_URL", REPOSITORY))
    parser.add_argument("--port", type=int, help="Override the port read from the installed run.sh")
    parser.add_argument("--wait", type=int, default=180)
    args = parser.parse_args()
    if args.version and args.rollback:
        parser.error("Choose a version or --rollback, not both.")
    # Catch a normal service/terminal termination and run the same restoration.
    def interrupted(*unused):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, interrupted)
    try:
        Updater(args.dest, args.repo, args.port, args.wait).execute(args.version, args.rollback)
    except (Exception, KeyboardInterrupt) as error:
        print(f"STOPPED: {error or 'Interrupted; previous installation restored when possible.'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
