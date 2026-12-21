#!/usr/bin/env python3
"""Grant one product to one member account by email (owner grant).

The past-purchase honor path: a past CCCE buyer who registers on the
member site gets FULL CCCE access with no payment and no order — the
action the Member Desk owner roster used to perform by hand. Built
Dec 21, 2026 at Taylor's direction ("Rework the past-buyer watch to
run sign-in-free"), mirroring ops/confirm_order.py: it runs INSIDE
the live-members container against /data/members.db — no web sign-in,
no password, no session.

Idempotent: if the member already holds the product, nothing is
written and the run is a success (exit 0), printing ALREADY GRANTED.
The buyer-announcement-reply-watch dispatches this only for a past
buyer confidently matched against the GoDaddy buyer record; the
verification is a fresh ops/payment_state_export.py run showing the
product in that member's granted_keys.

Usage: grant_access.py <member_email> [course_key]
       course_key defaults to ccce.
Exit 0 = granted (or already granted); 2 = bad usage, unknown
course key, or no member account with that email.
"""
import os
import sqlite3
import sys

DB_PATH = os.environ.get("MEMBERS_DB_PATH") or "/data/members.db"

# Product keys from services/member-site/app_pkg/catalog.py.
VALID_KEYS = {
    "ccce", "emspr", "packet", "prototypes",
    "emspackage", "phonolium", "teachback",
}


def main():
    if len(sys.argv) not in (2, 3):
        print("usage: grant_access.py <member_email> [course_key]")
        return 2
    email = sys.argv[1].strip()
    course_key = sys.argv[2] if len(sys.argv) == 3 else "ccce"
    if course_key not in VALID_KEYS:
        print(f"grant_access: unknown course key {course_key!r} - nothing done")
        return 2
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    member = db.execute(
        "SELECT id, email, name FROM members WHERE email = ? COLLATE NOCASE",
        (email,),
    ).fetchone()
    if member is None:
        print(f"grant_access: no member account for {email} - nothing done")
        return 2
    held = db.execute(
        "SELECT 1 FROM access WHERE member_id = ? AND course_key = ?",
        (member["id"], course_key),
    ).fetchone()
    if held is not None:
        print(f"grant_access: ALREADY GRANTED - {member['email']} "
              f"already holds {course_key}; nothing changed")
        return 0
    with db:
        db.execute(
            "INSERT INTO access (member_id, course_key) VALUES (?, ?)",
            (member["id"], course_key),
        )
    print(f"grant_access: GRANTED - {member['email']} "
          f"({member['name']}) now holds {course_key} (owner grant, "
          "past-purchase honor, no order)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
