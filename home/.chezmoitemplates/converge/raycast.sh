{{- if hasPrefix "mac-" .host }}
{{- $r := .raycast.customExtensions }}
# Custom Raycast extensions (.chezmoidata/raycast.json, docs/raycast.md): built from a cache
# clone of their repo at the pinned ref, never from the development checkout in ~/Projects,
# and imported with Raycast's own `ray develop`, which leaves an extension installed when it
# exits. A stamp in ~/.local/state/raycast-extensions records the ref each was built from.
# Store extensions, preferences, aliases and quicklinks cannot be written; raycast-setup
# reports them.
converge_raycast_extensions() {
    local ref={{ $r.ref | quote }} repo={{ $r.repo | quote }}
    local src="$HOME/.cache/raycast-extensions/src" state="$HOME/.local/state/raycast-extensions"
    local ext="$HOME/.config/raycast/extensions" name todo=() rc=0 nvm_sh
    raycast_import() {
        local dir=$1 log pid i
        (cd "$dir" && npm ci --no-audit --no-fund --loglevel=error >/dev/null) || return 1
        log=$(mktemp)
        # Started from the extension's directory, not in a subshell, so $! is ray itself.
        cd "$dir" || return 1
        npx --no-install ray develop --non-interactive --exit-on-error >"$log" 2>&1 &
        pid=$!
        cd - >/dev/null || return 1
        for ((i = 0; i < 240; i++)); do
            grep -q 'built extension successfully' "$log" && break
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.5
        done
        # ^C is how Raycast's docs stop `ray develop`; the extension stays imported.
        kill -INT "$pid" 2>/dev/null
        wait "$pid" 2>/dev/null
        if ! grep -q 'built extension successfully' "$log"; then
            tail -20 "$log" >&2
            rm -f "$log"
            return 1
        fi
        rm -f "$log"
    }
    for name in{{ range $r.extensions }} {{ .name }}{{ end }}; do
        [ -f "$ext/$name/package.json" ] && [ "$(cat "$state/$name" 2>/dev/null)" = "$ref" ] || todo+=("$name")
    done
    ((${#todo[@]})) || return 0
    open -Ra Raycast 2>/dev/null || { echo "Raycast is not installed (Brewfile)" >&2; return 1; }
    for nvm_sh in "$HOME/.nvm/nvm.sh" /opt/homebrew/opt/nvm/nvm.sh; do
        [ -s "$nvm_sh" ] && { export NVM_DIR="$HOME/.nvm"; . "$nvm_sh" >/dev/null 2>&1; nvm use --silent default >/dev/null 2>&1; break; }
    done
    have npm || { echo "npm is required to build the Raycast extensions" >&2; return 1; }
    step "raycast extensions ${todo[*]} at ${ref:0:12}"
    if [ ! -d "$src/.git" ]; then
        mkdir -p "${src%/*}" && git clone --quiet --no-checkout "$repo" "$src" || return 1
    fi
    git -C "$src" cat-file -e "$ref^{commit}" 2>/dev/null || git -C "$src" fetch --quiet origin || return 1
    git -C "$src" checkout --quiet --force --detach "$ref" || return 1
    pgrep -xq Raycast || { open -g -a Raycast && sleep 5; }
    mkdir -p "$state"
    for name in "${todo[@]}"; do
        if raycast_import "$src/extensions/$name"; then
            printf '%s\n' "$ref" >"$state/$name"
        else
            echo "raycast extension $name failed to build or import" >&2
            rc=1
        fi
    done
    return $rc
}
run converge_raycast_extensions
{{- end }}
