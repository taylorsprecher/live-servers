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
        all_ok = True
        for ip in GATEWAY_IPS:
            routes = {}
            for path, contains, min_len, max_len in GATEWAY_ROUTES:
                result = http_check(f"http://{ip}{path}", contains,
                                    min_len, max_len)
                routes[path] = result
                all_ok = all_ok and result["ok"]
            gateways[ip] = routes
        direct = {}
        for name, url, contains in DIRECT_CHECKS:
            result = http_check(url, contains)
            direct[name] = result
            all_ok = all_ok and result["ok"]
        sql = sql_tcp_check()
        all_ok = all_ok and sql["ok"]
        return {"gateways": gateways, "direct": direct,
                "cloud_sql_tcp": sql, "all_ok": all_ok}
    except Exception as exc:  # a guard bug is data too, not a crash
        return {"all_ok": False,
                "error": f"{type(exc).__name__}: {exc}"}


if __name__ == "__main__":
    import json
    print(json.dumps(gcloud_checks(), indent=2, sort_keys=True))
