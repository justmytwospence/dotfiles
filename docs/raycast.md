# Raycast

Raycast is the graphical command palette over the terminal and agent setup: it finds and
opens things (repos, sessions, services, vaults, mail codes) and runs the safe, routine
actions, while real work stays in herdr, Ghostty and Pi. Both Macs; nothing on the NUC.

## What owns what

Raycast 2 keeps installed extensions, their preferences (including secrets and OAuth
tokens), aliases, hotkeys and quicklinks in its own encrypted database. It offers no
declarative config file, no CLI and no deeplink that sets preferences, aliases or hotkeys;
its only bulk path is the interactive, passphrase-encrypted `.rayconfig` export/import, and
Cloud Sync needs Pro. So this repo does not try to write Raycast's state. Instead:

| Piece | Owner | How it reaches a Mac |
|---|---|---|
| Custom extensions (chezmoi, Shipshape, PiFi) | Each in the repository it belongs to: `raycast/chezmoi` here, `raycast/` in `justmytwospence/shipshape` and `justmytwospence/pifi`; listed in `customExtensions` in `home/.chezmoidata/raycast.json` (Shipshape and PiFi pinned by commit, chezmoi built from this repo's committed tree) | Provisioning (`run_onchange_after_69-raycast-extensions`) exports each pinned revision with `git archive` into `~/.cache/raycast-extensions/build/<name>` (Shipshape and PiFi through a partial clone in `~/.cache/raycast-extensions/repos/<name>`), runs `npm ci` and Raycast's own `ray develop` import, then stops it (Raycast keeps the extension). Stamps: `~/.local/state/raycast-extensions/<name>` |
| Store extension inventory | `storeExtensions` in `raycast.json` (reviewed list, per host) | Installed by hand from Raycast's install page: `raycast-setup install` opens the next missing one |
| Non-secret preferences, aliases | `raycast.json` (the intended values) | Set by hand in Raycast Settings; `raycast-setup checklist` prints them |
| Credentials, OAuth sessions | Raycast's encrypted database, per Mac | Never in this repo; signed in per Mac |
| Script Commands | `home/raycast-scripts` (deployed to `~/raycast-scripts`, per-host via `.chezmoiignore`) | `chezmoi apply`; Raycast reads the directory once it is registered |
| Quicklinks | `quicklinks` in `raycast.json`, rendered to `~/.config/raycast-setup/quicklinks.json` | `raycast-setup quicklinks` opens Import Quicklinks; identical entries are skipped, so re-importing is safe |
| Chezmoi extension's repo commands | `home/dot_config/raycast-chezmoi/commands.json` | `chezmoi apply` |
| Hotkeys | none on purpose | Only Raycast's own launcher hotkey |

Rejected: reading or writing Raycast's databases (encrypted, undocumented), generating
`.rayconfig` files (reverse-engineered format, would carry secrets), and committing a
`.rayconfig` export (passphrase-encrypted but holds tokens). Raycast's weekly automatic
backup (Restore Automatic Backup) is the per-Mac safety net.

## Setting up a Mac

After `chezmoi apply` (which imports the custom extensions):

1. Raycast Settings > Extensions > Script Commands > Add Script Directory: `~/raycast-scripts`
   (once per Mac; Raycast stores the registration in its database).
2. `raycast-setup` (or the Raycast Setup Status script command) lists what is missing.
   `raycast-setup install` opens the install page of the next missing store extension.
3. `raycast-setup quicklinks`, then choose the path it copied.
4. `raycast-setup checklist`: aliases, preferences and sign-ins, only for what is installed.
5. Sign in to Shipshape (Shipshape: Sign In, an Authelia device code) and, only if
   `~/.config/pifi/client.json` is missing, PiFi (PiFi: Sign In).

`raycast-setup` exits 1 while something is missing. It never writes Raycast's files.

## Custom extensions

Each extension lives with what it drives, as a standalone npm project in the layout of the
Raycast Store (own `package.json`, lockfile, ESLint and Prettier):

| Extension | Source | Pin |
|---|---|---|
| Chezmoi | `raycast/chezmoi` in this repo | none: built from the deploy checkout's committed tree, so landing a change to it rebuilds it |
| Shipshape | `~/Projects/shipshape/raycast` | `ref` (a commit on `main`) |
| PiFi | `~/Projects/pifi/raycast` | `ref` (a commit on `dev`; a later rewrite of `dev` still fetches it by hash) |

Develop in the extension's directory with `npm ci && npm run dev` (Raycast then runs that
build until the next rebuild); check with `npm test`, `npm run lint` and
`npx ray build -e dist -I` (Shipshape's and PiFi's CI run the same, PiFi's also `npm run
contract` against its protocol). For Shipshape and PiFi, push, then bump `ref` in
`raycast.json` and land; for chezmoi, landing is enough. A worktree never imports anything.

- **Chezmoi**: overview, status with scoped diffs, managed targets, verify, doctor, guarded
  apply/update, and repo commands from `~/.config/raycast-chezmoi/commands.json`: Check
  Worktree (`bin/check`), Run Tests (`bin/test`), Converge (`bin/converge`, in Ghostty),
  Land Branch (`bin/land`, in Ghostty, confirmed), NUC Status, Raycast Setup Status. It
  never passes `--force`, never bypasses the apply guard, never shows encrypted entries and
  redacts secret-looking diff lines; it opens source files, never deployed copies.
- **Shipshape**: inbox, updates, services, activity, security, menu bar (15 min), through
  Shipshape's MCP endpoint (`https://shipshape.mcp.spencerboucher.com/mcp`) with an
  Authelia device-code sign-in (client `shipshape-mcp`). Every action is confirmed;
  deploy, rollback and always-ship are marked destructive. It never touches Docker.
- **PiFi**: sessions, attention, tasks, create task, start session (branch or tracked
  issue), hosts, menu bar (10 min), through the coordinator's REST API with the CLI's
  credential (`~/.config/pifi/client.json`). Pi processes and worktrees stay PiFi's.

## Script commands

| Package | Command | What |
|---|---|---|
| Dotfiles | Dotfiles Status | Deploy checkout, worktrees, chezmoi drift, the NUC's commit |
| Raycast | Raycast Setup Status | `raycast-setup` status, checklist, install, quicklinks |
| Homebrew | Check Brewfile | Missing entries and unlisted installs (preview only) |
| Homebrew | Outdated Packages | `brew outdated`, `uv tool list --outdated` |
| Homebrew | Upgrade Packages | `brew upgrade` and `uv tool upgrade --all` in Ghostty (confirmed) |
| NUC | NUC Health | Load, memory, disk, unhealthy containers, failed units |
| NUC | SSH to NUC | Ghostty window with `ssh nuc` |
| Network | VPN & Tailscale Status | Tunnels, tailnet peers, resolvers, reachability |
| Syncthing | Syncthing Status | This Mac's folders and devices (local API) |
| Services | Local Services | This Mac's own LaunchAgents and brew services |
| Services | Restart Local Service | `launchctl kickstart -k` for dotfiles-owned agents; Syncthing uses its local restart API (confirmed) |
| Agents | Agent Usage | `codeburn status`, AgentsView's last 7 days |
| Agents | Open AgentsView | Starts its daemon if needed, opens the browser UI |
| Local Models | Local Models (mac-pro) | llama-swap routes and loaded models, LM Studio, memory |
| Local Models | Unload Local Models (mac-pro) | llama-swap unload (confirmed) |
| System | Toggle Lid Sleep | Existing |

Package upgrades: Homebrew installs belong to `~/.Brewfile`; the Brew extension and Upgrade
Packages only upgrade. It self-updates standalone uv before upgrading tools; tool upgrades
reuse each receipt, so the Python-package cooldown and pins hold (`docs/cooldown.md`). The
uv executable itself has no age gate. Syncthing may still be owned by its Brew service
until locally migrated to Syncthing.app; see `docs/macos-privacy.md`. npm globals and Pi
packages are provisioning's.

## Changing it

- New store extension: add it to `storeExtensions` (with aliases that do not collide:
  `bin/test test_raycast` checks), land, then `raycast-setup install`.
- Retiring one: move it to `notRecommended`; `raycast-setup` then suggests uninstalling it.
- New quicklink: add it to `quicklinks` with the real URL from homelab's Traefik rules
  (never a guessed one); land; `raycast-setup quicklinks`.
- New script command: a file in `home/raycast-scripts` with `@raycast.*` metadata, read-only
  unless it says `needsConfirmation true`; host-specific ones go in `.chezmoiignore`.
