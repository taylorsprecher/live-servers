#!/usr/bin/env python3
"""In-process tests for payment enforcement + the approvals
record — run: python3 test_approvals.py

Taylor, 2026-12-01: "State the payment is live, and enforce it
as the standing way to pay." The on-site card payment is LIVE
(first approved charge 2026-12-01) and is the standing way to
pay; access follows PAYMENT, never a self-report:

  * manual-rail orders (Cash App / Bitcoin / GoDaddy) record as
    pending — awaiting payment — and grant NOTHING;
  * the owner's "Confirm receipt — unlock" action
    (/members/manual/confirm) is the manual-rail grant: it
    confirms the order and opens the buyer's access;
  * the retired backlog sweep grants nothing;
  * an approved card/ACH charge in the ledger sales feed grants
    the buyer's access through grant_approved_ledger_sales —
    and marks their pending manual order for the same product
    paid (auto-processed); a declined charge grants nothing, and
    each charge grants exactly once;
  * /members/approvals is the owner-only RECORD of processed
    purchases (confirmed manual orders here; card/ACH purchases
    join from the ledger sales feed) — pending orders do not
    appear in it;
  * the buy pages state that card payment is live and carry the
    on-site card section only while card checkout is configured
    (CARD_CHECKOUT_READY).

Stands the real app up on an ephemeral port against a throwaway
SQLite DB (the test_storefront.py pattern). The ledger sales
feed is stubbed at the pages seam with canned card/ACH rows —
no network, no real charge, no real account.
"""

import http.cookiejar
import os
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

_TMP = tempfile.mkdtemp(prefix="approvals-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")
# Card checkout configured for this process (identifiers are
# dummies; nothing here can reach Authorize.net).
os.environ["AUTHNET_CARD_ENABLED"] = "1"
os.environ["AUTHNET_API_LOGIN_ID"] = "dummy-login-id"
os.environ["AUTHNET_CLIENT_KEY"] = "dummy-client-key"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_pkg.pages as pages  # noqa: E402
import app_pkg.store as store  # noqa: E402
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import (  # noqa: E402
    AUTO_PROCESSED_BY,
    _db,
    auto_process_pending_orders,
    grant_approved_ledger_sales,
    init_db,
    member_access,
)

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"

OWNER = "taylorsprecher@gmail.com"
BUYER = "buyer@example.com"
LEGACY = "legacy@example.com"

# Stage the packet zip where the content resolver looks for it.
ZIP_BYTES = b"PK\x03\x04 approvals-test packet"
_packet_dir = os.path.join(os.environ["CONTENT_DIR"], "packet")
os.makedirs(_packet_dir, exist_ok=True)
with open(os.path.join(_packet_dir, "ems-training-packet.zip"), "wb") as fh:
    fh.write(ZIP_BYTES)

# Canned ledger sales feed: one card purchase, one ACH purchase.
FEED_ROWS = [
    {
        "order_id": "11111111-2222-3333-4444-555555555555",
        "created_at": "2026-11-30T18:00:00+00:00",
        "product_key": "ccce",
        "amount_minor": 1500,
        "currency": "USD",
        "rail": "card",
        "buyer_email": "cardbuyer@example.com",
        "status": "completed",
        "trans_id": "1234567890",
    },
    {
        "order_id": "66666666-7777-8888-9999-000000000000",
        "created_at": "2026-11-30T17:00:00+00:00",
        "product_key": "packet",
        "amount_minor": 1500,
        "currency": "USD",
        "rail": "ach",
        "buyer_email": "achbuyer@example.com",
        "status": "completed",
        "trans_id": "1234567891",
    },
]
pages.ledger_sales = lambda: FEED_ROWS  # noqa: E731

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
    data = None
    headers = {}
    if body is not None:
        data = urllib.parse.urlencode(body).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(BASE + path, data=data, headers=headers,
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
    return _db.execute(
        "SELECT id FROM members WHERE email = ?", (email,)
    ).fetchone()["id"]


def orders(course_key):
    return _db.execute(
        "SELECT * FROM manual_orders WHERE course_key = ?",
        (course_key,)).fetchall()


def main():
    anon = client()
    noredir = urllib.request.build_opener(NoRedirect())

    # -- gating --------------------------------------------------
    try:
        noredir.open(BASE + "/approvals", timeout=10)
        gate = (None, "")
    except urllib.error.HTTPError as e:
        gate = (e.code, e.headers.get("Location", ""))
    check("anonymous /approvals redirects to the sign-in gate",
          gate[0] in (301, 302, 303) and gate[1].endswith("/members/"))

    owner, buyer, legacy = client(), client(), client()
    signup(owner, "Owner", OWNER)
    signup(buyer, "Buyer", BUYER)
    signup(legacy, "Legacy", LEGACY)

    status, _ = req(buyer, "GET", "/approvals")
    check("signed-in non-owner /approvals is 403", status == 403)
    status, page = text(owner, "GET", "/approvals")
    check("owner /approvals renders", status == 200
          and "Approvals — processed purchases" in page)
    check("approvals record starts with the feed's card + ACH rows",
          "cardbuyer@example.com" in page and "achbuyer@example.com" in page
          and "Card — Authorize.net" in page
          and "ACH — Authorize.net" in page)

    # -- manual order records as awaiting payment, grants nothing --
    status, page = text(buyer, "POST", "/cashapp/order",
                        {"course_key": "packet"})
    check("cashapp order answers with the enforced wording",
          status == 200 and "Cash App order recorded" in page
          and "awaiting payment" in page)
    rows = orders("packet")
    check("the order row is pending, unconfirmed",
          len(rows) == 1 and rows[0]["status"] == "pending"
          and rows[0]["confirmed_by"] is None
          and rows[0]["confirmed_at"] is None)
    check("recording grants NO access (payment enforced)",
          "packet" not in member_access(member_id(BUYER)))
    status, raw = req(buyer, "GET", "/content/packet")
    check("the download stays locked before payment",
          status == 403)
    order_id = rows[0]["id"]

    # -- a pending order is not in the processed record ------------
    status, page = text(owner, "GET", "/approvals")
    check("approvals record omits the still-pending buyer order",
          f"({BUYER})" not in page)
    check("approvals record has no confirm/reject actions",
          "<form" not in page and "manual/confirm" not in page)

    # -- owner confirms receipt: the manual grant ------------------
    status, _ = req(buyer, "POST", "/manual/confirm",
                    {"order_id": str(order_id)})
    check("a non-owner cannot confirm receipt", status == 403)
    check("the blocked confirm granted nothing",
          "packet" not in member_access(member_id(BUYER)))
    status, _ = req(owner, "POST", "/manual/confirm",
                    {"order_id": str(order_id)})
    rows = orders("packet")
    check("owner confirm stamps the order confirmed by the owner",
          status == 200 and rows[0]["status"] == "confirmed"
          and rows[0]["confirmed_by"] == OWNER
          and rows[0]["confirmed_at"] is not None)
    check("access opens at confirmed payment",
          "packet" in member_access(member_id(BUYER)))
    status, raw = req(buyer, "GET", "/content/packet")
    check("the download works after confirmed payment",
          status == 200 and raw == ZIP_BYTES)
    status, page = text(owner, "GET", "/approvals")
    check("approvals record now lists the confirmed manual order",
          BUYER in page and "Cash App" in page
          and "Confirmed by owner" in page)

    # -- the retired sweep grants nothing ---------------------------
    legacy_id = member_id(LEGACY)
    import time as _time
    now = int(_time.time())
    from app_pkg.store import _lock
    with _lock, _db:
        _db.execute(
            "INSERT INTO manual_orders (member_id, course_key, method, "
            "usd_cents, amount_text, detail, status, created_at) "
            "VALUES (?, 'ccce', 'godaddy', 1500, '$15.00', "
            "'GoDaddy Pay Link', 'pending', ?)",
            (legacy_id, now - 86400))
        _db.execute(
            "INSERT INTO manual_orders (member_id, course_key, method, "
            "usd_cents, amount_text, detail, status, created_at) "
            "VALUES (?, 'prototypes', 'cashapp', 1500, '$15.00', "
            "'$taylorsprecher2026', 'pending', ?)",
            (legacy_id, now - 43200))
    processed = auto_process_pending_orders()
    check("the retired sweep processes nothing", len(processed) == 0)
    check("the sweep granted nothing",
          member_access(legacy_id) == set())
    left = _db.execute(
        "SELECT COUNT(*) AS n FROM manual_orders WHERE status = 'pending'"
    ).fetchone()["n"]
    check("both legacy orders remain pending, awaiting payment",
          left == 2)

    # -- approved card/ACH charges grant access (the pipeline) ----
    # Taylor, 2026-12-09: "Always flip on once payment is
    # received." The buy-page checkouts complete inside the
    # payment-ledger service; grant_approved_ledger_sales is the
    # pipeline that turns a completed sale in its feed into the
    # buyer's access here (the server runs it on a sweep).
    status, page = text(buyer, "POST", "/cashapp/order",
                        {"course_key": "ccce"})
    rows = [o for o in orders("ccce")
            if o["member_id"] == member_id(BUYER)]
    check("buyer's ccce manual order starts pending, no access",
          status == 200 and len(rows) == 1
          and rows[0]["status"] == "pending"
          and "ccce" not in member_access(member_id(BUYER)))

    sweep_feed = [
        # The buyer's approved card charge for the same product.
        {"order_id": "aaaaaaaa-0000-0000-0000-000000000001",
         "created_at": "2026-12-08T21:35:00+00:00",
         "product_key": "ccce", "amount_minor": 1500,
         "currency": "USD", "rail": "card",
         "buyer_email": BUYER, "status": "completed",
         "trans_id": "121968153234"},
        # A declined card charge for the legacy member: no grant.
        {"order_id": "aaaaaaaa-0000-0000-0000-000000000002",
         "created_at": "2026-12-08T21:36:00+00:00",
         "product_key": "ccce", "amount_minor": 1500,
         "currency": "USD", "rail": "card",
         "buyer_email": LEGACY, "status": "failed",
         "trans_id": "9999999999"},
        # The legacy member's approved ACH charge: grants too.
        {"order_id": "aaaaaaaa-0000-0000-0000-000000000003",
         "created_at": "2026-12-08T21:37:00+00:00",
         "product_key": "packet", "amount_minor": 1500,
         "currency": "USD", "rail": "ach",
         "buyer_email": LEGACY, "status": "completed",
         "trans_id": "9999999998"},
    ]
    real_feed = store.ledger_sales
    store.ledger_sales = lambda: sweep_feed  # noqa: E731
    grants = grant_approved_ledger_sales()
    check("the sweep grants the approved card + ACH sales",
          sorted(grants) == sorted([(member_id(BUYER), "ccce"),
                                    (member_id(LEGACY), "packet")]))
    check("approved card charge flips the buyer's access on",
          "ccce" in member_access(member_id(BUYER)))
    rows = [o for o in orders("ccce")
            if o["member_id"] == member_id(BUYER)]
    check("the buyer's pending order is marked paid by the charge",
          rows[0]["status"] == "confirmed"
          and rows[0]["confirmed_by"] == AUTO_PROCESSED_BY
          and rows[0]["confirmed_at"] is not None)
    check("approved ACH charge flips access on too",
          "packet" in member_access(member_id(LEGACY)))
    check("a FAILED charge grants nothing",
          "ccce" not in member_access(member_id(LEGACY)))
    left = _db.execute(
        "SELECT COUNT(*) AS n FROM manual_orders WHERE status = 'pending'"
    ).fetchone()["n"]
    check("manual orders with no charge behind them stay pending",
          left == 2)
    again = grant_approved_ledger_sales()
    store.ledger_sales = real_feed
    check("a re-run grants nothing twice (one grant per charge)",
          again == [])

    # -- card section gating + the live-payment statement ----------
    status, buy = text(anon, "GET", "/buy/packet")
    check("card section renders while configured (anon note)",
          status == 200 and "pay by card" in buy)
    check("buy page states card payment is live",
          status == 200 and "Card payment is live" in buy
          and "standing way to pay" in buy)
    status, buy = text(buyer, "GET", "/buy/emspr")
    check("signed-in buy page carries the card form + ledger route",
          status == 200 and 'id="card-pay"' in buy
          and "/ledger/checkout/card" in buy
          and "dummy-client-key" in buy
          and "opens your access automatically" in buy)

    for env_extra, expect in (
        ({"AUTHNET_CARD_ENABLED": "1"}, "True"),
        ({"AUTHNET_CARD_ENABLED": ""}, "False"),
        ({"AUTHNET_API_LOGIN_ID": ""}, "False"),
    ):
        env = dict(os.environ)
        env.update(env_extra)
        out = subprocess.run(
            [sys.executable, "-c",
             "import app_pkg.config as c; print(c.CARD_CHECKOUT_READY)"],
            capture_output=True, text=True, env=env,
            cwd=os.path.dirname(os.path.abspath(__file__)))
        check(f"gate CARD_CHECKOUT_READY={expect} with {env_extra}",
              out.stdout.strip() == expect)

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILURES:", *failed, sep="\n  ")
        sys.exit(1)


if __name__ == "__main__":
    main()
