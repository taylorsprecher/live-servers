#!/bin/sh
# Entrypoint for the port & charge log tool on the fleet host.
#
# The tool (follow_ports.py / charges.py) keeps its logs beside the
# scripts. On the host those files must survive container rebuilds, so
# they live in the portcharge-data volume mounted at /data and are
# linked into /app where the scripts look for them:
#   /data/ports_out.log.jsonl  - one JSON line per connection per run
#   /data/runs.log             - one marker line per run
#   /data/charges.csv          - the charges ledger
# The ledger is seeded from charges.csv.seed on FIRST start only.
#
# Default behaviour: run follow_ports.py every
# ${FOLLOW_INTERVAL_SECONDS:-60} seconds, forever. A failing snapshot
# prints its error in full (the script does that itself) and the loop
# carries on. With arguments, run them instead (e.g. a one-off
# `python3 /app/charges.py list` via docker exec bypasses this script,
# but `docker run --rm <image> python3 /app/charges.py list` works too).
set -eu
mkdir -p /data
if [ ! -f /data/charges.csv ]; then
  cp /app/charges.csv.seed /data/charges.csv
  echo "seeded /data/charges.csv from charges.csv.seed"
fi
touch /data/ports_out.log.jsonl /data/runs.log
ln -sf /data/ports_out.log.jsonl /app/ports_out.log.jsonl
ln -sf /data/runs.log /app/runs.log
ln -sf /data/charges.csv /app/charges.csv

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

interval="${FOLLOW_INTERVAL_SECONDS:-60}"
echo "port-charge-log: following every port out every ${interval}s"
while true; do
  python3 /app/follow_ports.py || echo "follow_ports.py exited $?" >&2
  sleep "$interval"
done
