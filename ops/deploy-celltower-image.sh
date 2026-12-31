#!/usr/bin/env bash
# Targeted deploy for the Cell Tower LAN phone connection ONLY —
# off-host image build variant.
#
# Why this exists: the audited host has ~350 MB RAM available of
# 1,905 MB, so an on-host `docker compose --build` (what
# ops/deploy-celltower-dashboard.sh does) risks starving the other
# 35 live containers. Instead the image is built on the GitHub
# runner (see .github/workflows/deploy-celltower.yml), shipped here
# as /home/deploy/celltower-image.tar.gz, and this script only
# loads it and recreates the celltower service with --no-build.
# Nothing else is rebuilt, recreated, or restarted. deploy.sh's
# RAM gate is untouched.
set -eu
cd /home/deploy/live-servers

TAR=/home/deploy/celltower-image.tar.gz

echo "=== MEMORY + DISK BEFORE ==="
free -m
df -h / | tail -1

echo "=== .env ownership (must stay deploy:deploy 600) ==="
stat -c '%U:%G %a %n' .env

echo "=== LOAD PREBUILT IMAGE ==="
docker load -i "$TAR"
docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' | grep '^live-servers-celltower:'

echo "=== UP celltower only (no build) ==="
docker compose up -d --no-build celltower

wait_code() {
  # $1 = url, $2 = want, $3 = attempts — patience for the published-port
  # blackhole window observed on this host 2026-11-13 (a recreated
  # container's loopback port can stay unreachable for minutes while
  # the process is already up). The assertion stays strict.
  local url="$1" want="$2" attempts="${3:-60}" code="000" i
  for i in $(seq 1 "$attempts"); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url")" || code="000"
    [ "$code" = "$want" ] && break
    sleep 5
  done
  echo "$code"
}

echo "=== WAIT FOR backend health (direct loopback :18107) ==="
code="$(wait_code http://127.0.0.1:18107/celltower/api/health 200)"
echo "health http: $code"
[ "$code" = "200" ]

echo "=== HEALTH BODY (must carry the new phones field) ==="
curl -s --max-time 5 http://127.0.0.1:18107/celltower/api/health | tee /tmp/celltower-health.json
echo
grep -q '"phones"' /tmp/celltower-health.json

echo "=== PHONE PAGE (direct loopback :18107) ==="
code="$(wait_code http://127.0.0.1:18107/celltower/phone 200)"
echo "phone http: $code"
[ "$code" = "200" ]

echo "=== FLEET STATE AFTER ==="
docker ps -q | wc -l
free -m
df -h / | tail -1

rm -f "$TAR"
echo "=== DEPLOY CELLTOWER IMAGE DONE ==="
