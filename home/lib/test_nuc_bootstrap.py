"""The bootstrap script per OS: a NUC on NixOS gets no apt section; temporary config only."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHEZMOI = shutil.which("chezmoi")
SCRIPT = ROOT / ".chezmoiscripts/run_onchange_before_00-bootstrap.sh.tmpl"


@unittest.skipUnless(CHEZMOI, "chezmoi is not installed")
class NucBootstrap(unittest.TestCase):
    def render(self, host, os_id):
        """Render for a host; os_id stands in for /etc/os-release's ID ("" where there is none)."""
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "chezmoi.toml"
            config.write_text('[data]\nhost = %s\nrole = "pro"\nextras = ""\n' % json.dumps(host))
            override = {"chezmoi": {"osRelease": {"id": os_id}}}
            script = subprocess.check_output([
                CHEZMOI, "--config", str(config), "--source", str(ROOT),
                "--override-data", json.dumps(override), "execute-template", "--file", str(SCRIPT),
            ], text=True)
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)
        return script

    def test_debian_nuc_installs_with_apt_and_nodesource(self):
        script = self.render("nuc", "debian")
        self.assertIn("apt-get", script)
        self.assertIn("nodesource", script)

    def test_nixos_nuc_renders_nothing(self):
        self.assertEqual(self.render("nuc", "nixos").strip(), "")  # chezmoi skips a blank script

    def test_macs_keep_their_bootstrap(self):
        for host in ("mac-pro", "mac-air"):
            with self.subTest(host=host):
                script = self.render(host, "")
                self.assertIn("xcode-select", script)
                self.assertNotIn("apt-get", script)

    def test_box_installs_with_apt_whatever_the_os(self):
        for os_id in ("debian", "nixos"):
            with self.subTest(os_id=os_id):
                script = self.render("agentbox-box", os_id)
                self.assertIn("apt-get", script)
                self.assertNotIn("nodesource", script)


if __name__ == "__main__":
    unittest.main()
