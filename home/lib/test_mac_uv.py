"""Standalone macOS uv bootstrap tests; never touch the user's installation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHEZMOI = shutil.which("chezmoi")
WRAPPER = ROOT / ".chezmoiscripts/run_onchange_before_05-mac-uv.sh.tmpl"
PIN = "0.13.15"


@unittest.skipUnless(CHEZMOI, "chezmoi is not installed")
class MacUv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.config = self.base / "config.toml"
        self.config.write_text('[data]\nhost = "mac-pro"\nrole = "pro"\nextras = ""\n')
        self.env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                        PATH=f"{self.bin}:{os.environ['PATH']}", TEST_BASE=str(self.base))
        self.mock("codesign", '''#!/bin/sh
case "$*" in *"anchor apple generic"*"certificate leaf[subject.OU]"*"2DC432GLL2"*"1.2.840.113635.100.6.1.13"*"1.2.840.113635.100.6.2.6"*) ;; *) exit 1;; esac
case "$*" in *'identifier "sh.astral.uv"'*|*'identifier "sh.astral.uvx"'*) ;; *) exit 1;; esac
[ "${BAD_SIGNATURE:-}" != 1 ] && grep -q VENDOR "${@: -1}"
'''.replace('${@: -1}', '"$(eval "printf \'%s\' \\${$#}")"'))
        self.mock("curl", '#!/bin/sh\nprintf called > "$TEST_BASE/downloaded"\ncp "$TEST_BASE/installer" "$4"\n')
        self.mock("shasum", '#!/bin/sh\n[ "${BAD_CHECKSUM:-}" != 1 ] || { echo bad; exit; }\necho "5a0906a450d34d1fe2a5436538ca85129d0bd906a358aad064e0a4936ea4c277  $3"\n')
        (self.base / "installer").write_text('''#!/bin/sh
[ "$UV_NO_MODIFY_PATH" = 1 ] && [ -z "${UV_UNMANAGED_INSTALL:-}" ] || exit 1
mkdir -p "$UV_INSTALL_DIR" "$XDG_CONFIG_HOME/uv"
for name in uv uvx; do
    printf '#!/bin/sh\\n# VENDOR\\necho "%s 0.13.15"\\n' "$name" > "$UV_INSTALL_DIR/$name"
    chmod +x "$UV_INSTALL_DIR/$name"
done
python3 -c 'import json,os; json.dump({"install_prefix":os.environ["UV_INSTALL_DIR"],"install_layout":"flat","binaries":["uv","uvx"],"source":{"owner":"astral-sh","name":"uv","app_name":"uv","release_type":"github"},"version":"0.13.15"},open(os.environ["XDG_CONFIG_HOME"]+"/uv/uv-receipt.json","w"))'
''')

    def mock(self, name, body):
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)

    def render(self, host="mac-pro"):
        return subprocess.check_output([CHEZMOI, "--config", str(self.config), "--source", str(ROOT),
                                        "--override-data", json.dumps({"host": host}),
                                        "execute-template", "--file", str(WRAPPER)], text=True)

    def run_converge(self, **env):
        script = self.base / "converge.sh"
        script.write_text(self.render())
        subprocess.run(["/bin/bash", "-n", str(script)], check=True)
        return subprocess.run(["/bin/bash", str(script)], env=self.env | env, capture_output=True, text=True)

    def run_ready(self):
        script = self.base / "ready.sh"
        verifier = subprocess.check_output(
            [CHEZMOI, "--config", str(self.config), "--source", str(ROOT),
             "execute-template", "--file", str(ROOT / ".chezmoitemplates/converge/mac-uv-verify.sh")],
            text=True,
        )
        script.write_text(verifier + "\nmac_uv_ready\n")
        subprocess.run(["/bin/bash", "-n", str(script)], check=True)
        return subprocess.run(["/bin/bash", str(script)], env=self.env, capture_output=True, text=True)

    def binary(self, name, version=PIN, signed=True):
        path = self.home / ".local/bin" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\n# {"VENDOR" if signed else "UNKNOWN"}\necho "{name} {version}"\n')
        path.chmod(0o755)
        return path

    def receipt(self, version=PIN):
        path = self.home / ".config/uv/uv-receipt.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"install_prefix": str(self.home / ".local/bin"), "install_layout": "flat",
                                   "binaries": ["uv", "uvx"], "version": version,
                                   "source": {"owner": "astral-sh", "name": "uv", "app_name": "uv", "release_type": "github"}}))

    def test_host_scope_and_order(self):
        for host in ("mac-pro", "mac-air"):
            self.assertIn("run converge_mac_uv", self.render(host))
        for host in ("nuc", "agentbox-box"):
            self.assertFalse(self.render(host).strip())
        names = sorted(p.name for p in (ROOT / ".chezmoiscripts").glob("run_onchange_before_*.tmpl"))
        self.assertLess(names.index("run_onchange_before_00-bootstrap.sh.tmpl"), names.index(WRAPPER.name))
        self.assertTrue((ROOT / ".chezmoiscripts/run_onchange_after_00-retired.sh.tmpl").exists())
        self.assertTrue((ROOT / ".chezmoiscripts/run_onchange_after_10-brew-bundle.sh.tmpl").exists())

    def test_ready_requires_signed_matching_binaries_and_receipt(self):
        for name in ("uv", "uvx"):
            self.binary(name)
        self.receipt()
        self.assertEqual(self.run_ready().returncode, 0)
        (self.base / "downloaded").unlink(missing_ok=True)
        self.binary("uvx", "0.13.14")
        self.assertNotEqual(self.run_ready().returncode, 0)
        self.binary("uvx")
        self.receipt("0.13.14")
        self.assertNotEqual(self.run_ready().returncode, 0)
        self.assertFalse((self.base / "downloaded").exists())

    def test_first_install_and_silent_noop(self):
        result = self.run_converge()
        self.assertEqual(result.returncode, 0, result.stderr)
        (self.base / "downloaded").unlink()
        result = self.run_converge()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse((self.base / "downloaded").exists())

    def test_older_official_repaired(self):
        for name in ("uv", "uvx"):
            self.binary(name, "0.9.5")
        self.receipt("0.8.0")
        result = self.run_converge()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.base / "downloaded").exists())

    def test_unknown_and_bad_checksum_preserve_files(self):
        path = self.binary("uv", signed=False)
        before = path.read_bytes()
        self.assertNotEqual(self.run_converge().returncode, 0)
        self.assertEqual(path.read_bytes(), before)
        path.unlink()
        self.assertNotEqual(self.run_converge(BAD_CHECKSUM="1").returncode, 0)
        self.assertFalse(path.exists())

    def test_newer_never_downgraded(self):
        path = self.binary("uv", "0.99.0")
        self.binary("uvx", "0.99.0")
        self.receipt("0.99.0")
        self.assertEqual(self.run_converge().returncode, 0)
        (self.home / ".config/uv/uv-receipt.json").unlink()
        before = path.read_bytes()
        result = self.run_converge()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("without downgrading", result.stderr)
        self.assertEqual(before, path.read_bytes())
        self.assertFalse((self.base / "downloaded").exists())

    def test_post_install_signature_and_receipt_fail(self):
        result = self.run_converge(BAD_SIGNATURE="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("signature verification", result.stderr)
        for name in ("uv", "uvx"):
            (self.home / ".local/bin" / name).unlink()
        installer = self.base / "installer"
        installer.write_text(installer.read_text() + '\nrm "$XDG_CONFIG_HOME/uv/uv-receipt.json"\n')
        result = self.run_converge()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("receipt is invalid", result.stderr)


if __name__ == "__main__":
    unittest.main()
