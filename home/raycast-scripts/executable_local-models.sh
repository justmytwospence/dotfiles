#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Local Models
# @raycast.mode fullOutput
# @raycast.packageName Local Models
# @raycast.icon 🧠
# @raycast.description llama-swap routes and loaded models, LM Studio's loaded models, memory pressure (read-only)

# docs/local-models.md. llama-swap (LaunchAgent com.spencerboucher.llama-swap) owns :8000 and
# starts a model on its first request; LM Studio is only for trying models by hand.
export PATH="/opt/homebrew/bin:$HOME/.lmstudio/bin:/usr/bin:/bin:/usr/sbin:/sbin"
/usr/bin/python3 - <<'PY'
import json, urllib.request
def get(path):
    with urllib.request.urlopen("http://127.0.0.1:8000" + path, timeout=3) as r:
        return json.load(r)
try:
    models = [m["id"] for m in get("/v1/models").get("data", [])]
    running = get("/running").get("running", [])
except OSError as e:
    raise SystemExit(f"llama-swap is not answering on :8000 ({e}); Restart Local Service > llama-swap")
print("== llama-swap (:8000)")
print("  loaded: " + (", ".join(f"{r.get('model')} ({r.get('state')})" for r in running) or "nothing (models start on first request)"))
print("  routes: " + ", ".join(models))
PY
echo
echo "== LM Studio"
# `lms` starts LM Studio's service when it is down, so only ask a running one.
if ! pgrep -qf 'LM Studio|llmster'; then echo "  not running"
elif command -v lms >/dev/null; then lms ps 2>&1 | sed 's/^/  /'
else echo "  running (lms CLI not installed)"; fi
echo
echo "== Memory"
memory_pressure 2>/dev/null | tail -1 | sed 's/^/  /'
