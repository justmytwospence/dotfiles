"""agent-shoulder (dot_local/bin/executable_agent-shoulder): fakes for git layouts, Chrome,
shoulder and the NUC's socket, temporary homes, no live browser. Live checks are
bin/smoke-agent-shoulder."""
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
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
if os.environ.get("FAKE_NO_CHROME"):
    m.ensure_chrome = lambda profile, project: (0, None)
sys.exit(m.main(sys.argv[3:]))
"""

FAKE_SHOULDER = r"""#!/usr/bin/env python3
import http.server, json, os, signal, sys, threading
log = os.environ["FAKE_LOG"]
code = "fakecode1234"
calls = {"state": 0}
def note(**kw):
    with open(log, "a") as f:
        f.write(json.dumps(kw) + "\n")
note(argv=sys.argv[1:], env={k: v for k, v in os.environ.items() if k.startswith("SHOULDER")})
class H(http.server.BaseHTTPRequestHandler):
    def reply(self, status, body, kind="text/plain"):
        self.send_response(status); self.send_header("Content-Type", kind)
        if self.path.endswith("screenshot"):
            self.send_header("X-Shoulder-Note", "pixels for " + code)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if not self.path.startswith("/" + code + "/"):
            return self.reply(404, b"no")
        rest = self.path[len(code) + 2:]
        if rest == "state":
            calls["state"] += 1
            note(state=calls["state"])
            shared = calls["state"] > int(os.environ.get("FAKE_UNSHARED") or 0)
            body = {"shared": shared, "tabs": [{"id": "t1"}] if shared else []}
            return self.reply(200, json.dumps(body).encode(), "application/json")
        if rest == "screenshot":
            return self.reply(200, b"\xff\xd8jpeg", "image/jpeg")
        if rest == "page":
            return self.reply(200, ("see http://127.0.0.1:%d/%s/ and %s" % (port, code, code)).encode())
        if rest.startswith("wait"):
            return self.reply(200, rest.encode())
        return self.reply(400, ("bad request for %s" % code).encode())
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        note(post=self.path[len(code) + 2:], body=body.decode())
        self.reply(200, b"done " + body)
    def log_message(self, *a):
        pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
port = srv.server_address[1]
def term(*a):
    note(terminated=True)
    os._exit(0)
signal.signal(signal.SIGTERM, term)
print("curl -s http://127.0.0.1:%d/%s/" % (port, code), flush=True)
exit_after = float(os.environ.get("FAKE_EXIT_AFTER") or 0)
if exit_after:
    threading.Timer(exit_after, lambda: (note(exited=True), os._exit(3))).start()
srv.serve_forever()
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
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"webSocketDebuggerUrl": "ws://127.0.0.1:%d%s" % (port, path)}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a):
        pass
srv = http.server.HTTPServer(("127.0.0.1", 0), H)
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
                        SHOULDER_DEBUG="1", HOME=str(self.home))
        self.procs = []
        self.addCleanup(self.reap)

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
        self.assertEqual(AS.shoulder_argv(sid)[1:], ["browser", "-y", "-t", "localhost", "-tabs", "new", "-name", "agent-cccccccccccc"])
        self.assertEqual(AS.ssh_receive_argv("/home/s/.cache/agent-shoulder/%s/s.sock" % sid, 4321, sid), [
            "ssh", "-S", "none", "-T", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
            "-R", "/home/s/.cache/agent-shoulder/%s/s.sock:127.0.0.1:4321" % sid, "shoulder-nuc",
            "~/.local/bin/agent-shoulder receive " + sid])
        self.assertEqual(AS.ssh_resolve_argv(sid)[-2:], ["shoulder-nuc", "~/.local/bin/agent-shoulder resolve " + sid])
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
        # Distinct projects never share a profile directory.
        self.assertNotEqual(AS.profile_for("project-a", str(d)), AS.profile_for("project-b", str(d)))
        self.assertTrue(AS.profile_for("scratch-" + "d" * 32, str(d)).startswith(str(d)))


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
        with mock.patch.object(AS, "owns", return_value=True):
            self.assertEqual(AS.ensure_chrome(str(self.profile), "project-demo"), (port, None))
        self.assertEqual(len(self.started()), 1)
        with mock.patch.object(AS, "owns", return_value=False):
            with self.assertRaisesRegex(AS.Fail, "another program"):
                AS.ensure_chrome(str(self.profile), "project-demo")

    def test_running_without_debugging_and_startup_timeout(self):
        os.symlink("host-%d" % os.getpid(), self.profile / "SingletonLock")
        with mock.patch.object(AS, "owns", return_value=True):
            with self.assertRaisesRegex(AS.Fail, "without remote debugging"):
                AS.ensure_chrome(str(self.profile), "project-demo")
        os.unlink(self.profile / "SingletonLock")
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
        proc = self.launch("start", cwd=cwd, extra={"IS_MAC": True}, env=dict({"FAKE_NO_CHROME": "1"}, **(env or {})))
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
        self.assertEqual(started["argv"], ["browser", "-y", "-t", "localhost", "-tabs", "new", "-name", "agent-" + sid[:12]])
        self.assertEqual(started["env"], {"SHOULDER_CHROME_DIR": os.path.join(self.paths["PROFILE_ROOT"], "project-demo")})
        state = Path(self.paths["STATE_ROOT"]) / sid / "state.json"
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o600)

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
        self.assertIn({"terminated": True}, self.notes())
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
                self.assertEqual(".ssh/config.d/00-shoulder-nuc" in ignore, not mac)
                for target in (".local/bin/agent-shoulder", ".agents/skills/shoulder"):
                    self.assertEqual(target in ignore, host == "agentbox-box")

    def test_ssh_alias_has_no_forwards(self):
        alias = ROOT / "private_dot_ssh/private_config.d/private_00-shoulder-nuc"
        out = subprocess.run(["ssh", "-F", str(alias), "-G", "shoulder-nuc"], capture_output=True, text=True)
        if out.returncode != 0:
            self.skipTest("ssh -G unavailable")
        options = {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in out.stdout.splitlines() if " " in line}
        self.assertEqual((options["hostname"], options["user"]), ("nuc.lan", "spencer"))
        self.assertEqual(options["exitonforwardfailure"], "yes")
        self.assertEqual(options["batchmode"], "yes")
        self.assertEqual(options["identityagent"], "none")
        self.assertEqual(options["streamlocalbindmask"], "0177")
        self.assertFalse([k for k in options if k.endswith("forward") and k != "exitonforwardfailure"])


if __name__ == "__main__":
    unittest.main()
