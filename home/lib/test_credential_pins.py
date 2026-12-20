"""Isolated npmrc permissions and shared MCP pin regression tests."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import agent_settings as settings  # noqa: E402


@unittest.skipUnless(shutil.which("chezmoi"), "chezmoi is not installed")
class NpmrcPermissions(unittest.TestCase):
    def test_existing_token_and_private_mode_are_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            dest = root / "dest"
            source.mkdir()
            dest.mkdir()
            shutil.copy(ROOT / "modify_private_dot_npmrc.tmpl", source)
            target = dest / ".npmrc"
            token = "//registry.npmjs.org/:_authToken=synthetic-fixture-token"
            target.write_text(token + "\n")
            target.chmod(0o644)
            command = ["chezmoi", "--config", str(root / "missing.toml"),
                       "--source", str(source), "--destination", str(dest),
                       "--override-data", json.dumps({"host": "nuc", "cooldownExempt": {"npm": ["example"]}}),
                       "apply", str(target)]
            for _ in range(2):
                subprocess.run(command, check=True, capture_output=True, text=True,
                               env=dict(os.environ, HOME=str(dest)))
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
                content = target.read_text()
                self.assertEqual(content.count(token), 1)
                self.assertIn("registry=https://registry.npmjs.org/\n", content)
                self.assertIn("min-release-age=7\n", content)
                self.assertIn("min-release-age-exclude[]=example\n", content)
                self.assertIn(f"prefix={dest}/.local\n", content)
                if _ == 0:
                    first = content
                else:
                    self.assertEqual(content, first)


class McpPins(unittest.TestCase):
    def test_pins_and_host_project_gates(self):
        with mock.patch.dict(os.environ, {"CHEZMOI_SOURCE_DIR": str(ROOT)}):
            for host in ("mac-pro", "mac-air", "nuc", "agentbox-box"):
                servers = settings.mcp_servers(host=host)
                mobile, chrome = servers["mobile"], servers["chrome-live"]
                self.assertEqual(mobile["args"], ["--prefix", "/tmp", "-y", "@mobilenext/mobile-mcp@1.0.21"])
                self.assertEqual(chrome["args"][3], "chrome-devtools-mcp@1.15.0")
                self.assertIn("--redactNetworkHeaders", chrome["args"])
                # A temporary browser of its own, never the user's running Chrome (agent-shoulder
                # drives the projects' Chromes).
                self.assertIn("--isolated", chrome["args"])
                for flag in chrome["args"]:
                    self.assertFalse(flag.startswith(("--autoConnect", "--auto-connect", "--experimentalIncludeAllPages",
                                                      "--browserUrl", "--browser-url", "--wsEndpoint", "--userDataDir")), flag)
                self.assertFalse(mobile["enabled"])
                # Scoped on every host: overrides can sit in tracked repo files (mcp.managed.json).
                self.assertEqual(mobile["projects"], ".agents/skills/mobile-testing")
                self.assertIn("firsttracks", mobile["repos"])
                if host.startswith("mac-"):
                    self.assertNotIn("enabled", chrome)
                else:
                    self.assertFalse(chrome["enabled"])


if __name__ == "__main__":
    unittest.main()
