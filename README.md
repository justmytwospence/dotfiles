# Dotfiles

Personal dotfiles for a Mac, a homelab NUC and AgentBox boxes,
managed with [chezmoi](https://chezmoi.io). `~/Projects/dotfiles` is an ordinary git repo whose
`home/` subdirectory is the chezmoi source (`.chezmoiroot`); chezmoi writes real files (not
links) into `$HOME`, rendering templates per host, and converges each host with one
`run_onchange_` script per concern, each rerun when its inputs change.

## Layout

Paths in this table are under `home/`, except `docs/` and the repo metadata in the last row.

| Path | What it is |
|---|---|
| `dot_*`, `private_*`, `executable_*`, `symlink_*` | targets: `dot_zshrc.tmpl` becomes `~/.zshrc`, `dot_config/herdr/config.toml.tmpl` becomes `~/.config/herdr/config.toml` ([naming](https://chezmoi.io/reference/source-state-attributes/)) |
| `*.tmpl` | Go templates; host differences are `{{ if }}` branches on `.host`, `.role`, `.extras` |
| `modify_*` + `*.managed.json` | files a program also rewrites; the repo owns only its keys (below) |
| `.chezmoiscripts/` | one `run_onchange_` script per concern, each rerun when its inputs change (`bin/converge` reruns them by hand): `bootstrap` (before files: Xcode CLT, Homebrew, apt) and the rest after (bodies in `.chezmoitemplates/converge/`, each acting only when the real state differs; `retired` removes what the repo dropped) |
| `.chezmoi.toml.tmpl`, `.chezmoiignore`, `.chezmoiexternal.toml.tmpl` | host prompts, per-host exclusions, pinned and checksummed downloads (plugin archives, global skills, vim-plug, Linux release binaries) |
| `.chezmoidata/` | pins and lists the templates read: Linux packages, herdr plugins, cooldown exemptions and allowances, aac-touchid, agent directory grants |
| `lib/` | the Python behind the `modify_` scripts and the provisioning scripts, with its tests (run them from `home/`) |
| `docs/` | runbooks (table at the end) |
| `.chezmoiroot`, `.agents/skills/chezmoi/`, `AGENTS.md`, `CLAUDE.md` | repo metadata at the checkout root, outside chezmoi's view: the pointer to `home/`, the reusable chezmoi skill, project policy |

## Hosts

`chezmoi init` asks once for the host, which picks the templates and scripts, and
for `extras`. The answers live in `~/.config/chezmoi/chezmoi.toml`.

| host | machine | one-liner |
|---|---|---|
| `mac-pro` | desk MacBook Pro (role `pro`: the full Brewfile) | see "New Mac" |
| `mac-air` | travel MacBook Air (role `air`: the Brewfile without the desk-only block) | see "New Mac" |
| `nuc` | the homelab NUC (dev environment from `.chezmoidata/linux.json`, docs/linux-packages.md; the server stack is `~/Projects/homelab`) | `chezmoi init --source ~/Projects/dotfiles --apply --promptChoice host=nuc` |
| `agentbox-box` | an AgentBox box (applied by a repo's `agentbox.yaml` task) | [docs/agentbox.md](docs/agentbox.md) |

`extras` is a comma-separated list, empty by default: `emacs` (`~/.emacs.d`, the
emacs user service), `jupyter` ([docs/jupyter.md](docs/jupyter.md)),
`linux-desktop` (i3, polybar, rofi, Alacritty, kitty, terminator, GNOME bits;
[linux-desktop/README.md](linux-desktop/README.md)). Change them by editing
`extras` in `~/.config/chezmoi/chezmoi.toml`, then `chezmoi apply`.

### New Mac

```sh
xcode-select --install                     # wait for it to finish
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
eval "$(/opt/homebrew/bin/brew shellenv)" && brew install chezmoi
git clone https://github.com/justmytwospence/dotfiles.git ~/Projects/dotfiles
chezmoi init --source ~/Projects/dotfiles --apply --promptChoice host=mac-pro --promptString extras=emacs
```

The provisioning scripts then install the Brewfile, sets zsh as the login shell and Rust's
default toolchain, installs the pinned pi packages and herdr plugins, wires herdr into the
four harnesses, sets up Paseo, and applies the macOS defaults and CodexBar settings; chezmoi itself deploys
the pinned skills and plugin archives. Afterwards: an SSH
key for GitHub (`ssh-keygen -t ed25519`, add it, then
`git -C ~/Projects/dotfiles remote set-url origin git@github.com:justmytwospence/dotfiles.git`),
the age key (below), sign in to each harness ([docs/agents.md](docs/agents.md)),
pair the phone apps ([docs/phone-access.md](docs/phone-access.md)), grant Karabiner
its accessibility permission, and `rbenv install` a Ruby if needed. A second
`chezmoi apply` should print nothing and `chezmoi status` stay empty; anything else is a script that did not
converge the first time (`bin/converge <name>` reruns one).

Linux hosts install chezmoi to `~/.local/bin`, pinned:
`sh -c "$(curl -fsLS get.chezmoi.io)" -- -b ~/.local/bin -t v2.73.0`.

## Daily workflow

- `$HOME` tracks committed `main`. Every change is committed directly on `main`
  (no branches or worktrees), checked with `bin/check` (tests plus the list of targets it
  changes, without touching `$HOME`; `bin/test` runs just the tests) and published with
  `bin/land main`: check, push, apply, sync the NUC. Sessions land one at a time. Apply
  refuses uncommitted source (`home/lib/apply_guard.sh`; `DOTFILES_ALLOW_DIRTY_APPLY=1`
  overrides once).
  Never edit the copies in `$HOME`: the next apply replaces them.
- Other hosts: `chezmoi update` (git pull, then apply; each provisioning script whose
  inputs changed reruns and acts only where the host differs, however long the host was away). Agents follow [project policy and sync workflow](AGENTS.md#machine-synchronization)
  and the reusable [chezmoi skill](.agents/skills/chezmoi/SKILL.md).
- A program changed a managed file: inspect `chezmoi diff <file>` before applying.
  Scoped `chezmoi re-add <file>` captures regular-file drift but skips templates;
  for partial-ownership settings, curate the managed input instead. Apply may
  prompt before overwriting destination edits; never force blindly.
  `chezmoi verify --exclude scripts` checks file drift (the two always-run scripts
  stay pending); `chezmoi doctor` checks the install. Never run `chezmoi purge`: it
  deletes `~/Projects/dotfiles`.
- After `nvm install --lts`, run `nvm alias default 'lts/*'` once per host;
  `.zshenv` follows the alias to put node on PATH.

### Files programs rewrite

`~/.claude/settings.json`, `~/.codex/hooks.json`, `~/.pi/agent/settings.json`,
`~/.claude.json`, `~/.codex/config.toml` and `~/.config/ttt/settings.json` are `modify_`
targets. The repo keeps only its part in a `*.managed.json` (or `mcp.json`); on
apply, the managed keys win and everything else in the live file stays: pi's
`deviceId`, Claude Code's own state, hooks that herdr or agent-deck install.
Hooks are merged per event: the repo's first, then live hooks the repo does not
already have. Hooks naming retired tools (Superset, moshi-hook, Orca, tmux-agents) are purged everywhere. To share a hook a tool
installed on one host, paste it into the managed file.

### Lid Caffeine

With keep-awake enabled and SwiftBar running, Lid Caffeine turns off the built-in backlight when the lid closes and restores the previous brightness on opening. It does not change external displays. A private runtime file retains the saved brightness across plugin restarts. To check the current state without changing it, run `~/.config/swiftbar/plugins/lid-caffeine.30s.sh --probe`.

Backlight control uses macOS's unsupported DisplayServices API and may stop working after a system update. The Mac still uses battery and generates heat while awake; don't leave it running in a closed bag.

### CodexBar

On Macs, `home/.chezmoidata/codexbar.json` declares the non-secret display,
refresh, notification and cost preferences, plus Claude, Codex, Antigravity,
Meta (Muse Code) and TypeSafe provider settings. It also owns their menu-bar
layouts: session/weekly percentages with conditional pace/reset times, weekly-only
for Codex, and a dollar balance for TypeSafe. Reset countdowns appear above 70%
used, including exhausted windows, regardless of days remaining when a future
reset is known. At lower usage they appear for bad session pace, or bad weekly
pace with less than 48 hours until reset. Pace indicators retain their separate
conditions.

Ordinary `chezmoi apply` merges only those settings into CodexBar's existing
config and macOS preferences, preserving other providers, preferences and
credentials. The converge helper updates the layout compatibility copies too,
so older copies cannot override the managed layouts on restart. It is silent
when converged and gracefully restarts CodexBar only when it was running and
managed settings actually differ. A stopped app stays stopped.

Sign in and approve browser/Keychain access separately on each Mac. API keys,
OAuth tokens, manual cookies, account selections and credential files are never
copied into the manifest. The Meta browser-team ID is a non-secret setting;
quota still requires a matching local browser session and subscription.

Check without writing settings, opening the app or accessing credentials through
an authentication service:

```sh
python3 -B home/lib/codexbar_settings.py --settings home/.chezmoidata/codexbar.json --check
```

Exit status is 0 when converged, 1 for managed drift, and 2 for an error.
Do not `chezmoi add` or `re-add` the live CodexBar config or preferences plist.

## Secrets

`TYPESAFE_API_KEY` lives age-encrypted in
`home/dot_config/private_dotfiles/encrypted_private_secrets.env.age`; chezmoi writes
`~/.config/dotfiles/secrets.env` and `.zshenv` sources it, so non-interactive shells get it too. The key is
`~/.config/chezmoi/key.txt`, copied once per host over ssh and never committed:

```sh
scp ~/.config/chezmoi/key.txt <host>:.config/chezmoi/key.txt && ssh <host> chezmoi apply
```

Without the key the file is skipped (the Macs and the NUC use it; the
fleet hubs keep their own secret stores). Edit with
`chezmoi edit ~/.config/dotfiles/secrets.env`.

### Staged secret check

The global `staged-secrets` pre-commit hook runs Gitleaks against the Git index with default rules, including for path-only commits. It blocks findings and fails closed if the scanner or Git fails; install Gitleaks to commit. It prints paths, line numbers and rule IDs, never matched values. Repository allow rules and inline allow comments do not disable this check. Repository hooks still run separately.

For a reviewed synthetic fixture only, an explicitly authorized user may prefix a single commit with the `DOTFILES_REVIEWED_SECRETS=<digest>` printed by the hook. The digest binds the exception to the staged delta, not to an identity or authentication; agents must not use it without explicit user direction for that finding. Later hooks can still modify the index, so review their behavior too. This is not a substitute for keeping credentials out of Git.

## Local overrides

Untracked, sourced or included after the managed files: `~/.zshenv.local`,
`~/.zshrc.local`, `~/.gitconfig.local` (e.g. a work email).

## Mac roles

The Brewfile (`home/dot_Brewfile.tmpl`) ends with a desk-only block (Docker, XQuartz,
gdal, Postgres, PlantUML, Podman, C++ and Kubernetes tooling, local LLMs, dbt)
rendered only for `mac-pro`. It lists leaves only. `chezmoi apply` runs
`brew bundle check` when the Brewfile changes (and once a day for drift) and
`brew bundle install --global --no-upgrade` when something is missing. Removing a
line uninstalls nothing: add its uninstall step to
`home/.chezmoitemplates/converge/retired.sh`, or preview `brew bundle cleanup --global`
and then `--force`.

## Docs

| Doc | Covers |
|---|---|
| [docs/agents.md](docs/agents.md) | Claude Code, Codex, pi, opencode: skills, instructions, MCP, worktrees, billing, planning |
| [docs/plugins.md](docs/plugins.md) | plugins: native installers, chezmoi archives, pins and local testing |
| [docs/herdr.md](docs/herdr.md) | herdr config and the Ctrl-b key map |
| [docs/zellij.md](docs/zellij.md) | Zellij on trial against herdr: keys, inbox, Zellij.app |
| [docs/rex.md](docs/rex.md) | Rex on the Macs and NUC: tunnel, ownership and upgrades |
| [docs/phone-access.md](docs/phone-access.md) | herdr PWA and iPhone push, terminal dialog fallback, Paseo |
| [docs/agentbox.md](docs/agentbox.md) | AgentBox: the NUC hub, NUC and Daytona boxes, logins, dotfiles in boxes |
| [docs/linux-packages.md](docs/linux-packages.md) | the Linux package manifest (`linux.json`) and pinned release binaries |
| [docs/cooldown.md](docs/cooldown.md) | the seven-day release cooldown, exemptions and per-tool overrides |
| [docs/macos-privacy.md](docs/macos-privacy.md) | signed Mac uv and Syncthing ownership, migration and privacy identity |
| [docs/git-status.md](docs/git-status.md) | the shared git status line in zsh, tmux, Claude Code and herdr |
| [docs/jupyter.md](docs/jupyter.md) | the Jupyter and IPython configs |

## License

MIT, see [LICENSE](LICENSE).
