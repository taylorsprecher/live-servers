#!/usr/bin/env python3
"""RETIRED 2026-12-01 — payment enforcement (Taylor: "State the
payment is live, and enforce it as the standing way to pay").

This script used to auto-process the manual-order backlog:
granting access for every pending Cash App / Bitcoin / GoDaddy
order without any payment check (the 2026-11-30 direction). That
direction is superseded. Pending manual orders now grant access
only when the owner confirms receipt of the payment (Member Desk
"Confirm receipt — unlock"). This script remains only to say so
and exit — it grants nothing.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app_pkg.store import auto_process_pending_orders, init_db  # noqa: E402


def main():
    init_db()
    rows = auto_process_pending_orders()
    print(f"orders auto-processed: {len(rows)}")
    print("RETIRED: payment enforcement is in force — pending "
          "manual orders grant access only through the owner's "
          "Confirm receipt action on the Member Desk.")


if __name__ == "__main__":
    main()
