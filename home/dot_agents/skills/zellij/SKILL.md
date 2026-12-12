---
name: zellij
description: "Control Zellij, the terminal multiplexer this agent may be running in: list panes and their attention state, read another pane's screen, open panes or tabs, type into a pane, wait for a command, ask the user through a popup. Use only when the user mentions Zellij or asks to inspect or drive panes, tabs, sessions or another agent in Zellij. Do not use merely because work could run in a background terminal. Requires ZELLIJ to be set."
---

# Zellij

Zellij organizes terminals into sessions, tabs and panes, and tracks what each pane needs (working, done, failed, needs you) in its inbox. Everything is driven through the `zellij` CLI; there is no socket API to call.

Before issuing any command, check that this agent runs inside a Zellij pane:

```bash
test -n "${ZELLIJ:-}" && echo "$ZELLIJ_SESSION_NAME $ZELLIJ_PANE_ID"
```

If `ZELLIJ` is unset, say you are not running inside Zellij and stop. Do not drive a Zellij session from outside it unless the user names the session (then add `--session <name>` before the subcommand).

Here, a session is one project (a repo; its worktrees are tabs named after their directories), as `~/Projects/dotfiles/docs/zellij.md` describes. Stay in your own session unless the user asks otherwise.

## Learn the CLI

The installed binary is the authority: `zellij action --help`, then `zellij action <name> --help`. Never run bare `zellij` (it starts or attaches a session).

## Look before you act

```bash
zellij action list-tabs --json                 # tab_id, position, name, active
zellij action list-panes --json                # one object per pane, plugins included
zellij action current-tab-info --json
```

In `list-panes --json`, terminal panes have `"is_plugin": false`; the pane id for flags is `terminal_<id>`. Useful fields: `title`, `tab_id`, `tab_name`, `pane_cwd`, `pane_command`, `exited`, `exit_status`, and `attention.status` (`Idle`, `Working`, `Done`, `Failed`, `NeedsYou`, `Quiet`, `NewOutput`) with `attention.detail` (blocked kind, exit code, command text). Agents (pi, Claude Code, Codex, OpenCode) report their own state, so `attention` tells whether another agent is working or waiting.

Read another pane without disturbing it:

```bash
zellij action dump-screen --pane-id terminal_3            # viewport
zellij action dump-screen --pane-id terminal_3 --full     # with scrollback
```

## Act

Prefer flags that leave the user's focus alone (`--no-focus`, `--near-current-pane`); creation commands print the new id.

```bash
id=$(zellij action new-pane --no-focus --near-current-pane --name tests -- npm test)  # a command pane
zellij action new-tab --no-focus --name scratch --cwd "$PWD"
zellij action rename-pane --pane-id "terminal_$ZELLIJ_PANE_ID" "reviewer"
```

To type into a pane (a shell, or another agent's prompt), paste then press Enter as two steps, and only into a pane whose `attention.status` shows it is waiting for input:

```bash
zellij action paste --pane-id terminal_3 "make check" && zellij action send-keys --pane-id terminal_3 Enter
```

Never type into a pane the user is working in, close panes or tabs you did not open, or kill sessions, unless the user asked.

## Wait

```bash
zellij action new-pane --block-until-exit --name build -- make build   # returns when the command exits
zellij events --pane-id terminal_3 --type pane_exited --no-initial-state | head -1
zellij subscribe --pane-id terminal_3 --format json                     # live viewport, NDJSON
```

## Ask the user or tell them

`zellij prompt` shows a popup over this pane and prints the answer (exit 1: cancelled, 124: timed out):

```bash
zellij prompt confirm "Force push feat/x?" && git push --force-with-lease
choice=$(printf 'a\nb\n' | zellij prompt choose --title "Which?")
zellij prompt notify "Benchmarks finished" --timeout 10s
```

Your own working/done/needs-you state already reaches the inbox through your harness (OSC 7501); do not emit it by hand.
