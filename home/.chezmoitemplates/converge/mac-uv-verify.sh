# Shared read-only verification, also used before retiring Homebrew's uv formula.
mac_uv_signed() {
    local binary=$1 name=$2
    [ -f "$binary" ] && [ ! -L "$binary" ] && [ -x "$binary" ] &&
        codesign --verify --strict -R="anchor apple generic and identifier \"sh.astral.$name\" and certificate leaf[subject.OU] = \"{{ .macosUv.teamId }}\" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and certificate 1[field.1.2.840.113635.100.6.2.6] exists" "$binary" >/dev/null 2>&1
}

mac_uv_receipt() {
    python3 -I - "${XDG_CONFIG_HOME:-$HOME/.config}/uv/uv-receipt.json" "$HOME/.local/bin" "$1" <<'PY'
import json, sys
try:
    with open(sys.argv[1]) as f:
        receipt = json.load(f)
    source = receipt['source']
    valid = (receipt['install_prefix'] == sys.argv[2]
             and receipt['install_layout'] == 'flat'
             and sorted(receipt['binaries']) == ['uv', 'uvx']
             and source['owner'] == 'astral-sh' and source['name'] == 'uv'
             and source['app_name'] == 'uv' and source['release_type'] == 'github'
             and receipt['version'] == sys.argv[3])
    if not valid:
        sys.exit(1)
except (OSError, ValueError, TypeError, KeyError):
    sys.exit(1)
PY
}

mac_uv_ready() {
    local dir="$HOME/.local/bin" name version='' output v
    for name in uv uvx; do
        mac_uv_signed "$dir/$name" "$name" || return 1
        output=$("$dir/$name" --version) || return 1
        v=$(printf '%s\n' "$output" | awk -v n="$name" '$1 == n && $2 ~ /^[0-9]+\.[0-9]+\.[0-9]+$/ {print $2}')
        [ -n "$v" ] || return 1
        if [ -n "$version" ] && [ "$version" != "$v" ]; then return 1; fi
        version=$v
    done
    [ -n "$version" ] && mac_uv_receipt "$version"
}
