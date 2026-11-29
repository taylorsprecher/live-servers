#!/usr/bin/env python3
"""Live verification of the owner password-set tool (Taylor,
2026-11-29: "build the owner password-set tool").

Runs INSIDE the live members container (fed over stdin by
ops/pwset-verify.sh). It never modifies the real database:

  * it snapshots the real DB's counts and every member's
    (pw_salt, pw_hash) up front,
  * copies the DB to /tmp and runs a second instance of the
    DEPLOYED app code against the copy on a scratch port,
  * in the copy only, the owner's password is replaced with a
    known test value so the owner path can be exercised end to
    end: desk shows the control, owner sets a throwaway member's
    password, the new password signs in, the old one fails, a
    phone-keyed member's password is set the same way, and the
    throwaway is deleted through the site's own delete flow,
  * then re-reads the real DB and proves every real member's
    salt/hash and all counts are byte-identical to the snapshot.

Output is PASS/FAIL lines and counts only — no names, no
identifiers, no password values, ever.
"""
import http.cookiejar
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

REAL_DB = os.environ.get("MEMBERS_DB_PATH", "/data/members.db")
COPY_DB = "/tmp/pwset_copy.db"
PORT = "18098"
BASE = f"http://127.0.0.1:{PORT}/members"
OWNER = "taylorsprecher@gmail.com"
OWNER_TEST_PW = "ownertestpw123"
THROW_EMAIL = "pwset-throw@example.com"
THROW_OLD = "oldthrowpw1"
THROW_NEW = "newthrowpw1"
PHONE_NEW = "phonenewpw1"

results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


def snapshot(path):
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    hashes = {
        r[0]: (r[1], r[2])
        for r in db.execute("SELECT email, pw_salt, pw_hash FROM members")
    }
    members = db.execute("SELECT COUNT(*) FROM members").fetchone()[0]
    access = db.execute("SELECT COUNT(*) FROM access").fetchone()[0]
    six = db.execute(
        "SELECT COUNT(*) FROM (SELECT member_id FROM access "
        "GROUP BY member_id HAVING COUNT(*) = 6)"
    ).fetchone()[0]
    db.close()
    return hashes, members, access, six


def client():
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cj))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def client_nr():
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cj), NoRedirect())


def req(op, path, data=None):
    r = urllib.request.Request(
        BASE + path,
        data=urllib.parse.urlencode(data).encode() if data is not None else None,
        method="POST" if data is not None else "GET")
    try:
        resp = op.open(r)
        return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def req_nr(op, path, data=None):
    r = urllib.request.Request(
        BASE + path,
        data=urllib.parse.urlencode(data).encode() if data is not None else None,
        method="POST" if data is not None else "GET")
    try:
        resp = op.open(r)
        return resp.status, resp.headers.get("Location", ""), resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", ""), e.read().decode()


hashes_before, members_before, access_before, six_before = snapshot(REAL_DB)
print(f"real DB before: members={members_before} access={access_before} "
      f"members_with_6_products={six_before}")
check("roster is owner + 13 buyers, every account holding all 6 products",
      members_before == 14 and six_before == 14)

# --- copy the DB and arm the copy's owner account with a test pw ---
src = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)
dst = sqlite3.connect(COPY_DB)
src.backup(dst)
src.close()
sys.path.insert(0, "/app")
from app_pkg.auth import hash_password  # noqa: E402

salt, h = hash_password(OWNER_TEST_PW)
dst.execute("UPDATE members SET pw_salt = ?, pw_hash = ? WHERE email = ?",
            (salt, h, OWNER))
dst.commit()
phone_row = dst.execute(
    "SELECT id FROM members WHERE email NOT LIKE '%@%' LIMIT 1").fetchone()
ids = {r[1]: r[0] for r in dst.execute("SELECT id, email FROM members")}
dst.close()
check("a phone-keyed member exists in the roster copy", phone_row is not None)
phone_id = phone_row[0] if phone_row else None

env = dict(os.environ)
env.update({
    "MEMBERS_DB_PATH": COPY_DB,
    "PORT": PORT,
    "BASE_PATH": "/members",
    "CONTENT_DIR": "/tmp/pwset_content",
    "UPLOADS_DIR": "/tmp/pwset_uploads",
    "BUG_GUARD_STATE_PATH": "/tmp/pwset_bug_state.json",
    "BUG_GUARD_REPORT_PATH": "/tmp/pwset_bug_report.log",
})
proc = subprocess.Popen(
    [sys.executable, "/app/app.py"], env=env,
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    up = False
    for _ in range(60):
        try:
            urllib.request.urlopen(BASE + "/", timeout=1)
            up = True
            break
        except Exception:
            time.sleep(0.25)
    check("deployed app instance up on the DB copy", up)

    owner = client()
    s, b = req(owner, "/signin", {"email": OWNER, "password": OWNER_TEST_PW})
    check("owner sign-in on the copy", s == 200 and "Member Desk" in b)
    s, b = req(owner, "/desk")
    check("owner desk shows the set-password control",
          "owner/set-password" in b)
    check("control's member list covers the whole roster",
          b.count("<option value=") >= members_before)

    throw = client()
    s, b = req(throw, "/signup", {
        "name": "PW Set Throwaway", "email": THROW_EMAIL,
        "password": THROW_OLD})
    check("throwaway created on the copy", s == 200)
    db = sqlite3.connect(COPY_DB)
    throw_id = db.execute("SELECT id FROM members WHERE email = ?",
                          (THROW_EMAIL,)).fetchone()[0]
    db.close()

    own_nr = client_nr()
    req(own_nr, "/signin", {"email": OWNER, "password": OWNER_TEST_PW})
    s, loc, b = req_nr(own_nr, "/owner/set-password", {
        "member_id": str(throw_id), "new_password": THROW_NEW,
        "confirm_password": THROW_NEW})
    check("owner set-password redirects to the desk",
          s in (301, 302, 303) and "/desk" in loc)
    check("success message names the member, never the password",
          "Password set for" in urllib.parse.unquote(loc)
          and THROW_NEW not in urllib.parse.unquote(loc))

    fresh = client()
    s, b = req(fresh, "/signin", {"email": THROW_EMAIL, "password": THROW_NEW})
    check("sign-in with the NEW password succeeds",
          s == 200 and "Member Desk" in b)
    fresh2 = client()
    s, b = req(fresh2, "/signin", {"email": THROW_EMAIL, "password": THROW_OLD})
    check("sign-in with the OLD password fails", "Sign-in failed" in b)

    if phone_id is not None:
        s, loc, b = req_nr(own_nr, "/owner/set-password", {
            "member_id": str(phone_id), "new_password": PHONE_NEW,
            "confirm_password": PHONE_NEW})
        check("phone-keyed set-password redirects", s in (301, 302, 303))
        db = sqlite3.connect(COPY_DB)
        phone_ident = db.execute("SELECT email FROM members WHERE id = ?",
                                 (phone_id,)).fetchone()[0]
        db.close()
        fresh3 = client()
        s, b = req(fresh3, "/signin",
                   {"email": phone_ident, "password": PHONE_NEW})
        check("phone-keyed sign-in with the NEW password succeeds",
              s == 200 and "Member Desk" in b)

    # delete the throwaway through the site's own flow
    s, b = req(fresh, "/delete-account", {"password": THROW_NEW})
    check("throwaway deleted through its own delete flow", s == 200)
    fresh4 = client()
    s, b = req(fresh4, "/signin", {"email": THROW_EMAIL, "password": THROW_NEW})
    check("deleted throwaway can no longer sign in", "Sign-in failed" in b)
finally:
    proc.terminate()
    try:
        out = proc.stdout.read() if proc.stdout else ""
        check("no test password value in the app instance's output",
              all(p not in out for p in
                  (OWNER_TEST_PW, THROW_NEW, PHONE_NEW, THROW_OLD)))
    except Exception:
        pass
    for p in (COPY_DB,):
        if os.path.exists(p):
            os.remove(p)
    shutil.rmtree("/tmp/pwset_content", ignore_errors=True)
    shutil.rmtree("/tmp/pwset_uploads", ignore_errors=True)

hashes_after, members_after, access_after, six_after = snapshot(REAL_DB)
print(f"real DB after: members={members_after} access={access_after} "
      f"members_with_6_products={six_after}")
check("real DB counts unchanged",
      (members_after, access_after, six_after)
      == (members_before, access_before, six_before))
check("every real member's password hash untouched",
      hashes_after == hashes_before)

print(f"\n{sum(1 for _, ok in results if ok)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
