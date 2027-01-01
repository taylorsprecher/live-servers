#!/usr/bin/env python3
"""In-process tests for the prototypes storefront retirement —
run: python3 test_storefront.py

Taylor, 2026-11-30: "Remove the prototypes from the member store
and launch a standalone microsite for purchasing them." Taylor,
2026-12-31: "Remove apple air prototypes" — the sale came off
entirely; the checks below that encoded the microsite sale now
assert the full retirement. Stands the
real app up on an ephemeral port against a throwaway SQLite DB
(the test_phone.py pattern) and proves:

  * the home-page catalog no longer lists prototypes for sale,
    while the other five products still list;
  * GET /members/buy/prototypes renders the retired note (200,
    no purchase forms of any rail);
  * GET /members/prototypes-store is a 301 to the free viewing
    page;
  * the other buy pages still render;
  * no manual-rail order (cashapp / godaddy / bitcoin) can be
    created for prototypes by a member without access, and the
    refusal writes no manual_orders row;
  * another product's Cash App order still records fine;
  * an existing prototypes access grant still downloads the set
    zip from /members/content/prototypes, and a member without
    the grant still gets 403;
  * the /members/prototypes showcase page still serves;
  * a non-owner's Member Desk shows prototypes as no longer
    sold, links the free viewing page, and carries no order
    form for it;
  * the GoDaddy Pay Link rail is not offered on any buy page or
    on the payments wrapper, even with a link saved in settings
    (Taylor, 2026-12-11).
  * with BITCOIN_DEPOSIT_ADDRESS unset (this process never sets
    it), the buy pages keep the in-Cash-App Bitcoin wording and
    show no deposit-address section, and a Bitcoin order still
    records pending in USD (Taylor, 2026-12-12). The set state
    is covered by test_addon.py.
"""

import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

_TMP = tempfile.mkdtemp(prefix="storefront-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app_pkg.catalog import PROTOTYPES_MICROSITE_URL  # noqa: E402
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import (  # noqa: E402
    _db,
    _set_setting,
    grant_access,
    init_db,
    member_access,
    promo_expand_all_access,
)

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"
MICROSITE = PROTOTYPES_MICROSITE_URL

OWNER = "taylorsprecher@gmail.com"
BUYER = "buyer@example.com"

# Stage the prototypes set zip exactly where the content resolver
# looks for it (CONTENT_DIR/prototypes/<canonical name>).
ZIP_BYTES = b"PK\x03\x04 storefront-test prototypes set"
_proto_dir = os.path.join(os.environ["CONTENT_DIR"], "prototypes")
os.makedirs(_proto_dir, exist_ok=True)
with open(os.path.join(_proto_dir, "apple-air-prototypes.zip"), "wb") as fh:
    fh.write(ZIP_BYTES)

results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar))


def req(opener, method, path, body=None):
    url = BASE + path
    data = None
    headers = {}
    if body is not None:
        data = urllib.parse.urlencode(body).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(url, data=data, headers=headers,
                               method=method)
    try:
        with opener.open(r, timeout=20) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def text(opener, method, path, body=None):
    status, raw = req(opener, method, path, body)
    return status, raw.decode("utf-8", "replace")


def signup(opener, name, email):
    status, _ = req(opener, "POST", "/signup",
                    {"name": name, "email": email,
                     "password": "test-password-1"})
    assert status == 200, (email, status)


def order_rows(course_key):
    return _db.execute(
        "SELECT * FROM manual_orders WHERE course_key = ?",
        (course_key,)).fetchall()


def main():
    anon = client()
    noredir = urllib.request.build_opener(NoRedirect())

    # -- storefront listings --------------------------------------
    status, home = text(anon, "GET", "/")
    check("home page renders", status == 200)
    check("home catalog drops the prototypes buy card",
          "/buy/prototypes" not in home)
    # Phonolium drops out too: it is included with the EMS
    # Package now (an add-on 2026-12-11 – 2026-12-31, combined
    # 2026-12-31) — the full combined behavior is covered by
    # test_addon.py.
    check("home catalog drops the phonolium standalone buy card",
          "/buy/phonolium" not in home)
    for key in ("ccce", "emspr", "packet", "emspackage"):
        check(f"home catalog still lists {key}",
              f"/buy/{key}" in home)

    # -- the retired buy page ---------------------------------------
    # While the product was sold on its microsite (2026-11-30 –
    # 2026-12-31) this URL 301'd there; with the sale off
    # entirely the buy page itself renders the retired note.
    status, retired = text(anon, "GET", "/buy/prototypes")
    check("GET /buy/prototypes renders the retired note, no sale forms",
          status == 200 and "no longer sold" in retired
          and "/prototypes" in retired
          and "cashapp/order" not in retired
          and "bitcoin/order" not in retired
          and "card-pay" not in retired)
    status, packet_page = text(anon, "GET", "/buy/packet")
    check("GET /buy/packet still renders its buy page",
          status == 200 and "EMS Training Packet" in packet_page)

    # -- the ONE buy page (Taylor, 2026-12-18) -------------------
    try:
        noredir.open(BASE + "/buy/ccce", timeout=10)
        redir = (None, "")
    except Exception as e:
        redir = (getattr(e, "code", None), e.headers.get("Location", "") if hasattr(e, "headers") else "")
    check("GET /buy/ccce is a 301 to the one buy page",
          redir[0] == 301 and redir[1].endswith("/buy#ccce"))
    status, one = text(anon, "GET", "/buy")
    check("GET /buy is the one buy page with every product",
          status == 200 and "Buy — All Products, One Page" in one
          and 'id="ccce"' in one and 'id="emspr"' in one
          and 'id="packet"' in one and 'id="emspackage"' in one
          and "Card payment is live" in one)

    # -- the GoDaddy Pay Link rail is gone from the buy pages ----
    # (Taylor, 2026-12-11: "Delete the GoDaddy Pay Link rail from
    # the buy pages" — the site runs on its built-in options.)
    # Even with a link still saved in settings, no buy page offers
    # it and no GoDaddy order form renders; the other rails stay.
    _set_setting("godaddy_link_packet", "https://pay.example.invalid/x")
    status, packet_page = text(anon, "GET", "/buy/packet")
    check("buy page offers no GoDaddy Pay Link even when one is saved",
          status == 200 and "GoDaddy" not in packet_page
          and "/godaddy/order" not in packet_page)
    check("buy page still shows the built-in rails",
          "Cash App" in packet_page and "Bitcoin" in packet_page)
    status, payments_page = text(anon, "GET", "/payments")
    check("payments wrapper lists no GoDaddy rail",
          status == 200 and "GoDaddy" not in payments_page)
    _set_setting("godaddy_link_packet", "")

    # -- Bitcoin deposit address unset: current wording stands ----
    # (Taylor, 2026-12-12: the deposit-address form renders only
    # while BITCOIN_DEPOSIT_ADDRESS is set; this process never
    # sets it, so the in-Cash-App form must be exactly what shows.)
    check("buy page keeps the in-Cash-App Bitcoin wording",
          "Or pay with Bitcoin — inside Cash App" in packet_page
          and "$taylorsprecher2026" in packet_page)
    check("buy page shows no deposit-address section while unset",
          "Or pay with Bitcoin — in Cash App" not in packet_page)

    # -- accounts ---------------------------------------------------
    owner, buyer = client(), client()
    signup(owner, "Owner", OWNER)
    signup(buyer, "Buyer", BUYER)

    # -- no new order on any manual rail ----------------------------
    for rail in ("cashapp", "godaddy", "bitcoin"):
        status, page = text(buyer, "POST", f"/{rail}/order",
                            {"course_key": "prototypes"})
        check(f"POST /{rail}/order for prototypes is refused",
              status == 200 and "no longer sold on this site" in page)
    check("refusals wrote no prototypes manual_orders rows",
          len(order_rows("prototypes")) == 0)

    # -- another product still sells --------------------------------
    # Payment enforcement (Taylor, 2026-12-01): the order records
    # as pending — awaiting payment — and grants NOTHING. Access
    # follows confirmed payment only. Full coverage lives in
    # test_approvals.py.
    status, page = text(buyer, "POST", "/cashapp/order",
                        {"course_key": "packet"})
    rows = order_rows("packet")
    check("POST /cashapp/order for packet still records",
          status == 200 and "Cash App order recorded" in page
          and "awaiting payment" in page
          and len(rows) == 1)
    _bid = _db.execute(
        "SELECT id FROM members WHERE email = ?", (BUYER,)
    ).fetchone()["id"]
    check("the packet order is pending and grants nothing",
          rows and rows[0]["status"] == "pending"
          and rows[0]["confirmed_by"] is None
          and "packet" not in member_access(_bid))

    # -- a Bitcoin order (address unset) still records in USD -----
    import app_pkg.routes as _routes
    real_rquote = _routes.btc_quote
    _routes.btc_quote = lambda cents: ("0.00015000", 100000.0)  # noqa: E731
    try:
        status, page = text(buyer, "POST", "/bitcoin/order",
                            {"course_key": "ccce"})
    finally:
        _routes.btc_quote = real_rquote
    rows = [o for o in order_rows("ccce") if o["method"] == "bitcoin"]
    check("POST /bitcoin/order records pending in USD (address unset)",
          status == 200 and "Bitcoin order recorded" in page
          and len(rows) == 1 and rows[0]["usd_cents"] == 1500
          and rows[0]["status"] == "pending"
          and rows[0]["amount_text"] == "0.00015000 BTC"
          and rows[0]["confirmed_by"] is None)
    check("the bitcoin order grants nothing",
          "ccce" not in member_access(_bid))

    # -- desk: no order form for prototypes, retired note instead ---
    status, desk = text(buyer, "GET", "/desk")
    check("desk shows prototypes retired, links the free viewing page",
          "no longer sold" in desk and "/prototypes" in desk
          and MICROSITE not in desk)
    check("desk carries no order form for prototypes",
          'name="course_key" value="prototypes"' not in desk)

    # -- gated download: locked before the grant --------------------
    status, _ = req(buyer, "GET", "/content/prototypes")
    check("content download is 403 before the grant", status == 403)

    # -- grant (owner tool) and download -----------------------------
    buyer_id = _db.execute(
        "SELECT id FROM members WHERE email = ?", (BUYER,)
    ).fetchone()["id"]
    status, _ = req(owner, "POST", "/access",
                    {"member_id": str(buyer_id),
                     "course_key": "prototypes", "action": "grant"})
    check("owner grant for prototypes still applies", status == 200)
    status, raw = req(buyer, "GET", "/content/prototypes")
    check("existing prototypes access still downloads the set zip",
          status == 200 and raw == ZIP_BYTES)

    # -- showcase untouched ------------------------------------------
    status, showcase = text(anon, "GET", "/prototypes")
    check("prototypes showcase page still serves",
          status == 200 and "Apple Air Prototypes" in showcase)

    # -- the store page came down (Taylor, 2026-12-31) --------------
    try:
        noredir.open(BASE + "/prototypes-store", timeout=10)
        moved = (None, "")
    except urllib.error.HTTPError as e:
        moved = (e.code, e.headers.get("Location", ""))
    check("GET /prototypes-store is a 301 to the free viewing page",
          moved[0] == 301 and moved[1].endswith("/prototypes"))

    # -- rest-of-2026 promo: buy one, get every package ------------
    from app_pkg.catalog import COURSE_KEYS as _ALL_KEYS
    _promo_id = _db.execute(
        "SELECT id FROM members WHERE email = ?", (BUYER,)
    ).fetchone()["id"]
    # Pass an explicit in-promo time (2026-12-31 00:00 Los Angeles):
    # the promo ended 2027-01-01 00:00 America/Los_Angeles, so a
    # bare call after that date correctly returns [] and this check
    # would fail on the calendar alone, not on the sweep logic.
    promo_grants = promo_expand_all_access(now=1798704000)
    check("promo sweep expands a one-product member to every package",
          member_access(_promo_id) == set(_ALL_KEYS)
          and (_promo_id, "ccce") in promo_grants)
    check("promo sweep is off after Dec 31, 2026",
          promo_expand_all_access(now=1798790400) == [])

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILURES:", *failed, sep="\n  ")
        sys.exit(1)


if __name__ == "__main__":
    main()
