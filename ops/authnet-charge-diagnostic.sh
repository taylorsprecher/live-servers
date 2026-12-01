#!/usr/bin/env bash
# Charge diagnostic (2026-12-01): after the credential fix, the
# site's first real card attempt got PAST Accept.js (the token
# minted) and the ledger's charge came back E00003 — Authorize.net
# schema validation, "the request itself was malformed". E00003
# responses carry a specific text naming the offending element;
# the ledger's error translation keeps only the code, so the field
# name never reached the buyer page. This diagnostic reads the
# payledger container's own log lines around the failed charge —
# the ApiError print includes the gateway's code AND text — and
# shows them. No credential values, no nonces, no card data exist
# in those lines.
set -u
cd /home/deploy/live-servers
echo "=== payledger log lines mentioning E00003 / ApiError / CHARGE (last 40) ==="
docker compose logs --no-color --tail=3000 payledger 2>/dev/null \
  | grep -iE "E00003|ApiError|CHARGE FAILED" | tail -40 || true
echo "=== end ==="
echo "=== gateway raw-text probe (authenticateTestRequest, NO charge) ==="
# The credential check already proves auth passes; this probe exists
# to show the gateway's raw response shape from this host. It moves
# no money and uses the container's own credentials.
docker compose exec -T payledger python3 - << 'PYEOF' || true
import json, sys
sys.path.insert(0, "/app")
try:
    from app_pkg import authnet
except Exception:
    import importlib, pkgutil
    print("import path differs; probe skipped")
    raise SystemExit(0)
cfg = authnet.AuthNetConfig()
try:
    resp = authnet.authenticate(cfg)
    print("authenticateTestRequest: OK, keys:", sorted(resp.keys()))
except authnet.ApiError as err:
    print("ApiError code:", err.code)
    print("ApiError text:", err.text)
PYEOF
echo "=== probe end ==="
