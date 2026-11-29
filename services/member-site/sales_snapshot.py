#!/usr/bin/env python3
"""Print the unified sales tracker CSV to stdout.

Runs inside the members container (docker exec) so an owner
snapshot is generated from the live database and the live
payment-ledger feed by exactly the code the /members/desk/sales.csv
download uses:

    docker exec live-members python3 sales_snapshot.py > Sales_Tracker.csv
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app_pkg.store import init_db, sales_csv_text  # noqa: E402

if __name__ == "__main__":
    init_db()
    sys.stdout.write(sales_csv_text())
