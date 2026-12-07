#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Open AgentsView
# @raycast.mode silent
# @raycast.packageName Agents
# @raycast.icon 🔎
# @raycast.description Start AgentsView's daemon if needed and open its session browser

export PATH="/opt/homebrew/bin:/usr/bin:/bin"
url=$(agentsview daemon status 2>/dev/null | sed -n 's/.*running at \(http[^ ]*\).*/\1/p')
if [ -z "$url" ]; then
    agentsview daemon start >/dev/null 2>&1
    for _ in $(seq 1 20); do
        url=$(agentsview daemon status 2>/dev/null | sed -n 's/.*running at \(http[^ ]*\).*/\1/p')
        [ -n "$url" ] && break
        sleep 0.5
    done
fi
[ -n "$url" ] || { echo "AgentsView did not start"; exit 1; }
open "$url"
echo "Opened AgentsView"
