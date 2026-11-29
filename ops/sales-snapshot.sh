#!/usr/bin/env bash
# Owner sales snapshot (Taylor, 2026-11-29: "Make trackable
# through CSV"). Generates the unified sales tracker CSV from the
# LIVE member-site database + payment-ledger feed, inside the
# running members container — the exact code the owner's
# /members/desk/sales.csv download uses — and prints reconciliation
# counts (counts only, no buyer data) to stdout. The CSV lands at
# ~/Sales_Tracker.csv on the host for the workflow to collect.
set -euo pipefail

docker exec live-members python3 sales_snapshot.py > "$HOME/Sales_Tracker.csv"
echo "snapshot rows (including header): $(wc -l < "$HOME/Sales_Tracker.csv")"

echo "== member-site counts =="
docker exec -i live-members python3 - <<'PY'
import os
import sqlite3

db = sqlite3.connect(os.environ.get("MEMBERS_DB_PATH", "/data/members.db"))
for row in db.execute(
    "SELECT method, status, COUNT(*) FROM manual_orders "
    "GROUP BY method, status ORDER BY method, status"
):
    print("manual_orders", row)
print("payments rows:", db.execute("SELECT COUNT(*) FROM payments").fetchone()[0])
print("access rows:", db.execute("SELECT COUNT(*) FROM access").fetchone()[0])
print("members:", db.execute("SELECT COUNT(*) FROM members").fetchone()[0])
PY

echo "== payledger counts (Authorize.net intents by status) =="
docker exec live-paydb psql -U payledger -d payledger -At -c \
  "SELECT i.status, COUNT(DISTINCT i.id) FROM payment_intents i JOIN payment_attempts a ON a.payment_intent_id = i.id AND a.psp_name = 'authorizenet' GROUP BY i.status ORDER BY i.status;"
