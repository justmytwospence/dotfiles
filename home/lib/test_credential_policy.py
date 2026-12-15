"""Managed Claude and Pi credential boundaries, using synthetic fixtures only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
from agent_settings import merge_agent_settings

CLAUDE = ROOT / "private_dot_claude/settings.managed.json"
PI = ROOT / "private_dot_pi/private_agent/private_tool-gate.json.tmpl"
RETIRE = ROOT / ".chezmoitemplates/converge/retired.sh"


class CredentialPolicy(unittest.TestCase):
    def test_claude_merge(self):
        managed = json.loads(CLAUDE.read_text())
        live = {"permissions": {"allow": ["Bash(env:*)", "Bash(printenv:*)"],
                                "deny": ["Read(private.txt)", "Bash(env)", "Read(private.txt)", 3]},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other-hook"}]}]}}
        merged = merge_agent_settings(live, managed)
        permissions = merged["permissions"]
        self.assertNotIn("Bash(env:*)", permissions["allow"])
        self.assertNotIn("Bash(printenv:*)", permissions["allow"])
        self.assertEqual(permissions["deny"], managed["permissions"]["deny"] + ["Read(private.txt)"])
        self.assertEqual(merged["hooks"]["Stop"], live["hooks"]["Stop"])
        self.assertEqual(merge_agent_settings(merged, managed), merged)
        self.assertEqual(merge_agent_settings({}, managed)["permissions"]["deny"], managed["permissions"]["deny"])
        self.assertEqual(merge_agent_settings({"permissions": {"deny": None}}, managed)["permissions"]["deny"], managed["permissions"]["deny"])

    @unittest.skipUnless(shutil.which("chezmoi"), "chezmoi unavailable")
    def test_pi_render_all_hosts_and_rule_parser(self):
        rules = json.loads(CLAUDE.read_text())["permissions"]["deny"]
        paths = [".config/dotfiles/secrets.env", ".config/chezmoi/key.txt",
                 ".config/pi-sidebar/bluesky-app-password", ".npmrc", ".zshenv.local",
                 ".pi/agent/auth.json", ".pi/agent/mcp-auth.json", ".claude/.credentials.json",
                 ".codex/auth.json", ".aws/credentials", ".config/gh/hosts.yml", ".docker/config.json"]
        paths += [".ssh/" + name for name in ("github_ed25519", "nuc_ed25519", "google_compute_engine",
                                               "reports_publish", "agentbox_local", "id_ed25519", "id_rsa")]
        expected = ["Bash(env)", "Bash(printenv)", "Bash(export -p)", "Bash(declare -x)"]
        expected += ["Read(~/" + path + ")" for path in paths]
        self.assertEqual(rules, expected + ["Read(**/.env)", "Read(**/.env.local)"])
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.toml"
            for host in ("mac-pro", "mac-air", "nuc", "agentbox-box"):
                config.write_text('[data]\nhost = "' + host + '"\nrole = "pro"\nextras = ""\n')
                rendered = subprocess.check_output(["chezmoi", "--config", str(config), "--source", str(ROOT),
                                                    "execute-template", "--file", str(PI)], text=True)
                policy = json.loads(rendered)
                self.assertEqual(policy["permissions"]["deny"], rules[:-2])
                self.assertIs(policy["redactToolResults"], True)
                self.assertFalse(policy["persistence"]["userWritable"])
                self.assertTrue(policy["directories"]["enabled"])

    def test_retirement_fixture(self):
        text = RETIRE.read_text()
        start = text.index('# 2026-12-15:')
        end = text.index('\n{{- if hasPrefix', start)
        script = 'check() {\n' + text[start:end] + '\n}\ncheck\n'
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = dict(os.environ, HOME=tmp)
            def run():
                return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
            self.assertEqual(run().returncode, 0)
            target = home / '.claude/settings.json'
            target.parent.mkdir()
            target.write_text(json.dumps({"permissions": {"allow": ["Bash(git status:*)"]}}))
            self.assertEqual(run().returncode, 0)
            for bad in ("Bash(env:*)", "Bash(printenv:*)"):
                target.write_text(json.dumps({"permissions": {"allow": [bad]}}))
                result = run()
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(bad, result.stderr)
            target.write_text('{')
            self.assertNotEqual(run().returncode, 0)


if __name__ == '__main__':
    unittest.main()
