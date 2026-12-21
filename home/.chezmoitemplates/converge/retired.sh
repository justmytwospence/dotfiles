# Removes what this repo used to install or what other tools left behind. Dropping the
# line that installed something leaves existing installs in place; the step that removes
# it goes here, in the same change (AGENTS.md "Provisioning"). Every step is a cheap
# check that does nothing once the thing is gone. Runs first, and again whenever this file
# or its helpers change, so a replacement installed later never collides with what it
# replaces. Entries carry their date and are never pruned: they cost nothing between
# changes, and a host away for months still runs them all.
converge_retired() {
gone() { echo "retired: $*"; }

# 2026-12-15: the managed Claude merge removes these broad dump-command allows.
# Verify after target application; never rewrite or print the live settings here.
if [ -e "$HOME/.claude/settings.json" ]; then
    python3 -B - "$HOME/.claude/settings.json" <<'PY' || return 1
import json, sys
try:
    with open(sys.argv[1]) as f:
        settings = json.load(f)
    allow = settings.get("permissions", {}).get("allow", [])
    if not isinstance(allow, list) or any(x in allow for x in ("Bash(env:*)", "Bash(printenv:*)")):
        raise ValueError("stale permissions")
except (OSError, ValueError, TypeError, AttributeError):
    print("retired: cannot verify Claude dump-command allows are absent", file=sys.stderr)
    sys.exit(1)
PY
fi

{{- if hasPrefix "mac-" .host }}
{{ includeTemplate ".chezmoitemplates/converge/mac-uv-verify.sh" . }}
# 2026-12-21: retire removed desktop apps. Keep user data, including wallets.
if command -v brew >/dev/null 2>&1; then
    for cask in anki cmux microsoft-teams obsidian pocket-casts positron sparrow zed; do
        if brew list --cask "$cask" >/dev/null 2>&1; then
            brew uninstall --cask "$cask" >/dev/null || return 1
            gone "$cask (brew cask)"
        fi
    done
fi

# 2026-12-13: HerdrMenu is retired, not Herdr itself. Preserve the bundle until
# its SMAppService login item is disabled, so macOS can unregister it properly.
herdr_menu_app="$HOME/Applications/HerdrMenu.app"
if [ -e "$herdr_menu_app" ]; then
    herdr_menu_btm=$(LC_ALL=C sfltool dumpbtm) || { echo "retired: cannot inspect HerdrMenu login item" >&2; return 1; }
    HERDR_MENU_BTM="$herdr_menu_btm" python3 -B - <<'PY' || return 1
import os, re, sys
records = re.split(r"(?m)^\s*#\d+:\s*$", os.environ["HERDR_MENU_BTM"])
for record in records:
    fields = dict(re.findall(r"(?m)^\s*(Bundle Identifier|Identifier|Disposition):\s*(.*)$", record))
    if fields.get("Bundle Identifier") != "dev.pierre-charles.herdr-menu" and fields.get("Identifier") != "2.dev.pierre-charles.herdr-menu":
        continue
    disposition = re.match(r"^\[([^]]*)\]", fields.get("Disposition", ""))
    if not disposition:
        print("retired: cannot parse HerdrMenu login item status", file=sys.stderr)
        sys.exit(1)
    if "enabled" in {part.strip() for part in disposition.group(1).split(",")}:
        print("retired: disable HerdrMenu Launch at login in its menu, then run bin/converge retired", file=sys.stderr)
        sys.exit(1)
PY
fi
herdr_menu_pattern=$(printf '%s' "$herdr_menu_app/Contents/MacOS/HerdrMenu" | sed 's/[][\\.^$*+?(){}|]/\\&/g') || return 1
if pgrep -f "^${herdr_menu_pattern}([[:space:]]|$)" >/dev/null 2>&1; then
    pkill -f "^${herdr_menu_pattern}([[:space:]]|$)" || { echo "retired: cannot stop HerdrMenu" >&2; return 1; }
else
    herdr_menu_status=$?
    if [ "$herdr_menu_status" -ne 1 ]; then
        echo "retired: cannot inspect HerdrMenu processes" >&2
        return 1
    fi
fi
for p in "$herdr_menu_app" "$HOME/Library/Caches/dev.pierre-charles.herdr-menu" "$HOME/Library/Saved Application State/dev.pierre-charles.herdr-menu.savedState"; do
    if [ -e "$p" ] || [ -L "$p" ]; then
        rm -rf "$p" || return 1
        gone "$p"
    fi
done
if defaults read dev.pierre-charles.herdr-menu >/dev/null 2>&1; then
    defaults delete dev.pierre-charles.herdr-menu >/dev/null || return 1
    gone "HerdrMenu preferences"
fi
p="$HOME/Library/Preferences/dev.pierre-charles.herdr-menu.plist"
if [ -e "$p" ] || [ -L "$p" ]; then
    rm -f "$p" || return 1
    gone "$p"
fi
p="$HOME/.local/share/herdr-menu"
if [ -d "$p" ] && [ ! -L "$p" ] && [ ! -e "$p/.git" ] && [ ! -L "$p/.git" ]; then
    rm -rf "$p" || return 1
    gone "$p"
fi
p="$HOME/.local/state/dotfiles/converge/herdr-menu"
if [ -e "$p" ] || [ -L "$p" ]; then
    rm -f "$p" || return 1
    gone "$p"
fi
# End HerdrMenu retirement

# 2026-12-13: remove Homebrew uv only after the signed standalone pair and receipt
# are independently verified; --keep-going may continue after bootstrap fails.
if command -v brew >/dev/null 2>&1 && brew list --formula uv >/dev/null 2>&1; then
    if mac_uv_ready; then
        brew uninstall --formula uv >/dev/null || return 1
        gone "uv (brew formula; migrated to standalone)"
    else
        echo "retired: signed standalone uv is not ready; keeping Homebrew uv" >&2
        return 1
    fi
fi


# 2026-12-13: the signed Syncthing app replaces the ad-hoc Brew daemon, but
# installing the cask must never interrupt a working service. Local migration is
# documented in docs/macos-privacy.md; only retire the unused formula afterward.
if command -v brew >/dev/null 2>&1 && brew list --formula syncthing >/dev/null 2>&1; then
    syncthing_app=/Applications/Syncthing.app
    syncthing_daemon="$syncthing_app/Contents/Resources/syncthing/syncthing"
    syncthing_backup="$HOME/.local/state/dotfiles/backups/syncthing-before-app-2026-12-13"
    syncthing_requirement='anchor apple generic and certificate leaf[subject.OU] = "LQE5SYM783" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists'
    if [ ! -e "$HOME/Library/LaunchAgents/homebrew.mxcl.syncthing.plist" ] &&
       ! launchctl print "gui/$(id -u)/homebrew.mxcl.syncthing" >/dev/null 2>&1 &&
       [ -d "$syncthing_backup" ] && [ -f "$syncthing_backup/config.xml" ] &&
       pgrep -f '^/Applications/Syncthing.app/Contents/Resources/syncthing/syncthing( |$)' >/dev/null 2>&1 &&
       ! pgrep -f '^(/opt/homebrew|/usr/local)/(opt|Cellar)/syncthing/' >/dev/null 2>&1 &&
       codesign --verify -R "=$syncthing_requirement and identifier \"com.github.xor-gate.syncthing-macosx\"" "$syncthing_app" >/dev/null 2>&1 &&
       codesign --verify -R "=$syncthing_requirement and identifier \"syncthing\"" "$syncthing_daemon" >/dev/null 2>&1; then
        brew uninstall --formula syncthing >/dev/null || return 1
        gone "syncthing (brew formula; migrated to Syncthing.app)"
    fi
fi

{{- end }}

# 2026-10-30: project policy is repository-owned. Verify replacements on this
# machine before retiring covered generated files/grants; absent replacements stay.
python3 -B {{ joinPath .chezmoi.sourceDir "lib/retire_project_policy.py" | quote }} || return 1

# 2026-12-07: Pi per-project plugin settings moved out of repositories into the machine-local
# ~/.pi/agent/projects. Merge what immediate ~/Projects checkouts still carry; tracked files stay.
python3 -B {{ joinPath .chezmoi.sourceDir "lib/migrate_pi_project_config.py" | quote }} || return 1

# beads (bd): dropped for the harnesses' own task tools. Projects that still
# carry a .beads/ directory keep their data; only the CLI and its telemetry go.
if command -v brew >/dev/null 2>&1 && brew list --formula beads >/dev/null 2>&1; then
    brew uninstall --formula beads >/dev/null && gone "beads (brew)"
fi
bd=$(command -v bd 2>/dev/null || true)
case $bd in
    "") ;;
    "$HOME"/*) rm -f "$bd" && gone "$bd" ;;
    *) echo "retired: bd is still installed at $bd; remove it by hand" >&2 ;;
esac
[ -e "$HOME/.beads" ] && rm -rf "$HOME/.beads" && gone "~/.beads"
[ -d /opt/homebrew/etc/dolt ] && ! command -v dolt >/dev/null 2>&1 && rm -rf /opt/homebrew/etc/dolt && gone "beads' dolt config"

# Cursor. --zap also takes ~/.cursor and its Library state.
if command -v brew >/dev/null 2>&1 && brew list --cask cursor >/dev/null 2>&1; then
    brew uninstall --zap --cask cursor >/dev/null && gone "Cursor"
fi

# Codex desktop's agent import, now pinned off (CODEX_PINS in lib/agent_settings.py), left
# a stow-era copy of AGENTS.md in $HOME (pi and opencode load it as an ancestor of every
# project, after the real one) and Cursor's built-in skills in the shared skills directory.
if [ -f "$HOME/AGENTS.md" ] && grep -q "GNU stow" "$HOME/AGENTS.md"; then
    rm -f "$HOME/AGENTS.md" && gone "~/AGENTS.md"
fi
for skill in create-rule create-skill create-subagent migrate-to-skills shell update-cursor-settings .trash; do
    [ -e "$HOME/.agents/skills/$skill" ] && rm -rf "$HOME/.agents/skills/$skill" && gone "~/.agents/skills/$skill"
done

# Per-agent links back into ~/.agents/skills, which `npx skills add` without `-a` fans out to every agent it detects. These agents read
# ~/.agents/skills already, so these per-skill links only duplicate the shared root.
for dir in "$HOME/.pi/agent/skills" "$HOME/.config/opencode/skills" "$HOME/.codeium/windsurf/skills" "$HOME/.kiro/skills" "$HOME/.snowflake/cortex/skills"; do
    [ -d "$dir" ] && [ ! -L "$dir" ] || continue
    for link in "$dir"/*; do
        [ -L "$link" ] && case $(readlink "$link") in *.agents/skills/*) rm -f "$link" && gone "$link" ;; esac
    done
    rmdir "$dir" 2>/dev/null && gone "$dir"
done

# Superset (its hooks are purged by DENY in lib/agent_settings.py) left slash commands here.
if [ -d "$HOME/.agents/commands/superset" ]; then
    rm -rf "$HOME/.agents/commands/superset" && gone "~/.agents/commands/superset"
    rmdir "$HOME/.agents/commands" 2>/dev/null
fi

# pi-voice: dictation belongs to the OS (Handy), not to one harness. Its Parakeet model
# stays in the Hugging Face cache, which Handy uses.
[ -e "$HOME/.pi/agent/pi-voice.json" ] && rm -f "$HOME/.pi/agent/pi-voice.json" && gone "~/.pi/agent/pi-voice.json"
# pi-cc-extensions: replaced by the suite's pi-cc-render (configured in pi-cc-render.json).
[ -e "$HOME/.pi/agent/pi-cc-extensions.json" ] && rm -f "$HOME/.pi/agent/pi-cc-extensions.json" && gone "~/.pi/agent/pi-cc-extensions.json"

# Skills no longer used (tmux: herdr replaced it), or moved out of the global set because they
# only matter in a few projects (install those per project:
# `npx skills add <repo> -s <skill> -a codex claude-code -y`).
# Their entries in skills' lock file go too, so the CLI does not list them as installed.
lock="$HOME/.agents/.skill-lock.json"
for skill in dotfiles-sync marimo-export-on-commit jupyter-to-marimo marimo-notebook marimo-pair marimo-lens mcp-builder pymc-modeling priorlabs typesafe-ai typst coral-quickstart setting-up-coral creating-a-coral-task running-coral-experiments orca-cli orchestration tmux; do
    [ -e "$HOME/.agents/skills/$skill" ] && rm -rf "$HOME/.agents/skills/$skill" && gone "~/.agents/skills/$skill"
    if [ -f "$lock" ] && command -v jq >/dev/null 2>&1 && jq -e --arg s "$skill" '.skills | has($s)' "$lock" >/dev/null 2>&1; then
        jq --arg s "$skill" 'del(.skills[$s])' "$lock" >"$lock.tmp" && mv "$lock.tmp" "$lock"
    fi
done

# Superset (agent IDE), retired. Its hooks in Claude Code and Codex are purged by DENY in
# lib/agent_settings.py; its pi extension, its hooks in the other agents' configs (Devin,
# Gemini: entries whose command names it; Muse Code: its managed-hooks path and env list),
# its Amp plugin, and the app's own state go here. Unrelated hooks stay.
[ -e "$HOME/.pi/agent/extensions/superset-hooks.ts" ] && rm -f "$HOME/.pi/agent/extensions/superset-hooks.ts" && gone "~/.pi/agent/extensions/superset-hooks.ts"
[ -e "$HOME/.config/amp/plugins/superset-lifecycle.ts" ] && rm -f "$HOME/.config/amp/plugins/superset-lifecycle.ts" && gone "Amp plugin superset-lifecycle.ts"
for f in "$HOME/.config/devin/config.json" "$HOME/.gemini/settings.json" "$HOME/.config/muse/settings.json"; do
    [ -f "$f" ] && grep -q -e SUPERSET -e '\.superset' "$f" || continue
    python3 - "$f" <<'PY' && gone "Superset hooks in $f"
import json, os, sys
path = sys.argv[1]
d = json.load(open(path))
ours = lambda s: isinstance(s, str) and ("SUPERSET" in s or ".superset" in s)
hooks = d.get("hooks")
if isinstance(hooks, dict):
    for event in list(hooks):
        groups = [dict(g, hooks=[h for h in g.get("hooks", []) if not ours(h.get("command"))])
                  for g in hooks[event] if isinstance(g, dict)]
        groups = [g for g in groups if g["hooks"]]
        if groups:
            hooks[event] = groups
        else:
            del hooks[event]
    if not hooks:
        del d["hooks"]
if ours(d.get("managed_hooks_path")):
    d.pop("managed_hooks_path")
    d.pop("managed_hooks_env_vars", None)
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
os.replace(tmp, path)
PY
done
for d in "$HOME/.superset" "$HOME/Library/Application Support/Superset"; do
    [ -e "$d" ] && rm -rf "$d" && gone "$d"
done
if [ -f "$HOME/Library/Preferences/com.superset.desktop.plist" ]; then
    defaults delete com.superset.desktop >/dev/null 2>&1
    rm -f "$HOME/Library/Preferences/com.superset.desktop.plist" && gone "Superset preferences"
fi

# Orca (Stably's agent IDE), retired 2026-10-20: it needs its desktop GUI. The homelab
# stack is only disabled, so the NUC keeps the server's state (~/.config/orca) for a
# revival; everything Orca wrote into the agents goes. Its Claude Code and Codex hooks are
# purged by DENY in lib/agent_settings.py; its pi/OMP extensions (marked
# @orca-managed-pi-extension), OpenCode status plugins, hook scripts, CLI dispatchers,
# hooks in other agents' configs, and on the Macs the app (zapped) and its tap go here.
if command -v brew >/dev/null 2>&1; then
    if brew list --cask --full-name 2>/dev/null | grep -qx 'stablyai/orca/orca'; then
        brew uninstall --zap --cask stablyai/orca/orca >/dev/null && gone "Orca (brew cask)"
    fi
    brew tap 2>/dev/null | grep -qx 'stablyai/orca' && brew untap stablyai/orca >/dev/null 2>&1 && gone "stablyai/orca tap"
fi
for dir in "$HOME/.pi/agent/extensions" "$HOME/.omp/agent/extensions"; do
    for f in "$dir"/orca-*.ts; do
        [ -f "$f" ] && grep -q '@orca-managed-pi-extension' "$f" && rm -f "$f" && gone "$f"
    done
done
for p in "$HOME/.config/opencode/plugins/orca-opencode-status.js" "$HOME/.config/opencode/plugins/orca-opencode-status-tui" "$HOME/.orca" "$HOME/.local/bin/orca-setup"; do
    [ -e "$p" ] && rm -rf "$p" && gone "$p"
done
for p in "$HOME/.local/bin/orca" "$HOME/.local/bin/orca-ide" /usr/local/bin/orca /usr/local/bin/orca-ide /opt/homebrew/bin/orca; do
    if [ -L "$p" ]; then
        case $(readlink "$p") in
            */Orca/*|*Orca.app*) if rm -f "$p" 2>/dev/null; then gone "$p"; else echo "retired: remove $p by hand" >&2; fi ;;
        esac
    elif [ -f "$p" ] && grep -q -e 'orca-serve-bare-orca-dispatcher' -e 'Orca.app' -e '/opt/Orca/' "$p" 2>/dev/null; then
        if rm -f "$p" 2>/dev/null; then gone "$p"; else echo "retired: remove $p by hand" >&2; fi
    fi
done
for f in "$HOME/.gemini/settings.json" "$HOME/.factory/settings.json" "$HOME/.cursor/hooks.json" "$HOME/.config/devin/config.json"; do
    [ -f "$f" ] && grep -q -e ORCA_AGENT_HOOK_ -e orca-agent-hook-form "$f" || continue
    python3 - "$f" <<'PY' && gone "Orca hooks in $f"
import json, os, sys
path = sys.argv[1]
d = json.load(open(path))
ours = lambda s: isinstance(s, str) and ("ORCA_AGENT_HOOK_" in s or "orca-agent-hook-form" in s)
hooks = d.get("hooks")
if isinstance(hooks, dict):
    for event in list(hooks):
        kept = []
        for g in hooks[event]:
            if isinstance(g, dict) and isinstance(g.get("hooks"), list):
                g = dict(g, hooks=[h for h in g["hooks"] if not ours(h.get("command"))])
                if g["hooks"]:
                    kept.append(g)
            elif not (isinstance(g, dict) and ours(g.get("command"))):
                kept.append(g)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        del d["hooks"]
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
os.replace(tmp, path)
PY
done
if [ "$(uname)" = Darwin ]; then
    [ -d "$HOME/.config/orca" ] && rm -rf "$HOME/.config/orca" && gone "~/.config/orca"
    rmdir "$HOME/orca/workspaces" "$HOME/orca" 2>/dev/null && gone "~/orca (empty)"
fi

# tmux-agents, retired 2026-10-20: herdr replaced tmux for agents. Its Claude Code and Codex
# hooks are purged by DENY in lib/agent_settings.py; the archive, its compatibility and
# opencode links (its pi checkout goes with the pi-packages exact set), and the Mac's remote-notification receiver go here.
link="$HOME/.config/opencode/plugins/tmux-agents"
[ -L "$link" ] && rm -f "$link" && gone "$link"
link="$HOME/.local/share/plugins/tmux-agents"
[ -L "$link" ] && rm -f "$link" && gone "$link"
# The archive is chezmoi's copy; a Git checkout there would be local work, so it stays.
d="$HOME/.tmux/plugins/tmux-agents"
[ -d "$d" ] && [ ! -e "$d/.git" ] && rm -rf "$d" && gone "$d"
# 2026-10-31: anthropic-billing-guard (repo deleted; its pi checkout goes with the pi-packages
# exact set). Extra usage is off on the Claude account instead. Its archive and opencode link
# are .chezmoiremove entries.
f="${XDG_STATE_HOME:-$HOME/.local/state}/anthropic-extra-usage.log"
[ -f "$f" ] && rm -f "$f" && gone "$f"
plist="$HOME/Library/LaunchAgents/com.spencerboucher.claude-notify.plist"
if [ -f "$plist" ]; then
    launchctl bootout "gui/$(id -u)/com.spencerboucher.claude-notify" >/dev/null 2>&1
    rm -f "$plist" "$HOME/.local/state/claude-notify.sock" && gone "claude-notify LaunchAgent"
fi

# 2026-10-30: retired Claude plugin ports, formerly deployed as chezmoi archives.
# Keep symlinks and Git checkouts: those may contain local work, not managed archives.
for plugin in claude-auto-effort claude-cache-guard claude-marimo claude-prose-width claude-tool-gate; do
    d="$HOME/.local/share/plugins/$plugin"
    if [ -d "$d" ] && [ ! -L "$d" ] && [ ! -e "$d/.git" ] && [ ! -L "$d/.git" ]; then
        rm -rf "$d" || return 1
        gone "$d"
    fi
done

# Claude Code plugins and marketplaces no longer used. (Linear stays, installed at project
# scope in the projects that use it.)
if command -v claude >/dev/null 2>&1; then
    for plugin in superwhisper@superwhisper; do
        grep -q "\"$plugin\"" "$HOME/.claude/plugins/installed_plugins.json" 2>/dev/null &&
            claude plugin uninstall "$plugin" >/dev/null 2>&1 && gone "Claude plugin $plugin"
    done
    for market in superwhisper beads-marketplace; do
        grep -q "\"$market\"" "$HOME/.claude/plugins/known_marketplaces.json" 2>/dev/null &&
            claude plugin marketplace remove "$market" >/dev/null 2>&1 && gone "Claude marketplace $market"
    done
fi

# ~/.local/bin/worktree, opencode's /worktree front end to it, and the symlinks it kept under herdr's worktree root:
# each harness now creates <repo>/.worktrees checkouts itself (docs/agents.md
# "Worktrees"). Only links go; a real directory there holds checkouts.
[ -e "$HOME/.local/bin/worktree" ] && rm -f "$HOME/.local/bin/worktree" && gone "~/.local/bin/worktree"
[ -e "$HOME/.config/opencode/commands/worktree.md" ] && rm -f "$HOME/.config/opencode/commands/worktree.md" && gone "opencode /worktree"
if [ -d "$HOME/.herdr/worktrees" ]; then
    for link in "$HOME"/.herdr/worktrees/*; do
        [ -L "$link" ] && rm -f "$link" && gone "herdr worktree link ${link##*/}"
    done
fi
{{- if hasPrefix "mac-" .host }}

# Claude Code's native installer, left over from before the claude-code@latest cask;
# the cask comes first on PATH, so the native copy only goes stale.
if [ -x /opt/homebrew/bin/claude ] && [ -L "$HOME/.local/bin/claude" ] &&
    case $(readlink "$HOME/.local/bin/claude") in "$HOME"/.local/share/claude/*) true ;; *) false ;; esac; then
    rm -f "$HOME/.local/bin/claude" && rm -rf "$HOME/.local/share/claude" && gone "native Claude Code install"
fi

# Secure Enclave SSH identity via ssh-keychain.dylib, tried 2026-10-20 and replaced by
# Bitwarden's SSH agent: Apple's Touch ID prompt cannot say what is asking, and every new
# connection asked. The identity itself (sc_auth) is deleted by hand.
plist="$HOME/Library/LaunchAgents/com.justmytwospence.ssh-enclave.plist"
if [ -f "$plist" ]; then
    launchctl bootout "gui/$(id -u)/com.justmytwospence.ssh-enclave" >/dev/null 2>&1
    rm -f "$plist" "$HOME/Library/Logs/ssh-enclave.log" && gone "ssh-enclave LaunchAgent"
fi
[ -e "$HOME/.ssh/config.d/secure-enclave" ] && rm -f "$HOME/.ssh/config.d/secure-enclave" && gone "~/.ssh/config.d/secure-enclave"

# 2026-12-12: zellij-appearance, a LaunchAgent that set every Zellij session to macOS's
# light/dark theme because Zellij.app does not report it. Dropped to wait for upstream
# (zellij-org/zellij#5921, #5911; docs/zellij.md "Colors").
plist="$HOME/Library/LaunchAgents/com.spencerboucher.zellij-appearance.plist"
if [ -f "$plist" ] || launchctl print "gui/$(id -u)/com.spencerboucher.zellij-appearance" >/dev/null 2>&1; then
    launchctl bootout "gui/$(id -u)/com.spencerboucher.zellij-appearance" >/dev/null 2>&1
    rm -f "$plist" "$HOME/Library/Logs/zellij-appearance.log" && gone "zellij-appearance LaunchAgent"
fi
{{- end }}

{{- if eq .host "nuc" }}

# herdr-homelab.service: the NUC's herdr was the `homelab` session until 2026-10-13; the
# default session runs under herdr.service now. Disabled and removed, never stopped here:
# stopping a running server ends its panes, so the move itself is done by hand.
unit="$HOME/.config/systemd/user/herdr-homelab.service"
if [ -f "$unit" ]; then
    systemctl --user disable herdr-homelab.service >/dev/null 2>&1
    rm -f "$unit" "$HOME/.config/systemd/user/default.target.wants/herdr-homelab.service"
    systemctl --user daemon-reload
    gone "herdr-homelab.service"
fi

# droidtty: tried 2026-10-13 and dropped for Paseo and herdr-web-ui.
unit="$HOME/.config/systemd/user/droidtty.service"
if [ -f "$unit" ]; then
    systemctl --user disable --now droidtty.service >/dev/null 2>&1
    rm -f "$unit" "$HOME/.config/systemd/user/default.target.wants/droidtty.service"
    systemctl --user daemon-reload
    gone "droidtty.service"
fi
command -v droidtty-cli >/dev/null 2>&1 && npm uninstall -g @droidtty/cli >/dev/null 2>&1 && gone "droidtty-cli"
rm -rf "$HOME/.config/droidtty"

# llm-window-prime, renamed defenestrator on 2026-10-24: its units, scripts and pending
# booking go; its state and optional env file move to the new names, and the new timer
# takes over (the files are already written when this runs).
units="$HOME/.config/systemd/user"
old=0
[ -e "$units/llm-window-prime.timer" ] || [ -L "$units/timers.target.wants/llm-window-prime.timer" ] && old=1
[ "$old" = 1 ] && systemctl --user stop llm-window-prime.timer llm-window-prime-next.timer llm-window-prime.service >/dev/null 2>&1
if [ -d "$HOME/.local/state/llm-window-prime" ] && [ ! -e "$HOME/.local/state/defenestrator" ]; then
    rm -f "$HOME/.local/state/llm-window-prime/next"
    mv "$HOME/.local/state/llm-window-prime" "$HOME/.local/state/defenestrator" && gone "~/.local/state/llm-window-prime (now defenestrator)"
fi
if [ -e "$HOME/.config/llm-window-prime.env" ] && [ ! -e "$HOME/.config/defenestrator.env" ]; then
    mv "$HOME/.config/llm-window-prime.env" "$HOME/.config/defenestrator.env" && gone "~/.config/llm-window-prime.env (now defenestrator.env)"
fi
if [ "$old" = 1 ]; then
    rm -f "$units/llm-window-prime.timer" "$units/llm-window-prime.service" "$units/timers.target.wants/llm-window-prime.timer" \
        "$HOME/.local/bin/llm-window-prime" "$HOME/.local/bin/llm-window-plan"
    systemctl --user daemon-reload
    gone "llm-window-prime"
fi

# The defenestrator moved to a homelab docker stack on 2026-10-29 (justmytwospence/defenestrator,
# docs/agents.md): its timers, units and scripts go. The state in ~/.local/state/defenestrator
# is left alone (the stack's ./data/state was synced from it).
units="$HOME/.config/systemd/user"
if [ -e "$units/defenestrator.timer" ] || [ -L "$units/timers.target.wants/defenestrator.timer" ] || [ -e "$HOME/.local/bin/defenestrator" ]; then
    systemctl --user disable --now defenestrator.timer defenestrator-next.timer >/dev/null 2>&1
    systemctl --user stop defenestrator.service >/dev/null 2>&1
    rm -f "$units/defenestrator.timer" "$units/defenestrator.service" "$units/timers.target.wants/defenestrator.timer" \
        "$HOME/.local/bin/defenestrator" "$HOME/.local/bin/defenestrator-plan"
    systemctl --user daemon-reload
    gone "defenestrator systemd units (now a homelab docker stack)"
fi
{{- end }}

# Chezmoi and the native tools now own plugin/skill deployment. Remove only the
# retired manager commands and manifest, not any installation directories.
for retired in "$HOME/.local/bin/plugins" "$HOME/.local/bin/skills-install" "$HOME/.config/plugins/pins"; do
    if [ -f "$retired" ]; then
        rm -f "$retired"
        gone "$retired"
    fi
done
# The skills CLI no longer owns these global directories. Preserve other
# registrations, but remove these stale entries from its local lock file.
lock="$HOME/.agents/.skill-lock.json"
if [ -f "$lock" ]; then
    python3 - "$lock" <<'PY'
import json, os, sys
path = sys.argv[1]
with open(path) as handle:
    data = json.load(handle)
changed = False
for name in ("find-skills", "tmux", "vercel-cli", "orca-cli", "orchestration"):
    if name in data.get("skills", {}):
        del data["skills"][name]
        changed = True
if changed:
    temporary = path + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    os.replace(temporary, path)
PY
fi
# 2026-11-09: retire plan-to-Obsidian auto-save
python3 -B - "$HOME/.pi/agent/pi-plan-mode.json" <<'PY' || return 1
import json, os, sys
path = sys.argv[1]
try:
    with open(path) as handle:
        data = json.load(handle)
except FileNotFoundError:
    sys.exit(0)
if not isinstance(data, dict):
    sys.exit(0)
command = data.get("planCompleteCommand")
if not isinstance(command, list) or not any(
    isinstance(arg, str) and os.path.basename(arg) == "save-plan-to-obsidian.sh"
    for arg in command
):
    sys.exit(0)
del data["planCompleteCommand"]
temporary = path + ".tmp"
with open(temporary, "w") as handle:
    json.dump(data, handle, indent=2, ensure_ascii=False)
    handle.write("\n")
os.chmod(temporary, os.stat(path).st_mode & 0o777)
os.replace(temporary, path)
print("retired: plan-to-Obsidian auto-save command")
PY

# 2026-11-30: retire only the seeded personal Google scout defaults.
python3 -B - "$HOME/.pi/agent/pi-plan-mode.json" <<'PY' || return 1
import json, os, stat, sys, tempfile
path = sys.argv[1]
try:
    with open(path) as handle:
        data = json.load(handle)
except FileNotFoundError:
    sys.exit(0)
mapping = data.get("scoutModelMap") if isinstance(data, dict) else None
if not isinstance(mapping, dict):
    sys.exit(0)
value = "google/antigravity-gemini-4-hydrogen:medium"
changed = False
for model in ("google/antigravity-gemini-4-carbon", "google/antigravity-gemini-4-neon"):
    if mapping.get(model) == value:
        del mapping[model]
        changed = True
if changed:
    fd, temporary = tempfile.mkstemp(prefix=".plan-mode-", dir=os.path.dirname(path))
    try:
        os.fchmod(fd, stat.S_IMODE(os.stat(path).st_mode))
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print("retired: personal Google scout defaults")
PY

# 2026-10-30: obsolete plan-mode implementation defaults. Live settings win the
# seed_defaults merge, so remove only these exact old strings, not user choices
# (including empty/new list overrides). Keep the map itself and unrelated settings.
python3 -B - "$HOME/.pi/agent/pi-plan-mode.json" <<'PY' || return 1
import json, os, sys
path = sys.argv[1]
try:
    with open(path) as handle:
        data = json.load(handle)
except FileNotFoundError:
    sys.exit(0)
mapping = data.get("implementationModelMap") if isinstance(data, dict) else None
if not isinstance(mapping, dict):
    sys.exit(0)
legacy = {
    "anthropic/claude-fable-5-1": "anthropic/claude-opus-5-5:high",
    "anthropic/claude-opus-5-5": "anthropic/claude-sonnet-5-5:high",
    "openai-codex/gpt-6-astra": "openai-codex/gpt-6.1-terra:high",
    "openai-codex/gpt-6.1-sol": "openai-codex/gpt-6.1-terra:high",
}
changed = False
for model, value in legacy.items():
    if mapping.get(model) == value:
        del mapping[model]
        changed = True
if changed:
    temporary = path + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.chmod(temporary, os.stat(path).st_mode & 0o777)
    os.replace(temporary, path)
    print("retired: legacy plan-mode implementation model defaults")
PY
# 2026-10-31: pi's openai-codex provider is "OpenAI Codex (legacy)", superseded by
# Sign in with ChatGPT on the openai provider (same subscription, same model ids).
# Move plan-mode model references to openai/; on a key collision the live legacy
# value wins over the seeded default.
python3 -B - "$HOME/.pi/agent/pi-plan-mode.json" <<'PY' || return 1
import json, os, sys
path = sys.argv[1]
try:
    with open(path) as handle:
        data = json.load(handle)
except FileNotFoundError:
    sys.exit(0)
if not isinstance(data, dict):
    sys.exit(0)
old, new = "openai-codex/", "openai/"
def move(value):
    return new + value[len(old):] if isinstance(value, str) and value.startswith(old) else value
changed = False
planners = data.get("planners")
if isinstance(planners, list):
    moved = [move(p) for p in planners]
    if moved != planners:
        data["planners"] = list(dict.fromkeys(moved))
        changed = True
for name in ("scoutModelMap", "implementationModelMap"):
    mapping = data.get(name)
    if not isinstance(mapping, dict):
        continue
    out = {}
    for key, value in mapping.items():
        if key.startswith(old):
            continue
        out[key] = move(value)
    for key, value in mapping.items():
        if key.startswith(old):
            out[move(key)] = move(value)
    if out != mapping:
        data[name] = out
        changed = True
if changed:
    temporary = path + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.chmod(temporary, os.stat(path).st_mode & 0o777)
    os.replace(temporary, path)
    print("retired: openai-codex plan-mode models (now openai/)")
PY

# Heeler: native uninstall (all running local sessions), marked SSH keys, then
# config/state/helper. Fail apply on errors so chezmoi retries, unlike older
# best-effort entries here. No direct edits to Herdr installations or registry.
python3 {{ joinPath .chezmoi.sourceDir "lib/retire_heeler.py" | quote }} || return 1

# Herdr-owned installs no longer need the unused compatibility links. Keep any
# real directories: those may contain local work from an older installation.
for repo in agentbox Heeler herdr-file-viewer herdr-git-status herdr-agentbox; do
    link="$HOME/.local/share/plugins/$repo"
    if [ -L "$link" ]; then
        case $(readlink "$link") in
            "$HOME"/.config/herdr/plugins/*) rm "$link"; gone "$link" ;;
        esac
    fi
done

# 2026-10-28: hold-done retired for herdr's priority sort plus focus_agent (Alt-1). The plugin
# itself, and the old herdr-git-status and herdr-undo installs, go through the herdr-plugins
# exact set; its leftover config and the state dir its manual runs used go here.
for d in "$HOME/.config/herdr/plugins/config/hold-done" "$HOME/.local/state/herdr-hold-done"; do
    [ -d "$d" ] && rm -rf "$d" && gone "$d"
done

# Sphinx (understanding checks on git push), tried twice on the Macs. Its own uninstall
# first: it unsets core.hooksPath only while that still points at its hooks, and removes
# its Git hooks and Pi extension (and the Claude/Codex/OpenCode entries of the first try),
# keeping anything edited. Then the package, its state, and the git wrapper that sent Pi's
# pushes to its Pi dialogs.
if command -v sphinx >/dev/null 2>&1; then
    (cd / && sphinx uninstall) && gone "sphinx integrations"
    npm uninstall -g sphinx-understand >/dev/null 2>&1 && gone "sphinx-understand (npm)"
fi
[ -d "$HOME/.config/sphinx" ] && ! command -v sphinx >/dev/null 2>&1 && rm -rf "$HOME/.config/sphinx" && gone "~/.config/sphinx"
[ -d "$HOME/.local/libexec/sphinx-pi" ] && rm -rf "$HOME/.local/libexec/sphinx-pi" && gone "~/.local/libexec/sphinx-pi"

# 2026-11-06: retired Zinit plugins no longer loaded by .zshrc.
zinit_plugins="${XDG_DATA_HOME:-$HOME/.local/share}/zinit/plugins"
for plugin in \
    Aloxaf---fzf-tab \
    chriskempson---base16-shell \
    matheusml---zsh-ai \
    starship---starship \
    termoshtt---zaw-systemd \
    zdharma-continuum---null \
    zsh-users---zaw \
    zsh-users---zsh-autosuggestions; do
    if [ -d "$zinit_plugins/$plugin" ]; then
        rm -rf "$zinit_plugins/$plugin" || return 1
        gone "zinit plugin $plugin"
    fi
done
{{- if has .host .agentDirs.hosts }}

# The dotfiles checkout moved from ~/dotfiles to ~/Projects/dotfiles on 2026-10-22. The
# per-project grants and Codex trust only ever gain entries, so the old path's stay behind.
if [ ! -e "$HOME/dotfiles" ] && grep -qsF -e "$HOME/dotfiles" -e "~/dotfiles/" "$HOME/.codex/config.toml" "$HOME"/Projects/*/.claude/settings.local.json "$HOME"/Projects/*/.opencode/opencode.jsonc; then
    python3 -B - {{ joinPath .chezmoi.sourceDir "lib" | quote }} "$HOME/dotfiles" <<'PY' || return 1
import sys
sys.path.insert(0, sys.argv[1])
import agent_dirs
for path in agent_dirs.drop_root(sys.argv[2]):
    print("retired: ~/dotfiles grants in %s" % path)
PY
fi
{{- end }}
{{- if has .host (list "nuc" "agentbox-box") }}

# OpenCode 1 (opencode-ai) owns the same `opencode` binary as OpenCode 2 (@opencode/cli).
if [ -d "$(npm root -g 2>/dev/null)/opencode-ai" ]; then
    npm uninstall -g opencode-ai >/dev/null && gone "opencode-ai (npm)"
fi
# 2026-10-30: the global CLIs moved from npm to pnpm (linux.json "pnpm"), whose exact-version
# cooldown exemptions npm lacks. linux-tools reinstalls each one with pnpm after this, into
# the same ~/.local/bin.
npm_root=$(npm root -g 2>/dev/null || true)
for pkg in pi-acp @openai/codex @opencode/cli @getpaseo/cli vercel; do
    [ -n "$npm_root" ] && [ -d "$npm_root/$pkg" ] && npm uninstall -g "$pkg" >/dev/null 2>&1 && gone "$pkg (npm, now pnpm)"
done
hash -r
# Stand-ins from the old box bootstrap; the release binaries now provide these names.
for b in bat fd; do
    [[ -L $HOME/.local/bin/$b && $(readlink "$HOME/.local/bin/$b") == /usr/bin/* ]] && rm -f "$HOME/.local/bin/$b" && gone "~/.local/bin/$b"
done
{{- end }}
{{- if eq .host "agentbox-box" }}

# 2026-10-26: no Slack in a box; sessions stay on the Macs and the NUC. AgentBox also seeds
# the Mac's ~/.agents skills into every box, so the skill is removed here on each start.
for p in .local/bin/slackcli .local/bin/slack-agent .agents/skills/slackcli; do
    [ -e "$HOME/$p" ] && rm -rf "${HOME:?}/$p" && gone "~/$p"
done
{{- end }}

# 2026-11-17: converge stamps, replaced by chezmoi's run_onchange_ state. The three that
# adopt a running service (aac-touchid, rex-tunnel, tor-client) delete their
# own stamp through `adopted`.
for f in brew-bundle herdr-stale-server paseo rex-config rex-unit; do
    [ -f "$HOME/.local/state/dotfiles/converge/$f" ] && rm -f "$HOME/.local/state/dotfiles/converge/$f" && gone "converge stamp $f"
done
rmdir "$HOME/.local/state/dotfiles/converge" "$HOME/.local/state/dotfiles" 2>/dev/null || true

# 2026-11-23: corepack's pnpm and pnpx shims in nvm's node versions. nvm's default bin comes
# before Homebrew on PATH (dot_zshenv.tmpl), so an old corepack (0.29 in node 23.1) shadowed
# Homebrew's pnpm, the projects' package manager (dot_Brewfile.tmpl), and failed on pnpm 12,
# whose package has no bin/pnpm.cjs. corepack itself and its yarn shims stay.
for shim in "$HOME"/.nvm/versions/node/*/bin/pnpm "$HOME"/.nvm/versions/node/*/bin/pnpx; do
    [ -L "$shim" ] || continue
    case $(readlink "$shim") in
        *corepack/dist/*) rm -f "$shim" && gone "$shim" ;;
    esac
done
# 2026-12-05: lazy.nvim's vim-pencil checkout. Neovim now keeps vim-plug's runtimepath
# (dot_config/nvim/init.lua), so pencil installs once, through vim-plug, for both editors.
lazy_pencil="${XDG_DATA_HOME:-$HOME/.local/share}/nvim/lazy/vim-pencil"
if [ -d "$lazy_pencil" ]; then
    rm -rf "$lazy_pencil" && gone "$lazy_pencil"
fi
# 2026-12-05: vim-plug checkouts for code-execution and IDE plugins dropped from ~/.vimrc
# (jedi-vim, vim-slime, vim-lua-ftplugin and its vim-misc). vim-plug never removes them.
for plugin in jedi-vim vim-slime vim-lua-ftplugin vim-misc; do
    if [ -d "$HOME/.vim/plugins/$plugin" ]; then
        rm -rf "${HOME:?}/.vim/plugins/$plugin" && gone "~/.vim/plugins/$plugin"
    fi
done
# 2026-12-05: Clojure and Scala plugins and the deprecated vim-oblique (with its
# vim-pseudocl) dropped from ~/.vimrc; zen-mode.nvim replaced by goyo.vim in Neovim.
for plugin in vim-scala vim-clojure-static vim-sexp vim-sexp-mappings-for-regular-people \
        rainbow_parentheses.vim vim-oblique vim-pseudocl; do
    if [ -d "$HOME/.vim/plugins/$plugin" ]; then
        rm -rf "${HOME:?}/.vim/plugins/$plugin" && gone "~/.vim/plugins/$plugin"
    fi
done
lazy_zen="${XDG_DATA_HOME:-$HOME/.local/share}/nvim/lazy/zen-mode.nvim"
if [ -d "$lazy_zen" ]; then
    rm -rf "$lazy_zen" && gone "$lazy_zen"
fi
# 2026-12-07: the single clone of justmytwospence/raycast-extensions the custom Raycast extensions
# were built from. Each is now exported from its own repository's pinned revision into
# ~/.cache/raycast-extensions/build (converge/raycast.sh).
if [ -d "$HOME/.cache/raycast-extensions/src" ]; then
    rm -rf "$HOME/.cache/raycast-extensions/src" && gone "~/.cache/raycast-extensions/src"
fi
# 2026-12-17: herdr's worktree-reaper plugin: PiFi removes landed worktrees itself (pifi#49).
# Dropping its pin also uninstalls it (25-herdr-plugins); this covers a host whose plugin outlived
# that, and its state and config directories.
if command -v herdr >/dev/null 2>&1 && herdr plugin list 2>/dev/null | grep -q '^- worktree-reaper '; then
    herdr plugin uninstall worktree-reaper >/dev/null && gone "herdr plugin worktree-reaper"
fi
for reaper_dir in "$HOME/.local/state/herdr/plugins/worktree-reaper" "$HOME/.config/herdr/plugins/config/worktree-reaper"; do
    if [ -e "$reaper_dir" ]; then
        rm -rf "$reaper_dir" && gone "$reaper_dir"
    fi
done
# 2026-12-17: agent-shoulder's per-project Chrome profiles: every project now shares
# profiles/agent. A profile whose Chrome still runs (its SingletonLock names a live pid) is left
# for a later run; agent-shoulder never starts one again.
shoulder_profiles="$HOME/Library/Application Support/Agent Shoulder/profiles"
for old_profile in "$shoulder_profiles"/project-* "$shoulder_profiles"/repo-*; do
    [ -d "$old_profile" ] && [ ! -L "$old_profile" ] || continue
    old_lock=$(readlink "$old_profile/SingletonLock" 2>/dev/null || true)
    old_pid=${old_lock##*-}
    if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
        continue
    fi
    rm -rf "$old_profile" && gone "$old_profile"
done
# 2026-12-20: per-repo MCP overrides the retired 80-project-mcp step generated. Servers are user
# scope now and a repo's own are committed, so the untracked pi, Codex, opencode and Antigravity
# files it wrote (and their .git/info/exclude and .worktreeinclude lines) go. Only untracked files
# are touched, and only the entries it wrote.
python3 -B - "$HOME/Projects" <<'PY' || return 1
import glob, json, os, re, subprocess, sys

root = sys.argv[1]
GENERATED = ("/.pi/mcp.json", "/.codex/config.toml", "/.opencode/opencode.jsonc", "/.agents/mcp_config.json")
HEADER = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(#.*)?$")


def say(path):
    print("retired: " + path)


def untracked(checkout, rel):
    if not os.path.isdir(os.path.join(checkout, ".git")) and not os.path.isfile(os.path.join(checkout, ".git")):
        return True
    return subprocess.run(["git", "-C", checkout, "ls-files", "--error-unmatch", rel],
                          capture_output=True).returncode != 0


def load(path, jsonc=False):
    try:
        text = open(path).read()
        if jsonc:
            text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
        data = json.loads(text)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save(path, data):
    with open(path, "w") as handle:
        handle.write(json.dumps(data, indent=2) + "\n")
    say(path)


def drop_empty_toml_tables(text):
    """Remove each [mcp_servers.<name>] table whose only non-comment line is `enabled = true`."""
    blocks, current = [], (None, [])
    for line in text.splitlines():
        match = HEADER.match(line)
        if match and not line.lstrip().startswith("#"):
            blocks.append(current)
            current = (match.group(1).strip(), [line])
        else:
            current[1].append(line)
    blocks.append(current)
    out = []
    for name, body in blocks:
        if name and name.startswith("mcp_servers.") and name.count(".") == 1:
            lines = [l.strip() for l in body[1:] if l.strip() and not l.strip().startswith("#")]
            if lines == ["enabled = true"]:
                continue
        out.extend(body)
    if out == text.splitlines():
        return text
    result = "\n".join(out).strip("\n")
    return result + "\n" if result else ""


def clean_lines(path, drop):
    """Remove the exact lines in `drop` from a text file; delete the file when none is left."""
    try:
        lines = open(path).read().splitlines()
    except OSError:
        return
    kept = [l for l in lines if l not in drop]
    if kept == lines:
        return
    if any(l.strip() for l in kept) or path.endswith("/exclude"):
        with open(path, "w") as handle:
            handle.write("".join(l + "\n" for l in kept))
    else:
        os.remove(path)
    say(path)


checkouts = [root]
for repo in sorted(glob.glob(os.path.join(root, "*"))):
    if os.path.isdir(os.path.join(repo, ".git")):
        checkouts.append(repo)
        checkouts.extend(sorted(glob.glob(os.path.join(repo, ".worktrees", "*"))))

for checkout in checkouts:
    rel = ".pi/mcp.json"
    path = os.path.join(checkout, rel)
    if os.path.isfile(path) and untracked(checkout, rel):
        data = load(path)
        servers = (data or {}).get("mcpServers")
        if isinstance(servers, dict):
            kept = {n: e for n, e in servers.items()
                    if not (e == {"enabled": True} or (isinstance(e, dict) and "mirroredFrom" in e))}
            if kept != servers:
                data["mcpServers"] = kept
                if not kept and set(data) == {"mcpServers"}:
                    os.remove(path)
                    say(path)
                else:
                    save(path, data)
    rel = ".codex/config.toml"
    path = os.path.join(checkout, rel)
    if os.path.isfile(path) and untracked(checkout, rel):
        text = open(path).read()
        new = drop_empty_toml_tables(text)
        if new != text:
            if new.strip():
                with open(path, "w") as handle:
                    handle.write(new)
            else:
                os.remove(path)
            say(path)
    rel = ".opencode/opencode.jsonc"
    path = os.path.join(checkout, rel)
    if os.path.isfile(path) and untracked(checkout, rel):
        data = load(path, jsonc=True)
        servers = (data or {}).get("mcp")
        if isinstance(servers, dict):
            kept = {n: e for n, e in servers.items() if e != {"enabled": True}}
            if kept != servers:
                if kept:
                    data["mcp"] = kept
                else:
                    del data["mcp"]
                if data:
                    save(path, data)
                else:
                    os.remove(path)
                    say(path)
    rel = ".agents/mcp_config.json"
    path = os.path.join(checkout, rel)
    if os.path.isfile(path) and untracked(checkout, rel):
        os.remove(path)
        say(path)
    # Only a main checkout has .git/info (a worktree shares it).
    if os.path.isdir(os.path.join(checkout, ".git")):
        clean_lines(os.path.join(checkout, ".git", "info", "exclude"), set(GENERATED) | {"/.worktreeinclude"})
        include = os.path.join(checkout, ".worktreeinclude")
        if os.path.isfile(include) and untracked(checkout, ".worktreeinclude"):
            clean_lines(include, set(GENERATED))
PY
return 0
}
run converge_retired
