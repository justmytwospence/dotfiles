"""Exercise only the rendered Syncthing retirement gate, never a real service."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHEZMOI = shutil.which("chezmoi")
WRAPPER = ROOT / ".chezmoiscripts/run_onchange_after_00-retired.sh.tmpl"


@unittest.skipUnless(CHEZMOI, "chezmoi is not installed")
class SyncthingRetirement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        config = Path(cls.tmp.name) / "config.toml"
        config.write_text('[data]\nhost = "mac-pro"\nrole = "pro"\nextras = ""\n')
        cls.rendered = {}
        for host in ("mac-pro", "mac-air", "nuc", "agentbox-box"):
            cls.rendered[host] = subprocess.check_output([
                CHEZMOI, "--config", str(config), "--source", str(ROOT),
                "--override-data", json.dumps({"host": host}),
                "execute-template", "--file", str(WRAPPER),
            ], text=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.log = self.base / "commands"
        backup = self.home / ".local/state/dotfiles/backups/syncthing-before-app-2026-12-13"
        backup.mkdir(parents=True)
        (backup / "config.xml").write_text("backup")
        self.backup = backup
        self.support = self.home / "Library/Application Support/Syncthing/config.xml"
        self.support.parent.mkdir(parents=True)
        self.support.write_text("support data")
        # Every external command available to the extracted gate is a mock. Unexpected
        # service or deletion commands are logged and fail rather than touching the host.
        mock = '''#!/bin/bash
printf '%s' "${0##*/}" >> "$LOG"
printf ' <%s>' "$@" >> "$LOG"
printf '\\n' >> "$LOG"
case "${0##*/}" in
  brew) case "$*" in
    'list --formula syncthing') [ "${FORMULA_MISSING:-0}" != 1 ] ;;
    'uninstall --formula syncthing') exit 0 ;;
    *) exit 1 ;; esac ;;
  id) echo 501 ;;
  launchctl) [ "${REGISTERED:-0}" = 1 ] ;;
  defaults) [ "${LOGIN_MISSING:-0}" != 1 ] && echo 1 ;;
  pgrep) case "$*" in
    *Applications*) [ "${APP_MISSING:-0}" != 1 ] ;;
    *homebrew*) [ "${OLD_RUNNING:-0}" = 1 ] ;;
    *) exit 1 ;; esac ;;
  codesign) case "$*" in
    *'identifier "com.github.xor-gate.syncthing-macosx"'*) [ "${BAD_APP_SIGNATURE:-0}" != 1 ] ;;
    *'identifier "syncthing"'*) [ "${BAD_DAEMON_SIGNATURE:-0}" != 1 ] ;;
    *) exit 1 ;; esac ;;
  *) exit 1 ;;
esac
'''
        for name in ("brew", "id", "launchctl", "defaults", "pgrep", "codesign",
                     "rm", "launchctl-stop", "open", "kill", "killall"):
            path = self.bin / name
            path.write_text(mock)
            path.chmod(0o755)

    def run_gate(self, **conditions):
        rendered = self.rendered["mac-pro"]
        start = rendered.index("# 2026-12-13: the signed Syncthing app")
        end = rendered.index("# 2026-10-30: project policy", start)
        gate = rendered[start:end]
        script = self.base / "gate.sh"
        script.write_text('set -u\ngone() { :; }\ngate() {\n' + gate + '\n}\ngate\n')
        env = {"HOME": str(self.home), "PATH": str(self.bin), "LOG": str(self.log)} | conditions
        backup_config = self.backup / "config.xml"
        had_backup = backup_config.exists()
        result = subprocess.run(["/bin/bash", str(script)], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = self.log.read_text().splitlines() if self.log.exists() else []
        self.assertEqual(self.support.read_text(), "support data")
        if had_backup:
            self.assertEqual(backup_config.read_text(), "backup")
        self.assertTrue(all(line.startswith(("brew <list>", "brew <uninstall>", "id ",
                                             "launchctl <print>", "defaults <read>",
                                             "pgrep <-f>", "codesign <--verify>"))
                            for line in commands), commands)
        return commands

    def assert_uninstalls(self, commands, count):
        self.assertEqual([line for line in commands if line.startswith("brew <uninstall>")],
                         ["brew <uninstall> <--formula> <syncthing>"] * count)

    def test_gate_rejects_incomplete_migration(self):
        cases = ({"REGISTERED": "1"}, {"APP_MISSING": "1"},
                 {"OLD_RUNNING": "1"}, {"BAD_APP_SIGNATURE": "1"},
                 {"BAD_DAEMON_SIGNATURE": "1"})
        for conditions in cases:
            with self.subTest(conditions=conditions):
                self.log.unlink(missing_ok=True)
                self.assert_uninstalls(self.run_gate(**conditions), 0)

    def test_launchagent_file_blocks_retirement(self):
        plist = self.home / "Library/LaunchAgents/homebrew.mxcl.syncthing.plist"
        plist.parent.mkdir(parents=True)
        plist.touch()
        self.assert_uninstalls(self.run_gate(), 0)

    def test_missing_backup_blocks_retirement(self):
        (self.backup / "config.xml").unlink()
        self.backup.rmdir()
        self.assert_uninstalls(self.run_gate(), 0)

    def test_missing_backup_config_blocks_retirement(self):
        (self.backup / "config.xml").unlink()
        self.assert_uninstalls(self.run_gate(), 0)
        self.assertTrue(self.backup.is_dir())

    def test_complete_migration_uninstalls_once_with_startup_disabled(self):
        commands = self.run_gate(LOGIN_MISSING="1")
        self.assert_uninstalls(commands, 1)
        self.assertFalse(any(line.startswith("defaults ") for line in commands))

    def test_missing_formula_is_noop(self):
        commands = self.run_gate(FORMULA_MISSING="1")
        self.assertEqual(commands, ["brew <list> <--formula> <syncthing>"])

    def test_host_scope(self):
        for host in ("mac-pro", "mac-air"):
            self.assertIn("# 2026-12-13: the signed Syncthing app", self.rendered[host])
        for host in ("nuc", "agentbox-box"):
            self.assertNotIn("syncthing-before-app-2026-12-13", self.rendered[host])
            self.assertNotIn("brew uninstall --formula syncthing", self.rendered[host])


if __name__ == "__main__":
    unittest.main()
