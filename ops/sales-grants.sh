#!/usr/bin/env bash
# Historical buyer access grants (Taylor, 2026-11-29: "Create
# access to everything — for those"). Runs sales_grants.py inside
# the live members container: creates accounts for the historical
# GoDaddy CCCE buyers who do not have one (random password, stored
# only as the site's PBKDF2 hash) and grants all six products.
# Phone-only buyers are keyed by their phone digits. Idempotent.
# The log shows names and counts only — no emails, phone numbers,
# or passwords.
set -euo pipefail

docker exec live-members python3 sales_grants.py

echo "== member-site counts =="
docker exec -i live-members python3 - <<'PY'
import os
import sqlite3

db = sqlite3.connect(os.environ.get("MEMBERS_DB_PATH", "/data/members.db"))
print("members:", db.execute("SELECT COUNT(*) FROM members").fetchone()[0])
print("access rows:", db.execute("SELECT COUNT(*) FROM access").fetchone()[0])
print("members with 6 products:",
      db.execute(
          "SELECT COUNT(*) FROM (SELECT member_id FROM access "
          "GROUP BY member_id HAVING COUNT(*) = 6)").fetchone()[0])
PY
