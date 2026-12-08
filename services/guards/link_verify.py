#!/usr/bin/env python3
"""Public link verifier — probe the training site's public share link
through every route this machine has, and report which routes work.

Routes tried, in order:
  1. Direct urllib fetch (honors the environment's proxy + CA bundle).
  2. curl subprocess (system CA handling).
A route "works" when it returns HTTP 200 — link alive is the pass
(Taylor's decision, Dec 8, 2026). Whether the teachback anchor
appears in the body is printed as information only: the share
platform serves an app shell to plain HTTP clients, so the anchor
normally never appears in the raw body even when the section is
live; content verification stays with browser inspection. The
verifier reports per-route status and never treats a blocked route
as proof the page is down — the share platform has blocked this
machine's direct fetches before while the link itself was live.
"""
import subprocess
import urllib.request

URL = ("https://muse.ai/s/911transedu-net-website-xkk6xaxm0ib1ak/"
       "-hQ_ySKdwECtNsqmEyusrdqJDfrhiRX9-5oxqk2dnI4")
ANCHOR = "legal-file-distribution-teachback"


def route_urllib():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def route_curl():
    out = subprocess.run(
        ["curl", "-s", "-L", "--max-time", "45", "-w", "\n%{http_code}", URL],
        capture_output=True, text=True, timeout=60)
    body, _, code = out.stdout.rpartition("\n")
    return int(code or 0), body


def main():
    any_ok = False
    for name, fn in [("urllib", route_urllib), ("curl", route_curl)]:
        try:
            code, body = fn()
            has = ANCHOR in body
            print(f"ROUTE {name}: HTTP {code}, anchor present: {has} "
                  f"(informational only)")
            if code == 200:
                any_ok = True
        except Exception as exc:
            print(f"ROUTE {name}: FAILED ({type(exc).__name__}: {exc})")
    print("LINK VERIFIED (alive) via at least one route" if any_ok
          else "LINK NOT VERIFIABLE from this machine (all routes blocked "
               "or no HTTP 200) — this does not prove the link is down")
    return 0 if any_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
