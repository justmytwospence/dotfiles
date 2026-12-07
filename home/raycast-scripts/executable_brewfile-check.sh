#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Check Brewfile
# @raycast.mode fullOutput
# @raycast.packageName Homebrew
# @raycast.icon 🍺
# @raycast.description What ~/.Brewfile lists but is missing, and what is installed but not listed (read-only)

# ~/.Brewfile (dotfiles home/dot_Brewfile.tmpl) owns what is installed; provisioning runs
# `brew bundle install --no-upgrade`. Add or remove packages there, then land.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export HOMEBREW_NO_AUTO_UPDATE=1
echo "== Missing from this Mac"
missing=$(brew bundle check --global --no-upgrade --verbose 2>&1 | grep -E '^→' )
[ -n "$missing" ] && echo "$missing" || echo "  nothing: every Brewfile entry is installed"
echo
echo "== Installed but not in ~/.Brewfile (preview; nothing is removed)"
extra=$(brew bundle cleanup --global 2>&1 | grep -v -E '^(Run|Would|$)')
[ -n "$extra" ] && echo "$extra" || echo "  nothing"
