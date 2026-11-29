#!/usr/bin/env python3
"""Backfill the historical GoDaddy CCCE sales into the sales tracker.

Runs inside the members container (docker exec), like
sales_snapshot.py:

    docker exec live-members python3 sales_backfill.py

Source of truth: ~/workspace/your_files/GoDaddy_Buyer_Emails.csv
(buyer names, purchase emails, GoDaddy transaction ids, sale
dates, amounts; phone numbers for the two phone-only buyers are
taken from the CSV evidence text), transcribed into ROWS below
on 2026-11-29. The CSV holds 14 sale rows; 13 are recorded
here. The 14th (Unknown buyer, chimichanga2904@gmail.com, txn
ae867aaa) is NOT backfilled: the CSV attributes neither an
amount nor a date to it, and no value is invented for it. Two
buyers (Robert Powell, Brin Macdonald) were phone-only contacts
with no purchase email; their buyer_email is '' and their
buyer_phone carries the CSV phone digits.

Idempotent: rows are keyed on ref ('HIST-' + GoDaddy
transaction id) and inserted with INSERT OR IGNORE, so
re-running changes nothing. No member accounts are created
and no access is granted by this script. Prints counts and
refs only — no buyer emails or phone numbers in the log.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app_pkg.store import backfill_historical_sales, init_db  # noqa: E402

ROWS = [
    {"ref": 'HIST-b3616c99', "buyer_name": 'Arianna Henry', "buyer_email": 'ariannajuliet2008@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-10-10'},
    {"ref": 'HIST-7ef54bf5', "buyer_name": 'Savannah Powell', "buyer_email": 'savannahmpowell@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-09-18'},
    {"ref": 'HIST-f686d720', "buyer_name": 'Theresa Loya', "buyer_email": 'treeloya@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-09-13'},
    {"ref": 'HIST-71931bca', "buyer_name": 'Raymond Payne', "buyer_email": 'rmpayne11@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-09-02'},
    {"ref": 'HIST-4f42edd5', "buyer_name": 'Robert Powell', "buyer_email": '', "buyer_phone": '8284171631', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-07-29'},
    {"ref": 'HIST-efc04d1a', "buyer_name": 'Shalyn Larsen', "buyer_email": 'shalynlarsen@yahoo.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-06-04'},
    {"ref": 'HIST-925836ee', "buyer_name": 'Nancy Nguyen', "buyer_email": '1nancy.nguyen@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-05-29'},
    {"ref": 'HIST-3c194ef9', "buyer_name": 'Tera May Chadsey', "buyer_email": 'tmchadsey@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-04-05'},
    {"ref": 'HIST-965d0231', "buyer_name": 'Chelsea Sklar', "buyer_email": 'chelseasklar@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-03-28'},
    {"ref": 'HIST-99fdff15', "buyer_name": 'Jeremiah Davis', "buyer_email": 'jeremiahdavis91@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 1500, "sale_date": '2026-03-26'},
    {"ref": 'HIST-d35eb5e9', "buyer_name": 'Brin Macdonald', "buyer_email": '', "buyer_phone": '5037379774', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 500, "sale_date": '2025-11-12'},
    {"ref": 'HIST-c160b1cc', "buyer_name": 'Amy Forrest', "buyer_email": 'indigoforrest@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 500, "sale_date": '2025-11-11'},
    {"ref": 'HIST-7a57e348', "buyer_name": 'Patricia Johnson', "buyer_email": 'pjinca123@gmail.com', "buyer_phone": '', "course_key": 'ccce', "method": 'godaddy', "usd_cents": 500, "sale_date": '2025-10-23'},
]

if __name__ == "__main__":
    init_db()
    inserted, skipped = backfill_historical_sales(ROWS)
    print(f"backfill rows supplied: {len(ROWS)}")
    print(f"inserted: {inserted}; already present: {skipped}")
    for r in ROWS:
        print("ref", r["ref"])
