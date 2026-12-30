"""Bootstrap/converge rendering and archive deployment tests; temporary homes only."""
import difflib
import hashlib
import io
import json
import os
import plistlib
import re
import shlex
import socket
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHEZMOI = shutil.which("chezmoi")
BASH = "/bin/bash" if os.path.exists("/bin/bash") else "bash"


@unittest.skipUnless(CHEZMOI, "chezmoi is not installed")
class Deployment(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.config = self.base / "chezmoi.toml"
        self.configure("mac-pro")

    def configure(self, host):
        self.config.write_text('[data]\nhost = %s\nrole = "pro"\nextras = ""\n' % json.dumps(host))

    def render(self, path, override=None):
        extra = ["--override-data", json.dumps(override)] if override else []
        return subprocess.check_output([
            CHEZMOI, "--config", str(self.config), "--source", str(ROOT), *extra,
            "execute-template", "--file", str(ROOT / path),
        ], text=True)

    def run_script(self, script, setup=""):
        path = self.base / "script.sh"
        path.write_text(script)
        subprocess.run(["bash", "-n", str(path)], check=True)
        # macOS runs the scripts with /bin/bash 3.2, which is stricter about empty arrays.
        return subprocess.run([BASH, "-c", setup + '\nsource "$1"', "test", str(path)],
                              env=dict(os.environ, HOME=str(self.home)), capture_output=True, text=True)

    SCRIPTS = ROOT / ".chezmoiscripts"
    HOSTS = ("mac-pro", "mac-air", "nuc", "agentbox-box")

    _converged = {}

    def converge(self):
        """Every provisioning script for the configured host, rendered and concatenated in run order.
        One chezmoi call per host, remembered for the process: the scripts read only the host data."""
        key = self.config.read_text()
        if key not in Deployment._converged:
            paths = (sorted(self.SCRIPTS.glob("run_onchange_before_*.tmpl"))
                     + sorted(self.SCRIPTS.glob("run_onchange_after_*.tmpl")))
            Deployment._converged[key] = subprocess.check_output([
                CHEZMOI, "--config", str(self.config), "--source", str(ROOT),
                "execute-template", "--file", *map(str, paths),
            ], text=True)
        return Deployment._converged[key]

    @staticmethod
    def lib(script):
        """The shared helpers at the top of a rendered provisioning script."""
        start = script.index("failed=()")
        end = script.index("\n}\n", script.index("adopted() {")) + 3
        return script[start:end]

    def section(self, script, name, setup=""):
        """Run one converge section with mocked commands and print its failures."""
        start = script.index("converge_%s() {" % name)
        call = "run converge_%s\n" % name
        body = script[start:script.index(call, start) + len(call)]
        return self.run_script("set -u\n" + self.lib(script) + setup + "\n" + body
                               + 'echo "failed=${failed[*]+${failed[*]}}"\n')

    def test_converge_sections_per_host(self):
        expected = {
            "retired": set(self.HOSTS),
            "mac_uv": {"mac-pro", "mac-air"},
            "brew_bundle": {"mac-pro", "mac-air"},
            "node": {"mac-pro", "mac-air"},
            "linux_tools": {"nuc", "agentbox-box"},
            "uv_tools": set(self.HOSTS),
            "login_shell": {"mac-pro", "mac-air", "agentbox-box"},
            "pi_packages": set(self.HOSTS),
            "pi_models": set(self.HOSTS),
            "herdr_plugins": {"mac-pro", "mac-air", "nuc"},
            "aac_touchid": {"mac-pro", "mac-air"},
            "paseo": {"mac-pro", "mac-air"},
            "zellij_app": {"mac-pro", "mac-air"},
            "omnigent_host": {"mac-pro", "mac-air"},
            "macos_defaults": {"mac-pro", "mac-air"},
            "codexbar": {"mac-pro", "mac-air"},
            "raycast_extensions": {"mac-pro", "mac-air"},
            "rex_server": {"nuc"},
            "rex_tunnel": {"mac-pro", "mac-air"},
            "rex_config": {"mac-pro", "mac-air", "nuc"},
            "rex_preferences": {"mac-pro", "mac-air"},
            "tor_client": {"mac-pro", "mac-air"},
            "lid_sleep_sudoers": {"mac-pro", "mac-air"},
            "vpn_dns": {"mac-pro", "mac-air"},
            "dotfiles_repo": {"mac-pro", "mac-air", "nuc"},
        }
        for host in self.HOSTS:
            with self.subTest(host=host):
                self.configure(host)
                script = self.converge()
                for name, hosts in expected.items():
                    self.assertEqual("\nrun converge_%s\n" % name in script, host in hosts, name)
                self.assertEqual("paseo-setup" in script, host.startswith("mac-"))
                if host.startswith("mac-"):
                    self.assertLess(script.index("run converge_mac_uv\n"), script.index("run converge_retired\n"))
                    self.assertLess(script.index("run converge_retired\n"), script.index("run converge_brew_bundle\n"))

    HOSTS_LINE = b"172.16.255.1 nuc.lan # dotfiles: vpn-dns\n"

    def vpn_dns(self, setup="", admin='/bin/sh -c "$1" vpn-dns "${@:2}"', lookup="ip_address: 172.16.255.1"):
        """Run the section against a hosts file in the temporary folder. No real admin prompt, lookup or signal."""
        self.configure("mac-pro")
        script = self.render(self.script_path("vpn-dns"))
        for real, fake in (("/etc/hosts", self.base / "hosts"), ("/etc/resolver", self.base / "resolver"),
                           ("/usr/bin/killall", self.base / "killall")):
            self.assertIn(real, script)
            script = script.replace(real, str(fake))
        killall = self.base / "killall"
        killall.write_text('#!/bin/sh\necho "$@" >>"$0.log"\n')
        killall.chmod(0o755)
        mocks = """
resolver_file() { :; }
as_admin() { echo asked; %s; }
dscacheutil() { echo '%s'; }
sleep() { :; }
tailscale() { return 1; }
""" % (admin, lookup)
        return self.run_script(
            "set -u\n" + self.lib(script) + script[script.index("as_admin() {"):script.index("run converge_vpn_dns\n")]
            + mocks + setup + '\nrun converge_vpn_dns\necho "failed=${failed[*]+${failed[*]}}"\n')

    def test_nuc_lan_is_added_to_hosts_once(self):
        hosts, log = self.base / "hosts", self.base / "killall.log"
        for before in (b"127.0.0.1\tlocalhost\n", b"127.0.0.1 localhost", b"", b"# 10.0.0.1 nuc.lan\n1.2.3.4 other # nuc.lan\n"):
            with self.subTest(before=before):
                log.unlink(missing_ok=True)
                hosts.write_bytes(before)
                hosts.chmod(0o640)
                inode = hosts.stat().st_ino
                result = self.vpn_dns()
                self.assertIn("asked\nfailed=\n", result.stdout, result.stderr)
                gap = b"\n" if before and not before.endswith(b"\n") else b""
                self.assertEqual(hosts.read_bytes(), before + gap + self.HOSTS_LINE)
                self.assertEqual((hosts.stat().st_ino, hosts.stat().st_mode & 0o777), (inode, 0o640))
                self.assertEqual(log.read_text(), "-HUP mDNSResponder\n")
                self.assertEqual(self.vpn_dns().stdout, "failed=\n", "a second run asks nothing")

    def test_an_existing_nuc_lan_line_is_left_alone(self):
        hosts = self.base / "hosts"
        for line in (b"172.16.255.1 nuc.lan\n", b"172.16.255.1\tbox NUC.Lan. # mine\n"):
            hosts.write_bytes(line)
            self.assertEqual(self.vpn_dns().stdout, "failed=\n")
            self.assertEqual(hosts.read_bytes(), line)
        for line in (b"10.0.0.9 nuc.lan\n", b"172.16.255.1 nuc.lan\n::1 other nuc.lan\n"):
            hosts.write_bytes(line)
            result = self.vpn_dns()
            self.assertEqual(result.stdout, "failed=vpn_dns\n")
            self.assertIn("conflicting nuc.lan entry", result.stderr)
            self.assertEqual(hosts.read_bytes(), line)

    def test_hosts_changes_and_failures_during_the_prompt(self):
        hosts, log = self.base / "hosts", self.base / "killall.log"
        run_it = '/bin/sh -c "$1" vpn-dns "${@:2}"'
        for added, failed in ((b"172.16.255.1 nuc.lan\n", ""), (b"10.0.0.9 nuc.lan\n", "vpn_dns")):
            hosts.write_bytes(b"")
            result = self.vpn_dns(admin="echo '%s' >>\"$3\"; %s" % (added.decode().strip(), run_it))
            self.assertIn("asked\nfailed=%s\n" % failed, result.stdout)
            self.assertEqual(hosts.read_bytes(), added)
        self.assertFalse(log.exists(), "nothing added, nothing refreshed")
        hosts.write_bytes(b"")
        self.assertIn("failed=vpn_dns", self.vpn_dns(admin="return 1").stdout)
        self.assertEqual(hosts.read_bytes(), b"")
        result = self.vpn_dns(lookup="")
        self.assertIn("failed=vpn_dns", result.stdout)
        self.assertIn("still does not resolve", result.stderr)
        hosts.rename(self.base / "real")
        hosts.symlink_to(self.base / "real")
        before = hosts.read_bytes()
        result = self.vpn_dns()
        self.assertEqual(result.stdout, "failed=vpn_dns\n")
        self.assertIn("not a regular file", result.stderr)
        self.assertEqual(hosts.read_bytes(), before)

    @unittest.skipUnless(os.path.exists("/usr/bin/osascript"), "macOS only")
    def test_the_password_prompt_passes_arguments_intact(self):
        self.configure("mac-pro")
        script = self.render(self.script_path("vpn-dns")).replace(" with administrator privileges", "")
        helper = script[script.index("as_admin() {"):script.index("resolver_file() {")]
        result = self.run_script(helper + """as_admin 'printf "%s|" "$@"; echo '"'"'a "b" \\'"'" "it's" 'two  words' </dev/null\n""")
        self.assertEqual(result.stdout, "it's|two  words|a \"b\" \\\n", result.stderr)

    def test_pifi_herdr_profiles_use_the_deployed_cli_without_replacing_local_settings(self):
        override = 'PIFI_CLI="$HOME/.local/bin/pifi-deployed-dev"\n'
        live = '# Local settings\nPIFI_CLI="node old.js"\nPIFI_VIEW="vo"\nPIFI_CLIENT_CONFIG="/local/client.json"\n'
        expected = live.replace('PIFI_CLI="node old.js"\n', override)
        for name in ("default", "fieldgoal", "vo", "pifi-dev"):
            with self.subTest(name=name):
                script = self.render(f"dot_config/private_pifi-herdr/modify_private_{name}.env.tmpl")
                for before, after in (("", override), (live, expected), (expected, expected)):
                    actual = subprocess.check_output(["sh", "-c", script], input=before, text=True)
                    self.assertEqual(actual, after)

        wrapper = ROOT / "dot_local/bin/executable_pifi-deployed-dev"
        fake_node = self.base / "node"
        fake_node.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        fake_node.chmod(0o755)
        result = subprocess.check_output(["sh", str(wrapper), "herdr", "pane", "session id"],
                                         text=True, env=dict(os.environ, HOME=str(self.home),
                                                             PATH=f"{self.base}:{os.environ['PATH']}"))
        self.assertEqual(result.splitlines(), [
            str(self.home / "Library/Application Support/pifi-app/packages/cli/dist/main.js"),
            "herdr", "pane", "session id",
        ])
        desk = self.render(".chezmoiignore")
        self.assertNotIn(".config/pifi-herdr\n", desk)
        self.assertNotIn(".local/bin/pifi-deployed-dev\n", desk)
        self.assertNotIn(".local/bin/pifi\n", desk)
        for host in ("mac-air", "nuc", "agentbox-box"):
            ignore = self.render(".chezmoiignore", {"host": host})
            self.assertIn(".config/pifi-herdr\n", ignore)
            self.assertIn(".local/bin/pifi-deployed-dev\n", ignore)
            self.assertIn(".local/bin/pifi\n", ignore)

    def test_pifi_wrapper_runs_the_deployed_cli_else_the_npm_install(self):
        wrapper = ROOT / "dot_local/bin/executable_pifi"
        fake_node = self.base / "node"
        fake_node.write_text('#!/bin/sh\nprintf "node %s\\n" "$@"\n')
        fake_node.chmod(0o755)
        env = dict(os.environ, HOME=str(self.home), PATH=f"{self.base}:{os.environ['PATH']}")
        app = self.home / "Library/Application Support/pifi-app/packages/cli/dist/main.js"
        app.parent.mkdir(parents=True)
        app.write_text("")
        result = subprocess.check_output(["sh", str(wrapper), "run", "--", "a b"], text=True, env=env)
        self.assertEqual(result.splitlines(), [f"node {app}", "node run", "node --", "node a b"])
        self.assertIn("exec /opt/homebrew/bin/pifi \"$@\"\n", wrapper.read_text())

    def test_pi_models_fingerprint_order_and_manual_discovery(self):
        path = ".chezmoiscripts/run_onchange_after_21-pi-models.sh.tmpl"
        override = {"chezmoi": {"homeDir": str(self.home)}}
        registry = self.home / ".pi/agent/models-store.json"
        registry.parent.mkdir(parents=True)
        for host in self.HOSTS:
            self.configure(host)
            registry.unlink(missing_ok=True)
            missing = self.render(path, override)
            self.assertIn("missing", missing)
            registry.write_text('{}')
            first = self.render(path, override)
            registry.write_text('{"openai":{"models":[]}}')
            second = self.render(path, override)
            self.assertNotEqual(missing, first)
            self.assertNotEqual(first, second)
            subprocess.run([BASH, "-n"], input=second, text=True, check=True)
            script = self.converge()
            self.assertLess(script.index("run converge_pi_packages\n"), script.index("run converge_pi_models\n"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("workflow", ROOT.parent / "bin/workflow.py")
        workflow = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(workflow)
        scripts = sorted(self.SCRIPTS.glob("run_onchange_after_*.sh.tmpl"))
        self.assertIn("pi-models", [workflow.script_name(p) for p in scripts])
        from unittest import mock
        def fake_run(cmd, **kwargs):
            if cmd[1] == "source-path":
                return subprocess.CompletedProcess(cmd, 0, stdout=str(ROOT))
            self.assertEqual(Path(cmd[-1]).name, "run_onchange_after_21-pi-models.sh.tmpl")
            return subprocess.CompletedProcess(cmd, 0, stdout="#!/bin/sh\nexit 0\n")
        with mock.patch.object(workflow, "run", side_effect=fake_run) as render, \
             mock.patch.object(workflow.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as execute:
            self.assertEqual(workflow.converge(["pi-models"]), 0)
            self.assertEqual(render.call_count, 2)
            self.assertEqual(execute.call_count, 2)
            self.assertEqual(execute.call_args.kwargs["env"]["DOTFILES_CONVERGE_MANUAL"], "1")

    def test_pi_models_script_updates_only_slots_and_is_idempotent(self):
        self.configure("nuc")
        settings = self.home / ".pi/agent/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"enabledModels": [], "unrelated": {"keep": 1}}))
        (settings.parent / "models-store.json").write_text(json.dumps({"openai": {"models": [{"id": "gpt-6.10-sol"}]}}))
        script = self.converge()
        result = self.section(script, "pi_models")
        self.assertEqual(result.stdout, "failed=\n", result.stderr)
        data = json.loads(settings.read_text())
        self.assertIn("openai/gpt-6.10-sol", data["enabledModels"])
        self.assertEqual(data["unrelated"], {"keep": 1})
        inode = settings.stat().st_ino
        self.assertEqual(self.section(script, "pi_models").stdout, "failed=\n")
        self.assertEqual(settings.stat().st_ino, inode)

    def test_git_conflict_style_supports_nuc_git(self):
        for host in self.HOSTS:
            with self.subTest(host=host):
                self.configure(host)
                config = self.base / "gitconfig"
                config.write_text(self.render("dot_gitconfig.tmpl"))
                style = subprocess.check_output([
                    "git", "config", "--file", str(config), "--get", "merge.conflictStyle",
                ], text=True).strip()
                self.assertEqual(style, "zdiff3")

    TOR_PLIST = "private_Library/private_LaunchAgents/com.spencerboucher.tor.plist.tmpl"
    TOR_RC = "dot_config/private_tor/torrc.tmpl"

    def test_tor_client_plist_and_torrc(self):
        self.configure("mac-pro")
        home = "/tmp/Tor home & fixtures"
        override = {"chezmoi": {"homeDir": home}}
        rendered = self.render(self.TOR_PLIST, override)
        plist = plistlib.loads(rendered.encode())
        self.assertEqual(plist, {
            "Label": "com.spencerboucher.tor",
            "ProgramArguments": ["/bin/sh", "-c",
                '[ -x /opt/homebrew/bin/tor ] || exit 0; exec /opt/homebrew/bin/tor -f "$HOME/.config/tor/torrc"'],
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
            "StandardErrorPath": home + "/Library/Logs/tor.log",
        })
        fixture = self.base / "tor.plist"
        fixture.write_text(rendered)
        if shutil.which("plutil"):
            subprocess.run(["plutil", "-lint", "--", str(fixture)], check=True, capture_output=True)
        lines = [l for l in self.render(self.TOR_RC, override).splitlines() if l and not l.startswith("#")]
        self.assertEqual(lines, [
            "SocksPort 127.0.0.1:9050",
            "DataDirectory " + home + "/.local/share/tor",
            "ClientOnionAuthDir " + home + "/.config/tor/onion-auth",
            "Log notice file " + home + "/Library/Logs/tor.log",
        ])

    REX = tuple(".chezmoitemplates/converge/rex-%s.sh" % n for n in ("server", "tunnel", "config", "preferences"))
    REX_PLIST = "private_Library/private_LaunchAgents/com.spencerboucher.rex-nuc-tunnel.plist.tmpl"
    NUC_SSH = "private_dot_ssh/private_config.d/private_00-plain-keys"
    REX_WRAPPER = "dot_local/bin/executable_rex-nuc-tunnel.tmpl"

    def test_rex_rendered_transport_and_host_exclusions(self):
        data = json.loads((ROOT / ".chezmoidata/rex.json").read_text())["rex"]
        common = None
        marker = "-- Host-specific navigation endpoint"
        for host in self.HOSTS:
            with self.subTest(host=host):
                self.configure(host)
                mac = host.startswith("mac-")
                override = {"chezmoi": {"homeDir": str(self.home)}}
                lua = self.render("dot_config/rex/init.lua.tmpl", override)
                self.assertEqual(lua.count(marker), 1)
                prefix, tail = lua.split(marker)
                if common is None:
                    common = prefix
                else:
                    self.assertEqual(prefix, common)
                self.assertEqual(lua.count("rex.host{"), int(mac))
                if mac:
                    cli = self.home / "Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
                    socket_path = self.home / data["macSocket"]
                    self.assertIn('rex.host{ label = "nuc", endpoint = %s }' %
                                  json.dumps("unix://" + str(self.home / data["localSocket"])), tail)
                elif host == "nuc":
                    cli = self.home / ".local/bin/rex"
                    socket_path = Path(data["nuc"]["remoteSocket"])
                else:
                    cli = socket_path = None
                assignments = [line.strip() for line in tail.splitlines()
                               if line.strip().startswith(("navigation_cli =", "navigation_home_socket ="))]
                expected = [] if cli is None else [
                    "navigation_cli = " + json.dumps(str(cli)),
                    "navigation_home_socket = " + json.dumps(str(socket_path)),
                ]
                self.assertEqual(assignments, expected)
                ignores = set(self.render(".chezmoiignore").splitlines())
                self.assertEqual(".local/bin/rex-nuc-tunnel" in ignores, not mac)
                self.assertEqual(".ssh/config.d/00-plain-keys" in ignores, not mac)
                self.assertEqual("Library" in ignores, not mac)
                self.assertEqual(".config/systemd/user/rex.service" in ignores, host != "nuc")
                self.assertEqual(".config/systemd/user/default.target.wants/rex.service" in ignores,
                                 host != "nuc")
                self.assertEqual(".config/rex" in ignores, host == "agentbox-box")
                rendered = self.render(self.REX[2])
                self.assertEqual("rex_reload_config()" in rendered, host != "agentbox-box")

    def test_rex_navigation_helper_is_embedded_source_only(self):
        source = self.base / "source"
        for path in (".chezmoidata/rex.json", ".chezmoitemplates/rex-navigation-helper.lua",
                     "dot_config/rex/init.lua.tmpl"):
            destination = source / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, destination)
        helper = source / ".chezmoitemplates/rex-navigation-helper.lua"
        init = source / "dot_config/rex/init.lua.tmpl"
        args = [CHEZMOI, "--config", str(self.config), "--source", str(source),
                "--destination", str(self.home)]
        def render():
            return subprocess.check_output(args + ["execute-template", "--file", str(init)], text=True)
        before = render()
        self.assertIn(helper.read_text(), before)
        managed = subprocess.check_output(args + ["managed", "--path-style", "relative"], text=True)
        self.assertIn(".config/rex/init.lua", managed.splitlines())
        self.assertFalse(any("rex-navigation-helper" in path for path in managed.splitlines()))
        sentinel = "-- isolated helper regression marker"
        helper.write_text(helper.read_text() + "\n" + sentinel + "\n")
        after = render()
        self.assertNotEqual(before, after)
        self.assertNotIn(sentinel, before)
        self.assertIn(sentinel, after)

    def rex_bindings(self):
        lua = self.render("dot_config/rex/init.lua.tmpl")
        bindings = {}
        for line in lua.splitlines():
            if not line.strip().startswith("rex.bind("):
                continue
            match = re.fullmatch(r'\s*rex\.bind\("([^"]+)",\s*"([^"]+)"(?:,\s*\{(.*?)\})?\)\s*', line)
            self.assertIsNotNone(match, "unparsed binding: " + line)
            key, action, fields = match.groups()
            self.assertNotIn(key, bindings, "duplicate binding: " + key)
            args = {}
            if fields:
                for field in fields.split(","):
                    arg = re.fullmatch(r'\s*(\w+)\s*=\s*(?:"([^"]*)"|(\d+))\s*', field)
                    self.assertIsNotNone(arg, "unparsed argument: " + field)
                    name, string, number = arg.groups()
                    self.assertNotIn(name, args)
                    args[name] = string if string is not None else int(number)
            bindings[key] = (action, args)
        return lua, bindings

    def assert_rex_mappings(self, bindings, expected):
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertEqual(bindings.get(key), value)

    def test_rex_herdr_navigation_bindings(self):
        _, bindings = self.rex_bindings()
        expected = {}
        def add(keys, action, **args):
            for key in keys.split():
                expected["ctrl+b>" + key] = (action, args)
        add("c", "new_project_session")
        add("shift+;", "client.palette.toggle")
        add("s f", "pane.go_to")
        add("w", "session.switch")
        add("n", "session.next")
        add("p", "session.previous")
        add("j ctrl+j", "client.tab.next")
        add("k ctrl+k", "client.tab.previous")
        add("enter", "next_program")
        add("ctrl+enter", "next_attention")
        add("ctrl+o ctrl+l", "pane.focus_next")
        add("ctrl+h shift+tab", "pane.focus_previous")
        add("shift+c", "client.tab.new")
        add("shift+t", "client.tab.rename")
        add("shift+x", "client.tab.close")
        add("shift+right alt+l ctrl+n", "client.tab.next")
        add("shift+left alt+h ctrl+p", "client.tab.previous")
        add("shift+'", "pane.split", direction="right")
        add("shift+5", "pane.split", direction="down")
        for key, direction in (("h", "left"), ("l", "right")):
            add(key, "pane.focus", direction=direction)
        for key, direction in zip("hjkl", ("left", "down", "up", "right")):
            add("shift+" + key, "pane.move", direction=direction)
        self.assert_rex_mappings(bindings, expected)

    def test_rex_navigation_repeat_mode(self):
        lua, bindings = self.rex_bindings()
        self.assertRegex(lua, r'rex\.mode\("repeat",\s*\{\s*exclusive\s*=\s*true\s*\}\)')
        expected = {"ctrl+b>ctrl+r": ("client.mode.enter", {"name": "repeat"})}
        for keys, action in (
            ("n", "session.next"), ("p", "session.previous"),
            ("j ctrl+j ctrl+n shift+right alt+l", "client.tab.next"),
            ("k ctrl+k ctrl+p shift+left alt+h", "client.tab.previous"),
            ("ctrl+o ctrl+l", "pane.focus_next"),
            ("ctrl+h shift+tab", "pane.focus_previous"),
            ("enter escape", "client.mode.exit"),
        ):
            expected.update({"repeat/" + key: (action, {}) for key in keys.split()})
        for key, direction in (("h", "left"), ("l", "right")):
            expected["repeat/" + key] = ("pane.focus", {"direction": direction})
        self.assert_rex_mappings(bindings, expected)
        repeat = {key: value for key, value in bindings.items() if key.startswith("repeat/")}
        self.assertEqual(set(repeat), {key for key in expected if key.startswith("repeat/")})
        self.assertFalse(any(action == "pane.resize" or action.endswith((".close", ".delete"))
                             for action, _ in repeat.values()))

    def test_rex_resize_mode(self):
        lua, bindings = self.rex_bindings()
        self.assertRegex(lua, r'rex\.mode\("resize",\s*\{\s*exclusive\s*=\s*true\s*\}\)')
        expected = {"ctrl+b>r": ("client.mode.enter", {"name": "resize"})}
        for key in ("enter", "escape"):
            expected["resize/" + key] = ("client.mode.exit", {})
        for key, direction in zip("hjkl", ("left", "down", "up", "right")):
            for chord, amount in ((direction, 1), (key, 1), ("ctrl+" + key, 5)):
                expected["resize/" + chord] = ("pane.resize", {"direction": direction, "amount": amount})
        self.assert_rex_mappings(bindings, expected)
        self.assertEqual({key for key in bindings if key.startswith("resize/")},
                         {key for key in expected if key.startswith("resize/")})
        self.assert_rex_mappings(bindings, {
            "ctrl+b>ctrl+h": ("pane.focus_previous", {}),
            "ctrl+b>ctrl+j": ("client.tab.next", {}),
            "ctrl+b>ctrl+k": ("client.tab.previous", {}),
            "ctrl+b>ctrl+l": ("pane.focus_next", {}),
            "repeat/ctrl+h": ("pane.focus_previous", {}),
            "repeat/ctrl+j": ("client.tab.next", {}),
            "repeat/ctrl+k": ("client.tab.previous", {}),
            "repeat/ctrl+l": ("pane.focus_next", {}),
        })

    def test_rex_sidebar_navigation_bindings_consistent_across_hosts(self):
        for host in ("mac-pro", "mac-air", "nuc"):
            with self.subTest(host=host):
                self.configure(host)
                _, bindings = self.rex_bindings()
                expected = {}
                for prefix in ("ctrl+b>", "repeat/"):
                    for key in ("j", "ctrl+j"):
                        expected[prefix + key] = ("client.tab.next", {})
                    for key in ("k", "ctrl+k"):
                        expected[prefix + key] = ("client.tab.previous", {})
                    expected[prefix + "n"] = ("session.next", {})
                    expected[prefix + "p"] = ("session.previous", {})
                for key, direction in (("j", "down"), ("k", "up")):
                    for chord, amount in ((key, 1), ("ctrl+" + key, 5)):
                        expected["resize/" + chord] = ("pane.resize", {"direction": direction, "amount": amount})
                self.assert_rex_mappings(bindings, expected)

    def test_rex_external_pin_is_immutable_and_nuc_only(self):
        pin = json.loads((ROOT / ".chezmoidata/linux.json").read_text())["linux"]["releases"]["rex"]
        self.assertEqual(pin["provider"], "superlogical")
        self.assertEqual(pin["hosts"], ["nuc"])
        self.assertEqual(pin["tag"], "01d6c4fe68668db3521570d7fbc9b6b112b1e572")
        for host in self.HOSTS:
            with self.subTest(host=host):
                self.configure(host)
                os_name = "darwin" if host.startswith("mac-") else "linux"
                externals = tomllib.loads(self.render(".chezmoiexternal.toml.tmpl",
                                                     {"chezmoi": {"arch": "amd64", "os": os_name}}))
                if host != "nuc":
                    self.assertNotIn(".local/bin/rex", externals)
                    continue
                entry = externals[".local/bin/rex"]
                self.assertEqual(entry, {
                    "type": "archive-file", "executable": True, "path": "rex",
                    "url": "https://blob.superlogical.com/download/rex/snapshot/"
                           + pin["tag"] + "/rex-linux-amd64.tar.gz",
                    "checksum": {"sha256": "2874bb64dacb120eac8cae71ff9b6660479a654a9f89c6cd29cdc88372b7ee2d"},
                })
                self.assertEqual(pin["sha256"]["amd64"], entry["checksum"]["sha256"])
                self.assertEqual(pin["members"]["amd64"], {"rex": entry["path"]})

    def test_rex_mac_plist(self):
        for host in ("mac-pro", "mac-air"):
            with self.subTest(host=host):
                self.configure(host)
                home = "/tmp/Rex home & fixtures"
                override = {"chezmoi": {"homeDir": home}}
                rendered = self.render(self.REX_PLIST, override)
                plist = plistlib.loads(rendered.encode())
                self.assertEqual(plist, {
                    "Label": "com.spencerboucher.rex-nuc-tunnel",
                    "ProgramArguments": [home + "/.local/bin/rex-nuc-tunnel"],
                    "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
                    "StandardErrorPath": home + "/Library/Logs/rex-nuc-tunnel.log",
                })
                fixture = self.base / "rex.plist"
                fixture.write_text(rendered)
                if shutil.which("plutil"):
                    subprocess.run(["plutil", "-lint", "--", str(fixture)],
                                   check=True, capture_output=True)

    @staticmethod
    def ssh_options(config, host, *extra, command=()):
        """`ssh -G` of a fixture config: {key: [values]} (forwards repeat). It never connects."""
        parsed = subprocess.run(["ssh", "-F", str(config), "-G", *extra, host, *command],
                                text=True, capture_output=True)
        if parsed.returncode:
            raise AssertionError(parsed.stderr)
        options = {}
        for line in parsed.stdout.splitlines():
            key, _, value = line.partition(" ")
            options.setdefault(key, []).append(value)
        return options

    SSH_MODIFIER = "private_dot_ssh/modify_private_config.tmpl"

    def ssh_modify(self, host, text):
        self.configure(host)
        script = self.base / "modify_ssh_config"
        script.write_text(self.render(self.SSH_MODIFIER, {"chezmoi": {"homeDir": str(self.home)}}))
        script.chmod(0o755)
        out = subprocess.run([str(script)], input=text, capture_output=True, text=True,
                             env=dict(os.environ, HOME=str(self.home)))
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def hand_kept_ssh_config(self):
        notify = "%s/.local/state/claude-notify.sock" % self.home
        return "\n".join([
            "Host nuc", "  HostName nuc.lan", "  User spencer", "  ServerAliveInterval 15",
            "  ServerAliveCountMax 6", "    RemoteForward 18339 127.0.0.1:18339  ",
            "    RemoteForward 7877 %s # notify" % notify, "    RemoteForward 9000 127.0.0.1:9000",
            "    ControlMaster no", "",
            "Host nuc-mdns", "  HostName nuc.local", "  User spencer",
            "\tRemoteForward 18339 127.0.0.1:18339", "\tremoteforward 7877 %s" % notify, "",
            "Host overmatch", "  HostName 192.0.2.1", "  RemoteForward 7877 %s" % notify,
            "  RemoteForward 18339 127.0.0.1:18339", "",
            "Match host other", "  RemoteForward 18339 127.0.0.1:18339", ""])

    def test_ssh_config_modifier_drops_only_the_old_nuc_forwards(self):
        text = self.hand_kept_ssh_config()
        mac = self.ssh_modify("mac-pro", text)
        removed = [l[1:] for l in difflib.ndiff(text.splitlines(), mac.splitlines()) if l.startswith("- ")]
        self.assertEqual([l.split()[1] for l in removed], ["18339", "7877", "18339", "7877"])
        self.assertEqual(mac.count("Include ~/.ssh/config.d/*"), 1)
        self.assertIn("RemoteForward 9000 127.0.0.1:9000", mac)
        self.assertIn("ControlMaster no", mac)
        self.assertEqual(mac.count("RemoteForward 7877"), 1)  # overmatch keeps its own
        self.assertEqual(mac.count("RemoteForward 18339"), 2)  # overmatch and the Match block
        self.assertEqual(self.ssh_modify("mac-pro", mac), mac)  # idempotent
        self.assertEqual(self.ssh_modify("mac-air", ""), "Include ~/.ssh/config.d/*\n\n\n")
        nuc = self.ssh_modify("nuc", text)
        self.assertEqual(nuc, "Include ~/.ssh/config.d/*\n\n" + text.rstrip("\n") + "\n")

    @unittest.skipUnless(shutil.which("ssh"), "ssh is not installed")
    def test_nuc_forwards_follow_the_session_type(self):
        """The managed stanza ahead of the hand-kept config, as ~/.ssh/config reads them:
        a login shell gets the clipboard forward, a command or tunnel none but its own."""
        probe = subprocess.run(["ssh", "-F", "/dev/null", "-G", "-o", "SessionType=none", "x"],
                               capture_output=True, text=True)
        if probe.returncode:
            self.skipTest("this OpenSSH has no SessionType (the managed stanza is Mac-only)")
        managed = (ROOT / self.NUC_SSH).read_text()
        self.assertNotRegex(managed, r"(?im)^\s*(LocalForward|DynamicForward|StreamLocalBindUnlink)")
        self.assertNotRegex(managed, r"(?im)^\s*Host\s+nuc-direct")
        config = self.base / "ssh_config"
        hand_kept = self.ssh_modify("mac-pro", self.hand_kept_ssh_config())
        config.write_text(hand_kept.replace("Include ~/.ssh/config.d/*", managed, 1)
                          + "\nMatch all\n  IdentityAgent /tmp/bitwarden.sock\n")
        clipboard = ["18339 [127.0.0.1]:18339"]
        for host in ("nuc", "nuc-mdns"):
            shell = self.ssh_options(config, host)
            self.assertEqual(shell.get("remoteforward"), clipboard + ["9000 [127.0.0.1]:9000"] * (host == "nuc"), host)
            self.assertEqual(shell["batchmode"], ["no"])
            self.assertEqual(shell["identityfile"], ["~/.ssh/nuc_ed25519"])
            self.assertEqual(shell["identityagent"], ["none"])
        self.assertEqual(self.ssh_options(config, "nuc")["serveralivecountmax"], ["6"])
        automation = {
            "batchmode": "yes", "stricthostkeychecking": "true", "controlmaster": "false",
            "exitonforwardfailure": "yes", "connecttimeout": "10", "serveraliveinterval": "15",
            "serveralivecountmax": "3", "streamlocalbindmask": "0177",
        }
        sessions = {
            "command": (("spencer@nuc",), ("id",)), "shoulder resolve": (("-T", "nuc"), ("resolve",)),
            "tty command": (("-tt", "nuc"), ("herdr",)), "tunnel": (("-NT", "nuc"), ()),
        }
        for name, (args, command) in sessions.items():
            options = self.ssh_options(config, args[-1], *args[:-1], command=command)
            # The hand-kept 9000 stays on every session of that stanza; nothing else does.
            self.assertEqual(options.get("remoteforward"), ["9000 [127.0.0.1]:9000"], name)
            self.assertNotIn("localforward", options, name)
            for key, expected in automation.items():
                self.assertEqual(options[key], [expected], (name, key))
            self.assertEqual(options["streamlocalbindunlink"], ["no"], name)
        local, remote = "/tmp/Rex home & fixtures/nuc.sock", "/run/user/1000/rex/server.sock"
        rex = self.ssh_options(config, "nuc", "-NT", "-o", "StreamLocalBindUnlink=yes", "-L", local + ":" + remote)
        self.assertEqual(rex["localforward"], [local + " " + remote])
        self.assertEqual(rex["streamlocalbindunlink"], ["yes"])
        self.assertNotIn(clipboard[0], rex.get("remoteforward", []))
        share = "/home/spencer/.cache/agent-shoulder/%s/s.sock" % ("a" * 32)
        shoulder = self.ssh_options(config, "nuc", "-T", "-R", share + ":127.0.0.1:4321", command=("receive",))
        forwards = [f for f in shoulder["remoteforward"] if not f.startswith("9000 ")]
        self.assertEqual(len(forwards), 1)
        self.assertTrue(forwards[0].startswith(share + " ") and forwards[0].endswith(":4321"), forwards)
        self.assertEqual(shoulder["exitonforwardfailure"], ["yes"])
        github = self.ssh_options(config, "github.com")
        self.assertEqual(github["identityfile"], ["~/.ssh/github_ed25519"])
        self.assertEqual(github["batchmode"], ["no"])
        other = self.ssh_options(config, "overmatch")
        self.assertEqual(len(other["remoteforward"]), 2)
        self.assertEqual(other["batchmode"], ["no"])

    def test_retired_per_tool_nuc_aliases(self):
        remove = (ROOT / ".chezmoiremove").read_text().splitlines()
        for target, source in ((".ssh/config.d/00-rex-nuc", "private_dot_ssh/private_config.d/private_00-rex-nuc.tmpl"),
                               (".ssh/config.d/00-shoulder-nuc", "private_dot_ssh/private_config.d/private_00-shoulder-nuc")):
            self.assertIn(target, remove)
            self.assertFalse((ROOT / source).exists())
        rex = json.loads((ROOT / ".chezmoidata/rex.json").read_text())["rex"]["nuc"]
        self.assertFalse({"alias", "destination", "user"} & set(rex))
        # The tunnel's script reruns (and reloads the job) when the shared SSH definition changes.
        script = (ROOT / ".chezmoiscripts/run_onchange_after_66-rex-tunnel.sh.tmpl").read_text()
        self.assertIn('include "%s" | sha256sum' % self.NUC_SSH, script)

    def test_rex_wrapper_quotes_home_and_uses_manifest(self):
        self.home = self.base / "home with spaces"
        self.home.mkdir()
        data = json.loads((ROOT / ".chezmoidata/rex.json").read_text())["rex"]
        data["localSocket"] = ".local/state/rex custom/ssh/nuc.sock"
        data["nuc"]["remoteSocket"] = "/run/user/1000/rex fixture/server.sock"
        wrapper = self.render(self.REX_WRAPPER, {"rex": data})
        self.assertIn("umask 077", wrapper)
        ssh = self.base / "fake ssh"
        ssh.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >"$HOME/ssh-args"\n'
                       'umask >"$HOME/ssh-umask"\n')
        ssh.chmod(0o755)
        # Replace only the absolute executable in a fixture copy, never run a real tunnel.
        result = self.run_script(wrapper.replace("/usr/bin/ssh", shlex.quote(str(ssh))))
        self.assertEqual(result.returncode, 0, result.stderr)
        directory = self.home / Path(data["localSocket"]).parent
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.home / "ssh-args").read_text().splitlines(), [
            "-NT", "-o", "StreamLocalBindUnlink=yes",
            "-L", "%s/%s:%s" % (self.home, data["localSocket"], data["nuc"]["remoteSocket"]),
            "nuc"])
        self.assertEqual(int((self.home / "ssh-umask").read_text().strip(), 8), 0o077)
        self.assertNotIn("StrictHostKeyChecking", wrapper)

    def test_rex_nuc_unit_and_enablement_link(self):
        self.configure("nuc")
        unit = self.render("dot_config/systemd/user/rex.service")
        for line in (
            "Type=simple", "RuntimeDirectory=rex", "RuntimeDirectoryMode=0700", "Restart=on-failure",
            "RestartSec=5", "KillMode=mixed", "TimeoutStopSec=30", "WantedBy=default.target",
        ):
            self.assertIn(line, unit.splitlines())
        command = next(l.split("=", 1)[1] for l in unit.splitlines() if l.startswith("ExecStart="))
        argv = shlex.split(command)
        self.assertEqual(argv[:2], ["/usr/bin/zsh", "-c"])
        self.assertEqual(len(argv), 3)
        self.assertEqual(argv[2], 'exec "$HOME/.local/bin/rex" server run --listen '
                         'unix://%t/rex/server.sock --socket-mode 0600 --log-format text')
        subprocess.run(["bash", "-n"], input=argv[2], text=True, check=True)
        link = self.render("dot_config/systemd/user/default.target.wants/symlink_rex.service.tmpl",
                           {"chezmoi": {"homeDir": str(self.home)}})
        self.assertEqual(link.strip(), str(self.home / ".config/systemd/user/rex.service"))

    def rex_file(self, path, content="fixture\n", executable=False):
        target = self.home / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        if executable:
            target.chmod(0o755)
        return target

    def rex_socket(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(path))

    def rex_fixture(self, host="nuc", active=True, local_socket=True, terminfo=True, need_reload=False):
        self.configure(host)
        self.rex_file(".config/rex/init.lua")
        self.rex_file(".config/systemd/user/rex.service")
        self.rex_file(".local/bin/rex", executable=True)
        self.rex_file(".ssh/nuc_ed25519")
        self.rex_file("Library/LaunchAgents/com.spencerboucher.rex-nuc-tunnel.plist")
        self.rex_file(".local/bin/rex-nuc-tunnel", executable=True)
        self.rex_file(".ssh/config.d/00-plain-keys")
        if active:
            self.rex_file("active")
        if terminfo:
            self.rex_file("terminfo")
        if need_reload:
            self.rex_file("need-reload")
        data = json.loads((ROOT / ".chezmoidata/rex.json").read_text())["rex"]
        data["nuc"]["remoteSocket"] = str(self.home / "server.sock")
        # Keep the test socket below the Unix-domain path-length limit on macOS.
        data["macSocket"] = "mac.sock"
        if local_socket:
            self.rex_socket(self.home / ("server.sock" if host == "nuc" else "mac.sock"))
        self.rex_data = data

    REX_MOCKS = r'''
log() { printf '%s\n' "$*" >>"$HOME/calls"; }
id() { echo 1000; }
sleep() { log "sleep $*"; }
loginctl() { log "loginctl $*"; echo "${LINGER-yes}"; }
sudo() { log "FORBIDDEN sudo $*"; return 99; }
ssh() { log "FORBIDDEN ssh $*"; return 99; }
defaults() { log "FORBIDDEN defaults $*"; return 99; }
killall() { log "FORBIDDEN killall $*"; return 99; }
python3() { log "python3 $*"; return "${PREFERENCES_FAIL-0}"; }
systemctl() {
    log "systemctl $*"
    case "$*" in
        '--user show rex.service -p NeedDaemonReload --value') [ -f "$HOME/need-reload" ] && echo yes || echo no ;;
        '--user daemon-reload')
            [ "${DAEMON_FAIL-0}" = 0 ] || return 1
            rm -f "$HOME/need-reload" ;;
        '--user is-active --quiet rex.service') [ -f "$HOME/active" ] ;;
        '--user start rex.service')
            [ "${START_FAIL-0}" = 0 ] || return 1
            touch "$HOME/active"
            [ ! -S "$HOME/staged.sock" ] || mv "$HOME/staged.sock" "$HOME/server.sock" ;;
        *) log "FORBIDDEN systemctl $*"; return 99 ;;
    esac
}
infocmp() { log "infocmp $*"; [ -f "$HOME/terminfo" ]; }
rex() {
    log "rex $*"
    case "$*" in
        'config check '*) return "${CHECK_FAIL-0}" ;;
        *' config reload') return "${RELOAD_FAIL-0}" ;;
        *' server status --json')
            [ "${STATUS_FAIL-0}" = 0 ] || return 1
            if [ "${STATUS_DELAY-0}" -gt 0 ]; then STATUS_DELAY=$((STATUS_DELAY-1)); return 1; fi ;;
        'terminfo setup --entry-only')
            [ "${TERMINFO_FAIL-0}" = 0 ] || return 1
            [ "${TERMINFO_STALE-0}" = 1 ] || touch "$HOME/terminfo" ;;
        *) log "FORBIDDEN rex $*"; return 99 ;;
    esac
}
launchctl() {
    log "launchctl $*"
    case "$1" in
        print) [ -f "$HOME/loaded" ] ;;
        bootout)
            [ "${BOOTOUT_FAIL-0}" = 0 ] || return 1
            [ "${BOOTOUT_STALE-0}" = 1 ] || rm -f "$HOME/loaded" ;;
        bootstrap)
            [ ! -f "$HOME/loaded" ] || return 1
            [ "${BOOTSTRAP_FAIL-0}" = 0 ] || return 1
            if [ "${BOOTSTRAP_ONCE-0}" = 1 ] && [ ! -f "$HOME/bootstrap-attempt" ]; then
                touch "$HOME/bootstrap-attempt"; return 1
            fi
            [ "${BOOTSTRAP_STALE-0}" = 1 ] || touch "$HOME/loaded" ;;
        *) log "FORBIDDEN launchctl $*"; return 99 ;;
    esac
}
'''
    # bin/converge sets this: a run without an input change must not reload services.
    MANUAL = "export DOTFILES_CONVERGE_MANUAL=1"
    TUNNEL_ONLY = "run converge_rex_tunnel"

    def run_rex(self, setup="", call=None):
        """Source the four Rex provisioning bodies so the real reload helper participates."""
        script = "\n".join(self.render(path, {"rex": self.rex_data}) for path in self.REX)
        if call is not None:
            script = re.sub(r"^run converge_rex_\w+\n", "", script, flags=re.MULTILINE)
            script += "\n" + call + "\n"
        self.rex_file("calls", "")
        result = self.run_script("set -u\n" + self.render(".chezmoitemplates/converge/lib.sh")
                                 + self.REX_MOCKS + "\n" + setup + "\n" + script
                                 + '\necho "failed=${failed[*]+${failed[*]}}"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("FORBIDDEN", self.rex_calls())
        return result

    def rex_calls(self):
        return (self.home / "calls").read_text()

    def assert_rex_success(self, result, silent=False):
        self.assertEqual(result.stderr, "")
        if silent:
            self.assertEqual(result.stdout, "failed=\n")
        else:
            self.assertTrue(result.stdout.endswith("failed=\n"), result.stdout)

    def test_rex_nuc_first_start_then_converged_noop_and_definition_changes(self):
        self.rex_fixture(active=False, local_socket=False, terminfo=False, need_reload=True)
        self.rex_socket(self.home / "staged.sock")
        first = self.run_rex("STATUS_DELAY=2")
        self.assert_rex_success(first)
        calls = self.rex_calls()
        for command in ("systemctl --user daemon-reload", "systemctl --user start rex.service",
                        "rex terminfo setup --entry-only", " config reload"):
            self.assertEqual(calls.count(command), 1, calls)
        self.assertEqual(calls.count("sleep 0.25"), 2)
        # Converged: the server script does nothing; rex-config still reloads Lua.
        self.assert_rex_success(self.run_rex())
        calls = self.rex_calls()
        for command in ("daemon-reload", " start ", "terminfo setup", "restart"):
            self.assertNotIn(command, calls)
        self.assertEqual(calls.count(" config reload"), 1)
        # A new unit only reloads systemd metadata; a new pin never touches the live server.
        self.rex_file("need-reload")
        self.assert_rex_success(self.run_rex())
        calls = self.rex_calls()
        self.assertEqual(calls.count("daemon-reload"), 1)
        self.assertNotIn(" start ", calls)
        self.assertNotIn("restart", calls)

    def test_rex_nuc_unmanaged_socket_guard(self):
        self.rex_fixture(active=False)
        result = self.run_rex()
        self.assertIn("failed=rex_server\n", result.stdout)
        self.assertIn("unmanaged socket exists", result.stderr)
        self.assertNotIn("systemctl --user start", self.rex_calls())
        self.assertNotIn("terminfo", self.rex_calls())

    def test_rex_nuc_missing_linger_is_actionable_without_mutation(self):
        self.rex_fixture(local_socket=False)
        result = self.run_rex("LINGER=no")
        self.assertIn("failed=rex_server\n", result.stdout)
        self.assertIn("loginctl enable-linger", result.stderr)
        self.assertTrue(self.rex_calls().startswith("loginctl show-user 1000 -p Linger --value\n"))
        self.assertNotIn("systemctl", self.rex_calls())

    def test_rex_nuc_failed_start_and_readiness_retry(self):
        self.rex_fixture(active=False, local_socket=False)
        self.rex_socket(self.home / "staged.sock")
        result = self.run_rex("START_FAIL=1")
        self.assertIn("failed=rex_server\n", result.stdout)
        self.assertNotIn("server status", self.rex_calls())
        result = self.run_rex("STATUS_FAIL=1")
        self.assertIn("failed=rex_server rex_config\n", result.stdout)
        self.assertIn("did not become ready", result.stderr)
        # Twenty readiness probes, plus rex-config's own check of the socket the start created.
        self.assertEqual(self.rex_calls().count("server status --json"), 21)
        self.assertEqual(self.rex_calls().count("sleep 0.25"), 20)
        self.assertNotIn("config reload", self.rex_calls())
        self.assert_rex_success(self.run_rex())
        self.assertNotIn("systemctl --user start", self.rex_calls())

    def test_rex_nuc_daemon_reload_failure_fails_section_and_retries(self):
        self.rex_fixture(need_reload=True)
        result = self.run_rex("DAEMON_FAIL=1")
        self.assertIn("failed=rex_server\n", result.stdout)
        self.assertNotIn("is-active", self.rex_calls())
        self.assert_rex_success(self.run_rex())
        self.assertIn("daemon-reload", self.rex_calls())

    def test_rex_nuc_terminfo_failure_and_readback_failure_retry(self):
        self.rex_fixture(terminfo=False)
        for setup in ("TERMINFO_FAIL=1", "TERMINFO_STALE=1"):
            with self.subTest(setup=setup):
                result = self.run_rex(setup)
                self.assertIn("failed=rex_server\n", result.stdout)
                self.assertIn("rex terminfo setup --entry-only", self.rex_calls())
                self.assertFalse((self.home / "terminfo").exists())
        self.assertIn("did not converge", result.stderr)
        self.assert_rex_success(self.run_rex())
        self.assertTrue((self.home / "terminfo").exists())
        self.assert_rex_success(self.run_rex())
        self.assertNotIn("terminfo setup", self.rex_calls())

    def test_rex_nuc_lua_failures_propagate_without_restarting_server(self):
        self.rex_fixture()
        for setup in ("CHECK_FAIL=1", "RELOAD_FAIL=1"):
            with self.subTest(setup=setup):
                result = self.run_rex(setup)
                self.assertIn("failed=rex_config\n", result.stdout)
                self.assertNotIn("systemctl --user start", self.rex_calls())
                self.assertNotIn("restart", self.rex_calls())
        self.assert_rex_success(self.run_rex())
        self.assertEqual(self.rex_calls().count("config reload"), 1)
        self.assertNotIn("restart", self.rex_calls())

    def test_rex_lua_real_helper_validates_and_reloads(self):
        self.rex_fixture("mac-pro")
        call = 'run_config() { rex_reload_config "$HOME/mac.sock"; }; run run_config'
        # Use the real helper, not a stub that would conceal failed validation/reload/status.
        for setup in ("CHECK_FAIL=1", "STATUS_FAIL=1", "RELOAD_FAIL=1"):
            with self.subTest(setup=setup):
                result = self.run_rex(setup, call)
                self.assertIn("failed=run_config", result.stdout)
                if setup == "CHECK_FAIL=1":
                    self.assertNotIn("server status", self.rex_calls())
                    self.assertNotIn("config reload", self.rex_calls())
                elif setup == "STATUS_FAIL=1":
                    self.assertIn("socket exists but its server is unavailable", result.stderr)
                    self.assertNotIn("config reload", self.rex_calls())
        self.assert_rex_success(self.run_rex(call=call))
        self.assertIn('rex --autostart=false -S %s --timeout 3s server status --json' %
                      (self.home / "mac.sock"), self.rex_calls())
        self.assertIn('rex --autostart=false -S %s config reload' %
                      (self.home / "mac.sock"), self.rex_calls())
        self.rex_file(".config/rex/init.lua", "changed Lua\n")
        self.assert_rex_success(self.run_rex(call=call))
        self.assertEqual(self.rex_calls().count("config reload"), 1)
        self.assertNotIn("restart", self.rex_calls())

    def test_rex_lua_stopped_app_is_validated_but_not_started(self):
        self.rex_fixture("mac-pro", local_socket=False)
        call = 'run_config() { rex_reload_config "$HOME/mac.sock"; }; run run_config'
        for _ in range(2):
            self.assert_rex_success(self.run_rex(call=call), silent=True)
            self.assertEqual(self.rex_calls(), 'rex config check %s\n' %
                             (self.home / ".config/rex/init.lua"))

    def test_rex_mac_tunnel_first_converged_and_each_definition_change(self):
        self.rex_fixture("mac-pro")
        self.assert_rex_success(self.run_rex(call=self.TUNNEL_ONLY))
        self.assertEqual(self.rex_calls().count("launchctl bootstrap "), 1)
        self.assertNotIn("bootout", self.rex_calls())
        # Converged and loaded: a manual run only ensures it is loaded.
        self.assert_rex_success(self.run_rex(self.MANUAL, self.TUNNEL_ONLY), silent=True)
        for command in ("bootstrap", "bootout", "config reload"):
            self.assertNotIn(command, self.rex_calls())
        # The script only runs when an input changed: a loaded job is reloaded exactly once.
        for path in ("Library/LaunchAgents/com.spencerboucher.rex-nuc-tunnel.plist",
                     ".local/bin/rex-nuc-tunnel", ".ssh/config.d/00-plain-keys"):
            with self.subTest(path=path):
                with (self.home / path).open("a") as out:
                    out.write("changed\n")
                self.assert_rex_success(self.run_rex(call=self.TUNNEL_ONLY))
                calls = self.rex_calls()
                self.assertEqual(calls.count("launchctl bootout gui/1000/com.spencerboucher.rex-nuc-tunnel"), 1)
                self.assertEqual(calls.count("launchctl bootstrap gui/1000 "), 1)
                self.assertNotIn("config reload", calls)
                self.assertNotIn("restart", calls)
        # launchd lost the job: a manual run loads it, without a bootout.
        (self.home / "loaded").unlink()
        self.assert_rex_success(self.run_rex(self.MANUAL, self.TUNNEL_ONLY))
        self.assertEqual(self.rex_calls().count("launchctl bootstrap "), 1)
        self.assertNotIn("bootout", self.rex_calls())

    def test_rex_tunnel_adopts_legacy_stamp(self):
        self.rex_fixture("mac-pro", local_socket=False)
        self.rex_file("loaded")
        files = ("Library/LaunchAgents/com.spencerboucher.rex-nuc-tunnel.plist",
                 ".local/bin/rex-nuc-tunnel", ".ssh/config.d/00-plain-keys")
        key = "".join(hashlib.sha256((self.home / f).read_bytes()).hexdigest() + " " for f in files)
        stamp = self.home / ".local/state/dotfiles/converge/rex-tunnel"
        stamp.parent.mkdir(parents=True)
        stamp.write_text(key + "\n")
        self.assert_rex_success(self.run_rex(call=self.TUNNEL_ONLY), silent=True)
        self.assertNotIn("bootout", self.rex_calls())
        self.assertNotIn("bootstrap", self.rex_calls())
        self.assertFalse(stamp.exists())
        # A stale stamp is not adopted: the changed job is reloaded.
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text("old\n")
        self.assert_rex_success(self.run_rex(call=self.TUNNEL_ONLY))
        self.assertEqual(self.rex_calls().count("launchctl bootout "), 1)
        self.assertEqual(self.rex_calls().count("launchctl bootstrap "), 1)

    def test_rex_mac_lua_drift_reloads_only_local_server_not_tunnel(self):
        self.rex_fixture("mac-pro")
        self.assert_rex_success(self.run_rex())
        self.rex_file(".config/rex/init.lua", "changed Lua\n")
        result = self.run_rex("RELOAD_FAIL=1; " + self.MANUAL)
        self.assertIn("failed=rex_config\n", result.stdout)
        self.assertNotIn("bootstrap", self.rex_calls())
        self.assertNotIn("bootout", self.rex_calls())
        self.assert_rex_success(self.run_rex(self.MANUAL))
        self.assertEqual(self.rex_calls().count("config reload"), 1)
        self.assertNotIn("bootstrap", self.rex_calls())
        self.assertNotIn("bootout", self.rex_calls())
        self.assertNotIn(self.rex_data["localSocket"], self.rex_calls())

    def test_rex_mac_tunnel_bootstrap_failure_readback_and_bounded_retry(self):
        self.rex_fixture("mac-air", local_socket=False)
        for setup in ("BOOTSTRAP_FAIL=1", "BOOTSTRAP_STALE=1"):
            with self.subTest(setup=setup):
                result = self.run_rex(setup)
                self.assertIn("failed=rex_tunnel\n", result.stdout)
                self.assertIn("python3 -B", self.rex_calls())  # Other scripts' sections still run.
        result = self.run_rex("BOOTSTRAP_ONCE=1")
        self.assert_rex_success(result)
        self.assertEqual(self.rex_calls().count("launchctl bootstrap "), 2)
        self.assertIn("sleep 2", self.rex_calls())

    def test_rex_mac_tunnel_bootout_failure_fails_and_retries(self):
        self.rex_fixture("mac-pro", local_socket=False)
        self.assert_rex_success(self.run_rex())
        self.rex_file(".ssh/config.d/00-plain-keys", "new definition\n")
        result = self.run_rex("BOOTOUT_FAIL=1")
        self.assertIn("failed=rex_tunnel\n", result.stdout)
        self.assertNotIn("bootstrap", self.rex_calls())
        self.assert_rex_success(self.run_rex())
        self.assertEqual(self.rex_calls().count("launchctl bootout "), 1)
        self.assertEqual(self.rex_calls().count("launchctl bootstrap "), 1)

    def test_rex_mac_tunnel_stale_bootout_is_bounded(self):
        self.rex_fixture("mac-air", local_socket=False)
        self.assert_rex_success(self.run_rex())
        self.rex_file(".ssh/config.d/00-plain-keys", "new definition\n")
        result = self.run_rex("BOOTOUT_STALE=1")
        self.assertIn("failed=rex_tunnel\n", result.stdout)
        self.assertEqual(self.rex_calls().count("sleep 0.5"), 20)
        self.assertEqual(self.rex_calls().count("launchctl bootstrap "), 2)
        self.assert_rex_success(self.run_rex())

    def test_rex_prerequisite_failures_do_not_mutate_services(self):
        self.rex_fixture()
        for path in (".local/bin/rex", ".config/systemd/user/rex.service"):
            with self.subTest(path=path):
                target = self.home / path
                target.unlink()
                result = self.run_rex()
                self.assertIn("failed=rex_server\n", result.stdout)
                self.assertIn("pinned binary or user unit missing", result.stderr)
                self.assertNotIn("systemctl", self.rex_calls())
                self.assertNotIn("loginctl", self.rex_calls())
                self.rex_file(path, executable=path.endswith("/rex"))
        self.configure("mac-pro")
        for path in (".ssh/nuc_ed25519", "Library/LaunchAgents/com.spencerboucher.rex-nuc-tunnel.plist",
                     ".local/bin/rex-nuc-tunnel", ".ssh/config.d/00-plain-keys"):
            with self.subTest(path=path):
                (self.home / path).unlink()
                result = self.run_rex()
                self.assertIn("failed=rex_tunnel\n", result.stdout)
                self.assertIn("tunnel definition or ~/.ssh/nuc_ed25519 missing", result.stderr)
                self.assertNotIn("launchctl", self.rex_calls())
                self.rex_file(path, executable=path.endswith("rex-nuc-tunnel"))

    def test_rex_lua_missing_cli_or_config_is_not_silently_accepted(self):
        self.rex_fixture("mac-pro", local_socket=False)
        call = 'run_config() { rex_reload_config "$HOME/mac.sock"; }; run run_config'
        setup = 'have() { [ "$1" != rex ] && command -v "$1" >/dev/null 2>&1; }'
        result = self.run_rex(setup, call)
        self.assertIn("failed=run_config", result.stdout)
        self.assertIn("CLI or Lua config missing", result.stderr)
        self.assertEqual(self.rex_calls(), "")
        (self.home / ".config/rex/init.lua").unlink()
        result = self.run_rex(call=call)
        self.assertIn("failed=run_config", result.stdout)
        self.assertIn("CLI or Lua config missing", result.stderr)
        self.assertEqual(self.rex_calls(), "")

    def test_rex_mac_offline_tunnel_is_supervised_not_connectivity_checked(self):
        self.rex_fixture("mac-air", local_socket=False)
        # No local Rex app or forwarded endpoint; remote connectivity is not apply drift.
        self.assert_rex_success(self.run_rex("STATUS_FAIL=1"))
        self.assertTrue((self.home / "loaded").exists())
        self.assert_rex_success(self.run_rex("STATUS_FAIL=1; " + self.MANUAL), silent=True)
        self.assertNotIn("server status", self.rex_calls())
        self.assertNotIn("bootstrap", self.rex_calls())
        self.assertNotIn("bootout", self.rex_calls())

    def test_rex_mac_preferences_helper_arguments_and_failure_recording(self):
        for host in ("mac-pro", "mac-air"):
            with self.subTest(host=host):
                self.configure(host)
                script = self.converge()
                source = self.base / "source with spaces"
                script = script.replace(str(ROOT), str(source))
                setup = 'python3() { printf "%s\\n" "$@" >"$HOME/args"; return 2; }'
                result = self.section(script, "rex_preferences", setup)
                self.assertEqual(result.stdout, "failed=rex_preferences\n")
                self.assertEqual(result.stderr, "")
                self.assertEqual((self.home / "args").read_text().splitlines(), [
                    "-B", str(source / "lib/rex_settings.py"),
                    "--settings", str(source / ".chezmoidata/rex.json"),
                ])
        self.rex_fixture("mac-pro", local_socket=False)
        result = self.run_rex("BOOTSTRAP_FAIL=1; PREFERENCES_FAIL=2")
        self.assertIn("failed=rex_tunnel rex_preferences", result.stdout)

    def test_dotfiles_repo_sets_hooks_path_and_rerere_once(self):
        repo = self.base / "dotfiles"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        self.configure("nuc")
        script = self.converge().replace(str(ROOT.parent), str(repo))
        result = self.section(script, "dotfiles_repo")
        self.assertEqual(result.stdout, "==> dotfiles repo: git config core.hooksPath .githooks\n"
                         "==> dotfiles repo: git config rerere.enabled true\nfailed=\n", result.stderr)
        config = lambda key: subprocess.run(["git", "-C", str(repo), "config", "--local", key],
                                            capture_output=True, text=True).stdout.strip()
        self.assertEqual((config("core.hooksPath"), config("rerere.enabled")), (".githooks", "true"))
        self.assertEqual(self.section(script, "dotfiles_repo").stdout, "failed=\n")

    def test_uv_tools_passes_cooldown_data_and_fails_on_error(self):
        data = json.loads((ROOT / ".chezmoidata/cooldown.json").read_text())
        maintained = ",".join(data["cooldownExempt"]["uv"])
        for host in self.HOSTS:
            with self.subTest(host=host):
                self.configure(host)
                script = self.converge()
                line = next(l for l in script.splitlines() if l.strip().startswith("python3 ") and "lib/uv_tools.py" in l)
                self.assertIn("--maintained '%s'" % maintained, line)
                self.assertNotIn("--declared", line)
                self.assertNotIn("--allow", line)
        self.configure("nuc")
        script = self.converge()
        result = self.section(script, "uv_tools", "have() { return 0; }; python3() { return 3; }")
        self.assertIn("failed=uv_tools", result.stdout)
        result = self.section(script, "uv_tools", "have() { return 0; }; python3() { return 0; }")
        self.assertIn("failed=\n", result.stdout)
        self.assertEqual(result.stdout, "failed=\n")

    def test_codexbar_section_uses_source_paths_and_propagates_failure(self):
        # A source checkout with spaces must still pass each path as one argument.
        source = self.base / "source with spaces"
        expected = ["-B", str(source / "lib/codexbar_settings.py"),
                    "--settings", str(source / ".chezmoidata/codexbar.json")]
        for host in ("mac-pro", "mac-air"):
            with self.subTest(host=host):
                self.configure(host)
                script = self.converge().replace(str(ROOT), str(source))
                setup = 'python3() { printf "%s\\n" "$@" >"$HOME/codexbar-args"; }'
                result = self.section(script, "codexbar", setup)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "failed=\n")
                self.assertEqual((self.home / "codexbar-args").read_text().splitlines(), expected)
                result = self.section(script, "codexbar", "python3() { return 2; }")
                self.assertEqual(result.stdout, "failed=codexbar\n")
                self.assertEqual(result.stderr, "")

    RAYCAST_MOCKS = """
have() { return 0; }
open() { echo "open $*" >>"$HOME/calls"; }
pgrep() { return 0; }
git() {
    echo "git $*" >>"$HOME/calls"
    case "$3" in
        clone) mkdir -p "$7/.git" ;;
        cat-file) [ -e "$HOME/fetched-${2##*/}" ] ;;
        fetch) [ $# -eq 6 ] && touch "$HOME/fetched-${2##*/}"; return 0 ;;
    esac
}
tar() { echo "tar $*" >>"$HOME/calls"; }
npm() { echo "npm $* in ${PWD##*/}" >>"$HOME/calls"; }
npx() { echo "npx $* in ${PWD##*/}" >>"$HOME/calls"; [ -e "$HOME/npx-fails" ] && { echo boom; return 1; }; echo "ready  - built extension successfully"; }
"""

    def test_raycast_extensions_build_pinned_revisions_once(self):
        exts = json.loads((ROOT / ".chezmoidata/raycast.json").read_text())["raycast"]["customExtensions"]["extensions"]
        local = [e for e in exts if "repo" not in e]
        remote = [e for e in exts if "repo" in e]
        self.assertTrue(local and remote)
        self.configure("mac-air")
        # This repository's extensions are built from the deploy checkout's committed tree,
        # which a worktree's uncommitted change does not have yet: stand in a fixed one.
        tree = "7" * 40
        script = self.converge()
        for e in local:
            script, n = re.subn(r'refs\+=\("[0-9a-f]*"\); paths\+=\(%s\)' % re.escape(json.dumps(e["path"])),
                                'refs+=("%s"); paths+=(%s)' % (tree, json.dumps(e["path"])), script)
            self.assertEqual(n, 1)
        refs = {e["name"]: e.get("ref", tree) for e in exts}
        cache = self.home / ".cache/raycast-extensions"
        result = self.section(script, "raycast_extensions", self.RAYCAST_MOCKS)
        self.assertEqual(result.stdout, "".join("==> raycast extension %s at %s\n" % (e["name"], refs[e["name"]][:12])
                                                for e in exts) + "failed=\n", result.stderr)
        calls = (self.home / "calls").read_text()
        for e in remote:
            clone = cache / "repos" / e["name"]
            self.assertIn("git clone --quiet --no-checkout --filter=blob:none %s %s" % (e["repo"], clone), calls)
            self.assertIn("git -C %s fetch --quiet origin\n" % clone, calls)
            self.assertIn("git -C %s archive --format=tar -o %s.tar %s:%s"
                          % (clone, cache / "build" / e["name"], e["ref"], e["path"]), calls)
        for e in local:
            self.assertIn("git -C %s archive --format=tar -o %s.tar %s" % (ROOT.parent, cache / "build" / e["name"], tree),
                          calls)
        for e in exts:
            self.assertIn("npm ci --no-audit --no-fund --loglevel=error in %s" % e["name"], calls)
            self.assertIn("npx --no-install ray develop --non-interactive --exit-on-error in %s" % e["name"], calls)
            self.assertEqual((self.home / ".local/state/raycast-extensions" / e["name"]).read_text().strip(),
                             refs[e["name"]])
        # Converged once Raycast holds each build at its revision: silent, nothing runs.
        for e in exts:
            built = self.home / ".config/raycast/extensions" / e["name"]
            built.mkdir(parents=True)
            (built / "package.json").write_text("{}")
        (self.home / "calls").unlink()
        result = self.section(script, "raycast_extensions", self.RAYCAST_MOCKS)
        self.assertEqual(result.stdout, "failed=\n")
        self.assertFalse((self.home / "calls").exists())
        # A failed build leaves its stamp stale, so the next apply retries it.
        name = exts[0]["name"]
        (self.home / ".local/state/raycast-extensions" / name).write_text("old\n")
        (self.home / "npx-fails").touch()
        result = self.section(script, "raycast_extensions", self.RAYCAST_MOCKS)
        self.assertEqual(result.stdout.splitlines()[-1], "failed=raycast_extensions")
        self.assertIn("raycast extension %s failed" % name, result.stderr)
        self.assertEqual((self.home / ".local/state/raycast-extensions" / name).read_text(), "old\n")
        # A directory missing from the committed tree fails instead of building nothing.
        (self.home / "npx-fails").unlink()
        for e in local:
            (self.home / ".local/state/raycast-extensions" / e["name"]).unlink()
        result = self.section(script.replace('refs+=("%s")' % tree, 'refs+=("")'), "raycast_extensions",
                              self.RAYCAST_MOCKS)
        self.assertEqual(result.stdout.splitlines()[-1], "failed=raycast_extensions")
        self.assertIn("%s is not in this repository's committed tree" % local[0]["path"], result.stderr)

    def test_raycast_setup_data_is_consistent(self):
        r = json.loads((ROOT / ".chezmoidata/raycast.json").read_text())["raycast"]
        ids = [e["id"].lower() for e in r["storeExtensions"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(set(ids) & {e["id"].lower() for e in r["notRecommended"]})
        for e in r["customExtensions"]["extensions"]:
            if "repo" in e:
                self.assertRegex(e["ref"], r"^[0-9a-f]{40}$")
                self.assertRegex(e["repo"], r"^https://github\.com/[\w.-]+/[\w.-]+\.git$")
            else:
                self.assertTrue((ROOT.parent / e["path"] / "package.json").is_file(), e["path"])
        aliases = [a for e in r["storeExtensions"] + r["customExtensions"]["extensions"]
                   for a in e.get("aliases", {}).values()]
        self.assertEqual(len(aliases), len(set(aliases)), "Raycast alias collision")
        for host in ("mac-pro", "mac-air"):
            with self.subTest(host=host):
                self.configure(host)
                links = json.loads(self.render("dot_config/raycast-setup/quicklinks.json.tmpl"))
                self.assertEqual({tuple(sorted(l)) for l in links}, {("link", "name")})
                self.assertEqual(any(l["name"] == "llama-swap" for l in links), host == "mac-pro")
                setup = json.loads(self.render("dot_config/raycast-setup/setup.json.tmpl"))
                self.assertEqual(setup["host"], host)
        commands = json.loads((ROOT / "dot_config/raycast-chezmoi/commands.json").read_text())["commands"]
        self.assertEqual(len({c["id"] for c in commands}), len(commands))

    def test_raycast_script_commands_metadata(self):
        for path in sorted((ROOT / "raycast-scripts").iterdir()):
            with self.subTest(script=path.name):
                text = self.render(path.relative_to(ROOT)) if path.suffix == ".tmpl" else path.read_text()
                meta = dict(re.findall(r"^# @raycast\.(\w+) (.*)$", text, re.M))
                self.assertEqual(meta.get("schemaVersion"), "1")
                self.assertIn(meta.get("mode"), {"fullOutput", "compact", "silent", "inline"})
                self.assertTrue(meta.get("title"))
                if "argument1" in meta:
                    json.loads(meta["argument1"])
                checked = self.base / "check.sh"
                checked.write_text(text)
                subprocess.run(["bash", "-n", str(checked)], check=True)

    def test_raycast_setup_reports_missing_and_unreviewed(self):
        self.configure("mac-air")
        config = self.home / ".config/raycast-setup"
        config.mkdir(parents=True)
        (config / "setup.json").write_text(self.render("dot_config/raycast-setup/setup.json.tmpl"))
        ext = self.home / ".config/raycast/extensions"
        (ext / "uuid-1").mkdir(parents=True)
        (ext / "uuid-1/package.json").write_text(json.dumps({"name": "github", "author": "thomaslombart", "title": "GitHub"}))
        (ext / "uuid-2").mkdir()
        (ext / "uuid-2/package.json").write_text(json.dumps({"name": "chatgpt", "author": "abielzulio", "title": "ChatGPT"}))
        (ext / "uuid-3").mkdir()
        (ext / "uuid-3/package.json").write_text(json.dumps({"name": "mystery", "author": "someone", "title": "Mystery"}))
        tool = ROOT / "dot_local/bin/executable_raycast-setup"
        run = lambda *a: subprocess.run(["python3", str(tool), *a], env=dict(os.environ, HOME=str(self.home)),
                                        capture_output=True, text=True)
        result = run("status")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("missing: Bitwarden (jomifepe/bitwarden)", result.stdout)
        self.assertNotIn("missing: GitHub", result.stdout)
        self.assertNotIn("Docker", result.stdout)  # mac-pro only
        self.assertIn("consider uninstalling ChatGPT", result.stdout)
        self.assertIn("not reviewed: Mystery (someone/mystery)", result.stdout)
        self.assertIn("Chezmoi: not imported", result.stdout)
        result = run("checklist")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("| `pr` | GitHub: my-pull-requests |", result.stdout)
        self.assertIn("mcpUrl: https://shipshape.mcp.spencerboucher.com/mcp", result.stdout)
        self.assertNotIn("Bitwarden", result.stdout)  # only installed extensions
        self.assertEqual(run("bogus").returncode, 64)

    def test_cooldown_configs_render_exemptions_and_allowances(self):
        exempt = json.loads((ROOT / ".chezmoidata/cooldown.json").read_text())["cooldownExempt"]["npm"]
        allow = ["left-pad@1.3.0"]
        override = {"cooldownAllow": allow}
        for host in self.HOSTS:
            with self.subTest(host=host):
                self.configure(host)
                pnpm = self.render(".chezmoitemplates/pnpm-config.yaml", override)
                self.assertIn("minimumReleaseAge: 10080", pnpm)
                for entry in exempt + allow:
                    self.assertIn("\n  - '%s'\n" % entry, pnpm)
                yarn = self.render("dot_yarnrc.yml.tmpl", override)
                self.assertIn("npmMinimalAgeGate: 10080", yarn)
                listed = next(l for l in yarn.splitlines() if l.startswith("npmPreapprovedPackages: "))
                self.assertEqual(json.loads(listed.split(": ", 1)[1]), exempt + allow)
                bun = tomllib.loads(self.render("dot_bunfig.toml.tmpl", override))
                self.assertEqual(bun["install"]["minimumReleaseAge"], 604800)
                self.assertEqual(bun["install"]["minimumReleaseAgeExcludes"],
                                 [n for n in exempt if "*" not in n] + allow)
                self.assertEqual(json.loads(self.render("dot_config/npm-cooldown/allow.json.tmpl", override)), allow)

    def test_nuc_git_installer_manifest_and_render(self):
        data = json.loads((ROOT / ".chezmoidata/linux.json").read_text())["linux"]
        self.assertTrue({"libssl-dev", "libcurl4-openssl-dev", "gettext"} <= set(data["apt"]["nuc"]))
        installer = next(i for i in data["installers"]["nuc"] if i["bin"] == "git-2.56.0")
        cmd = installer["cmd"]
        self.assertIn("26c56c296b38c0695b26fa95f475f1d01704d2d38e73465ca30b0b2f5dc789d3", cmd)
        self.assertLess(cmd.index("sha256sum -c"), cmd.index("tar -xJf"))
        self.assertLess(cmd.index("--version"), cmd.index("ln -sfn"))
        self.assertIn('"$HOME/.local/bin/git" --version', installer["check"])
        self.assertIn("git version 2.56.0", installer["check"])
        self.assertIn("NO_TCLTK=YesPlease NO_RUST=YesPlease all", cmd)
        self.assertIn("NO_TCLTK=YesPlease NO_RUST=YesPlease install", cmd)
        bindir = self.home / ".local/bin"
        bindir.mkdir(parents=True)
        sentinel = bindir / "git-2.56.0"
        sentinel.write_text("#!/bin/sh\necho git version 2.56.0\n")
        sentinel.chmod(0o755)
        env = dict(os.environ, HOME=str(self.home))
        def check():
            return subprocess.run([BASH, "-c", installer["check"]], env=env).returncode
        self.assertNotEqual(check(), 0)  # The sentinel alone cannot mask a partial install.
        git = bindir / "git"
        git.write_text("#!/bin/sh\necho git version 2.30.2\n")
        git.chmod(0o755)
        self.assertNotEqual(check(), 0)
        git.write_text("#!/bin/sh\necho git version 2.56.0\n")
        self.assertEqual(check(), 0)
        git.unlink()
        self.configure("nuc")
        setup = '''have() { return 0; }
npm() { echo 11.21.0; }
bash() { printf '%s' "$2" >"$HOME/installer-command"; }'''
        result = self.section(self.converge(), "linux_tools", setup)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / "installer-command").read_text(), cmd)
        for host, expected in (("nuc", True), ("agentbox-box", False), ("mac-pro", False)):
            self.configure(host)
            self.assertEqual(installer["check"] in self.converge(), expected)
            self.assertNotIn('have "git-2.56.0"', self.converge())

    def test_linux_tools_installs_cli_with_pnpm(self):
        self.configure("nuc")
        script = self.converge()
        git = self.home / ".local/bin/git"
        git.parent.mkdir(parents=True)
        git.write_text("#!/bin/sh\necho git version 2.56.0\n")
        git.chmod(0o755)
        setup = """have() { case $1 in pi-acp|codex|opencode|paseo|vercel) return 1;; *) return 0;; esac; }
npm() { [ "$1" = --version ] && echo 11.21.0; }
pnpm() { echo "pnpm $*" >>"$HOME/calls"; }"""
        result = self.section(script, "linux_tools", setup)
        self.assertTrue(result.stdout.endswith("\nfailed=\n"), result.stdout + result.stderr)
        self.assertEqual((self.home / "calls").read_text().splitlines(), [
            "pnpm add -g pi-acp",
            "pnpm add -g @openai/codex",
            "pnpm add -g --allow-build=@opencode/cli @opencode/cli",
            "pnpm add -g @getpaseo/cli",
            "pnpm add -g vercel",
        ])
        self.assertNotIn('npm install -g --no-fund --no-audit "@openai/codex"', script)

    def test_npm_cli_migration_retires_npm_copies(self):
        loop = "for pkg in pi-acp @openai/codex @opencode/cli @getpaseo/cli vercel; do"
        for host, expected in (("nuc", True), ("mac-pro", False)):
            with self.subTest(host=host):
                self.configure(host)
                self.assertEqual(loop in self.converge(), expected)

    def retire_google_scouts(self, script):
        start = script.index("# 2026-11-30: retire only the seeded personal Google scout defaults.")
        end = script.index("\nPY\n", start) + len("\nPY\n")
        return self.run_script("f() {\n" + script[start:end] + "}\nf")

    def test_google_scout_retirement_on_every_host(self):
        path = self.home / ".pi/agent/pi-plan-mode.json"
        path.parent.mkdir(parents=True)
        carbon = "google/antigravity-gemini-4-carbon"
        neon = "google/antigravity-gemini-4-neon"
        value = "google/antigravity-gemini-4-hydrogen:medium"
        for host in self.HOSTS:
            self.configure(host)
            script = self.converge()
            with self.subTest(host=host):
                path.unlink(missing_ok=True)
                result = self.retire_google_scouts(script)
                self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
                self.assertFalse(path.exists())
                for mapping, expected in (({carbon: value, neon: value, "other": value}, {"other": value}),
                                          ({carbon: "custom", neon: value}, {carbon: "custom"}),
                                          ({carbon: value, neon: [value]}, {neon: [value]})):
                    path.write_text(json.dumps({"scoutModelMap": mapping, "other": {"keep": True}}))
                    path.chmod(0o600)
                    result = self.retire_google_scouts(script)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "retired: personal Google scout defaults\n")
                    self.assertEqual(json.loads(path.read_text()), {"scoutModelMap": expected, "other": {"keep": True}})
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    once = path.read_bytes()
                    result = self.retire_google_scouts(script)
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                    self.assertEqual(path.read_bytes(), once)
                for data in ({}, [], None, 7, {"scoutModelMap": None}, {"scoutModelMap": []},
                             {"scoutModelMap": {carbon: "custom", neon: None}}):
                    original = json.dumps(data) + "  \n"
                    path.write_text(original)
                    result = self.retire_google_scouts(script)
                    self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
                    self.assertEqual(path.read_text(), original)
                for original in ("", "{not json"):
                    path.write_text(original)
                    result = self.retire_google_scouts(script)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(path.read_text(), original)

    def retire_plan_obsidian(self):
        script = self.converge()
        marker = "# 2026-11-09: retire plan-to-Obsidian auto-save"
        start = script.index(marker)
        end = script.index("\nPY\n", start) + len("\nPY\n")
        return self.run_script("f() {\n" + script[start:end] + "}\nf")

    def test_plan_obsidian_retirement_on_every_host(self):
        path = self.home / ".pi/agent/pi-plan-mode.json"
        path.parent.mkdir(parents=True)
        for host in self.HOSTS:
            self.configure(host)
            for prefix in ("$HOME", "~", str(self.home)):
                with self.subTest(host=host, prefix=prefix):
                    data = {"planCompleteCommand": ["bash", prefix + "/.claude/hooks/save-plan-to-obsidian.sh"],
                            "planners": ["personal"], "other": {"keep": True}}
                    path.write_text(json.dumps(data))
                    path.chmod(0o600)
                    result = self.retire_plan_obsidian()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "retired: plan-to-Obsidian auto-save command\n")
                    self.assertEqual(json.loads(path.read_text()), {"planners": ["personal"], "other": {"keep": True}})
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    once = path.read_bytes()
                    result = self.retire_plan_obsidian()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(result.stderr, "")
                    self.assertEqual(path.read_bytes(), once)

    def test_plan_obsidian_retirement_preserves_absent_custom_and_invalid_inputs(self):
        path = self.home / ".pi/agent/pi-plan-mode.json"
        result = self.retire_plan_obsidian()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(path.exists())
        path.parent.mkdir(parents=True)
        for data in ({}, {"planCompleteCommand": []},
                     {"planCompleteCommand": ["bash", "/custom/save.sh", 42]},
                     {"planCompleteCommand": "save-plan-to-obsidian.sh"},
                     {"planCompleteCommand": None}, {"planCompleteCommand": {}},
                     [], None, 7, "custom"):
            with self.subTest(data=data):
                original = json.dumps(data) + "  \n"
                path.write_text(original)
                result = self.retire_plan_obsidian()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(path.read_text(), original)
        for original in ("", "{not json"):
            with self.subTest(original=original):
                path.write_text(original)
                result = self.retire_plan_obsidian()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertEqual(path.read_text(), original)

    def test_lazy_vim_pencil_checkout_retired(self):
        script = self.converge()
        start = script.index("# 2026-12-05: lazy.nvim's vim-pencil checkout")
        end = script.index("\nreturn 0\n", start)
        step = 'gone() { echo "retired: $*"; }\nf() {\n' + script[start:end] + "\n}\nf"
        checkout = self.home / ".local/share/nvim/lazy/vim-pencil"
        (checkout / "plugin").mkdir(parents=True)
        result = self.run_script(step)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"retired: {checkout}")
        self.assertFalse(checkout.exists())
        result = self.run_script(step)
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_dropped_vim_plug_checkouts_retired(self):
        script = self.converge()
        start = script.index("# 2026-12-05: vim-plug checkouts for code-execution")
        end = script.index("\nreturn 0\n", start)
        step = 'gone() { echo "retired: $*"; }\nf() {\n' + script[start:end] + "\n}\nf"
        plugins = self.home / ".vim/plugins"
        for name in ("jedi-vim", "vim-misc", "vim-pencil"):
            (plugins / name / "plugin").mkdir(parents=True)
        result = self.run_script(step)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(result.stdout.splitlines()),
                         ["retired: ~/.vim/plugins/jedi-vim", "retired: ~/.vim/plugins/vim-misc"])
        self.assertEqual(sorted(p.name for p in plugins.iterdir()), ["vim-pencil"])
        result = self.run_script(step)
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_lisp_scala_and_deprecated_vim_plugins_retired(self):
        script = self.converge()
        start = script.index("# 2026-12-05: Clojure and Scala plugins")
        end = script.index("\nreturn 0\n", start)
        step = 'gone() { echo "retired: $*"; }\nf() {\n' + script[start:end] + "\n}\nf"
        plugins = self.home / ".vim/plugins"
        for name in ("vim-oblique", "vim-sexp", "goyo.vim"):
            (plugins / name / "plugin").mkdir(parents=True)
        zen = self.home / ".local/share/nvim/lazy/zen-mode.nvim"
        zen.mkdir(parents=True)
        result = self.run_script(step)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(result.stdout.splitlines()),
                         sorted(["retired: ~/.vim/plugins/vim-oblique", "retired: ~/.vim/plugins/vim-sexp", f"retired: {zen}"]))
        self.assertEqual(sorted(p.name for p in plugins.iterdir()), ["goyo.vim"])
        self.assertFalse(zen.exists())
        result = self.run_script(step)
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def retire_corepack_pnpm(self):
        script = self.converge()
        start = script.index("# 2026-11-23: corepack's pnpm and pnpx shims")
        end = script.index("\nreturn 0\n", start)
        return self.run_script('gone() { echo "retired: $*"; }\nf() {\n' + script[start:end] + "\n}\nf")

    def test_corepack_pnpm_shims_retired_from_every_nvm_node(self):
        for host in self.HOSTS:
            self.configure(host)
            with self.subTest(host=host):
                shutil.rmtree(self.home / ".nvm", ignore_errors=True)
                gone = []
                for version in ("v22.13.0", "v23.1.0"):
                    bin_dir = self.home / ".nvm/versions/node" / version / "bin"
                    bin_dir.mkdir(parents=True)
                    (bin_dir / "node").write_text("")
                    for name in ("pnpm", "pnpx", "yarn"):
                        (bin_dir / name).symlink_to(f"../lib/node_modules/corepack/dist/{name}.js")
                    gone += [bin_dir / "pnpm", bin_dir / "pnpx"]
                other = self.home / ".nvm/versions/node/v23.1.0/bin"
                (other / "pnpm").unlink()
                (other / "pnpm").symlink_to("/opt/homebrew/bin/pnpm")
                gone.remove(other / "pnpm")
                result = self.retire_corepack_pnpm()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(sorted(result.stdout.splitlines()), sorted(f"retired: {p}" for p in gone))
                for p in gone:
                    self.assertFalse(p.is_symlink(), p)
                self.assertTrue((other / "pnpm").is_symlink())
                for version in ("v22.13.0", "v23.1.0"):
                    bin_dir = self.home / ".nvm/versions/node" / version / "bin"
                    self.assertTrue((bin_dir / "yarn").is_symlink())
                    self.assertTrue((bin_dir / "node").exists())
                result = self.retire_corepack_pnpm()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")

    def plan_settings_snippet(self):
        script = self.converge()
        start = script.rindex('python3 -B - "$HOME/.pi/agent/pi-plan-mode.json"', 0, script.index('legacy = {'))
        end = script.index("\nPY\n", start) + len("\nPY\n")
        return "f() {\n" + script[start:end] + "}\nf"

    def retire_plan_settings(self, snippet=None):
        return self.run_script(snippet or self.plan_settings_snippet())

    def test_plan_retirement_removes_only_matching_legacy_values(self):
        legacy = {
            "anthropic/claude-fable-5-1": "anthropic/claude-opus-5-5:high",
            "anthropic/claude-opus-5-5": "anthropic/claude-sonnet-5-5:high",
            "openai-codex/gpt-6-astra": "openai-codex/gpt-6.1-terra:high",
            "openai-codex/gpt-6.1-sol": "openai-codex/gpt-6.1-terra:high",
        }
        path = self.home / ".pi/agent/pi-plan-mode.json"
        path.parent.mkdir(parents=True)
        # The retirement snippet is the same text on every host; the matrix runs on one.
        self.configure(self.HOSTS[0])
        snippet = self.plan_settings_snippet()
        for host in self.HOSTS:
            self.configure(host)
            with self.subTest(host=host):
                self.assertEqual(self.plan_settings_snippet(), snippet)
        self.configure(self.HOSTS[0])
        for model, value in legacy.items():
            with self.subTest(model=model):
                data = {"implementationModelMap": dict(legacy, unrelated=value),
                        "scoutModelMap": {model: value}, "planners": ["personal"]}
                # Exercise each custom override at every legacy key, alongside
                # matching values at the other keys.
                for custom in (value, "personal:model:low", [], [value], ["personal:model:high"]):
                    data["implementationModelMap"][model] = custom
                    path.write_text(json.dumps(data))
                    path.chmod(0o600)
                    result = self.retire_plan_settings(snippet)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    expected = {"unrelated": value}
                    if custom != value:
                        expected[model] = custom
                    self.assertEqual(json.loads(path.read_text()),
                                     dict(data, implementationModelMap=expected))
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    once = path.read_bytes()
                    result = self.retire_plan_settings(snippet)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(path.read_bytes(), once)

    def test_plan_retirement_absent_and_invalid_inputs(self):
        path = self.home / ".pi/agent/pi-plan-mode.json"
        result = self.retire_plan_settings()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(path.exists())
        path.parent.mkdir(parents=True)
        for data in ({}, {"implementationModelMap": {}},
                     {"implementationModelMap": []}, {"implementationModelMap": None},
                     {"implementationModelMap": "custom"}, [], None, 7):
            with self.subTest(data=data):
                original = json.dumps(data) + "  \n"
                path.write_text(original)
                result = self.retire_plan_settings()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(path.read_text(), original)
        # Malformed JSON fails closed and retries on the next apply, never
        # replacing settings that cannot safely be inspected.
        for original in ("", "{not json"):
            path.write_text(original)
            result = self.retire_plan_settings()
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertEqual(path.read_text(), original)

    def retire_codex_plan_models(self):
        script = self.converge()
        marker = 'old, new = "openai-codex/", "openai/"'
        start = script.rindex('python3 -B - "$HOME/.pi/agent/pi-plan-mode.json"', 0, script.index(marker))
        end = script.index("\nPY\n", start) + len("\nPY\n")
        return self.run_script("f() {\n" + script[start:end] + "}\nf")

    def test_plan_retirement_moves_openai_codex_models(self):
        path = self.home / ".pi/agent/pi-plan-mode.json"
        result = self.retire_codex_plan_models()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(path.exists())
        path.parent.mkdir(parents=True)
        self.configure(self.HOSTS[0])
        data = {
            "planners": ["openai-codex/gpt-6-astra:xhigh", "anthropic/claude-fable-5-1:xhigh",
                         "openai/gpt-6-astra:xhigh"],
            "scoutModelMap": {
                "anthropic/claude-opus-5-5": "anthropic/claude-sonnet-5-5:medium",
                "openai-codex/gpt-6-astra": "openai-codex/gpt-6.1-terra:low",
                "openai/gpt-6-astra": "openai/gpt-6.1-terra:medium",
                "openai-codex/gpt-6.1-sol": "openai-codex/gpt-6.1-terra:medium",
            },
            "implementationModelMap": {},
            "plannerTimeoutSeconds": 5400,
        }
        path.write_text(json.dumps(data))
        path.chmod(0o600)
        result = self.retire_codex_plan_models()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(path.read_text()), {
            "planners": ["openai/gpt-6-astra:xhigh", "anthropic/claude-fable-5-1:xhigh"],
            "scoutModelMap": {
                "anthropic/claude-opus-5-5": "anthropic/claude-sonnet-5-5:medium",
                # The live legacy value wins over the seeded default.
                "openai/gpt-6-astra": "openai/gpt-6.1-terra:low",
                "openai/gpt-6.1-sol": "openai/gpt-6.1-terra:medium",
            },
            "implementationModelMap": {},
            "plannerTimeoutSeconds": 5400,
        })
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        once = path.read_bytes()
        result = self.retire_codex_plan_models()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(path.read_bytes(), once)
        for original in ("[]", "{}", '{"planners": null}'):
            path.write_text(original)
            result = self.retire_codex_plan_models()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(path.read_text(), original)
        path.write_text("{not json")
        self.assertNotEqual(self.retire_codex_plan_models().returncode, 0)

    def test_heeler_retirement_failure_fails_section(self):
        script = self.converge()
        invocation = next(line for line in script.splitlines()
                          if line.startswith("python3 ") and "retire_heeler.py" in line)
        self.assertTrue(invocation.endswith(" || return 1"))
        result = self.run_script("f() {\n%s\n}\nf" % invocation, "python3() { return 27; }")
        self.assertEqual(result.returncode, 1)

    def test_pi_packages_act_only_off_pin(self):
        packages = json.loads((ROOT / "private_dot_pi/private_agent/settings.managed.json").read_text())["packages"]
        sources = [p if isinstance(p, str) else p["source"] for p in packages]
        commits = json.loads((ROOT / ".chezmoidata/pi_tag_commits.json").read_text())["piTagCommits"]
        git = {}
        for s in sources:
            if s.startswith("git:"):
                path, ref = s.removeprefix("git:").split("@")
                git[path] = ref if re.fullmatch("[0-9a-f]{40}", ref) else commits[s]
        for host in self.HOSTS:
            with self.subTest(host=host):
                self.configure(host)
                script = self.converge()
                for source in sources:
                    verb = "update" if source.startswith("git:") else "install"
                    self.assertIn('pi %s "%s"' % (verb, source), script)
                self.assertNotIn("pi update --extensions", script)
        self.configure("mac-pro")
        script = self.converge()
        for source in sources:
            if source.startswith("npm:"):
                spec = source.removeprefix("npm:")
                at = spec.rfind("@")
                name, version = (spec[:at], spec[at + 1:]) if at > 0 else (spec, "1.0.0")
                package = self.home / ".pi/agent/npm/node_modules" / name
                package.mkdir(parents=True)
                (package / "package.json").write_text('{\n  "version": "%s"\n}\n' % version)
        # Every package present at its pin: pi is never called.
        heads = " ".join('*%s) echo %s ;;' % (path, ref) for path, ref in git.items())
        mock = 'git() { case "$2" in %s esac; }; pi() { echo "pi $*"; }' % heads
        result = self.section(script, "pi_packages", mock)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("pi update", result.stdout)
        self.assertNotIn("pi install", result.stdout)
        self.assertIn("failed=\n", result.stdout)
        request = self.home / ".pi/agent/reload-request"
        self.assertFalse(request.exists(), "nothing installed, nothing to reload")
        # Off pin and installed: running sessions are asked to reload (pi-reload-all).
        mock = 'git() { echo 0000; }; pi() { echo "pi $*"; }'
        result = self.section(script, "pi_packages", mock)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(request.read_text())["id"].startswith("converge-"))
        request.unlink()
        # Off pin: only the Git packages are updated, and a failing pi fails the section.
        mock = 'git() { echo 0000; }; pi() { echo "pi $*"; return 19; }'
        result = self.section(script, "pi_packages", mock)
        for path in git:
            self.assertIn("pi update git:%s@" % path, result.stdout)
        self.assertNotIn("pi update npm:", result.stdout)
        self.assertNotIn("pi install npm:", result.stdout)
        self.assertIn("failed=pi_packages", result.stdout)
        # An npm package off its pin is installed at the pin with `pi install`.
        pinned = next(s for s in sources if s.startswith("npm:") and s.rfind("@") > 4)
        spec = pinned.removeprefix("npm:")
        (self.home / ".pi/agent/npm/node_modules" / spec[:spec.rfind("@")] / "package.json").write_text(
            '{\n  "version": "0.0.1"\n}\n')
        heads = " ".join('*%s) echo %s ;;' % (path, ref) for path, ref in git.items())
        mock = 'git() { case "$2" in %s esac; }; pi() { echo "pi $*"; }' % heads
        result = self.section(script, "pi_packages", mock)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pi install %s" % pinned, result.stdout)
        self.assertNotIn("pi update", result.stdout)

    def test_pi_packages_remove_unconfigured_git_checkouts(self):
        self.configure("mac-pro")
        script = self.converge()
        agent = self.home / ".pi/agent"
        packages = json.loads((ROOT / "private_dot_pi/private_agent/settings.managed.json").read_text())["packages"]
        agent.mkdir(parents=True)
        (agent / "settings.json").write_text(json.dumps({"packages": packages}))
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e")

        def checkout(rel, remote=False, dirty=False, lock=False):
            path = agent / "git/github.com" / rel
            path.mkdir(parents=True)
            git = lambda *args: subprocess.run(["git", "-C", str(path), *args], env=env, check=True,
                                               capture_output=True)
            git("init", "-q")
            (path / "f").write_text("x\n")
            git("add", "f")
            git("commit", "-qm", "c")
            if remote:
                git("update-ref", "refs/remotes/origin/main", "HEAD")
            if dirty:
                (path / "g").write_text("y\n")
            if lock:
                (path / "package-lock.json").write_text("{}\n")
                git("add", "package-lock.json")
                git("commit", "-qm", "lock")
                git("update-ref", "refs/remotes/origin/main", "HEAD")
                (path / "package-lock.json").write_text("{\"changed\": 1}\n")
            return path

        checkout("justmytwospence/pi-plugins", remote=True)
        clean = checkout("x/clean", remote=True)
        dirty = checkout("x/dirty", remote=True, dirty=True)
        unpushed = checkout("x/unpushed")
        locked = checkout("x/locked", remote=True, lock=True)
        result = self.section(script, "pi_packages", 'pi() { echo "pi $*"; }; export GIT_CONFIG_GLOBAL=/dev/null')
        self.assertIn("remove unconfigured checkout github.com/x/clean", result.stdout)
        self.assertFalse(clean.exists())
        self.assertFalse(locked.exists(), "only pi's own package-lock.json rewrite is not local work")
        for kept in (dirty, unpushed, agent / "git/github.com/justmytwospence/pi-plugins"):
            self.assertTrue(kept.exists(), kept)
        self.assertEqual(result.stderr.count("has local work"), 2, result.stderr)

    def test_pi_tag_pins_have_commits(self):
        packages = json.loads((ROOT / "private_dot_pi/private_agent/settings.managed.json").read_text())["packages"]
        sources = [p if isinstance(p, str) else p["source"] for p in packages]
        tags = [s for s in sources if s.startswith("git:") and not re.fullmatch("[0-9a-f]{40}", s.split("@")[1])]
        commits = json.loads((ROOT / ".chezmoidata/pi_tag_commits.json").read_text())["piTagCommits"]
        for source in tags:
            self.assertRegex(commits.get(source, ""), "^[0-9a-f]{40}$", source)
        self.assertEqual(set(commits), set(tags), "stale or missing tag commits")

    def test_herdr_plugins_install_only_missing(self):
        pins = json.loads((ROOT / ".chezmoidata/herdr_plugins.json").read_text())["herdrPlugins"]
        for host in ("mac-pro", "nuc"):
            with self.subTest(host=host):
                self.configure(host)
                script = self.converge()
                self.assertEqual("herdr plugin install madarco/agentbox" in script, host.startswith("mac-"))
                self.assertEqual("herdr plugin install justmytwospence/herdr-plugins/agentbox" in script, host == "nuc")
                mine = [p for p in pins if host in p["hosts"]]
                listed = "\n".join("- x enabled [github:%s@%s]" % (p["spec"], p["ref"]) for p in mine[1:])
                # An unpinned GitHub plugin goes; a local development install stays.
                listed += "\n- old enabled [github:someone/unpinned@abc]\n- dev enabled [local:/x]"
                (self.base / "list.txt").write_text(listed + "\n")
                mock = ('herdr() { if [ "$1 $2" = "plugin list" ]; then cat %s; '
                        'else echo "herdr $*" >>%s; return 23; fi; }' % (self.base / "list.txt", self.base / "calls.txt"))
                (self.base / "calls.txt").write_text("")
                result = self.section(script, "herdr_plugins", mock)
                lines = (self.base / "calls.txt").read_text().splitlines()
                self.assertEqual(lines, ["herdr plugin uninstall someone/unpinned",
                                         "herdr plugin install %s --ref %s --yes" % (mine[0]["spec"], mine[0]["ref"])])
                self.assertNotIn("/x", result.stdout)
                self.assertIn("failed=herdr_plugins", result.stdout)

    def test_omnigent_host_reenables_only_a_stale_or_unloaded_service(self):
        script = self.converge()
        bindir = self.base / "bin"
        bindir.mkdir()
        python = bindir / "python"
        python.write_text("#!/bin/sh\n")
        python.chmod(0o755)
        omni = bindir / "omni"
        omni.write_text("#!%s\nimport sys\n" % python)
        omni.chmod(0o755)
        plist = self.home / "Library/LaunchAgents/ai.omnigent.host.plist"
        state = self.base / "plist-python"

        def run(recorded, loaded=True, enable_fixes=True):
            state.write_text(recorded)
            mock = "\n".join([
                'PATH=%s:$PATH' % bindir,
                'plutil() { cat %s; }' % state,
                'launchctl() { %s; }' % ("return 0" if loaded else "return 113"),
                'zsh() { echo "zsh $*"; %s }' % (
                    "printf %%s %s >%s;" % (python, state) if enable_fixes else ""),
            ])
            return self.section(script, "omnigent_host", mock)

        # Never registered: no plist, nothing happens.
        result = run(str(python))
        self.assertEqual(result.stdout, "failed=\n", result.stderr)
        plist.parent.mkdir(parents=True)
        plist.write_text("<plist/>")
        # Current and loaded: silent.
        result = run(str(python))
        self.assertEqual(result.stdout, "failed=\n", result.stderr)
        # Stale keg, or current but unloaded: re-enabled without a browser.
        for recorded, loaded in (("/opt/homebrew/Cellar/omnigent/0.17.0/libexec/bin/python", True),
                                 (str(python), False)):
            result = run(recorded, loaded)
            self.assertIn('zsh -c exec "$0" host enable --non-interactive %s' % omni, result.stdout, result.stderr)
            self.assertTrue(result.stdout.endswith("failed=\n"), result.stdout + result.stderr)
        # Enable that leaves the plist stale fails the section.
        result = run("/gone/python", enable_fixes=False)
        self.assertIn("failed=omnigent_host", result.stdout)

    def test_zellij_app_follows_the_homebrew_release(self):
        script = self.converge()
        bindir = self.base / "bin"
        bindir.mkdir()
        app = self.base / "app-version"
        zellij = bindir / "zellij"
        # `setup --install-desktop-entry` writes Zellij.app at zellij's own release.
        zellij.write_text('#!/bin/sh\ncase "$1" in --version) echo "zellij $VERSION" ;;'
                          ' setup) echo "setup $*" >>"$LOG"; [ -n "$BROKEN" ] || echo "$VERSION" >"$APP" ;; esac\n')
        zellij.chmod(0o755)
        log = self.base / "zellij.log"

        def run(version, have, broken=""):
            app.write_text(have) if have else app.unlink(missing_ok=True)
            log.unlink(missing_ok=True)
            mock = "\n".join([
                "PATH=%s:$PATH" % bindir,
                "export VERSION=%s APP=%s LOG=%s BROKEN=%s" % (version, app, log, broken),
                'plutil() { cat "$APP" 2>/dev/null; }',
                "pgrep() { return 1; }",
            ])
            return self.section(script, "zellij_app", mock)

        result = run("0.46.1", "0.46.1")
        self.assertEqual(result.stdout, "failed=\n", result.stderr)
        self.assertFalse(log.exists(), "current: nothing runs")
        for have in ("0.46.0", ""):  # stale, or never installed
            result = run("0.46.1", have)
            self.assertIn("zellij-app: install Zellij.app 0.46.1", result.stdout)
            self.assertTrue(result.stdout.endswith("failed=\n"), result.stdout + result.stderr)
            self.assertEqual(log.read_text(), "setup setup --install-desktop-entry\n")
        result = run("0.46.1", "0.46.0", broken="1")
        self.assertIn("failed=zellij_app", result.stdout)

    def test_zellij_appearance_agent_is_retired(self):
        script = self.converge()
        start = script.index("# 2026-12-12: zellij-appearance")
        step = script[start:script.index("\nfi\n", start) + 4]
        plist = self.home / "Library/LaunchAgents/com.spencerboucher.zellij-appearance.plist"
        plist.parent.mkdir(parents=True)
        plist.write_text("<plist/>")
        log = self.base / "launchctl.log"

        def run(loaded):
            log.unlink(missing_ok=True)
            mock = 'launchctl() { echo "$*" >>%s; [ "$1" = print ] && return %d; return 0; }' % (log, 0 if loaded else 113)
            gone = 'gone() { echo "retired: $*"; }\n'
            return self.run_script("set -u\n" + self.lib(script) + gone + mock + "\n" + step), (
                log.read_text() if log.exists() else "")

        result, calls = run(loaded=True)
        self.assertEqual(result.stdout, "retired: zellij-appearance LaunchAgent\n", result.stderr)
        self.assertFalse(plist.exists())
        self.assertIn("bootout gui/%d/com.spencerboucher.zellij-appearance" % os.getuid(), calls)
        result, calls = run(loaded=False)  # gone: nothing to do
        self.assertNotIn("bootout", calls)
        self.assertEqual(result.stdout, "")

    def test_macos_defaults_write_only_differences(self):
        script = self.converge()
        helper = script[script.index("defaults_changed=()"):script.index("converge_macos_defaults() {")]
        mock = "\n".join([
            "defaults() {",
            '    case "$1 $3" in',
            '        "read autohide-time-modifier") echo 0.20 ;;',
            '        "read autohide") echo 1 ;;',
            '        "read mineffect") echo scale ;;',
            '        "read tilesize") echo 64 ;;',
            "        read*) return 1 ;;",
            '        write*) echo "write $2 $3 $5" ;;',
            "    esac",
            "}",
        ])
        calls = "\n".join([
            "ensure_default com.apple.dock autohide-time-modifier -float 0.2",
            "ensure_default com.apple.dock autohide -bool true",
            "ensure_default com.apple.dock mineffect -string scale",
            "ensure_default com.apple.dock tilesize -int 48",
            "ensure_default com.apple.dock launchanim -bool false",
            'echo "changed=${defaults_changed[*]}"',
        ])
        result = self.run_script("set -u\nstep() { :; }\n" + mock + "\n" + helper + calls + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        writes = [l for l in result.stdout.splitlines() if l.startswith("write")]
        self.assertEqual(writes, ["write com.apple.dock tilesize 48", "write com.apple.dock launchanim false"])
        self.assertIn("changed=com.apple.dock com.apple.dock", result.stdout)

    def test_macos_defaults_converged_is_silent(self):
        # Every value already set: no write, no restart, no failure (under /bin/bash's set -u).
        script = self.converge()
        table = script[script.index("<<'EOF'\n") + 8:script.index("\nEOF\n")]
        values = {}
        for line in table.splitlines():
            if line.strip() and not line.startswith("#"):
                domain, key, kind, value = line.split()
                values[key] = {"true": "1", "false": "0"}.get(value, value) if kind == "-bool" else value
        values.update(reduceMotion="1", ReduceMotionEnabled="1")
        (self.base / "values").write_text("".join("%s %s\n" % kv for kv in values.items()))
        off = "".join("<key>%d</key><dict><key>enabled</key><false/></dict>" % i for i in (79, 80, 81, 82))
        (self.base / "hotkeys.plist").write_text(
            '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>AppleSymbolicHotKeys</key>'
            "<dict>%s</dict></dict></plist>" % off)
        mock = ('defaults() { if [ "$1" = read ]; then awk -v k="$3" \'$1 == k { print $2; f = 1 } END { exit !f }\' %s; '
                'elif [ "$1" = export ]; then cat %s; '
                'else echo "write $*"; fi; }; killall() { echo "killall $*"; }' % (self.base / "values", self.base / "hotkeys.plist"))
        helper = script[script.index("defaults_changed=()"):script.index("converge_macos_defaults() {")]
        result = self.section(script, "macos_defaults", mock + "\n" + helper)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "failed=\n", result.stderr)
        # Spaces on ctrl+arrows still on: the four hotkeys are disabled and settings reloaded.
        (self.base / "hotkeys.plist").write_text(
            '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>AppleSymbolicHotKeys</key>'
            "<dict><key>79</key><dict><key>enabled</key><true/></dict></dict></dict></plist>")
        activate = self.base / "activate"
        activate.write_text('#!/bin/sh\necho "activate $*"\n')
        activate.chmod(0o755)
        result = self.section(script, "macos_defaults", "export ACTIVATE_SETTINGS=%s\n" % activate + mock + "\n" + helper)
        self.assertEqual(result.returncode, 0, result.stderr)
        writes = [l for l in result.stdout.splitlines() if l.startswith("write")]
        self.assertEqual([w.split()[5] for w in writes], ["79", "80", "81", "82"], result.stdout)
        self.assertIn("activate -u", result.stdout)

    def nuc_bootstrap(self, installed):
        """The NUC's bootstrap with apt, sudo and the network mocked; returns the sudo calls."""
        self.configure("nuc")
        script = self.render(".chezmoiscripts/run_onchange_before_00-bootstrap.sh.tmpl",
                             {"chezmoi": {"osRelease": {"id": "debian"}}})
        log = self.home / "sudo.log"
        log.unlink(missing_ok=True)
        setup = (
            'id() { echo 1000; }\n'
            'sudo() { [ "$1" = -n ] && return 0; echo "$*" >> %s; cat >/dev/null 2>&1 </dev/null; }\n'
            'curl() { :; }\ngpg() { :; }\n'
            'dpkg-query() { case "$*" in *Version*) printf %%s "%s" ;; *) echo "install ok installed" ;; esac; }\n'
        ) % (shlex.quote(str(log)), installed)
        result = self.run_script(script, setup)
        self.assertEqual(result.returncode, 0, result.stderr)
        return log.read_text().splitlines() if log.exists() else []

    def test_nuc_bootstrap_moves_node_to_the_major(self):
        major = json.loads((ROOT / ".chezmoidata/node.json").read_text())["node"]["major"]
        upgrade = [c for c in self.nuc_bootstrap("%d.1.0-1nodesource1" % (major - 2)) if c.endswith(" nodejs")]
        self.assertEqual(len(upgrade), 1, upgrade)
        self.assertIn("apt-get", upgrade[0])
        self.assertEqual([c for c in self.nuc_bootstrap("%d.3.0-1nodesource1" % major) if c.endswith(" nodejs")], [])
        self.assertEqual([c for c in self.nuc_bootstrap("") if c.endswith(" nodejs")], [])

    def node_section(self, installed, default, bins=()):
        """Run the Macs' node section against a fake nvm and pnpm; returns (stdout, calls)."""
        log = self.base / "calls"
        nvm = self.home / ".nvm"
        nvm.mkdir(exist_ok=True)
        (nvm / "nvm.sh").write_text(
            'nvm() { echo "nvm $*" >> %s; case "$1 $2" in\n'
            '  "version default") echo %s ;;\n'
            '  "version "*) echo %s ;;\n'
            'esac; }\n' % (shlex.quote(str(log)), shlex.quote(default), shlex.quote(installed)))
        local_bin = self.home / ".local/bin"
        local_bin.mkdir(parents=True, exist_ok=True)
        for b in bins:
            (local_bin / b).write_text("")
        setup = 'pnpm() { echo "pnpm $*" >> %s; }' % shlex.quote(str(log))
        self.configure("mac-pro")
        result = self.section(self.converge(), "node", setup)
        return result.stdout, (log.read_text().splitlines() if log.exists() else [])

    def test_mac_node_installs_the_major_moves_default_and_adds_pnpm_globals(self):
        major = json.loads((ROOT / ".chezmoidata/node.json").read_text())["node"]["major"]
        out, calls = self.node_section("N/A", "v23.1.0")
        self.assertIn("nvm install %d" % major, calls)
        self.assertIn("nvm alias default %d" % major, calls)
        self.assertIn("pnpm add -g vercel", calls)
        self.assertIn("failed=\n", out)

    def test_mac_node_converged_does_nothing(self):
        major = json.loads((ROOT / ".chezmoidata/node.json").read_text())["node"]["major"]
        out, calls = self.node_section("v%d.22.3" % major, "v%d.22.3" % major, bins=("vercel",))
        self.assertEqual([c for c in calls if not c.startswith(("nvm version", "nvm use"))], [])
        self.assertNotIn("==>", out)

    def test_lid_sleep_sudoers_uses_macos_stat(self):
        # GNU coreutils' stat leads PATH on the Macs; its -f means filesystem, not format.
        self.configure("mac-pro")
        script = self.converge()
        self.assertIn("/usr/bin/stat -f %z", script)
        self.assertIsNone(re.search(r"(?<![/\w])stat -f", script))

    def test_adopted_and_inputs_changed(self):
        stamp = self.home / ".local/state/dotfiles/converge/x"
        lib = self.lib(self.converge())
        run = lambda body, **env: subprocess.run(
            [BASH, "-c", lib + "\n" + body], env=dict(os.environ, HOME=str(self.home), **env),
            capture_output=True, text=True)
        self.assertEqual(run("adopted x k1 && echo bad").stdout, "")
        stamp.parent.mkdir(parents=True)
        stamp.write_text("k1\n")
        self.assertEqual(run("adopted x k1 && echo adopted").stdout, "adopted\n")
        self.assertFalse(stamp.parent.exists(), "the stamp and its empty directories go")
        stamp.parent.mkdir(parents=True)
        stamp.write_text("k2\n")
        self.assertEqual(run("adopted x k1 || echo stale").stdout, "stale\n")
        self.assertFalse(stamp.exists())
        self.assertEqual(run("inputs_changed && echo yes").stdout, "yes\n")
        self.assertEqual(run("inputs_changed || echo no", DOTFILES_CONVERGE_MANUAL="1").stdout, "no\n")

    SCRIPT_HOSTS = {
        "bootstrap": set(HOSTS), "mac-uv": {"mac-pro", "mac-air"},
        "retired": set(HOSTS), "uv-tools": set(HOSTS), "pi-packages": set(HOSTS), "pi-models": set(HOSTS),
        "brew-bundle": {"mac-pro", "mac-air"}, "node": {"mac-pro", "mac-air"}, "aac-touchid": {"mac-pro", "mac-air"},
        "paseo": {"mac-pro", "mac-air"},
        "zellij-app": {"mac-pro", "mac-air"},
        "omnigent-host": {"mac-pro", "mac-air"}, "macos-defaults": {"mac-pro", "mac-air"},
        "codexbar": {"mac-pro", "mac-air"}, "rex-tunnel": {"mac-pro", "mac-air"},
        "raycast-extensions": {"mac-pro", "mac-air"},
        "rex-preferences": {"mac-pro", "mac-air"}, "tor-client": {"mac-pro", "mac-air"},
        "lid-sleep-sudoers": {"mac-pro", "mac-air"}, "vpn-dns": {"mac-pro", "mac-air"},
        "linux-tools": {"nuc", "agentbox-box"},
        "login-shell": {"mac-pro", "mac-air", "agentbox-box"},
        "herdr-plugins": {"mac-pro", "mac-air", "nuc"},
        "rex-server": {"nuc"}, "rex-config": {"mac-pro", "mac-air", "nuc"},
        "dotfiles-repo": {"mac-pro", "mac-air", "nuc"},
    }

    @staticmethod
    def script_path(name):
        matches = [p for p in Deployment.SCRIPTS.glob("run_onchange_*_*.sh.tmpl")
                   if re.sub(r"^\d+-", "", p.name.split("_", 3)[3].removesuffix(".sh.tmpl")) == name]
        assert len(matches) == 1, (name, matches)
        return str(matches[0].relative_to(ROOT))

    def test_scripts_render_per_host(self):
        names = {re.sub(r"^\d+-", "", p.name.split("_", 3)[3].removesuffix(".sh.tmpl"))
                 for p in self.SCRIPTS.glob("*.tmpl")}
        self.assertEqual(names - {"herdr"}, set(self.SCRIPT_HOSTS))
        for host in self.HOSTS:
            self.configure(host)
            for name in sorted(set(self.SCRIPT_HOSTS)):
                with self.subTest(host=host, script=name):
                    # This matrix models the Debian NUC; test_nuc_bootstrap covers NixOS.
                    override = {"chezmoi": {"osRelease": {"id": "debian"}}} if host == "nuc" and name == "bootstrap" else None
                    rendered = self.render(self.script_path(name), override)
                    if host in self.SCRIPT_HOSTS[name]:
                        self.assertTrue(rendered.startswith("#!/bin/bash\n"), rendered[:40])
                        self.assertEqual("converge: failed:" in rendered, name != "bootstrap")
                    else:
                        self.assertEqual(rendered, "")

    def test_script_inputs_hash_sources(self):
        self.configure("mac-pro")
        digest = lambda path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
        for name, sources in {
            "pi-models": ("private_dot_pi/private_agent/settings.managed.json", "lib/agent_settings.py"),
            "codexbar": (".chezmoidata/codexbar.json", "lib/codexbar_settings.py"),
            "rex-preferences": (".chezmoidata/rex.json", "lib/rex_settings.py"),
            "tor-client": ("dot_config/private_tor/torrc.tmpl",),
            "retired": ("lib/retire_heeler.py",),
            "uv-tools": ("lib/uv_tools.py",),
            "mac-uv": (".chezmoidata/macos-tools.json",),
            "node": (".chezmoidata/node.json",),
            "rex-config": ("dot_config/rex/init.lua.tmpl", ".chezmoitemplates/rex-navigation-helper.lua"),
            "rex-tunnel": ("dot_local/bin/executable_rex-nuc-tunnel.tmpl",),
        }.items():
            rendered = self.render(self.script_path(name))
            for source in sources:
                with self.subTest(script=name, source=source):
                    self.assertIn(digest(source), rendered)
        self.assertRegex(self.render(self.script_path("uv-tools")), r"# inputs: \w+ week \d{4}-\d+")
        self.assertRegex(self.render(self.script_path("tor-client")), r"[0-9a-f]{64} \n")

    def test_all_host_script_and_config_syntax(self):
        names = sorted(p.name for p in (ROOT / ".chezmoiscripts").iterdir())
        self.assertEqual(len(names), 27)
        self.assertTrue(all(n.startswith("run_onchange_") and n.endswith(".sh.tmpl") for n in names), names)
        for host in self.HOSTS:
            self.configure(host)
            for path in sorted((ROOT / ".chezmoiscripts").glob("*.tmpl")):
                with self.subTest(host=host, script=path.name):
                    rendered = self.render(str(path.relative_to(ROOT)))
                    subprocess.run(["bash", "-n"], input=rendered, text=True, check=True)
            with self.subTest(host=host, config="herdr"):
                tomllib.loads(self.render("dot_config/herdr/config.toml.tmpl"))
            if host.startswith("mac-") and shutil.which("ruby"):
                subprocess.run(["ruby", "-c"], input=self.render("dot_Brewfile.tmpl"),
                               text=True, check=True, capture_output=True)

    def test_external_pins(self):
        externals = tomllib.loads(self.render(".chezmoiexternal.toml.tmpl"))
        plugins = {k: v for k, v in externals.items() if k.startswith(".local/share/plugins/")}
        skills = {k: v for k, v in externals.items() if k.startswith(".agents/skills/")}
        self.assertEqual(set(plugins), {".local/share/plugins/" + name for name in (
            "codex-cache-guard", "agent-scrub", "claude-code-playground")})
        self.assertEqual(set(skills), {".agents/skills/find-skills", ".agents/skills/slackcli", ".agents/skills/vercel-cli"})
        for target, external in (plugins | skills).items():
            self.assertEqual(external["type"], "archive")
            self.assertTrue(external["exact"])
            self.assertRegex(external["url"], r"/archive/[0-9a-f]{40}\.tar\.gz$")
            self.assertRegex(external["checksum"]["sha256"], r"^[0-9a-f]{64}$")

    def herdr_menu_retirement(self, setup=""):
        script = self.converge()
        start = script.index("# 2026-12-13: HerdrMenu is retired")
        end = script.index("# End HerdrMenu retirement", start)
        mocks = '''
    sfltool() { printf '%s' "${BTM-}"; return "${BTM_STATUS-0}"; }
    pgrep() { return "${PGREP_STATUS-1}"; }
    pkill() { return "${PKILL_STATUS-0}"; }
    defaults() {
        [ "$2" = dev.pierre-charles.herdr-menu ] || return 2
        case "$1" in
            read) [ -e "$HOME/preferences-present" ] ;;
            delete) rm "$HOME/preferences-present" ;;
            *) return 2 ;;
        esac
    }
'''
        return self.run_script('gone() { echo "retired: $*"; }\nf() {\n' + script[start:end]
                               + '\n}\nf\n', mocks + setup)

    def test_herdr_menu_login_item_gate(self):
        app = self.home / "Applications/HerdrMenu.app"
        app.mkdir(parents=True)
        record = "#0:\n    Bundle Identifier: dev.pierre-charles.herdr-menu\n    Disposition: {}\n"
        cases = (
            ("absent", "", 0, True, ""),
            ("disabled", record.format("[allowed, visible]"), 0, True, ""),
            ("enabled", record.format("[allowed, enabled, visible]"), 0, False, "disable HerdrMenu"),
            ("identifier", "#0:\n Identifier: 2.dev.pierre-charles.herdr-menu\n Disposition: [enabled]\n", 0, False, "disable HerdrMenu"),
            ("malformed", record.format("unknown"), 0, False, "cannot parse"),
            ("unrelated", "#0:\n Bundle Identifier: other\n Disposition: [enabled]\n" + record.format("[disabled]"), 0, True, ""),
            ("error", "", 2, False, "cannot inspect"),
        )
        for name, btm, status, succeeds, message in cases:
            with self.subTest(name=name):
                app.mkdir(parents=True, exist_ok=True)
                setup = "BTM=%s\nBTM_STATUS=%s\n" % (shlex.quote(btm), status)
                result = self.herdr_menu_retirement(setup)
                self.assertEqual(result.returncode == 0, succeeds, result.stderr)
                self.assertEqual(app.exists(), not succeeds)
                self.assertIn(message, result.stderr)

    def test_herdr_menu_process_matching_and_failures(self):
        # Regex metacharacters in HOME must not broaden the process match.
        self.home = self.base / "home.[x]+"
        self.home.mkdir()
        executable = str(self.home / "Applications/HerdrMenu.app/Contents/MacOS/HerdrMenu")
        processes = [executable, executable + " --flag", executable + "Helper",
                     executable.replace("home.[x]+", "homeZx"), "/usr/bin/herdr"]
        process_file = self.base / "processes"
        process_file.write_text("\n".join(processes) + "\n")
        matches = self.base / "matches"
        setup = '''
    pgrep() { grep -E -- "$2" %s > %s; }
    pkill() { grep -E -- "$2" %s > %s; }
''' % tuple(map(shlex.quote, (str(process_file), str(matches), str(process_file), str(matches))))
        result = self.herdr_menu_retirement(setup)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(matches.read_text().splitlines(), processes[:2])
        for setup, message in (("PGREP_STATUS=2", "cannot inspect HerdrMenu processes"),
                               ("PGREP_STATUS=0; PKILL_STATUS=2", "cannot stop HerdrMenu")):
            with self.subTest(setup=setup):
                result = self.herdr_menu_retirement(setup)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_herdr_menu_cleanup_idempotent_and_preserves_herdr(self):
        paths = ("Applications/HerdrMenu.app", "Library/Caches/dev.pierre-charles.herdr-menu",
                 "Library/Saved Application State/dev.pierre-charles.herdr-menu.savedState",
                 ".local/share/herdr-menu")
        for path in paths:
            (self.home / path).mkdir(parents=True)
        files = ("Library/Preferences/dev.pierre-charles.herdr-menu.plist",
                 ".local/state/dotfiles/converge/herdr-menu", "preferences-present",
                 ".local/share/herdr/keep", "Library/Preferences/dev.herdr.plist")
        for path in files:
            p = self.home / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("keep")
        for host in ("mac-pro", "mac-air"):
            self.configure(host)
            result = self.herdr_menu_retirement()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(bool(result.stdout), host == "mac-pro")
            for path in paths + files[:3]:
                self.assertFalse(os.path.lexists(self.home / path), path)
            for path in files[3:]:
                self.assertTrue((self.home / path).exists())
            result = self.herdr_menu_retirement()
            self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_herdr_menu_archive_preserves_symlinks_and_git(self):
        archive = self.home / ".local/share/herdr-menu"
        archive.parent.mkdir(parents=True)
        target = self.home / "work"
        target.mkdir()
        for kind in ("symlink", "broken", "git-dir", "git-file", "git-link"):
            with self.subTest(kind=kind):
                if kind in ("symlink", "broken"):
                    archive.symlink_to(target if kind == "symlink" else self.home / "missing")
                else:
                    archive.mkdir()
                    git = archive / ".git"
                    if kind == "git-dir":
                        git.mkdir()
                    elif kind == "git-file":
                        git.write_text("gitdir: elsewhere")
                    else:
                        git.symlink_to(self.home / "missing")
                result = self.herdr_menu_retirement()
                self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
                self.assertTrue(os.path.lexists(archive))
                self.assertTrue(target.is_dir())
                if archive.is_symlink():
                    archive.unlink()
                else:
                    shutil.rmtree(archive)

    def test_herdr_menu_cleanup_errors_and_linux_exclusion(self):
        archive = self.home / ".local/share/herdr-menu"
        archive.mkdir(parents=True)
        result = self.herdr_menu_retirement("rm() { return 1; }")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(archive.exists())
        result = self.herdr_menu_retirement('defaults() { [ "$1" = read ]; }')
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(archive.exists())
        self.assertNotIn('[".local/share/herdr-menu"]', (ROOT / '.chezmoiexternal.toml.tmpl').read_text())
        for host in ("nuc", "agentbox-box"):
            self.configure(host)
            script = self.converge()
            self.assertNotIn("# End HerdrMenu retirement", script)
            self.assertNotIn('herdr_menu_app=', script)
            self.assertTrue(archive.exists())

    RETIRED_CLAUDE = ("claude-auto-effort", "claude-cache-guard", "claude-marimo",
                      "claude-prose-width", "claude-tool-gate")

    def test_retired_plugin_loading_per_host(self):
        for host in self.HOSTS:
            with self.subTest(host=host):
                self.configure(host)
                config = self.render("dot_config/opencode/opencode.jsonc.tmpl")
                # JSONC comments occupy whole lines; preserve URL strings.
                config = json.loads("\n".join(l for l in config.splitlines()
                                              if not l.lstrip().startswith("//")))
                self.assertEqual(config["plugins"], [
                    "@ex-machina/opencode-anthropic-auth@2.0.0-next.5",
                ])
                self.assertEqual(config["update"], "disable")
                self.assertFalse((ROOT / "dot_config/opencode/antigravity.json").exists())
                self.assertIn(".config/opencode/antigravity.json",
                              (ROOT / ".chezmoiremove").read_text().splitlines())
                cli = json.loads(self.render("dot_config/opencode/cli.json.tmpl"))
                self.assertEqual(cli["plugins"], ["./herdr-opencode"])
                self.assertEqual(cli["theme"], {"name": "solarized", "mode": "system"})
                shell = self.render("dot_zshenv.tmpl")
                self.assertNotIn("google/antigravity-gemini-", shell)
                externals = self.render(".chezmoiexternal.toml.tmpl")
                for name in self.RETIRED_CLAUDE:
                    self.assertNotIn(name, shell)
                    self.assertNotIn(name, externals)
                self.assertIn("claude-code-playground/claude-code/mods/token-weather", shell)

    @unittest.skipUnless(shutil.which("zsh"), "zsh is not installed")
    def test_claude_loads_only_existing_token_weather(self):
        shell = self.render("dot_zshenv.tmpl")
        start = shell.index("() {\n")
        loader = shell[start:shell.index("\n}\n", start) + 3]
        for name in self.RETIRED_CLAUDE:
            (self.home / ".local/share/plugins" / name).mkdir(parents=True)
        token = self.home / ".local/share/plugins/claude-code-playground/claude-code/mods/token-weather"
        env = dict(os.environ, HOME=str(self.home))
        env.pop("CLAUDE_CODE_PLUGIN_DIRS", None)
        for exists in (False, True):
            if exists:
                token.mkdir(parents=True)
            result = subprocess.run([shutil.which("zsh"), "-f", "-c",
                                     loader + '\nprint -r -- "${CLAUDE_CODE_PLUGIN_DIRS-unset}"'],
                                    env=env, capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, (str(token) if exists else "unset") + "\n")

    def retired_claude_script(self):
        script = self.converge()
        start = script.index("for plugin in claude-auto-effort ")
        end = script.index("\ndone\n", start) + len("\ndone\n")
        return 'gone() { echo "retired: $*"; }\nf() {\n' + script[start:end] + "}\nf\n"

    def test_retired_claude_archives_removed_once(self):
        plugins = self.home / ".local/share/plugins"
        for name in self.RETIRED_CLAUDE:
            archive = plugins / name
            archive.mkdir(parents=True)
            (archive / "index.ts").write_text("archive")
        for name in ("unrelated", "claude-code-playground"):
            (plugins / name).mkdir()
        for host in self.HOSTS:
            self.configure(host)
            result = self.run_script(self.retired_claude_script())
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = ["retired: " + str(plugins / n) for n in self.RETIRED_CLAUDE]
            self.assertEqual(result.stdout.splitlines(), expected if host == self.HOSTS[0] else [])
            for name in self.RETIRED_CLAUDE:
                self.assertFalse((plugins / name).exists())
            self.assertTrue((plugins / "unrelated").is_dir())
            self.assertTrue((plugins / "claude-code-playground").is_dir())
            result = self.run_script(self.retired_claude_script())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")

    def test_retired_claude_preserves_checkouts_and_symlinks(self):
        plugins = self.home / ".local/share/plugins"
        plugins.mkdir(parents=True)
        (plugins / self.RETIRED_CLAUDE[0] / ".git").mkdir(parents=True)
        worktree = plugins / self.RETIRED_CLAUDE[1]
        worktree.mkdir()
        (worktree / ".git").write_text("gitdir: elsewhere")
        target = self.home / "local-work"
        target.mkdir()
        (plugins / self.RETIRED_CLAUDE[2]).symlink_to(target, target_is_directory=True)
        (plugins / self.RETIRED_CLAUDE[3]).symlink_to(self.home / "missing")
        archive = plugins / self.RETIRED_CLAUDE[4]
        archive.mkdir()
        (archive / ".git").symlink_to(self.home / "missing-git")
        result = self.run_script(self.retired_claude_script())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        for name in self.RETIRED_CLAUDE:
            self.assertTrue(os.path.lexists(plugins / name))
        self.assertTrue(target.is_dir())

    def test_retired_claude_removal_failure_propagates(self):
        archive = self.home / ".local/share/plugins" / self.RETIRED_CLAUDE[0]
        archive.mkdir(parents=True)
        result = self.run_script(self.retired_claude_script(), "rm() { return 1; }")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertTrue(archive.is_dir())

    RETIRED_ZINIT = (
        "Aloxaf---fzf-tab",
        "chriskempson---base16-shell",
        "matheusml---zsh-ai",
        "starship---starship",
        "termoshtt---zaw-systemd",
        "zdharma-continuum---null",
        "zsh-users---zaw",
        "zsh-users---zsh-autosuggestions",
    )

    def retired_zinit_script(self):
        script = self.converge()
        start = script.index('zinit_plugins="${XDG_DATA_HOME:-$HOME/.local/share}/zinit/plugins"')
        end = script.index("\ndone\n", start) + len("\ndone\n")
        return 'gone() { echo "retired: $*"; }\nf() {\n' + script[start:end] + "}\nf\n"

    def test_retired_zinit_plugins_removed_once(self):
        plugins = self.home / ".local/share/zinit/plugins"
        for name in self.RETIRED_ZINIT:
            (plugins / name).mkdir(parents=True)
        active = ("zdharma-continuum---fast-syntax-highlighting",
                  "zsh-users---zsh-completions", "oknowton---zsh-dwim", "_local---zinit")
        for name in active:
            (plugins / name).mkdir(parents=True)
        for host in self.HOSTS:
            self.configure(host)
            result = self.run_script(self.retired_zinit_script())
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = ["retired: zinit plugin " + n for n in self.RETIRED_ZINIT]
            self.assertEqual(result.stdout.splitlines(), expected if host == self.HOSTS[0] else [])
            for name in self.RETIRED_ZINIT:
                self.assertFalse((plugins / name).exists())
            for name in active:
                self.assertTrue((plugins / name).is_dir())
            result = self.run_script(self.retired_zinit_script())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
        target = plugins / self.RETIRED_ZINIT[0]
        target.mkdir(parents=True)
        result = self.run_script(self.retired_zinit_script(), "rm() { return 1; }")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(target.is_dir())

    def test_mod_runtime_files_survive_exact_archives(self):
        source = self.base / "source"
        source.mkdir()
        (source / ".chezmoiignore").write_text(self.render(".chezmoiignore"))
        archive = self.base / "mod.tar.gz"
        with tarfile.open(archive, "w:gz") as out:
            for name, content in (("index.ts", b"code\n"), (".claude-plugin/plugin.json", b"{}")):
                member = tarfile.TarInfo("repo/claude-code/mods/token-weather/" + name)
                member.size = len(content)
                out.addfile(member, io.BytesIO(content))
        target = ".local/share/plugins/claude-code-playground"
        (source / ".chezmoiexternal.toml").write_text(
            '["%s"]\ntype = "archive"\nurl = %s\nchecksum.sha256 = "%s"\n'
            'stripComponents = 1\nexact = true\n' % (
                target, json.dumps(archive.as_uri()), hashlib.sha256(archive.read_bytes()).hexdigest()))
        mod = self.home / target / "claude-code/mods/token-weather"
        types = mod / ".claude-plugin/types"
        types.mkdir(parents=True)
        (types / "tsconfig.json").write_text("runtime types")
        (mod / "tsconfig.json").write_text("runtime config")
        (mod / "stale.txt").write_text("remove")
        cmd = [CHEZMOI, "--config", str(self.config), "--source", str(source),
               "--destination", str(self.home), "--cache", str(self.base / "cache"),
               "--persistent-state", str(self.base / "state.boltdb")]
        subprocess.run(cmd + ["apply"], check=True, capture_output=True)
        self.assertEqual((types / "tsconfig.json").read_text(), "runtime types")
        self.assertEqual((mod / "tsconfig.json").read_text(), "runtime config")
        self.assertFalse((mod / "stale.txt").exists())

    def test_skill_archive_filter_and_exact_deployment(self):
        # Exercise chezmoi's real extraction/filter semantics without network access.
        source = self.base / "source"
        source.mkdir()
        archive = self.base / "skill.tar.gz"
        with tarfile.open(archive, "w:gz") as out:
            for name, content in (("repo/skills/vercel-cli/SKILL.md", b"skill\n"),
                                  ("repo/skills/vercel-cli/scripts/run.sh", b"#!/bin/sh\n"),
                                  ("repo/skills/unwanted/SKILL.md", b"other\n")):
                member = tarfile.TarInfo(name)
                member.size = len(content)
                member.mode = 0o755 if name.endswith(".sh") else 0o644
                out.addfile(member, io.BytesIO(content))
        external = tomllib.loads(self.render(".chezmoiexternal.toml.tmpl"))[".agents/skills/vercel-cli"]
        (source / ".chezmoiexternal.toml").write_text(
            '[".agents/skills/vercel-cli"]\ntype = "archive"\nurl = %s\nchecksum.sha256 = "%s"\n'
            'stripComponents = %d\nexact = true\ninclude = %s\n' % (
                json.dumps(archive.as_uri()), hashlib.sha256(archive.read_bytes()).hexdigest(),
                external["stripComponents"], json.dumps(external["include"])))
        target = self.home / ".agents/skills/vercel-cli"
        target.mkdir(parents=True)
        (target / "stale.txt").write_text("old")
        cmd = [CHEZMOI, "--config", str(self.config), "--source", str(source),
               "--destination", str(self.home), "--cache", str(self.base / "cache"),
               "--persistent-state", str(self.base / "state.boltdb")]
        subprocess.run(cmd + ["apply"], check=True, capture_output=True)
        self.assertEqual((target / "SKILL.md").read_text(), "skill\n")
        self.assertTrue(os.access(target / "scripts/run.sh", os.X_OK))
        self.assertFalse((target / "stale.txt").exists())
        self.assertFalse((self.home / ".agents/skills/unwanted").exists())
        subprocess.run(cmd + ["verify"], check=True, capture_output=True)

    def test_agy_skills_manifest_and_herdr_hook_fold(self):
        manifest = json.loads(self.render("private_dot_gemini/config/skills.json.tmpl"))
        self.assertEqual(manifest["entries"][0]["path"], os.path.join(os.path.expanduser("~"), ".agents/skills"))
        script = self.render(".chezmoitemplates/converge/herdr-hooks.sh")
        if not script.strip():
            self.skipTest("herdr is not installed")
        self.assertIn("antigravity-cli", script)
        self.assertIn("private_dot_gemini/config/modify_hooks.json:.gemini/config/hooks.json", script)
        (self.home / ".gemini/config").mkdir(parents=True)
        fake_herdr = self.base / "herdr"
        fake_herdr.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = integration ] && [ \"$2\" = status ]; then\n"
            "  printf 'claude: current\\ncodex: current\\npi: current\\nopencode: current\\nantigravity-cli: not installed\\n'\n"
            "  exit 0\n"
            "fi\n"
            "if [ \"$1\" = integration ] && [ \"$2\" = install ] && [ \"$3\" = antigravity-cli ]; then\n"
            "  cat > \"$HOME/.gemini/config/hooks.json\" <<JSON\n"
            "{\"herdr\":{\"PreInvocation\":[{\"type\":\"command\",\"timeout\":10,\"command\":\"bash '$HOME/.gemini/config/hooks/herdr-agent-state.sh' session\"}]}}\n"
            "JSON\n"
            "  exit 0\n"
            "fi\n"
            "exit 1\n"
        )
        fake_herdr.chmod(0o755)
        rewritten = script.replace("/opt/homebrew/bin/herdr", str(fake_herdr)).replace(
            os.path.expanduser("~/.local/bin/herdr"), str(fake_herdr))
        res = self.run_script("set -u\n" + self.lib(self.converge())
                              + "export CHEZMOI_SOURCE_DIR=" + shlex.quote(str(ROOT)) + "\n"
                              + rewritten
                              + 'echo "failed=${failed[*]+${failed[*]}}"\n')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("failed=\n", res.stdout, res.stdout + res.stderr)
        hooks = json.loads((self.home / ".gemini/config/hooks.json").read_text())
        self.assertEqual(len(hooks["herdr"]["PreInvocation"]), 1)
        self.assertIn("$HOME/.gemini/config/hooks/herdr-agent-state.sh",
                      hooks["herdr"]["PreInvocation"][0]["command"])


if __name__ == "__main__":
    unittest.main()
