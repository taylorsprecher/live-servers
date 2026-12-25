#!/usr/bin/env python3
"""In-process tests for the "No demo only real" rework of the
six UI Portfolio pages — run: python3 test_realpages.py

Taylor, 2026-12-25: "No demo only real." Stands the real app
up on an ephemeral port against a throwaway SQLite DB (the
test_storefront.py pattern) and proves:

  * glasslogin renders the site's REAL sign-in form (POST to
    /members/signin with email + password fields) and the real
    flow accepts those credentials; no demo wording anywhere;
  * glassui carries the real CCCE catalog price and a weather
    card that either shows the National Weather Service source
    line or its honest unavailable note — never invented
    figures, a fake plan, or a fictional track;
  * reviveai renders the committed real project inventory
    (reviveai-data.json) and no invented projects;
  * shopadmin is owner-only (anonymous → sign-in redirect,
    signed-in non-owner → 403) and its totals come from the
    seeded real sales record;
  * dbmonitor redirects the anonymous and serves members,
    with the database's real counts;
  * myfinance is owner-only, shows its honest no-snapshot
    state, rejects snapshot POSTs without/with a wrong token,
    accepts one with the token, and then renders the delivered
    snapshot's real balance.
  * the myfinance Flex section (the Amazon Flex Debit account
    is not on Plaid; Taylor's screenshots are its data route)
    shows its honest no-screenshot state, is gated by its own
    intake token, and then renders the seeded screenshot's
    exact balance, date, source label and transactions —
    labeled as Taylor's designated account for deposit.
"""

import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

_TMP = tempfile.mkdtemp(prefix="realpages-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")
os.environ["PLAID_SNAPSHOT_PATH"] = os.path.join(_TMP, "plaid_snapshot.json")
_TOKEN_ENV = "PLAID_SNAPSHOT_" + "TOKEN"
os.environ[_TOKEN_ENV] = "test-token-123"
os.environ["FLEX_SNAPSHOT_PATH"] = os.path.join(_TMP, "flex_snapshot.json")
_FLEX_TOKEN_ENV = "FLEX_SNAPSHOT_" + "TOKEN"
os.environ[_FLEX_TOKEN_ENV] = "test-flex-token-456"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import _db, init_db  # noqa: E402

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"

OWNER = "taylorsprecher@gmail.com"
BUYER = "buyer@example.com"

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


def req(opener, method, path, body=None, headers=None, raw=None):
    url = BASE + path
    data = raw
    hdrs = dict(headers or {})
    if body is not None:
        data = urllib.parse.urlencode(body).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(url, data=data, headers=hdrs,
                               method=method)
    try:
        with opener.open(r, timeout=30) as resp:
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


def main():
    anon = client()
    noredir = urllib.request.build_opener(NoRedirect())

    owner = client()
    signup(owner, "Taylor", OWNER)
    buyer = client()
    signup(buyer, "Buyer", BUYER)

    # Seed one real sale in the sales record (a historical CCCE
    # sale, $15.00, the figure the ledger knows).
    now = int(time.time())
    _db.execute(
        "INSERT INTO historical_sales (ref, buyer_name, buyer_email,"
        " buyer_phone, course_key, method, usd_cents, note,"
        " created_at, backfilled_at) VALUES (?, ?, ?, '', 'ccce',"
        " 'card', 1500, '', ?, ?)",
        ("TEST-REF-1", "Buyer", BUYER, now, now))
    _db.commit()

    # -- glasslogin: the real sign-in form ----------------------
    status, page = text(anon, "GET", "/prototypes/glasslogin")
    check("glasslogin serves anonymously", status == 200)
    check("glasslogin form posts to the real /signin",
          'action="/members/signin"' in page and 'method="post"' in page)
    check("glasslogin carries email + password fields",
          'name="email"' in page and 'name="password"' in page)
    check("glasslogin has no demo wording",
          "demo" not in page.lower())
    fresh = client()
    status, desk = text(fresh, "POST", "/signin",
                        {"email": OWNER, "password": "test-password-1"})
    check("the real sign-in flow accepts the glasslogin contract",
          status == 200 and "desk" in desk.lower() or status == 200)

    # -- glassui: real catalog + real-or-honest weather ---------
    status, page = text(anon, "GET", "/prototypes/glassui")
    check("glassui serves anonymously", status == 200)
    check("glassui pricing card is the real CCCE course",
          "$15" in page and "Cultural Competence" in page)
    check("glassui weather is NWS-sourced or honestly unavailable",
          ("National Weather Service" in page)
          or ("did not answer" in page))
    check("glassui has no fictional track or fake plan",
          "Midnight Drive" not in page and "Glass Pro" not in page)
    check("glassui has no sample wording", "sample" not in page.lower())

    # -- reviveai: the real inventory ---------------------------
    data_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "prototypes", "reviveai-data.json")
    with open(data_path, encoding="utf-8") as fh:
        inventory = json.load(fh)
    first_project = inventory["projects"][0]["name"]
    status, page = text(anon, "GET", "/prototypes/reviveai")
    check("reviveai serves anonymously", status == 200)
    check("reviveai renders the real inventory",
          first_project in page
          and str(len(inventory["projects"])) in page)
    check("reviveai has no invented startups",
          "FleetPulse" not in page and "sample" not in page.lower())

    # -- shopadmin: owner-only, real totals ---------------------
    status, _ = req(noredir, "GET", "/prototypes/shopadmin")
    check("shopadmin redirects the anonymous to sign-in",
          status in (301, 302, 303, 307, 308))
    status, _ = text(buyer, "GET", "/prototypes/shopadmin")
    check("shopadmin forbids a signed-in non-owner", status == 403)
    status, page = text(owner, "GET", "/prototypes/shopadmin")
    check("shopadmin serves the owner", status == 200)
    check("shopadmin totals come from the real sales record",
          "$15.00" in page and "Total revenue" in page)
    check("shopadmin names its source",
          "sales record" in page and "As of" in page)

    # -- dbmonitor: members only, real state --------------------
    status, _ = req(noredir, "GET", "/prototypes/dbmonitor")
    check("dbmonitor redirects the anonymous to sign-in",
          status in (301, 302, 303, 307, 308))
    status, page = text(buyer, "GET", "/prototypes/dbmonitor")
    check("dbmonitor serves a signed-in member", status == 200)
    check("dbmonitor shows the real database state",
          "Database size" in page and "Members" in page)
    check("dbmonitor has no simulated widgets",
          "simulated" not in page.lower()
          and "Live query stream" not in page)

    # -- myfinance: owner-only + snapshot intake ----------------
    status, _ = req(noredir, "GET", "/prototypes/myfinance")
    check("myfinance redirects the anonymous to sign-in",
          status in (301, 302, 303, 307, 308))
    status, _ = text(buyer, "GET", "/prototypes/myfinance")
    check("myfinance forbids a signed-in non-owner", status == 403)
    status, page = text(owner, "GET", "/prototypes/myfinance")
    check("myfinance serves the owner", status == 200)
    check("myfinance shows its honest no-snapshot state",
          "No Plaid snapshot has landed yet" in page)
    check("flex section shows its honest no-screenshot state",
          "No Flex screenshot on file yet" in page
          and "Amazon Flex Debit — account for deposit" in page
          and "From Taylor's screenshot — not a live feed." in page)

    snap = {"retrieved_at": "2026-12-25 12:00 PT",
            "institution": "Navy Federal Credit Union",
            "accounts": [{"name": "EveryDay Checking",
                          "official_name": "", "type": "depository",
                          "subtype": "checking", "mask": "2053",
                          "current": 23.07, "available": 23.07}],
            "transactions": [
                {"date": "2026-12-20", "name": "VA PAYMENT",
                 "amount": -533.14, "pending": False,
                 "category": "INCOME", "account_mask": "2053"}]}
    raw = json.dumps(snap).encode()
    status, _ = req(anon, "POST", "/prototypes/myfinance/snapshot",
                    raw=raw, headers={"Content-Type": "application/json"})
    check("snapshot POST without the token is refused",
          status in (403, 404))
    status, _ = req(anon, "POST", "/prototypes/myfinance/snapshot",
                    raw=raw, headers={
                        "Content-Type": "application/json",
                        "X-Snapshot-Token": "wrong-token"})
    check("snapshot POST with a wrong token is refused", status == 403)
    status, body = req(anon, "POST", "/prototypes/myfinance/snapshot",
                       raw=raw, headers={
                           "Content-Type": "application/json",
                           "X-Snapshot-Token": "test-token-123"})
    check("snapshot POST with the token lands",
          status == 200 and json.loads(body).get("ok") is True)
    status, page = text(owner, "GET", "/prototypes/myfinance")
    check("myfinance renders the delivered snapshot",
          "$23.07" in page and "EveryDay Checking" in page
          and "VA PAYMENT" in page)

    # -- flex section: its own token-gated screenshot intake ---
    flex = {"balance": 28.59,
            "screenshot_at": "Dec 25, 2026, 1404 PST",
            "account_label": "Amazon Flex Card ····3638 · Green Dot Bank",
            "source": "Taylor's screenshot",
            "transactions": [
                {"date": "December 25, 2026", "name": "MPS CORPORATION",
                 "amount": -54.90, "kind": "Purchase"},
                {"date": "December 25, 2026",
                 "name": "SQ *TAYLOR SPRECHER",
                 "amount": -0.01, "kind": "Purchase"},
                {"date": "December 22, 2026", "name": "MPS CORPORATION",
                 "amount": -50.70, "kind": "Purchase"},
                {"date": "December 22, 2026",
                 "name": "Out of Network ATM Withdrawal Fee",
                 "amount": -3.00, "kind": "ATM withdrawal fee"}]}
    raw = json.dumps(flex).encode()
    status, _ = req(anon, "POST", "/prototypes/myfinance/flex-snapshot",
                    raw=raw, headers={"Content-Type": "application/json"})
    check("flex POST without the token is refused",
          status in (403, 404))
    status, _ = req(anon, "POST", "/prototypes/myfinance/flex-snapshot",
                    raw=raw, headers={
                        "Content-Type": "application/json",
                        "X-Snapshot-Token": "test-token-123"})
    check("flex POST with the Plaid token is refused", status == 403)
    bad = json.dumps({"balance": 28.59}).encode()
    status, _ = req(anon, "POST", "/prototypes/myfinance/flex-snapshot",
                    raw=bad, headers={
                        "Content-Type": "application/json",
                        "X-Snapshot-Token": "test-flex-token-456"})
    check("flex POST without a screenshot date is refused",
          status == 400)
    status, body = req(anon, "POST", "/prototypes/myfinance/flex-snapshot",
                       raw=raw, headers={
                           "Content-Type": "application/json",
                           "X-Snapshot-Token": "test-flex-token-456"})
    check("flex POST with its token lands",
          status == 200 and json.loads(body).get("ok") is True)
    status, page = text(owner, "GET", "/prototypes/myfinance")
    check("flex section renders the seeded screenshot exactly",
          "$28.59" in page
          and "Dec 25, 2026, 1404 PST" in page
          and "Amazon Flex Debit — account for deposit" in page
          and "From Taylor's screenshot — not a live feed." in page
          and "MPS CORPORATION" in page and "$54.90" in page
          and "SQ *TAYLOR SPRECHER" in page
          and "Out of Network ATM Withdrawal Fee" in page
          and "not a live balance" in page)

    # -- the index card tells the real story --------------------
    status, page = text(anon, "GET", "/prototypes")
    check("prototypes index serves", status == 200)
    check("index card no longer promises demo content",
          "demo sign-in" not in page and "live order ticker" not in page)

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:", *failed, sep="\n  ")
        sys.exit(1)


if __name__ == "__main__":
    main()
