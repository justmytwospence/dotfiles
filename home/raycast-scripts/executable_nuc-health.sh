#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title NUC Health
# @raycast.mode fullOutput
# @raycast.packageName NUC
# @raycast.icon 🖥️
# @raycast.description Reachability, load, memory, disk, unhealthy containers and failed units on the NUC (read-only)

# Shipshape, not this, decides about image updates; this only reads.
remote='echo "== $(hostname): up $(uptime -p | sed "s/^up //"), load $(cut -d" " -f1-3 /proc/loadavg)"
free -h | awk "/^Mem:/ {print \"memory: \" \$3 \" used of \" \$2 \", \" \$7 \" available\"}"
df -h / ~/Projects 2>/dev/null | awk "NR>1 {print \"disk \" \$6 \": \" \$5 \" used, \" \$4 \" free\"}" | sort -u
echo
running=$(docker ps -q | wc -l)
echo "== containers: $running running"
docker ps --filter health=unhealthy --format "  unhealthy: {{.Names}} ({{.Status}})"
docker ps -a --filter status=restarting --format "  restarting: {{.Names}} ({{.Status}})"
docker ps -a --filter status=exited --format "{{.Names}}\t{{.Status}}" | awk -F"\t" "\$2 !~ /Exited \\(0\\)/ {print \"  exited: \" \$1 \" (\" \$2 \")\"}" | head -15
echo
echo "== systemd"
failed=$(systemctl --failed --no-legend --plain | awk "{print \$1}"; systemctl --user --failed --no-legend --plain | awk "{print \$1 \" (user)\"}")
[ -n "$failed" ] && echo "$failed" | sed "s/^/  failed: /" || echo "  no failed units"
echo "  herdr: $(systemctl --user is-active herdr 2>/dev/null)"'
if ! out=$(ssh -o ConnectTimeout=5 -o BatchMode=yes nuc "$remote" 2>&1 | grep -v -i -e 'post-quantum' -e 'remote port forwarding' -e '^\*\*'); then
    echo "NUC unreachable over SSH (nuc.lan). Check VPN & Tailscale Status."
    echo "$out" | tail -3
    exit 1
fi
echo "$out"
