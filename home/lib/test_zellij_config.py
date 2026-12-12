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


@unittest.skipUnless(shutil.which("zsh"), "zsh is required")
class Appearance(unittest.TestCase):
    """zellij-appearance's one-shot run, with zellij and defaults mocked."""

    def run_once(self, style):
        with tempfile.TemporaryDirectory() as tmp:
            bindir, log = Path(tmp), Path(tmp) / "zellij.log"
            (bindir / "defaults").write_text(f"#!/bin/sh\n[ -n '{style}' ] && echo {style} || exit 1\n")
            (bindir / "zellij").write_text(
                '#!/bin/sh\ncase "$1" in\n'
                'list-sessions) printf "%s\\n" "dotfiles [Created 1h ago] (current)"'
                ' "homelab [Created 2h ago] (EXITED - attach to resurrect)" "pi-plugins [Created 3m ago]" ;;\n'
                f'*) echo "$*" >> {log} ;;\nesac\n')
            for tool in ("defaults", "zellij"):
                (bindir / tool).chmod(0o755)
            env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", TMPDIR=tmp)
            subprocess.run([str(ROOT / "dot_local/bin/executable_zellij-appearance")], env=env, check=True, timeout=30)
            return log.read_text().splitlines()

    def test_running_sessions_follow_the_appearance(self):
        self.assertEqual(self.run_once("Dark"), ["--session dotfiles action set-dark-theme",
                                                 "--session pi-plugins action set-dark-theme"])
        self.assertEqual(self.run_once(""), ["--session dotfiles action set-light-theme",
                                             "--session pi-plugins action set-light-theme"])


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


if __name__ == "__main__":
    unittest.main()
