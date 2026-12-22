#!/bin/sh
# Entrypoint for the fleet fixer on the fleet host.
#
# fleet_fixer.py makes ONE pass of the allowlisted fleet-service
# checks (container state + loopback health), applies the capped
# start/restart fixes described in its docstring, and appends one
# JSON line to /data/guards.log.jsonl in the guards-data volume —
# the same log the guard suite writes, so the 24-hour protection
# report reads both from one export. This script runs it every
# ${FLEET_FIX_INTERVAL_SECONDS:-300} seconds, forever. A failing
# pass prints its error and the loop carries on — fleet_fixer.py
# itself records failures as data in the log line.
#
# With arguments, run them instead (e.g. a manual one-shot pass via
# `docker exec live-fixer python3 /app/fleet_fixer.py` bypasses this
# script).
set -eu
mkdir -p /data
touch /data/guards.log.jsonl

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

interval="${FLEET_FIX_INTERVAL_SECONDS:-300}"
echo "fleet-fixer: checking the fleet services every ${interval}s (fixes enabled: ${FLEET_FIX_ENABLED:-1})"
while true; do
  python3 /app/fleet_fixer.py || echo "fleet_fixer.py exited $?" >&2
  sleep "$interval"
done
