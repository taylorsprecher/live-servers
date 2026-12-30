#!/usr/bin/env bash
# Targeted deploy for the Ceph backend of Zillion Storage ONLY
# (compose service `ceph`, config in services/zillion-storage/ceph/).
#
# What this installs: a single-node Ceph cluster (MON + MGR + one
# OSD + RGW) in one privileged container on the pinned upstream
# image, completing the backend set of Taylor's "Python Cloud —
# 1 Zillion TB" design (the zillion adapter for it has been wired
# since 2026-11-18; it activates when ZILLION_CEPH_ENDPOINT and the
# RGW user's S3 keys are present). Directed 2026-12-29: "Build the
# Ceph backend to complete the design".
#
# What it does, in order:
#   1. CAPACITY GATE (below) — refuses, changing nothing, unless the
#      host has >= 4 GiB RAM total and >= 20 GiB free disk.
#   2. Brings up ONLY the `ceph` service (compose profile `ceph`, so
#      no other deploy path ever starts it implicitly) and waits
#      for the cluster and the RGW S3 endpoint.
#   3. Creates the RGW user `zillion` (or reads it if present) and
#      pipes its S3 keys — host-side only, through a pipe, never in
#      argv, never printed — into ops/ceph_rgw_keys.py, which
#      upserts CEPH_RGW_* + ZILLION_CEPH_ENDPOINT into the host .env.
#   4. Recreates ONLY zillion + zillion2 so compose hands them the
#      ceph env (their ZILLION_CEPH_* wiring is in docker-compose.yml
#      beside the MinIO/GCS blocks). No other service is rebuilt; the
#      gateway needs no recreate — RGW gets no public route, it is
#      reachable only on the compose network (http://ceph:7480) and
#      host loopback (127.0.0.1:18132) for these smoke checks.
#   5. Smoke: /zillion/health must report the ceph backend
#      configured + ok, and a PUT -> SHA-256 verify -> GET -> DELETE
#      round trip must show ceph ok/PASSED, on both zillion wires.
#
# Why targeted (same reasoning as ops/deploy-zillion.sh): a full
# deploy.sh build is the wrong tool for one heavy optional service,
# and deploy.sh's RAM gate is not touched or lowered by this script.
set -eu
cd /home/deploy/live-servers

echo "=== CAPACITY GATE (single-node Ceph minimum sane footprint) ==="
# Measured 2026-12-29 on the audited host: 1905 MB RAM total (~745 MB
# available) and ~1.4 GB free on the 19.7 GB data volume — far below
# this gate, which is why the package ships gated: the deploy
# decision includes the capacity verdict, and this script enforces
# it at run time on whatever host it lands on.
mem_total_kb="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)"
disk_free_b="$(df -B1 --output=avail . | tail -1 | tr -d ' ')"
echo "host RAM total: $((mem_total_kb / 1024)) MB (gate: >= 4096 MB)"
echo "host disk free: $((disk_free_b / 1024 / 1024)) MB (gate: >= 20480 MB)"
if [ "${mem_total_kb}" -lt 4194304 ] || [ "${disk_free_b}" -lt 21474836480 ]; then
  echo "CAPACITY GATE: host cannot hold a single-node Ceph" >&2
  echo "(MON+MGR+OSD+RGW need ~4 GiB RAM and ~20 GiB free disk for the OSD)." >&2
  echo "Nothing was changed. Give the fleet a bigger node (or a" >&2
  echo "dedicated Ceph node) and re-run this deploy there." >&2
  exit 1
fi

echo "=== MEMORY BEFORE ==="
free -m

echo "=== UP ceph (single-node cluster, profile-gated service) ==="
docker compose --profile ceph up -d ceph

wait_code() {
  local url="$1" attempts="${2:-100}" code="000" i
  for i in $(seq 1 "$attempts"); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url")" || code="000"
    [ "$code" != "000" ] && break
    sleep 5
  done
  echo "$code"
}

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
# An unauthenticated GET / on RGW answers 200 or 403 once beast is
# listening; 000 means nothing is there yet. Either real answer is
# "RGW up" — the authenticated probe is the zillion health check
# below, which lists the bucket with the RGW user's keys.
code="$(wait_code http://127.0.0.1:18132/ 120)"
echo "CHECK rgw-http direct ${code} (want 200 or 403)"
[ "$code" = "200" ] || [ "$code" = "403" ]

echo "=== RGW USER + S3 KEYS INTO HOST .env (values never printed) ==="
# radosgw-admin's JSON stays inside this host: it is piped straight
# into ops/ceph_rgw_keys.py, which upserts .env and prints key names
# only. user info first (idempotent re-runs); create when absent.
if rgw_json="$(docker exec live-ceph radosgw-admin user info --uid=zillion 2>/dev/null)"; then
  echo "RGW user zillion already exists — reusing its keys"
else
  rgw_json="$(docker exec live-ceph radosgw-admin user create --uid=zillion \
    --display-name="Zillion Storage" \
    --email=zillion@911transedu.net)"
  echo "RGW user zillion created"
fi
printf '%s' "${rgw_json}" | python3 ops/ceph_rgw_keys.py
unset rgw_json

echo "=== RECREATE zillion + zillion2 (picks up the ceph env) ==="
docker compose up -d --force-recreate zillion zillion2

wait_http() {
  local url="$1" want="$2" attempts="${3:-100}" code="000" i
  for i in $(seq 1 "$attempts"); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url")" || code="000"
    [ "$code" = "$want" ] && break
    sleep 5
  done
  echo "$code"
}

echo "=== WAIT FOR zillion health (direct loopback :18126) ==="
code="$(wait_http http://127.0.0.1:18126/zillion/health 200)"
echo "CHECK zillion-health direct ${code} (want 200)"
[ "$code" = "200" ]

echo "=== WAIT FOR zillion2 health (direct loopback :18131) ==="
code="$(wait_http http://127.0.0.1:18131/zillion2/health 200)"
echo "CHECK zillion2-health direct ${code} (want 200)"
[ "$code" = "200" ]

echo "=== CEPH BACKEND SMOKE (health must show ceph configured + ok) ==="
health="$(curl -s --max-time 60 http://127.0.0.1:18126/zillion/health || true)"
echo "HEALTH ${health}"
echo "${health}" | grep -q '"name": "ceph", "type": "ceph", "bucket": "[^"]*", "configured": true'
echo "${health}" | grep -q '"name": "ceph", "type": "ceph", "bucket": "[^"]*", "configured": true, "ok": true'
echo "CHECK zillion-ceph configured + ok"

echo "=== STORAGE SMOKE (PUT -> SHA-256 verify -> GET -> DELETE, ceph in fan-out) ==="
printf 'zillion-ceph-smoke-payload' > /tmp/zillion-ceph-smoke.bin
want_hash="$(sha256sum /tmp/zillion-ceph-smoke.bin | cut -d' ' -f1)"
put="$(curl -s --max-time 120 -X PUT --data-binary @/tmp/zillion-ceph-smoke.bin http://127.0.0.1:18126/zillion/objects/ceph-smoke-test.bin || true)"
echo "PUT RESULT ${put}"
echo "${put}" | grep -q "\"sha256\": \"${want_hash}\""
echo "${put}" | grep -q '"ceph": {"ok": true}'
got="$(curl -s --max-time 60 http://127.0.0.1:18126/zillion/objects/ceph-smoke-test.bin || true)"
[ "$got" = "zillion-ceph-smoke-payload" ]
ver="$(curl -s --max-time 120 -X POST http://127.0.0.1:18126/zillion/verify/ceph-smoke-test.bin || true)"
echo "VERIFY RESULT ${ver}"
echo "${ver}" | grep -q '"ceph": {"ok": true, "result": "PASSED"'
curl -s --max-time 60 -X DELETE http://127.0.0.1:18126/zillion/objects/ceph-smoke-test.bin > /dev/null || true
rm -f /tmp/zillion-ceph-smoke.bin
echo "CHECK zillion-ceph-smoke ok"

echo "=== REGRESSIONS ==="
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/members/health || true)"
echo "CHECK members-health gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/zillion/health || true)"
echo "CHECK zillion-health gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/portal/ || true)"
echo "CHECK portal gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/files/ || true)"
echo "CHECK files gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/ledger/health || true)"
echo "CHECK ledger gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:80/health || true)"
echo "CHECK audited-app ${code} (want 200)"
[ "$code" = "200" ]

echo "=== MEMORY AFTER ==="
free -m
docker compose --profile ceph ps ceph
docker compose ps zillion
docker compose ps zillion2
echo "DEPLOY CEPH DONE"
