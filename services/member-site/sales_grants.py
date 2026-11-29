#!/usr/bin/env python3
"""Create member accounts + all-product access for the historical
GoDaddy CCCE buyers (Taylor, 2026-11-29: "Create access to
everything — for those", all six products; phone-only buyers
keyed by phone number instead of email).

Runs inside the members container (docker exec):

    docker exec live-members python3 sales_grants.py

Buyer set: ~/workspace/your_files/GoDaddy_Buyer_Emails.csv —
the 13 buyers with an attributed sale. The 14th CSV row
(Unknown buyer, chimichanga2904@gmail.com) is excluded: the
CSV attributes no sale amount or date to it, so it is not a
confirmed buyer. The two phone-only buyers (Robert Powell,
Brin Macdonald) get accounts whose identifier (the members
email column, which sign-in looks up as an exact string) is
their phone digits, per Taylor's direction to key their
access by phone number instead of email.

Accounts that do not exist are created with a randomly
generated password, hashed with the site's own PBKDF2
hash_password; the password value is never printed, logged,
or stored anywhere except as that hash. The site has no
password-reset flow, so buyers get in by asking the owner
for help (the notification emails/texts say exactly that).

Idempotent: existing accounts are reused, access rows are
INSERT OR IGNORE. Prints names and counts only — no emails,
phone numbers, or passwords in the log.
"""
import os
import secrets
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app_pkg.auth import hash_password  # noqa: E402
from app_pkg.store import _db, _lock, init_db  # noqa: E402

PRODUCT_KEYS = ["ccce", "emspr", "packet", "prototypes",
                "emspackage", "phonolium"]

# (name, account identifier) — identifier is the purchase email,
# or the phone digits for the two phone-only buyers.
BUYERS = [
    ('Arianna Henry', 'ariannajuliet2008@gmail.com'),
    ('Savannah Powell', 'savannahmpowell@gmail.com'),
    ('Theresa Loya', 'treeloya@gmail.com'),
    ('Raymond Payne', 'rmpayne11@gmail.com'),
    ('Robert Powell', '8284171631'),
    ('Shalyn Larsen', 'shalynlarsen@yahoo.com'),
    ('Nancy Nguyen', '1nancy.nguyen@gmail.com'),
    ('Tera May Chadsey', 'tmchadsey@gmail.com'),
    ('Chelsea Sklar', 'chelseasklar@gmail.com'),
    ('Jeremiah Davis', 'jeremiahdavis91@gmail.com'),
    ('Brin Macdonald', '5037379774'),
    ('Amy Forrest', 'indigoforrest@gmail.com'),
    ('Patricia Johnson', 'pjinca123@gmail.com'),
]


def main():
    init_db()
    created = 0
    existing = 0
    for name, identifier in BUYERS:
        with _lock, _db:
            row = _db.execute(
                "SELECT id FROM members WHERE email = ?",
                (identifier,),
            ).fetchone()
            if row is None:
                password = secrets.token_urlsafe(32)
                salt_hex, hash_hex = hash_password(password)
                cur = _db.execute(
                    "INSERT INTO members (name, email, pw_salt, "
                    "pw_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                    (name, identifier, salt_hex, hash_hex,
                     int(time.time())),
                )
                member_id = cur.lastrowid
                created += 1
                state = "created"
            else:
                member_id = row["id"]
                existing += 1
                state = "existing"
            for key in PRODUCT_KEYS:
                _db.execute(
                    "INSERT OR IGNORE INTO access "
                    "(member_id, course_key) VALUES (?, ?)",
                    (member_id, key),
                )
        with _lock:
            n = _db.execute(
                "SELECT COUNT(*) AS n FROM access "
                "WHERE member_id = ?", (member_id,),
            ).fetchone()["n"]
        print(f"{name}: account {state}; products granted {n}/6")
        assert n == len(PRODUCT_KEYS), name
    print(f"accounts created: {created}; already existing: {existing}")
    print(f"buyers processed: {len(BUYERS)}")


if __name__ == "__main__":
    main()
