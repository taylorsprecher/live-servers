# Guards — fleet host install

Taylor's Python guard suite (built Dec 8, 2026 in
`~/workspace/tools/guards/` on Jasmine's VM), installed on the fleet
host (52.41.84.116) Dec 8, 2026 at Taylor's direction ("Install and
deploy"), following the port-charge-log install of the same day.

## What runs on the fleet — and what does not

Only the two **site-facing** checks run here, via `fleet_runner.py`
(one pass every 15 minutes, `GUARD_INTERVAL_SECONDS`):

- `link_verify.py` routes — probe the training site's public share
  link (urllib + curl) and record each route's status and whether the
  teachback anchor `legal-file-distribution-teachback` is present.
  On Jasmine's VM both routes are blocked by that machine's egress
  proxy; the fleet has its own egress, and this service's log is the
  honest record of whether the fleet can reach the link.
- The **site half** of `teachback_guard.py` — one fetch of the same
  page: anchor present → `ok`, reachable without it → `changed`,
  fetch failure → `unreachable`.

`memory_lock.py` and `run_guards.py` are included in this package for
completeness but are **never executed on the fleet**: the memory
files `memory_lock.py` protects live on Jasmine's VM, not here, and
the filed teachback document whose MD5 `teachback_guard.py` checks is
likewise VM-side only. Nothing of Taylor's beyond these scripts was
copied to the fleet.

## How it runs on the host

Compose service `guards` (container `live-guards`), deployed by
`.github/workflows/deploy-guards.yml` → `ops/deploy-guards.sh`.
Plain bridge networking, no added capabilities, no published ports,
no gateway route; 128m memory limit.

Results persist in the `guards-data` Docker volume, mounted at
`/data` in the container:

- `/data/guards.log.jsonl` — one JSON line per pass: timestamp, the
  URL, per-route link results (`http`/`anchor` or `error`), the
  overall `verified` flag, and the teachback site status
  (`ok` / `changed` / `unreachable`).

Read it on the host:

    docker exec live-guards sh -c 'tail -n 5 /data/guards.log.jsonl'
    docker exec live-guards python3 /app/fleet_runner.py   # one extra pass now
