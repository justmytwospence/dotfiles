# Linux packages

The Linux counterpart of `home/dot_Brewfile.tmpl` for `nuc` and `agentbox-box`. One file,
`home/.chezmoidata/linux.json`, declares everything a Linux host's dev environment needs; the
NUC's server stack (Docker, networking, services) stays in `~/Projects/homelab`.

| Section | Installed by | When |
|---|---|---|
| `apt.common`, `apt.<host>` | `home/.chezmoiscripts/run_onchange_before_00-bootstrap.sh.tmpl` (sudo; not on a NixOS NUC) | when the list changes; acts when a package is missing |
| `node.major` (in `home/.chezmoidata/node.json`, shared with the Macs) | same script: the NodeSource repository, NUC only, and an installed `nodejs` of another major is upgraded to it | when the major changes |
| `releases` | `home/.chezmoiexternal.toml.tmpl`: pinned, checksummed externals in `~/.local/bin` | every apply (a no-op when the file matches) |
| `uv`, `npm`, `pnpm`, `installers` | `11-linux-tools` provisioning script | when the manifest changes; acts when an executable is missing |

Everything is install-only, like `brew bundle --no-upgrade`: removing an entry uninstalls
nothing, so a removal also adds its uninstall step to `home/.chezmoitemplates/converge/retired.sh`
(AGENTS.md "Provisioning rules"). apt, uv, npm, pnpm and installer entries are skipped when the package or executable is
already present, so tools with their own updaters (claude, pi) keep updating themselves.
Release binaries are the exception: chezmoi owns them and replaces them with the pinned
version.

The Macs take the same `node.major` from `node.json` through nvm (`12-node` provisioning
script): the major is installed when missing and nvm's `default` alias moved to it. Their global
CLIs are `node.macPnpm`, installed with `pnpm add -g` into `~/.local/bin` when missing, so they
outlive a Node major; npm globals inside one nvm version are not managed.

## Hosts

A release with `"hosts": [...]` goes only to those hosts (herdr and Rex: NUC only); otherwise to
every Linux host. apt, uv, npm, pnpm and installer lists have `common` and per-host keys.

The NUC's npm and pnpm tools are also what its homelab agent containers run: Paseo, Omnigent's host
and Agent Canvas are host containers on its home (`~/Projects/homelab/host-home`), so they use
these `pi`, `codex` and `opencode`. `pi-acp` is there for Agent Canvas, which runs a
`pi-acp` it finds on PATH, and that adapter drives the `pi` on PATH, instead of fetching
its own older pi. pnpm installs them with its bins in `~/.local/bin` (`globalBinDir`), the
path npm used, so the containers, which captured PATH at start, find them without a restart.
pi itself and pnpm stay on npm: pi is exempt and updates itself, and pnpm cannot install
itself globally.

## Bumping a release binary

```sh
python3 home/lib/linux_releases.py list            # current pins
python3 home/lib/linux_releases.py pin ttt         # newest release at least 7 days old
python3 home/lib/linux_releases.py pin             # all of them
python3 home/lib/linux_releases.py pin --keep ttt  # re-verify the current tag
python3 home/lib/linux_releases.py pin --tag v1.2.3 ttt  # a release we need now, even inside the cooldown
```

For GitHub releases, `pin` uses `gh api`; it downloads every architecture's asset and
records the tag, SHA-256 and archive member paths. The seven-day minimum matches the
npm/uv cooldown; entries with `"cooldown": false` (herdr) pin the newest release, and
`--tag` deliberately selects a release inside the cooldown. See [cooldown.md](cooldown.md)
for package-manager overrides. The `uv-tools` section keeps uv tool receipts in line with
maintained-package exemptions and lapsed cutoffs. To add a GitHub tool, add an entry with `repo`, `asset`
(`{version}`/`{arch}` placeholders) and the `arch` map, then `pin` it.

Rex uses the Superlogical snapshot provider, not GitHub. `python3 home/lib/linux_releases.py pin rex`
selects the current channel release if it is old enough; it fails rather than selecting a
different channel when that release is too young. `pin --keep rex` re-verifies the recorded
immutable commit, including a historical pin. `pin --tag COMMIT rex` bypasses the cooldown,
but accepts only the current channel commit or the existing pin: arbitrary historical
metadata is unavailable. See [rex.md](rex.md) for the distinction between installed and
running server versions.

## NUC Git

The NUC builds the versioned Git installer from the official kernel.org source archive into
`~/.local/opt`, ahead of distro Git on PATH. When updating it, change the installer bin,
version, URL and SHA256 together, checking the upstream checksum. Git 2.56 supports a
C-only build with `NO_RUST=YesPlease`; both build and install use it along with
`NO_TCLTK=YesPlease`. Convergence checks the exact version at `~/.local/bin/git`, not
the versioned sentinel, so an incomplete install is retried. The distro Git remains
installed at `/usr/bin/git` as a fallback.

## Applying on the NUC

An apt change needs a sudo password. `chezmoi update --no-tty` (the remote sync) then
stops at the bootstrap script with the list to install; run `chezmoi apply` in an interactive ssh
session once. Everything else needs no sudo.

On NixOS none of this applies: the bootstrap script renders nothing on a NUC whose
`/etc/os-release` says `nixos`, so `apt.common`, `apt.nuc` and the NodeSource repository are
unused there and homelab's NixOS configuration declares the system packages. The release
binaries and the `uv`, `npm`, `pnpm` and `installers` lists apply as before, and a Debian NUC
(the migration's fallback) and boxes are unchanged.

## Not covered

- chezmoi itself: installed before the first `chezmoi init` (README; a box's `agentbox.yaml` task, `docs/agentbox.md`), so not by the bootstrap script.
- The agentbox CLI: pinned to the hub's version with a native module (`docs/agentbox.md`).
- cc-clip: deployed to the NUC by the Mac's `cc-clip` over ssh.
- Packages installed before the manifest and not listed in it stay installed.
