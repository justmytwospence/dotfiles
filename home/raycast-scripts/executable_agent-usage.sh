#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Agent Usage
# @raycast.mode fullOutput
# @raycast.packageName Agents
# @raycast.icon 📊
# @raycast.description Token spend (codeburn) and the last week of agent sessions (AgentsView), read-only

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
echo "== codeburn (today and this month)"
codeburn status 2>&1 | sed 's/^/  /'
echo
echo "== AgentsView, last 7 days"
# Starts AgentsView's own background daemon if needed; it exits after 20 idle minutes.
agentsview report stats --since 7d 2>&1 | sed -n '1,40p'
