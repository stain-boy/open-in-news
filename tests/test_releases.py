import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("publish", SCRIPTS / "publish_releases.py")
publish = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.archive = Path(self.temp.name) / "relay-0.1.3.zip"
        self.archive.write_bytes(b"fixture zip")

    def test_incomplete_draft_is_uploaded_and_published_before_success(self):
        info = {"isDraft": True, "assets": []}
        calls = []
        def run(args, **kwargs):
            calls.append(args)
            if args[:3] == ["gh", "release", "view"]:
                return SimpleNamespace(returncode=0, stdout=json.dumps(info).encode())
            if args[:3] == ["gh", "release", "upload"]:
                info["assets"] = [{"name": self.archive.name, "size": self.archive.stat().st_size}]
            if args[:3] == ["gh", "release", "edit"]:
                info["isDraft"] = False
            return SimpleNamespace(returncode=0, stdout=b"")
        with patch.object(publish, "version", return_value="0.1.3"), patch.object(publish, "build", return_value=self.archive), \
             patch.object(publish, "git") as git, patch.object(publish.subprocess, "run", side_effect=run):
            publish.publish("relay")
        self.assertFalse(info["isDraft"])
        self.assertTrue(any(args[:3] == ["gh", "release", "upload"] for args in calls))
        self.assertTrue(any(args[:3] == ["gh", "release", "edit"] for args in calls))
        git.assert_not_called()  # The existing tag was never moved.

    def test_changed_code_without_bump_cannot_move_a_tag(self):
        def run(args, **kwargs):
            return SimpleNamespace(returncode=1 if args[:2] == ["git", "diff"] else 0)
        with patch.object(publish, "version", return_value="0.1.3"), patch.object(publish, "git") as git, \
             patch.object(publish.subprocess, "run", side_effect=run):
            with self.assertRaisesRegex(RuntimeError, "never move the tag"):
                publish.publish("relay")
        git.assert_not_called()

    def test_complete_existing_release_is_idempotent(self):
        info = {"isDraft": False, "assets": [{"name": self.archive.name, "size": self.archive.stat().st_size}]}
        calls = []
        def run(args, **kwargs):
            calls.append(args)
            return SimpleNamespace(returncode=0, stdout=json.dumps(info).encode())
        with patch.object(publish, "version", return_value="0.1.3"), patch.object(publish, "build", return_value=self.archive), \
             patch.object(publish, "git") as git, patch.object(publish.subprocess, "run", side_effect=run):
            publish.publish("relay")
        self.assertFalse(any(args[:3] in (["gh", "release", "upload"], ["gh", "release", "edit"]) for args in calls))
        git.assert_not_called()

    def test_published_asset_cannot_be_replaced_by_a_different_build(self):
        info = {"isDraft": False, "assets": [{"name": self.archive.name, "size": 1}]}
        calls = []
        def run(args, **kwargs):
            calls.append(args)
            return SimpleNamespace(returncode=0, stdout=json.dumps(info).encode())
        with patch.object(publish, "version", return_value="0.1.3"), patch.object(publish, "build", return_value=self.archive), \
             patch.object(publish, "git"), patch.object(publish.subprocess, "run", side_effect=run):
            with self.assertRaisesRegex(RuntimeError, "never replace the released ZIP"):
                publish.publish("relay")
        self.assertFalse(any(args[:3] == ["gh", "release", "upload"] for args in calls))
