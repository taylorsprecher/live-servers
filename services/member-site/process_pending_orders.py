#!/usr/bin/env python3
"""Auto-process the manual-order backlog (Taylor, 2026-11-30:
"No waiting in cash app" / "Or any" — no rail waits for owner
confirmation, and that applies to the orders already waiting).

Runs inside the members container (docker exec):

    docker exec live-members python3 process_pending_orders.py

Every manual_orders row still in the pre-automatic 'pending'
state is processed through the site's own store function
(auto_process_pending_orders — the same grant + stamp the order
routes now apply at placement): the buyer gets their product
access and the order is stamped status='confirmed',
confirmed_by='auto-processed'. This includes pending prototypes
orders: the product left the store, but those buyers paid for
access and the grant machinery still carries the product.

Idempotent: processed rows are no longer pending, so a re-run
processes nothing. Prints one line per processed order — buyer
email, product, rail, amount, when placed — because Taylor
directed the exact list be reported; then the counts. No
passwords or payment details are printed (orders never held
any).
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app_pkg.store import auto_process_pending_orders, init_db  # noqa: E402


def main():
    init_db()
    rows = auto_process_pending_orders()
    for o in rows:
        placed = time.strftime(
            "%Y-%m-%d %H:%M UTC", time.gmtime(o["created_at"]))
        print(
            f"processed order #{o['id']}: {o['member_email']} — "
            f"{o['course_key']} — {o['method']} — "
            f"{o['amount_text']} — placed {placed}"
        )
    print(f"orders auto-processed: {len(rows)}")


if __name__ == "__main__":
    main()
