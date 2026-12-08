#!/bin/sh
# Entrypoint for the guard suite on the fleet host.
#
# fleet_runner.py makes ONE pass of the two site-facing checks
# (link_verify routes + the teachback_guard site check) and appends
# one JSON line to /data/guards.log.jsonl in the guards-data volume.
# This script runs it every ${GUARD_INTERVAL_SECONDS:-900} seconds,
# forever. A failing pass prints its error and the loop carries on —
# fleet_runner.py itself records fetch failures as "unreachable" in
# the log line rather than crashing.
#
# With arguments, run them instead (e.g. a manual one-shot pass via
# `docker exec live-guards python3 /app/fleet_runner.py` bypasses this
# script, but `docker run --rm <image> python3 ...` works too).
set -eu
mkdir -p /data
touch /data/guards.log.jsonl

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

interval="${GUARD_INTERVAL_SECONDS:-900}"
echo "guards: probing the training site's public link every ${interval}s"
while true; do
  python3 /app/fleet_runner.py || echo "fleet_runner.py exited $?" >&2
  sleep "$interval"
done
