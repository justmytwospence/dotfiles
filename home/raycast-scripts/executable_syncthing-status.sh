#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Syncthing Status
# @raycast.mode fullOutput
# @raycast.packageName Syncthing
# @raycast.icon 🔄
# @raycast.description Folder states and connected devices of this Mac's Syncthing (read-only, local API)

# Reads the local API key from Syncthing's own config at run time; nothing is stored.
config="$HOME/Library/Application Support/Syncthing/config.xml"
key=$(sed -n 's:.*<apikey>\(.*\)</apikey>.*:\1:p' "$config" 2>/dev/null)
[ -n "$key" ] || { echo "Syncthing config not found at $config"; exit 1; }
/usr/bin/python3 - "$key" <<'PY'
import json, sys, urllib.request
key = sys.argv[1]
def get(path):
    req = urllib.request.Request("http://127.0.0.1:8384" + path, headers={"X-API-Key": key})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.load(r)
try:
    config = get("/rest/config")
except OSError as e:
    sys.exit(f"Syncthing is not answering on 127.0.0.1:8384 ({e}); check the current service/app and docs/macos-privacy.md (never run both)")
names = {d["deviceID"]: d["name"] for d in config["devices"]}
print("== Folders")
if not config["folders"]:
    print("  none shared with this Mac")
for f in config["folders"]:
    if f.get("paused"):
        print(f"  {f['label'] or f['id']}: paused")
        continue
    s = get("/rest/db/status?folder=" + f["id"])
    need = s.get("needFiles", 0) + s.get("needDeletes", 0)
    state = s["state"] + (f", {need} item(s) to sync" if need else "")
    if s.get("errors"):
        state += f", {s['errors']} error(s)"
    print(f"  {f['label'] or f['id']}: {state}")
print("\n== Devices")
conns = get("/rest/system/connections")["connections"]
mine = get("/rest/system/status")["myID"]
for dev, c in conns.items():
    if dev == mine:
        continue
    print(f"  {names.get(dev, dev[:7])}: {'connected' if c['connected'] else 'disconnected'}")
PY
