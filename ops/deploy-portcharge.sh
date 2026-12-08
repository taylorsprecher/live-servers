#!/usr/bin/env bash
# Targeted deploy for the PORT & CHARGE LOG ONLY
# (services/port-charge-log, compose service `portcharge`).
#
# Directed 2026-12-08: Taylor's "Install" + "And permissions" for the
# port/charge log tool built 2026-12-06 (follow every port out + the
# charges ledger). This script builds and starts ONLY portcharge; it
# rebuilds nothing else, does not touch the gateway (the tool has no
# route and publishes no ports), and changes no other service.
#
# Verification is done ON THE HOST, not inferred from the build:
#   1. container live-portcharge is running;
#   2. a one-shot follow_ports.py run via docker exec succeeds;
#   3. runs.log then grows AGAIN on its own within ~75s (the 60s
#      loop), proving the cadence is live;
#   4. ports_out.log.jsonl is non-empty and at least one row carries a
#      process name (proof the host PID namespace is visible);
#   5. charges.py list shows the seeded ledger row;
#   6. regressions: members health + audited app still 200.
set -eu
cd /home/deploy/live-servers

echo "=== MEMORY BEFORE ==="
free -m

echo "=== BUILD + UP portcharge ==="
docker compose up -d --build portcharge

echo "=== WAIT FOR CONTAINER ==="
for i in $(seq 1 20); do
  if [ "$(docker inspect -f '{{.State.Running}}' live-portcharge 2>/dev/null || true)" = "true" ]; then
    break
  fi
  sleep 3
done
[ "$(docker inspect -f '{{.State.Running}}' live-portcharge)" = "true" ]
echo "CHECK container live-portcharge running"

echo "=== WHAT THE CONTAINER SEES (diagnostics) ==="
docker inspect -f 'PidMode={{.HostConfig.PidMode}} CapAdd={{.HostConfig.CapAdd}}' live-portcharge || true
cat /proc/sys/kernel/yama/ptrace_scope || true
docker exec live-portcharge sh -c 'ss -tuna | head -5' || true
docker exec live-portcharge sh -c 'ss -tunap | head -8' || true
docker exec live-portcharge sh -c 'ls /proc | grep -c "^[0-9]"' || true
docker exec live-portcharge sh -c 'awk "NR>1 && \$4==\"01\"" /proc/net/tcp | wc -l' || true
docker exec live-portcharge sh -c 'for p in $(ls /proc | grep "^[0-9]"); do c=$(cat /proc/$p/comm 2>/dev/null); if [ "$c" = "sshd" ]; then echo "sshd pid $p"; ls -l /proc/$p/fd 2>&1 | head -6; break; fi; done' || true

echo "=== ONE-SHOT SNAPSHOT ON THE HOST ==="
docker exec live-portcharge python3 /app/follow_ports.py

runs_count() { docker exec live-portcharge sh -c 'wc -l < /data/runs.log' | tr -d ' '; }
r1="$(runs_count)"; echo "runs.log lines after one-shot: ${r1}"
[ "${r1}" -ge 1 ]

echo "=== LOOP CADENCE: runs.log MUST GROW ON ITS OWN (~75s) ==="
sleep 75
r2="$(runs_count)"; echo "runs.log lines after wait: ${r2}"
[ "${r2}" -gt "${r1}" ]
echo "CHECK loop live ${r1} -> ${r2}"

echo "=== LOG CONTENTS (host connections, process names visible) ==="
docker exec live-portcharge sh -c 'wc -l /data/ports_out.log.jsonl /data/runs.log'
docker exec live-portcharge sh -c 'tail -n 3 /data/runs.log'
docker exec live-portcharge sh -c 'head -n 3 /data/ports_out.log.jsonl'
docker exec live-portcharge sh -c 'grep -m 3 "\"process\": \"" /data/ports_out.log.jsonl'
echo "CHECK ports_out.log.jsonl has rows with process names"

echo "=== CHARGES LEDGER ON THE HOST ==="
docker exec live-portcharge python3 /app/charges.py list

echo "=== REGRESSIONS ==="
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://members.911transedu.net/members/health || true)"
echo "CHECK members-health gateway ${code} (want 200)"
[ "$code" = "200" ]
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:80/health || true)"
echo "CHECK audited-app ${code} (want 200)"
[ "$code" = "200" ]

echo "=== MEMORY AFTER ==="
free -m
docker compose ps portcharge
echo "DEPLOY PORTCHARGE DONE"
