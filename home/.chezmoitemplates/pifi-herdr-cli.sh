#!/bin/sh
# The coordinator binding and any client config in this file stay machine-local.
awk '
  /^[[:space:]]*(export[[:space:]]+)?PIFI_CLI=/ {
    if (seen++) next
    print "PIFI_CLI=\"$HOME/.local/bin/pifi-deployed-dev\""
    next
  }
  { print }
  END { if (!seen) print "PIFI_CLI=\"$HOME/.local/bin/pifi-deployed-dev\"" }
'
