"""Exercise the server snapshot against disposable Git repositories, offline."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import git_snapshot as snapshot


PROJECT = snapshot.ROOT


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.local = base / "HA config"
        self.remote = base / "origin.git"
        self.local.mkdir()
        self.remote.mkdir()
        env = patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "HOME": str(base),
            "GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1",
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        config = patch.multiple(snapshot, ROOT=self.local, ORIGINS={str(self.remote)})
        config.start()
        self.addCleanup(config.stop)
        self.git("init", "--bare", "-b", "main", cwd=self.remote)
        self.git("init", "-b", "main")
        self.git("config", "user.name", "HA Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("remote", "add", "origin", str(self.remote))
        for name in (".HA_VERSION", "automations.yaml", "custom_components/hacs/old.js",
                     "custom_components/demo/secrets.yaml",
                     "custom_components/panasonic_cc/manifest.json"):
            self.write(name, "old")
        self.git("add", ".")
        shutil.copyfile(PROJECT / ".gitignore", self.local / ".gitignore")
        self.git("add", ".gitignore")
        self.git("commit", "-m", "base")
        self.git("push", "origin", "main")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.local, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, name, data):
        dest = self.local / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(data)
        return dest

    def tip(self):
        return self.git("rev-parse", "main", cwd=self.remote)

    def test_ui_marketplace_and_ignored_runtime(self):
        for name in (".HA_VERSION", ".storage/core.config_entries", ".cloud/state",
                     "secrets.yaml", "home-assistant_v2.db", "zigbee.db-wal", ".ha-token",
                     "custom_components/demo/secrets.yaml", "custom_components/demo/.env",
                     "custom_components/demo/__pycache__/test.pyc", "private-notes.txt"):
            self.write(name, "local only")
        snapshot.main()
        self.assertEqual(self.tip(), self.base)
        expected = ["automations.yaml", "scenes.yaml", "scripts.yaml",
                    "custom_components/panasonic_cc/manifest.json",
                    "custom_components/panasonic_cc/new file.py",
                    "blueprints/automation/test.yaml", "dashboards/Küche.yaml"]
        for name in expected:
            self.write(name, "changed")
        deleted = "custom_components/hacs/old.js"
        (self.local / deleted).unlink()
        snapshot.main()
        changed = self.git("diff", "--no-renames", "--name-only", "-z", self.base,
                           "main", cwd=self.remote)
        self.assertEqual(set(changed.rstrip("\0").split("\0")), {*expected, deleted})
        self.assertEqual(self.git("rev-parse", "HEAD"), self.tip())
        self.assertEqual((self.local / ".HA_VERSION").read_text(), "local only")
        last = self.tip()
        snapshot.main()
        self.assertEqual(self.tip(), last)

    def test_busy_or_staged(self):
        self.write("automations.yaml", "new")
        flag = self.write(".pending_knx_area_assignment", "pending")
        snapshot.main()
        self.assertEqual(self.tip(), self.base)
        flag.unlink()
        self.git("add", "automations.yaml")
        with self.assertRaises(RuntimeError):
            snapshot.main()
        self.assertEqual(self.git("show", ":automations.yaml"), "new")
        self.assertEqual(self.tip(), self.base)

    def test_wrong_origin_branch_and_merge(self):
        self.write("scripts.yaml", "new")
        self.git("remote", "set-url", "--push", "origin", "other")
        with self.assertRaises(RuntimeError):
            snapshot.main()
        self.git("remote", "set-url", "--push", "origin", str(self.remote))
        self.git("switch", "-c", "other")
        with self.assertRaises(RuntimeError):
            snapshot.main()
        self.git("switch", "main")
        self.write(".git/MERGE_HEAD", self.base + "\n")
        with self.assertRaises(RuntimeError):
            snapshot.main()
        self.assertEqual(self.tip(), self.base)

    def test_symlink_and_unrelated_local_commit(self):
        private = self.write("private.txt", "local only")
        link = self.local / "scripts.yaml"
        link.symlink_to(private)
        with self.assertRaisesRegex(RuntimeError, "Symlink"):
            snapshot.main()
        link.unlink()
        self.git("commit", "--allow-empty", "-m", "Unpublished")
        self.write("scripts.yaml", "UI")
        with self.assertRaisesRegex(RuntimeError, "weichen ab"):
            snapshot.main()
        self.assertEqual(self.tip(), self.base)

    def test_remote_advanced(self):
        self.write("automations.yaml", "UI")
        self.git("commit", "--allow-empty", "-m", "Mac")
        self.git("push", "origin", "main")
        self.git("update-ref", "refs/heads/main", self.base)
        with self.assertRaisesRegex(RuntimeError, "weichen ab"):
            snapshot.main()
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertEqual((self.local / "automations.yaml").read_text(), "UI")
        self.assertEqual(self.git("log", "-1", "--format=%s", cwd=self.remote), "Mac")

    def test_failed_hook_does_not_stage_files(self):
        self.write(".git/hooks/pre-commit", "#!/bin/sh\nexit 1\n").chmod(0o755)
        self.write("automations.yaml", "UI")
        self.write("scenes.yaml", "scene")
        with self.assertRaisesRegex(RuntimeError, "commit"):
            snapshot.main()
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertEqual(self.git("ls-files", "scenes.yaml"), "")
        self.assertEqual((self.local / "scenes.yaml").read_text(), "scene")
        self.assertEqual(self.tip(), self.base)

    def test_retry_own_snapshot_only(self):
        self.write("automations.yaml", "UI")
        hook = self.remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, "push"):
            snapshot.main()
        failed = self.git("rev-parse", "HEAD")
        self.assertNotEqual(failed, self.base)
        self.assertEqual(self.tip(), self.base)
        hook.unlink()
        snapshot.main()
        self.assertEqual(self.tip(), failed)
        self.assertFalse((self.local / ".git/ha-snapshot.pending").exists())


if __name__ == "__main__":
    unittest.main()
