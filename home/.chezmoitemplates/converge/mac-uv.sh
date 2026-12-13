{{- if hasPrefix "mac-" .host }}
{{ includeTemplate ".chezmoitemplates/converge/mac-uv-verify.sh" . }}

converge_mac_uv() {
    local dir="$HOME/.local/bin" name version='' missing='' newer='' output v tmp checksum
    for name in uv uvx; do
        if [ -e "$dir/$name" ] || [ -L "$dir/$name" ]; then
            if ! mac_uv_signed "$dir/$name" "$name"; then
                echo "mac-uv: refusing to overwrite unrecognized $dir/$name" >&2
                return 1
            fi
            output=$("$dir/$name" --version) || { echo "mac-uv: cannot read $name version" >&2; return 1; }
            v=$(printf '%s\n' "$output" | awk -v n="$name" '$1 == n && $2 ~ /^[0-9]+\.[0-9]+\.[0-9]+$/ {print $2}')
            if [ -z "$v" ]; then echo "mac-uv: unrecognized $name version" >&2; return 1; fi
            # Never replace any newer signed binary with the bootstrap version.
            if ! python3 - "$v" '{{ .macosUv.version }}' <<'PY'
import sys
sys.exit(tuple(map(int, sys.argv[1].split('.'))) > tuple(map(int, sys.argv[2].split('.'))))
PY
            then
                newer=1
            fi
            if [ -n "$version" ] && [ "$version" != "$v" ]; then version=mismatch; else version=$v; fi
        else
            missing=1
        fi
    done
    if [ -z "$missing" ] && [ "$version" != mismatch ] && mac_uv_receipt "$version"; then return 0; fi
    if [ -n "$newer" ]; then
        echo "mac-uv: newer signed installation is incomplete or has a bad receipt; repair it without downgrading" >&2
        return 1
    fi
    tmp=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-mac-uv.XXXXXXXX") || return 1
    if ! curl -fsSL "https://github.com/astral-sh/uv/releases/download/{{ .macosUv.version }}/uv-installer.sh" -o "$tmp/installer.sh"; then
        echo "mac-uv: installer download failed" >&2; rm -rf "$tmp"; return 1
    fi
    checksum=$(shasum -a 256 "$tmp/installer.sh") || { rm -rf "$tmp"; return 1; }
    if [ "${checksum%% *}" != '{{ .macosUv.installerSha256 }}' ]; then
        echo "mac-uv: installer checksum mismatch" >&2; rm -rf "$tmp"; return 1
    fi
    step "install standalone uv {{ .macosUv.version }}"
    if ! UV_INSTALL_DIR="$dir" UV_NO_MODIFY_PATH=1 /bin/sh "$tmp/installer.sh"; then
        echo "mac-uv: installer failed" >&2; rm -rf "$tmp"; return 1
    fi
    rm -rf "$tmp" || return 1
    for name in uv uvx; do
        if ! mac_uv_signed "$dir/$name" "$name"; then
            echo "mac-uv: installed $name failed signature verification" >&2; return 1
        fi
        output=$("$dir/$name" --version) || return 1
        case "$output" in "$name {{ .macosUv.version }}"|"$name {{ .macosUv.version }} "*) ;; *) echo "mac-uv: unexpected $name version" >&2; return 1 ;; esac
    done
    if ! mac_uv_receipt '{{ .macosUv.version }}'; then
        echo "mac-uv: installer receipt is invalid; repair the standalone installation" >&2; return 1
    fi
}
run converge_mac_uv
{{- end }}
