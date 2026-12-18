#!/usr/bin/env python3
"""In-process tests for the Phonolium add-on — run:
python3 test_addon.py

Taylor, 2026-12-11: "Make Phonolium package a $5 add on to
EMS package" + "Charge becomes per person." The Phonolium
Package is no longer sold standalone at $15:

  * the EMS Package buy page offers the add-on ($5 per person):
    paying $20 grants BOTH products to the paying account;
    paying $15 grants the EMS Package alone;
  * /members/buy/phonolium is a pointer page (no standalone
    purchase), and existing owners keep their download there;
  * a member who already owns the EMS Package can add
    Phonolium for $5 alone (the phonoliumaddon order/checkout),
    granting Phonolium only;
  * the charge is per person — every grant lands on the paying
    member's own account, never on anyone else's;
  * manual rails record pending and grant nothing until the
    owner confirms; approved card/ACH sales grant through the
    ledger sweep, bundle and add-on keys included.

Also covered (Taylor, 2026-12-12, Bitcoin convert-and-deposit
fix): with BITCOIN_DEPOSIT_ADDRESS set for this process, the
buy pages render the deposit-address form — the address alone
on its own line, the USD price, and the live BTC quote (the
rate seam is stubbed; with the rate down the section quotes at
deposit time instead) — and a Bitcoin order records pending in
USD against the address, granting nothing. The unset state is
covered by test_storefront.py.

Stands the real app up on an ephemeral port against a throwaway
SQLite DB (the test_storefront.py pattern). The ledger sales
feed is stubbed at the store seam — no network, no real charge.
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

_TMP = tempfile.mkdtemp(prefix="addon-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")
# Card checkout configured for this process (identifiers are
# dummies; nothing here can reach Authorize.net).
os.environ["AUTHNET_CARD_ENABLED"] = "1"
os.environ["AUTHNET_API_LOGIN_ID"] = "dummy-login-id"
os.environ["AUTHNET_CLIENT_KEY"] = "dummy-client-key"
# Bitcoin deposit address set for this process (Taylor,
# 2026-12-12): the buy pages render the deposit-address form of
# the Bitcoin section. A fixture string, not a real address.
os.environ["BITCOIN_DEPOSIT_ADDRESS"] = "TEST-BTC-DEPOSIT-ADDRESS-0001"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_pkg.store as store  # noqa: E402
from app_pkg.catalog import grant_keys_for  # noqa: E402
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import (  # noqa: E402
    _db,
    grant_access,
    grant_approved_ledger_sales,
    init_db,
    manual_order_target,
    member_access,
)

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"

OWNER = "taylorsprecher@gmail.com"
BUYER = "buyer@example.com"          # buys the $20 bundle (Cash App)
OWNER_BASE = "emsowner@example.com"  # owns EMS Package, adds $5
FRESH = "fresh@example.com"          # owns nothing, tries standalone
PHON_OWNER = "phonowner@example.com"  # already owns Phonolium
SWEEP_BUNDLE = "sweepbundle@example.com"
SWEEP_ADDON = "sweepaddon@example.com"

# Stage the two product zips where the content resolver looks.
for key, fname in (("emspackage", "ems-package.zip"),
                   ("phonolium", "phonolium-package.zip")):
    d = os.path.join(os.environ["CONTENT_DIR"], key)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, fname), "wb") as fh:
        fh.write(b"PK\x03\x04 addon-test " + key.encode())

results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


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


def member_id(email):
    row = _db.execute(
        "SELECT id FROM members WHERE email = ?", (email,)).fetchone()
    return row["id"]


def orders_for(email, course_key=None):
    q = ("SELECT o.* FROM manual_orders o JOIN members m "
         "ON m.id = o.member_id WHERE m.email = ?")
    args = [email]
    if course_key:
        q += " AND o.course_key = ?"
        args.append(course_key)
    return _db.execute(q, args).fetchall()


def main():
    anon = client()
    owner = client()
    signup(owner, "Owner", OWNER)
    buyer = client()
    signup(buyer, "Buyer", BUYER)
    ems_owner = client()
    signup(ems_owner, "EMS Owner", OWNER_BASE)
    grant_access(member_id(OWNER_BASE), "emspackage")
    fresh = client()
    signup(fresh, "Fresh", FRESH)
    phon_owner = client()
    signup(phon_owner, "Phon Owner", PHON_OWNER)
    grant_access(member_id(PHON_OWNER), "phonolium")
    sweep_b = client()
    signup(sweep_b, "Sweep Bundle", SWEEP_BUNDLE)
    sweep_a = client()
    signup(sweep_a, "Sweep Addon", SWEEP_ADDON)
    grant_access(member_id(SWEEP_ADDON), "emspackage")

    # -- unit: order-key resolution + grant mapping -------------
    key, cents, refusal = manual_order_target(
        member_id(BUYER),
        {"key": "emspackage", "cents": 1500}, addon_requested=True)
    check("unit: bundle resolves to emsbundle at 2000 cents",
          (key, cents, refusal) == ("emsbundle", 2000, None))
    key, cents, refusal = manual_order_target(
        member_id(OWNER_BASE),
        {"key": "phonolium", "cents": 1500, "addon_only": True})
    check("unit: EMS owner resolves phonolium to the $5 add-on order",
          (key, cents, refusal) == ("phonoliumaddon", 500, None))
    key, cents, refusal = manual_order_target(
        member_id(FRESH),
        {"key": "phonolium", "cents": 1500, "addon_only": True})
    check("unit: non-owner is refused a standalone phonolium order",
          key is None and refusal and "add-on" in refusal)
    check("unit: grant mapping opens both / phonolium / itself",
          grant_keys_for("emsbundle") == ("emspackage", "phonolium")
          and grant_keys_for("phonoliumaddon") == ("phonolium",)
          and grant_keys_for("ccce") == ("ccce",))

    # -- the pointer page ----------------------------------------
    status, page = text(anon, "GET", "/buy/phonolium")
    check("GET /buy/phonolium renders the pointer page",
          status == 200 and "$5 as an add-on" in page
          and "per person" in page)
    check("pointer page links the EMS Package buy page",
          "/buy/emspackage" in page)
    check("pointer page offers no standalone purchase",
          "cashapp/order" not in page and "card-pay" not in page
          and "Record my Cash App order" not in page)
    status, page = text(phon_owner, "GET", "/buy/phonolium")
    check("existing phonolium owner keeps the download on the buy page",
          status == 200 and "already have access" in page
          and "/content/phonolium" in page)
    status, _ = req(phon_owner, "GET", "/content/phonolium")
    check("existing owner's phonolium download still serves",
          status == 200)
    status, _ = req(buyer, "GET", "/content/phonolium")
    check("non-owner phonolium download still gated", status == 403)

    # -- storefront listing ---------------------------------------
    status, home = text(anon, "GET", "/")
    check("home catalog no longer lists phonolium standalone",
          "/buy/phonolium" not in home and "/buy/emspackage" in home)

    # -- the bundle on the EMS Package buy page -------------------
    status, page = text(buyer, "GET", "/buy/emspackage")
    check("EMS Package buy page offers the add-on checkbox",
          status == 200 and 'id="phonolium-addon"' in page)
    check("buy page states $5 per person and the $20 total",
          "$5 per person" in page and "$20.00" in page)
    check("card checkout can post the bundle product key",
          "emsbundle" in page)

    status, _ = text(buyer, "POST", "/cashapp/order",
                     {"course_key": "emspackage"})
    rows = orders_for(BUYER, "emspackage")
    check("plain Cash App order records the EMS Package at $15 pending",
          status == 200 and len(rows) == 1
          and rows[0]["usd_cents"] == 1500
          and rows[0]["status"] == "pending"
          and member_access(member_id(BUYER)) == set())

    status, _ = text(buyer, "POST", "/cashapp/order",
                     {"course_key": "emspackage", "addon": "phonolium"})
    rows = orders_for(BUYER, "emsbundle")
    check("add-on Cash App order records the bundle at $20 pending",
          status == 200 and len(rows) == 1
          and rows[0]["usd_cents"] == 2000
          and rows[0]["amount_text"] == "$20.00"
          and rows[0]["status"] == "pending"
          and member_access(member_id(BUYER)) == set())
    bundle_order_id = rows[0]["id"]

    status, _ = text(owner, "POST", "/manual/confirm",
                     {"order_id": str(bundle_order_id)})
    check("confirming the bundle order grants BOTH products",
          member_access(member_id(BUYER)) == {"emspackage", "phonolium"})

    # -- the $5 add-on for an EMS Package owner --------------------
    status, page = text(ems_owner, "GET", "/buy/emspackage")
    check("EMS owner's buy page shows the $5 add-on section",
          status == 200 and "Add the Phonolium Package" in page
          and "$5 per person" in page and "phonoliumaddon" in page)
    status, _ = text(ems_owner, "POST", "/cashapp/order",
                     {"course_key": "phonolium"})
    rows = orders_for(OWNER_BASE, "phonoliumaddon")
    check("owner's phonolium order records as the $5 add-on, pending",
          status == 200 and len(rows) == 1
          and rows[0]["usd_cents"] == 500
          and rows[0]["amount_text"] == "$5.00"
          and member_access(member_id(OWNER_BASE)) == {"emspackage"})
    status, _ = text(owner, "POST", "/manual/confirm",
                     {"order_id": str(rows[0]["id"])})
    check("confirming the add-on grants phonolium only, keeps emspackage",
          member_access(member_id(OWNER_BASE))
          == {"emspackage", "phonolium"})

    # -- standalone phonolium order refused ------------------------
    status, page = text(fresh, "POST", "/cashapp/order",
                        {"course_key": "phonolium"})
    check("standalone phonolium order is refused with the add-on pointer",
          status == 200 and "no longer sold on its own" in page
          and orders_for(FRESH) == [])

    # -- the desk pointer ------------------------------------------
    status, desk = text(fresh, "GET", "/desk")
    check("desk shows phonolium as the $5 add-on, no order form for it",
          status == 200 and "$5 add-on" in desk
          and 'value="phonolium"' not in desk)

    # -- Bitcoin deposit address (Taylor, 2026-12-12) -------------
    import app_pkg.pages as _pages
    import app_pkg.routes as _routes
    from app_pkg.config import BITCOIN_DEPOSIT_ADDRESS
    addr = "TEST-BTC-DEPOSIT-ADDRESS-0001"
    check("deposit address setting is read from the environment",
          BITCOIN_DEPOSIT_ADDRESS == addr)
    real_quote = _pages.btc_quote
    _pages.btc_quote = lambda cents: ("0.00020000", 75000.0)  # noqa: E731
    try:
        status, page = text(anon, "GET", "/buy/ccce")
        check("deposit form: buy page shows the deposit section",
              status == 200
              and "Or pay with Bitcoin — in Cash App" in page
              and "account email in the payment note" in page)
        check("deposit form: the address stands alone on its own line",
              f"<p><code>{addr}</code></p>" in page)
        check("deposit form: USD price and live BTC quote both show",
              "$15.00" in page and "0.00020000 BTC" in page)
        check("deposit form: in-Cash-App Bitcoin wording is replaced",
              "Or pay with Bitcoin — inside Cash App" not in page)
    finally:
        _pages.btc_quote = real_quote
    _pages.btc_quote = lambda cents: (None, None)  # noqa: E731
    try:
        status, page = text(anon, "GET", "/buy/ccce")
        check("deposit form, rate down: address and USD still show",
              status == 200 and f"<p><code>{addr}</code></p>" in page
              and "$15.00" in page)
        check("deposit form, rate down: amount quoted at deposit time",
              "quoted at deposit time" in page
              and "0.00020000" not in page)
    finally:
        _pages.btc_quote = real_quote
    real_rquote = _routes.btc_quote
    _routes.btc_quote = lambda cents: ("0.00020000", 75000.0)  # noqa: E731
    try:
        status, page = text(fresh, "POST", "/bitcoin/order",
                            {"course_key": "ccce"})
    finally:
        _routes.btc_quote = real_rquote
    rows = [o for o in orders_for(FRESH, "ccce")
            if o["method"] == "bitcoin"]
    check("deposit form: bitcoin order records pending in USD",
          status == 200 and "Bitcoin order recorded" in page
          and len(rows) == 1 and rows[0]["usd_cents"] == 1500
          and rows[0]["status"] == "pending"
          and rows[0]["amount_text"] == "0.00020000 BTC"
          and addr in rows[0]["detail"]
          and member_access(member_id(FRESH)) == set())
    _routes.btc_quote = lambda cents: (None, None)  # noqa: E731
    try:
        status, page = text(fresh, "POST", "/bitcoin/order",
                            {"course_key": "packet"})
    finally:
        _routes.btc_quote = real_rquote
    rows = [o for o in orders_for(FRESH, "packet")
            if o["method"] == "bitcoin"]
    check("deposit form, rate down: order still records in USD",
          status == 200 and len(rows) == 1
          and rows[0]["usd_cents"] == 1500
          and rows[0]["status"] == "pending"
          and "quoted at deposit time" in rows[0]["amount_text"]
          and addr in rows[0]["detail"]
          and member_access(member_id(FRESH)) == set())

    # -- approved card sales grant through the sweep ----------------
    feed = [
        {"order_id": "bbbbbbbb-0000-0000-0000-000000000001",
         "created_at": "2026-12-11T21:00:00+00:00",
         "product_key": "emsbundle", "amount_minor": 2000,
         "currency": "USD", "rail": "card",
         "buyer_email": SWEEP_BUNDLE, "status": "completed",
         "trans_id": "2000000001"},
        {"order_id": "bbbbbbbb-0000-0000-0000-000000000002",
         "created_at": "2026-12-11T21:01:00+00:00",
         "product_key": "phonoliumaddon", "amount_minor": 500,
         "currency": "USD", "rail": "card",
         "buyer_email": SWEEP_ADDON, "status": "completed",
         "trans_id": "2000000002"},
    ]
    real_feed = store.ledger_sales
    store.ledger_sales = lambda: feed  # noqa: E731
    try:
        grants = grant_approved_ledger_sales()
    finally:
        store.ledger_sales = real_feed
    check("sweep grants both products for a bundle sale",
          (member_id(SWEEP_BUNDLE), "emspackage") in grants
          and (member_id(SWEEP_BUNDLE), "phonolium") in grants
          and member_access(member_id(SWEEP_BUNDLE))
          == {"emspackage", "phonolium"})
    check("sweep grants phonolium alone for an add-on sale",
          (member_id(SWEEP_ADDON), "phonolium") in grants
          and member_access(member_id(SWEEP_ADDON))
          == {"emspackage", "phonolium"})
    check("per person: the bundle grant touched no other account",
          member_access(member_id(FRESH)) == set())

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
