# Guards — fleet host install

Taylor's Python guard suite (built Dec 8, 2026 in
`~/workspace/tools/guards/` on Jasmine's VM), installed on the fleet
host (52.41.84.116) Dec 8, 2026 at Taylor's direction ("Install and
deploy"), following the port-charge-log install of the same day.

## What runs on the fleet — and what does not

The **site-facing** checks run here, via `fleet_runner.py`
(one pass every 5 minutes, `GUARD_INTERVAL_SECONDS`), plus the
Google Cloud checks added 2026-12-21 (see the last section):

- `link_verify.py` routes — probe the training site's public share
  link (urllib + curl) and record each route's status and whether the
  teachback anchor `legal-file-distribution-teachback` is present.
  **Pass = any route returns HTTP 200 (link alive)** — Taylor's
  decision, Dec 8, 2026. Anchor presence is recorded as information
  only and is never a failure: the share platform serves an app
  shell to plain HTTP clients, so the anchor normally never appears
  in the raw body even when the section is live; content
  verification stays with browser inspection. On Jasmine's VM both
  routes are blocked by that machine's egress proxy; the fleet has
  its own egress, and this service's log is the honest record of
  whether the fleet can reach the link.
- The **site half** of `teachback_guard.py` — one fetch of the same
  page: HTTP 200 → `alive`, other HTTP status → `http_<code>`,
  fetch failure → `unreachable`; the anchor rides along as an
  informational field.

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
  URL, per-route link results (`http`/`anchor` or `error`; `anchor`
  is informational only), the overall `verified` flag (true when any
  route returned HTTP 200), and the teachback site status
  (`alive` / `http_<code>` / `unreachable`).

Read it on the host:

    docker exec live-guards sh -c 'tail -n 5 /data/guards.log.jsonl'
    docker exec live-guards python3 /app/fleet_runner.py   # one extra pass now

## Google Cloud checks (2026-12-21)

At Taylor's direction ("Make 24 hour protection" for the Google
Cloud services, "Same as members and training site", "Automate
reporting"), `fleet_runner.py` now also runs `gcloud_guard.py` on
every pass and records the results in the same log line under the
**`gcloud`** key, with an `all_ok` flag. The checks, all against
Google Cloud project "My First Project"
(project-8b271ff1-51c6-4956-9f2):

- **Both GKE Gateways** (136.110.157.228 and 8.233.219.16), nine
  routes each: `/`, `/python/health`, `/antigravity/`, `/lambda/`,
  `/bucket/`, `/vm/`, `/appengine/health`, `/event-processor/`,
  `/sql/`. Content markers decide the pass, not the bare status:
  the Gateways' catch-all answers HTTP 200 with the 2,336,044-byte
  Master Dossier page for unknown paths, so `/` must return that
  page (> 2,000,000 bytes), `/event-processor/` must return the
  small Cloud Run "Congratulations" page (< 10,000 bytes — the
  anti-fallthrough check), and `/bucket/`, `/vm/`,
  `/appengine/health` and `/sql/` must carry their service
  markers.
- **The same services direct**: Cloud Run `hello`, App Engine
  `/health`, the event-processor Cloud Run service, and the
  taylor-vm-1 status server on its external IP.
- **Cloud SQL reachability**: a bare TCP connect to the
  taylor-sql public IP on port 5432 (pass = the connection
  opens). No login attempt, no credentials — Taylor opened
  public connections the same day.

A failed or unreachable target is recorded as data in the line,
never a crashed pass — the same failure-is-a-status rule as the
link probes. Reporting is automated by the
`gcloud-protection-report` cron (every 24 hours, per Taylor's
Dec 18 watch cadence): it reads the newest lines through the
read-only **ops-guards-log** workflow and reports to Taylor only
on a failure, a state change, or a stale guard log; clean windows
stay silent.

## Auth0 email-path checks (2026-12-22)

At Taylor's direction the same morning ("Automate fixes" /
"Wrap with 24 hour protection"), after the Auth0 email-code
delivery repair (Auth0's provider wired to Amazon SES, domain
identity 911transedu.net in us-west-2), `fleet_runner.py` also
runs `auth0_guard.py` on every pass and records the results in
the same log line under the **`auth0`** key, with an `all_ok`
flag:

- **sign_in_page** — the member sign-in page that starts the
  password + Auth0 flow loads (HTTP 200).
- **auth0_tenant** — the Auth0 tenant's discovery document
  answers and names its own issuer.

**Detection only.** Nothing about Auth0 or AWS configuration is
ever changed from the fleet (the host holds no AWS credentials,
by design, so the SES identity itself is not API-checkable from
here — these checks watch everything around it). Failures ride
the same 24-hour protection report as the gcloud section.

## Fleet service checks and fixes (2026-12-22)

The fleet services themselves (members, maclan, usb, cport,
zillion, zillion2, vpn, vpn2) are checked — and, within tight
caps, restarted — by the separate **fleet-fixer** service
(`services/fleet-fixer`), which appends its own lines carrying
a **`fleet`** key to this same log. The guards stay read-only;
the fixer is the suite's only acting half. See
`services/fleet-fixer/README.md` for the fix patterns, caps,
and boundaries.
