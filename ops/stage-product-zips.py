#!/usr/bin/env python3
"""Stage the two one-time product zips into protected content.

Runs INSIDE the live-members container (via ops/stage-product-zips.sh
+ the stage-product-zips GitHub workflow). The zips were uploaded
through the member site's own Upload page into a throwaway member's
inbox (/data/uploads/<member_id>/), the same transport the CCCE
staging used — no secrets, no SCP of content, no host shell needed.

Products (Taylor, 2026-11-29 — both $15 one-time purchases):
  packet     ems-training-packet.zip    MD5 99e012142655113cfc3202650837a7d8
             (Components 1+2 of the EMS Training Packet, built from
             the canonical docx in Taylor's files)
  prototypes apple-air-prototypes.zip   MD5 bbbb454d3ec54cd2bdbcec5088b26f5c
             (the set of 7 already published with /members/prototypes)

For each product: find the zip in the throwaway member's inbox,
verify its MD5, copy it to CONTENT_DIR/<key>/<filename> (the layout
store.resolve_content_path serves for a granted member), and verify
the placed copy's MD5. Finally grant the throwaway member access
to both products so the gated downloads can be verified end to end
from outside; the account is deleted afterwards through the site's
own delete-account flow, which removes the grants with it.

Idempotent: safe to re-run; copies and grants simply land again.
Exits non-zero on any mismatch — a wrong file is never staged.
"""
import hashlib
import os
import shutil
import sqlite3
import sys

DB_PATH = os.environ.get("MEMBERS_DB_PATH", "/data/members.db")
CONTENT_DIR = os.environ.get("CONTENT_DIR", "/data/content")
UPLOADS_DIR = os.environ.get("UPLOADS_DIR", "/data/uploads")
MEMBER_EMAIL = os.environ.get("STAGE_MEMBER_EMAIL", "")

PRODUCTS = [
    ("packet", "ems-training-packet.zip",
     "99e012142655113cfc3202650837a7d8"),
    ("prototypes", "apple-air-prototypes.zip",
     "bbbb454d3ec54cd2bdbcec5088b26f5c"),
]


def md5_of(path):
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if not MEMBER_EMAIL:
        print("ABORT: STAGE_MEMBER_EMAIL is not set.")
        return 2
    db = sqlite3.connect(DB_PATH, timeout=30)
    try:
        row = db.execute(
            "SELECT id FROM members WHERE email = ? COLLATE NOCASE",
            (MEMBER_EMAIL,),
        ).fetchone()
        if row is None:
            print(f"ABORT: no member with email {MEMBER_EMAIL!r}.")
            return 1
        member_id = row[0]
        print(f"member {MEMBER_EMAIL}: id={member_id}")
        inbox = os.path.join(UPLOADS_DIR, str(member_id))
        for key, filename, expected_md5 in PRODUCTS:
            src = os.path.join(inbox, filename)
            if not os.path.isfile(src):
                print(f"ABORT [{key}]: {filename} not in the member "
                      f"inbox ({inbox}).")
                return 1
            src_md5 = md5_of(src)
            print(f"[{key}] inbox copy: {os.path.getsize(src)} bytes, "
                  f"md5 {src_md5}")
            if src_md5 != expected_md5:
                print(f"ABORT [{key}]: inbox MD5 does not match the "
                      f"expected {expected_md5} — refusing to stage.")
                return 1
            dest_dir = os.path.join(CONTENT_DIR, key)
            os.makedirs(dest_dir, exist_ok=True)
            dest = os.path.join(dest_dir, filename)
            shutil.copyfile(src, dest)
            placed_md5 = md5_of(dest)
            print(f"[{key}] staged at {dest}: "
                  f"{os.path.getsize(dest)} bytes, md5 {placed_md5}")
            if placed_md5 != expected_md5:
                print(f"ABORT [{key}]: placed copy MD5 mismatch.")
                return 1
            db.execute(
                "INSERT OR IGNORE INTO access (member_id, course_key) "
                "VALUES (?, ?)",
                (member_id, key),
            )
            print(f"[{key}] verification access granted to member "
                  f"{member_id}")
        db.commit()
        print("STAGE OK")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
