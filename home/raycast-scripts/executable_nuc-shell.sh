#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title SSH to NUC
# @raycast.mode silent
# @raycast.packageName NUC
# @raycast.icon 🖥️
# @raycast.description Open a Ghostty window with an SSH session on the NUC

# For agent work on the NUC use herdr's saved NUC machine (docs/herdr.md); this is a plain shell.
open -na Ghostty --args --title="nuc" -e /usr/bin/ssh nuc
echo "Opening an SSH session on the NUC"
