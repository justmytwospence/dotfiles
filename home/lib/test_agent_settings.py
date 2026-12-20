"""Tests for the Pi settings merge and managed configuration.
Fixtures only: no live settings or checkouts are modified."""
import copy
import io
import contextlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "private_dot_pi/private_agent"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "lib"))
import agent_settings as a  # noqa: E402

SUITE = "git:github.com/justmytwospence/pi-plugins"
PIN = SUITE + "@e6e4f87cd0c19563741afe70c09f59eb964fdbfd"
AUTORESEARCH = {"source": "npm:pi-autoresearch", "skills": []}
MANAGED_PACKAGES = [
    "npm:@gotgenes/pi-anthropic-auth", "npm:pi-web-access",
    PIN,
    AUTORESEARCH,
]


def managed():
    return {"packages": copy.deepcopy(MANAGED_PACKAGES), "defaultModel": "claude-opus-5-5", "theme": "light/dark"}


def live():
    return {"lastChangelogVersion": "1.1.0", "deviceId": "4280ef3d", "theme": "dark",
            "packages": copy.deepcopy(MANAGED_PACKAGES) + ["../../Projects/pi-quiz"]}


class Merge(unittest.TestCase):
    def test_managed_wins_pi_keys_and_local_packages_stay(self):
        out = a.merge_pi_settings(live(), managed())
        self.assertEqual(out["theme"], "light/dark")
        self.assertEqual(out["deviceId"], "4280ef3d")
        self.assertEqual(out["lastChangelogVersion"], "1.1.0")
        self.assertEqual(out["packages"], MANAGED_PACKAGES + ["../../Projects/pi-quiz"])

    def test_absent_live_file_is_the_managed_file(self):
        self.assertEqual(a.merge_pi_settings({}, managed()), managed())

    def test_live_only_package_the_repo_dropped_goes(self):
        current = live()
        current["packages"].append("npm:pi-something-installed-by-hand")
        out = a.merge_pi_settings(current, managed())
        self.assertNotIn("npm:pi-something-installed-by-hand", out["packages"])
        self.assertIn("../../Projects/pi-quiz", out["packages"])

    def test_todo_npm_provider_is_retired_without_dropping_local_packages(self):
        current = live()
        current["packages"].append("npm:@juicesharp/rpiv-todo")
        out = a.merge_pi_settings(current, managed())
        self.assertNotIn("npm:@juicesharp/rpiv-todo", out["packages"])
        self.assertIn("../../Projects/pi-quiz", out["packages"])

    def test_bash_becomes_shell_path(self):
        out = a.merge_pi_settings(live(), managed(), bash=a.HOMEBREW_BASH)
        self.assertEqual(out["shellPath"], a.HOMEBREW_BASH)
        self.assertEqual(a.merge_pi_settings(copy.deepcopy(out), managed(), bash=a.HOMEBREW_BASH), out)

    def test_shell_path_goes_without_bash_unless_set_by_hand(self):
        current = live()
        current["shellPath"] = a.HOMEBREW_BASH
        self.assertNotIn("shellPath", a.merge_pi_settings(current, managed()))
        current["shellPath"] = "/usr/local/bin/bash"
        self.assertEqual(a.merge_pi_settings(current, managed())["shellPath"], "/usr/local/bin/bash")

    def test_pi_bash_only_a_bash_that_exists(self):
        bash = a.pi_bash()
        if sys.platform != "darwin":
            self.assertIsNone(bash)
        elif bash is not None:
            self.assertTrue(os.access(bash, os.X_OK))

    def test_idempotent(self):
        once = a.merge_pi_settings(live(), managed())
        self.assertEqual(a.merge_pi_settings(copy.deepcopy(once), managed()), once)

    def test_run_json_echoes_unchanged_text_and_rejects_malformed(self):
        text = json.dumps(a.merge_pi_settings(live(), managed()), indent=2) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "x"))
            with open(os.path.join(tmp, "x", "m.json"), "w") as handle:
                json.dump(managed(), handle)
            env = dict(os.environ, CHEZMOI_SOURCE_DIR=tmp)
            code = "import sys; sys.path.insert(0, %r); import agent_settings as a; a.run_json('x/m.json', a.merge_pi_settings)" % str(ROOT / "lib")
            proc = subprocess.run([sys.executable, "-B", "-c", code], input=text, capture_output=True, text=True, env=env)
            self.assertEqual(proc.stdout, text)
            proc = subprocess.run([sys.executable, "-B", "-c", code], input="{not json", capture_output=True, text=True, env=env)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, "")


class PiFamilies(unittest.TestCase):
    def setUp(self):
        self.managed = json.loads((AGENT / "settings.managed.json").read_text())
        self.base = self.managed["enabledModels"]
        self.families = self.managed["_enabledModelFamilies"]

    def resolve(self, live=(), registry=None):
        return a.resolve_pi_enabled_models(self.base, list(live), self.families, registry or {})

    def test_numeric_stable_physical_provider_and_order(self):
        entries = [{"id": x, "provider": "openai"} for x in
                   ("gpt-6.9-astra", "gpt-6.10-astra", "gpt-6.99-astra-mini", "gpt-6.2-sol")]
        entries += [{"id": "gpt-99-sol", "type": "classifier"},
                    {"id": "gpt-99-sol", "api": "pi-virtual"},
                    {"id": "gpt-99-terra", "provider": "other"},
                    {"id": "gpt-6.2-sol", "type": "classifier"}]
        out, notes = self.resolve(registry={"openai": entries, "other": [{"id": "gpt-99-sol"}]})
        expected = list(self.base)
        expected[3] = "openai/gpt-6.10-astra"
        self.assertEqual(out, expected)
        self.assertEqual(notes, [])
        merged = a.merge_pi_settings({"packages": ["../local"], "custom": True}, self.managed, registry={"openai": entries})
        self.assertEqual(merged["enabledModels"], expected)
        self.assertTrue(merged["custom"])
        self.assertIn("../local", merged["packages"])
        self.assertNotIn("_enabledModelFamilies", merged)

    def test_retired_google_entries_and_advancing_openai_models(self):
        old = ["google/antigravity-gemini-4-" + name for name in ("carbon", "hydrogen", "neon")]
        current = {"enabledModels": old + ["openai/gpt-7-sol"],
                   "packages": ["npm:@cortexkit/pi-antigravity-auth@3.1.12", "../local"],
                   "unrelated": {"keep": True}}
        registry = {"openai": [{"id": "gpt-6.10-astra"}, {"id": "gpt-6.9-sol"}]}
        out = a.merge_pi_settings(current, self.managed, registry=registry)
        self.assertFalse(set(old) & set(out["enabledModels"]))
        self.assertNotIn("npm:@cortexkit/pi-antigravity-auth@3.1.12", out["packages"])
        self.assertIn("../local", out["packages"])
        self.assertEqual(out["unrelated"], {"keep": True})
        self.assertIn("openai/gpt-6.10-astra", out["enabledModels"])
        self.assertIn("openai/gpt-7-sol", out["enabledModels"])
        self.assertEqual(a.merge_pi_settings(copy.deepcopy(out), self.managed, registry=registry), out)

    def test_google_ai_ultra_models_advance_and_ignore_aliases(self):
        google = ["google-ai-ultra/gemini-4-" + name for name in ("carbon", "neon", "hydrogen")]
        google.append("google-ai-ultra/gemini-3.5-flash-lite")
        self.assertTrue(set(google) <= set(self.base))
        registry = {"google-ai-ultra": [{"id": "gemini-4.1-neon"}, {"id": "gemini-flash-lite-latest"},
                                        {"id": "gemini-3.6-flash-lite"}],
                    "google": [{"id": "gemini-5-carbon"}]}
        out, notes = self.resolve(registry=registry)
        self.assertEqual(notes, [])
        self.assertIn("google-ai-ultra/gemini-4.1-neon", out)
        self.assertIn("google-ai-ultra/gemini-3.6-flash-lite", out)
        self.assertIn("google-ai-ultra/gemini-4-carbon", out)
        self.assertNotIn("google-ai-ultra/gemini-flash-lite-latest", out)

    def test_floor_and_ambiguity(self):
        out, _ = self.resolve(["openai/gpt-7-sol"], {"openai": [{"id": "gpt-6.9-sol"}]})
        self.assertIn("openai/gpt-7-sol", out)
        out, notes = self.resolve(registry={"openai": [{"id": "gpt-6.3-sol"}, {"id": "gpt-6.3.0-sol"}]})
        self.assertIn("openai/gpt-6.2-sol", out)
        self.assertTrue(notes)
        out, _ = self.resolve(["openai/gpt-6.3.0-sol"], {"openai": [{"id": "gpt-6.3-sol"}]})
        self.assertIn("openai/gpt-6.3.0-sol", out)
        self.assertEqual(a.model_family_version("gpt-6.10.0-sol", self.families["families"][2]["pattern"]), (6, 10))

    def test_invalid_metadata_and_overlap(self):
        for mutation in (None, {"version": 2, "families": []},
                         {"version": 1, "families": [{"provider": "openai", "pattern": "("}]},
                         {"version": 1, "families": [{"provider": "openai", "pattern": ".*"}]},
                         {"version": 1, "families": [self.families["families"][0]] * 2}):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                a.resolve_pi_enabled_models(self.base, [], mutation, {})

    def test_modify_wrapper_uses_temporary_home_and_noop_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = home / ".pi/agent/models-store.json"
            store.parent.mkdir(parents=True)
            store.write_text(json.dumps({"openai": {"models": [{"id": "gpt-6.10-sol"}]}}))
            env = dict(os.environ, HOME=tmp, CHEZMOI_SOURCE_DIR=str(ROOT))
            code = "import sys; sys.path.insert(0, %r); import agent_settings as a; a.run_json(%r, a.merge_pi_settings_here)" % (str(ROOT / "lib"), "private_dot_pi/private_agent/settings.managed.json")
            first = subprocess.run([sys.executable, "-B", "-c", code], input="{}", capture_output=True, text=True, env=env, check=True)
            self.assertIn("openai/gpt-6.10-sol", json.loads(first.stdout)["enabledModels"])
            second = subprocess.run([sys.executable, "-B", "-c", code], input=first.stdout, capture_output=True, text=True, env=env, check=True)
            self.assertEqual(first.stdout, second.stdout)
            store.unlink()
            third = subprocess.run([sys.executable, "-B", "-c", code], input=second.stdout, capture_output=True, text=True, env=env, check=True)
            self.assertEqual(second.stdout, third.stdout)
            self.assertIn("cannot read Pi catalog", third.stderr)

    def test_load_and_atomic_converge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings, managed, registry = (root / x for x in ("settings.json", "managed.json", "store.json"))
            managed.write_text(json.dumps(self.managed))
            self.assertEqual(a.load_pi_models_store(registry)[0], {})
            self.assertFalse(a.converge_pi_enabled_models(settings, managed, registry))
            settings.write_text(json.dumps({"enabledModels": self.base, "unrelated": {"keep": True}}))
            registry.write_text("broken")
            self.assertFalse(a.converge_pi_enabled_models(settings, managed, registry))
            before = settings.stat().st_ino
            registry.write_text(json.dumps({"openai": {"models": [{"id": "gpt-6.10-sol"}]}}))
            self.assertTrue(a.converge_pi_enabled_models(settings, managed, registry))
            self.assertNotEqual(before, settings.stat().st_ino)
            self.assertTrue(json.loads(settings.read_text())["unrelated"]["keep"])
            before = settings.stat().st_ino
            self.assertFalse(a.converge_pi_enabled_models(settings, managed, registry))
            self.assertEqual(before, settings.stat().st_ino)


class HookRetirement(unittest.TestCase):
    def test_retired_plan_hook_removed_without_disturbing_other_hooks(self):
        hook = lambda command: {"type": "command", "command": command}
        keep = hook("$HOME/.claude/hooks/keep.sh")
        other = hook("echo other-event")
        for prefix in ("$HOME", "~", "/Users/example"):
            with self.subTest(prefix=prefix):
                retired = hook('"%s/.claude/hooks/save-plan-to-obsidian.sh"' % prefix)
                live = {"Stop": [{"matcher": "*", "hooks": [retired, keep]},
                                 {"hooks": [retired]}],
                        "SessionEnd": [{"hooks": [other]}],
                        "OnlyRetired": [{"hooks": [retired]}]}
                expected = {"Stop": [{"matcher": "*", "hooks": [keep]}],
                            "SessionEnd": [{"hooks": [other]}]}
                once = a.merge_hooks(live, {})
                self.assertEqual(once, expected)
                self.assertEqual(a.merge_hooks(copy.deepcopy(once), {}), once)

    def test_managed_configs_and_source_do_not_enable_retired_hook(self):
        for path in (ROOT / "private_dot_claude/settings.managed.json",
                     AGENT / "pi-plan-mode.managed.json"):
            with self.subTest(path=path):
                self.assertNotIn("save-plan-to-obsidian.sh", json.dumps(json.loads(path.read_text())))
        self.assertFalse((ROOT / "private_dot_claude/hooks/executable_save-plan-to-obsidian.sh").exists())
        self.assertIn(".claude/hooks/save-plan-to-obsidian.sh",
                      (ROOT / ".chezmoiremove").read_text().splitlines())


class PiConfigFiles(unittest.TestCase):
    def test_suite_replaces_retired_npm_packages(self):
        settings = json.loads((AGENT / "settings.managed.json").read_text())
        sources = [p if isinstance(p, str) else p["source"] for p in settings["packages"]]
        self.assertEqual(sum(s.startswith(SUITE + "@") for s in sources), 1)
        retired = {"npm:pi-btw", "npm:pi-vim", "npm:@saadjs/pi-stash",
                   "npm:pi-sticky-last-prompt", "npm:pi-cc-extensions", "npm:@juicesharp/rpiv-todo"}
        self.assertFalse(retired.intersection(sources))
        names = {re.sub(r"(?<=.)@[^@]*$", "", s) for s in sources}
        for name in ("npm:pi-autoresearch", "npm:@gotgenes/pi-anthropic-auth", "npm:pi-web-access"):
            self.assertIn(name, names)

    def test_npm_packages_are_pinned(self):
        # Converge never upgrades an unpinned npm package, so each machine would keep
        # whatever version it first installed.
        settings = json.loads((AGENT / "settings.managed.json").read_text())
        sources = [p if isinstance(p, str) else p["source"] for p in settings["packages"]]
        for source in sources:
            if source.startswith("npm:"):
                self.assertRegex(source, r"^npm:@?[^@]+@\d+\.\d+\.\d+$", source)
        self.assertIn("**/*.managed.json", (ROOT / ".chezmoiignore").read_text())

    def test_plan_defaults_do_not_seed_google_scouts(self):
        config = json.loads((AGENT / "pi-plan-mode.managed.json").read_text())
        scouts = config["scoutModelMap"]
        self.assertNotIn("google/antigravity-gemini-4-carbon", scouts)
        self.assertNotIn("google/antigravity-gemini-4-neon", scouts)
        self.assertIn("openai/gpt-6-astra", scouts)

    def test_plan_defaults_do_not_seed_implementation_models(self):
        config = json.loads((AGENT / "pi-plan-mode.managed.json").read_text())
        self.assertNotIn("implementationModelMap", config)
        self.assertNotIn("implementationModelMap", a.seed_defaults({}, config))
        for mapping in ({}, [], {"anthropic/claude-fable-5-1": []},
                        {"openai-codex/gpt-6-astra": ["personal:model:high"]},
                        {"unrelated": "personal:model:low"}):
            with self.subTest(mapping=mapping):
                current = {"implementationModelMap": mapping, "plannerTimeoutSeconds": 123}
                once = a.seed_defaults(current, config)
                self.assertEqual(once["implementationModelMap"], mapping)
                self.assertEqual(once["plannerTimeoutSeconds"], 123)
                self.assertEqual(a.seed_defaults(once, config), once)

    def test_todo_config_preserves_the_personal_collapse_key(self):
        config = json.loads((AGENT / "pi-todo.json").read_text())
        self.assertEqual(config["collapseKey"], "ctrl+t")

    def test_footer_steps_effort_on_ctrl_arrows(self):
        config = json.loads((AGENT / "pi-status-footer.json").read_text())
        self.assertEqual(config["effortKeys"], {"up": "ctrl+right", "down": "ctrl+left"})

    def test_keybindings_select_model_on_alt_p_with_cycling_off(self):
        keys = json.loads((AGENT / "keybindings.json").read_text())
        self.assertEqual(keys["app.model.select"], "alt+p")
        self.assertEqual(keys["app.model.cycleForward"], [])
        self.assertEqual(keys["app.model.cycleBackward"], [])
        # Ctrl+D is navigation, never an empty-editor process exit (even without Vim).
        self.assertEqual(keys["app.exit"], [])
        # The other assignments stay as they were.
        # ctrl+t is pi-todo's panel toggle and the footer steps effort on ctrl+left/right,
        # so effort has no cycle key and the arrows leave word motion and tree folding to alt.
        # ctrl+y is tool-gate's approvals toggle, so Pi's yank gives it up.
        self.assertEqual(keys["app.thinking.cycle"], [])
        for action in ("tui.editor.cursorWordLeft", "tui.editor.cursorWordRight", "app.tree.foldOrUp", "app.tree.unfoldOrDown"):
            self.assertFalse({"ctrl+left", "ctrl+right"} & set(keys[action]), action)
        self.assertEqual(keys["app.thinking.toggle"], [])
        self.assertEqual(keys["tui.editor.yank"], [])
        self.assertEqual(keys["tui.editor.historyPrevious"], "ctrl+p")
        self.assertEqual(keys["tui.select.up"], ["up", "ctrl+k"])
        self.assertEqual(keys["tui.select.down"], ["down", "ctrl+j"])
        # No global half-page scroll on ctrl+u/ctrl+d: they stay the editor's and pi-vim's.
        bound = {k for v in keys.values() for k in ([v] if isinstance(v, str) else v)}
        self.assertNotIn("ctrl+u", bound)
        self.assertNotIn("ctrl+d", bound)
        self.assertNotIn("ctrl+shift+t", bound)
        # PageUp/PageDown scroll half a page, as in Claude Code.
        self.assertEqual(keys["tui.altScreen.halfPageUp"], "pageUp")
        self.assertEqual(keys["tui.altScreen.halfPageDown"], "pageDown")
        self.assertEqual(keys["tui.altScreen.pageUp"], [])
        self.assertEqual(keys["tui.altScreen.pageDown"], [])

    def test_cc_render_config_is_not_tracked(self):
        """pi-cc-render's settings panel writes its file, so the file is the program's, not a target."""
        self.assertFalse((AGENT / "pi-cc-extensions.json").exists())
        self.assertFalse((AGENT / "pi-cc-render.json").exists())


class HostScopedMcp(unittest.TestCase):
    SERVERS = {
        "everywhere": {"command": "a"},
        "nuc-only": {"command": "b", "hosts": ["nuc"], "projects": ".x", "repos": ["r"]},
    }

    def test_listed_host_keeps_the_server_without_hosts(self):
        out = a.for_host(self.SERVERS, "nuc")
        self.assertEqual(out["nuc-only"], {"command": "b", "projects": ".x", "repos": ["r"]})
        self.assertEqual(out["everywhere"], {"command": "a"})

    def test_other_hosts_get_it_disabled_and_unscoped(self):
        out = a.for_host(self.SERVERS, "mac-pro")
        self.assertEqual(out["nuc-only"], {"command": "b", "enabled": False})
        self.assertNotIn("hosts", self.SERVERS["everywhere"])
        self.assertIn("hosts", self.SERVERS["nuc-only"])  # input untouched

    def test_claude_drops_a_server_off_its_host(self):
        live = {"mcpServers": {"nuc-only": {"type": "stdio", "command": "b", "args": [], "env": {}}}}
        merged = a.merge_claude_mcp(live, a.for_host(self.SERVERS, "mac-air"))
        self.assertNotIn("nuc-only", merged["mcpServers"])
        self.assertIn("everywhere", merged["mcpServers"])

    def test_codex_writes_it_disabled(self):
        text = a.merge_codex_toml("", a.for_host(self.SERVERS, "mac-air"))
        self.assertIn("[mcp_servers.nuc-only]", text)
        self.assertIn("enabled = false", text.split("[mcp_servers.nuc-only]")[1])

    def test_real_set_parses_and_gates_the_nuc_servers(self):
        # This checkout's managed set, not the deployed one: no `chezmoi source-path`, whose
        # state lock another session's apply can hold.
        with mock.patch.dict(os.environ, {"CHEZMOI_SOURCE_DIR": str(ROOT)}):
            mac = a.mcp_servers(host="mac-pro")
            nuc = a.mcp_servers(host="nuc")
        self.assertIs(mac["telebrowser"].get("enabled"), False)
        self.assertNotIn("enabled", nuc["telebrowser"])

    def test_npx_servers_run_outside_any_project(self):
        # Started from a project whose package.json sets devEngines, npx refuses to run under
        # another Node (EBADDEVENGINES); --prefix /tmp keeps it out of the session's project.
        from unittest import mock
        with mock.patch.dict(os.environ, {"CHEZMOI_SOURCE_DIR": str(ROOT)}):
            servers = a.mcp_servers(host="mac-pro")
        for name, server in servers.items():
            if server.get("command") == "npx":
                self.assertEqual(server["args"][:2], ["--prefix", "/tmp"], name)


class RetiredMcp(unittest.TestCase):
    def test_claude_drops_a_retired_server_and_keeps_claude_own(self):
        live = {"mcpServers": {"chrome-devtools": {"command": "npx"}, "mine": {"command": "x"}}}
        merged = a.merge_claude_mcp(live, {})
        self.assertEqual(set(merged["mcpServers"]), {"mine"})

    def test_codex_drops_a_retired_table_and_its_subtables(self):
        text = '[mcp_servers.chrome-devtools]\ncommand = "npx"\n\n[mcp_servers.chrome-devtools.env]\nA = "1"\n\n[mcp_servers.mine]\ncommand = "x"\n'
        out = a.merge_codex_toml(text, {})
        self.assertNotIn("chrome-devtools", out)
        self.assertIn("[mcp_servers.mine]", out)

    def test_agy_drops_a_retired_server_and_keeps_user_servers(self):
        live = {"mcpServers": {"chrome-devtools": {"command": "npx"}, "mine": {"command": "x"}}}
        merged = a.merge_agy_mcp(live, {})
        self.assertEqual(set(merged["mcpServers"]), {"mine"})


class AgyConfig(unittest.TestCase):
    def test_agy_settings_sparse_merge_unset_and_permissions_union(self):
        managed = json.loads((ROOT / "private_dot_gemini/antigravity-cli/settings.managed.json").read_text())
        live = {
            "model": "Gemini 4 Neon (High)",
            "trustedWorkspaces": ["/Users/example/Projects/dotfiles"],
            "colorScheme": "tokyo night",
            "useG1Credits": True,
            "allowNonWorkspaceAccess": True,
            "altScreenMode": "default",
            "statusLine": {"command": "~/.gemini/antigravity-cli/statusline.sh", "padding": 1},
            "permissions": {
                "allow": ["command(git status)", "command(cargo test)"],
                "ask": ["command(custom-ask)"],
                "deny": ["write_file(/etc/passwd)"],
            },
        }
        out = a.merge_agy_settings(live, managed)
        # Runtime keys survive.
        self.assertEqual(out["model"], "Gemini 4 Neon (High)")
        self.assertEqual(out["trustedWorkspaces"], ["/Users/example/Projects/dotfiles"])
        # _unset removes drifted default keys and never leaks _ keys.
        for key in ("colorScheme", "useG1Credits", "allowNonWorkspaceAccess", "copyOnSelect", "_unset", "_comment"):
            self.assertNotIn(key, out)
        # Managed non-default keys win.
        self.assertEqual(out["altScreenMode"], "always")
        self.assertIs(out["enableTerminalSandbox"], True)
        self.assertEqual(out["editorMode"], "vim")
        self.assertIs(out["vimInsertFirst"], True)
        self.assertIs(out["notifications"], True)
        self.assertIs(out["showTips"], False)
        self.assertIs(out["showFeedbackSurvey"], False)
        # statusLine preserves agy-normalized object when command matches and enabled != False.
        self.assertEqual(out["statusLine"], {"command": "~/.gemini/antigravity-cli/statusline.sh", "padding": 1})
        # permissions union-merge without duplicates, preserving interactive TUI approvals.
        self.assertIn("command(cargo test)", out["permissions"]["allow"])
        self.assertEqual(out["permissions"]["allow"].count("command(git status)"), 1)
        self.assertIn("command(custom-ask)", out["permissions"]["ask"])
        self.assertIn("command(slackcli messages send)", out["permissions"]["ask"])
        self.assertEqual(out["permissions"]["deny"], ["write_file(/etc/passwd)"])
        # Idempotent.
        self.assertEqual(a.merge_agy_settings(copy.deepcopy(out), managed), out)
        # Absent live file bootstraps cleanly with statusLine set.
        fresh = a.merge_agy_settings({}, managed)
        self.assertEqual(fresh["statusLine"], managed["statusLine"])
        self.assertEqual(a.merge_agy_settings(copy.deepcopy(fresh), managed), fresh)

    def test_agy_hooks_fold_herdr_installer_and_preserve_custom(self):
        managed = json.loads((ROOT / "private_dot_gemini/config/hooks.managed.json").read_text())
        live = {
            "herdr": {
                "PreInvocation": [
                    {
                        "command": "bash '/Users/example/.gemini/config/hooks/herdr-agent-state.sh' session",
                        "timeout": 10,
                        "type": "command",
                    }
                ]
            },
            "custom-lint": {
                "PreToolUse": [
                    {
                        "matcher": "run_command",
                        "hooks": [
                            {"type": "command", "command": "./lint.sh"},
                            {"type": "command", "command": "$HOME/.claude/hooks/save-plan-to-obsidian.sh"},
                        ],
                    }
                ]
            },
        }
        out = a.merge_agy_hooks(live, managed)
        self.assertEqual(len(out["herdr"]["PreInvocation"]), 1)
        self.assertIn("$HOME/.gemini/config/hooks/herdr-agent-state.sh",
                      out["herdr"]["PreInvocation"][0]["command"])
        self.assertEqual(out["custom-lint"]["PreToolUse"][0]["hooks"],
                         [{"type": "command", "command": "./lint.sh"}])
        self.assertEqual(a.merge_agy_hooks(copy.deepcopy(out), managed), out)

    def test_agy_mcp_host_gating_oauth_and_live_tweaks(self):
        with mock.patch.dict(os.environ, {"CHEZMOI_SOURCE_DIR": str(ROOT)}):
            mac_servers = a.mcp_servers(host="mac-pro")
            nuc_servers = a.mcp_servers(host="nuc")
        # cloudflare and paperless are repo-scoped now; gate them here as if they were global.
        for servers in (mac_servers, nuc_servers):
            for name in ("cloudflare", "paperless"):
                servers[name] = {k: v for k, v in servers[name].items() if k not in ("enabled", "repos")}
        live = {
            "mcpServers": {
                "cloudflare": {
                    "serverUrl": "https://mcp.cloudflare.com/mcp",
                    "disabled": True,
                    "timeoutSeconds": 600,
                },
                "telebrowser": {"command": "telebrowser", "args": ["mcp"]},
                "custom-local": {"command": "my-mcp", "args": []},
            }
        }
        mac_out = a.merge_agy_mcp(live, mac_servers)
        # Wrong-host and project-scoped servers omitted globally.
        self.assertNotIn("telebrowser", mac_out["mcpServers"])
        self.assertNotIn("vercel", mac_out["mcpServers"])
        self.assertNotIn("mobile", mac_out["mcpServers"])
        # User-added server and per-server tweaks (disabled, timeoutSeconds) survive.
        self.assertIn("custom-local", mac_out["mcpServers"])
        self.assertIs(mac_out["mcpServers"]["cloudflare"]["disabled"], True)
        self.assertEqual(mac_out["mcpServers"]["cloudflare"]["timeoutSeconds"], 600)
        # Authelia servers carry oauth.clientId without callbackPort or scope.
        self.assertEqual(mac_out["mcpServers"]["paperless"], {
            "serverUrl": "https://paperless.mcp.spencerboucher.com/mcp",
            "oauth": {"clientId": "paperless-mcp"},
        })
        self.assertEqual(a.merge_agy_mcp(copy.deepcopy(mac_out), mac_servers), mac_out)
        # On NUC, telebrowser is present.
        nuc_out = a.merge_agy_mcp({}, nuc_servers)
        self.assertEqual(nuc_out["mcpServers"]["telebrowser"], {"command": "telebrowser", "args": ["mcp"]})

    def test_enable_project_servers_writes_agy_workspace_mcp_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects = Path(tmp) / "Projects"
            repo = projects / "demo"
            repo.mkdir(parents=True)
            subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
            (repo / ".vercel").mkdir()
            with mock.patch.dict(os.environ, {"CHEZMOI_SOURCE_DIR": str(ROOT), "CHEZMOI_HOST": "mac-pro"}), \
                 mock.patch.object(a, "PROJECTS", str(projects)):
                a.enable_project_servers()
            agy_mcp = json.loads((repo / ".agents/mcp_config.json").read_text())
            self.assertEqual(agy_mcp["mcpServers"]["vercel"], {"serverUrl": "https://mcp.vercel.com"})
            exclude = (repo / ".git/info/exclude").read_text().splitlines()
            self.assertIn("/.agents/mcp_config.json", exclude)

    def _scoped_tree(self, tmp):
        projects = Path(tmp) / "Projects"
        for name in ("a", "b"):
            repo = projects / name
            repo.mkdir(parents=True)
            subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
        wt = projects / "a/.worktrees/w"
        wt.mkdir(parents=True)
        (wt / ".git").write_text("gitdir: elsewhere\n")
        return projects

    def _run_scoped(self, projects, servers):
        with mock.patch.object(a, "PROJECTS", str(projects)), \
             mock.patch.object(a, "mcp_servers", return_value=servers):
            a.enable_project_servers()

    def test_repos_scope_enables_listed_repo_its_worktrees_and_hub(self):
        servers = {"s": {"url": "https://x", "enabled": False, "repos": [".", "a"]}}
        with tempfile.TemporaryDirectory() as tmp:
            projects = self._scoped_tree(tmp)
            self._run_scoped(projects, servers)
            for where in (projects / "a", projects / "a/.worktrees/w", projects):
                data = json.loads((where / ".pi/mcp.json").read_text())
                self.assertEqual(data, {"mcpServers": {"s": {"enabled": True}}}, where)
            self.assertFalse((projects / "b/.pi/mcp.json").exists())
            self.assertIn("/.pi/mcp.json", (projects / "a/.worktreeinclude").read_text().splitlines())
            self.assertIn("/.worktreeinclude", (projects / "a/.git/info/exclude").read_text().splitlines())
            self.assertFalse((projects / ".git").exists())

    def test_marker_list_matches_any_marker(self):
        servers = {"s": {"url": "https://x", "enabled": False, "projects": [".m1", "m2.json"]}}
        with tempfile.TemporaryDirectory() as tmp:
            projects = self._scoped_tree(tmp)
            (projects / "b/m2.json").write_text("{}")
            self._run_scoped(projects, servers)
            self.assertTrue((projects / "b/.pi/mcp.json").exists())
            self.assertFalse((projects / "a/.pi/mcp.json").exists())

    def test_checkout_leaving_scope_loses_only_our_override(self):
        servers = {"s": {"url": "https://x", "enabled": False, "repos": ["a"]}}
        with tempfile.TemporaryDirectory() as tmp:
            projects = self._scoped_tree(tmp)
            b = projects / "b"
            (b / ".pi").mkdir()
            (b / ".pi/mcp.json").write_text(json.dumps({"mcpServers": {"s": {"enabled": True}, "other": {"url": "u"}}}))
            (b / ".codex").mkdir()
            (b / ".codex/config.toml").write_text("[mcp_servers.s]\nenabled = true\n\n[mcp_servers.other]\nurl = \"u\"\n")
            (b / ".opencode").mkdir()
            (b / ".opencode/opencode.jsonc").write_text(json.dumps({"mcp": {"s": {"enabled": True}, "other": {"enabled": True}}}))
            (b / ".agents").mkdir()
            (b / ".agents/mcp_config.json").write_text(json.dumps({"mcpServers": {"s": {"serverUrl": "https://x"}, "other": {"serverUrl": "u"}}}))
            self._run_scoped(projects, servers)
            self.assertEqual(json.loads((b / ".pi/mcp.json").read_text()), {"mcpServers": {"other": {"url": "u"}}})
            self.assertEqual((b / ".codex/config.toml").read_text(), "[mcp_servers.other]\nurl = \"u\"\n")
            self.assertEqual(json.loads((b / ".opencode/opencode.jsonc").read_text()), {"mcp": {"other": {"enabled": True}}})
            self.assertEqual(json.loads((b / ".agents/mcp_config.json").read_text()), {"mcpServers": {"other": {"serverUrl": "u"}}})

    def test_scoped_servers_are_never_host_limited(self):
        servers = json.loads((ROOT / "dot_config/mcp/mcp.managed.json").read_text())["mcpServers"]
        for name, server in servers.items():
            if server.get("projects") or server.get("repos"):
                self.assertNotIn("hosts", server, name)

    def test_pi_and_claude_conversions(self):
        self.assertEqual(a._pi_from_claude({"type": "stdio", "command": "npx", "args": ["x"], "env": {}}),
                         {"command": "npx", "args": ["x"], a.MIRROR_TAG: "claude"})
        self.assertEqual(a._pi_from_claude({"type": "http", "url": "u", "headers": {"h": "${T}"},
                                            "oauth": {"clientId": "c", "callbackPort": 8766}}),
                         {"url": "u", "headers": {"h": "${T}"}, "oauth": {"clientId": "c", "callbackPort": 8766},
                          a.MIRROR_TAG: "claude"})
        self.assertEqual(a._claude_from_pi({"url": "u", "oauth": {"clientId": "c", "callbackPort": 8765},
                                            "exposure": "codemode", "description": "d"}),
                         {"type": "http", "url": "u", "oauth": {"clientId": "c", "callbackPort": 8766}})
        self.assertEqual(a._claude_from_pi({"url": "u", "oauth": {"scope": "s"}}), {"type": "http", "url": "u"})
        self.assertEqual(a._claude_from_pi({"command": "bash", "args": ["./x.sh"], "cwd": "."}),
                         {"type": "stdio", "command": "bash", "args": ["./x.sh"]})
        self.assertIsNone(a._claude_from_pi({"command": "x", "cwd": "sub"}))
        self.assertIsNone(a._claude_from_pi({"url": "u", "auth": "anthropic"}))

    def _mirror_tree(self, tmp):
        projects = Path(tmp) / "Projects"
        repo = projects / "r"
        repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        return projects, repo

    def test_mirror_claude_servers_into_pi_and_back_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects, repo = self._mirror_tree(tmp)
            (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {
                "duck": {"command": "uvx", "args": ["d"]}, "shared": {"url": "https://s"}}}))
            (repo / ".pi").mkdir()
            (repo / ".pi/mcp.json").write_text(json.dumps({"mcpServers": {
                "shared": {"url": "https://mine"}, "vercel": {"enabled": True}}}))
            claude = {"projects": {os.path.realpath(repo): {"mcpServers": {
                "local": {"type": "stdio", "command": "npx", "args": ["l"]},
                "vercel": {"type": "http", "url": "https://mcp.vercel.com"}}}}}
            run = lambda: a.mirror_project_servers(claude)
            with mock.patch.object(a, "PROJECTS", str(projects)), \
                 mock.patch.object(a, "mcp_servers", return_value={"vercel": {"url": "https://mcp.vercel.com"}}), \
                 contextlib.redirect_stdout(io.StringIO()):
                run()
                pi = json.loads((repo / ".pi/mcp.json").read_text())["mcpServers"]
                # pi's own definitions and managed overrides stay; Claude's others are mirrored.
                self.assertEqual(pi["shared"], {"url": "https://mine"})
                self.assertEqual(pi["vercel"], {"enabled": True})
                self.assertEqual(pi["duck"], {"command": "uvx", "args": ["d"], a.MIRROR_TAG: "claude"})
                self.assertEqual(pi["local"], {"command": "npx", "args": ["l"], a.MIRROR_TAG: "claude"})
                self.assertIn("/.pi/mcp.json", (repo / ".git/info/exclude").read_text())
                before = (repo / ".pi/mcp.json").read_text()
                run()
                self.assertEqual((repo / ".pi/mcp.json").read_text(), before)
                # A source that goes away takes its mirror with it.
                (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"shared": {"url": "https://s"}}}))
                run()
                pi = json.loads((repo / ".pi/mcp.json").read_text())["mcpServers"]
                self.assertNotIn("duck", pi)
                self.assertIn("local", pi)

    def test_tracked_pi_file_is_not_mirrored_into(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects, repo = self._mirror_tree(tmp)
            (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"duck": {"command": "uvx"}}}))
            (repo / ".pi").mkdir()
            own = json.dumps({"mcpServers": {}})
            (repo / ".pi/mcp.json").write_text(own)
            subprocess.run(["git", "-C", str(repo), "add", ".pi/mcp.json"], check=True)
            with mock.patch.object(a, "PROJECTS", str(projects)), \
                 mock.patch.object(a, "mcp_servers", return_value={}):
                a.mirror_project_servers({})
            self.assertEqual((repo / ".pi/mcp.json").read_text(), own)

    def test_pi_only_servers_reach_claude_local_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects, repo = self._mirror_tree(tmp)
            (repo / ".pi").mkdir()
            (repo / ".pi/mcp.json").write_text(json.dumps({"mcpServers": {
                "mail": {"url": "https://m", "exposure": "codemode"},
                "ynab": {"url": "https://y"},
                "copy": {"command": "x", a.MIRROR_TAG: "claude"},
                "both": {"url": "https://b"}}}))
            (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"both": {"url": "https://b"}}}))
            with mock.patch.object(a, "PROJECTS", str(projects)), \
                 mock.patch.object(a, "mcp_servers", return_value={"ynab": {"url": "https://y"}}):
                want = a.pi_servers_for_claude()
            real = os.path.realpath(repo)
            self.assertEqual(want, {real: {"mail": {"type": "http", "url": "https://m"}}})
            out = a.merge_claude_mcp({}, {}, None, want)
            self.assertEqual(out["projects"][real]["mcpServers"], {"mail": {"type": "http", "url": "https://m"}})
            self.assertEqual(a.merge_claude_mcp(copy.deepcopy(out), {}, None, want), out)

    def test_claude_purges_retired_servers_from_project_scope(self):
        live = {"projects": {"/r": {"mcpServers": {"obsidian": {"url": "o"}, "mine": {"url": "m"}}}}}
        out = a.merge_claude_mcp(live, {})
        self.assertEqual(out["projects"]["/r"]["mcpServers"], {"mine": {"url": "m"}})
        self.assertEqual(a.merge_claude_mcp(out, {}), out)

    def test_repo_defined_server_is_not_edited(self):
        servers = {"s": {"url": "https://x", "enabled": False, "repos": ["a"]}}
        with tempfile.TemporaryDirectory() as tmp:
            projects = self._scoped_tree(tmp)
            (projects / "a/.pi").mkdir()
            own = json.dumps({"mcpServers": {"s": {"type": "http", "url": "https://own"}}})
            (projects / "a/.pi/mcp.json").write_text(own)
            self._run_scoped(projects, servers)
            self.assertEqual((projects / "a/.pi/mcp.json").read_text(), own)

    def test_tracked_worktreeinclude_is_left_alone(self):
        servers = {"s": {"url": "https://x", "enabled": False, "repos": ["a"]}}
        with tempfile.TemporaryDirectory() as tmp:
            projects = self._scoped_tree(tmp)
            (projects / "a/.worktreeinclude").write_text(".env\n")
            subprocess.run(["git", "-C", str(projects / "a"), "add", ".worktreeinclude"], check=True, capture_output=True)
            self._run_scoped(projects, servers)
            self.assertEqual((projects / "a/.worktreeinclude").read_text(), ".env\n")

    def test_merge_claude_mcp_removes_stale_local_scope(self):
        server = {"url": "https://x", "enabled": False, "repos": ["a"]}
        entry = a._claude_entry(server)
        live = {"projects": {
            "/r1": {"mcpServers": {"s": entry, "keep": {"type": "stdio", "command": "c", "args": [], "env": {}}}},
            "/r2": {"mcpServers": {"s": {"type": "http", "url": "https://other"}}},
        }}
        out = a.merge_claude_mcp(live, {"s": server}, {"s": ["/r3"]})
        self.assertNotIn("s", out["projects"]["/r1"]["mcpServers"])
        self.assertIn("keep", out["projects"]["/r1"]["mcpServers"])
        self.assertEqual(out["projects"]["/r2"]["mcpServers"]["s"]["url"], "https://other")
        self.assertIn("s", out["projects"]["/r3"]["mcpServers"])

    def test_scoped_servers_are_off_at_user_level(self):
        servers = json.loads((ROOT / "dot_config/mcp/mcp.managed.json").read_text())["mcpServers"]
        self.assertNotIn("context7", servers)
        for name, server in servers.items():
            if server.get("projects") or server.get("repos"):
                self.assertIs(server.get("enabled"), False, name)
            repos = server.get("repos", [])
            self.assertEqual(len(repos), len(set(repos)), name)
            self.assertTrue(all(isinstance(r, str) for r in repos), name)

    def test_agy_slack_ask_rules_cover_all_claude_slack_write_guards(self):
        claude = json.loads((ROOT / "private_dot_claude/settings.managed.json").read_text())
        agy = json.loads((ROOT / "private_dot_gemini/antigravity-cli/settings.managed.json").read_text())
        claude_slack = sorted(
            r.removeprefix("Bash(*slackcli*").removesuffix("*)").strip()
            for r in claude["permissions"]["ask"] if "slackcli" in r
        )
        agy_slack = sorted(
            r.removeprefix("command(slackcli ").removesuffix(")").strip()
            for r in agy["permissions"]["ask"] if "slackcli" in r
        )
        self.assertEqual(agy_slack, claude_slack)
        self.assertEqual((ROOT / "private_dot_gemini/config/symlink_AGENTS.md").read_text().strip(),
                         "../../.agents/AGENTS.md")


class HarnessUpdates(unittest.TestCase):
    def test_claude_migrates_voice_and_retires_fork_subagent_env(self):
        managed = json.loads((ROOT / "private_dot_claude/settings.managed.json").read_text())
        live = {
            "voiceEnabled": True,
            "env": {"CLAUDE_CODE_FORK_SUBAGENT": "1", "KEEP_ME": "yes"},
        }
        out = a.merge_agent_settings(live, managed)
        self.assertNotIn("voiceEnabled", out)
        self.assertEqual(out["voice"], {"enabled": True})
        self.assertIs(out["useAutoModeDuringPlan"], True)
        self.assertIs(out["externalEditorContext"], True)
        self.assertNotIn("CLAUDE_CODE_FORK_SUBAGENT", out["env"])
        self.assertEqual(out["env"]["KEEP_ME"], "yes")
        # Explicit opt-out ("0") survives.
        opt_out = a.merge_agent_settings({"env": {"CLAUDE_CODE_FORK_SUBAGENT": "0"}}, managed)
        self.assertEqual(opt_out["env"]["CLAUDE_CODE_FORK_SUBAGENT"], "0")

    def test_codex_pins_vim_mode_and_hides_tooltips(self):
        out = a.merge_codex_toml("", {})
        self.assertIn("vim_mode_default = true", out)
        self.assertIn("show_tooltips = false", out)
        self.assertEqual(a.merge_codex_toml(out, {}), out)


if __name__ == "__main__":
    unittest.main()
