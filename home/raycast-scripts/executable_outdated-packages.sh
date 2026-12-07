#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Outdated Packages
# @raycast.mode fullOutput
# @raycast.packageName Homebrew
# @raycast.icon 📦
# @raycast.description Outdated Homebrew formulae/casks and uv tools (read-only)

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
echo "== Homebrew (pinned formulae are skipped by upgrades)"
brew update --quiet >/dev/null 2>&1
out=$(brew outdated --verbose 2>&1)
[ -n "$out" ] && echo "$out" || echo "  up to date"
echo
echo "== uv tools (upgrades follow the 7-day cooldown in ~/.config/uv/uv.toml)"
out=$(uv tool list --outdated 2>&1)
[ -n "$out" ] && echo "$out" || echo "  up to date"
