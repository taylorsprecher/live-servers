#!/usr/bin/env python3
"""In-process tests for the owner-only Mailboxes page —
run: python3 test_mailboxes.py

Taylor, 2027-01-01: "Build mailboxes" / "Stack all levels" /
"We have to build script to incorporate into website" — plus
"We can incorporate Executive Updates there."

Covered:
  * the gate: anonymous visitors are redirected to the site
    root, a signed-in non-owner gets 403, only the owner sees
    the page;
  * the page stacks all four levels (mailboxes, domain, live
    DNS authentication, plan) plus the Executive Updates brief,
    newest first;
  * the DNS checker's wire-format parser against fixture
    packets (TXT character-strings joined, MX preference +
    exchange), and the OK / MISSING verdicts against injected
    resolvers (present, missing, pointing elsewhere, failing);
  * the DKIM discipline: only the first characters of the key
    are ever shown — the full key appears nowhere, in the check
    detail or on the page.

Stands the real app up on an ephemeral port against a throwaway
SQLite DB (the test_owner_reset.py pattern). No live DNS: the
page's DNS cache is primed with fixture checks for the HTTP
checks, and the checker itself is exercised through injected
resolvers.
"""

import http.cookiejar
import os
import struct
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

_TMP = tempfile.mkdtemp(prefix="mailboxes-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app_pkg import dnscheck  # noqa: E402
from app_pkg.executive_updates_data import EXECUTIVE_UPDATES  # noqa: E402
from app_pkg.pages import esc, mailboxes_page  # noqa: E402
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import init_db  # noqa: E402

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"

OWNER = "taylorsprecher@gmail.com"
BUYER = "buyer@example.com"
OWNER_PW = "ownerpw123"
BUYER_PW = "buyerpw123"
DOMAIN = "911transedu.net"
FAKE_DKIM = "v=DKIM1; k=rsa; p=" + "QUJD" * 80 + "ENDOFTAIL"

results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


def client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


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


# --- DNS wire-format fixtures --------------------------------------
def _name_wire(name):
    out = b""
    for label in name.rstrip(".").split("."):
        raw = label.encode()
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def _response(qname, qtype, answers):
    packet = struct.pack("!HHHHHH", 0x2A41, 0x8180, 1, len(answers), 0, 0)
    packet += _name_wire(qname) + struct.pack("!HH", qtype, 1)
    for rtype, rdata in answers:
        packet += (b"\xc0\x0c"
                   + struct.pack("!HHIH", rtype, 1, 300, len(rdata))
                   + rdata)
    return packet


def _txt_rdata(value, chunks=None):
    out = b""
    for chunk in (chunks if chunks is not None else [value]):
        raw = chunk.encode()
        for i in range(0, len(raw), 255):
            piece = raw[i:i + 255]
            out += bytes([len(piece)]) + piece
    return out


def _mx_rdata(pref, exchange):
    return struct.pack("!H", pref) + _name_wire(exchange)


# --- parser: TXT strings join, MX decodes --------------------------
spf_value = "v=spf1 include:_spf.google.com include:amazonses.com ~all"
packet = _response(DOMAIN, dnscheck.RTYPE_TXT, [(
    dnscheck.RTYPE_TXT,
    _txt_rdata(spf_value, chunks=[spf_value[:20], spf_value[20:]]))])
records = dnscheck.parse_response(packet)
check("parser joins split TXT character-strings",
      records == [(dnscheck.RTYPE_TXT, spf_value)])

packet = _response(DOMAIN, dnscheck.RTYPE_MX, [(
    dnscheck.RTYPE_MX, _mx_rdata(1, "smtp.google.com"))])
records = dnscheck.parse_response(packet)
check("parser decodes MX preference + exchange",
      records == [(dnscheck.RTYPE_MX, (1, "smtp.google.com"))])

packet = _response("google._domainkey." + DOMAIN, dnscheck.RTYPE_TXT, [(
    dnscheck.RTYPE_TXT, _txt_rdata(FAKE_DKIM))])
records = dnscheck.parse_response(packet)
check("parser reassembles a long multi-string DKIM value",
      records == [(dnscheck.RTYPE_TXT, FAKE_DKIM)])


# --- checker verdicts against injected resolvers -------------------
def present_resolver(name, rtype):
    if rtype == dnscheck.RTYPE_MX and name == DOMAIN:
        return [(dnscheck.RTYPE_MX, (1, "smtp.google.com"))]
    if rtype == dnscheck.RTYPE_TXT and name == DOMAIN:
        return [(dnscheck.RTYPE_TXT, spf_value)]
    if name == "google._domainkey." + DOMAIN:
        return [(dnscheck.RTYPE_TXT, FAKE_DKIM)]
    if name == "_dmarc." + DOMAIN:
        return [(dnscheck.RTYPE_TXT,
                 "v=DMARC1; p=none; rua=mailto:taylor@911transedu.net")]
    return []


checks = dnscheck.dns_auth_checks(DOMAIN, resolver=present_resolver)
by_key = {c["key"]: c for c in checks}
check("all four DNS checks OK when the records are present",
      len(checks) == 4 and all(c["ok"] for c in checks))
dkim_detail = by_key["dkim"]["detail"]
check("DKIM detail is truncated to the first characters",
      len(dkim_detail) <= 25 and FAKE_DKIM not in dkim_detail
      and "ENDOFTAIL" not in dkim_detail)

checks = dnscheck.dns_auth_checks(DOMAIN, resolver=lambda n, t: [])
check("all four DNS checks MISSING when no records answer",
      len(checks) == 4 and not any(c["ok"] for c in checks))


def elsewhere_resolver(name, rtype):
    if rtype == dnscheck.RTYPE_MX:
        return [(dnscheck.RTYPE_MX, (10, "mail.example.com"))]
    return present_resolver(name, rtype)


checks = dnscheck.dns_auth_checks(DOMAIN, resolver=elsewhere_resolver)
by_key = {c["key"]: c for c in checks}
check("MX pointing away from Google is not OK",
      not by_key["mx"]["ok"] and "elsewhere" in by_key["mx"]["detail"])


def failing_resolver(name, rtype):
    raise OSError("no nameserver answered")


checks = dnscheck.dns_auth_checks(DOMAIN, resolver=failing_resolver)
check("a failed lookup reports MISSING, never OK",
      len(checks) == 4 and not any(c["ok"] for c in checks)
      and all("lookup failed" in c["detail"] for c in checks))

check("preview truncates with an ellipsis",
      dnscheck.preview("x" * 100) == "x" * 42 + "…"
      and dnscheck.preview("short") == "short")


# --- page render (fixture checks injected, no live DNS) ------------
fixture_checks = dnscheck.dns_auth_checks(DOMAIN, resolver=present_resolver)
page = mailboxes_page({"id": 1, "email": OWNER}, checks=fixture_checks)
check("page stacks Level 1 — Mailboxes", "Level 1 — Mailboxes" in page)
check("page lists the Workspace mailbox",
      "taylor@911transedu.net" in page and "License 1 of 1" in page)
check("legacy address is shown as a note, not a Workspace mailbox",
      "taylor_sprecher@911transedu.net" in page
      and "not a Google Workspace mailbox" in page
      and "March 23, 2027" in page)
check("page stacks Level 2 — Domain",
      "Level 2 — Domain" in page
      and "verified with Google Workspace" in page)
check("page stacks Level 3 — DNS authentication",
      "Level 3 — DNS authentication" in page
      and page.count("<strong class=\"ok\">OK</strong>") == 4)
check("page stacks Level 4 — Plan",
      "Level 4 — Plan" in page and "Business Starter" in page
      and "January 14, 2027" in page and "January 15, 2027" in page)
check("the full DKIM key appears nowhere on the page",
      FAKE_DKIM not in page and "ENDOFTAIL" not in page)
check("page shows the Executive Updates section",
      "Executive Updates" in page)
for entry in EXECUTIVE_UPDATES:
    check(f"executive update renders: {entry['headline']}",
          esc(entry["headline"]) in page
          and esc(entry["detail"]) in page
          and entry["time"] in page)
positions = [page.index(e["time"]) for e in EXECUTIVE_UPDATES]
check("executive updates render newest first (list order)",
      positions == sorted(positions))

missing_page = mailboxes_page(
    {"id": 1, "email": OWNER},
    checks=dnscheck.dns_auth_checks(DOMAIN, resolver=lambda n, t: []))
check("page shows MISSING when the records do not answer",
      missing_page.count("MISSING") == 4)


# --- the gate over HTTP ---------------------------------------------
op = client()
s, b = req(op, "POST", "/signup", {
    "name": "Owner", "email": OWNER, "password": OWNER_PW})
check("owner account created", s == 200)
op2 = client()
s, b = req(op2, "POST", "/signup", {
    "name": "Buyer", "email": BUYER, "password": BUYER_PW})
check("buyer account created", s == 200)

anon = urllib.request.build_opener(_NoRedirect())
s, b = req(anon, "GET", "/mailboxes")
check("anonymous visitor is redirected away (303)", s == 303)
check("anonymous visitor never sees the page",
      "Mailboxes — 911transedu.net" not in b)

s, b = req(op2, "POST", "/signin",
           {"email": BUYER, "password": BUYER_PW})
check("buyer signs in", "Member Desk" in b)
s, b = req(op2, "GET", "/mailboxes")
check("signed-in non-owner gets 403", s == 403 and "Forbidden" in b)
check("non-owner never sees the Executive Updates",
      "Executive Updates" not in b)

# Prime the DNS cache with the fixture checks so the owner's
# page load does no live DNS in the test environment.
dnscheck._cache["checks"] = fixture_checks
dnscheck._cache["at"] = time.monotonic()
s, b = req(op, "POST", "/signin",
           {"email": OWNER, "password": OWNER_PW})
check("owner signs in", "Member Desk" in b)
s, b = req(op, "GET", "/mailboxes")
check("owner gets the mailboxes page", s == 200
      and "Mailboxes — 911transedu.net" in b)
check("owner's page carries the Executive Updates",
      "Executive Updates" in b and "Mailbox live" in b)
s, b = req(op, "GET", "/desk")
check("the Member Desk links to the mailboxes page",
      'href="/members/mailboxes"' in b)

print(f"\n{sum(1 for _, ok in results if ok)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
