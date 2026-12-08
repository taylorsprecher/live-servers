# Port & Charge Log — fleet host install

The port & charge log tool (built Dec 6, 2026 in
`~/workspace/tools/port_charge_log/` from Taylor's direction: "Hold
script to follow every port out" / "And log for charges" / "Build"),
installed on the fleet host (52.41.84.116) Dec 8, 2026 at Taylor's
direction ("Install" / "And permissions").

- `follow_ports.py` — snapshots ALL established connections via
  `ss -tunap state established` (with a /proc fallback), appends one
  JSON line per connection to `ports_out.log.jsonl` and a marker to
  `runs.log`. No dedup, no filtering, errors printed in full.
- `charges.py` — the charges ledger (`add` / `list`); rows are added
  only from verified figures, never invented.
- `charges.csv` — the ledger seed (one verified row: AWS $97.19 MTD,
  Dec 6, 2026). Installed into the data volume on first start only.

## How it runs on the host

Compose service `portcharge` (container `live-portcharge`), deployed
by `.github/workflows/deploy-portcharge.yml` → `ops/deploy-portcharge.sh`.
The entrypoint (`run.sh`) runs `follow_ports.py` every 60 seconds
(`FOLLOW_INTERVAL_SECONDS`).

Logs persist in the `portcharge-data` Docker volume, mounted at
`/data` in the container:

- `/data/ports_out.log.jsonl`
- `/data/runs.log`
- `/data/charges.csv`

Read or extend the ledger on the host:

    docker exec live-portcharge python3 /app/charges.py list
    docker exec live-portcharge python3 /app/charges.py add <source> <amount> <description...>

## Permissions (granted at Taylor's direction, Dec 8, 2026)

The follower's job is to see EVERY established connection on the host
WITH its process name/PID, so the service is given exactly the
privileges that takes — no more:

- `network_mode: host` — the container shares the host's network
  namespace; without it `ss` would see only the container's own
  connections, not the fleet's.
- `pid: host` — the container shares the host's PID namespace, so
  process name/PID resolution in `ss -p` covers every host process,
  not just the container's.
- Runs as root (the python:3.12-slim default) — `ss -p` only reveals
  process info for sockets owned by the caller's uid; root sees all
  users' processes.
- `cap_add: NET_ADMIN, NET_RAW` — the netlink diagnostic access `ss`
  uses to enumerate sockets with full detail.
- `portcharge-data:/data` read/write — its own log directory.

It publishes no ports and has no gateway route; it changes no other
service's behaviour.
