{{- if hasPrefix "mac-" .host -}}
# DNS with WireGuard and Tailscale both up. Tailscale's DNS (accept-dns) makes MagicDNS the
# primary resolver, which forwards everything else to the Wi-Fi's DNS: .lan names stop
# resolving and *.<domain> gets the public IP, so LAN-only services 404 over the tunnel.
# So Tailscale's DNS stays off and the WireGuard tunnel's resolver (the homelab Pi-hole)
# is primary while it is up, the network's own when it is down. Scoped /etc/resolver files
# keep the rest: .lan to the Pi-hole at its stable address (reachable at home through the
# router's static route and over WireGuard), the tailnet's MagicDNS suffix to Tailscale.
# macOS can still hold on to a "no such name" for nuc.lan for a day while the Pi-hole answers it,
# so that one name, at the same stable address, is also pinned in /etc/hosts.

# as_admin SCRIPT [ARG...]: run a /bin/sh script as root, asking for the password.
as_admin() {
    if [ -t 0 ]; then
        sudo /bin/sh -c "$1" vpn-dns "${@:2}"
    else
        # No terminal (e.g. run from an agent): use the macOS GUI password prompt.
        /usr/bin/osascript - "$@" <<'APPLESCRIPT'
on run argv
    set cmd to "/bin/sh -c " & quoted form of (item 1 of argv) & " vpn-dns"
    repeat with arg in rest of argv
        set cmd to cmd & " " & quoted form of (arg as text)
    end repeat
    do shell script cmd with administrator privileges
end run
APPLESCRIPT
    fi
}

resolver_file() {
    local dest=/etc/resolver/$1 entry="nameserver $2" tmp cmd rc
    [ "$(cat "$dest" 2>/dev/null)" = "$entry" ] && return 0
    tmp=$(mktemp)
    printf '%s\n' "$entry" >"$tmp"
    cmd="/bin/mkdir -p /etc/resolver && /usr/bin/install -m 0644 -o root -g wheel '$tmp' '$dest'"
    step "vpn-dns: installing $dest (admin password required)"
    as_admin "$cmd"
    rc=$?
    rm -f "$tmp"
    return $rc
}

# hosts_script check|add FILE IP: whether FILE maps nuc.lan (present, absent or conflict), or append
# the mapping. `add` looks again, as root, so a line that appeared meanwhile is not duplicated.
IFS= read -r -d '' hosts_script <<'SCRIPT' || true
set -eu
mode=$1 file=$2 ip=$3
[ -f "$file" ] && [ ! -L "$file" ] || { echo "vpn-dns: $file is not a regular file; leaving it unchanged" >&2; exit 1; }
state=$(/usr/bin/awk -v ip="$ip" '
    { sub(/#.*/, "")
      for (i = 2; i <= NF; i++) {
          name = tolower($i); sub(/\.$/, "", name)
          if (name == "nuc.lan") { if ($1 == ip) same = 1; else other = 1 }
      } }
    END { print other ? "conflict" : same ? "present" : "absent" }' "$file")
if [ "$state" = conflict ]; then
    echo "vpn-dns: conflicting nuc.lan entry in $file; leaving it unchanged" >&2
    exit 1
fi
[ "$mode" = add ] || { echo "$state"; exit 0; }
[ "$state" = absent ] || exit 0
newline=
[ -z "$(/usr/bin/tail -c 1 "$file")" ] || newline='
'
printf '%s%s nuc.lan # dotfiles: vpn-dns\n' "$newline" "$ip" >>"$file"
/usr/bin/killall -HUP mDNSResponder
SCRIPT

nuc_host_record() {
    local ip=$1 file=/etc/hosts state i
    state=$(/bin/sh -c "$hosts_script" vpn-dns check "$file" "$ip") || return 1
    [ "$state" = absent ] || return 0
    step "vpn-dns: adding nuc.lan to $file (admin password required)"
    as_admin "$hosts_script" add "$file" "$ip" || return 1
    for ((i=0; i<5; i++)); do
        dscacheutil -q host -a name nuc.lan | grep -qxF "ip_address: $ip" && return 0
        sleep 1
    done
    echo "vpn-dns: macOS still does not resolve nuc.lan to $ip" >&2
    return 1
}

converge_vpn_dns() {
    local ts suffix rc=0 nuc=172.16.255.1
    resolver_file lan "$nuc" || rc=1
    nuc_host_record "$nuc" || rc=1
    ts=$(command -v tailscale) || return $rc
    # Not logged in or not running: nothing to set; `bin/converge vpn-dns` once it is.
    suffix=$("$ts" status --json 2>/dev/null | jq -r '.MagicDNSSuffix // empty' 2>/dev/null)
    [ -n "$suffix" ] || return $rc
    if "$ts" debug prefs 2>/dev/null | jq -e '.CorpDNS' >/dev/null; then
        step "vpn-dns: turning off Tailscale DNS (accept-dns)"
        "$ts" set --accept-dns=false || rc=1
    fi
    resolver_file "$suffix" 100.100.100.100 || rc=1
    return $rc
}
run converge_vpn_dns
{{- end }}
