#!/usr/bin/env bash
# Targeted deploy for the Cport pipeline ONLY — off-host image
# build variant.
#
# Why this exists: the audited host has ~350 MB RAM available of
# 1,905 MB, so an on-host `docker compose --build` risks starving
# the other 35 live containers. Instead the image is built on the
# GitHub runner (see .github/workflows/deploy-cport.yml), shipped
# here as /home/deploy/cport-image.tar.gz, and this script only
# loads it and recreates the cport service with --no-build (the
# recreate also picks up the CPORT_CEPH_* environment from the
# rsynced docker-compose.yml). Nothing else is rebuilt,
# recreated, or restarted. deploy.sh's RAM gate is untouched.
set -eu
cd /home/deploy/live-servers

TAR=/home/deploy/cport-image.tar.gz

echo "=== MEMORY + DISK BEFORE ==="
free -m
df -h / | tail -1

echo "=== .env ownership (must stay deploy:deploy 600) ==="
stat -c '%U:%G %a %n' .env

echo "=== LOAD PREBUILT IMAGE ==="
docker load -i "$TAR"
docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' | grep '^live-servers-cport:'

echo "=== UP cport only (no build) ==="
docker compose up -d --no-build cport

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

echo "=== WAIT FOR metrics (direct loopback :18108) ==="
code="$(wait_code http://127.0.0.1:18108/metrics 200)"
echo "metrics http: $code"
[ "$code" = "200" ]

echo "=== STORAGE COUNTERS (present once the pipeline is running) ==="
curl -s --max-time 5 http://127.0.0.1:18108/metrics | grep -E '^pipeline_storage' || echo "(storage counters not in exposition yet)"

echo "=== FLEET STATE AFTER ==="
docker ps -q | wc -l
free -m
df -h / | tail -1

rm -f "$TAR"
echo "=== DEPLOY CPORT IMAGE DONE ==="
