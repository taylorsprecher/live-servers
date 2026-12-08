#!/usr/bin/env python3
"""Teachback guard — watch the filed Legal File Distribution teachback
and its published section on the training website.

Checks:
  1. The filed document's MD5 still equals the value recorded at
     filing (2026-12-08). A mismatch means the record copy changed.
  2. The public site is fetched. Reachable + HTTP 200 means the
     link is alive, which is the pass (Taylor's decision, Dec 8,
     2026); whether the teachback anchor appears in the raw body is
     printed as information only — the share platform serves an app
     shell to plain HTTP clients, so the anchor normally never
     appears there even when the section is live, and content
     verification stays with browser inspection. From this machine
     the public link has been fetch-blocked before, so UNREACHABLE
     is reported as its own status, never as "missing". The exit
     code is driven only by the document check (check 1).

This guard reports only. Republishing the site runs through the
artifact edit + share flow, not through this script.
"""
import hashlib
import ssl
import urllib.request

DOC = "/home/hatch/workspace/user/files/Teachback_Legal_Distribution_2026-12-08.md"
DOC_MD5 = "b12c0ee4a9c37df46dbf7e0fc1c33f7e"
URL = ("https://muse.ai/s/911transedu-net-website-xkk6xaxm0ib1ak/"
       "-hQ_ySKdwECtNsqmEyusrdqJDfrhiRX9-5oxqk2dnI4")
ANCHOR = "legal-file-distribution-teachback"


def main():
    problems = 0
    h = hashlib.md5()
    try:
        with open(DOC, "rb") as fh:
            h.update(fh.read())
        if h.hexdigest() == DOC_MD5:
            print("DOC OK: filed teachback MD5 matches the filing record")
        else:
            print(f"DOC CHANGED: MD5 is now {h.hexdigest()}, "
                  f"filed as {DOC_MD5}")
            problems += 1
    except OSError as exc:
        print(f"DOC MISSING/UNREADABLE: {exc}")
        problems += 1

    try:
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            status = resp.status
            body = resp.read().decode("utf-8", "replace")
        anchor = ANCHOR in body
        if status == 200:
            print("SITE OK: link alive (HTTP 200; content verification is "
                  "by browser inspection)")
        else:
            print(f"SITE NOTE: page reachable, HTTP {status} "
                  f"(informational only, not a failure)")
        print(f"SITE INFO: teachback anchor in raw body: {anchor} "
              f"(informational only)")
    except Exception as exc:  # blocked route is a status, not a failure
        print(f"SITE UNREACHABLE from this machine: {type(exc).__name__}: {exc}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
