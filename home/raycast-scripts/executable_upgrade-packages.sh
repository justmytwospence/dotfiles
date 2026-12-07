#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Upgrade Packages
# @raycast.mode silent
# @raycast.packageName Homebrew
# @raycast.icon ⬆️
# @raycast.needsConfirmation true
# @raycast.description brew upgrade and uv tool upgrade --all in a Ghostty window (honors brew pins and the uv cooldown)

# Runs in a terminal: cask upgrades can ask for a password. Not greedy: apps that update
# themselves keep doing so. uv reuses each tool's receipt, so pins and the release
# cooldown hold (docs/cooldown.md). npm globals and pi packages are left to provisioning.
script='export HOMEBREW_NO_ENV_HINTS=1
brew update && brew upgrade
uv tool upgrade --all
echo; echo "Done. Press Enter to close."; read -r'
open -na Ghostty --args --title="Upgrade Packages" -e /bin/zsh -lc "$script"
echo "Upgrading in Ghostty"
