# Rex

Rex runs alongside Herdr; this setup does not migrate or retire Herdr or other tools.
The NUC runs a personal user service as `spencer`, listening only on the private Unix
socket `/run/user/1000/rex/server.sock`. Each Mac connects through its own launchd-supervised
SSH tunnel (`~/.local/bin/rex-nuc-tunnel`: `ssh -NT -L <local socket>:<NUC socket> nuc`,
which as a tunnel gets only that forward: docs/agents.md "SSH to the NUC") over the existing
WireGuard network. There is no new network listener.
WireGuard, the existing SSH key and a trusted NUC host key are prerequisites. If the network
is down, launchd retries; the NUC sessions continue independently.

Local Mac sessions run on that Mac; NUC sessions run on the NUC. Sessions and their
processes stay on their originating host, not replicated between machines.

## Mac setup and connection

Install the Rex beta app manually from the vendor on each Mac. No public Homebrew Rex app
cask was found; the app and its native updater own the Mac server and CLI. Do not put beta
invitation links or credentials in Git. The managed PATH points to the app-owned CLI.

The managed CLI host is `nuc`. Once the tunnel and NUC service are available, test with:

```sh
rex -S nuc whoami --json
rex -S nuc ls --json
```

Check the returned server identity and location. For the GUI, use **Add Remote Host…**
once on each Mac and enter the absolute local socket path
`/Users/<your-user>/.local/state/rex/ssh/nuc.sock` (substitute your actual home directory).
CLI and GUI host synchronization is described differently in Rex's documentation, so do
not rely on the CLI declaration registering the GUI host. Verify a new remote session
with `hostname` and `whoami`.

For troubleshooting, check `launchctl print "gui/$(id -u)/com.spencerboucher.rex-nuc-tunnel"`
and `~/Library/Logs/rex-nuc-tunnel.log` on the Mac; on the NUC, check
`systemctl --user status rex.service` and `journalctl --user -u rex.service`. The NUC user
needs linger enabled (`loginctl enable-linger spencer`) for the service to survive logout.

## Appearance

Rex is set up to look like Ghostty (`home/dot_config/ghostty/config` and its
`themes/custom-{light,dark}`, which stay the only palette sources). Rex is configured for
theme-tinted Glass, with glass enabled for terminal panes. Check **Settings → Interface →
Appearance** for Glass, Tint with theme and Use glass for panes. This native material is
not a numeric copy of Ghostty's `background-opacity = 0.86` and `background-blur = 18`; Rex
1.0.1 offers no regular-window transparency or blur action, so compare on the same backdrop.

### Themes

The two Ghostty palettes are imported once per Mac with Rex's native Ghostty import
([Mac actions](https://www.superlogical.com/rex/docs/reference/mac-actions)), keeping the
system light/dark switch:

```sh
rd() { rex --autostart=false -C mac-pro do "$@"; }   # the app's label from `rex client ls`
rd client.theme.import path="$HOME/.config/ghostty/themes/custom-light"
rd client.theme.import path="$HOME/.config/ghostty/themes/custom-dark"
rd client.setting.interface.appearance.scheme value=auto
```

Import each file once (a repeat import can duplicate the entry), then check **Settings →
Themes** that the light and dark slots select the imported entries. An import is a
snapshot: after editing a Ghostty palette, import it again and reselect it. Generated
theme IDs are local to a Mac and are never put in Git.

`Workspace.lightThemeID` and `Workspace.darkThemeID` in `home/.chezmoidata/rex.json` are
seed-only: the helper writes them only when the live value is missing, blank or not a
string, so a selected import survives every apply. The built-in IDs there are the
fallback for a fresh Mac before the import.

## Typography and color

Rex uses JetBrains Mono at 14 pt, Regular, with native bold and italic, ligatures and font
smoothing ([Mac settings](https://www.superlogical.com/rex/docs/reference/mac-settings)).
Ghostty's `font-thicken = true` makes strokes heavier and has no exact Rex equivalent
([Ghostty config](https://ghostty.org/docs/config/reference)); if Regular looks visibly
thinner side by side, try a heavier **Font style** locally and keep it only when closer
without clipping. Managed color flags keep program colors as Ghostty does: Improve text
contrast, Force theme palette for text and Display P3 are off (Ghostty uses sRGB and a
`minimum-contrast` of only 1.1), and both themes use xterm's standard 16–255 palette.

Settings that are set once per Mac (not managed, so a local tweak survives):

```sh
for s in terminal.colors.bold_bright=off terminal.advanced_fonts.bold_italic=both \
  interface.pane_padding.horizontal=8 interface.pane_padding.vertical=4 \
  terminal.cursor.style=block terminal.cursor.blink=off terminal.cursor.force=false; do
  rd client.setting."${s%%=*}" value="${s#*=}"
done
rd client.setting.terminal.typography.line_height reset=true
rd client.font.reset
```

Check character spacing is at its default in **Settings → Terminal → Typography**, and
that inactive pane content is close to Ghostty's `unfocused-split-opacity = 0.85`.
Per-pane zoom changes the apparent size; compare fresh, unzoomed panes. A quick test in
both apps:

```sh
for i in {0..15}; do printf '\033[38;5;%sm%3s Aa0OIl1 \033[0m' "$i" "$i"; done
printf '\n\033[1mBold\033[0m \033[3mItalic\033[0m != -> => ┌─┐\n'
```

Expected source colors (background, text): light `#fbf3db`, `#53676d`; dark `#1d1f21`, `#c5c8c6`
(compare against the theme files, not translucent screenshot pixels). To roll back,
reselect the previous themes and settings in Rex and revert the managed commit.

## Notifications

Pi 1.5 reports working, blocked, done and error states to Rex using OSC 7501.
The managed program-activity policy is:

| State | Tab indicator | macOS notification | Dock badge | Sound |
| --- | --- | --- | --- | --- |
| Working | Yes | No | No | No |
| Blocked | Yes | Yes | Yes | Yes |
| Error | Yes | Yes | Yes | Yes |
| Done | Yes | Yes | Yes | No |

Sound selections remain Rex's defaults or local choices. In Rex, inspect **Settings →
Notifications → Program Activity**. Rex documents system notifications as firing while
Rex is in the background; clicking one opens the program's tab. In macOS **System
Settings → Notifications → Rex Beta**, allow notifications, badges and sounds and choose
an alert style. These permissions are machine-local and may require consent; check Focus
if notifications are suppressed.

The readable matrix in `home/.chezmoidata/rex.json` becomes JSON-encoded Data in Rex's
native preferences. The helper preserves existing sound selections, unknown fields and
statuses, and unrelated preferences; it refuses malformed activity data rather than
replacing it. A successful managed-preferences check proves persisted settings, not that
the running app has refreshed or delivered a notification.

After landing, verify the settings panel and notification permissions. Test a background
local Pi question and completed turn, observing indicators, notifications, sounds and
click-to-tab behavior; then repeat with a NUC Pi session. Also test a NUC event while
viewing the local host. Whether Rex monitors an unselected host and routes notification
clicks across hosts is not yet verified; record those outcomes separately from storage
convergence.

Rex provisioning is four scripts: `65-rex-server` reloads systemd only when `NeedDaemonReload` says so (a live server is never restarted), `66-rex-tunnel` reloads the LaunchAgent only when its definition changes, `67-rex-config` validates and reloads Lua whenever `init.lua` changes, and `68-rex-preferences` applies the allowlisted preferences.

## Keybindings

Press `Ctrl+B`, release it, then press the listed key. Uppercase letters mean Shift.
Herdr spaces correspond to Rex sessions; tabs and panes remain tabs and panes.

| Key after prefix | Action |
| --- | --- |
| `c` / `,` / `&` | New project session (below) / rename / close session |
| `s` or `f` / `w` | Go to Anything / session switcher |
| `n` / `p` | Next / previous session |
| `j` or `Ctrl+J` / `k` or `Ctrl+K` | Next / previous sidebar tab |
| `Enter` / `Ctrl+Enter` | Priority program cycle / next attention needed |
| `:` / `S` / `R` / `b` | Command palette / settings / reload config / sidebar |
| `C` / `T` / `X` | New / rename / close tab |
| `Ctrl+N`, Shift+Right, Alt+L / `Ctrl+P`, Shift+Left, Alt+H | Next / previous tab |
| `"` / `%` | Split right / down |
| `h/l` | Focus pane left / right |
| `H/J/K/L` | Move pane left / down / up / right |
| `Ctrl+O` or `Ctrl+L` / `Ctrl+H` or Shift+Tab | Next / previous pane |
| `P` / `x` | Rename / close pane |
| `Ctrl+B` | Send a literal Ctrl+B to the terminal |

Sidebar tab navigation uses Rex's native next/previous tab actions. On the tested Mac,
these followed displayed rows in normal view and Activity grouped by session and by
priority, including local group boundaries and a normal-view Mac-to-NUC boundary.
Filtered and collapsed rows and dynamic re-sorting were not tested.

`Ctrl+B, Enter` visits unacknowledged blocked programs first, then unacknowledged
errors and completions, then other status-reporting programs in least-recently sampled
order. `Ctrl+B, Ctrl+Enter` visits only those unacknowledged attention states; it does
nothing when none remain. Both exclude the current pane and only include programs
reporting activity through OSC 7501.

Visit tracking is sampled when either shortcut runs: the current pane's attention
reports are acknowledged, but manual visits between shortcut presses can be missed.
A new status report re-arms attention, including a repeated report of the same state.
History is held in memory and resets when Rex reloads its configuration or restarts.
Local and NUC panes participate; empty shells without program status are excluded.

Each shortcut uses a short-lived Rex CLI bridge for inventory and pane focus, with
bounded connection and execution timeouts. The bridge selects the app through the
destination server so a remote session is never looked up on the local server.
Enable **Settings → Rex Server → Remote Control** in Rex; this permission stays
machine-local. Cross-host jumps require exactly one connected app with the same
device label, platform and app name as the originating app. Missing or ambiguous
matches fail rather than choosing another device.

App selection waits at most one second for a reply and is never automatically
retried. A failed or timed-out selection can leave the destination pane's server
focus changed, and a timed-out request may still complete later.

`Cmd+Enter` toggles fullscreen without a prefix. Pane movement is Rex's directional
move, which is not necessarily identical to Herdr's swap behavior.

`Ctrl+B, Ctrl+R` enters **navigation repeat mode**. No further prefix is needed:

| Key in repeat mode | Action |
| --- | --- |
| `n` / `p` | Next / previous session |
| `j` or `Ctrl+J` / `k` or `Ctrl+K` | Next / previous sidebar tab |
| `Ctrl+N`, Shift+Right, Alt+L / `Ctrl+P`, Shift+Left, Alt+H | Next / previous tab |
| `Ctrl+O` or `Ctrl+L` / `Ctrl+H` or Shift+Tab | Next / previous pane |
| `h/l` | Focus pane left / right |

`Ctrl+B, r` enters **resize mode**:

| Key in resize mode | Action |
| --- | --- |
| Arrow keys or `h/j/k/l` | Resize left / down / up / right by one cell |
| `Ctrl+H/J/K/L` | Resize left / down / up / right by five cells |

Both modes are exclusive: unrelated keys are suppressed instead of typed into the
terminal. Press Enter or Escape to exit. Navigation repeat keeps Ctrl+H/L pane
cycling and uses both J/K variants for sidebar tab navigation; Ctrl+H/J/K/L resize
only in resize mode. Modes persist explicitly until exited, unlike tmux's 700 ms repeat window.

Herdr-specific notification jump, worktree creation, file viewer, undo, copy mode,
last-pane, detach, help and numbered session selection remain
unmapped rather than being assigned unrelated actions. Remote sessions need the
same managed Rex config on the server where they run.

## Project sessions

`Ctrl+B` then `c` runs **New Project Session**, a custom action in `init.lua`
([custom actions](https://www.superlogical.com/rex/docs/customize/actions),
[custom UI](https://www.superlogical.com/rex/docs/customize/custom-ui),
[Lua API](https://www.superlogical.com/rex/docs/reference/lua)). It lists `~/Projects` in the
command palette, plus **Other directory…** for a typed absolute or `~/` path, and creates the
session in one `session.create` call with its label already set and a shell in that
directory, then selects it. The label is the Git checkout's root folder name (a worktree's
own folder, such as `.worktrees/<branch>`'s branch slug), or the folder's own name outside
Git; the shell still starts in the folder picked. A label that is taken gets ` (2)`, ` (3)`
and so on, so `c` always makes a new session; `w` switches to an existing one.

Nothing renames a session afterwards: changing directory leaves the label alone, and a name
given with `Ctrl+B` then `,` stays. **Let agents name sessions** is off
(`rex.agents.names-sessions` in `home/.chezmoidata/rex.json`) so a Pi task title does not
replace the project name; tab titles still follow the program.

The list and the Git lookup run on the focused session's host (`rex.exec.session`), so from
a NUC session the picker shows the NUC's `~/Projects` and creates the session there. Where
that call is unavailable, the action only serves sessions on the Mac's own server and says
so otherwise. Rex's stock **New Session** (sidebar `+`, the palette) has no label hook and
still picks a name such as `quiet-meadow`; rename those with `,`. PiFi identifies a Rex
session by its label (`rex:<label>`, below), so a project-named session keeps a readable
client name.

## PiFi

On the desk Mac `pi` runs through `pifi run` ([agents.md](agents.md)), so a Pi in a Rex tab
is a PiFi view of a held session. Views report their status in-band (OSC 7501: working,
needs you, idle on the tab) and their resume command (OSC 7577), so Rex brings a tab back
attached to the same session after a restart; nothing here needs a hook or Lua binding.
The first view in a Rex session (`pi` or `pifi tui`) starts PiFi's client daemon for it,
named after the session's label (`rex:<label>`); `pifi clients bind rex:<label> --project
<name>` makes it mirror a project as tabs. The module is PiFi's `modules/rex`.

## Ownership and upgrades

Chezmoi owns the shared Lua bindings, the Mac CLI host declaration, the SSH tunnel and
launchd definition, the NUC service and pinned Linux binary. `home/.chezmoidata/rex.json`
contains the connection settings and the explicit Mac preference allowlist; the helper
writes only those typed keys, preserving other preferences, and only seeds the theme IDs
(see Themes): imported custom themes and their selection stay local. Preference changes take effect
on Rex's normal refresh or next launch. Identities, GUI host records, sessions, credentials
and app runtime state stay local and must not be captured in Git.

Apply does not restart a running Rex server or the Mac app. Changed Lua is validated and
reloaded locally when a server is already running; a changed tunnel definition reloads only
the tunnel job. A new NUC binary or service definition can therefore be installed while
the old server continues running: check the installed binary with `rex version` and the
running server separately with `rex --autostart=false server status --json`. At an
explicitly chosen safe time, after accounting for active sessions, restart the user service
with `systemctl --user restart rex.service` on the NUC and verify its status and version.
See [linux-packages.md](linux-packages.md) for pinning.

If a personal server was started outside systemd, apply refuses to take it over while
its socket exists. At a safe stopping point, stop that server with `rex server stop`,
then start `systemctl --user start rex.service`. Stopping a server ends its running
processes; a saved layout is not process migration. Do not remove a socket while its
server is running.

If Rex is retired later, remove its managed files and add idempotent cleanup for the user
service, tunnel job, installed binary and managed preferences as appropriate. Review local
sessions and app state separately; never delete them blindly.
