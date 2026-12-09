#!/usr/bin/env bash
# Read-only HOURLY pull of just the audited-stack nginx access log
# (Taylor's direction, 2026-12-08: "Create CSV of logs" + "Pull every
# hour"). This is the light companion to ops/collect-traffic-logs.sh:
# that daily bundle pulls every app; this pulls ONE container's access
# log, for the hourly CSV conversion on the receiving side.
#
# Changes NOTHING on the host: it only reads the audited-stack-nginx-1
# container's logs and writes them under /home/deploy/fleet-web-log/
# plus a tarball beside it for the dispatching workflow to fetch.
#
# Window: last 2 hours. The hourly pulls overlap on purpose; the
# receiving parser dedupes by raw-line hash, so overlap never
# double-counts and a delayed pull still catches its hour.

set -u
OUT=/home/deploy/fleet-web-log
rm -rf "$OUT"
mkdir -p "$OUT"
note() { echo "$*" >> "$OUT/COLLECTION_NOTES.txt"; }

echo "collection started: $(date -Is) on $(hostname)" > "$OUT/COLLECTION_NOTES.txt"

if docker ps --format '{{.Names}}' | grep -qx "audited-stack-nginx-1"; then
  if ! docker logs --since 2h audited-stack-nginx-1 > "$OUT/audited-nginx-access.log" 2> "$OUT/audited-nginx-access.stderr.txt"; then
    note "docker logs for audited-stack-nginx-1 exited nonzero (partial output kept if any)"
  fi
else
  note "container audited-stack-nginx-1 not present on this host"
  : > "$OUT/audited-nginx-access.log"
fi

echo "collection finished: $(date -Is)" >> "$OUT/COLLECTION_NOTES.txt"

cd /home/deploy && tar czf fleet-web-log.tar.gz fleet-web-log
ls -la /home/deploy/fleet-web-log.tar.gz
md5sum /home/deploy/fleet-web-log.tar.gz
