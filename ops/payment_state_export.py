#!/usr/bin/env python3
"""Export member-site payment state for the payment watch (no sign-in).

Built Dec 18, 2026 at Taylor's direction: "Rework the payment watch
so it runs without signing in." The hourly member-payment-grant-watch
used to read pending manual orders by signing in to the member site
through the browser as the owner; since the Auth0 MFA rollout that
sign-in mints a competing email code on every run. This export
replaces it: it runs INSIDE the live-members container (same pattern
as ops/confirm_order.py) and reads /data/members.db directly with
sqlite3 — no web sign-in, no password, no session.

Output: exactly one JSON document on stdout, nothing else.

  pending:           every manual_orders row with status='pending'
  recent_confirmed:  the newest confirmed manual orders, each with
                     the member's current access rows (granted_keys)
                     so the watch can verify a grant after confirming
                     through ops/confirm_order.py.

Fields per order: order_id, course_key, rail (the order's method),
usd_cents, amount_usd, amount_text, detail, member_email,
member_phone, created_at (and confirmed_at/confirmed_by for
confirmed rows). Read-only: this script changes nothing.
"""
import json
import os
import sqlite3
import sys
import time

DB_PATH = os.environ.get("MEMBERS_DB_PATH") or "/data/members.db"
RECENT_CONFIRMED_LIMIT = 50

ORDER_FIELDS = (
    "o.id AS order_id, o.course_key AS course_key, "
    "o.method AS rail, o.usd_cents AS usd_cents, "
    "o.amount_text AS amount_text, o.detail AS detail, "
    "o.status AS status, o.created_at AS created_at, "
    "o.confirmed_at AS confirmed_at, o.confirmed_by AS confirmed_by, "
    "m.email AS member_email, m.phone_number AS member_phone"
)


def order_dict(row):
    return {
        "order_id": row["order_id"],
        "course_key": row["course_key"],
        "rail": row["rail"],
        "usd_cents": row["usd_cents"],
        "amount_usd": f"{row['usd_cents'] / 100:.2f}",
        "amount_text": row["amount_text"],
        "detail": row["detail"],
        "status": row["status"],
        "member_email": row["member_email"],
        "member_phone": row["member_phone"] or "",
        "created_at": row["created_at"],
        "confirmed_at": row["confirmed_at"],
        "confirmed_by": row["confirmed_by"],
    }


def main():
    db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    pending = [
        order_dict(r)
        for r in db.execute(
            f"SELECT {ORDER_FIELDS} FROM manual_orders o "
            "JOIN members m ON m.id = o.member_id "
            "WHERE o.status = 'pending' "
            "ORDER BY o.created_at ASC, o.id ASC"
        )
    ]
    recent_confirmed = []
    for r in db.execute(
        f"SELECT {ORDER_FIELDS}, o.member_id AS member_id "
        "FROM manual_orders o "
        "JOIN members m ON m.id = o.member_id "
        "WHERE o.status = 'confirmed' "
        "ORDER BY o.confirmed_at DESC, o.id DESC LIMIT ?",
        (RECENT_CONFIRMED_LIMIT,),
    ):
        entry = order_dict(r)
        entry["granted_keys"] = [
            a["course_key"]
            for a in db.execute(
                "SELECT course_key FROM access WHERE member_id = ? "
                "ORDER BY course_key",
                (r["member_id"],),
            )
        ]
        recent_confirmed.append(entry)
    print(json.dumps({
        "exported_at": int(time.time()),
        "pending_count": len(pending),
        "pending": pending,
        "recent_confirmed": recent_confirmed,
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
