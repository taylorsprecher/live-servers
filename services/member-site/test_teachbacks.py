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

HB 2011 alignment (Taylor, 2026-12-14: "Align teachbacks with
HB2011" + "Install also"): every teachback carries a `domains`
field tagging the Oregon HB 2011 / OAR 950-040 framework domains
it addresses (1 Self-Awareness & Self-Assessment, 2 Knowledge
Acquisition, 3 Skill Acquisition, 4 Educational Methodology).
The owner view renders the alignment header, the per-teachback
domain tags, and the download link for the framework research
paper; the paper itself is served at /teachbacks/research.pdf
under the same teachback -> ccce entitlement (anonymous -> 303,
non-owner -> 403, owner -> the PDF). The non-owner view must not
leak any of it.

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
    s, raw, h = req_bytes(opener, method, path, body)
    return s, raw.decode(), h


def req_bytes(opener, method, path, body=None):
    data = None
    headers = {}
    if body is not None:
        data = urllib.parse.urlencode(body).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(BASE + path, data=data, headers=headers,
                               method=method)
    try:
        resp = opener.open(r)
        return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def signup(email, password):
    op = client()
    s, b, _ = req(op, "POST", "/signup",
                  {"name": "T", "email": email, "password": password})
    assert s == 200, (s, b[:200])
    row = _db.execute("SELECT id FROM members WHERE email = ?",
                      (email,)).fetchone()
    return op, row[0]


# --- the data module itself ---------------------------------------
check("53 teachbacks extracted", len(TEACHBACKS) == 53)
check("every teachback has id, title, and a body",
      all(t["id"] and t["title"] and len(t["body"]) > 500
          for t in TEACHBACKS))
check("family 911 teachback is the published de-identified version",
      "held private as a family record"
      in {t["id"]: t for t in TEACHBACKS}["teachback-family-911-call"]["body"])
check("every teachback has a non-empty HB 2011 domains field",
      all(isinstance(t.get("domains"), list) and len(t["domains"]) >= 1
          for t in TEACHBACKS))
check("every domains value is a valid domain number (1-4)",
      all(d in (1, 2, 3, 4) for t in TEACHBACKS for d in t["domains"]))
check("no teachback repeats a domain",
      all(len(set(t["domains"])) == len(t["domains"]) for t in TEACHBACKS))

# HB 2011 alignment markers: owner view only — none of these may
# appear in the anonymous or non-owner responses.
HB_MARKERS = [
    "Aligned to Oregon HB 2011",
    "OAR 950-040",
    "HB 2011 domains:",
    "Self-Awareness",
    "/teachbacks/research.pdf",
]
_RESEARCH_PDF = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "app_pkg", "hb2011_research.pdf")
_RESEARCH_BYTES = open(_RESEARCH_PDF, "rb").read()
check("the HB 2011 research paper is packaged in app_pkg",
      _RESEARCH_BYTES.startswith(b"%PDF") and len(_RESEARCH_BYTES) > 100000)

# --- anonymous: 303 to sign-in, no text ---------------------------
anon = client(follow=False)
s, b, h = req(anon, "GET", "/teachbacks")
check("anonymous GET /teachbacks is a 303", s == 303)
check("anonymous redirect goes to the sign-in home",
      h.get("Location", "").endswith("/members/"))
check("anonymous response carries no teachback body text",
      all(m not in b for m in BODY_MARKERS))
check("anonymous response carries no HB 2011 alignment content",
      all(m not in b for m in HB_MARKERS))
s, raw, h = req_bytes(anon, "GET", "/teachbacks/research.pdf")
check("anonymous GET /teachbacks/research.pdf is a 303", s == 303)
check("anonymous research.pdf redirect goes to the sign-in home",
      h.get("Location", "").endswith("/members/"))
check("anonymous research.pdf response is not the PDF",
      not raw.startswith(b"%PDF"))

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
      "Contents — 53 teachbacks" not in b)
check("non-owner sees NO HB 2011 alignment content",
      all(m not in b for m in HB_MARKERS))
s, raw, _ = req_bytes(plain_op, "GET", "/teachbacks/research.pdf")
check("non-owner GET /teachbacks/research.pdf is refused (403)",
      s == 403)
check("non-owner research.pdf response is not the PDF",
      not raw.startswith(b"%PDF"))

# --- signed-in CCCE owner: TOC + full texts ------------------------
owner_op, owner_id = signup(OWNER, OWNER_PW)
s, b, _ = req(owner_op, "GET", "/teachbacks")
check("member without the grant yet still sees the notice",
      "Included with the CCCE course" in b)
grant_access(owner_id, "ccce")
s, b, _ = req(owner_op, "GET", "/teachbacks")
check("CCCE owner GET /teachbacks is 200", s == 200)
check("CCCE owner sees the table of contents",
      "Contents — 53 teachbacks" in b)
check("CCCE owner sees the full teachback body text",
      all(m in b for m in BODY_MARKERS))
check("CCCE owner sees every teachback section anchor",
      all(f'id="{t["id"]}"' in b for t in TEACHBACKS))
check("CCCE owner does not see the buy notice",
      "Your account does not have CCCE access yet" not in b)
check("CCCE owner sees the HB 2011 alignment header",
      "Aligned to Oregon HB 2011" in b and "Oregon HB 2011 (2019)" in b
      and "OAR 950-040" in b)
check("CCCE owner sees all four domain names in the header",
      all(n in b for n in ("Self-Awareness", "Knowledge Acquisition",
                           "Skill Acquisition", "Educational Methodology")))
check("CCCE owner sees a domain tag line for every teachback",
      b.count("HB 2011 domains:") >= 2 * len(TEACHBACKS))
check("all-four-domains teachbacks render the full tag list",
      "HB 2011 domains: I, II, III, IV" in b)
check("single-domain teachback renders its exact tag line",
      '<section id="wireguard-teachback">'
      '<p class="small">HB 2011 domains: II</p>' in b)
check("CCCE owner sees the research paper download link",
      "/teachbacks/research.pdf" in b
      and "the HB 2011 framework paper" in b)
s, raw, h = req_bytes(owner_op, "GET", "/teachbacks/research.pdf")
check("owner GET /teachbacks/research.pdf is 200", s == 200)
check("owner research.pdf is served as application/pdf",
      h.get("Content-Type", "").startswith("application/pdf"))
check("owner research.pdf bytes are the packaged paper",
      raw == _RESEARCH_BYTES)

print(f"\n{sum(1 for _, ok in results if ok)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
