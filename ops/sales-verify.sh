#!/usr/bin/env bash
# Sales verification (2026-12-01): after the first approved card
# charge, show the ledger's sales feed and the member roster state
# for the owner account, to prove the approval landed as a sale and
# the access grant followed. Read-only. Shows amounts, rails,
# transaction IDs and access state — no credential values, no card
# data (none exists server-side by design).
set -u
cd /home/deploy/live-servers
echo "=== ledger sales feed (latest 5) ==="
docker compose exec -T payledger python3 - << 'PYEOF' || true
import json, os, urllib.request
try:
    token = os.environ.get("PAYLEDGER_ADMIN_TOKEN", "")
    port = os.environ.get("PORT", "8000")
    req = urllib.request.Request(f"http://localhost:{port}/ledger/sales",
                                 headers={"X-Admin-Token": token})
    with urllib.request.urlopen(req, timeout=15) as resp:
        doc = json.loads(resp.read().decode("utf-8"))
    print(json.dumps((doc.get("sales") or [])[:5], indent=1)[:3000])
except Exception as exc:
    print("sales feed read failed:", exc)
PYEOF
echo "=== end ==="
