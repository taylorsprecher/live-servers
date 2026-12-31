#!/usr/bin/env bash
# Standalone deploy for the dedicated Zillion Storage Ceph node
# (Taylor's direction 2026-12-31: "Build the ZilTB storage" — the
# Large node in Index Zero / us-west-2 picked 2026-12-29).
#
# Sibling of ops/deploy-ceph.sh, adapted to a host that runs ONLY
# the Ceph cluster: the audited fleet host is below the capacity
# gate (and its disk is full), so the cluster lives on its own node
# and the fleet's zillion services will be pointed at it as a
# separate, later step. Differences from deploy-ceph.sh:
#   - compose file is docker-compose.ceph-node.yml (ceph only);
#   - no zillion recreate and no gateway regression checks (those
#     services do not exist here);
#   - the RGW endpoint recorded in this node's .env is the host
#     loopback publish, http://127.0.0.1:18132;
#   - the smoke is ops/ceph_s3_check.py: PUT bucket zillion-objects
#     + SigV4 ListObjectsV2, the adapter's own health call.
#
# Key handling is identical to the fleet path: radosgw-admin JSON
# is piped straight into ops/ceph_rgw_keys.py, which upserts the
# node .env (0600) and prints key NAMES only. Key values never
# appear in this script's output, argv, or any log.
set -eu
cd "$(dirname "$0")/.."

echo "=== CAPACITY GATE (single-node Ceph minimum sane footprint) ==="
mem_total_kb="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)"
disk_free_b="$(df -B1 --output=avail . | tail -1 | tr -d ' ')"
echo "host RAM total: $((mem_total_kb / 1024)) MB (gate: >= 4096 MB)"
echo "host disk free: $((disk_free_b / 1024 / 1024)) MB (gate: >= 20480 MB)"
if [ "${mem_total_kb}" -lt 4194304 ] || [ "${disk_free_b}" -lt 21474836480 ]; then
  echo "CAPACITY GATE: host cannot hold a single-node Ceph" >&2
  echo "Nothing was changed." >&2
  exit 1
fi

echo "=== MEMORY BEFORE ==="
free -m

echo "=== UP ceph (standalone node compose) ==="
docker compose -f docker-compose.ceph-node.yml up -d

echo "=== WAIT FOR cluster health (ceph -s inside the container) ==="
cluster_ok=0
for i in $(seq 1 100); do
  if docker exec live-ceph ceph -s 2>/dev/null | grep -qE 'HEALTH_(OK|WARN)'; then
    cluster_ok=1
    break
  fi
  sleep 5
done
docker exec live-ceph ceph -s || true
echo "CHECK ceph-cluster answering ${cluster_ok} (want 1)"
[ "${cluster_ok}" = "1" ]

echo "=== WAIT FOR RGW S3 endpoint (host loopback :18132) ==="
code="000"
for i in $(seq 1 120); do
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:18132/)" || code="000"
  [ "$code" != "000" ] && break
  sleep 5
done
echo "CHECK rgw-http direct ${code} (want 200 or 403)"
[ "$code" = "200" ] || [ "$code" = "403" ]

echo "=== RGW USER + S3 KEYS INTO NODE .env (values never printed) ==="
if rgw_json="$(docker exec live-ceph radosgw-admin user info --uid=zillion 2>/dev/null)"; then
  echo "RGW user zillion already exists — reusing its keys"
else
  rgw_json="$(docker exec live-ceph radosgw-admin user create --uid=zillion \
    --display-name="Zillion Storage" \
    --email=zillion@911transedu.net)"
  echo "RGW user zillion created"
fi
printf '%s' "${rgw_json}" | python3 ops/ceph_rgw_keys.py --endpoint http://127.0.0.1:18132
unset rgw_json

echo "=== BUCKET + SigV4 HEALTH (adapter's health call) ==="
python3 ops/ceph_s3_check.py

echo "=== MEMORY AFTER ==="
free -m
docker compose -f docker-compose.ceph-node.yml ps
echo "DEPLOY CEPH NODE DONE"
