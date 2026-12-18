"""Tests for Zellij's managed config.kdl merge, its themes and its keybinding preset.
Fixtures only: no live Zellij configuration or session is touched."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ZELLIJ = ROOT / "dot_config/zellij"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "lib"))
import zellij_config as z  # noqa: E402

MANAGED = (ZELLIJ / "config.managed.kdl").read_text()

# What Zellij's first run writes (abridged): commented-out reference options and the
# built-in plugin aliases spelled out.
FIRST_RUN = """
// Plugin aliases - can be used to change the implementation of Zellij
plugins {
    about location="zellij:about"
    tab-bar location="zellij:bars" {
        role "tab-bar"
    }
}

load_plugins {
    zellij:bars {
        role "link"
    }
}
web_client {
    font "monospace"
}

// Choose the theme that is specified in the themes section.
// theme "dracula"
/*
 multi-line comment { with a brace
*/
"""


class Merge(unittest.TestCase):
    def test_empty_live_is_the_managed_file(self):
        self.assertEqual(z.merge("", MANAGED), MANAGED)

    def test_first_run_file_is_replaced(self):
        self.assertEqual(z.merge(FIRST_RUN, MANAGED), MANAGED)

    def test_managed_settings_win_whole_blocks_included(self):
        live = MANAGED.replace('theme_dark "custom-dark"', 'theme_dark "dracula"')
        live = live.replace("font_size 14", "font_size 18\n    font_weight \"bold\"")
        self.assertEqual(z.merge(live, MANAGED), MANAGED)

    def test_settings_screen_saves_of_other_settings_are_kept(self):
        live = MANAGED + "\nmouse_hover_effects false\n// tray stays hidden\nattention {\n    tray_icon false\n}\n"
        merged = z.merge(live, MANAGED)
        self.assertTrue(merged.startswith(MANAGED))
        tail = merged[len(MANAGED):]
        self.assertIn(z.KEPT, tail)
        self.assertIn("mouse_hover_effects false", tail)
        self.assertIn("// tray stays hidden\nattention {\n    tray_icon false\n}", tail)

    def test_a_saved_setting_in_the_middle_is_kept_once(self):
        live = MANAGED.replace("on_quit", 'mouse_click_through true\non_quit', 1)
        merged = z.merge(live, MANAGED)
        self.assertEqual(merged.count("mouse_click_through true"), 1)
        self.assertEqual(z.merge(merged, MANAGED), merged)

    def test_idempotent(self):
        live = FIRST_RUN + "\nfocus_follows_mouse true\nui {\n    pane_frames {\n        rounded_corners true\n    }\n}\n"
        once = z.merge(live, MANAGED)
        self.assertEqual(z.merge(once, MANAGED), once)
        self.assertNotIn("dracula", once)
        self.assertIn("focus_follows_mouse true", once)

    def test_braces_and_slashes_in_strings_do_not_split_nodes(self):
        live = 'post_command_discovery_hook "echo \\"{ // }\\""\nscrollback_editor "/usr/bin/vim"\n'
        kinds = [(kind, name) for kind, name, _ in z.nodes(live) if kind == "node"]
        self.assertEqual(kinds, [("node", "post_command_discovery_hook"), ("node", "scrollback_editor")])
        merged = z.merge(live, MANAGED)
        self.assertIn('scrollback_editor "/usr/bin/vim"', merged)
        self.assertEqual(merged.count("post_command_discovery_hook"), MANAGED.count("post_command_discovery_hook"))

    def test_slashdash_nodes_are_their_own(self):
        live = MANAGED + '\n/-theme_dark "dracula"\n'
        merged = z.merge(live, MANAGED)
        self.assertIn('/-theme_dark "dracula"', merged)
        self.assertEqual(z.merge(merged, MANAGED), merged)

    def test_modify_script_reads_the_source(self):
        env = dict(os.environ, CHEZMOI_SOURCE_DIR=str(ROOT))
        out = subprocess.run([sys.executable, str(ZELLIJ / "modify_config.kdl")], input=FIRST_RUN,
                             env=env, capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout, MANAGED)


class Themes(unittest.TestCase):
    def test_generated_file_is_current(self):
        self.assertEqual((ZELLIJ / "themes/custom.kdl").read_text(), z.themes(ROOT),
                         "run python3 home/lib/zellij_config.py themes")

    def test_themes_carry_ghostty_palettes(self):
        text = z.themes(ROOT)
        for name in ("custom-dark", "custom-light"):
            palette, named = z.ghostty_palette(ROOT / "dot_config/ghostty/themes" / name)
            self.assertEqual(len(palette), 16, name)
            block = text.split(f"    {name} {{", 1)[1].split("\n    }\n", 1)[0]
            self.assertIn(f'black "{palette[0]}"', block)
            self.assertIn(f'bright_white "{palette[15]}"', block)
            # The Zellij terminal paints its window from text_unselected.
            unselected = block.split("text_unselected {", 1)[1].split("}", 1)[0]
            self.assertIn(f'base "{named["foreground"]}"', unselected)
            self.assertIn(f'background "{named["background"]}"', unselected)

    def test_ui_colors_pass_through_to_the_palette(self):
        # Every UI color is an ANSI index, except the default foreground and background.
        text = z.themes(ROOT)
        for name in ("custom-dark", "custom-light"):
            _, named = z.ghostty_palette(ROOT / "dot_config/ghostty/themes" / name)
            block = text.split(f"    {name} {{", 1)[1].split("\n    }\n", 1)[0]
            ui = block.split("terminal_colors", 1)[0]
            for line in ui.splitlines():
                if line.strip().startswith(("base", "background", "emphasis", "player")):
                    value = line.split(None, 1)[1]
                    with self.subTest(theme=name, line=line.strip()):
                        self.assertTrue(value.isdigit() and int(value) < 16
                                        or value.strip('"') in (named["foreground"], named["background"]))

    def test_config_names_the_generated_themes(self):
        self.assertIn('theme_dark "custom-dark"', MANAGED)
        self.assertIn('theme_light "custom-light"', MANAGED)


@unittest.skipUnless(shutil.which("zellij"), "zellij not installed")
class Zellij(unittest.TestCase):
    """The deployed directory, as Zellij itself reads it."""

    def test_config_and_preset_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            for part in ("keybinds", "themes"):
                shutil.copytree(ZELLIJ / part, Path(tmp) / part)
            (Path(tmp) / "config.kdl").write_text(MANAGED)
            out = subprocess.run(["zellij", "--config-dir", tmp, "setup", "--check"],
                                 capture_output=True, text=True, timeout=30)
            self.assertIn("[CONFIG FILE]: Well defined.", out.stdout + out.stderr)
            self.assertIn('keybinds preset="tmux"', MANAGED)
            preset = subprocess.run(["zellij", "setup", "--dump-keybinds", str(Path(tmp) / "keybinds/tmux.kdl")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(preset.returncode, 0, preset.stderr)
            self.assertIn('default_mode "locked"', preset.stdout)


def load_zj():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("zj", str(ROOT / "dot_local/bin/executable_zj"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ZjPifiClient(unittest.TestCase):
    """zj makes each session it opens a PiFi client; nothing runs, every command is stubbed."""

    DAEMON = ["pifi", "client", "daemon", "--kind", "zellij", "--session", "proj", "--ensure"]
    BIND = ["pifi", "clients", "bind", "zellij:proj", "--project", "proj", "--if-unbound"]

    def setUp(self):
        from unittest import mock
        self.mock = mock
        self.zj = load_zj()

    def spawned(self, which):
        with self.mock.patch.object(self.zj.shutil, "which", lambda name: which if name == "pifi" else None), \
                self.mock.patch.object(self.zj.subprocess, "Popen") as popen:
            self.zj.pifi_client("proj")
        return [c.args[0] for c in popen.call_args_list]

    def test_starts_the_daemon_and_binds_the_project_once(self):
        self.assertEqual(self.spawned("/x/pifi"), [self.DAEMON, self.BIND])

    def test_nothing_without_pifi(self):
        self.assertEqual(self.spawned(None), [])

    def test_switch_to_starts_it_after_the_client_arrives(self):
        calls = []
        zj = self.zj
        with self.mock.patch.object(zj, "action", lambda *a, **k: calls.append(("action", a[0]))), \
                self.mock.patch.object(zj, "wait_for_client", lambda name: calls.append(("wait", name))), \
                self.mock.patch.object(zj, "pifi_client", lambda name: calls.append(("pifi", name))):
            zj.switch_to("proj", Path("/tmp"), True)
        self.assertEqual(calls, [("action", "switch-session"), ("wait", "proj"), ("pifi", "proj")])

    def test_attaching_from_outside_starts_it_with_or_without_a_worktree(self):
        import threading
        zj = self.zj
        for worktree in (None, Path("/tmp/proj/.worktrees/b")):
            with self.subTest(worktree=worktree):
                calls, done = [], threading.Event()

                def pifi(name):
                    calls.append(("pifi", name))
                    if not worktree:
                        done.set()

                def focus(session, path):
                    calls.append(("focus", path))
                    done.set()

                def attach(cmd):
                    # The thread's last call must land while the stubs are still in place.
                    self.assertTrue(done.wait(5), "the attach thread never finished")
                    calls.append(("attach", cmd[-1]))
                    return 0
                with self.mock.patch.object(zj, "INSIDE", False), \
                        self.mock.patch.object(zj, "project_of", lambda p: ("proj", Path("/tmp"), worktree)), \
                        self.mock.patch.object(zj, "wait_for_client", lambda name: calls.append(("wait", name))), \
                        self.mock.patch.object(zj, "focus_tab", focus), \
                        self.mock.patch.object(zj, "pifi_client", pifi), \
                        self.mock.patch.object(zj.os, "chdir", lambda p: None), \
                        self.mock.patch.object(zj.subprocess, "call", attach):
                    with self.assertRaises(SystemExit):
                        zj.open_project(Path("/tmp"))
                expected = [("wait", "proj"), ("pifi", "proj")] + ([("focus", worktree)] if worktree else [])
                self.assertEqual(calls, expected + [("attach", "proj")])


if __name__ == "__main__":
    unittest.main()
