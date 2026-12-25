#!/usr/bin/env python3
"""Build a versioned ZIP from one committed component, never the working tree."""
import argparse
import io
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent.parent
COMPONENTS = {"relay": "apple-news-relay-kit", "extension": "extension"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def version(component, ref):
    if component == "relay":
        result = git("show", f"{ref}:apple-news-relay-kit/apple-news-search-relay/VERSION").decode().strip()
    else:
        result = json.loads(git("show", f"{ref}:extension/manifest.json"))["version"]
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", result):
        raise ValueError("Release versions must use X.Y.Z.")
    return result


def build(component, ref="HEAD", output=None):
    ver = version(component, ref)
    source = COMPONENTS[component]
    archive_ref = ref if component == "relay" else f"{ref}:extension"
    args = ["archive", "--format=zip", archive_ref]
    if component == "relay":
        args.extend([source, "docs/VERSIONING.md", "docs/CODEX_HANDOVER.md"])
    raw = git(*args)
    target = Path(output or ROOT / "dist") / f"{component}-{ver}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(io.BytesIO(raw)) as incoming, ZipFile(target, "w", ZIP_DEFLATED) as outgoing:
        if component == "extension" and b"const RELAY_DEFAULT = null;" not in incoming.read("relay.js").splitlines():
            raise ValueError("Generic extension releases must not contain a built-in token.")
        for entry in sorted(incoming.infolist(), key=lambda item: item.filename):
            if not entry.is_dir():
                outgoing.writestr(entry, incoming.read(entry))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=COMPONENTS)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--output")
    args = parser.parse_args()
    print(build(args.component, args.ref, args.output))
