#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Local Services
# @raycast.mode fullOutput
# @raycast.packageName Services
# @raycast.icon 🧩
# @raycast.description State of this Mac's own LaunchAgents and Homebrew services (read-only)

# The LaunchAgents come from the dotfiles (home/private_Library/private_LaunchAgents) or from
# their apps' installers (PiFi, herdr, Paseo); restart one with Restart Local Service.
export PATH="/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
uid=$(id -u)
printf '%-48s %-9s %-7s %s\n' LABEL STATE PID "LAST EXIT"
launchctl list | awk 'NR>1 {print $3}' | grep -E '^(com\.spencerboucher\.|com\.justmytwospence\.|com\.pifi\.|com\.cc-clip\.|herdr\.|homebrew\.mxcl\.)' | sort |
while read -r label; do
    info=$(launchctl print "gui/$uid/$label" 2>/dev/null)
    state=$(awk -F' = ' '/^\tstate = / {print $2; exit}' <<<"$info")
    pid=$(awk -F' = ' '/^\tpid = / {print $2; exit}' <<<"$info")
    last=$(awk -F' = ' '/^\tlast exit code = / {print $2; exit}' <<<"$info")
    printf '%-48s %-9s %-7s %s\n' "$label" "${state:-?}" "${pid:--}" "${last:--}"
done
echo
echo "== Listening ports of note"
for port in 8000:llama-swap 8080:agentsview 8384:syncthing 7400:pifi; do
    p=${port%%:*}; name=${port#*:}
    if /usr/sbin/lsof -nP -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1; then echo "  :$p $name listening"; fi
done
