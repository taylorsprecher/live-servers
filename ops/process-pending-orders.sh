#!/usr/bin/env bash
# Manual-order backlog auto-processing (Taylor, 2026-11-30:
# "No waiting in cash app" / "Or any"). Runs
# process_pending_orders.py inside the live members container:
# every still-pending manual order is granted + stamped
# auto-processed through the site's own store function.
# Idempotent. The log lists each processed order (buyer email,
# product, rail, amount, when placed) because Taylor directed
# the exact list be reported back.
set -euo pipefail

docker exec live-members python3 process_pending_orders.py

echo "== pending manual orders remaining =="
docker exec -i live-members python3 - <<'PY'
import os
import sqlite3

db = sqlite3.connect(os.environ.get("MEMBERS_DB_PATH", "/data/members.db"))
print("pending:", db.execute(
    "SELECT COUNT(*) FROM manual_orders WHERE status = 'pending'"
).fetchone()[0])
PY
