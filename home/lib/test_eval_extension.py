"""Exercise /eval offline with a synthetic UI and runner."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HOME = Path(__file__).resolve().parents[1]
EXT = HOME / "private_dot_pi/private_agent/extensions/eval.ts"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node required")
class EvalExtensionTests(unittest.TestCase):
    def test_confirmation_and_runner_preflight(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "Projects/pi-plugins"
            repo.mkdir(parents=True)
            (repo / "package.json").write_text("{}")
            bindir = root / "bin"
            bindir.mkdir()
            npm = bindir / "npm"
            npm.write_text('''#!/usr/bin/env node
const fs = require('fs');
fs.appendFileSync(process.env.CALLS, JSON.stringify({args: process.argv.slice(2), seed: process.env.EVAL_SEED, key: !!process.env.TYPESAFE_API_KEY}) + '\\n');
const args = process.argv.slice(2);
if (args.includes('--list')) console.log(JSON.stringify([{id:'demo',title:'Demo',package:'pi-demo',kind:'cases'}]));
else if (args.includes('--dry')) console.log(JSON.stringify({seed:42,sessions:[],targets:{demo:{kind:'cases',calls:1}},totalCalls:1,estimate:{usd:{low:0.1,high:0.2},note:'fixture'}}));
else if (args.includes('--last')) console.log(JSON.stringify({targets:{}}));
else console.log(JSON.stringify({skipped:true,reason:'no provider',targets:{}}));
''')
            npm.chmod(0o755)
            harness = root / "harness.mjs"
            harness.write_text('''
const {default: extension} = await import(process.env.EXT);
let handler; const messages=[]; const notices=[];
extension({registerCommand(_name, spec) { handler=spec.handler; }, sendMessage(m) { messages.push(m.content); }});
const mode=process.argv[2];
const ctx={hasUI:mode !== 'no-ui',ui:{notify(m){notices.push(m)},select:async()=>mode === 'run' ? 'Run it' : 'Cancel',setStatus(){}}};
await handler('demo',ctx);
if (mode === 'run') {
  const deadline=Date.now()+5000;
  while (!messages.length && Date.now()<deadline) await new Promise(r=>setTimeout(r,10));
}
console.log(JSON.stringify({messages,notices}));
''')
            env = dict(os.environ, HOME=temp, PATH=f"{bindir}:{os.environ['PATH']}", EXT=EXT.as_uri(), CALLS=str(root / "calls"))
            for key in ("TYPESAFE_API_KEY", "NODE_OPTIONS", "PI_CODING_AGENT_DIR"):
                env.pop(key, None)
            for mode in ("cancel", "no-ui", "run"):
                (root / "calls").unlink(missing_ok=True)
                result = subprocess.run([NODE, "--experimental-strip-types", str(harness), mode], env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                output = json.loads(result.stdout)
                calls = [json.loads(line) for line in (root / "calls").read_text().splitlines()]
                self.assertTrue(all(not call["key"] for call in calls))
                live = [call for call in calls if not any(flag in call["args"] for flag in ("--list", "--dry", "--last"))]
                if mode == "run":
                    self.assertEqual(len(live), 1)
                    self.assertEqual(live[0]["seed"], "42")
                    self.assertIn("Skipped: no provider", output["messages"][0])
                else:
                    self.assertFalse(live)
                    self.assertIn("cancelled" if mode == "cancel" else "Needs an interactive", " ".join(output["notices"]))


if __name__ == "__main__":
    unittest.main()
