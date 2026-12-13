#!/usr/bin/env python3
"""In-process tests for the one-time owner password reset —
run: python3 test_owner_reset.py

Taylor, 2026-12-13: "Build the fix." The site held an old
password hash for the owner account while the Secure Vault held
the new password, and the site had no reset route at all. The
fix:

  * ops/owner_reset.py mints a single-use token (only its
    SHA-256 hash + a 24-hour expiry are stored);
  * GET /members/owner/reset-password?token=... shows the set
    form only for a live token;
  * POST with the token sets ONLY the owner account's password
    (8+ characters, typed twice), consumes the token, and signs
    the owner out everywhere;
  * a bad, expired, or already-used token changes nothing.

Stands the real app up on an ephemeral port against a throwaway
SQLite DB (the test_approvals.py pattern).
"""

import http.cookiejar
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

_TMP = tempfile.mkdtemp(prefix="owner-reset-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import (  # noqa: E402
    _db,
    _set_setting,
    create_owner_reset_token,
    init_db,
    owner_reset_token_valid,
)

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"

OWNER = "taylorsprecher@gmail.com"
BUYER = "buyer@example.com"
OLD_PW = "oldownerpw1"
NEW_PW = "newownerpw1"
BUYER_PW = "buyerpw123"

results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


def client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar))


def req(opener, method, path, body=None):
    data = None
    headers = {}
    if body is not None:
        data = urllib.parse.urlencode(body).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(BASE + path, data=data, headers=headers,
                               method=method)
    try:
        resp = opener.open(r)
        return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


# --- accounts: the owner (old password) and one buyer ------------
op = client()
s, b = req(op, "POST", "/signup", {
    "name": "Owner", "email": OWNER, "password": OLD_PW})
check("owner account created with the old password", s == 200)
op2 = client()
s, b = req(op2, "POST", "/signup", {
    "name": "Buyer", "email": BUYER, "password": BUYER_PW})
check("buyer account created", s == 200)
buyer_hash_before = _db.execute(
    "SELECT pw_salt, pw_hash FROM members WHERE email = ?",
    (BUYER,)).fetchone()

# --- no token / bad token: nothing is reachable, nothing changes -
anon = client()
s, b = req(anon, "GET", "/owner/reset-password")
check("reset page without a token shows no set form",
      "Set a new password for the owner account" not in b)
s, b = req(anon, "GET", "/owner/reset-password?token=bogus")
check("reset page with a bogus token shows no set form",
      "Set a new password for the owner account" not in b)
s, b = req(anon, "POST", "/owner/reset-password", {
    "token": "bogus", "new_password": NEW_PW,
    "confirm_password": NEW_PW})
check("POST with a bogus token changes nothing",
      "Owner password set" not in b)
s, b = req(client(), "POST", "/signin",
           {"email": OWNER, "password": OLD_PW})
check("old password still signs in after bogus attempts",
      "Member Desk" in b)

# --- a live token: form shows, mismatched/short passwords refused -
token = create_owner_reset_token()
check("minted token validates", owner_reset_token_valid(token))
s, b = req(anon, "GET", f"/owner/reset-password?token={token}")
check("reset page with a live token shows the set form",
      "Set a new password for the owner account" in b)
check("reset page carries the show-password toggle",
      "Show password" in b and "showpw" in b)
s, b = req(anon, "POST", "/owner/reset-password", {
    "token": token, "new_password": NEW_PW,
    "confirm_password": "differentpw1"})
check("mismatched passwords are refused",
      "did not match" in b)
check("token survives a refused attempt",
      owner_reset_token_valid(token))
s, b = req(anon, "POST", "/owner/reset-password", {
    "token": token, "new_password": "short",
    "confirm_password": "short"})
check("a short password is refused", "8+ characters" in b)

# --- the real reset ------------------------------------------------
s, b = req(anon, "POST", "/owner/reset-password", {
    "token": token, "new_password": NEW_PW,
    "confirm_password": NEW_PW})
check("reset reports success", "Owner password set" in b)
check("token is consumed by the reset",
      not owner_reset_token_valid(token))
s, b = req(client(), "POST", "/signin",
           {"email": OWNER, "password": NEW_PW})
check("sign-in with the NEW password succeeds", "Member Desk" in b)
s, b = req(client(), "POST", "/signin",
           {"email": OWNER, "password": OLD_PW})
check("sign-in with the OLD password fails", "Sign-in failed" in b)
s, b = req(anon, "POST", "/owner/reset-password", {
    "token": token, "new_password": "anotherpw1",
    "confirm_password": "anotherpw1"})
check("the used token cannot reset again", "Owner password set" not in b)
s, b = req(client(), "POST", "/signin",
           {"email": OWNER, "password": NEW_PW})
check("password is still the reset one after token reuse attempt",
      "Member Desk" in b)

# --- the reset touched ONLY the owner ------------------------------
buyer_hash_after = _db.execute(
    "SELECT pw_salt, pw_hash FROM members WHERE email = ?",
    (BUYER,)).fetchone()
check("buyer password hash untouched",
      tuple(buyer_hash_before) == tuple(buyer_hash_after))
s, b = req(client(), "POST", "/signin",
           {"email": BUYER, "password": BUYER_PW})
check("buyer still signs in with their own password",
      "Member Desk" in b)

# --- an expired token is dead --------------------------------------
token2 = create_owner_reset_token()
_set_setting("owner_reset_expires", "1")
check("expired token does not validate",
      not owner_reset_token_valid(token2))
s, b = req(anon, "GET", f"/owner/reset-password?token={token2}")
check("reset page with an expired token shows no set form",
      "Set a new password for the owner account" not in b)

print(f"\n{sum(1 for _, ok in results if ok)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
