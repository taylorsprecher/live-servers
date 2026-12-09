#!/bin/sh
# Entrypoint for the attack blocker on the fleet host.
#
# attackblock.py makes ONE pass: parse the fleet's own nginx access
# logs for observed probes, add qualifying probers to the persisted
# blocklist, re-render the host ATTACKBLOCK iptables chain from it,
# and append to /data/attackblock.log.jsonl. This script runs it every
# ${ATTACKBLOCK_INTERVAL_SECONDS:-300} seconds, forever. A failing
# pass prints its error and the loop carries on.
#
# With arguments, run them instead (e.g. a manual one-shot pass via
# `docker exec live-attackblock python3 /app/attackblock.py`).
set -eu
mkdir -p /data
touch /data/attackblock.log.jsonl

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

interval="${ATTACKBLOCK_INTERVAL_SECONDS:-300}"
echo "attackblock: blocking observed probers every ${interval}s"
while true; do
  python3 /app/attackblock.py || echo "attackblock.py exited $?" >&2
  sleep "$interval"
done
