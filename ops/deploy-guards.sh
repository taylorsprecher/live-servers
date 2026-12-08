#!/usr/bin/env bash
# Targeted deploy for the GUARD SUITE ONLY (services/guards, compose
# service `guards`).
#
# Directed 2026-12-08: Taylor's "Install and deploy" for the Python
# guard suite built the same day. This script builds and starts ONLY
# guards; it rebuilds nothing else, does not touch the gateway (the
# service has no route and publishes no ports), and changes no other
# service.
#
# What the service does: fleet_runner.py probes the training site's
# public share link every 15 minutes (link_verify routes + the
# teachback site check) and appends one JSON line per pass to
# /data/guards.log.jsonl. The open question it answers: on Jasmine's
# VM both probe routes are blocked by that machine's egress proxy —
# the fleet host has its own egress, so the log records honestly
# whether the fleet can reach the link. Reachable+anchor and
# unreachable are both valid findings; this script reports the log
# as-is and never treats "unreachable" as a deploy failure.
#
# Verification is done ON THE HOST, not inferred from the build:
#   1. container live-guards is running;
#   2. /data/guards.log.jsonl exists and a manual one-shot pass via
#      docker exec makes it GROW by exactly the appended line;
#   3. the latest log lines are shown verbatim (the fleet's real
#      link result);
#   4. regressions: members health + audited app still 200.
set -eu
cd /home/deploy/live-servers

echo "=== MEMORY BEFORE ==="
free -m

echo "=== BUILD + UP guards ==="
docker compose up -d --build guards

echo "=== WAIT FOR CONTAINER ==="
for i in $(seq 1 20); do
  if [ "$(docker inspect -f '{{.State.Running}}' live-guards 2>/dev/null || true)" = "true" ]; then
    break
  fi
  sleep 3
done
[ "$(docker inspect -f '{{.State.Running}}' live-guards)" = "true" ]
echo "CHECK container live-guards running"

log_count() { docker exec live-guards sh -c 'wc -l < /data/guards.log.jsonl' | tr -d ' '; }

echo "=== STARTUP PASS SHOULD ALREADY BE LOGGED ==="
sleep 5
g1="$(log_count)"; echo "guards.log.jsonl lines after start: ${g1}"
[ "${g1}" -ge 1 ]

echo "=== MANUAL ONE-SHOT PASS ==="
docker exec live-guards python3 /app/fleet_runner.py
g2="$(log_count)"; echo "guards.log.jsonl lines after one-shot: ${g2}"
[ "${g2}" -gt "${g1}" ]
echo "CHECK log grows ${g1} -> ${g2}"

echo "=== LOG CONTENTS (the fleet's real link result, as-is) ==="
docker exec live-guards sh -c 'cat /data/guards.log.jsonl'

echo "=== REGRESSIONS ==="
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/members/health || true)"
echo "CHECK members-health gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:80/health || true)"
echo "CHECK audited-app ${code} (want 200)"
[ "$code" = "200" ]

echo "=== MEMORY AFTER ==="
free -m
docker compose ps guards
echo "DEPLOY GUARDS DONE"
