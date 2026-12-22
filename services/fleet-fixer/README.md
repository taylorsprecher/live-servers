# Fleet fixer — fleet host install

Automated fixes for Taylor's fleet services, added 2026-12-22 at
Taylor's direction ("Automate fixes" / "Make it standing —
automate fixes across my sites and services" / "Wrap with
24 hour protection"; standing rule in ~/AGENTS.md).

## What it does

`fleet_fixer.py` runs one pass every 5 minutes
(`FLEET_FIX_INTERVAL_SECONDS`) over an allowlist of eight fleet
services — members, maclan, usb, cport, zillion, zillion2, vpn,
vpn2 — checking each container's state over the Docker socket
and its health endpoint on host loopback (the same URLs the
services' deploy scripts verify; the WireGuard pair has no HTTP
surface, so container-running is their whole check).

Fixes, only the two established patterns and always verified
(health 200 after, or the fix is recorded as failed):

- **(a)** container down → start it, wait 20 s, re-check;
- **(b)** container up but health failing on two consecutive
  passes → one restart, wait 20 s, re-check.

Anti-flap caps, persisted in `/data/fixer-state.json` on the
guards-data volume: at most one restart per service per
30 minutes, at most 3 restarts per service per rolling 24 hours.
A suppressed fix and any failure still present after a fix are
recorded as **unresolved**.

Every pass appends one JSON line (a `fleet` key: per-service
state, `all_ok`, the `fixes` taken, the `unresolved` list) to
`/data/guards.log.jsonl` — the guard suite's log — so the
read-only ops-guards-log export and the 24-hour protection
report cover the fleet with no new pipeline.

## Boundaries

- The allowlist is enforced twice: the pass logic and the
  Docker client itself refuse any write to a container outside
  it. The gateway, the guards, the fixer itself, and the
  audited stack are never touched.
- No deploys, no rebuilds, no new code, no credential handling.
  The only Docker writes are start/restart of allowlisted
  containers.
- `FLEET_FIX_ENABLED=0` (compose environment) turns every pass
  detection-only: checks and logging continue, restarts stop.

## How it runs on the host

Compose service `fixer` (container `live-fixer`), deployed by
`.github/workflows/deploy-fleet-fixer.yml` →
`ops/deploy-fleet-fixer.sh`. Host networking (the loopback
health ports live there) and the one privilege this suite
carries: `/var/run/docker.sock`, mounted so the fixer can
inspect and restart the allowlisted containers. 128m memory
limit, publishes no ports, has no gateway route.

Read its results on the host:

    docker exec live-guards sh -c 'grep "\"fleet\"" /data/guards.log.jsonl | tail -n 3'
    docker exec live-fixer python3 /app/fleet_fixer.py   # one extra pass now
