"""Exercise only the rendered Homebrew uv retirement gate with isolated mocks."""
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
class UVRetirement(unittest.TestCase):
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
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.log = self.base / "commands"
        mock = '''#!/bin/bash
printf '%s' "${0##*/}" >> "$LOG"
printf ' <%s>' "$@" >> "$LOG"
printf '\\n' >> "$LOG"
case "${0##*/}" in
  brew) case "$*" in
    'list --formula uv') [ "${FORMULA_MISSING:-0}" != 1 ] ;;
    'uninstall --formula uv') [ "${UNINSTALL_FAIL:-0}" != 1 ] ;;
    *) exit 1 ;; esac ;;
  *) exit 1 ;;
esac
'''
        brew = self.bin / "brew"
        brew.write_text(mock)
        brew.chmod(0o755)

    def run_gate(self, *, ready="1", **conditions):
        rendered = self.rendered["mac-pro"]
        start = rendered.index("# 2026-12-13: remove Homebrew uv")
        end = rendered.index("# 2026-12-13: the signed Syncthing app", start)
        gate = rendered[start:end]
        script = self.base / "gate.sh"
        script.write_text('set -u\nmac_uv_ready() { [ "$READY" = 1 ]; }\ngone() { :; }\ngate() {\n' + gate + '\n}\ngate\n')
        env = {"PATH": str(self.bin), "LOG": str(self.log), "READY": ready} | conditions
        result = subprocess.run(["/bin/bash", str(script)], env=env, capture_output=True, text=True)
        commands = self.log.read_text().splitlines() if self.log.exists() else []
        return result, commands

    def test_ready_standalone_removes_existing_formula(self):
        result, commands = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(commands, [
            "brew <list> <--formula> <uv>",
            "brew <uninstall> <--formula> <uv>",
        ])

    def test_not_ready_propagates_failure_and_preserves_formula(self):
        result, commands = self.run_gate(ready="0")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(commands, ["brew <list> <--formula> <uv>"])

    def test_uninstall_failure_propagates_and_preserves_formula(self):
        result, commands = self.run_gate(UNINSTALL_FAIL="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(commands, [
            "brew <list> <--formula> <uv>",
            "brew <uninstall> <--formula> <uv>",
        ])

    def test_missing_formula_is_noop(self):
        result, commands = self.run_gate(FORMULA_MISSING="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(commands, ["brew <list> <--formula> <uv>"])

    def test_linux_hosts_do_not_render_uv_retirement(self):
        for host in ("nuc", "agentbox-box"):
            with self.subTest(host=host):
                self.assertNotIn("brew uninstall --formula uv", self.rendered[host])
                self.assertNotIn("remove Homebrew uv", self.rendered[host])


if __name__ == "__main__":
    unittest.main()
