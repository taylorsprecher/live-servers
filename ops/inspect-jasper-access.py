#!/usr/bin/env python3
"""Read-only inspection: find any member-site access tied to Jasper Sprecher.

Runs INSIDE the live-members container (via ops/inspect-jasper-access.sh
+ the inspect-jasper-access GitHub workflow), against the member
site's SQLite DB at MEMBERS_DB_PATH (/data/members.db). READ-ONLY:
the DB is opened with mode=ro and nothing is written.

Background: on 2026-12-11 Taylor directed that Jasper Sprecher's
access be cut everywhere ("Jasper — cut his access everywhere").
Before anything is disabled, this reports exactly what exists:
member rows whose name or email mentions Jasper (or the Sprecher
surname, to catch family accounts), plus every record tied to such
a member (sessions, course access, payments, manual orders,
uploads, phone calls) and any Jasper mention in historical_sales
or block_submissions.

Privacy: only MATCHING rows are printed (plus the total member
count) — the full roster is never dumped. Password hashes/salts
are never selected or printed.
"""
import os
import sqlite3
import sys

DB_PATH = os.environ.get("MEMBERS_DB_PATH", "/data/members.db")
OWNER_EMAIL = "taylorsprecher@gmail.com"


def main():
    db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30)
    total = db.execute("SELECT COUNT(*) FROM members").fetchone()[0]
    print(f"total members: {total}")

    candidates = db.execute(
        "SELECT id, name, email, created_at FROM members "
        "WHERE name LIKE '%jasper%' COLLATE NOCASE "
        "   OR email LIKE '%jasper%' COLLATE NOCASE "
        "   OR name LIKE '%sprecher%' COLLATE NOCASE "
        "   OR email LIKE '%sprecher%' COLLATE NOCASE "
        "ORDER BY id"
    ).fetchall()
    if not candidates:
        print("NO member rows match 'jasper' or 'sprecher'.")
    for mid, name, email, created in candidates:
        is_owner = email.strip().lower() == OWNER_EMAIL.lower()
        print(f"--- member id={mid} name={name!r} email={email!r} "
              f"created_at={created} owner={is_owner} ---")
        n_sessions = db.execute(
            "SELECT COUNT(*) FROM sessions WHERE member_id = ?", (mid,)
        ).fetchone()[0]
        print(f"sessions: {n_sessions}")
        access = db.execute(
            "SELECT course_key FROM access WHERE member_id = ? ORDER BY course_key",
            (mid,),
        ).fetchall()
        print(f"access rows: {len(access)} {[r[0] for r in access]}")
        n_pay = db.execute(
            "SELECT COUNT(*) FROM payments WHERE member_id = ?", (mid,)
        ).fetchone()[0]
        print(f"payments: {n_pay}")
        orders = db.execute(
            "SELECT id, course_key, method, status FROM manual_orders "
            "WHERE member_id = ? ORDER BY id",
            (mid,),
        ).fetchall()
        print(f"manual_orders: {len(orders)} {orders}")
        n_mu = db.execute(
            "SELECT COUNT(*) FROM member_uploads WHERE member_id = ?", (mid,)
        ).fetchone()[0]
        print(f"member_uploads: {n_mu}")
        n_up = db.execute(
            "SELECT COUNT(*) FROM uploads WHERE owner_email = ? COLLATE NOCASE",
            (email,),
        ).fetchone()[0]
        print(f"uploads by email: {n_up}")
        calls = db.execute(
            "SELECT call_id, from_email, to_email, outcome FROM phone_calls "
            "WHERE from_member_id = ? OR to_member_id = ? ORDER BY initiated_at",
            (mid, mid),
        ).fetchall()
        print(f"phone_calls involving member: {len(calls)} {calls}")

    hist = db.execute(
        "SELECT ref, buyer_name, buyer_email, course_key, method FROM historical_sales "
        "WHERE buyer_name LIKE '%jasper%' COLLATE NOCASE "
        "   OR buyer_email LIKE '%jasper%' COLLATE NOCASE"
    ).fetchall()
    print(f"historical_sales mentioning Jasper: {len(hist)} {hist}")

    blocks = db.execute(
        "SELECT id, name, station, status FROM block_submissions "
        "WHERE name LIKE '%jasper%' COLLATE NOCASE"
    ).fetchall()
    print(f"block_submissions mentioning Jasper: {len(blocks)} {blocks}")

    # Alias pass (names Taylor has associated with Jasper on record:
    # Tyler Bowerman, Josh Brown). REPORT ONLY — a name match here is
    # a finding for Taylor, never an automatic action: these are
    # common names and may be unrelated members.
    for pat in ("%bowerman%", "%tyler%", "%josh%", "%brown%"):
        rows = db.execute(
            "SELECT id, name, email FROM members "
            "WHERE name LIKE ? COLLATE NOCASE OR email LIKE ? COLLATE NOCASE "
            "ORDER BY id",
            (pat, pat),
        ).fetchall()
        print(f"alias pass members matching {pat!r}: {len(rows)} {rows}")
        hrows = db.execute(
            "SELECT ref, buyer_name, buyer_email FROM historical_sales "
            "WHERE buyer_name LIKE ? COLLATE NOCASE "
            "   OR buyer_email LIKE ? COLLATE NOCASE",
            (pat, pat),
        ).fetchall()
        print(f"alias pass historical_sales matching {pat!r}: {len(hrows)} {hrows}")

    print("RESULT: inspection complete (read-only, nothing changed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
