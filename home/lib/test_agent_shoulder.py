"""agent-shoulder (dot_local/bin/executable_agent-shoulder): fakes for git layouts, Chrome,
shoulder and the NUC's socket, temporary homes, no live browser. Live checks are
bin/smoke-agent-shoulder."""
import contextlib
import http.client
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import shutil
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "dot_local/bin/executable_agent-shoulder"
CHEZMOI = shutil.which("chezmoi")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null",
       "-c", "init.defaultBranch=main", "-c", "protocol.file.allow=always"]
CODE = "fakecode1234"


def load():
    spec = importlib.util.spec_from_loader("agent_shoulder", importlib.machinery.SourceFileLoader("agent_shoulder", str(HELPER)))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


AS = load()

# Runs the helper in its own process with the test's paths: main(argv) after setting module attributes.
LAUNCH = r"""
import importlib.machinery, importlib.util, json, os, sys
spec = importlib.util.spec_from_loader("agent_shoulder", importlib.machinery.SourceFileLoader("agent_shoulder", sys.argv[1]))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
for k, v in json.loads(sys.argv[2]).items():
    setattr(m, k, v)
if os.environ.get("FAKE_OWNS"):  # the fake Chrome is a script, not the Chrome binary ps would show
    m.owns = lambda pid, profile: True
sys.exit(m.main(sys.argv[3:]))
"""

# `shoulder __serve DIR`: a private control socket (pick a tab, share it, quit) and, once shared, the
# agent API on a port. The tabs are the fake Chrome's (its /fake/ endpoints), as shoulder's are Chrome's.
FAKE_SHOULDER = r"""#!/usr/bin/env python3
import http.server, json, os, signal, socketserver, stat, sys, threading, time, urllib.parse, urllib.request
log = os.environ["FAKE_LOG"]
mode = os.environ.get("FAKE_SHARE_MODE")
code = "fakecode1234"
calls = {"state": 0}
tabs = []  # {"id", "page", "opened_by"}
now = {"tab": None}
def note(**kw):
    with open(log, "a") as f:
        f.write(json.dumps(kw) + "\n")
directory = sys.argv[2]
config = os.path.join(directory, "config.json")
note(argv=sys.argv[1:], env={k: v for k, v in os.environ.items() if k.startswith("SHOULDER")},
     config=json.load(open(config)), modes=[stat.S_IMODE(os.stat(p).st_mode) for p in (directory, config)])
if mode == "die":
    sys.exit(3)
if mode == "nosock":
    time.sleep(60)
def chrome(path, method="GET"):
    port = open(os.path.join(os.environ["SHOULDER_CHROME_DIR"], "DevToolsActivePort")).read().split()[0]
    try:
        return json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%s%s" % (port, path), method=method)).read())
    except urllib.error.HTTPError:
        return None
def share(page, opened_by=None):
    tabs.append({"id": "t%d" % (len(tabs) + 1), "page": page, "opened_by": opened_by})
    now["tab"] = tabs[-1]
def listing():
    urls = {p["targetId"]: p["url"] for p in chrome("/fake/model")["pages"]}
    tab_file = os.environ.get("FAKE_TAB_FILE")
    out = []
    for t in tabs:
        if t["page"] in urls:
            url = open(tab_file).read().strip() if tab_file and t["id"] == "t1" else urls[t["page"]]
            out.append(dict({"id": t["id"], "url": url}, **({"current": True} if t is now["tab"] else {}),
                            **({"opened_by": t["opened_by"]} if t["opened_by"] else {})))
    return out
class Quiet(http.server.BaseHTTPRequestHandler):
    def reply(self, status, body, kind="text/plain"):
        self.send_response(status); self.send_header("Content-Type", kind)
        if self.path.endswith("screenshot"):
            self.send_header("X-Shoulder-Note", "pixels for " + code)
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a):
        pass
class Agent(Quiet):
    def do_GET(self):
        if not self.path.startswith("/" + code + "/"):
            return self.reply(404, b"no")
        rest = self.path[len(code) + 2:]
        if rest == "state":
            calls["state"] += 1
            note(state=calls["state"])
            shared = calls["state"] > int(os.environ.get("FAKE_UNSHARED") or 0)
            return self.reply(200, json.dumps({"shared": shared, "tabs": listing() if shared else []}).encode(), "application/json")
        if rest == "screenshot":
            return self.reply(200, b"\xff\xd8jpeg", "image/jpeg")
        if rest == "page":
            return self.reply(200, ("see http://127.0.0.1:%d/%s/ and %s" % (port, code, code)).encode())
        return self.reply(400, ("bad request for %s" % code).encode())
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        rest, _, query = self.path[len(code) + 2:].partition("?")
        note(post=self.path[len(code) + 2:], body=body)
        tab = dict(urllib.parse.parse_qsl(query)).get("tab")
        t = next((t for t in tabs if t["id"] == tab), None) if tab else now["tab"]
        if rest == "navigate":
            chrome("/fake/navigate?page=%s&url=%s" % (t["page"], urllib.parse.quote(body, safe="")))
        elif rest == "focus":
            if os.environ.get("FAKE_FOCUS_FAILS"):
                return self.reply(404, b"no tabs are shared now")
            now["tab"] = t
            chrome("/fake/activate?page=" + t["page"])
        elif rest == "open":
            share(chrome("/json/new?" + body, "PUT")["id"], "agent")
        elif rest == "close":
            if not t["opened_by"]:
                return self.reply(403, b"the person's own tab")
            chrome("/fake/close?page=" + t["page"])
        self.reply(200, b"done " + body.encode())
class Control(Quiet):
    def do_POST(self):
        path, _, query = self.path.partition("?")
        q = dict(urllib.parse.parse_qsl(query))
        note(ctl=path, query=q)
        if path == "/ctl/browser":
            if mode == "choose":
                return self.reply(200, json.dumps({"choose": [{"id": "x", "title": "private " + code}]}).encode())
            if mode == "refuse":
                return self.reply(409, ("no such tab " + code).encode())
            page = next((p["targetId"] for p in chrome("/fake/model")["pages"] if p["tab"] == q["pick"]), None)
            if q["tabs"] != "pick" or q["dir"] != os.environ["SHOULDER_CHROME_DIR"] or not page:
                return self.reply(409, b"that tab isn't one of the profile's tabs any more")
            share(page)
            return self.reply(200, json.dumps({"label": "Chrome", "tabs": listing()}).encode())
        if path == "/ctl/share":
            return self.reply(200, json.dumps({"paste": "curl -s http://127.0.0.1:%d/%s/" % (port, code)}).encode())
        if path == "/ctl/quit":
            self.reply(200, b"")
            note(quit=True)
            os._exit(0)
class Unix(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    def get_request(self):
        return super().get_request()[0], ("local", 0)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Agent)
port = srv.server_address[1]
def term(*a):
    note(terminated=True)
    os._exit(0)
signal.signal(signal.SIGTERM, term)
exit_after = float(os.environ.get("FAKE_EXIT_AFTER") or 0)
if exit_after:
    threading.Timer(exit_after, lambda: (note(exited=True), os._exit(3))).start()
threading.Thread(target=srv.serve_forever, daemon=True).start()
Unix(os.path.join(directory, "sock"), Control).serve_forever()
"""

# The login helper (node agent-shoulder-login.mjs prepare) stand-in: run as a script, it records
# what it was given, waits and prints the status in $HOME/fake-login.json (its environment holds
# HOME and PATH only, as the real one's does).
FAKE_LOGIN = r"""
import json, os, sys, time
home = os.environ["HOME"]
config = json.load(open(os.path.join(home, "fake-login.json")))
with open(os.path.join(home, "fake-login.log"), "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "context": json.loads(sys.stdin.read()), "env": sorted(os.environ),
                        "pid": os.getpid()}) + "\n")
time.sleep(config.get("delay", 0))
print(config.get("status", "submitted"), flush=True)
"""

FAKE_CHROME = r"""#!/usr/bin/env python3
import http.server, json, os, sys, time, uuid
profile = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--user-data-dir="))
with open(os.environ["FAKE_CHROME_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if os.environ.get("FAKE_CHROME_MODE") == "hang":
    time.sleep(60)
    sys.exit(0)
path = "/devtools/browser/" + uuid.uuid4().hex
# A browser model for the CDP calls agent-shoulder makes: windows of pages (each the page target of a
# tab target with another id), the window used last, and how often anything came to the front.
import base64, hashlib, threading, urllib.parse
model = {"pages": [], "last": None, "next": 1, "raised": 0}
lock_model = threading.Lock()
def add_page(url, window=None):
    model["next"] += 1
    if model["last"] is None:
        model["last"] = window or 1
    p = {"targetId": "P%04d" % model["next"], "tab": "T%04d" % model["next"], "type": "page", "url": url,
         "window": window or model["last"]}
    model["pages"].append(p)
    return p
def raise_window(p):
    model["last"] = p["window"]
    model["raised"] += 1
if "--no-startup-window" not in sys.argv:
    add_page("about:blank")
def cdp(method, params):
    pages = model["pages"]
    tid = params.get("targetId")
    p = next((p for p in pages if tid in (p["targetId"], p["tab"])), None)
    if method == "Target.createTarget":
        if os.environ.get("FAKE_NO_WINDOW"):
            return None
        window = None
        if params.get("newWindow"):
            model["next"] += 1
            window = model["next"]
        p = add_page(params.get("url", ""), window)
        if not params.get("background"):
            raise_window(p)
        return {"targetId": p["tab"] if params.get("forTab") else p["targetId"]}
    if method == "Target.getTargets":
        return {"targetInfos": [{k: p[k] for k in ("targetId", "type", "url")} for p in pages]}
    if p is None:
        return None
    if method == "Target.getTargetInfo":
        return {"targetInfo": {"targetId": tid}}
    if method == "Browser.getWindowForTarget":
        return {"windowId": p["window"]}
    if method == "Target.activateTarget":
        raise_window(p)
        return {}
    if method == "Target.closeTarget":
        pages.remove(p)
        return {"success": True}
    return None
def ws_serve(handler):
    key = handler.headers["Sec-WebSocket-Key"]
    accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
    handler.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         "Sec-WebSocket-Accept: %s\r\n\r\n" % accept).encode())
    handler.wfile.flush()
    rf = handler.rfile
    while True:
        head = rf.read(2)
        if len(head) < 2:
            return
        n = head[1] & 0x7F
        if n == 126:
            n = int.from_bytes(rf.read(2), "big")
        elif n == 127:
            n = int.from_bytes(rf.read(8), "big")
        mask = rf.read(4)
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(rf.read(n)))
        if head[0] & 0x0F == 8:
            return
        msg = json.loads(data)
        with lock_model:
            result = cdp(msg["method"], msg.get("params") or {})
        with open(os.environ["FAKE_CHROME_LOG"] + ".cdp", "a") as f:
            f.write(json.dumps([msg["method"], msg.get("params") or {}]) + "\n")
        reply = {"id": msg["id"], "result": result} if result is not None else {"id": msg["id"], "error": {"message": "no"}}
        out = json.dumps(reply).encode()
        frame = bytes([0x81]) + (bytes([len(out)]) if len(out) < 126 else bytes([126]) + len(out).to_bytes(2, "big"))
        handler.wfile.write(frame + out)
        handler.wfile.flush()
class H(http.server.BaseHTTPRequestHandler):
    def reply(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.headers.get("Upgrade", "").lower() == "websocket":
            self.close_connection = True
            return ws_serve(self)
        if not self.path.startswith("/fake/"):
            return self.reply({"webSocketDebuggerUrl": "ws://127.0.0.1:%d%s" % (port, path)})
        # What shoulder does over its own connection, and what the tests look at.
        verb, _, query = self.path[len("/fake/"):].partition("?")
        q = dict(urllib.parse.parse_qsl(query))
        with lock_model:
            p = next((p for p in model["pages"] if p["targetId"] == q.get("page")), None)
            if verb == "add":
                p = add_page(q["url"], int(q["window"]))
            elif verb == "navigate":
                p["url"] = q["url"]
            elif verb == "activate":
                raise_window(p)
            elif verb == "close":
                model["pages"].remove(p)
            self.reply(model)
    def do_PUT(self):
        with lock_model:
            p = add_page(self.path.partition("?")[2])
            raise_window(p)
        self.reply({"id": p["targetId"], "type": "page"})
    def log_message(self, *a):
        pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
port = srv.server_address[1]
lock = os.path.join(profile, "SingletonLock")
if os.path.lexists(lock):
    os.unlink(lock)
os.symlink("host-%d" % os.getpid(), lock)
with open(os.path.join(profile, "DevToolsActivePort"), "w") as f:
    f.write("%d\n%s\n" % (port, path))
srv.serve_forever()
"""


def git(*args, cwd):
    subprocess.run(GIT + list(args), cwd=cwd, check=True, capture_output=True)


def make_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    git("init", "-q", cwd=path)
    (path / "f").write_text("x")
    git("add", "f", cwd=path)
    git("commit", "-q", "--no-verify", "--no-gpg-sign", "-m", "chore: init", cwd=path)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        # Short paths: macOS caps a Unix socket path at 104 bytes.
        self.base = Path(tempfile.mkdtemp(prefix="as", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)
        self.home = self.base / "h"
        self.home.mkdir()
        self.paths = {
            "HOME": str(self.home),
            "STATE_ROOT": str(self.home / ".cache/agent-shoulder"),
            "SHOULDER_SESSIONS": str(self.home / "Library/Caches/shoulder"),
            "PROFILE_ROOT": str(self.home / "Library/Application Support/Agent Shoulder/profiles"),
            "PROJECTS": str(self.home / "Projects"),
            "SHOULDER": str(self.base / "shoulder"),
            "CHROME": str(self.base / "chrome"),
        }
        for name, value in self.paths.items():
            patcher = mock.patch.object(AS, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.log = self.base / "fake.log"
        for name, body in (("shoulder", FAKE_SHOULDER), ("chrome", FAKE_CHROME)):
            (self.base / name).write_text(body)
            (self.base / name).chmod(0o755)
        self.env = dict(os.environ, FAKE_LOG=str(self.log), FAKE_CHROME_LOG=str(self.base / "chrome.log"),
                        SHOULDER_DEBUG="1", HOME=str(self.home),
                        FAKE_OWNS="1")
        self.procs = []
        self.addCleanup(self.quit_chrome)
        self.addCleanup(self.reap)

    def quit_chrome(self):
        """The agent Chrome outlives its sessions."""
        for lock in [*Path(self.paths["PROFILE_ROOT"]).glob("*/SingletonLock"),
                     *Path(self.paths["STATE_ROOT"]).glob("*/profile/SingletonLock")]:
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(os.readlink(lock).rpartition("-")[2]), 9)

    def fake_chrome(self, path="model"):
        """The fake agent Chrome's model, after what path asks of it."""
        words = (Path(self.paths["PROFILE_ROOT"]) / "agent" / "DevToolsActivePort").read_text().split()
        conn = http.client.HTTPConnection("127.0.0.1", int(words[0]), timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/fake/" + path)
        return json.loads(conn.getresponse().read())

    def pages(self):
        return self.fake_chrome()["pages"]

    def in_window(self, window):
        return [p["url"] for p in self.pages() if p["window"] == window]

    def cdp_calls(self, method):
        log = Path(str(self.base / "chrome.log") + ".cdp")
        calls = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
        return [params for name, params in calls if name == method]

    def session_state(self, sid):
        return json.loads((Path(self.paths["STATE_ROOT"]) / sid / "state.json").read_text())

    def reap(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait(5)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream:
                    stream.close()

    def launch(self, *argv, cwd, extra=None, env=None, stdin=None):
        attrs = dict(self.paths, **(extra or {}))
        proc = subprocess.Popen([sys.executable, "-c", LAUNCH, str(HELPER), json.dumps(attrs), *argv], cwd=cwd,
                                env=dict(self.env, **(env or {})), stdin=stdin or subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.procs.append(proc)
        return proc

    def run_helper(self, *argv, cwd, body=None, extra=None):
        proc = self.launch(*argv, cwd=cwd, extra=extra, stdin=subprocess.PIPE)
        out, err = proc.communicate(body, timeout=30)
        return proc.returncode, out, err.decode()

    def notes(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def wait_for(self, predicate, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.05)
        return False


class Projects(Base):
    def test_keys_for_checkouts_worktrees_submodules_and_scratch(self):
        projects = self.home / "Projects"
        main = make_repo(projects / "demo")
        git("worktree", "add", "-q", str(main / ".worktrees/topic"), "-b", "topic", cwd=main)
        (main / "sub-dir").mkdir()
        self.assertEqual(AS.project_key(str(main)), "project-demo")
        self.assertEqual(AS.project_key(str(main / "sub-dir")), "project-demo")
        self.assertEqual(AS.project_key(str(main / ".worktrees/topic")), "project-demo")
        other = make_repo(self.base / "elsewhere/demo")
        key = AS.project_key(str(other))
        self.assertRegex(key, r"^repo-[0-9a-f]{16}$")
        self.assertEqual(key, AS.project_key(str(other)))
        self.assertNotEqual(key, AS.project_key(str(make_repo(self.base / "elsewhere/demo2"))))
        lib = make_repo(self.base / "lib")
        git("submodule", "add", "-q", str(lib), "vendored", cwd=main)
        sub = AS.project_key(str(main / "vendored"))
        self.assertRegex(sub, r"^repo-")
        self.assertNotEqual(sub, AS.project_key(str(lib)))
        self.assertEqual(AS.project_key(str(make_repo(projects / "bad name"))), AS.project_key(str(projects / "bad name")))
        self.assertRegex(AS.project_key(str(projects / "bad name")), r"^repo-")
        plain = self.base / "plain"
        plain.mkdir()
        self.assertIsNone(AS.project_key(str(plain)))
        # A checkout cannot pick another project through git's environment.
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}):
            self.assertIsNone(AS.project_key(str(plain)))


class Validation(Base):
    def test_endpoints(self):
        self.assertEqual(AS.split_endpoint("GET", "state"), "state")
        self.assertEqual(AS.split_endpoint("GET", "wait?text=Sign+in&timeout=30"), "wait?text=Sign+in&timeout=30")
        self.assertEqual(AS.split_endpoint("GET", "html?selector=%23main"), "html?selector=%23main")
        self.assertEqual(AS.split_endpoint("POST", "click?x=10&y=20"), "click?x=10&y=20")
        for method, endpoint in (("GET", ""), ("GET", "/"), ("GET", "../ctl/quit"), ("GET", "ctl/quit"),
                                 ("POST", "quit"), ("GET", "navigate"), ("POST", "state"), ("GET", "state#x"),
                                 ("GET", "page%2f"), ("GET", "http://evil/"), ("GET", "wait?text=a b"),
                                 ("GET", "state\n"), ("GET", "wait?a&&b"), ("GET", "Page")):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(AS.Fail):
                    AS.split_endpoint(method, endpoint)

    def test_share_line_and_redaction(self):
        self.assertEqual(AS.parse_paste("curl -s http://127.0.0.1:4321/abcDEF12_-/\n"), (4321, "abcDEF12_-"))
        for line in ("", "curl -s http://0.0.0.0:1/abcdefgh/", "curl -s http://127.0.0.1:1/abcdefgh/ ; rm",
                     "curl -s --unix-socket /x http://shoulder/abcdefgh/", "curl -s http://127.0.0.1:1/ab/"):
            self.assertIsNone(AS.parse_paste(line))
        text = AS.redact("go to http://127.0.0.1:99/secretcode99/page or secretcode99", "secretcode99", 99)
        self.assertNotIn("secretcode99", text)
        self.assertNotIn("127.0.0.1:99", text)
        self.assertNotIn("secret", AS.redact("http://127.0.0.1:5/secretcode55/x"))

    def test_resolve_answers(self):
        sid = "a" * 32
        good = json.dumps({"project": "project-demo", "socket": "/home/spencer/.cache/agent-shoulder/%s/s.sock" % sid})
        self.assertEqual(AS.parse_resolve(good, sid)[0], "project-demo")
        self.assertEqual(AS.parse_resolve(json.dumps({"project": "scratch-" + sid, "socket": json.loads(good)["socket"]}), sid)[0],
                         "scratch-" + sid)
        bad = [
            "not json",
            json.dumps({"project": "project-demo"}),
            json.dumps({"project": "../x", "socket": json.loads(good)["socket"]}),
            json.dumps({"project": "scratch-" + "b" * 32, "socket": json.loads(good)["socket"]}),
            json.dumps({"project": "project-demo", "socket": "/home/spencer/.cache/agent-shoulder/%s/s.sock" % ("b" * 32)}),
            json.dumps({"project": "project-demo", "socket": "/tmp/x.sock"}),
            json.dumps({"project": "project-demo", "socket": "/home/spencer/.cache/agent-shoulder/%s/s.sock;id" % sid}),
            json.dumps({"project": "project-demo", "socket": "/home/" + "u" * 33 + "/.cache/agent-shoulder/%s/s.sock" % sid}),
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(AS.Fail):
                    AS.parse_resolve(text, sid)

    def test_argv_and_environment(self):
        sid = "c" * 32
        self.assertEqual(AS.shoulder_argv("/s/agent-1"), [AS.SHOULDER, "__serve", "/s/agent-1"])
        # Commands to `nuc` get no configured forwards (~/.ssh/config.d/00-plain-keys); a share adds only its own.
        self.assertEqual(AS.ssh_receive_argv("/home/s/.cache/agent-shoulder/%s/s.sock" % sid, 4321, sid), [
            "ssh", "-T", "-R", "/home/s/.cache/agent-shoulder/%s/s.sock:127.0.0.1:4321" % sid, "nuc",
            "~/.local/bin/agent-shoulder receive " + sid])
        self.assertEqual(AS.ssh_resolve_argv(sid), ["ssh", "-T", "nuc", "~/.local/bin/agent-shoulder resolve " + sid])
        with mock.patch.dict(os.environ, {"SHOULDER_DEBUG": "1", "SHOULDER_CHROME": "/x", "KEEP": "1"}):
            env = AS.shoulder_env("/p")
        self.assertEqual({k: v for k, v in env.items() if k.startswith("SHOULDER")}, {"SHOULDER_CHROME_DIR": "/p"})
        self.assertEqual(env["KEEP"], "1")
        for sid in ("", "A" * 32, "a" * 31, "../" + "a" * 29, "a" * 33):
            with self.assertRaises(AS.Fail):
                AS.check_session(sid)


class PrivateState(Base):
    def test_state_files_and_directories(self):
        root = Path(AS.state_root())
        self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o700)
        d = root / ("d" * 32)
        d.mkdir(mode=0o700)
        AS.write_state(str(d), {"a": 1})
        self.assertEqual(stat.S_IMODE((d / "state.json").stat().st_mode), 0o600)
        self.assertEqual(AS.read_state(str(d)), {"a": 1})
        self.assertEqual([p.name for p in d.iterdir()], ["state.json"])
        (d / "state.json").chmod(0o644)
        with self.assertRaises(AS.Fail):
            AS.read_state(str(d))
        (d / "state.json").unlink()
        (d / "elsewhere.json").write_text("{}")
        (d / "state.json").symlink_to(d / "elsewhere.json")
        with self.assertRaises(AS.Fail):
            AS.read_state(str(d))
        target = self.base / "target"
        target.mkdir()
        link = self.base / "link"
        link.symlink_to(target)
        with self.assertRaises(AS.Fail):
            AS.private_dir(str(link))
        with mock.patch.object(AS, "PROFILE_ROOT", str(link)):
            with self.assertRaises(AS.Fail):
                AS.profile_for("project-demo", str(d))
        # Every project shares the one agent profile, so a sign-in is made once for all of them.
        self.assertEqual(AS.profile_for("project-a", str(d)), AS.profile_for("repo-" + "0" * 16, str(d)))
        self.assertEqual(AS.profile_for("project-a", str(d)), os.path.join(AS.PROFILE_ROOT, "agent"))
        self.assertTrue(AS.profile_for("scratch-" + "d" * 32, str(d)).startswith(str(d)))


BITWARDEN_MANIFEST = Path("External Extensions/nngceckbapebfimnlniiiahkandclblb.json")
BITWARDEN_PREFS = {"external_update_url": "https://clients2.google.com/service/update2/crx"}


class Bitwarden(Base):
    def provision(self, profile, project="project-demo", is_mac=True):
        with mock.patch.object(AS, "IS_MAC", is_mac), contextlib.redirect_stderr(io.StringIO()) as err:
            AS.ensure_bitwarden(str(profile), project)
        return err.getvalue()

    def test_persistent_profile_keeps_existing_entries_and_manifest(self):
        profile = self.base / "profile"
        path = profile / BITWARDEN_MANIFEST
        path.parent.mkdir(parents=True)
        other = path.with_name("other.json")
        other.write_text("{}")
        self.assertEqual(self.provision(profile), "")
        self.assertEqual(json.loads(path.read_text()), BITWARDEN_PREFS)
        before = path.stat()
        self.assertEqual(self.provision(profile), "")
        self.assertEqual((path.stat().st_ino, path.stat().st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertEqual(other.read_text(), "{}")

    def test_conflicting_manifest_and_symlinks_are_untouched(self):
        profile = self.base / "profile"
        path = profile / BITWARDEN_MANIFEST
        path.parent.mkdir(parents=True)
        path.write_text("{}")
        self.assertIn("could not provision Bitwarden", self.provision(profile))
        self.assertEqual(path.read_text(), "{}")
        path.unlink()
        target = self.base / "unrelated.json"
        target.write_text("{}")
        path.symlink_to(target)
        self.assertIn("could not provision Bitwarden", self.provision(profile))
        self.assertTrue(path.is_symlink())
        self.assertEqual(target.read_text(), "{}")
        path.unlink()
        path.parent.rmdir()
        outside = self.base / "outside"
        outside.mkdir()
        path.parent.symlink_to(outside, target_is_directory=True)
        self.assertIn("could not provision Bitwarden", self.provision(profile))
        self.assertEqual(list(outside.iterdir()), [])

    def test_scratch_and_linux_skip_provisioning(self):
        profile = self.base / "profile"
        profile.mkdir()
        self.assertEqual(self.provision(profile, project="scratch-" + "a" * 32), "")
        self.assertEqual(self.provision(profile, is_mac=False), "")
        self.assertEqual(list(profile.iterdir()), [])


class Chrome(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"FAKE_CHROME_LOG": str(self.base / "chrome.log")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.profile = self.base / "profile"
        self.profile.mkdir()

    def started(self):
        path = self.base / "chrome.log"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_launch_ignores_a_stale_endpoint_then_reuses(self):
        (self.profile / "DevToolsActivePort").write_text("1\n/devtools/browser/stale\n")
        port, proc = AS.ensure_chrome(str(self.profile), "project-demo")
        self.addCleanup(AS.stop_process, proc)
        self.assertIsNotNone(proc)
        self.assertEqual(int((self.profile / "DevToolsActivePort").read_text().split()[0]), port)
        args = self.started()[0]
        self.assertIn("--user-data-dir=%s" % self.profile, args)
        self.assertIn("--remote-debugging-port=0", args)
        # No window of its own: each session opens one, in the background.
        self.assertIn("--no-startup-window", args)
        self.assertNotIn("about:blank", args)
        with mock.patch.object(AS, "owns", return_value=True):
            self.assertEqual(AS.ensure_chrome(str(self.profile), "project-demo"), (port, None))
        self.assertEqual(len(self.started()), 1)
        with mock.patch.object(AS, "owns", return_value=False):
            with self.assertRaisesRegex(AS.Fail, "another program"):
                AS.ensure_chrome(str(self.profile), "project-demo")

    def sleeper(self, profile):
        """A stand-in for our Chrome open without remote debugging, holding profile."""
        proc = subprocess.Popen(["sleep", "60"])
        self.addCleanup(AS.stop_process, proc, False)
        os.symlink("host-%d" % proc.pid, profile / "SingletonLock")
        return proc

    def test_running_without_debugging_is_restarted_with_it(self):
        old = self.sleeper(self.profile)
        with mock.patch.object(AS, "owns", return_value=True):
            port, proc = AS.ensure_chrome(str(self.profile), "project-demo")
        self.addCleanup(AS.stop_process, proc)
        self.assertIsNotNone(old.poll(), "the old Chrome was quit")
        args = self.started()[-1]
        self.assertIn("--remote-debugging-port=0", args)
        self.assertIn("--restore-last-session", args)
        self.assertNotIn("about:blank", args)
        self.assertNotIn("--no-startup-window", args)
        # Another program on the profile is never quit.
        AS.stop_process(proc)
        (self.profile / "SingletonLock").unlink(missing_ok=True)
        other = self.sleeper(self.profile)
        with mock.patch.object(AS, "owns", return_value=False):
            with self.assertRaisesRegex(AS.Fail, "another program"):
                AS.ensure_chrome(str(self.profile), "project-demo")
        self.assertIsNone(other.poll())

    def test_a_manual_sign_in_in_progress_is_left_alone(self):
        profile = self.base / "agent"
        profile.mkdir()
        chrome = self.sleeper(profile)
        open(AS.manual_marker(), "w").close()
        with mock.patch.object(AS, "owns", return_value=True):
            with self.assertRaisesRegex(AS.Fail, "by hand"):
                AS.ensure_chrome(str(profile), "project-demo")
            self.assertIsNone(chrome.poll())
            past = time.time() - AS.MANUAL_GRACE - 1
            os.utime(AS.manual_marker(), (past, past))
            port, proc = AS.ensure_chrome(str(profile), "project-demo")
        self.addCleanup(AS.stop_process, proc)
        self.assertIsNotNone(chrome.poll())

    def test_startup_timeout(self):
        with mock.patch.dict(os.environ, {"FAKE_CHROME_MODE": "hang"}), mock.patch.object(AS, "STARTUP_TIMEOUT", 0.3):
            t0 = time.time()
            with self.assertRaisesRegex(AS.Fail, "in time"):
                AS.ensure_chrome(str(self.profile), "project-demo")
            self.assertLess(time.time() - t0, 15)

    def test_owns_matches_the_exact_profile(self):
        ps = mock.Mock(stdout="%s --user-data-dir=/p/a --remote-debugging-port=0 about:blank\n" % AS.CHROME)
        with mock.patch.object(AS.subprocess, "run", return_value=ps):
            self.assertTrue(AS.owns(1, "/p/a"))
            self.assertFalse(AS.owns(1, "/p"))
            self.assertFalse(AS.owns(1, "/p/a/b"))
        ps.stdout = "/usr/bin/other --user-data-dir=/p/a\n"
        with mock.patch.object(AS.subprocess, "run", return_value=ps):
            self.assertFalse(AS.owns(1, "/p/a"))


class LocalShares(Base):
    def start(self, cwd, env=None):
        proc = self.launch("start", cwd=cwd, extra={"IS_MAC": True}, env=env)
        line = proc.stdout.readline().decode()
        if not line.startswith("ready "):
            self.fail("no ready line: %r %s" % (line, proc.stderr.read().decode()))
        _, sid, project = line.split()
        return proc, sid, project

    def test_lifecycle_requests_and_stop(self):
        repo = make_repo(self.home / "Projects/demo")
        proc, sid, project = self.start(repo, env={"FAKE_UNSHARED": "3"})
        self.assertEqual(project, "project-demo")
        # Ready only after the share's own state showed the shared tab (the 4th answer).
        self.assertGreaterEqual(max(n.get("state", 0) for n in self.notes()), 4)
        started = self.notes()[0]
        directory = os.path.join(self.paths["SHOULDER_SESSIONS"], "agent-" + sid[:12])
        self.assertEqual(started["argv"], ["__serve", directory])
        self.assertEqual(started["modes"], [0o700, 0o600])
        config = started["config"]
        self.assertRegex(config.pop("started"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertNotIn(".", config.pop("host"))
        self.assertEqual(config, {"name": "agent-" + sid[:12], "dir": directory, "browser": "chrome", "port": 0,
                                  "cwd": self.paths["HOME"], "command": ["/usr/bin/false"]})
        # Exactly the tab the helper created was shared, by its tab target, on localhost only.
        page = self.pages()[0]
        self.assertEqual([n for n in self.notes() if "ctl" in n], [
            {"ctl": "/ctl/browser", "query": {"browser": "chrome", "tabs": "pick", "pick": page["tab"],
                                              "dir": os.path.join(self.paths["PROFILE_ROOT"], "agent")}},
            {"ctl": "/ctl/share", "query": {"transport": "localhost"}}])
        self.assertEqual(started["env"], {"SHOULDER_CHROME_DIR": os.path.join(self.paths["PROFILE_ROOT"], "agent")})
        state = Path(self.paths["STATE_ROOT"]) / sid / "state.json"
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o600)
        self.assertNotIn("sock", state.read_text())  # the control socket is nobody's business
        self.assertEqual(self.session_state(sid)["tab"], page["targetId"])

        rc, out, err = self.run_helper("get", sid, "page", cwd=repo)
        self.assertEqual(rc, 0, err)
        self.assertNotIn(CODE.encode(), out)
        self.assertIn(b"<share>", out)
        rc, out, err = self.run_helper("post", sid, "navigate", cwd=repo, body=b"https://example.com")
        self.assertEqual((rc, out), (0, b"done https://example.com"), err)
        self.assertIn({"post": "navigate", "body": "https://example.com"}, self.notes())
        rc, out, err = self.run_helper("get", sid, "screenshot", cwd=repo)
        self.assertEqual(out, b"\xff\xd8jpeg")
        self.assertIn("<share>", err)
        self.assertNotIn(CODE, err)
        rc, out, err = self.run_helper("get", sid, "html", cwd=repo)
        self.assertEqual(rc, 1)
        self.assertIn("HTTP 400", err)
        self.assertNotIn(CODE, err)
        rc, _, err = self.run_helper("get", sid, "../ctl/quit", cwd=repo)
        self.assertEqual(rc, 1)
        # Another project cannot use this session.
        other = make_repo(self.home / "Projects/other")
        rc, _, err = self.run_helper("get", sid, "state", cwd=other)
        self.assertEqual(rc, 1)
        self.assertIn("another project", err)

        rc, _, err = self.run_helper("stop", sid, cwd=repo)
        self.assertEqual(rc, 0, err)
        self.assertEqual(proc.wait(10), 0)
        self.assertFalse((Path(self.paths["STATE_ROOT"]) / sid).exists())
        self.assertIn({"quit": True}, self.notes())
        self.assertFalse(os.path.exists(directory))
        self.assertEqual(self.pages(), [])
        rc, _, err = self.run_helper("get", sid, "state", cwd=repo)
        self.assertEqual(rc, 1)
        self.assertIn("no such session", err)
        self.assertEqual(self.run_helper("stop", sid, cwd=repo)[0], 0)  # idempotent

    def test_concurrent_shares_are_distinct_sessions(self):
        repo = make_repo(self.home / "Projects/demo")
        first, a, _ = self.start(repo)
        second, b, _ = self.start(repo)
        self.assertNotEqual(a, b)
        self.assertEqual(len([n for n in self.notes() if "argv" in n]), 2)
        self.assertEqual(self.run_helper("stop", a, cwd=repo)[0], 0)
        self.assertEqual(first.wait(10), 0)
        self.assertEqual(self.run_helper("get", b, "state", cwd=repo)[0], 0)
        second.terminate()
        self.assertEqual(second.wait(10), 0)
        self.assertFalse((Path(self.paths["STATE_ROOT"]) / b).exists())

    def test_interrupt_child_exit_and_scratch(self):
        plain = self.base / "plain"
        plain.mkdir()
        proc, sid, project = self.start(plain)
        self.assertEqual(project, "scratch-" + sid)
        self.assertEqual(self.notes()[0]["env"]["SHOULDER_CHROME_DIR"], os.path.join(self.paths["STATE_ROOT"], sid, "profile"))
        # Scratch sessions are bound to the directory that started them.
        self.assertEqual(self.run_helper("get", sid, "state", cwd=plain)[0], 0)
        self.assertEqual(self.run_helper("get", sid, "state", cwd=self.base)[0], 1)
        proc.send_signal(2)
        self.assertEqual(proc.wait(10), 0)
        self.assertFalse((Path(self.paths["STATE_ROOT"]) / sid).exists())
        repo = make_repo(self.home / "Projects/demo")
        proc, sid, _ = self.start(repo, env={"FAKE_EXIT_AFTER": "1"})
        self.assertEqual(proc.wait(10), 0)
        self.assertIn("share ended", proc.stderr.read().decode())
        self.assertFalse((Path(self.paths["STATE_ROOT"]) / sid).exists())

    def test_a_share_that_fails_leaves_nothing_behind(self):
        repo = make_repo(self.home / "Projects/demo")
        for env, message in (({"FAKE_SHARE_MODE": "choose"}, AS.SHARE_FAILED), ({"FAKE_SHARE_MODE": "refuse"}, AS.SHARE_FAILED),
                             ({"FAKE_SHARE_MODE": "die"}, AS.SHARE_FAILED), ({"FAKE_SHARE_MODE": "nosock"}, AS.SHARE_FAILED),
                             ({"FAKE_UNSHARED": "9999"}, "in time"),
                             ({"FAKE_NO_WINDOW": "1"}, "could not create a private session window")):
            with self.subTest(env):
                if "FAKE_NO_WINDOW" in env:
                    self.quit_chrome()  # the next one reads it
                waits = env.get("FAKE_SHARE_MODE") == "nosock" or "FAKE_UNSHARED" in env
                proc = self.launch("start", cwd=repo, extra={"IS_MAC": True, "STARTUP_TIMEOUT": 1 if waits else 20}, env=env)
                out, err = proc.communicate(timeout=30)
                self.assertEqual((proc.returncode, out), (1, b""), err)
                self.assertIn(message, err.decode())
                self.assertNotIn(CODE, err.decode())
                self.assertEqual(self.pages(), [])
                self.assertEqual(os.listdir(self.paths["SHOULDER_SESSIONS"]) if os.path.isdir(self.paths["SHOULDER_SESSIONS"]) else [], [])
                self.assertEqual([n for n in os.listdir(self.paths["STATE_ROOT"]) if AS.SESSION_RE.fullmatch(n)], [])

    def test_work_stays_in_the_background_until_it_is_watched(self):
        repo, other = make_repo(self.home / "Projects/demo"), make_repo(self.home / "Projects/other")
        a, sid_a, _ = self.start(repo)
        # Tabs the user has there already, blank or not, are never taken or closed.
        self.fake_chrome("add?url=about:blank&window=900")
        b, sid_b, _ = self.start(other)
        win_a, win_b = self.session_state(sid_a)["window"], self.session_state(sid_b)["window"]
        self.assertNotEqual(win_a, win_b)
        self.assertEqual(len(self.pages()), 3, "one page a session, and the user's")
        post = lambda sid, endpoint, body, cwd: self.run_helper("post", sid, endpoint, cwd=cwd, body=body)
        self.assertEqual(post(sid_a, "navigate", b"https://example.com/a", repo)[0], 0)
        self.assertEqual(post(sid_b, "navigate", b"https://example.com/b", other)[0], 0)
        self.assertEqual(self.run_helper("get", sid_a, "screenshot", cwd=repo)[0], 0)
        self.assertEqual((self.in_window(win_a), self.in_window(win_b)), (["https://example.com/a"], ["https://example.com/b"]))
        # An extra tab comes to the front, so it has to be asked for in those words.
        for endpoint, body in (("open", b"https://example.com/x"), ("open?background=1", b"https://example.com/x"),
                               ("open?show=1&background=1", b"https://example.com/x"), ("open?show=0", b"https://example.com/x"),
                               ("open?show=1", b" \n"), ("open?show=1", b"about:blank")):
            rc, _, err = post(sid_a, endpoint, body, repo)
            self.assertEqual((rc, AS.OPEN_HELP in err), (1, True), (endpoint, body))
        self.assertEqual(self.fake_chrome()["raised"], 0)
        self.assertEqual(self.cdp_calls("Target.activateTarget"), [])
        # Watching: the page itself, already loaded, once.
        self.assertEqual(post(sid_b, "focus?tab=t1", b"", other)[0], 0)
        self.assertEqual((self.fake_chrome()["raised"], self.fake_chrome()["last"]), (1, win_b))
        # b's window was used last, yet a's watched tab opens in a's window.
        self.assertEqual(post(sid_a, "open?show=1", b"https://example.com/a2", repo)[0], 0)
        self.assertEqual(self.in_window(win_a), ["https://example.com/a", "https://example.com/a2"])
        self.assertEqual([n for n in self.notes() if n.get("post", "").startswith(("focus", "open"))],
                         [{"post": "focus?tab=t1", "body": ""}, {"post": "focus", "body": ""},
                          {"post": "open", "body": "https://example.com/a2"}])
        # Stopping closes what the session opened, not a page the user has beside it.
        self.fake_chrome("add?url=https://example.com/signing-in&window=%d" % win_a)
        self.assertEqual(self.run_helper("stop", sid_a, cwd=repo)[0], 0)
        self.assertEqual(a.wait(10), 0)
        self.assertEqual(self.in_window(win_a), ["https://example.com/signing-in"])
        b.send_signal(2)
        self.assertEqual(b.wait(10), 0)
        self.assertEqual(sorted(p["url"] for p in self.pages()), ["about:blank", "https://example.com/signing-in"])

    def test_a_watched_tab_needs_its_window_in_front(self):
        repo = make_repo(self.home / "Projects/demo")
        proc, sid, _ = self.start(repo, env={"FAKE_FOCUS_FAILS": "1"})
        rc, _, err = self.run_helper("post", sid, "open?show=1", cwd=repo, body=b"https://example.com/x")
        self.assertEqual(rc, 1)
        self.assertIn("no tabs are shared", err)
        self.assertEqual(len(self.pages()), 1)

    def test_pages_of_another_chrome_are_left_alone(self):
        repo = make_repo(self.home / "Projects/demo")
        proc, sid, _ = self.start(repo)
        state, profile = self.session_state(sid), os.path.join(self.paths["PROFILE_ROOT"], "agent")
        port, ws = AS.devtools_endpoint(profile)
        for args in ((state["window"], state["tab"], (port, ws + "0")), (state["window"], state["tab"], None),
                     (state["window"] + 1, state["tab"], (port, ws)), (state["window"], None, (port, ws))):
            AS.close_session_pages(None, profile, *args)
            self.assertEqual(len(self.pages()), 1, args)
        AS.close_session_pages(None, profile, state["window"], state["tab"], (port, ws))
        self.assertEqual(self.pages(), [])

    def test_revokes_a_server_left_behind(self):
        sid = "e" * 32
        directory = Path(self.paths["SHOULDER_SESSIONS"]) / ("agent-" + sid[:12])
        directory.mkdir(parents=True)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        quits = []

        class Ctl(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                quits.append(self.path)
                listener.close()
                self.send_response(200); self.end_headers()
            def log_message(self, *a):
                pass

        class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True

            def get_request(self):
                conn, _ = super().get_request()
                return conn, ("local", 0)

        ctl = Server(str(directory / "sock"), Ctl)
        threading.Thread(target=ctl.serve_forever, daemon=True).start()
        self.addCleanup(ctl.server_close)
        self.addCleanup(ctl.shutdown)
        AS.revoke(sid, port)
        self.assertEqual(quits, ["/ctl/quit"])
        self.assertFalse(directory.exists())


class LocalLogin(Base):
    """`login` on a Mac session: the request reaches the (fake) helper with only what it needs, and
    the agent gets a status, never more."""

    SENTINEL = "synthetic-" + os.urandom(8).hex()  # fresh each run, never a real credential

    def setUp(self):
        super().setUp()
        (self.base / "login.py").write_text(FAKE_LOGIN)
        self.tab = self.base / "tab-url"
        self.tab.write_text("https://example.com/login")
        self.config(status="submitted")
        self.repo = make_repo(self.home / "Projects/demo")
        self.extra = {"IS_MAC": True, "NODE": sys.executable, "LOGIN_HELPER": str(self.base / "login.py"),
                      "LOGIN_TIMEOUT": 20, "POLL": 0.1}

    def config(self, **kw):
        (self.home / "fake-login.json").write_text(json.dumps(kw))

    def helper_runs(self):
        path = self.home / "fake-login.log"
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def start(self, cwd=None):
        proc = self.launch("start", cwd=cwd or self.repo, extra=self.extra,
                           env={"FAKE_TAB_FILE": str(self.tab)})
        line = proc.stdout.readline().decode()
        if not line.startswith("ready "):
            self.fail("no ready line: %r %s" % (line, proc.stderr.read().decode()))
        return proc, line.split()[1]

    def login(self, sid, host="example.com", harness="pi", cwd=None):
        return self.launch("login", sid, host, harness, cwd=cwd or self.repo, extra=self.extra)

    def test_login_reaches_the_helper_with_its_context_only(self):
        proc, sid = self.start()
        path = Path(self.paths["PROFILE_ROOT"]) / "agent" / BITWARDEN_MANIFEST
        self.assertEqual(json.loads(path.read_text()), BITWARDEN_PREFS)
        login = self.login(sid, host="Example.COM")
        out, err = login.communicate(timeout=30)
        self.assertEqual(login.returncode, 0, err)
        self.assertTrue(out.decode().startswith("submitted: "))
        self.assertIn("example.com", err.decode())
        runs = self.helper_runs()
        self.assertEqual(len(runs), 1)
        run = runs[0]
        self.assertEqual(run["argv"], ["prepare"])
        context = run["context"]
        self.assertEqual(set(context), {"ws", "host", "url", "project", "source", "harness"})
        self.assertEqual((context["host"], context["url"], context["project"], context["source"], context["harness"]),
                         ("example.com", "https://example.com/login", "project-demo", "this Mac", "pi"))
        self.assertRegex(context["ws"], r"^ws://127\.0\.0\.1:\d+/devtools/browser/[0-9a-f]+$")
        self.assertNotIn(CODE, json.dumps(run))
        self.assertFalse([k for k in run["env"] if k.startswith(("FAKE_", "SHOULDER", "NODE_"))], run["env"])
        directory = Path(self.paths["STATE_ROOT"]) / sid
        self.assertFalse((directory / "login.req").exists() or (directory / "login.res").exists())
        # The same request is never run twice; a new one is a new run.
        self.assertEqual(self.login(sid).wait(30), 0)
        self.assertEqual(len(self.helper_runs()), 2)
        self.assertEqual(self.run_helper("stop", sid, cwd=self.repo)[0], 0)
        self.assertEqual(proc.wait(10), 0)

    def test_refusals_before_the_helper(self):
        proc, sid = self.start()
        for host in ("https://example.com/", "127.0.0.1", "bw://x", "ex ample.com", "localhost", "*.example.com",
                     "example.com:443", "xn--bcher-kva.example", "exämple.com", "a" * 64 + ".com", "example.com."):
            with self.assertRaises(AS.Fail, msg=host):
                AS.check_host(host)
        for host in ("google.com", "accounts.google.com", "gmail.com", "www.youtube.com"):
            with self.assertRaises(AS.Manual, msg=host):
                AS.check_host(host)
        self.assertEqual(AS.check_host("Login.Example.COM"), "login.example.com")
        for harness in ("pi; rm", "", "x" * 40, "pi\n"):
            with self.assertRaises(AS.Fail):
                AS.check_harness(harness)
        rc, out, err = self.run_helper("login", sid, "accounts.google.com", "pi", cwd=self.repo, extra=self.extra)
        self.assertEqual((rc, out.decode()), (1, "manual_required: Google needs agent-shoulder manual <id> on the Mac hosting Chrome.\n"))
        rc, _, err = self.run_helper("login", sid, "https://example.com/", "pi", cwd=self.repo, extra=self.extra)
        self.assertIn("not a host", err)
        other = make_repo(self.home / "Projects/other")
        rc, _, err = self.run_helper("login", sid, "example.com", "pi", cwd=other, extra=self.extra)
        self.assertIn("another project", err)
        for url, status in (("https://example.com/login?next=/x", "origin_mismatch"),
                            ("https://example.com:8443/login", "origin_mismatch"),
                            ("https://evil.example/login", "origin_mismatch"),
                            ("http://example.com/login", "origin_mismatch")):
            self.tab.write_text(url)
            rc, out, _ = self.run_helper("login", sid, "example.com", "pi", cwd=self.repo, extra=self.extra)
            self.assertEqual((rc, out.decode().split(":")[0]), (1, status), url)
        self.assertEqual(self.helper_runs(), [])

    def test_only_a_status_word_comes_back(self):
        proc, sid = self.start()
        for status in ("not_approved", "manual_required", "unavailable"):
            self.config(status=status)
            rc, out, _ = self.run_helper("login", sid, "example.com", "pi", cwd=self.repo, extra=self.extra)
            self.assertEqual((rc, out.decode().split(":")[0]), (1, status))
            self.assertNotIn("agent-shoulder signin", out.decode())  # its own window is already open
        self.config(status=self.SENTINEL)  # anything but a status word is never passed on
        rc, out, _ = self.run_helper("login", sid, "example.com", "pi", cwd=self.repo, extra=self.extra)
        self.assertEqual((rc, out.decode().strip()), (1, AS.UNKNOWN_LOGIN))
        self.assertNotIn(self.SENTINEL.encode(), out)

    def test_one_at_a_time_and_cancelled_when_the_agent_moves_or_stops_waiting(self):
        proc, sid = self.start()
        self.config(status="submitted", delay=30)
        first = self.login(sid)
        self.assertTrue(self.wait_for(lambda: len(self.helper_runs()) == 1))
        rc, _, err = self.run_helper("login", sid, "example.com", "pi", cwd=self.repo, extra=self.extra)
        self.assertIn("Login already in progress", err)
        self.tab.write_text("https://example.com/elsewhere")
        out, _ = first.communicate(timeout=20)
        self.assertEqual(out.decode().strip(), AS.UNKNOWN_LOGIN)
        helper = self.helper_runs()[0]["pid"]
        self.assertTrue(self.wait_for(lambda: not AS.alive(helper), 5), "the helper is stopped")
        # The agent giving up (its login command ends) stops the helper too.
        self.tab.write_text("https://example.com/login")
        second = self.login(sid)
        self.assertTrue(self.wait_for(lambda: len(self.helper_runs()) == 2))
        second.terminate()
        second.wait(10)
        helper = self.helper_runs()[1]["pid"]
        self.assertTrue(self.wait_for(lambda: not AS.alive(helper), 5))

    def test_stopping_the_session_stops_its_sign_in(self):
        proc, sid = self.start()
        self.config(status="submitted", delay=30)
        third = self.login(sid)
        self.assertTrue(self.wait_for(lambda: len(self.helper_runs()) == 1))
        self.assertEqual(self.run_helper("stop", sid, cwd=self.repo)[0], 0)
        out, _ = third.communicate(timeout=20)
        self.assertEqual(out.decode().strip(), AS.UNKNOWN_LOGIN)
        helper = self.helper_runs()[0]["pid"]
        self.assertTrue(self.wait_for(lambda: not AS.alive(helper), 5))
        self.assertEqual(proc.wait(10), 0)

    def test_scratch_sessions_cannot_sign_in(self):
        plain = self.base / "plain"
        plain.mkdir()
        proc, sid = self.start(cwd=plain)
        rc, _, err = self.run_helper("login", sid, "example.com", "pi", cwd=plain, extra=self.extra)
        self.assertIn("project browser", err)
        self.assertEqual(self.helper_runs(), [])

    def test_signin_opens_a_window_no_agent_shares(self):
        proc, sid = self.start()
        create = "Target.createTarget"
        for bad in ("http://example.com/login", "javascript:alert(1)", "https://u:p@example.com/", "file:///etc/passwd",
                    "https://exa mple.com/"):
            rc, _, err = self.run_helper("signin", sid, bad, cwd=self.repo, extra=self.extra)
            self.assertEqual(rc, 1, bad)
        self.assertEqual(len(self.cdp_calls(create)), 1)
        other = make_repo(self.home / "Projects/other2")
        rc, _, err = self.run_helper("signin", sid, "https://example.com/login", cwd=other, extra=self.extra)
        self.assertIn("another project", err)
        rc, out, err = self.run_helper("signin", sid, "https://example.com/login?next=/x", cwd=self.repo, extra=self.extra)
        self.assertEqual(rc, 0, err)
        self.assertIn(b"no agent can see", out)
        # In front, in a window of its own, once; the session's own tab is not touched.
        self.assertEqual(self.cdp_calls(create)[1:], [{"url": "https://example.com/login?next=/x", "newWindow": True, "background": False}])
        self.assertEqual(self.cdp_calls("Target.activateTarget"), [])
        window = self.session_state(sid)["window"]
        self.assertEqual(self.in_window(window), ["about:blank"])
        rc, out, _ = self.run_helper("get", sid, "state", cwd=self.repo, extra=self.extra)
        self.assertEqual(len(json.loads(out)["tabs"]), 1)
        # The user may still be signing in there: a stop leaves it.
        self.assertEqual(self.run_helper("stop", sid, cwd=self.repo)[0], 0)
        self.assertEqual(proc.wait(10), 0)
        self.assertEqual([p["url"] for p in self.pages()], ["https://example.com/login?next=/x"])

    def test_manual_reopens_chrome_without_debugging(self):
        proc, sid = self.start()
        # Another project's session uses the same agent Chrome: manual would end its tab.
        second, other = self.start(cwd=make_repo(self.home / "Projects/other"))
        rc, _, err = self.run_helper("manual", sid, cwd=self.base, extra=self.extra)
        self.assertIn("other agent sessions use the agent Chrome (other)", err)
        self.assertEqual(self.run_helper("stop", other, cwd=self.home / "Projects/other")[0], 0)
        path = Path(self.paths["PROFILE_ROOT"]) / "agent" / BITWARDEN_MANIFEST
        path.unlink()
        lock = Path(self.paths["PROFILE_ROOT"]) / "agent" / "SingletonLock"
        before = int(os.readlink(lock).rpartition("-")[2])
        # manual quits the agent Chrome itself: the user is never asked to.
        manual = self.launch("manual", sid, cwd=self.base, extra=self.extra)
        out, err = manual.communicate(timeout=30)
        self.assertEqual(manual.returncode, 0, err)
        self.assertTrue(self.wait_for(lambda: os.path.lexists(lock) and
                                      int(os.readlink(lock).rpartition("-")[2]) != before), "a new Chrome holds it")
        self.assertIn(b"without automation", out)
        self.assertNotIn(b"Cmd-Q", out)
        self.assertEqual(json.loads(path.read_text()), BITWARDEN_PREFS)
        launches = lambda: [json.loads(l) for l in (self.base / "chrome.log").read_text().splitlines()]
        self.assertTrue(self.wait_for(lambda: len(launches()) == 2), launches())  # the sessions' shared Chrome, then manual's
        last = launches()[-1]
        self.assertTrue(any(a.startswith("--user-data-dir=") and a.endswith("/profiles/agent") for a in last))
        self.assertFalse([a for a in last if "remote-debugging" in a], last)
        self.assertIn("--restore-last-session", last)
        self.assertNotIn("--no-startup-window", last)
        self.assertTrue(os.path.exists(os.path.join(self.paths["STATE_ROOT"], "locks", "agent.manual")))
        # Real shoulder ends with its Chrome; the fake one does not, so stop it.
        self.assertEqual(self.run_helper("stop", sid, cwd=self.repo)[0], 0)
        self.assertEqual(proc.wait(10), 0)


class FakeLogin:
    def __init__(self, start=None, poll=None):
        self.request = None
        self.done = set()
        self.started, self.cancelled = [], 0
        self._start, self._poll = start, poll

    def start(self, request):
        self.done.add(request["id"])
        self.started.append(request)
        if self._start:
            return self._start
        self.request = request
        return None

    def poll(self):
        if self._poll:
            self.request = None
        return self._poll

    def cancel(self):
        self.cancelled += 1
        self.request = None


class MacControl(unittest.TestCase):
    """The Mac's end of the control channel (serve_remote_login): what it accepts from the NUC."""

    def run_frames(self, lines, login):
        inbox = queue.Queue()
        for line in lines:
            inbox.put(line)
        tunnel = mock.Mock()
        tunnel.stdin = io.BytesIO()
        ok = AS.serve_remote_login(inbox, tunnel, login)
        return ok, [json.loads(l) for l in tunnel.stdin.getvalue().decode().splitlines()]

    def test_requests_results_and_cancels(self):
        rid = "a" * 32
        good = json.dumps({"t": "login", "id": rid, "host": "Example.com", "harness": "pi"})
        login = FakeLogin()
        ok, sent = self.run_frames([good], login)
        self.assertTrue(ok)
        self.assertEqual(login.started[0]["host"], "example.com")
        self.assertEqual(sent, [])
        login._poll = "submitted"
        ok, sent = self.run_frames([], login)
        self.assertEqual(sent, [{"t": "result", "id": rid, "status": "submitted"}])
        refused = FakeLogin(start="origin_mismatch")
        ok, sent = self.run_frames([json.dumps({"t": "login", "id": "b" * 32, "host": "x.com", "harness": "pi"})], refused)
        self.assertEqual(sent, [{"t": "result", "id": "b" * 32, "status": "origin_mismatch"}])
        busy = FakeLogin()
        busy.request = {"id": "c" * 32}
        ok, sent = self.run_frames([json.dumps({"t": "login", "id": "d" * 32, "host": "x.com", "harness": "pi"})], busy)
        self.assertEqual(sent, [{"t": "result", "id": "d" * 32, "status": "unavailable"}])
        ok, _ = self.run_frames([json.dumps({"t": "cancel", "id": "e" * 32})], busy)
        self.assertEqual(busy.cancelled, 0)
        ok, _ = self.run_frames([json.dumps({"t": "cancel", "id": "c" * 32})], busy)
        self.assertEqual(busy.cancelled, 1)

    def test_anything_else_ends_the_share(self):
        rid = "f" * 32
        for line in (None, "not json", json.dumps([1]), json.dumps({"t": "login", "id": rid, "host": "x.com"}),
                     json.dumps({"t": "login", "id": rid, "host": "x.com", "harness": "pi", "url": "https://x.com/"}),
                     json.dumps({"t": "login", "id": "short", "host": "x.com", "harness": "pi"}),
                     json.dumps({"t": "login", "id": rid, "host": "https://x.com", "harness": "pi"})):
            with self.subTest(line=line):
                login = FakeLogin()
                ok, sent = self.run_frames([line], login)
                self.assertFalse(ok)
                self.assertEqual((login.started, sent), ([], []))
        replay = FakeLogin()
        replay.done.add(rid)
        ok, _ = self.run_frames([json.dumps({"t": "login", "id": rid, "host": "x.com", "harness": "pi"})], replay)
        self.assertFalse(ok)

    def test_frames_are_bounded(self):
        inbox = queue.Queue()
        AS.frames_of(io.BytesIO(b"ok\n" + b"x" * 2000 + b"\n"), inbox)
        self.assertEqual(inbox.get(timeout=5), "ok")
        self.assertIsNone(inbox.get(timeout=5))
        self.assertIsNone(AS.frame({"t": "x", "pad": "y" * 2000}))


class Unix(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        conn, _ = super().get_request()
        return conn, ("nuc", 0)


class FakeShare(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"shared": True, "tabs": [{"id": "t1"}]}).encode() if self.path == "/%s/state" % CODE else b"no"
        self.send_response(200 if body != b"no" else 404); self.end_headers(); self.wfile.write(body)

    def log_message(self, *a):
        pass


class NucPairs(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(AS, "IS_MAC", False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = make_repo(self.home / "Projects/demo")
        self.nuc = {"IS_MAC": False}

    def pair(self):
        proc = self.launch("pair", cwd=self.repo, extra=self.nuc)
        first = proc.stdout.readline().decode().split()
        self.assertEqual(first[0], "pending", proc.stderr.read().decode() if not first else first)
        self.assertIn("agent-shoulder share " + first[1], proc.stdout.readline().decode())
        return proc, first[1], first[2]

    def resolve(self, sid):
        with mock.patch.object(sys, "stdout", io.StringIO()) as out:
            AS.cmd_resolve(sid)
        return json.loads(out.getvalue())

    def serve_socket(self, path):
        server = Unix(path, FakeShare)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def receive(self, sid):
        return self.launch("receive", sid, cwd=self.home, extra=self.nuc, stdin=subprocess.PIPE)

    def test_pair_resolve_receive_request_and_stop(self):
        pair, sid, project = self.pair()
        self.assertEqual(project, "project-demo")
        answer = self.resolve(sid)
        self.assertEqual(answer, {"project": "project-demo", "socket": os.path.join(self.paths["STATE_ROOT"], sid, "s.sock")})
        self.serve_socket(answer["socket"])
        receiver = self.receive(sid)
        receiver.stdin.write((CODE + "\n").encode())
        receiver.stdin.flush()
        self.assertEqual(receiver.stdout.readline(), b"ok\n")
        self.assertEqual(pair.stdout.readline().decode().split(), ["ready", sid, "project-demo"])
        # Answered once: a second Mac, or a replay, is refused.
        again = self.receive(sid)
        _, err = again.communicate(b"", timeout=10)
        self.assertEqual(again.returncode, 1)
        self.assertIn("already answered", err.decode())
        with self.assertRaises(AS.Fail):
            self.resolve(sid)
        rc, out, err = self.run_helper("get", sid, "state", cwd=self.repo, extra=self.nuc)
        self.assertEqual(rc, 0, err)
        self.assertTrue(json.loads(out)["shared"])
        self.assertEqual(self.run_helper("get", sid, "state", cwd=self.home, extra=self.nuc)[0], 1)
        rc, _, err = self.run_helper("stop", sid, cwd=self.repo, extra=self.nuc)
        self.assertEqual(rc, 0, err)
        self.assertEqual(receiver.wait(10), 0)
        self.assertEqual(pair.wait(10), 0)
        self.assertFalse(os.path.exists(answer["socket"]))
        self.assertFalse((Path(self.paths["STATE_ROOT"]) / sid).exists())

    def read_frame(self, receiver):
        line = receiver.stdout.readline()
        self.assertTrue(line, receiver.stderr.read().decode() if receiver.poll() is not None else "no frame")
        return json.loads(line)

    def test_login_control_channel(self):
        pair, sid, _ = self.pair()
        self.serve_socket(self.resolve(sid)["socket"])
        receiver = self.receive(sid)
        receiver.stdin.write((CODE + "\n").encode())
        receiver.stdin.flush()
        self.assertEqual(receiver.stdout.readline(), b"ok\n")
        self.assertEqual(pair.stdout.readline().decode().split()[0], "ready")
        # A Mac that never said hello cannot sign in.
        rc, _, err = self.run_helper("login", sid, "example.com", "pi", cwd=self.repo, extra=self.nuc)
        self.assertIn("cannot sign in", err)
        receiver.stdin.write(b'{"t":"hello","v":1}\n')
        receiver.stdin.flush()
        state = Path(self.paths["STATE_ROOT"]) / sid / "state.json"
        self.assertTrue(self.wait_for(lambda: json.loads(state.read_text()).get("login") is True))
        login = self.launch("login", sid, "Example.com", "pi", cwd=self.repo, extra=self.nuc)
        request = self.read_frame(receiver)
        self.assertEqual(set(request), {"t", "id", "host", "harness"})
        self.assertEqual((request["t"], request["host"], request["harness"]), ("login", "example.com", "pi"))
        self.assertNotIn(CODE, json.dumps(request))
        # Answers for another id, unknown statuses and junk are ignored; the matching one is passed on.
        for junk in (json.dumps({"t": "result", "id": "0" * 32, "status": "submitted"}),
                     json.dumps({"t": "result", "id": request["id"], "status": "pwned"}), "not json"):
            receiver.stdin.write((junk + "\n").encode())
        receiver.stdin.write((json.dumps({"t": "result", "id": request["id"], "status": "submitted"}) + "\n").encode())
        receiver.stdin.flush()
        out, err = login.communicate(timeout=20)
        self.assertEqual(login.returncode, 0, err)
        self.assertTrue(out.decode().startswith("submitted: "))
        # An agent that stops waiting cancels on the Mac.
        second = self.launch("login", sid, "example.com", "pi", cwd=self.repo, extra=self.nuc)
        request = self.read_frame(receiver)
        second.terminate()
        second.wait(10)
        self.assertEqual(self.read_frame(receiver), {"t": "cancel", "id": request["id"]})
        # The same request id never goes twice; an over-long line ends the share.
        receiver.stdin.write(b"x" * 3000 + b"\n")
        receiver.stdin.flush()
        self.assertEqual(receiver.wait(10), 0)
        self.assertEqual(pair.wait(10), 0)

    def test_disconnect_ends_the_pair(self):
        pair, sid, _ = self.pair()
        self.serve_socket(self.resolve(sid)["socket"])
        receiver = self.receive(sid)
        receiver.stdin.write((CODE + "\n").encode())
        receiver.stdin.flush()
        self.assertEqual(receiver.stdout.readline(), b"ok\n")
        receiver.stdin.close()  # the Mac's share ended: ssh closes stdin
        self.assertEqual(receiver.wait(10), 0)
        self.assertEqual(pair.wait(10), 0)
        self.assertIn("share ended", pair.stderr.read().decode())
        self.assertFalse((Path(self.paths["STATE_ROOT"]) / sid).exists())

    def test_interrupted_pair_and_bad_codes(self):
        pair, sid, _ = self.pair()
        receiver = self.receive(sid)
        _, err = receiver.communicate(b"not a code!\n", timeout=40)
        self.assertEqual(receiver.returncode, 1)
        self.assertIn("no share code", err.decode())
        pair.send_signal(15)
        self.assertEqual(pair.wait(10), 0)
        self.assertFalse((Path(self.paths["STATE_ROOT"]) / sid).exists())

    def test_expiry_and_sweep(self):
        clock = [1000.0]
        with mock.patch.object(AS, "now", lambda: clock[0]), mock.patch("os.getcwd", return_value=str(self.repo)):
            sid, project, directory = AS.create_pairing()
            self.assertEqual(self.resolve(sid)["project"], project)
            clock[0] += AS.PAIR_TTL + 1
            with self.assertRaisesRegex(AS.Fail, "expired"):
                self.resolve(sid)
            with self.assertRaisesRegex(AS.Fail, "expired"):
                AS.cmd_receive(sid, stdin=io.BytesIO())
            fresh, _, _ = AS.create_pairing()  # sweeps the expired request
            self.assertFalse(os.path.exists(directory))
            self.assertTrue((Path(self.paths["STATE_ROOT"]) / fresh).exists())
        with self.assertRaisesRegex(AS.Fail, "no such"):
            self.resolve("f" * 32)

    def test_commands_stay_on_their_host(self):
        with self.assertRaisesRegex(AS.Fail, "Mac"):
            AS.cmd_start()
        with self.assertRaisesRegex(AS.Fail, "Mac"):
            AS.cmd_share("a" * 32)
        with mock.patch.object(AS, "IS_MAC", True):
            for fn in (AS.cmd_pair, lambda: AS.cmd_resolve("a" * 32), lambda: AS.cmd_receive("a" * 32)):
                with self.assertRaisesRegex(AS.Fail, "NUC"):
                    fn()


@unittest.skipUnless(CHEZMOI, "chezmoi is not installed")
class Rendering(unittest.TestCase):
    HOSTS = ("mac-pro", "mac-air", "nuc", "agentbox-box")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Path(self.tmp.name) / "chezmoi.toml"

    def render(self, host, *paths):
        self.config.write_text('[data]\nhost = %s\nrole = "pro"\nextras = ""\n' % json.dumps(host))
        out = subprocess.check_output([CHEZMOI, "--config", str(self.config), "--source", str(ROOT),
                                       "execute-template", "--file", *[str(ROOT / p) for p in paths]], text=True)
        return out

    def test_hosts(self):
        pin = json.loads((ROOT / ".chezmoidata/macos-tools.json").read_text())["shoulder"]
        self.assertEqual(set(pin["sha256"]), {"arm64", "amd64"})
        arch = subprocess.check_output([CHEZMOI, "execute-template", "{{ .chezmoi.arch }}"], text=True).strip()
        darwin = sys.platform == "darwin"
        for host in self.HOSTS:
            with self.subTest(host=host):
                externals = self.render(host, ".chezmoiexternal.toml.tmpl")
                ignore = set(self.render(host, ".chezmoiignore").splitlines())
                mac = host.startswith("mac-")
                if mac and darwin:
                    block = externals.split('[".local/bin/shoulder"]', 1)[1].split("\n\n", 1)[0]
                    self.assertIn('type = "file"', block)
                    self.assertIn('url = "https://github.com/boldsoftware/shoulder/releases/download/%s/shoulder_darwin_%s"'
                                  % (pin["tag"], arch), block)
                    self.assertIn('checksum.sha256 = "%s"' % pin["sha256"][arch], block)
                    self.assertIn("executable = true", block)
                else:
                    self.assertNotIn(".local/bin/shoulder", externals)
                self.assertEqual(".ssh/config.d/00-plain-keys" in ignore, not mac)
                for target in (".local/bin/agent-shoulder", ".agents/skills/shoulder"):
                    self.assertEqual(target in ignore, host == "agentbox-box")
                # The login helper drives Chrome with a vault login: the Macs only.
                self.assertEqual(".local/libexec/agent-shoulder-login.mjs" in ignore, not mac)


class LoginHelper(unittest.TestCase):
    """The Mac login helper's own tests (Node, fake CDP and approval, synthetic values)."""

    def test_node_suite(self):
        node = None
        with contextlib.suppress(AS.Fail):
            node = AS.trusted_node()
        node = node or shutil.which("node")
        if not node:
            self.skipTest("no node")
        major = subprocess.run([node, "-p", "process.versions.node.split('.')[0]"], capture_output=True, text=True)
        if major.returncode or int(major.stdout) < 22:
            self.skipTest("node 22 or newer needed")
        out = subprocess.run([node, "--test", str(ROOT / "lib/test_agent_shoulder_login.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stdout[-4000:] + out.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
