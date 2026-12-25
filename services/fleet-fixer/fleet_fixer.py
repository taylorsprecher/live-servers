#!/usr/bin/env python3
"""Fleet fixer — automated fixes for Taylor's fleet services,
wrapped in the 24-hour protection reporting.

Added 2026-12-22 at Taylor's direction: "Automate fixes" /
"Make it standing — automate fixes across my sites and services"
/ "Wrap with 24 hour protection" (~/AGENTS.md standing rule).

One pass (run.sh loops it every ${FLEET_FIX_INTERVAL_SECONDS:-300}
seconds) checks the allowlisted fleet services and appends ONE
JSON line to /data/guards.log.jsonl — the same log the guard
suite writes — under a "fleet" key, so the existing read-only
ops-guards-log export and the 24-hour protection report carry
these results with no new pipeline:

  For each allowlisted service: container state via the Docker
  socket, plus its health endpoint on host loopback (the same
  URLs the services' deploy scripts verify). The WireGuard
  services have no HTTP surface; for them, container-running
  is the whole check.

FIXES — only the two established, safe patterns, only for the
allowlist, and always verified:

  (a) container down (exited / dead / missing) -> start it
      (restart endpoint for a created-but-stopped container is
      start; a crashed one likewise), wait, re-check.
  (b) container up but health endpoint failing on TWO
      consecutive passes -> ONE restart, wait, re-check.

Anti-flap caps, persisted in /data/fixer-state.json:
  - at most one restart per service per 30 minutes (cooldown);
  - at most 3 restarts per service per rolling 24 hours.
  A fix suppressed by a cap, and any failure still present after
  a fix, is recorded as unresolved in the pass line and surfaces
  in the 24-hour protection report (report once, silent until
  it changes — Taylor's watch convention).

Hard boundaries: NEVER touches a container outside the allowlist
(not the gateway, not the guards, not itself, not the audited
stack); never deploys or rebuilds code; never handles
credentials; the only Docker write operations are start/restart
of allowlisted containers. FLEET_FIX_ENABLED=0 turns every pass
into detection-only (checks + log, no restarts).

Python standard library only. Docker is spoken to over the unix
socket with http.client — no docker CLI in the image.
"""
import http.client
import json
import os
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

LOG = os.environ.get("GUARDS_LOG", "/data/guards.log.jsonl")
STATE_PATH = os.environ.get("FIXER_STATE", "/data/fixer-state.json")
SOCKET_PATH = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
ENABLED = os.environ.get("FLEET_FIX_ENABLED", "1") == "1"

TIMEOUT = 10
SETTLE_SECONDS = 20
COOLDOWN_SECONDS = 1800          # >= 30 min between restarts of one service
DAILY_CAP = 3                    # max restarts per service per rolling 24h
DAY_SECONDS = 86400
HEALTH_FAIL_PASSES = 2           # consecutive failing passes before a (b) fix

# (key, container, health URL or None) — the ONLY containers this
# service may ever act on. Health URLs are the deploy scripts'
# own loopback verification URLs.
SERVICES = (
    ("members", "live-members", "http://127.0.0.1:18109/members/health"),
    ("maclan", "live-maclan", "http://127.0.0.1:18101/maclan/health"),
    ("usb", "live-usb", "http://127.0.0.1:18104/usb/api/status"),
    ("cport", "live-cport", "http://127.0.0.1:18108/metrics"),
    ("zillion", "live-zillion", "http://127.0.0.1:18126/zillion/health"),
    ("zillion2", "live-zillion2", "http://127.0.0.1:18131/zillion2/health"),
    ("vpn", "live-vpn", None),
    ("vpn2", "live-vpn2", None),
    # IoT dual-wire coverage (added 2026-12-25, Taylor: "Make ILot
    # duel wire"): the DNS bug filter rides BOTH tunnels as a
    # sidecar in each tunnel's network namespace; like the tunnels
    # themselves the filters speak DNS (UDP), not HTTP, so
    # container-running is the whole check. A down filter container
    # is restarted like any other allowlisted service — the filter
    # fails open by design, so a restart can only restore service.
    ("vpn-dns", "live-vpn-dns", None),
    ("vpn-dns2", "live-vpn-dns2", None),
    # The Wyze camera status tier (the fleet's IoT device-status
    # surface) joins the allowlist with its deploy script's own
    # loopback verification URL.
    ("wyze", "live-wyze", "http://127.0.0.1:18103/wyze/health"),
)
ALLOWLIST = frozenset(container for _k, container, _u in SERVICES)


# ------------------------------------------------------------------
# Docker over the unix socket (stdlib only)
# ------------------------------------------------------------------

class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path, timeout=TIMEOUT):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._socket_path)


class DockerClient:
    """The three Docker operations the fixer is allowed to use.
    inspect is a read; start/restart refuse any name outside the
    allowlist, enforced here as well as in the pass logic."""

    def __init__(self, socket_path=SOCKET_PATH):
        self._socket_path = socket_path

    def _request(self, method, path):
        conn = _UnixHTTPConnection(self._socket_path)
        try:
            conn.request(method, path)
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", "replace")
            return resp.status, body
        finally:
            conn.close()

    def inspect(self, name):
        """Container state dict, or None when the container does
        not exist. Raises on transport/API errors; the caller
        records those as data."""
        status, body = self._request("GET", f"/containers/{name}/json")
        if status == 404:
            return None
        if status != 200:
            raise RuntimeError(f"docker inspect {name}: HTTP {status}")
        return json.loads(body)

    def start(self, name):
        self._write(name, "start")

    def restart(self, name):
        self._write(name, "restart?t=10")

    def _write(self, name, action):
        if name not in ALLOWLIST:
            raise ValueError(f"refusing to {action} non-allowlisted {name}")
        verb = action.split("?")[0]
        status, _body = self._request("POST", f"/containers/{name}/{action}")
        if status not in (200, 204, 304):
            raise RuntimeError(f"docker {verb} {name}: HTTP {status}")


# ------------------------------------------------------------------
# Health + state
# ------------------------------------------------------------------

def http_health(url):
    """One health GET reduced to a status dict. Never raises."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        return {"ok": False, "http": exc.code,
                "detail": f"page reachable, HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "http": None,
                "error": f"{type(exc).__name__}: {exc}"}
    if status == 200:
        return {"ok": True, "http": status, "detail": "ok"}
    return {"ok": False, "http": status, "detail": f"HTTP {status}"}


def load_state(path=STATE_PATH):
    try:
        with open(path) as fh:
            state = json.load(fh)
        if isinstance(state, dict) and isinstance(state.get("services"), dict):
            return state
    except Exception:
        pass
    return {"services": {}}


def save_state(state, path=STATE_PATH):
    # PID-unique tmp name: the deploy workflow runs a one-shot pass
    # against the same /data volume while this container's loop is
    # live, and two writers sharing one tmp path raced on
    # os.replace (deploy run 51854407782, 2026-12-25: the one-shot
    # pass died with FileNotFoundError after the loop's pass renamed
    # the shared tmp first). Unique tmp names make the replace
    # last-writer-wins instead of fatal.
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh, sort_keys=True)
    os.replace(tmp, path)


def _service_state(state, key):
    return state["services"].setdefault(
        key, {"consecutive_failures": 0, "last_restart": None, "restarts": []})


def _fix_blocked(svc_state, now):
    """None when a fix may proceed, else the suppression reason."""
    last = svc_state.get("last_restart")
    if last is not None and now - last < COOLDOWN_SECONDS:
        return "cooldown"
    recent = [t for t in svc_state.get("restarts", []) if now - t < DAY_SECONDS]
    if len(recent) >= DAILY_CAP:
        return "daily_cap"
    return None


# ------------------------------------------------------------------
# One pass
# ------------------------------------------------------------------

def check_service(docker, http_get, container, url):
    """(entry, running, healthy) for one service. healthy is None
    for state-only services. Never raises."""
    info = docker.inspect(container)
    if info is None:
        return ({"container": container, "running": False,
                 "state": "missing", "ok": False}, False, None)
    running = bool(info.get("State", {}).get("Running"))
    entry = {"container": container, "running": running,
             "state": info.get("State", {}).get("Status", "unknown")}
    if not running:
        entry["ok"] = False
        return entry, False, None
    if url is None:
        entry["ok"] = True
        return entry, True, None
    health = http_get(url)
    entry["health"] = health
    entry["ok"] = bool(health["ok"])
    return entry, True, bool(health["ok"])


def one_pass(docker=None, http_get=None, state=None, now=None,
             sleep=None, log_path=LOG, state_path=STATE_PATH,
             enabled=ENABLED):
    """One check (+fix) pass. Returns the log record. All
    collaborators are injectable for the simulated-failure tests.
    A failure anywhere is recorded as data, never raised."""
    docker = docker if docker is not None else DockerClient()
    http_get = http_get if http_get is not None else http_health
    state = state if state is not None else load_state(state_path)
    now = time.time() if now is None else now
    sleep = sleep if sleep is not None else time.sleep

    services = {}
    fixes = []
    unresolved = []
    for key, container, url in SERVICES:
        svc = _service_state(state, key)
        try:
            entry, running, healthy = check_service(
                docker, http_get, container, url)
        except Exception as exc:  # docker unreachable etc. = data
            entry = {"container": container, "ok": False,
                     "error": f"{type(exc).__name__}: {exc}"}
            running, healthy = False, None
        services[key] = entry
        if entry["ok"]:
            svc["consecutive_failures"] = 0
            continue

        # Failure. Decide whether a fix applies.
        if not running:
            reason, candidate = "container_down", True
        elif healthy is False:
            svc["consecutive_failures"] += 1
            reason = "health_failing"
            candidate = svc["consecutive_failures"] >= HEALTH_FAIL_PASSES
        else:
            reason, candidate = "check_error", False

        if not candidate:
            unresolved.append(key)
            continue
        if not enabled:
            fixes.append({"service": key, "action": "none",
                          "reason": reason, "suppressed": "fix_disabled"})
            unresolved.append(key)
            continue
        blocked = _fix_blocked(svc, now)
        if blocked:
            fixes.append({"service": key, "action": "none",
                          "reason": reason, "suppressed": blocked})
            unresolved.append(key)
            continue

        action = "restart" if running else "start"
        fix = {"service": key, "action": action, "reason": reason}
        try:
            if running:
                docker.restart(container)
            else:
                docker.start(container)
            svc["last_restart"] = now
            svc["restarts"] = [t for t in svc.get("restarts", [])
                               if now - t < DAY_SECONDS] + [now]
            sleep(SETTLE_SECONDS)
            after, after_running, after_healthy = check_service(
                docker, http_get, container, url)
            fix["verified"] = bool(after["ok"])
            fix["after"] = {"running": after_running,
                            "health_ok": after_healthy}
            services[key] = after
            if after["ok"]:
                svc["consecutive_failures"] = 0
            else:
                unresolved.append(key)
        except Exception as exc:
            fix["verified"] = False
            fix["error"] = f"{type(exc).__name__}: {exc}"
            unresolved.append(key)
        fixes.append(fix)

    record = {
        "ts": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "fleet": {
            "services": services,
            "all_ok": not unresolved,
            "fixes": fixes,
            "unresolved": unresolved,
            "fix_enabled": enabled,
        },
    }
    line = json.dumps(record, sort_keys=True)
    print(line, flush=True)
    with open(log_path, "a") as fh:
        fh.write(line + "\n")
    save_state(state, state_path)
    return record


if __name__ == "__main__":
    one_pass()
