import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("updater", ROOT / "apple-news-relay-kit/update.py")
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(updater.os.environ, {"RELAY_TOKEN": ""})
        environment.start()
        self.addCleanup(environment.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dest = Path(self.temp.name) / "installed"
        self.app = self.dest / "apple-news-search-relay"
        self.app.mkdir(parents=True)
        (self.app / "relay.py").write_text('old = True\nThreadingHTTPServer(("0.0.0.0", port), Handler)\n')
        (self.dest / "run.sh").write_text('#!/bin/sh\nexport PORT="9876"\n')
        (self.dest / "data").mkdir()
        (self.dest / "data/relay-token").write_text("dummy-test-token")
        self.manager = updater.Updater(self.dest)
        self.manager.service = Mock()
        self.manager.wait_ready = Mock()

    def target(self, version="0.1.3"):
        app = self.manager.releases / ("relay-v" + version) / "app"
        app.mkdir(parents=True)
        (app / "relay.py").write_text('new = True\nThreadingHTTPServer(("127.0.0.1", port), Handler)\n')
        (app / "VERSION").write_text(version + "\n")
        return app

    def test_first_update_preserves_data_settings_and_original_code(self):
        before = (self.dest / "run.sh").read_bytes()
        with self.manager.locked():
            target = self.target()
            self.manager.activate(target)
        self.assertTrue(self.app.is_symlink())
        self.assertEqual(self.app.resolve(), target)
        state = self.manager.state()
        previous = Path(state["previous"])
        self.assertIn("old = True", (previous / "relay.py").read_text())
        self.assertNotIn("0.0.0.0", (previous / "relay.py").read_text())
        self.assertEqual((self.dest / "data/relay-token").read_text(), "dummy-test-token")
        self.assertEqual((self.dest / "run.sh").read_bytes(), before)
        originals = list(self.manager.private.glob("original-*/relay.py"))
        self.assertEqual(len(originals), 1)
        self.assertIn("0.0.0.0", originals[0].read_text())
        self.assertEqual(self.manager.port, 9876)

    def test_failed_health_restores_the_previous_code(self):
        self.manager.wait_ready.side_effect = [RuntimeError("not ready"), None]
        with self.manager.locked():
            target = self.target()
            with self.assertRaisesRegex(RuntimeError, "not ready"):
                self.manager.activate(target)
        self.assertIn("old = True", (self.app / "relay.py").read_text())
        self.assertFalse(self.manager.pending.exists())
        self.assertEqual(self.manager.state()["current"], str(self.app.resolve()))

    def test_rollback_needs_no_git_fetch(self):
        with self.manager.locked():
            self.manager.activate(self.target())
        self.manager.preflight = Mock()
        self.manager.fetch = Mock(side_effect=AssertionError("No GitHub request expected"))
        self.manager.execute(rollback=True)
        self.assertIn("old = True", (self.app / "relay.py").read_text())
        self.manager.fetch.assert_not_called()

    def test_interrupted_switch_is_recovered(self):
        with self.manager.locked():
            self.manager.activate(self.target())
            state = self.manager.state()
            old = self.app.resolve()
            new = self.target("0.1.4")
            updater.atomic_json(self.manager.pending, {"old": str(old), "new": str(new), "state": state})
            self.manager.point(new)
            self.assertTrue(self.manager.recover())
        self.assertEqual(self.app.resolve(), old)
        self.assertEqual(self.manager.state(), state)

    def test_second_update_cannot_take_the_lock(self):
        with self.manager.locked():
            with self.assertRaisesRegex(RuntimeError, "Another relay update"):
                with updater.Updater(self.dest).locked():
                    pass

    def test_wrong_service_path_is_rejected_before_restart(self):
        with patch.object(updater, "run", return_value=b"{ path=/different/relay/run.sh ; argv[]=/different/relay/run.sh ; }"):
            with self.assertRaisesRegex(RuntimeError, "does not start this installation"):
                self.manager.preflight()
        self.manager.service.assert_not_called()

    def test_version_mismatch_is_rejected_before_restart(self):
        with self.manager.locked():
            with self.assertRaisesRegex(RuntimeError, "VERSION"):
                self.manager.check_source(self.target(), "relay-v9.9.9")
        self.manager.service.assert_not_called()

    def test_unknown_listener_is_rejected(self):
        with self.manager.locked():
            target = self.target()
            (target / "relay.py").write_text('server = unknown_listener()\n')
            with self.assertRaisesRegex(RuntimeError, "loopback-only"):
                self.manager.point(target)
        self.assertFalse(self.app.is_symlink())

    def test_health_uses_direct_local_connection_and_checks_version(self):
        connection = Mock()
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = b'{"status":"ready","api":1,"version":"0.1.3"}'
        with patch.object(updater, "HTTPConnection", return_value=connection) as factory:
            self.assertTrue(self.manager.health("0.1.3"))
            self.assertFalse(self.manager.health("0.1.4"))
        factory.assert_called_with("127.0.0.1", 9876, timeout=2)
        self.assertEqual(connection.request.call_args.args[:2], ("POST", "/health"))
        self.assertEqual(connection.request.call_args.kwargs["headers"]["Authorization"], "Bearer dummy-test-token")

    def test_wrong_token_stops_immediately(self):
        connection = Mock()
        connection.getresponse.return_value.status = 401
        with patch.object(updater, "HTTPConnection", return_value=connection):
            with self.assertRaisesRegex(RuntimeError, "RELAY_TOKEN"):
                self.manager.health()

    def test_pending_recovery_does_not_depend_on_broken_current_health(self):
        with self.manager.locked():
            self.manager.activate(self.target())
            old, state = self.app.resolve(), self.manager.state()
            new = self.target("0.1.4")
            updater.atomic_json(self.manager.pending, {"old": str(old), "new": str(new), "state": state})
            self.manager.point(new)
        self.manager.health = Mock(side_effect=RuntimeError("new release rejects credentials"))
        command = ('{ path=' + str(self.dest / 'run.sh') + ' ; argv[]=run.sh ; }').encode()
        with patch.object(updater, "run", return_value=command):
            self.manager.execute(rollback=True)
        self.manager.health.assert_not_called()
        self.assertEqual(self.app.resolve(), old)

    def test_reset_failed_is_best_effort_but_start_errors_are_not(self):
        with patch.object(updater, "run", side_effect=RuntimeError("unit not loaded")):
            updater.Updater.service(self.manager, "reset-failed")
            with self.assertRaises(RuntimeError):
                updater.Updater.service(self.manager, "start")


class GitReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.remote = self.root / "source"
        self.remote.mkdir()
        self.git("init", "--quiet")
        self.git("config", "user.name", "Release test")
        self.git("config", "user.email", "test@example.invalid")
        source = self.remote / updater.SOURCE
        source.mkdir(parents=True)
        (source / "VERSION").write_text("0.1.3\n")
        (source / "relay.py").write_text('ThreadingHTTPServer(("0.0.0.0", port), Handler)\n')
        (source / "tests").mkdir()
        (source / "tests/test_release.py").write_text('import unittest\nclass Release(unittest.TestCase):\n def test_version(self): self.assertTrue(True)\n')
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "Fixture release")
        for tag in ("relay-v0.1.3", "relay-v0.9.0", "relay-v0.10.0", "relay-v9.0.0-beta"):
            self.git("tag", tag)
        self.dest = self.root / "installed"
        (self.dest / "apple-news-search-relay").mkdir(parents=True)
        (self.dest / "run.sh").write_text("export PORT=8765\n")
        self.manager = updater.Updater(self.dest, str(self.remote))

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.remote, stderr=subprocess.DEVNULL)

    def test_latest_uses_numeric_versions_and_ignores_prereleases(self):
        with self.manager.locked():
            self.manager.fetch()
            self.assertEqual(self.manager.select(None)[0], "relay-v0.10.0")
            self.assertEqual(self.manager.select("0.1.3")[0], "relay-v0.1.3")

    def test_withdrawn_tag_is_not_selected_from_stale_cache(self):
        with self.manager.locked():
            self.manager.fetch()
            self.git("tag", "-d", "relay-v0.10.0")
            self.manager.fetch()
            self.assertEqual(self.manager.select(None)[0], "relay-v0.9.0")
            with self.assertRaisesRegex(RuntimeError, "not currently published"):
                self.manager.select("0.10.0")

    def test_moved_tag_is_rejected(self):
        with self.manager.locked():
            self.manager.fetch()
            self.git("commit", "--allow-empty", "--quiet", "-m", "Different release")
            self.git("tag", "-f", "relay-v0.1.3")
            with self.assertRaises(RuntimeError):
                self.manager.fetch()

    def test_staging_reads_committed_tag_and_runs_its_tests(self):
        with self.manager.locked():
            self.manager.fetch()
            tag, commit = self.manager.select("0.1.3")
            (self.remote / updater.SOURCE / "VERSION").write_text("uncommitted\n")
            app = self.manager.prepare(tag, commit)
        self.assertEqual((app / "VERSION").read_text(), "0.1.3\n")
        self.assertIn('("127.0.0.1", port)', (app / "relay.py").read_text())
        self.assertEqual((self.dest / "apple-news-search-relay").is_symlink(), False)


if __name__ == "__main__":
    unittest.main()
