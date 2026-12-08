#!/usr/bin/env python3
"""Teachback guard — watch the filed Legal File Distribution teachback
and its published section on the training website.

Checks:
  1. The filed document's MD5 still equals the value recorded at
     filing (2026-12-08). A mismatch means the record copy changed.
  2. The public site is fetched; if reachable, the teachback anchor
     (legal-file-distribution-teachback) must be present. From this
     machine the public link has been fetch-blocked before, so
     UNREACHABLE is reported as its own status, never as "missing".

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
            body = resp.read().decode("utf-8", "replace")
        if ANCHOR in body:
            print("SITE OK: teachback anchor present on the public page")
        else:
            print("SITE CHANGED: page reachable but teachback anchor absent")
            problems += 1
    except Exception as exc:  # blocked route is a status, not a failure
        print(f"SITE UNREACHABLE from this machine: {type(exc).__name__}: {exc}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
