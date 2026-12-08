#!/usr/bin/env python3
"""Fleet runner — the fleet-host half of Taylor's guard suite.

Runs ONE pass of the two site-facing checks and appends one JSON line
to /data/guards.log.jsonl (run.sh loops it every
${GUARD_INTERVAL_SECONDS:-900} seconds):

  1. link_verify routes (imported from link_verify.py): probe the
     training site's public share link via urllib and via curl and
     record each route's HTTP status / error and whether the
     teachback anchor is present. On Jasmine's VM both routes are
     blocked by that machine's egress proxy (403); the fleet host has
     its own egress, so this log is the honest record of whether the
     fleet can reach the link. A blocked route is recorded as
     unreachable, never as "the link is down".

  2. teachback_guard SITE check (mirrors teachback_guard.py's second
     check): one urllib fetch of the same URL; anchor present -> ok,
     reachable without the anchor -> changed, fetch failure ->
     unreachable. The filed-document MD5 half of teachback_guard.py
     is VM-side only (the document is not on the fleet) and is NOT
     run here.

memory_lock.py and run_guards.py ship in this package for
completeness but are never executed on the fleet: the memory files
they protect live on Jasmine's VM.

Python standard library only (curl is used via link_verify's
subprocess route; the image installs it).
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from link_verify import ANCHOR, URL, route_curl, route_urllib  # noqa: E402

LOG = os.environ.get("GUARDS_LOG", "/data/guards.log.jsonl")


def probe(fn):
    try:
        code, body = fn()
        return {"http": code, "anchor": ANCHOR in body}
    except Exception as exc:  # blocked route is a status, not a failure
        return {"error": f"{type(exc).__name__}: {exc}"}


def teachback_site_check():
    """teachback_guard.py's SITE check, returning a status word."""
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8", "replace")
    except Exception as exc:
        return {"status": "unreachable",
                "detail": f"{type(exc).__name__}: {exc}"}
    if ANCHOR in body:
        return {"status": "ok", "detail": "anchor present on public page"}
    return {"status": "changed",
            "detail": "page reachable but teachback anchor absent"}


def one_pass():
    routes = {"urllib": probe(route_urllib), "curl": probe(route_curl)}
    verified = any(r.get("http") == 200 and r.get("anchor")
                   for r in routes.values())
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "url": URL,
        "link_verify": {"routes": routes, "verified": verified},
        "teachback_site": teachback_site_check(),
    }
    line = json.dumps(record, sort_keys=True)
    print(line, flush=True)
    with open(LOG, "a") as fh:
        fh.write(line + "\n")
    return record


if __name__ == "__main__":
    one_pass()
