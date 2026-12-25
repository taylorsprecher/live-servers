# Fleet fixer — fleet host install

Automated fixes for Taylor's fleet services, added 2026-12-22 at
Taylor's direction ("Automate fixes" / "Make it standing —
automate fixes across my sites and services" / "Wrap with
24 hour protection"; standing rule in ~/AGENTS.md).

## What it does

`fleet_fixer.py` runs one pass every 5 minutes
(`FLEET_FIX_INTERVAL_SECONDS`) over an allowlist of eight fleet
services — members, maclan, usb, cport, zillion, zillion2, vpn,
vpn2, vpn-dns, vpn-dns2, wyze — checking each container's state over the Docker socket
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

## Page fixer (added 2026-12-25, Taylor: "Make all working")

`page_fixer.py` runs right after `fleet_fixer.py` in the same
loop: the page/flow-level half. Where the fleet fixer watches
whether the services are UP, the page fixer watches whether
the pages and flows Taylor uses are RIGHT, on both public
hosts (members.911transedu.net and 911transedu.net):

- `/buy` and each product buy page (ccce, emspr, packet,
  emspackage): 200 with the card-payment section AND the
  "Card payment is live" wording; the Phonolium add-on
  pointer page standing;
- `/ledger/health` on both hosts: status ok, Authorize.net
  enabled + configured, env production;
- `/members/buy[/<key>]` on the members host: still 301ing
  to the training site (the member site stopped selling
  2026-12-25);
- `/members/teachbacks` on both hosts: the 303 sign-in gate;
- the six reality prototypes (glasslogin, glassui, reviveai,
  shopadmin, dbmonitor, myfinance): 200 or the owner-gate
  answer, never a 5xx;
- `/members/apps`: 200 with no buy tiles;
- `/members/attack-watch` and `/members/aws-feed`: the 303
  sign-in gate standing (they are member-gated), and a fresh
  data date — read from the page files inside the members
  container via the Docker archive API, a pure read, since
  an anonymous probe never sees the gated data block
  (today, Los Angeles; yesterday before 09:30 local, ahead
  of the ~0901 refresh);
- the Auth0 callback configuration: read from the
  live-members container's own config (never by starting a
  sign-in — that would mint a member's email code), the
  effective callback must be the training-site URL;
- the Instagram gallery: a route-exists probe over the
  candidate paths, dormant until the page lands, then the
  standing 200/303 check.

Fix ladder for a failure that survives a 15-second re-check,
established safe fixes only, one incident at a time:

1. **Restart** live-members (the fleet fixer's own
   allowlist-enforced client) for members-implicated checks —
   at most one restart per 30 minutes (a restart by EITHER
   fixer starts the shared cooldown; both state files are
   consulted) and at most 3 per rolling 24 hours from this
   module, persisted in `/data/page-fixer-state.json`.
2. **Redeploy the last-good state**: recreate live-members
   from the members image recorded the last time a full
   pass was green, with the container's inspected
   configuration carried over verbatim (host .env switches,
   including the card switch, ride along) — at most one per
   rolling 24 hours, only after a restart failed to verify.
   The fleet host holds no GitHub credentials, so no host
   process can dispatch the deploy-members workflow; this
   recreate is its on-host equivalent. If the recorded
   image was pruned, the step is suppressed.
3. **Report-only** beyond that: the ledger (another
   service), the buy redirects (gateway config — never
   touched), stale data dates (the refresh jobs' domain),
   and the Auth0 callback value (configuration data).
   Payments, grants, accounts, and data are never touched.

Each pass appends one JSON line (a `pages` key: per-check
results, `all_ok`, `fixes`, `unresolved`, a failure
`signature`) to the same guards log; `PAGE_FIX_ENABLED=0`
makes the passes detection-only. Simulated-failure tests:
`test_page_fixer.py` (16 scenarios).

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
