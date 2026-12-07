#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Unload Local Models
# @raycast.mode compact
# @raycast.packageName Local Models
# @raycast.icon 🧹
# @raycast.needsConfirmation true
# @raycast.description Stop every model llama-swap has loaded (they start again on the next request)

if /usr/bin/curl -fsS -m 10 -X POST http://127.0.0.1:8000/api/models/unload >/dev/null; then
    echo "Unloaded llama-swap models"
else
    echo "llama-swap did not answer on :8000"
    exit 1
fi
