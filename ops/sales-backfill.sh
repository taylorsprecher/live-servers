#!/usr/bin/env bash
# Historical sales backfill (Taylor, 2026-11-29: backfill the
# GoDaddy CCCE sales into the sales tracker). Runs the backfill
# inside the live members container (idempotent — INSERT OR IGNORE
# on the HIST- refs), then regenerates the owner snapshot CSV from
# the live export code and prints reconciliation counts only (no
# buyer data in the log; the CSV travels as the workflow artifact).
set -euo pipefail

echo "== backfill =="
docker exec live-members python3 sales_backfill.py

echo "== snapshot =="
docker exec live-members python3 sales_snapshot.py > "$HOME/Sales_Tracker.csv"
echo "snapshot rows (including header): $(wc -l < "$HOME/Sales_Tracker.csv")"

echo "== member-site counts =="
docker exec -i live-members python3 - <<'PY'
import os
import sqlite3

db = sqlite3.connect(os.environ.get("MEMBERS_DB_PATH", "/data/members.db"))
print("historical_sales rows:",
      db.execute("SELECT COUNT(*) FROM historical_sales").fetchone()[0])
print("historical_sales total cents:",
      db.execute("SELECT COALESCE(SUM(usd_cents),0) FROM historical_sales").fetchone()[0])
for row in db.execute(
    "SELECT method, status, COUNT(*) FROM manual_orders "
    "GROUP BY method, status ORDER BY method, status"
):
    print("manual_orders", row)
print("payments rows:", db.execute("SELECT COUNT(*) FROM payments").fetchone()[0])
print("members:", db.execute("SELECT COUNT(*) FROM members").fetchone()[0])
print("access rows:", db.execute("SELECT COUNT(*) FROM access").fetchone()[0])
PY
