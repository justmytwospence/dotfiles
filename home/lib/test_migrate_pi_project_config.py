"""Migration tests: real Git repositories under a temporary home, never the real one."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from lib import migrate_pi_project_config as migrate


class Migration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="migrate-pi-")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(os.path.realpath(self.tmp.name)) / "home"
        self.agent = self.home / ".pi/agent"
        (self.home / "Projects").mkdir(parents=True)

    def repo(self, name, git=True):
        path = self.home / "Projects" / name
        path.mkdir()
        if git:
            for args in (["init", "-q"], ["config", "user.email", "t@example.invalid"], ["config", "user.name", "T"],
                         ["config", "commit.gpgsign", "false"], ["config", "core.excludesFile", os.devnull]):
                subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)
        return path

    def commit(self, repo, rel):
        subprocess.run(["git", "-C", str(repo), "add", "--", rel], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "test: fixture"], check=True, capture_output=True)

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))

    def central(self, name, rel="tool-gate.json"):
        return self.agent / "projects/home/Projects" / name / rel

    def run_migration(self, dry=False):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            migrate.Migration(self.home, self.agent, dry).run()
        return out.getvalue(), err.getvalue()

    def test_merges_every_source_in_precedence_order_and_removes_untracked_copies(self):
        repo = self.repo("app")
        self.put(repo / ".agents/tool-gate.json", {"permissions": {"allow": ["a", "b"]}, "directories": {"read": ["~/x"]}, "flag": 1})
        self.put(repo / ".pi/tool-gate.json", {"permissions": {"allow": ["b", "c"], "deny": ["d"]}, "flag": 2})
        self.put(repo / ".pi/tool-gate.local.json", {"directories": {"read": ["~/y"], "derived": [{"path": "~/p"}]}, "persistence": {"project": "local"}})
        self.put(self.central("app"), {"permissions": {"allow": ["z"]}, "flag": 3})
        self.run_migration()
        self.assertEqual(json.loads(self.central("app").read_text()), {
            "permissions": {"allow": ["a", "b", "c", "z"], "deny": ["d"]},
            "directories": {"read": ["~/x", "~/y"], "derived": [{"path": "~/p"}]},
            "flag": 3,
        })
        self.assertFalse((repo / ".pi").exists())
        self.assertFalse((repo / ".agents").exists())

    def test_second_run_changes_nothing(self):
        repo = self.repo("app")
        self.put(repo / ".pi/tool-gate.json", {"permissions": {"allow": ["a"]}})
        self.put(repo / ".pi/tool-gate-rules.md", "- Never deploy.\n")
        self.run_migration()
        before = {p: p.read_text() for p in (self.agent / "projects").rglob("*") if p.is_file()}
        out, err = self.run_migration()
        self.assertEqual((out, err), ("", ""))
        self.assertEqual(before, {p: p.read_text() for p in (self.agent / "projects").rglob("*") if p.is_file()})

    def test_a_tracked_file_is_kept_and_an_untracked_one_removed(self):
        repo = self.repo("app")
        self.put(repo / ".pi/tool-gate.json", {"permissions": {"allow": ["a"]}})
        self.put(repo / ".pi/tool-gate.local.json", {"permissions": {"allow": ["b"]}})
        self.commit(repo, ".pi/tool-gate.json")
        out, _ = self.run_migration()
        self.assertTrue((repo / ".pi/tool-gate.json").exists())
        self.assertFalse((repo / ".pi/tool-gate.local.json").exists())
        self.assertIn("kept (tracked)", out)
        self.assertEqual(json.loads(self.central("app").read_text())["permissions"]["allow"], ["a", "b"])

    def test_invalid_json_leaves_the_repository_files(self):
        repo = self.repo("app")
        self.put(repo / ".pi/tool-gate.json", "{ nope")
        self.put(repo / ".agents/tool-gate.json", {"permissions": {"allow": ["a"]}})
        _, err = self.run_migration()
        self.assertIn("tool-gate policy", err)
        self.assertTrue((repo / ".pi/tool-gate.json").exists())
        self.assertTrue((repo / ".agents/tool-gate.json").exists())
        self.assertFalse(self.central("app").exists())

    def test_rules_append_without_duplicates(self):
        repo = self.repo("app")
        self.put(repo / ".agents/tool-gate-rules.md", "- One.\n")
        self.put(repo / ".pi/tool-gate-rules.md", "- Two.\n")
        self.put(self.central("app", "tool-gate-rules.md"), "- One.\n")
        self.run_migration()
        self.assertEqual(self.central("app", "tool-gate-rules.md").read_text(), "- One.\n\n- Two.\n")
        self.assertFalse((repo / ".pi").exists())

    def test_other_plugin_files_copy_and_a_conflict_is_kept(self):
        repo = self.repo("app")
        self.put(repo / ".pi/issues.json", {"land": "push"})
        self.put(repo / ".pi/pi-ship.json", {"check": "npm test"})
        self.put(self.central("app", "pi-ship.json"), {"check": "make"})
        _, err = self.run_migration()
        self.assertEqual(json.loads(self.central("app", "issues.json").read_text()), {"land": "push"})
        self.assertFalse((repo / ".pi/issues.json").exists())
        self.assertEqual(json.loads(self.central("app", "pi-ship.json").read_text()), {"check": "make"})
        self.assertTrue((repo / ".pi/pi-ship.json").exists())
        self.assertIn("conflict", err)

    def test_persistence_project_is_dropped(self):
        repo = self.repo("app")
        self.put(repo / ".pi/tool-gate.local.json", {"persistence": {"project": "local"}, "permissions": {"allow": ["a"]}})
        self.run_migration()
        self.assertEqual(json.loads(self.central("app").read_text()), {"permissions": {"allow": ["a"]}})

    def test_task_logs_and_empty_directories_are_removed_and_other_pi_files_stay(self):
        repo = self.repo("app")
        self.put(repo / ".pi/tasks/s/out.json", {})
        self.put(repo / ".pi/settings.json", {"packages": []})
        self.run_migration()
        self.assertFalse((repo / ".pi/tasks").exists())
        self.assertTrue((repo / ".pi/settings.json").exists())
        plain = self.repo("plain", git=False)
        self.put(plain / ".pi/tool-gate.local.json", {"directories": {"read": ["~/x"]}})
        self.run_migration()
        self.assertFalse((plain / ".pi").exists())
        self.assertEqual(json.loads(self.central("plain").read_text()), {"directories": {"read": ["~/x"]}})

    def test_dry_run_writes_and_removes_nothing(self):
        repo = self.repo("app")
        self.put(repo / ".pi/tool-gate.json", {"permissions": {"allow": ["a"]}})
        out, _ = self.run_migration(dry=True)
        self.assertIn("would migrate", out)
        self.assertTrue((repo / ".pi/tool-gate.json").exists())
        self.assertFalse((self.agent / "projects").exists())

    def test_linked_worktrees_and_dot_directories_are_not_visited(self):
        repo = self.repo("app")
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "test: root"], check=True, capture_output=True)
        linked = self.home / "Projects" / "linked"
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "x", str(linked)], check=True, capture_output=True)
        self.put(linked / ".pi/tool-gate.json", {"permissions": {"allow": ["a"]}})
        hidden = self.home / "Projects/.pi/tool-gate.json"
        self.put(hidden, {})
        self.run_migration()
        self.assertTrue((linked / ".pi/tool-gate.json").exists())
        self.assertTrue(hidden.exists())
        self.assertFalse(self.central("linked").exists())


if __name__ == "__main__":
    unittest.main()
