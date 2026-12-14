#!/usr/bin/env python3
"""In-process tests for the members-only Teachbacks page —
run: python3 test_teachbacks.py

Taylor, 2026-12-14: "Those teachbacks should provide money" —
model chosen by Taylor: "Included with a CCCE purchase." The
full teachback texts moved off the public training site (which
keeps each heading and a one-line teaser) onto
/members/teachbacks:

  * anonymous visitors get the 303 sign-in redirect, never text;
  * a signed-in member without CCCE sees the included-with-CCCE
    notice and the buy link, and NO teachback body text;
  * a signed-in CCCE owner sees the table of contents and the
    full teachback texts (the teachback -> ccce entitlement,
    has_content_access — the same check the Teach-Back
    collection download uses; no new grant logic).

Stands the real app up on an ephemeral port against a throwaway
SQLite DB (the test_owner_reset.py pattern).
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

_TMP = tempfile.mkdtemp(prefix="teachbacks-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import _db, grant_access, init_db  # noqa: E402
from app_pkg.teachbacks_data import TEACHBACKS  # noqa: E402

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"

PLAIN = "plain@example.com"
PLAIN_PW = "plainpw123"
OWNER = "ccceowner@example.com"
OWNER_PW = "ownerpw123"

# Body-only strings: present in the full teachback texts, absent
# from every title/teaser, so they prove body text was served.
BODY_MARKERS = [
    "Why this refusal is different",          # naloxone-teachback h3
    "Dispatch: Clackamas County",             # teachback-family-911-call
]

results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def client(follow=True):
    jar = http.cookiejar.CookieJar()
    handlers = [urllib.request.HTTPCookieProcessor(jar)]
    if not follow:
        handlers.append(NoRedirect())
    return urllib.request.build_opener(*handlers)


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
        return resp.status, resp.read().decode(), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


def signup(email, password):
    op = client()
    s, b, _ = req(op, "POST", "/signup",
                  {"name": "T", "email": email, "password": password})
    assert s == 200, (s, b[:200])
    row = _db.execute("SELECT id FROM members WHERE email = ?",
                      (email,)).fetchone()
    return op, row[0]


# --- the data module itself ---------------------------------------
check("47 teachbacks extracted", len(TEACHBACKS) == 47)
check("every teachback has id, title, and a body",
      all(t["id"] and t["title"] and len(t["body"]) > 500
          for t in TEACHBACKS))
check("family 911 teachback is the published de-identified version",
      "held private as a family record"
      in {t["id"]: t for t in TEACHBACKS}["teachback-family-911-call"]["body"])

# --- anonymous: 303 to sign-in, no text ---------------------------
anon = client(follow=False)
s, b, h = req(anon, "GET", "/teachbacks")
check("anonymous GET /teachbacks is a 303", s == 303)
check("anonymous redirect goes to the sign-in home",
      h.get("Location", "").endswith("/members/"))
check("anonymous response carries no teachback body text",
      all(m not in b for m in BODY_MARKERS))

# --- signed-in non-owner: notice + buy link, NO body text ---------
plain_op, _plain_id = signup(PLAIN, PLAIN_PW)
s, b, _ = req(plain_op, "GET", "/teachbacks")
check("non-owner GET /teachbacks is 200", s == 200)
check("non-owner sees the included-with-CCCE notice",
      "Included with the CCCE course" in b)
check("non-owner sees the CCCE buy link", "/buy/ccce" in b)
check("non-owner sees NO teachback body text",
      all(m not in b for m in BODY_MARKERS))
check("non-owner sees no table of contents",
      "Contents — 47 teachbacks" not in b)

# --- signed-in CCCE owner: TOC + full texts ------------------------
owner_op, owner_id = signup(OWNER, OWNER_PW)
s, b, _ = req(owner_op, "GET", "/teachbacks")
check("member without the grant yet still sees the notice",
      "Included with the CCCE course" in b)
grant_access(owner_id, "ccce")
s, b, _ = req(owner_op, "GET", "/teachbacks")
check("CCCE owner GET /teachbacks is 200", s == 200)
check("CCCE owner sees the table of contents",
      "Contents — 47 teachbacks" in b)
check("CCCE owner sees the full teachback body text",
      all(m in b for m in BODY_MARKERS))
check("CCCE owner sees every teachback section anchor",
      all(f'id="{t["id"]}"' in b for t in TEACHBACKS))
check("CCCE owner does not see the buy notice",
      "Your account does not have CCCE access yet" not in b)

print(f"\n{sum(1 for _, ok in results if ok)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
