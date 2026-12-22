#!/usr/bin/env bash
# Targeted deploy for the FLEET FIXER ONLY (services/fleet-fixer,
# compose service `fixer`).
#
# Directed 2026-12-22: Taylor's "Automate fixes" / "Make it
# standing" / "Wrap with 24 hour protection". This script builds
# and starts ONLY fixer; it rebuilds nothing else, does not touch
# the gateway (the service has no route and publishes no ports),
# and changes no other service.
#
# What the service does: fleet_fixer.py checks the allowlisted
# fleet services every 5 minutes (container state + loopback
# health) and applies the capped start/restart fixes from its
# docstring, appending one "fleet" JSON line per pass to
# /data/guards.log.jsonl in the shared guards-data volume.
#
# Verification is done ON THE HOST, not inferred from the build:
#   1. container live-fixer is running;
#   2. /data/guards.log.jsonl exists and a manual one-shot pass
#      via docker exec makes it GROW by exactly the appended line;
#   3. the newest "fleet" line is shown verbatim (the fleet's
#      real service state);
#   4. regressions: members health + audited app still 200.
set -eu
cd /home/deploy/live-servers

echo "=== MEMORY BEFORE ==="
free -m

echo "=== BUILD + UP fixer ==="
docker compose up -d --build fixer

echo "=== WAIT FOR CONTAINER ==="
for i in $(seq 1 20); do
  if [ "$(docker inspect -f '{{.State.Running}}' live-fixer 2>/dev/null || true)" = "true" ]; then
    break
  fi
  sleep 3
done
[ "$(docker inspect -f '{{.State.Running}}' live-fixer)" = "true" ]
echo "CHECK container live-fixer running"

log_count() { docker exec live-guards sh -c 'wc -l < /data/guards.log.jsonl' | tr -d ' '; }

echo "=== STARTUP PASS SHOULD ALREADY BE LOGGED ==="
sleep 5
g1="$(log_count)"; echo "guards.log.jsonl lines after start: ${g1}"
[ "${g1}" -ge 1 ]

echo "=== MANUAL ONE-SHOT PASS ==="
docker exec live-fixer python3 /app/fleet_fixer.py
g2="$(log_count)"; echo "guards.log.jsonl lines after one-shot: ${g2}"
[ "${g2}" -gt "${g1}" ]
echo "CHECK log grows ${g1} -> ${g2}"

echo "=== NEWEST FLEET LINE (the fleet's real service state, as-is) ==="
docker exec live-guards sh -c 'grep "\"fleet\"" /data/guards.log.jsonl | tail -n 1'

echo "=== REGRESSIONS ==="
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/members/health || true)"
echo "CHECK members-health gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:80/health || true)"
echo "CHECK audited-app ${code} (want 200)"
[ "$code" = "200" ]

echo "=== MEMORY AFTER ==="
free -m
docker compose ps fixer
echo "DEPLOY FLEET FIXER DONE"
