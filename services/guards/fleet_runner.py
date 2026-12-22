#!/usr/bin/env python3
"""Fleet runner — the fleet-host half of Taylor's guard suite.

Runs ONE pass of the site-facing checks and appends one JSON line
to /data/guards.log.jsonl (run.sh loops it every
${GUARD_INTERVAL_SECONDS:-900} seconds):

  1. link_verify routes (imported from link_verify.py): probe the
     training site's public share link via urllib and via curl and
     record each route's HTTP status / error and whether the
     teachback anchor is present. Pass = any route returns HTTP 200
     (link alive; Taylor's decision, Dec 8, 2026). Anchor presence is
     recorded as an informational field only: the share platform
     serves an app shell to plain HTTP clients, so the anchor
     normally never appears in the raw body even when the section is
     live; content verification stays with browser inspection. On
     Jasmine's VM both routes are blocked by that machine's egress
     proxy (403); the fleet host has its own egress, so this log is
     the honest record of whether the fleet can reach the link. A
     blocked route is recorded as an error on that route, never as
     "the link is down".

  2. teachback_guard SITE check (mirrors teachback_guard.py's second
     check): one urllib fetch of the same URL; HTTP 200 -> alive,
     other HTTP status -> http_<code>, fetch failure -> unreachable.
     The anchor is recorded as an informational field, never as a
     failure. The filed-document MD5 half of teachback_guard.py is
     VM-side only (the document is not on the fleet) and is NOT run
     here.

  3. gcloud_guard checks (added 2026-12-21, Taylor: "Make 24 hour
     protection" for the Google Cloud services, "Same as members
     and training site"): every route on both GKE Gateways, the
     same services direct, and a bare TCP connect to Cloud SQL's
     public IP — recorded under the record's "gcloud" key with an
     "all_ok" flag. See gcloud_guard.py for the pass criteria
     (content markers, because the Gateways' catch-all answers
     HTTP 200 with the Master Dossier page for unknown paths).

  4. auth0_guard checks (added 2026-12-22, Taylor: "Automate
     fixes" / "Wrap with 24 hour protection"): the Auth0 email
     path repaired the same morning — member sign-in page loads
     and the Auth0 tenant's discovery document answers — recorded
     under the record's "auth0" key with an "all_ok" flag.
     DETECTION ONLY: nothing about Auth0 or AWS configuration is
     ever changed from here. See auth0_guard.py.

The fleet services themselves (member site, MacLAN, usb, cport,
zillion/zillion2, vpn) are checked — and, within tight caps,
restarted — by the separate fleet-fixer service
(services/fleet-fixer), which appends its own lines carrying a
"fleet" key to this same log.

memory_lock.py and run_guards.py ship in this package for
completeness but are never executed on the fleet: the memory files
they protect live on Jasmine's VM.

Python standard library only (curl is used via link_verify's
subprocess route; the image installs it).
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from link_verify import ANCHOR, URL, route_curl, route_urllib  # noqa: E402
from gcloud_guard import gcloud_checks  # noqa: E402
from auth0_guard import auth0_checks  # noqa: E402

LOG = os.environ.get("GUARDS_LOG", "/data/guards.log.jsonl")


def probe(fn):
    try:
        code, body = fn()
        return {"http": code, "anchor": ANCHOR in body}
    except Exception as exc:  # blocked route is a status, not a failure
        return {"error": f"{type(exc).__name__}: {exc}"}


def teachback_site_check():
    """teachback_guard.py's SITE check, returning a status word.

    Alive = HTTP 200. The anchor is an informational field only and
    is never a failure (the share platform serves an app shell to
    plain HTTP clients; content verification is by browser
    inspection).
    """
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            status = resp.status
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return {"status": f"http_{exc.code}",
                "detail": f"page reachable, HTTP {exc.code}"}
    except Exception as exc:
        return {"status": "unreachable",
                "detail": f"{type(exc).__name__}: {exc}"}
    anchor = ANCHOR in body
    if status == 200:
        return {"status": "alive", "http": status, "anchor": anchor,
                "detail": "link alive (HTTP 200); anchor informational only"}
    return {"status": f"http_{status}", "http": status, "anchor": anchor,
            "detail": f"page reachable, HTTP {status}"}


def gcloud_section():
    """gcloud_guard's checks, failure-is-data like everything else
    in this suite: an exception here becomes the section's content,
    never a crashed pass."""
    try:
        return gcloud_checks()
    except Exception as exc:
        return {"all_ok": False,
                "error": f"{type(exc).__name__}: {exc}"}


def auth0_section():
    """auth0_guard's checks, failure-is-data like everything else
    in this suite: an exception here becomes the section's content,
    never a crashed pass."""
    try:
        return auth0_checks()
    except Exception as exc:
        return {"all_ok": False,
                "error": f"{type(exc).__name__}: {exc}"}


def one_pass():
    routes = {"urllib": probe(route_urllib), "curl": probe(route_curl)}
    verified = any(r.get("http") == 200 for r in routes.values())
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "url": URL,
        "link_verify": {"routes": routes, "verified": verified},
        "teachback_site": teachback_site_check(),
        "gcloud": gcloud_section(),
        "auth0": auth0_section(),
    }
    line = json.dumps(record, sort_keys=True)
    print(line, flush=True)
    with open(LOG, "a") as fh:
        fh.write(line + "\n")
    return record


if __name__ == "__main__":
    one_pass()
