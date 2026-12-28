#!/usr/bin/env python3
"""Google Cloud checks — the fleet-host guard suite's third check.

Added 2026-12-21 at Taylor's direction ("Make 24 hour protection"
for the Google Cloud services, "Same as members and training
site", "Automate reporting"): the services built in Google Cloud
project "My First Project" (project-8b271ff1-51c6-4956-9f2) get the
same guard treatment as the member and training sites — probed on
every fleet_runner pass (every ${GUARD_INTERVAL_SECONDS:-900}
seconds; 300 on the fleet) and recorded in the same
/data/guards.log.jsonl line, under the "gcloud" key.

Checks (pass criteria in parentheses):

  For EACH GKE Gateway IP (136.110.157.228 = taylor-gateway,
  8.233.219.16 = taylor-gateway-2), plain HTTP GETs of the nine
  routes. Content markers matter here: the Gateways' catch-all
  returns HTTP 200 with the 2,336,044-byte Master Dossier page for
  unknown paths, so a bare 200 proves nothing on a Gateway route.
    /                 (200 and body longer than 2,000,000 bytes —
                       the Dossier catch-all itself)
    /python/health    (200 and body contains "ok")
    /antigravity/     (200)
    /lambda/          (200)
    /bucket/          (200 and body contains
                       "taylorsprecher-org-storage")
    /vm/              (200 and body contains "taylor-vm-1")
    /appengine/health (200 and body contains "appengine-hello")
    /event-processor/ (200, body contains "Congratulations" AND
                       body shorter than 10,000 bytes — the
                       anti-fallthrough check: the real Cloud Run
                       page is ~4,930 bytes; the Dossier page
                       means the route fell through)
    /sql/             (200 and body contains "taylor-sql")

  The same services direct, bypassing the Gateways:
    https://hello-561655191769.us-west1.run.app/            (200)
    https://project-8b271ff1-51c6-4956-9f2.uw.r.appspot.com/health
                      (200 and body contains "appengine-hello")
    https://event-processor-service-561655191769.us-west1.run.app/
                      (200 and body contains "Congratulations")
    http://8.229.75.177/health
                      (200 and body contains "taylor-vm-1")

  Cloud SQL reachability: one TCP connect to the taylor-sql
  instance's public IP, port 5432 (pass = the connection opens).
  Taylor opened public connections on 2026-12-21. This is a bare
  socket connect and close — no login attempt, no credentials,
  no bytes sent.

  Triple wire (added 2026-12-28, Taylor: "Making wrapper triple
  wire"): the two proxied services that hang when a single route
  dies — /vm/ and /lambda/ — are ALSO judged as services over
  three independent wires each: via Gateway 1, via Gateway 2,
  and direct to the backend (the VM's /health; the Lambda
  Function URL, where a fast 403 is the healthy answer — the
  URL is IAM-auth, so unsigned gets 403 by design). A service
  is ok when at least one wire carries it, and the output names
  the carrying wire. The per-wire results stay in the gateways /
  direct sections exactly as before, so a dead wire is still
  recorded and reportable — it just no longer takes the whole
  service's check down while another wire carries it. all_ok
  follows the service verdicts for these two services; every
  other check still gates all_ok directly.

Every check returns a status dict; a failed or unreachable target
is recorded as data, never raised. gcloud_checks() itself also
never raises: fleet_runner treats this whole section the way it
treats a blocked probe route — a status in the log line, not a
crashed pass.

Python standard library only.
"""
import socket
import urllib.error
import urllib.request

TIMEOUT = 15

GATEWAY_IPS = ("136.110.157.228", "8.233.219.16")

# (path, contains-or-None, min_body_len-or-None, max_body_len-or-None)
GATEWAY_ROUTES = (
    ("/", None, 2_000_000, None),
    ("/python/health", "ok", None, None),
    ("/antigravity/", None, None, None),
    ("/lambda/", None, None, None),
    ("/bucket/", "taylorsprecher-org-storage", None, None),
    ("/vm/", "taylor-vm-1", None, None),
    ("/appengine/health", "appengine-hello", None, None),
    ("/event-processor/", "Congratulations", None, 10_000),
    ("/sql/", "taylor-sql", None, None),
)

# (name, url, contains-or-None)
DIRECT_CHECKS = (
    ("cloud_run_hello",
     "https://hello-561655191769.us-west1.run.app/", None),
    ("app_engine_health",
     "https://project-8b271ff1-51c6-4956-9f2.uw.r.appspot.com/health",
     "appengine-hello"),
    ("event_processor_service",
     "https://event-processor-service-561655191769.us-west1.run.app/",
     "Congratulations"),
    ("vm_health", "http://8.229.75.177/health", "taylor-vm-1"),
)

SQL_HOST = "35.247.53.170"
SQL_PORT = 5432

LAMBDA_URL = ("https://kwqbzhqlptaicqpmjpusfr4zqu0ableq"
              ".lambda-url.us-west-2.on.aws/")


def http_check(url, contains=None, min_len=None, max_len=None):
    """One HTTP GET reduced to a status dict. Never raises."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            status = resp.status
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return {"ok": False, "http": exc.code,
                "detail": f"page reachable, HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "http": None,
                "error": f"{type(exc).__name__}: {exc}"}
    problems = []
    if status != 200:
        problems.append(f"HTTP {status}")
    if contains is not None and contains not in body:
        problems.append(f"missing marker {contains!r}")
    if min_len is not None and len(body) <= min_len:
        problems.append(f"body {len(body)} bytes, want > {min_len}")
    if max_len is not None and len(body) >= max_len:
        problems.append(f"body {len(body)} bytes, want < {max_len}")
    if problems:
        return {"ok": False, "http": status, "bytes": len(body),
                "detail": "; ".join(problems)}
    return {"ok": True, "http": status, "bytes": len(body),
            "detail": "ok"}


def lambda_direct_check():
    """Wire 3 for the lambda service: the Function URL direct.

    The URL is IAM-auth (Taylor's equal-protections rule), so an
    unsigned GET gets a fast 403 by design — any HTTP response at
    all proves the wire is alive; a hang or a connection error is
    the failure. Never raises."""
    try:
        req = urllib.request.Request(LAMBDA_URL,
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return {"ok": True, "http": resp.status,
                    "detail": f"lambda answered HTTP {resp.status} direct"}
    except urllib.error.HTTPError as exc:
        return {"ok": True, "http": exc.code,
                "detail": f"lambda answered HTTP {exc.code} direct "
                          f"(403 = IAM auth holding, wire alive)"}
    except Exception as exc:
        return {"ok": False, "http": None,
                "error": f"{type(exc).__name__}: {exc}"}


def _wire(name, result):
    return {"wire": name, "ok": bool(result.get("ok"))}


def _service_verdict(wires):
    """wires: [(name, result), ...] in preference order. The
    service is ok when at least one wire carries it; carrying
    names the first live wire."""
    carrying = None
    for name, result in wires:
        if result.get("ok"):
            carrying = name
            break
    return {"ok": carrying is not None, "carrying": carrying,
            "wires": [_wire(name, result) for name, result in wires]}


def sql_tcp_check():
    """Bare TCP connect to Cloud SQL's public IP. Never raises,
    never sends a byte, never attempts a login."""
    try:
        with socket.create_connection((SQL_HOST, SQL_PORT), timeout=10):
            return {"ok": True, "status": "open",
                    "detail": f"tcp {SQL_HOST}:{SQL_PORT} accepts connections"}
    except Exception as exc:
        return {"ok": False, "status": "closed",
                "error": f"{type(exc).__name__}: {exc}"}


def gcloud_checks():
    """All Google Cloud checks as one log-ready dict. Never raises."""
    try:
        gateways = {}
        for ip in GATEWAY_IPS:
            routes = {}
            for path, contains, min_len, max_len in GATEWAY_ROUTES:
                routes[path] = http_check(f"http://{ip}{path}", contains,
                                          min_len, max_len)
            gateways[ip] = routes
        direct = {}
        for name, url, contains in DIRECT_CHECKS:
            direct[name] = http_check(url, contains)
        sql = sql_tcp_check()
        gw1, gw2 = GATEWAY_IPS
        triple_wire = {
            "vm": _service_verdict([
                ("gateway-1", gateways[gw1]["/vm/"]),
                ("gateway-2", gateways[gw2]["/vm/"]),
                ("direct", direct["vm_health"]),
            ]),
            "lambda": _service_verdict([
                ("gateway-1", gateways[gw1]["/lambda/"]),
                ("gateway-2", gateways[gw2]["/lambda/"]),
                ("direct", lambda_direct_check()),
            ]),
        }
        # all_ok: every check gates it directly EXCEPT the six
        # triple-wired wire entries, which gate it through their
        # service verdicts instead (one dead wire no longer takes
        # the service down while another wire carries it).
        all_ok = sql["ok"] and triple_wire["vm"]["ok"] \
            and triple_wire["lambda"]["ok"]
        for ip in GATEWAY_IPS:
            for path, result in gateways[ip].items():
                if path not in ("/vm/", "/lambda/"):
                    all_ok = all_ok and result["ok"]
        for name, result in direct.items():
            if name != "vm_health":
                all_ok = all_ok and result["ok"]
        return {"gateways": gateways, "direct": direct,
                "cloud_sql_tcp": sql, "triple_wire": triple_wire,
                "all_ok": all_ok}
    except Exception as exc:  # a guard bug is data too, not a crash
        return {"all_ok": False,
                "error": f"{type(exc).__name__}: {exc}"}


if __name__ == "__main__":
    import json
    print(json.dumps(gcloud_checks(), indent=2, sort_keys=True))
