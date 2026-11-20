# Running the Replit sandbox

This workspace's Run workflow starts the isolated stack in
`docker-compose.replit.yml` via `python3 run_stack.py` and exposes
the plain-HTTP gateway on port 5000. The launcher binds immediately, before
starting Docker in the background, and shows a refreshing "Stack starting"
page until nginx answers. Build failures show an explicit error page and
leave diagnostic output in the Run console. The script supplies a TCP relay because
Replit does not detect Docker's daemon-owned listener as a workflow port.
Docker publishes no ports: the relay forwards all bytes from 5000 directly
to nginx's internal container address on port 5000.
Each Run recreates only the gateway container to pick up atomically replaced
nginx config mounts. Gateway redirects remain relative, preserving Replit's
external HTTPS address rather than leaking the internal HTTP port.
It includes only MacLAN, Xbox Cloud Saves, Wyze's credential-free status demo,
USB-SOVEREIGN, AirCore, FMP, Cell Tower LAN, C-Port, Member Site, Spec Matrix,
Portal, SyncFlow, and the gateway. It does not use the production Compose
file, production TLS, host networking, host `.env` values, or host paths.

The Xbox signing and transfer-token keys and Cell Tower master key are fresh,
development-only Replit environment values. USB-SOVEREIGN AWS sinks are off
and run with the simulator. Wyze's real camera bridge is not included: that
would require authentic Wyze account credentials.

To start manually, run:

```sh
python3 run_stack.py
```

The gateway routes the services under `/maclan/`, `/xbox/`, `/wyze/`, `/usb/`,
`/aircore/`, `/fmp/`, `/celltower/`, `/cport/`, `/members/`, `/specmatrix/`,
`/portal/`, and `/syncflow/`.

The Docker runtime network is internal-only (no outbound route). The
gateway rewrites production fleet URLs in responses to sandbox-relative
paths and enforces a same-origin browser content policy. External content
such as remote video embeds is intentionally unavailable. C-Port MQTT
publishing has no broker and is disabled by the app; its simulator,
Prometheus endpoint, and batch writer still run.

Compose is launched with `--env-file /dev/null` so no local or host `.env`
is loaded. The required generated values come from Replit's development
environment variables, not the real fleet. They are disposable sandbox
values, not production credentials; never reuse them outside this sandbox.
No production deploy scripts or GitHub workflows should be run here.

## Verified service status

All 13 containers started successfully. The following paths returned HTTP
200 through the Replit development URL, not just from inside Docker:

| Service | Gateway check | Result |
| --- | --- | --- |
| Gateway | `/` | Running |
| MacLAN | `/maclan/`, `/maclan/health` | Running; simulated local network |
| Xbox Cloud Saves | `/xbox/ui/`, `/xbox/health` | Running; local authentication and storage |
| Wyze status demo | `/wyze/`, `/wyze/health` | Running; mock camera state only |
| USB-SOVEREIGN | `/usb/`, `/usb/api/status` | Running; simulated hardware, AWS off |
| AirCore | `/aircore/`, `/aircore/api/state` | Running; local demo |
| FMP | `/fmp/`, `/fmp/api/health` | Running; local S3 stand-in |
| Cell Tower LAN | `/celltower/`, `/celltower/api/health` | Running; simulator and SQLite |
| C-Port | `/cport/metrics` | Running; metrics and batch processing |
| Member Site | `/members/`, `/members/health` | Running; sandbox-local accounts/data |
| Spec Matrix | `/specmatrix/`, `/specmatrix/health` | Running |
| Portal | `/portal/`, `/portal/health` | Running; fleet probes rewritten locally |
| SyncFlow | `/syncflow/`, `/syncflow/health` | Running |

Additional checks passed: Xbox's complete login/upload/download/list/delete
round trip through the Replit URL, USB and FMP WebSocket handshakes, FMP SSE,
and blocked container outbound connectivity. The gateway index, MacLAN,
and Portal were visually checked.

The **real Wyze camera bridge is not configured and is not runnable without
real account credentials and the required camera/LAN setup**. Its demo
status tier does not indicate live camera connectivity. C-Port has no MQTT
broker, so MQTT publishing is disabled; serial hardware and external cloud
connections are intentionally not provided. Files Library and other
services not in the explicitly requested list are not started, even if
imported pages retain references to them.
