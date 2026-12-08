# Chezmoi

Inspect, diff, verify and apply your [chezmoi](https://www.chezmoi.io) dotfiles from Raycast, and run your own repository-specific commands next to them.

The extension is read-mostly by design: it never edits deployed files, never decrypts anything, and never uses `--force`. See [Security](#security).

## Features

| Command                  | What it does                                                                                                                                                                                                                                                                            |
| ------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Show Overview**        | Source directory, working tree branch, ahead/behind, uncommitted changes and last commit, config file, managed entry counts, pending drift, chezmoi version and host. Jumps to every other command and opens the source directory in your editor, Finder or terminal.                   |
| **Show Status**          | Parses `chezmoi status` into sections (modified locally and differs, will change on apply, scripts that will run, modified locally but matching source) with plain-language labels. Per target: view diff, open the source file, reveal the target, copy paths, apply just this target. |
| **Browse Managed Files** | Every managed target from `chezmoi managed`, searchable, filterable by type (files, directories, symlinks, scripts, encrypted, templates, modify scripts), tagged with source attributes (`private_`, `executable_`, `.tmpl`, `run_onchange_`, ...) and a drift badge.                  |
| **Verify Targets**       | Runs `chezmoi verify`. Success is a toast; failure lists the differing targets (via `chezmoi status`) with the same diff and apply actions.                                                                                                                                             |
| **Run Doctor**           | Runs `chezmoi doctor` and groups the RESULT / CHECK / MESSAGE table by result with icons, a detail pane and a copy-full-output action.                                                                                                                                                  |
| **Apply Changes**        | Pre-flight list of what `chezmoi apply` will change, then a confirmed run with live output, an elapsed timer and a final success or failure toast with the exit code.                                                                                                                   |
| **Update from Git**      | The same, for `chezmoi update`, with the working tree's branch, upstream, dirty state and warnings shown first.                                                                                                                                                                         |
| **Run Custom Commands**  | Repository-specific commands from a JSON file: arguments, dropdowns filled by a command, confirmation, output inside Raycast or in your terminal. A repository can redirect Apply and Update to its own command.                                                                        |

Diffs come from `chezmoi diff --no-pager -- <target>`, rendered as a `diff` block. Encrypted entries are excluded, secret-looking values are redacted, and targets you list as hidden never show a diff.

## Setup

1. Install chezmoi (`brew install chezmoi`). The extension looks for it in `/opt/homebrew/bin`, `/usr/local/bin`, `~/.local/bin`, `~/bin` and `~/go/bin`, then asks your login shell (`command -v chezmoi`). Set **chezmoi Binary** if it lives elsewhere.
2. Optionally choose an **Editor** (used to open source files) and a **Terminal** (used by terminal-mode custom commands).
3. Optionally create a custom commands file (see below). **Run Custom Commands** offers to write an example for you.

Raycast starts child processes with a minimal `PATH`. The extension passes chezmoi (and so its hooks, which run `sh` and `git`) a `PATH` of Homebrew, `~/.local/bin`, `~/bin`, `~/go/bin`, your inherited `PATH` and `/usr/bin:/bin:/usr/sbin:/sbin`.

## Preferences

| Preference                            | Default                                   | Meaning                                                                                                                                                                                             |
| ------------------------------------- | ----------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| chezmoi Binary                        | search                                    | Absolute path of the chezmoi binary. A wrong value is an error, never silently ignored.                                                                                                             |
| Editor                                | default app                               | Application used by **Open Source File in Editor**.                                                                                                                                                 |
| Terminal                              | Ghostty                                   | Used by terminal-mode custom commands and **Open in Terminal**. Ghostty, Terminal and iTerm are scripted; for any other app the command is copied to the clipboard.                                 |
| Custom Commands File                  | `~/.config/raycast-chezmoi/commands.json` | See [Custom commands](#custom-commands).                                                                                                                                                            |
| Diff Exclude Types                    | `encrypted`                               | Comma-separated chezmoi entry types left out of diffs (`all, dirs, files, remove, scripts, symlinks, always, encrypted, externals, templates`). `encrypted` is always excluded, whatever you enter. |
| Hidden Diff Targets                   | empty                                     | Comma-separated globs (`~/.ssh/**, *.env`). A matching target never shows a diff and is not even diffed.                                                                                            |
| Diff Redaction                        | on                                        | Replace secret-looking values in diffs with `•••` (details below).                                                                                                                                  |
| Exclude scripts from apply and update | off                                       | Adds `--exclude=scripts` to `chezmoi apply`/`update`; the pre-flight status list follows it.                                                                                                        |
| Exclude scripts from verify           | off                                       | Adds `--exclude=scripts` to `chezmoi verify` and the failure listing.                                                                                                                               |

### Redaction

With **Diff Redaction** on, the value is replaced by `•••` on diff lines that match `password`, `passwd`, `secret`, `token`, `api_key`, `private_key`, `access_key`, `credential(s)`, `authorization` or `auth` followed by `:` or `=` (so `"apiKey": "..."`, `export GITHUB_TOKEN=...` and `password: ...` are covered, `author: ...` is not); the body of PEM blocks; and any 32+ character hex string or mixed-case, high-entropy base64-like token. Diff headers and hunk markers are left alone. A notice says how many lines were changed. Redaction is best effort and a second line of defence: it does not replace excluding encrypted entries or hiding sensitive targets. Copy actions copy the redacted text.

## Custom commands

Create the file named in **Custom Commands File** (a JSON object). It is validated strictly, and every problem is listed with its path, for example `commands[2].argv[1]: must be a string`.

```json
{
  "_comment": "Top-level keys starting with _ are ignored.",
  "commands": [
    {
      "id": "check",
      "title": "Check Worktree",
      "subtitle": "Tests and a rendered diff against main",
      "icon": "CheckCircle",
      "argv": ["{workingTree}/bin/check", "{worktree}"],
      "cwd": "{workingTree}",
      "env": { "CI": "1" },
      "mode": "output",
      "confirm": "Run the checks?",
      "destructive": false,
      "arguments": [
        {
          "name": "worktree",
          "title": "Worktree",
          "type": "dropdown",
          "optionsArgv": [
            "/bin/sh",
            "-c",
            "git -C ~/Projects/dotfiles worktree list --porcelain | sed -n 's/^worktree //p'"
          ]
        }
      ]
    }
  ],
  "overrides": { "apply": "land", "update": "sync" }
}
```

| Field               | Meaning                                                                                                                                                     |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`                | Required, unique: letters, digits, `-`, `_`.                                                                                                                |
| `title`, `subtitle` | Required title; optional subtitle.                                                                                                                          |
| `icon`              | One of a fixed list of Raycast icon names (`Hammer`, `Bug`, `Upload`, `Terminal`, `Network`, `Gear`, `CheckCircle`, ...); the error message lists them all. |
| `argv`              | Required array: program and arguments. **No shell is used.** A leading `~/` is expanded. A bare `chezmoi` uses the binary from the preferences.             |
| `cwd`               | Working directory; supports `~`, `{home}`, `{workingTree}`, `{sourceDir}` and argument tokens.                                                              |
| `env`               | Extra environment variables; values support the same tokens.                                                                                                |
| `mode`              | `"output"` streams into Raycast like Apply; `"terminal"` opens your terminal.                                                                               |
| `confirm`           | `true` or a message: ask first.                                                                                                                             |
| `destructive`       | Styles the confirmation as destructive (and asks even without `confirm`).                                                                                   |
| `arguments`         | Prompts shown in a form before running.                                                                                                                     |

Arguments have `name`, `title`, `type` (`text` or `dropdown`), optional `optional`, `placeholder`, and for dropdowns `options` (a list) or `optionsArgv` (a command whose stdout lines become the options; `value<TAB>title` gives a separate label).

**Tokens.** `{name}` is replaced inside argv elements, `cwd` and `env` values, as a whole element or a substring, never through a shell, so a value containing spaces, quotes or `$(...)` reaches the program verbatim. Built-in tokens: `{home}`, `{workingTree}`, `{sourceDir}`. A whole argv element that is a single token for an empty optional argument is dropped, rather than passed as an empty string (`["converge", "{scripts}"]` runs plain `converge` when nothing is chosen). Write `\{name}` for a literal `{name}`. Unknown tokens are validation errors.

**Terminal mode.** Ghostty is launched as `open -na Ghostty.app --args --working-directory=<cwd> --wait-after-command=true -e <argv...>` (Ghostty 1.4: `-e` runs the argv directly, without shell expansion). Terminal and iTerm get a properly quoted command line through AppleScript `do script` / `write text`, passed as an AppleScript argument so it is never interpolated into the script. Other terminals receive the command on the clipboard.

**Overrides.** `"overrides": { "apply": "<id>", "update": "<id>" }` makes the Apply Changes and Update from Git commands show that custom command instead of running chezmoi. Use it when a repository has a safer workflow (for example landing from a worktree). If the file is invalid, Apply and Update stop and show the errors, with an explicit action to use the regular command.

The commands file is code you wrote: custom commands run whatever you tell them to, with your permissions. The restrictions below apply to the built-in commands.

## Security

- **Encrypted entries are never displayed.** Diffs always pass `--exclude=encrypted`. The extension never runs `chezmoi cat` or `chezmoi decrypt`, and only ever picks six keys (`hostname`, `os`, `arch`, `sourceDir`, `workingTree`, `configFile`) out of `chezmoi data`, never showing or storing the rest.
- **No `--force`, no bypassed hooks.** Apply and update run `chezmoi apply --no-tty` / `chezmoi update --no-tty` (plus `--exclude=scripts` if you chose it). If chezmoi refuses because a target changed since it was last written, you see that error and nothing is overwritten. Pre-apply and pre-update hook refusals are shown verbatim. The extension sets no environment variable that skips a hook.
- **Allow-listed commands.** A guard in `src/lib/chezmoi.ts` only lets `status`, `managed`, `diff`, `verify`, `doctor`, `source-path`, `data`, read-only `git status`/`log`, and `--no-tty` `apply`/`update` through. `add`, `re-add`, `forget`, `destroy`, `purge`, `state`, `init`, `cat`, `decrypt` are not reachable, and the guard is unit tested.
- **Deployed files are never edited.** Open in editor opens the _source_ file (from `chezmoi source-path`). Opening a target is a read-only reveal in Finder.
- **Confirmations.** Apply, update and per-target apply ask first with a destructive-styled alert. Child processes get no TTY (`--no-tty`), run in their own process group, and are killed when you leave the output view or press Cancel.
- **Hidden targets and redaction** are described above. Treat them as a safety net, not a guarantee.

## Development

```sh
npm install
npm test                    # unit tests (Node's built-in runner, no build needed)
npx ray build -e dist -I    # type-check and bundle
npx ray lint                # eslint + prettier + manifest checks
npm run dev                 # load into Raycast
node --disable-warning=MODULE_TYPELESS_PACKAGE_JSON scripts/smoke.ts   # read-only run against your real chezmoi
```

All logic that does not need Raycast lives in `src/lib/` (parsers, client, validation, redaction, terminal launch planning) and is imported by the tests with `.ts` extensions through Node's type stripping; it avoids enums, namespaces and parameter properties for that reason. Test fixtures in `test/fixtures/` are captured from real chezmoi output with paths and host names anonymised.
