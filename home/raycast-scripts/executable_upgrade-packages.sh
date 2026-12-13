#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Upgrade Packages
# @raycast.mode silent
# @raycast.packageName Homebrew
# @raycast.icon ⬆️
# @raycast.needsConfirmation true
# @raycast.description Upgrade Homebrew, standalone uv and uv tools in a Ghostty window

# Runs in a terminal: cask upgrades can ask for a password. Not greedy: apps that update
# themselves keep doing so. uv reuses each tool's receipt, so pins and the release
# cooldown hold (docs/cooldown.md). npm globals and pi packages are left to provisioning.
script='export HOMEBREW_NO_ENV_HINTS=1
if brew update && brew upgrade && uv self update && uv tool upgrade --all; then
  echo; echo "Done. Press Enter to close."
else
  echo; echo "Upgrade failed. Press Enter to close."
fi
read -r'
if open -na Ghostty --args --title="Upgrade Packages" -e /bin/zsh -lc "$script"; then
  echo "Upgrading in Ghostty"
else
  echo "Could not open Ghostty for upgrades" >&2
  exit 1
fi
