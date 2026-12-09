#!/usr/bin/env bash
# Targeted deploy for the ATTACK BLOCKER ONLY (services/attackblock,
# compose service `attackblock`).
#
# Directed 2026-12-08: Taylor's "Build script to permanently block
# those attacks", refined: "Only block after probe." This script
# builds and starts ONLY attackblock; it rebuilds nothing else and
# changes no other service. The service itself adds DROP rules for
# observed probers to a dedicated iptables chain (ATTACKBLOCK) in the
# host packet filter — no existing rule or chain is touched.
#
# Verification is done ON THE HOST, not inferred from the build:
#   1. container live-attackblock is running;
#   2. /data/attackblock.log.jsonl exists and a manual one-shot pass
#      via docker exec makes it GROW;
#   3. the live ATTACKBLOCK chain (read back with iptables -S inside
#      the container, which shares the host network namespace) carries
#      a DROP rule for each of the four seeded IPs;
#   4. /data/blocklist.json contains the four seeds with their
#      observed-probe triggers;
#   5. regressions: members health + audited app still 200 (allowed
#      traffic unaffected).
set -eu
cd /home/deploy/live-servers

echo "=== MEMORY BEFORE ==="
free -m

echo "=== BUILD + UP attackblock ==="
docker compose up -d --build attackblock

echo "=== WAIT FOR CONTAINER ==="
for i in $(seq 1 20); do
  if [ "$(docker inspect -f '{{.State.Running}}' live-attackblock 2>/dev/null || true)" = "true" ]; then
    break
  fi
  sleep 3
done
[ "$(docker inspect -f '{{.State.Running}}' live-attackblock)" = "true" ]
echo "CHECK container live-attackblock running"

log_count() { docker exec live-attackblock sh -c 'wc -l < /data/attackblock.log.jsonl' | tr -d ' '; }

echo "=== STARTUP PASS SHOULD ALREADY BE LOGGED ==="
sleep 5
g1="$(log_count)"; echo "attackblock.log.jsonl lines after start: ${g1}"
[ "${g1}" -ge 1 ]

echo "=== MANUAL ONE-SHOT PASS ==="
docker exec live-attackblock python3 /app/attackblock.py
g2="$(log_count)"; echo "attackblock.log.jsonl lines after one-shot: ${g2}"
[ "${g2}" -gt "${g1}" ]
echo "CHECK log grows ${g1} -> ${g2}"

echo "=== BLOCKLIST ON THE VOLUME (seeds must be present) ==="
docker exec live-attackblock sh -c 'cat /data/blocklist.json'
for ip in 45.138.12.172 34.172.86.183 104.248.146.197 104.248.170.106; do
  docker exec live-attackblock sh -c "grep -q '\"$ip\"' /data/blocklist.json"
  echo "CHECK seed in blocklist: ${ip}"
done

echo "=== LIVE FIREWALL STATE (read back from the host netns) ==="
docker exec live-attackblock iptables -S ATTACKBLOCK
docker exec live-attackblock iptables -S INPUT | head -3
for ip in 45.138.12.172 34.172.86.183 104.248.146.197 104.248.170.106; do
  docker exec live-attackblock sh -c "iptables -S ATTACKBLOCK | grep -q -- '-s $ip/32 -j DROP'"
  echo "CHECK DROP rule live for seed: ${ip}"
done

echo "=== LOG CONTENTS (passes + block events, as-is) ==="
docker exec live-attackblock sh -c 'cat /data/attackblock.log.jsonl'

echo "=== REGRESSIONS ==="
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/members/health || true)"
echo "CHECK members-health gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:80/health || true)"
echo "CHECK audited-app ${code} (want 200)"
[ "$code" = "200" ]

echo "=== MEMORY AFTER ==="
free -m
docker compose ps attackblock
echo "DEPLOY ATTACKBLOCK DONE"
