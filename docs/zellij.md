# Zellij (on trial against herdr)

[Zellij](https://zellij.dev) 0.46 is a multiplexer with a built-in attention inbox and its
own desktop terminal app. This setup makes it behave as much like the herdr setup
(`docs/herdr.md`) as Zellij allows without plugins of our own: tmux's prefix keys, agents
reporting their state, one place that lists what needs you. Macs only for now; herdr stays
installed and untouched, so the two can be compared side by side.

## Try it

- **In Ghostty**: open a new Ghostty window (not a herdr pane), `cd` into a repo, run `zj`.
  That attaches to the repo's session, creating it the first time. `zj dotfiles` does the
  same for `~/Projects/dotfiles` from anywhere. Detach with `Ctrl-b d`; `zj` again
  reattaches.
- **In Zellij.app** (Spotlight, Dock): a window opens on a new session; `Ctrl-b C` picks a
  project instead. `zellij terminal -c dotfiles` opens a project's session in an app window
  from a shell. In Ghostty, right-clicking the bar offers **Open in a Zellij terminal**.

Starting Zellij from inside a herdr pane works, but its panes then report
`TERM_PROGRAM=herdr`; keep the trial in Ghostty or Zellij.app.

## How herdr maps onto Zellij

| herdr | Zellij here |
|---|---|
| machine (Local, NUC) | only this Mac (see "Not set up") |
| a repo's spaces (main checkout + `.worktrees` children) | one **session** per repo, named after it |
| space | a **tab** in that session: the main checkout, each worktree, a scratch shell |
| tab inside a space | rarely needed: use another tab or a split |
| Agents panel, sidebar states | the **inbox** (`Ctrl-b i`), the marker in each pane's title, the tab bar's symbols and `◉ 2 need you · 1 running` |
| `next_agent` queue (blocked first) | `Ctrl-b Enter` / `Alt-j`: next pane that needs you, any session |
| toasts, herdr-native-notify | Zellij.app's menu bar badge and macOS notifications |
| Goto (`Ctrl-b s`), space picker (`w`) | session manager: sessions, their tabs and panes with live previews |
| `herdr-commands` palette (`Ctrl-b :`) | `zj commands`, same key |
| new worktree popup (`Ctrl-b G`) | `zj worktree`, same key: the worktree becomes a tab |
| `resume_agents_on_restore`, `pane_history` | session resurrection: layout, screen and agents (`--continue`) |
| herdr-file-viewer (`Ctrl-b t`) | yazi in a floating pane |
| sidebar tokens (`$cache`, `$bg`, `$pr`, ...) | nothing: see "What you lose" |

Tabs are named after the checkout the first shell in them `cd`s into (`dotfiles`,
`login-retry`), as tmux windows are here; a tab you rename keeps its name.

## Keys

Zellij starts **locked**: every key goes to the program in the pane, as in herdr.
`Ctrl-b` opens the **tmux** mode for one key, then it locks again (the compact bar at the
bottom shows which mode you are in). `Esc` cancels, `Ctrl-b Ctrl-b` sends a literal
`Ctrl-b`. The full map, with comments, is `~/.config/zellij/keybinds/tmux.kdl`; `Ctrl-b ?`
shows it in Zellij.

Without the prefix: `Alt-1..9` Nth tab, `Alt-j` next pane that needs you, `Alt-k` back to
the session you came from.

| After `Ctrl-b` | | Same as herdr? |
|---|---|---|
| `Enter`, `o` | next pane that needs you, any session | yes (next agent, toast target) |
| `i` | inbox | new |
| `s`, `w`, `f` | session manager | yes (Goto, space picker) |
| `C` | open a project (picker over sessions and `~/Projects`) | herdr `C` was new tab; this is its `c` |
| `a` | PiFi: open or start a session, in a new `pifi` tab (`pifi tui`'s picker) | new (below) |
| `G` | worktree for a branch, as a tab | yes |
| `Tab` / `(` `)` | last session / previous, next session | new (tmux `L`, `(`, `)`) |
| `$` | rename session | new (tmux) |
| `d` | detach | yes |
| `c` | new tab | herdr `c` made a space |
| `n` `p`, `Ctrl-n` `Ctrl-p`, `Ctrl-j` `Ctrl-k`, `1..9` | next, previous, Nth tab | these drove spaces |
| `,` `T` / `&` `X` / `<` `>` | rename / close / move tab | yes, plus tmux's swap-window |
| `!` | break the pane out into its own tab | new (herdr could not) |
| `"` / `%` | split left-right / top-bottom | yes |
| `h` `j` `k` `l`, arrows | focus pane | yes, but no pi-sidebar hop (below) |
| `H` `J` `K` `L` | move pane | yes |
| `Ctrl-o` `Ctrl-l` / `Shift-Tab` `Ctrl-h` / `;` | next / previous / last pane | yes |
| `z` / `Z` | zoom pane / zoom without bars | herdr `z` was undo |
| `x` | close pane | yes |
| `Space` | next layout (vertical, horizontal, stacked...) | new (tmux) |
| `F` / `E` | show floating panes / float or embed this pane | new |
| `r` | resize mode: `hjkl` grow, `HJKL` shrink, `Esc` | yes |
| `[` / `/` | copy mode / straight into a search | yes |
| `e` | scrollback in `$EDITOR` | yes |
| `u` | open URLs from this pane's scrollback | tmux-fzf-url |
| `t` | yazi, floating | herdr-file-viewer |
| `P` | rename pane | yes |
| `b` | hide or show the bars | herdr's sidebar toggle |
| `:` / `S` / `?` | palette / settings / key bindings | yes |

**Copy mode** (`Ctrl-b [`) is tmux's vi copy mode without keyboard selection: `j` `k`,
`Ctrl-d` `Ctrl-u`, `Ctrl-f` `Ctrl-b`, `g` `G`, `/` to search (`n` older match, `N`
newer), `[` `]` previous/next shell prompt, `q` out. Select with the mouse (copied on
release). `m` selects the command at the view with its output, `c` copies the last
command's output, `y` copies the selection.

**Mouse**: right-click a pane, tab or the bar for its menu (watch, mute, float, close...);
drag tabs to reorder; double-click a frame to zoom; `Ctrl`-drag inside a pane draws a
floating pane; `Alt`-scroll jumps between prompts. In Ghostty hold `Shift` to give the
mouse to Ghostty (`Shift-Cmd`-click opens a link); in Zellij.app `Cmd`-click opens links.

## Agents and the inbox

Nothing to install: pi, Claude Code, Codex and OpenCode report working, waiting (and why:
permission, question, sign-in), done and failed themselves with OSC 7501. The herdr hooks
stay inert outside herdr (`HERDR_*` are blanked in every Zellij pane). Zellij also counts
bells and desktop notifications as "needs you", and, through the prompt marks zsh now sends
in Zellij, a failed command, or one that ran over 10 s, in any shell.

- **Where it shows**: a marker in the pane's title line, a symbol on its tab, the
  `◉ … need you · … running` indicator in the bar (all sessions; click it for the inbox),
  and in Zellij.app the menu bar badge and notifications.
- **The inbox** (`Ctrl-b i`): every pane that needs or has something, in every session,
  with a live view. `Enter` goes there (switching session); `Alt-Enter` (or a click)
  types into the live view, so you can answer an agent without leaving; `c` marks seen,
  `m` mutes, `n` watches; `Tab` switches to the session list.
- **Done** means finished and not yet seen, as in herdr: looking at the pane clears it.
- **Watch** a pane (right-click, or the palette) to be told about every command it
  finishes, however short; **mute** a noisy pane, tab or session; **ignore output** to
  drop only the "new output" note.
- Agents can drive Zellij themselves (list panes and their state, read or type into
  another pane, open panes, wait, ask you through a popup) with the `zellij` skill, which
  self-gates on `$ZELLIJ` like the herdr skill on `HERDR_ENV`.

## PiFi

Every Pi runs through `pifi run` (the `pi` function, [agents.md](agents.md)), so PiFi
holds it and a pane only views it: closing the pane or the session leaves Pi running.
`zj` makes each session it opens or switches to a PiFi client (`pifi client daemon --kind
zellij --session <name> --ensure`) and, the first time, binds it to the project of the
same name (`pifi clients bind zellij:<name> --project <name> --if-unbound`), so a session
started for that project anywhere (the web app, the phone, the NUC) opens here as a tab.
`pifi clients bind` changes what a session mirrors. `Ctrl-b a` opens PiFi's picker in a
new tab: a session to open, or a new one. PiFi's views report their state to the inbox
like any agent and set their own resurrect command, `pifi tui <id>`. Without `pifi` on
PATH (every host but the desk Mac) `zj` skips all of this.

## Sessions survive

Sessions keep running when you detach or close the window, and are saved every minute:
after a reboot, a crash or a `kill-session`, `zj`, the session manager or `zellij attach
<name>` brings one back with its tabs, panes and last screen. Commands come back behind
**Press ENTER to run**, and agents come back as themselves: pi as `pi --continue` (with the
16 GB heap the `pi` function gives), Claude Code as `claude --continue`, Codex as `codex
resume --last`, OpenCode as `opencode --continue`, each in its own directory
(`~/.local/bin/zellij-resurrect`). That is "the latest session there", so two agents in one
directory both come back as the latest one. `zellij ls` lists sessions, exited ones too;
`zellij delete-session <name>` forgets one.

A server started in a Ghostty tab may die if you quit Ghostty itself, as herdr's does
(herdr#4920); close windows instead, or work in Zellij.app, which owns the sessions it
starts. Resurrection covers you either way.

## Zellij.app

Provisioning (`converge/zellij-app.sh`) keeps `~/Applications/Zellij.app` at Homebrew's
zellij release, installing it again after each `brew upgrade` (quit the running app from
its menu to pick it up; sessions keep running). The window copies Ghostty's: JetBrains Mono
14, the same padding, 0.88 opacity with blur, block cursor, both Option keys as Alt, and
Ghostty's colors (below). `Cmd-C`/`Cmd-V` copy and paste, `Cmd-Enter` (or F11) is
fullscreen, `Cmd`-click opens links.

The menu bar icon is the machine's inbox: its badge counts what needs you in every session,
a click opens the inbox and the session list, and its menu pauses notifications.
Notifications (needs you, failed, done; macOS asks permission the first time) come only from
the app, so keep it running while you work in Ghostty too, and check that it reports
sessions you have open there. Two manual steps: add Zellij.app to **System Settings > General
> Login Items**, and set its notification style to Persistent if you want herdr-native-notify's
behaviour. `zellij terminal --inbox` toggles the inbox panel, for a Raycast hotkey.

## Colors

The same palettes as Ghostty and herdr: Selenized light (`custom-light`) when the terminal
is light, Tomorrow Night (`custom-dark`) when it is dark. The Zellij themes are
passthrough, like vim's `ansi` scheme and ttt's: every bar, tab, frame and list color is an
ANSI index, so the terminal's palette decides it, with the roles both palettes keep (0 and
8 background shades, 7 dim text, 15 strong text; tmux's black-on-blue current tab, blue
focused frame, yellow while the prefix is active). Only the default foreground and
background are spelled out, since Zellij has no "terminal default" color. In Ghostty that is
all there is to it: Ghostty switches its palette. Zellij.app is its own terminal, so the two
themes also carry the palettes (`terminal_colors`), and the window paints whichever theme
the session is on.

Which of the two applies, Zellij learns from the terminal, and only Ghostty tells it:
Zellij.app does not report macOS's appearance (0.46.1 and Zellij's main), so **its sessions
stay dark** (Tomorrow Night). Until that is fixed upstream, `Ctrl-b :` > "Dark/light theme
(toggle)" switches the session you are in by hand. Upstream:

- [zellij#5911](https://github.com/zellij-org/zellij/issues/5911), this bug, was closed as
  fixed on 2026-11-16, but the link it gives is an unrelated titlebar issue (#5926) and the
  fix is not in a release.
- [zellij#5921](https://github.com/zellij-org/zellij/pull/5921), the fix (Zellij.app reports
  the appearance and follows changes), is an open pull request waiting for a macOS test.
- [zellij#5945](https://github.com/zellij-org/zellij/issues/5945), open: a session created
  in the background starts dark even in Ghostty when you switch into it (`zj`, `Ctrl-b C`),
  until Ghostty's appearance next changes. The same toggle fixes it.

## What you lose against herdr

- **The sidebar's per-agent extras**: cache-guard's `❄ 664k`/`⧗ 8m`, pi-herdr's `$bg`,
  `$pr`, `$drift`, marimo's running cell. Zellij has no place
  for them without a plugin of our own; the inbox shows state and the agent's own message.
- **agent-cycle's order** (cache-expiring agents early, `Ctrl-b Ctrl-Enter` skipping a
  repo): `Ctrl-b Enter` follows Zellij's own order.
- **pi-herdr's `herdr` tool** (message, read and spawn agents in panes, crew, inbox
  delivery; PiFi's session tools replace it) and pi-sidebar-nav's `Ctrl-b h`/`l` hop into pi-sidebar: use pi-sidebar's own
  key there. pi extensions that only signal herdr (`herdr:blocked` without a dialog) do not
  reach the inbox; built-in dialogs and questions do.
- **herdr-undo** (`Ctrl-b z` reopening a closed pane): closed is closed; resurrection only
  covers sessions.

## Not set up yet

- **The NUC**: Zellij is not installed there. The Zellij way is a web server on the NUC
  (`zellij web`, behind the homelab proxy) and `zellij attach https://…/<session>` or
  `zellij terminal https://…` from the Macs, which also gives the phone a PWA, the
  replacement for the herdr web UI. Plain `ssh nuc` + `zellij` would work too: Zellij
  detects a session nested in one of its panes and asks whether to zoom into it or hand it
  the keyboard (`nested_session_handling`), and the inner session's attention reaches the
  outer inbox.
- **Exact agent resume**: `zellij action set-resurrect-command` from a Claude Code
  SessionStart hook (or a pi extension) would bring back the exact session instead of the
  latest one in the directory.

## Where it lives (for changes)

| What | Source (`home/`) | Notes |
|---|---|---|
| Settings | `dot_config/zellij/config.managed.kdl` | merged into `~/.config/zellij/config.kdl` by `modify_config.kdl` (`lib/zellij_config.py`): every top-level setting there wins, blocks whole; anything else the settings screen saves is kept, below a marker. Saving a managed setting from the settings screen works until the next apply. |
| Keys | `dot_config/zellij/keybinds/tmux.kdl` | a keybinding preset; reloaded live |
| Themes | `dot_config/zellij/themes/custom.kdl` | generated from Ghostty's palettes: `python3 home/lib/zellij_config.py themes` |
| Helpers | `dot_local/bin/executable_zj`, `executable_zellij-resurrect` | `zj --help`; `zj`'s `pifi_client` starts PiFi's client for each session it opens or switches to, and `zellij-resurrect` keeps a PiFi view's `pifi tui <id>` |
| PiFi | `Ctrl-b a` in `keybinds/tmux.kdl`; `dot_local/bin/executable_pifi` (the CLI, desk Mac) | the Zellij module itself is in PiFi's repository, `modules/zellij` |
| zsh | `dot_zsh/prompt.zsh` (OSC 133 marks), `dot_zsh/directory_tracking.zsh` (tab names), `dot_zshenv.tmpl` (images and links in Zellij.app) | only active in Zellij |
| Agent skill | `dot_agents/skills/zellij/SKILL.md` | |
| Zellij.app | `.chezmoitemplates/converge/zellij-app.sh` | reruns when zellij's version changes |

Zellij reloads config, keys and themes when the files change; layouts and plugin aliases
need a new session. Tests: `bin/test test_zellij_config test_zsh_config`.
