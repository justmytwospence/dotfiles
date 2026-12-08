{{- if hasPrefix "mac-" .host }}
{{- $tree := .chezmoi.workingTree }}
# Custom Raycast extensions (.chezmoidata/raycast.json, docs/raycast.md), each built from a
# pinned revision of the repository that owns it, never from a development checkout: an entry
# with a repo is a commit of that repo, one without is a directory of this repository's
# committed tree (the deploy checkout, clean main). The revision is exported with
# `git archive` into ~/.cache/raycast-extensions/build/<name> and imported with Raycast's own
# `ray develop`, which leaves an extension installed when it exits. A stamp in
# ~/.local/state/raycast-extensions records the revision each was built from.
# Store extensions, preferences, aliases and quicklinks cannot be written; raycast-setup
# reports them.
converge_raycast_extensions() {
    local cache="$HOME/.cache/raycast-extensions" state="$HOME/.local/state/raycast-extensions"
    local ext="$HOME/.config/raycast/extensions" i name ref todo=() rc=0 nvm_sh
    local names=() repos=() refs=() paths=()
{{- range .raycast.customExtensions.extensions }}
{{- if hasKey . "repo" }}
    names+=({{ .name | quote }}); repos+=({{ .repo | quote }}); refs+=({{ .ref | quote }}); paths+=({{ .path | quote }})
{{- else }}
{{- $ref := output "git" "-C" $tree "ls-tree" "-d" "HEAD" .path | regexFind "[0-9a-f]{40}" }}
    names+=({{ .name | quote }}); repos+=(""); refs+=({{ $ref | quote }}); paths+=({{ .path | quote }})
{{- end }}
{{- end }}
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
    # Exports the pinned revision of extension $i into $cache/build/<name>.
    raycast_export() {
        local name=${names[$1]} repo=${repos[$1]} ref=${refs[$1]} path=${paths[$1]} git_dir treeish
        if [ -z "$repo" ]; then
            [ -n "$ref" ] || { echo "$path is not in this repository's committed tree" >&2; return 1; }
            git_dir={{ $tree | quote }} treeish=$ref
        else
            git_dir="$cache/repos/$name" treeish="$ref:$path"
            if [ ! -d "$git_dir/.git" ]; then
                mkdir -p "$cache/repos" && git clone --quiet --no-checkout --filter=blob:none "$repo" "$git_dir" || return 1
            fi
            git -C "$git_dir" cat-file -e "$ref^{commit}" 2>/dev/null || git -C "$git_dir" fetch --quiet origin \
                || return 1
            # A pin on a branch that was rewritten since is still fetched by its hash.
            git -C "$git_dir" cat-file -e "$ref^{commit}" 2>/dev/null || git -C "$git_dir" fetch --quiet origin "$ref" \
                || return 1
        fi
        rm -rf "${cache:?}/build/$name" && mkdir -p "$cache/build/$name" || return 1
        git -C "$git_dir" archive --format=tar -o "$cache/build/$name.tar" "$treeish" || return 1
        tar -xf "$cache/build/$name.tar" -C "$cache/build/$name" || return 1
        rm -f "$cache/build/$name.tar"
    }
    for ((i = 0; i < ${#names[@]}; i++)); do
        name=${names[$i]}
        [ -f "$ext/$name/package.json" ] && [ -n "${refs[$i]}" ] \
            && [ "$(cat "$state/$name" 2>/dev/null)" = "${refs[$i]}" ] || todo+=("$i")
    done
    ((${#todo[@]})) || return 0
    open -Ra Raycast 2>/dev/null || { echo "Raycast is not installed (Brewfile)" >&2; return 1; }
    for nvm_sh in "$HOME/.nvm/nvm.sh" /opt/homebrew/opt/nvm/nvm.sh; do
        [ -s "$nvm_sh" ] && { export NVM_DIR="$HOME/.nvm"; . "$nvm_sh" >/dev/null 2>&1; nvm use --silent default >/dev/null 2>&1; break; }
    done
    have npm || { echo "npm is required to build the Raycast extensions" >&2; return 1; }
    pgrep -xq Raycast || { open -g -a Raycast && sleep 5; }
    mkdir -p "$state"
    for i in "${todo[@]}"; do
        name=${names[$i]} ref=${refs[$i]}
        step "raycast extension $name at ${ref:0:12}"
        if raycast_export "$i" && raycast_import "$cache/build/$name"; then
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
