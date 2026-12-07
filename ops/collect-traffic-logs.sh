#!/usr/bin/env bash
# Read-only fleet traffic log collection (Taylor's direction, 2026-12-06:
# pull the fleet host's traffic logs first, then they go to NCIS).
#
# Changes NOTHING on the host: it only reads container logs, the auth
# journal, a socket snapshot, and WireGuard status, and writes the bundle
# under /home/deploy/fleet-traffic-logs/ plus a tarball beside it for the
# dispatching workflow to fetch. Every source that cannot be read is
# noted in COLLECTION_NOTES.txt inside the bundle instead of aborting.

set -u
OUT=/home/deploy/fleet-traffic-logs
rm -rf "$OUT"
mkdir -p "$OUT"
note() { echo "$*" >> "$OUT/COLLECTION_NOTES.txt"; }

echo "collection started: $(date -Is) on $(hostname)" > "$OUT/COLLECTION_NOTES.txt"

# 1. Reverse-proxy access logs: the two nginx gateways log to stdout,
#    so docker logs is the record. Last 7 days (168h).
for c in live-gateway live-gateway-jasmine; do
  if docker ps -a --format '{{.Names}}' | grep -qx "$c"; then
    if ! docker logs --since 168h "$c" > "$OUT/${c}.log" 2> "$OUT/${c}.stderr.txt"; then
      note "docker logs for $c exited nonzero (partial output kept if any)"
    fi
  else
    note "container $c not present on this host"
  fi
done

# 2. SSH/auth log lines for the last 7 days (journal first, files as fallback).
if ! journalctl -u ssh -u sshd --since "7 days ago" --no-pager > "$OUT/auth-ssh-7d.log" 2>/dev/null; then
  if ! grep -h "" /var/log/auth.log /var/log/secure > "$OUT/auth-ssh-7d.log" 2>/dev/null; then
    echo "NO_AUTH_LOG_AVAILABLE" > "$OUT/auth-ssh-7d.log"
    note "no auth log readable via journalctl or /var/log/auth.log|secure"
  else
    note "auth log came from /var/log files (full file, not date-filtered)"
  fi
fi

# 3. Current established connections and listening ports ("every port out").
if ! ss -tunap > "$OUT/ss-tunap.txt" 2>&1; then
  note "ss -tunap failed; see ss-tunap.txt for the error"
fi

# 4. WireGuard status from the live-vpn container (public keys only;
#    wg show never prints private keys).
if docker ps --format '{{.Names}}' | grep -qx live-vpn; then
  if ! docker exec live-vpn wg show > "$OUT/wg-show.txt" 2>&1; then
    note "wg show inside live-vpn failed; see wg-show.txt for the error"
  fi
else
  note "live-vpn container not running"
fi

echo "collection finished: $(date -Is)" >> "$OUT/COLLECTION_NOTES.txt"

cd /home/deploy && tar czf fleet-traffic-logs.tar.gz fleet-traffic-logs
ls -la /home/deploy/fleet-traffic-logs.tar.gz
md5sum /home/deploy/fleet-traffic-logs.tar.gz
