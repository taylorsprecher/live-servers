# Docker-free sandbox publishing

## Approval and boundaries

The user explicitly approved implementing application-level restrictions
after being informed that native publishing cannot provide Docker-equivalent
deny-all outbound networking and that deployment-local data is not durable.
This is not permission to publish, purchase compute, use real fleet keys,
or migrate data. If a network firewall becomes mandatory, stop: this native
runtime does not satisfy that requirement.

No production Compose, host `.env`, real host paths, production TLS,
GitHub operations, real Wyze bridge, USB hardware/cloud credentials, VPN,
proxy, ledger, Files Library, or alternate gateway is started here.

## Runtime manifest

`run_stack.py` is stdlib-only and binds `0.0.0.0:5000` before loading native
dependencies or starting any service. While starting it returns a refreshing,
non-cacheable startup page; a failed child/startup returns an honest 503 page.
After readiness it forwards unmodified bytes to nginx at `127.0.0.1:5100`.

`scripts/native_stack.py` defines the explicit process/environment manifest:

| App | Internal HTTP port | Real entry point | Public prefix |
| --- | --- | --- | --- |
| MacLAN | 5111 | uvicorn `app.main:app`, backend directory | `/maclan/` |
| Xbox Cloud Saves | 5112 | uvicorn `app:app`, backend directory | `/xbox/` → `/xbox/ui/` |
| Wyze status demo | 5113 | uvicorn `backend.main:app` | `/wyze/` |
| USB-SOVEREIGN | 5114 | Python `backend/main.py`, simulated plant | `/usb/` |
| AirCore | 5115 | Python `backend/server.py` | `/aircore/` |
| FMP | 5116 | Node `backend/server.js`, local object store | `/fmp/` |
| Cell Tower LAN | 5117 | Node 24 `backend/server.js` + supervised `backend/simulator.js` | `/celltower/` |
| C-Port | 5118 | Python `pipeline.py --simulate`, MQTT off | `/cport/`, `/cport/metrics` |
| Member Site | 5119 | Python `app.py` | `/members/` |
| Spec Matrix | 5120 | Python `app.py` | `/specmatrix/` |
| Portal | 5121 | Python `app.py` | `/portal/` |
| SyncFlow | 5122 | Python `app.py` | `/syncflow/` |

Every HTTP backend and nginx binds loopback only; Cell Tower's UDP receiver
also binds loopback, on 5131. C-Port's root is its real Prometheus response,
not a placeholder UI. Only the Python relay is mapped externally.

Children have independent process groups. Shutdown terminates all groups,
waits, kills unresponsive groups, and closes active relay connections. A
child exit fails the whole native stack, stops siblings, and leaves the
public error page available until Run is restarted.

The native nginx configuration is generated from `gateway-replit/nginx.conf`,
retaining prefixes (except C-Port's deliberate strip), relative redirects,
forwarded host/HTTPS protocol, WebSockets, unbuffered SSE, response URL
rewrites, and same-origin browser policy. Native access logs are disabled
so signed transfer URLs are not written to logs. nginx uses writable
sandbox temp paths and its special `stderr` log target.

## Data and environments

Each service has its own `.sandbox-native/<service>/` directory, including
USB event/batch logs, Member Site content/uploads, and FMP's copied local
demo objects. Docker volumes are untouched. `.sandbox-native/` and test
outputs in `generated-artifacts/` are ignored by Git and publishing.

The supervisor constructs environments from a fixed allowlist rather than
copying `os.environ`. There are no inherited workspace secrets, cloud
credentials, proxy variables, host configuration files, or application
integration settings. Every process gets explicit loopback ports and local
data locations. Sandbox signing/master keys are generated with secure random
values in memory at startup, never stored in plan files or logs. They rotate
on restart. The Docker fallback also receives fresh sandbox keys via an
allowlist, with `--env-file /dev/null`.

Member Site's external reachability probes return an explicit disabled
result; they do not probe the real fleet. Its external price quotes and
GoDaddy payment links are disabled. Browser links for unavailable external
training/media/payment content point to a local explanatory 403 response.
These application controls are not a kernel/network firewall or a
security boundary against modified backend code.

**Local SQLite/files may reset when a deployment restarts or is republished.**
Do not store anything irreplaceable. No Docker-volume migration or durable
database/storage migration was performed. Keep SQLite for Cell Tower;
never change its storage engine to make startup succeed.

## Reproducible build and startup

The `.replit` configuration uses Python 3.12, Node 24 and nginx. It prepares
a Reserved VM target with:

```sh
# Build (dependency downloads only here, never at application startup):
UV_PROJECT_ENVIRONMENT=.pythonlibs uv sync --frozen --no-install-project
.pythonlibs/bin/python scripts/build_native.py

# Run:
python3 run_stack.py --runtime native

# Preserved Docker alternative, only where a Docker daemon is available:
python3 run_stack.py --runtime docker
```

The build validates Python dependencies, Node 24's real SQLite capability,
nginx, and MacLAN's committed `/maclan/` production assets. That prebuilt UI
is the same asset directory the original Dockerfile consumes; it needs no
runtime compilation or download. Source UI changes must regenerate that
production build before publishing. The stdlib launcher itself does not
install packages or fetch remote assets.

## Checks

```sh
python3 -m unittest discover -s tests -v
python3 scripts/verify_native.py --base "https://<actual-development-or-deployment-host>"
```

The native integration test uses disposable data and distinct staging ports
(15600, 15611–15622, UDP 15631). It starts every actual backend and checks all
routes, same-origin redirects, SQLite and simulator readings, WebSocket
messages, SSE events, Xbox login/upload/download/list/delete, deliberate
child failure, group cleanup and a second clean startup. Launcher tests
cover immediate listening while native startup is deliberately delayed.
The full route, WebSocket, SSE and save checks also passed through the
external development HTTPS address after switching Run to native mode.
The verification script requires an explicit base URL; it has no fleet
address default. Before checking a published app, obtain its actual URL
from deployment metadata rather than guessing it.

## VM proposal and remaining publication steps

The smallest documented shared Reserved VM option is **0.5 vCPU / 2 GiB RAM**.
Propose this first rather than buying a larger machine. A local staging
sample for all 16 processes (launcher, 12 backends, simulator, nginx master
and worker) was about 681 MiB combined RSS and 5.2% summed lifetime CPU.
That is a smoke-test observation, not a load benchmark or a VM guarantee.
Source: https://docs.replit.com/billing/aug-cloud-billing-updates

The native build/run commands and VM target are configured. The exact
available machine selection, limits and price remain to be confirmed in
the user's Publishing settings; no compute purchase or payment step was
taken. Do not increase resources or accept charges automatically.

There was no active deployment when metadata was checked, so there is no
verified production URL. This task does not publish. After the user elects
to publish the merged changes, obtain the actual URL from deployment
metadata and verify `/` and every prefix in the table, plus saves and
streams. Until then, live-runtime verification remains unavailable.
