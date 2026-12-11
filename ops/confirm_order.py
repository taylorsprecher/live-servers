#!/usr/bin/env python3
"""Confirm one pending manual-rail order (Taylor's per-order confirm).

Performs exactly the Member Desk "Confirm receipt - unlock" action
(app_pkg/routes.py /manual/confirm): stamps the order confirmed with
confirmed_by = OWNER_EMAIL and inserts the buyer's access row. Runs
inside the live-members container against /data/members.db.

Built Dec 9, 2026 at Taylor's direction: "Script I run per order when
you say confirm" — Jasmine runs it for one order at a time, only on
Taylor's say-so in chat. It confirms ONE order and nothing else.
Usage: confirm_order.py <order_id>
Exit 0 = confirmed (or already granted); 2 = order not pending.
"""
import sqlite3
import sys
import time

OWNER_EMAIL = "taylorsprecher@gmail.com"
DB_PATH = "/data/members.db"

# Add-on order keys (Taylor, 2026-12-11: Phonolium is a $5
# add-on to the EMS Package) — mirrors ORDER_GRANT_KEYS in
# services/member-site/app_pkg/catalog.py: a confirmed $20
# bundle order grants both products; a confirmed $5 add-on
# order grants Phonolium alone. Any other key grants itself.
GRANT_KEYS = {
    "emsbundle": ("emspackage", "phonolium"),
    "phonoliumaddon": ("phonolium",),
}


def main():
    if len(sys.argv) != 2:
        print("usage: confirm_order.py <order_id>")
        return 2
    order_id = int(sys.argv[1])
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    row = db.execute(
        "SELECT o.*, m.email AS member_email FROM manual_orders o "
        "JOIN members m ON m.id = o.member_id "
        "WHERE o.id = ? AND o.status = 'pending'",
        (order_id,),
    ).fetchone()
    if row is None:
        print(f"order {order_id}: not pending (missing or already confirmed) - nothing done")
        return 2
    with db:
        db.execute(
            "UPDATE manual_orders SET status = 'confirmed', "
            "confirmed_at = ?, confirmed_by = ? WHERE id = ?",
            (int(time.time()), OWNER_EMAIL, order_id),
        )
        granted = GRANT_KEYS.get(row["course_key"], (row["course_key"],))
        for key in granted:
            db.execute(
                "INSERT OR IGNORE INTO access (member_id, course_key) VALUES (?, ?)",
                (row["member_id"], key),
            )
    print(f"order {order_id}: CONFIRMED by {OWNER_EMAIL} - "
          f"{row['member_email']} granted {' + '.join(granted)} "
          f"({row['method']}, {row['amount_text']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
