#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Raycast Setup Status
# @raycast.mode fullOutput
# @raycast.packageName Raycast
# @raycast.icon ⚙️
# @raycast.description Installed vs. reviewed extensions, custom extension pins, and the setup checklist
# @raycast.argument1 { "type": "dropdown", "placeholder": "View", "optional": true, "data": [{"title": "Status", "value": "status"}, {"title": "Checklist", "value": "checklist"}, {"title": "Install next missing", "value": "install"}, {"title": "Import quicklinks", "value": "quicklinks"}] }

exec "$HOME/.local/bin/raycast-setup" "${1:-status}"
