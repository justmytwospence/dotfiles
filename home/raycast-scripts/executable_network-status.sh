#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title VPN & Tailscale Status
# @raycast.mode fullOutput
# @raycast.packageName Network
# @raycast.icon 🛡️
# @raycast.description WireGuard and Tailscale state, .lan DNS and homelab reachability (read-only)

# Toggle tunnels with the WireGuard and Tailscale extensions; this explains why something is unreachable.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
echo "== VPN services"
scutil --nc list | sed -n 's/^\* *(\([^)]*\)).*VPN ([^)]*) *"\([^"]*\)".*/  \2: \1/p'
echo
echo "== Tailscale"
if command -v tailscale >/dev/null && json=$(tailscale status --json 2>/dev/null); then
    /usr/bin/python3 -c '
import json, sys
j = json.loads(sys.argv[1])
peers = list((j.get("Peer") or {}).values())
online = [p["HostName"] for p in peers if p.get("Online")]
print("  state: %s as %s; peers online: %s" % (j["BackendState"], j["Self"]["HostName"], ", ".join(online) or "none"))
' "$json"
else
    echo "  tailscale CLI unavailable"
fi
echo
echo "== DNS resolvers"
for f in /etc/resolver/*; do echo "  ${f##*/} -> $(awk '/^nameserver/ {print $2}' "$f" | paste -sd, -)"; done
echo
echo "== Reachability"
check() {
    if /usr/bin/nc -z -G 3 "$1" "$2" 2>/dev/null; then echo "  ok    $1:$2 ($3)"; else echo "  FAIL  $1:$2 ($3)"; fi
}
check nuc.lan 22 "NUC SSH over the LAN or WireGuard"
check shipshape.spencerboucher.com 443 "homelab HTTPS (Traefik)"
check pifi.spencerboucher.com 443 "PiFi coordinator"
check github.com 443 "internet"
