import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'raycast-scripts/executable_restart-local-service.sh.tmpl'


class SyncthingControlsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = pathlib.Path(self.tmp.name)
        self.config = self.home / 'Library/Application Support/Syncthing/config.xml'
        self.config.parent.mkdir(parents=True)
        self.config.write_text('<configuration><gui><apikey>fixture-secret</apikey></gui></configuration>')
        source = SCRIPT.read_text()
        self.python = source.split("/usr/bin/python3 - <<'PY'\n", 1)[1].split('\nPY\n', 1)[0]

    def run_python(self, fail=False):
        # Inject a fake urlopen before executing the exact embedded program.
        harness = '''import os, pathlib, sys, urllib.request, xml.etree.ElementTree as ET
key = ET.parse(pathlib.Path(os.environ['HOME']) / 'Library/Application Support/Syncthing/config.xml').findtext('./gui/apikey')
class Response:
 def __enter__(self): return self
 def __exit__(self, *args): pass
def fake(req, timeout):
 assert req.full_url == 'http://127.0.0.1:8384/rest/system/restart'
 assert req.method == 'POST' and req.data == b'' and timeout == 5
 assert req.get_header('X-api-key') == key
 assert key not in repr(sys.argv)
 if FAIL: raise OSError(key)
 return Response()
urllib.request.urlopen = fake
exec(PROGRAM)
'''.replace('FAIL', repr(fail)).replace('PROGRAM', repr(self.python))
        return subprocess.run(['/usr/bin/python3', '-c', harness], env={**os.environ, 'HOME': str(self.home)}, capture_output=True, text=True)

    def test_restart_success(self):
        result = self.run_python()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Restarted Syncthing', result.stdout)
        self.assertNotIn('fixture-secret', result.stdout + result.stderr)

    def test_restart_failure(self):
        result = self.run_python(True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('current owner', result.stderr)
        self.assertNotIn('fixture-secret', result.stdout + result.stderr)

    def test_missing_config(self):
        self.config.unlink()
        result = self.run_python()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('config', result.stderr)
        self.assertNotIn('fixture-secret', result.stdout + result.stderr)

    def test_other_service_uses_launchctl(self):
        bin_dir = self.home / 'bin'
        bin_dir.mkdir()
        launchctl = bin_dir / 'launchctl'
        launchctl.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$HOME/args"\n')
        launchctl.chmod(0o755)
        # Metadata is a shell comment, so template directives there need no rendering.
        result = subprocess.run(['/bin/bash', str(SCRIPT), 'com.example.service'],
                                env={**os.environ, 'HOME': str(self.home), 'PATH': f'{bin_dir}:/usr/bin:/bin'},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / 'args').read_text().splitlines(),
                         ['kickstart', '-k', f'gui/{os.getuid()}/com.example.service'])


if __name__ == '__main__':
    unittest.main()
