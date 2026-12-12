#!/usr/bin/env python3
"""Zellij's config.kdl, merged from the managed half (docs/zellij.md).

    merge(live, managed) -> the file to write

Zellij rewrites config.kdl from its settings screen (only the parts it changes, comments
kept), so the file is not a plain chezmoi target. The merge works on top-level KDL nodes:
every node in the managed half (config.managed.kdl) is the repo's and replaces the live
one of the same name, whole blocks included. Live nodes the managed half does not have
(settings the settings screen saved, lines added by hand) are kept, with the comment
lines directly above them, after the managed text and a marker comment. Comments that
belong to no kept node, including the long commented-out reference Zellij's first run
writes, are dropped. The result is idempotent: merging it again changes nothing.

    python3 zellij_config.py themes   writes dot_config/zellij/themes/custom.kdl
                                      from Ghostty's custom-dark and custom-light
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

KEPT = "// Saved outside chezmoi source (Zellij's settings screen, or by hand); kept on apply:"


def _scan(text: str):
    """Yield (line, depth_after, starts_at_top) for each line, tracking KDL braces outside
    strings and comments. Raw strings (r#"..."#) are rare in Zellij configs and treated
    as plain strings, which is enough as long as they hold no unbalanced quote."""
    depth = 0
    block_comment = 0
    for line in text.split("\n"):
        start_depth, start_comment = depth, block_comment
        i, in_string = 0, False
        while i < len(line):
            ch, nxt = line[i], line[i + 1 : i + 2]
            if block_comment:
                if ch == "*" and nxt == "/":
                    block_comment -= 1
                    i += 2
                    continue
                if ch == "/" and nxt == "*":
                    block_comment += 1
                    i += 2
                    continue
            elif in_string:
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    in_string = False
            elif ch == '"':
                in_string = True
            elif ch == "/" and nxt == "/":
                break
            elif ch == "/" and nxt == "*":
                block_comment += 1
                i += 2
                continue
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth = max(depth - 1, 0)
            i += 1
        yield line, depth, start_depth == 0 and start_comment == 0


def nodes(text: str):
    """Split KDL text into top-level items: ("node", name, lines) and ("other", None, lines)
    for comments and blank lines. A node runs from its first line until the brace depth is
    back to zero; the comment lines directly above it are attached to it."""
    items: list[tuple[str, str | None, list[str]]] = []
    current: list[str] | None = None
    name = None
    pending: list[str] = []  # comment lines that may belong to the next node
    for line, depth, at_top in _scan(text):
        if current is not None:
            current.append(line)
            if depth == 0:
                items.append(("node", name, current))
                current = None
            continue
        stripped = line.strip()
        if not at_top:
            # Inside a block comment that opened on an earlier line.
            pending.append(line)
            continue
        if not stripped:
            items.append(("other", None, pending + [line]))
            pending = []
            continue
        if stripped.startswith("//") or stripped.startswith("/*"):
            pending.append(line)
            continue
        token = re.match(r'(/-\s*)?("(?:[^"\\]|\\.)*"|[^\s{;=]+)', stripped)
        name = (token.group(1) or "").replace(" ", "") + token.group(2) if token else stripped
        current = pending + [line]
        pending = []
        if depth == 0:
            items.append(("node", name, current))
            current = None
    if current is not None:  # unbalanced braces: keep the rest as it is
        items.append(("node", name, current))
    if pending:
        items.append(("other", None, pending))
    return items


def merge(live: str, managed: str) -> str:
    managed_names = {name for kind, name, _ in nodes(managed) if kind == "node"}
    kept = [lines for kind, name, lines in nodes(live) if kind == "node" and name not in managed_names]
    kept = [[l for l in lines if l.strip() != KEPT] for lines in kept]
    out = managed.rstrip("\n") + "\n"
    if kept:
        out += "\n" + KEPT + "\n"
        for lines in kept:
            out += "\n".join(lines).rstrip("\n") + "\n"
    return out


def run_modify(source: Path) -> None:
    managed = (source / "dot_config/zellij/config.managed.kdl").read_text()
    sys.stdout.write(merge(sys.stdin.read(), managed))


# Ghostty palette -> Zellij themes, passthrough: every UI color is an ANSI index (0-15), so
# the terminal's own palette decides it, as vim's ansi.vim and ttt's ansi.json do. The roles
# are the ones both Ghostty palettes keep: 0 and 8 background shades (8 also borders), 7 dim
# text, 15 strong text, the rest accents. Only the default foreground and background ("fg",
# "bg") are spelled out, because Zellij has no "terminal default" color and the Zellij
# terminal paints its window with them; they and terminal_colors (the palette itself, which
# only the Zellij terminal reads) are all that differs between the dark and light theme.
# tmux's colors where it had them: the current tab is black on blue, the focused pane's frame
# blue, and yellow while a mode (the Ctrl-b prefix) is active.
ROLES = [
    # component, base, background, emphasis 0-3
    ("text_unselected", "fg", "bg", 9, 6, 2, 5),
    ("text_selected", 15, 8, 9, 6, 2, 5),
    ("ribbon_unselected", 15, 8, 9, 15, 4, 5),
    ("ribbon_hover", 15, 0, 9, 15, 4, 1),
    ("ribbon_selected", 0, 4, 1, 0, 0, 1),
    ("table_title", 2, "bg", 9, 6, 2, 5),
    ("table_cell_unselected", "fg", "bg", 9, 6, 2, 5),
    ("table_cell_selected", 15, 8, 9, 6, 2, 5),
    ("list_unselected", "fg", "bg", 9, 6, 2, 5),
    ("list_selected", 15, 8, 9, 6, 2, 5),
    ("frame_unselected", 8, "bg", 9, 6, 5, 0),
    ("frame_selected", 4, "bg", 9, 6, 5, 0),
    ("frame_highlight", 3, "bg", 5, 9, 3, 3),
    ("exit_code_success", 2, "bg", 6, 0, 5, 4),
    ("exit_code_error", 1, "bg", 3, 0, 0, 0),
]
PLAYERS = (5, 4, 6, 3, 2, 1, 13, 12, 14, 11)
ANSI = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
THEMES_HEADER = """\
// Zellij themes for Ghostty's custom-dark (Tomorrow Night) and custom-light (Selenized
// light) -- managed in dotfiles (chezmoi source: home/dot_config/zellij/themes/custom.kdl).
// config.kdl switches between them with the appearance (theme_dark/theme_light).
//
// Generated: after changing a Ghostty palette, run `python3 home/lib/zellij_config.py
// themes` from the checkout root (lib/test_zellij_config.py fails until you do).
//
// Passthrough: every UI color is an ANSI index, so the terminal's palette decides it (in
// Ghostty, Ghostty's; in Zellij.app, terminal_colors below). Only the default foreground and
// background are spelled out: Zellij has no "terminal default" color, and Zellij.app paints
// its window with them. The roles and their reasons are in home/lib/zellij_config.py.
"""


def ghostty_palette(path: Path) -> tuple[dict[int, str], dict[str, str]]:
    palette, named = {}, {}
    for line in path.read_text().splitlines():
        if m := re.match(r"\s*palette\s*=\s*(\d+)\s*=\s*(#[0-9a-fA-F]{6})", line):
            palette[int(m.group(1))] = m.group(2).lower()
        elif m := re.match(r"\s*(background|foreground)\s*=\s*(#[0-9a-fA-F]{6})", line):
            named[m.group(1)] = m.group(2).lower()
    return palette, named


def themes(source: Path) -> str:
    out = [THEMES_HEADER + "themes {"]
    for name in ("custom-dark", "custom-light"):
        palette, named = ghostty_palette(source / "dot_config/ghostty/themes" / name)

        def color(role):
            if role in ("bg", "fg"):
                return '"%s"' % named["background" if role == "bg" else "foreground"]
            return str(role)

        def rgb(index):  # terminal_colors cannot be indices: they define them
            return '"%s"' % palette[index]

        out.append(f"    {name} {{")
        for component, base, background, *emphasis in ROLES:
            out.append(f"        {component} {{")
            out.append(f"            base {color(base)}")
            out.append(f"            background {color(background)}")
            out += [f"            emphasis_{i} {color(e)}" for i, e in enumerate(emphasis)]
            out.append("        }")
        out.append("        multiplayer_user_colors {")
        out += [f"            player_{i} {color(p)}" for i, p in enumerate(PLAYERS, 1)]
        out.append("        }")
        out.append("        terminal_colors {")
        out += [f"            {n} {rgb(i)}" for i, n in enumerate(ANSI)]
        out += [f"            bright_{n} {rgb(i + 8)}" for i, n in enumerate(ANSI)]
        out.append("        }")
        out.append("    }")
    out.append("}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    here = Path(os.environ.get("CHEZMOI_SOURCE_DIR") or Path(__file__).resolve().parents[1])
    if sys.argv[1:] == ["themes"]:
        (here / "dot_config/zellij/themes/custom.kdl").write_text(themes(here))
    else:
        run_modify(here)
