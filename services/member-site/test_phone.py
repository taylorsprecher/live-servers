#!/usr/bin/env python3
"""In-process tests for Website Phone (Route B) — run:
python3 test_phone.py

Stands the real app up on an ephemeral port against a throwaway
SQLite DB in a temp dir (the pwset-verify pattern) and exercises
the signaling layer over HTTP: anonymous refusal, presence,
call/answer/ICE/hangup, decline, cancel, missed (offline callee),
non-party refusal, and the obligation log (per-account recent +
owner-only full log). No real WebRTC media — SDP payloads are
opaque fixtures, exactly as the server treats them."""

import http.cookiejar
import json
import os
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

_TMP = tempfile.mkdtemp(prefix="phone-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")
os.environ["STREAM_DIR"] = os.path.join(_TMP, "stream")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import AIR_APPROVED_ANSWERS, init_db  # noqa: E402

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"

OWNER = "taylorsprecher@gmail.com"
ALICE = "alice@example.com"
BOB = "bob@example.com"
CAROL = "carol@example.com"
OFFER = {"type": "offer", "sdp": "v=0 fixture-offer"}
ANSWER = {"type": "answer", "sdp": "v=0 fixture-answer"}
ICE = {"candidate": "candidate:fixture", "sdpMid": "0"}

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


def req(opener, method, path, body=None, raw_json=False):
    url = BASE + path
    data = None
    headers = {}
    if body is not None:
        if raw_json:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        else:
            data = urllib.parse.urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(url, data=data, headers=headers,
                               method=method)
    try:
        with opener.open(r, timeout=20) as resp:
            text = resp.read().decode()
            return resp.status, text
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def signup(opener, name, email):
    status, _ = req(opener, "POST", "/signup",
                    {"name": name, "email": email,
                     "password": "test-password-1"})
    assert status == 200, (email, status)


def find_msg(messages, mtype, call_id=None):
    for m in messages:
        if m.get("type") == mtype and (
                call_id is None or m.get("call_id") == call_id):
            return m
    return None


def poll_msgs(opener):
    status, text = req(opener, "GET", "/phone/api/poll")
    assert status == 200, status
    return json.loads(text)["messages"]


def main():
    anon = client()
    noredir = urllib.request.build_opener(NoRedirect())

    # -- anonymous refusal -------------------------------------------
    try:
        noredir.open(BASE + "/phone", timeout=10)
        anon_page = (None, "")
    except urllib.error.HTTPError as e:
        anon_page = (e.code, e.headers.get("Location", ""))
    check("anon GET /phone redirects to sign-in",
          anon_page[0] == 303 and anon_page[1].endswith("/members/"))
    status, _ = req(anon, "POST", "/phone/api/call",
                    {"to": BOB, "offer": OFFER}, raw_json=True)
    check("anon POST /phone/api/call is 401", status == 401)
    status, _ = req(anon, "POST", "/phone/api/signal",
                    {"call_id": "x", "kind": "hangup"}, raw_json=True)
    check("anon POST /phone/api/signal is 401", status == 401)
    status, _ = req(anon, "GET", "/phone/api/directory")
    check("anon GET /phone/api/directory is 401", status == 401)
    status, _ = req(anon, "GET", "/phone/api/log")
    check("anon GET /phone/api/log is 403", status == 403)
    status, _ = req(anon, "POST", "/phone/api/number",
                    {"phone_number": "5035550100"}, raw_json=True)
    check("anon POST /phone/api/number is 401", status == 401)
    try:
        noredir.open(BASE + "/flex-legal-record", timeout=10)
        anon_flex = (None, "")
    except urllib.error.HTTPError as e:
        anon_flex = (e.code, e.headers.get("Location", ""))
    check("anon GET /flex-legal-record redirects to sign-in",
          anon_flex[0] == 303 and anon_flex[1].endswith("/members/"))
    try:
        noredir.open(BASE + "/appletv", timeout=10)
        anon_atv = (None, "")
    except urllib.error.HTTPError as e:
        anon_atv = (e.code, e.headers.get("Location", ""))
    check("anon GET /appletv redirects to sign-in",
          anon_atv[0] == 303 and anon_atv[1].endswith("/members/"))
    try:
        noredir.open(BASE + "/ares", timeout=10)
        anon_ares = (None, "")
    except urllib.error.HTTPError as e:
        anon_ares = (e.code, e.headers.get("Location", ""))
    check("anon GET /ares redirects to sign-in",
          anon_ares[0] == 303 and anon_ares[1].endswith("/members/"))
    # Trailing-slash forms serve the same pages (the /bodypalace
    # dual-match precedent) — anonymous visitors still get the
    # sign-in redirect, never the bare 404 Taylor hit on /ares/.
    for _slash_path, _label in (
            ("/phone/", "phone"), ("/appletv/", "appletv"),
            ("/ares/", "ares")):
        try:
            noredir.open(BASE + _slash_path, timeout=10)
            _anon_slash = (None, "")
        except urllib.error.HTTPError as e:
            _anon_slash = (e.code, e.headers.get("Location", ""))
        check(f"anon GET /{_label}/ redirects to sign-in",
              _anon_slash[0] == 303
              and _anon_slash[1].endswith("/members/"))

    # -- accounts ------------------------------------------------------
    owner, alice, bob, carol = client(), client(), client(), client()
    signup(owner, "Owner", OWNER)
    signup(alice, "Alice", ALICE)
    signup(bob, "Bob", BOB)
    signup(carol, "Carol", CAROL)

    status, text = req(alice, "GET", "/phone")
    check("signed-in GET /phone is 200 with own identity",
          status == 200 and ALICE in text and "Website Phone" in text)
    status, text = req(alice, "GET", "/phone/")
    check("signed-in GET /phone/ is 200 (trailing-slash form)",
          status == 200 and ALICE in text and "Website Phone" in text)
    flex_status, flex_text = req(alice, "GET", "/flex-legal-record")
    check("signed-in GET /flex-legal-record is 200 with the record",
          flex_status == 200 and "Flex Legal Record" in flex_text
          and "Paul Savas" in flex_text and "107.570" in flex_text
          and "organophosphate" in flex_text)
    check("phone page carries the your-number field",
          'id="myPhone"' in text and 'id="savePhoneBtn"' in text)

    # -- phone numbers ---------------------------------------------------
    from app_pkg.store import _db as _store_db
    init_db()  # second run: the column migrations must be no-ops
    member_cols = {r["name"] for r in
                   _store_db.execute("PRAGMA table_info(members)")}
    call_cols = {r["name"] for r in
                 _store_db.execute("PRAGMA table_info(phone_calls)")}
    check("migration: phone columns exist, init_db idempotent",
          "phone_number" in member_cols
          and "from_phone" in call_cols and "to_phone" in call_cols)

    status, text = req(alice, "POST", "/phone/api/number",
                       {"phone_number": "+1 (503) 939-1031"},
                       raw_json=True)
    body = json.loads(text)
    check("alice sets her number (normalized, + kept)",
          status == 200 and body.get("ok")
          and body.get("phone_number") == "+15039391031")
    status, text = req(alice, "GET", "/phone")
    check("alice's page pre-fills her saved number",
          status == 200 and "+15039391031" in text)
    status, text = req(alice, "POST", "/phone/api/number",
                       {"phone_number": "abc"}, raw_json=True)
    check("an implausible number is refused (400 bad_number)",
          status == 400
          and json.loads(text).get("error") == "bad_number")
    status, text = req(alice, "GET", "/phone")
    check("the refused save left alice's number unchanged",
          "+15039391031" in text)
    status, text = req(alice, "POST", "/phone/api/number",
                       {"phone_number": "503.555.0199"}, raw_json=True)
    check("alice updates her number",
          status == 200
          and json.loads(text).get("phone_number") == "5035550199")
    status, text = req(alice, "POST", "/phone/api/number",
                       {"phone_number": "+1 (503) 939-1031"},
                       raw_json=True)
    check("alice sets her number back for the call tests",
          status == 200
          and json.loads(text).get("phone_number") == "+15039391031")
    status, text = req(bob, "POST", "/phone/api/number",
                       {"phone_number": "503-555-0100"}, raw_json=True)
    check("bob sets his number",
          status == 200
          and json.loads(text).get("phone_number") == "5035550100")
    status, text = req(bob, "GET", "/phone")
    check("bob's page shows his number, never alice's",
          status == 200 and "5035550100" in text
          and "+15039391031" not in text)

    # Owner tool: set a member's number from the desk roster card.
    status, text = req(owner, "GET", "/desk")
    m = re.search(r'value="(\d+)">Carol', text)
    check("owner desk lists carol in the set-phone roster",
          status == 200 and m is not None)
    check("owner desk carries the no-reset grant script (Taylor 2026-12-12)",
          status == 200 and "DESK_GRANT" not in text
          and "form.action.slice(-7) === '/access'" in text
          and "form.action.slice(-15) === '/manual/confirm'" in text)
    carol_id = m.group(1) if m else "-1"
    status, _ = req(alice, "POST", "/owner/set-phone",
                    {"member_id": carol_id,
                     "phone_number": "971-555-0100"})
    check("non-owner POST /owner/set-phone is 403", status == 403)
    status, _ = req(owner, "POST", "/owner/set-phone",
                    {"member_id": carol_id,
                     "phone_number": "971-555-0100"})
    check("owner sets carol's number via the desk tool",
          status == 200)
    status, text = req(carol, "GET", "/phone")
    check("carol's page pre-fills the owner-set number",
          status == 200 and "9715550100" in text)

    # -- presence ------------------------------------------------------
    status, text = req(bob, "GET", "/phone/api/directory")
    check("bob registers presence via directory",
          status == 200 and json.loads(text)["members"] == [])
    status, text = req(alice, "GET", "/phone/api/directory")
    members = json.loads(text)["members"]
    check("alice's directory shows bob, not herself",
          [m["email"] for m in members] == [BOB])
    check("directory shows bob's saved phone number",
          members and members[0].get("phone") == "5035550100")
    status, text = req(bob, "GET", "/phone/api/directory")
    members = json.loads(text)["members"]
    check("bob's directory shows alice with her number",
          [m["email"] for m in members] == [ALICE]
          and members[0].get("phone") == "+15039391031")

    # -- offline callee: logged as missed ------------------------------
    status, text = req(alice, "POST", "/phone/api/call",
                       {"to": CAROL, "offer": OFFER}, raw_json=True)
    body = json.loads(text)
    check("call to offline member is refused (409 offline)",
          status == 409 and body.get("error") == "offline")
    status, text = req(alice, "GET", "/phone/api/recent")
    rows = json.loads(text)["calls"]
    check("offline attempt is in the obligation log as missed",
          len(rows) == 1 and rows[0]["outcome"] == "missed"
          and rows[0]["to_email"] == CAROL)
    check("missed row snapshots both accounts' numbers",
          rows[0]["from_phone"] == "+15039391031"
          and rows[0]["to_phone"] == "9715550100")

    # -- unknown + self -------------------------------------------------
    status, text = req(alice, "POST", "/phone/api/call",
                       {"to": "ghost@example.com", "offer": OFFER},
                       raw_json=True)
    check("call to unknown email is 404", status == 404)
    status, text = req(alice, "POST", "/phone/api/call",
                       {"to": ALICE, "offer": OFFER}, raw_json=True)
    check("call to self is 400", status == 400)

    # -- a full answered call -------------------------------------------
    status, text = req(alice, "POST", "/phone/api/call",
                       {"to": BOB, "offer": OFFER}, raw_json=True)
    body = json.loads(text)
    check("alice calls bob: ok + call_id",
          status == 200 and body.get("ok") and body.get("call_id"))
    call_id = body["call_id"]

    msgs = poll_msgs(bob)
    offer_msg = find_msg(msgs, "offer", call_id)
    check("bob's poll delivers the offer with caller identity",
          offer_msg is not None
          and offer_msg["from"]["email"] == ALICE
          and offer_msg["sdp"] == OFFER)

    status, _ = req(carol, "POST", "/phone/api/signal",
                    {"call_id": call_id, "kind": "hangup"},
                    raw_json=True)
    check("non-party signal is 403", status == 403)
    status, _ = req(alice, "POST", "/phone/api/signal",
                    {"call_id": "no-such-call", "kind": "hangup"},
                    raw_json=True)
    check("signal on unknown call is 404", status == 404)

    status, _ = req(bob, "POST", "/phone/api/signal",
                    {"call_id": call_id, "kind": "answer",
                     "payload": ANSWER}, raw_json=True)
    check("bob answers", status == 200)
    msgs = poll_msgs(alice)
    check("alice's poll delivers the answer",
          find_msg(msgs, "answer", call_id) is not None)

    status, _ = req(alice, "POST", "/phone/api/signal",
                    {"call_id": call_id, "kind": "ice", "payload": ICE},
                    raw_json=True)
    check("alice sends ICE", status == 200)
    msgs = poll_msgs(bob)
    ice_msg = find_msg(msgs, "ice", call_id)
    check("bob's poll delivers alice's ICE",
          ice_msg is not None and ice_msg["candidate"] == ICE)
    status, _ = req(bob, "POST", "/phone/api/signal",
                    {"call_id": call_id, "kind": "ice", "payload": ICE},
                    raw_json=True)
    msgs = poll_msgs(alice)
    check("alice's poll delivers bob's ICE",
          find_msg(msgs, "ice", call_id) is not None)

    status, text = req(alice, "GET", "/phone/api/recent")
    row = [r for r in json.loads(text)["calls"]
           if r["call_id"] == call_id][0]
    check("obligation row shows the call in progress + connected_at",
          row["outcome"] == "in progress"
          and row["connected_at"] is not None)

    status, _ = req(alice, "POST", "/phone/api/signal",
                    {"call_id": call_id, "kind": "hangup"},
                    raw_json=True)
    check("alice hangs up", status == 200)
    msgs = poll_msgs(bob)
    ended = find_msg(msgs, "ended", call_id)
    check("bob's poll delivers the end (answered)",
          ended is not None and ended["outcome"] == "answered")
    status, text = req(alice, "GET", "/phone/api/recent")
    row = [r for r in json.loads(text)["calls"]
           if r["call_id"] == call_id][0]
    check("obligation row finished: answered, ended, duration set",
          row["outcome"] == "answered" and row["ended_at"] is not None
          and row["duration_seconds"] is not None
          and row["duration_seconds"] >= 0)
    check("answered row snapshots caller and callee numbers",
          row["from_phone"] == "+15039391031"
          and row["to_phone"] == "5035550100")

    # -- declined call ----------------------------------------------------
    req(bob, "GET", "/phone/api/directory")  # refresh bob's presence
    status, text = req(alice, "POST", "/phone/api/call",
                       {"to": BOB, "offer": OFFER}, raw_json=True)
    call2 = json.loads(text)["call_id"]
    poll_msgs(bob)  # drain the offer
    status, _ = req(bob, "POST", "/phone/api/signal",
                    {"call_id": call2, "kind": "decline"},
                    raw_json=True)
    check("bob declines", status == 200)
    msgs = poll_msgs(alice)
    ended = find_msg(msgs, "ended", call2)
    check("alice's poll delivers the decline",
          ended is not None and ended["outcome"] == "declined")
    status, text = req(bob, "GET", "/phone/api/recent")
    row = [r for r in json.loads(text)["calls"]
           if r["call_id"] == call2][0]
    check("obligation row: declined, no duration",
          row["outcome"] == "declined"
          and row["duration_seconds"] is None)

    # -- cancelled call ---------------------------------------------------
    req(bob, "GET", "/phone/api/directory")
    status, text = req(alice, "POST", "/phone/api/call",
                       {"to": BOB, "offer": OFFER}, raw_json=True)
    call3 = json.loads(text)["call_id"]
    poll_msgs(bob)
    status, _ = req(alice, "POST", "/phone/api/signal",
                    {"call_id": call3, "kind": "hangup"},
                    raw_json=True)
    check("alice cancels while ringing", status == 200)
    status, text = req(alice, "GET", "/phone/api/recent")
    row = [r for r in json.loads(text)["calls"]
           if r["call_id"] == call3][0]
    check("obligation row: cancelled",
          row["outcome"] == "cancelled")

    # -- owner-only full log ----------------------------------------------
    status, _ = req(alice, "GET", "/phone/api/log")
    check("non-owner GET /phone/api/log is 403", status == 403)
    status, text = req(owner, "GET", "/phone/api/log")
    rows = json.loads(text)["calls"]
    outcomes = sorted(r["outcome"] for r in rows)
    check("owner log lists every call with outcomes",
          status == 200 and len(rows) == 4
          and outcomes == ["answered", "cancelled", "declined",
                           "missed"])
    answered = [r for r in rows if r["outcome"] == "answered"][0]
    check("owner log rows carry the phone snapshots",
          answered["from_phone"] == "+15039391031"
          and answered["to_phone"] == "5035550100")

    # -- apps hub -----------------------------------------------------------
    status, text = req(anon, "GET", "/apps")
    check("apps hub serves the Website Phone tile",
          status == 200 and "Website Phone" in text
          and "/members/phone" in text)
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "apps.html"), encoding="utf-8") as fh:
        tiles = fh.read().count('class="app" href')
    check("apps.html tile count is 78", tiles == 78)
    check("apps hub serves the Spirit Confirmed tile",
          "Spirit Confirmed" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/spirit-confirmed" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the AppSync tile",
          "AppSync" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/appsync" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Python Guards tile",
          "Python Guards" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/guards" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Payments tile",
          "Payments" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/payments" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Fraud Tracker tile",
          "Fraud Tracker" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/fraud" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Melissa Morgan Protection tile",
          "Melissa Morgan Protection" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/melissa" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Protocols — DocHub tile",
          "Protocols — DocHub" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/dochub" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Funds tile",
          "Funds" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/funds" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the AWS Feed tile",
          "AWS Feed" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/aws-feed" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Military Records tile",
          "Military Records" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/military-records" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Screenshots tile",
          "Screenshots" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/screenshots" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Accounts Center tile",
          "Accounts Center" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/accounts-center" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Secure Vault tile",
          "Secure Vault" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/vault" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Attack Watch tile",
          "Attack Watch" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/attack-watch" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the 1ZilTB Phone & Air iOS tile",
          "1ZilTB Phone &amp; Air iOS" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/ziltb-phone" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Apple Air Ecosystem tile",
          "Apple Air Ecosystem" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/air-ecosystem" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Flex Legal Record tile",
          "Flex Legal Record" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/flex-legal-record" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())
    check("apps hub serves the Apple TV tile",
          "Apple TV — Cave" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read()
          and "/members/appletv" in open(
              os.path.join(here, "apps.html"), encoding="utf-8").read())

    # -- AppSync record page (2026-12-07 install) ----------------------
    status, text = req(alice, "GET", "/appsync")
    check("signed-in GET /appsync is 200 with the API record",
          status == 200 and "911transedu-sync" in text
          and "hag36zacpnhull6iuxne757xae" in text
          and "appsync-api.us-west-2.amazonaws.com" in text
          and "December 8, 2027" in text)
    try:
        noredir.open(BASE + "/appsync", timeout=10)
        anon_appsync = (None, "")
    except urllib.error.HTTPError as e:
        anon_appsync = (e.code, e.headers.get("Location", ""))
    check("anon GET /appsync redirects to sign-in",
          anon_appsync[0] == 303 and anon_appsync[1].endswith("/members/"))

    # -- Python Guards record page (2026-12-08 install) ------------
    status, text = req(alice, "GET", "/guards")
    check("signed-in GET /guards is 200 with the guard record",
          status == 200 and "Python Guards" in text
          and "152 memory files locked" in text
          and "memory_lock.py" in text
          and "b12c0ee4a9c37df46dbf7e0fc1c33f7e" in text
          and "live-guards" in text)
    try:
        noredir.open(BASE + "/guards", timeout=10)
        anon_guards = (None, "")
    except urllib.error.HTTPError as e:
        anon_guards = (e.code, e.headers.get("Location", ""))
    check("anon GET /guards redirects to sign-in",
          anon_guards[0] == 303 and anon_guards[1].endswith("/members/"))

    # -- Fraud Tracker page (2026-12-11 install) -----------------
    status, text = req(alice, "GET", "/fraud")
    check("signed-in GET /fraud is 200 with the tracker log",
          status == 200 and "Fraud Tracker" in text
          and "Jasper Sprecher" in text
          and "81936576073" in text
          and "002893763" in text
          and "Mark for immediate fraud" in text)
    try:
        noredir.open(BASE + "/fraud", timeout=10)
        anon_fraud = (None, "")
    except urllib.error.HTTPError as e:
        anon_fraud = (e.code, e.headers.get("Location", ""))
    check("anon GET /fraud redirects to sign-in",
          anon_fraud[0] == 303 and anon_fraud[1].endswith("/members/"))

    # -- Melissa Morgan Protection page (2026-12-11 install) -----
    status, text = req(alice, "GET", "/melissa")
    check("signed-in GET /melissa is 200 with the protection record",
          status == 200 and "Melissa Morgan Protection" in text
          and "She needs protection" in text
          and "Multnomah County Courthouse" in text
          and "Clackamas County Courthouse" in text
          and "Corporal Morgan" in text
          and "United States Air Force" in text)
    try:
        noredir.open(BASE + "/melissa", timeout=10)
        anon_melissa = (None, "")
    except urllib.error.HTTPError as e:
        anon_melissa = (e.code, e.headers.get("Location", ""))
    check("anon GET /melissa redirects to sign-in",
          anon_melissa[0] == 303 and anon_melissa[1].endswith("/members/"))

    # -- Protocols — DocHub page (2026-12-11 install) ------------
    status, text = req(alice, "GET", "/dochub")
    check("signed-in GET /dochub is 200 with the protocols wrapper",
          status == 200 and "Protocols — DocHub" in text
          and "Metro Regional EMS Consortium" in text
          and "dochub.clackamas.us" in text
          and "Acute Coronary Syndrome" in text
          and "Ritu Sahni" in text
          and "January 6 2020" in text)
    try:
        noredir.open(BASE + "/dochub", timeout=10)
        anon_dochub = (None, "")
    except urllib.error.HTTPError as e:
        anon_dochub = (e.code, e.headers.get("Location", ""))
    check("anon GET /dochub redirects to sign-in",
          anon_dochub[0] == 303 and anon_dochub[1].endswith("/members/"))

    # -- Funds page (2026-12-11 install) --------------------------
    status, text = req(alice, "GET", "/funds")
    check("signed-in GET /funds is 200 with the funds wrapper",
          status == 200 and "Funds" in text
          and "Deposits by agency" in text
          and "No agency deposits are on record yet" in text
          and "$6,000 per year" in text
          and "January 6, 2020" in text
          and "/members/payments" in text
          and "https://911transedu.net/buy/emspr" in text)
    try:
        noredir.open(BASE + "/funds", timeout=10)
        anon_funds = (None, "")
    except urllib.error.HTTPError as e:
        anon_funds = (e.code, e.headers.get("Location", ""))
    check("anon GET /funds redirects to sign-in",
          anon_funds[0] == 303 and anon_funds[1].endswith("/members/"))

    # -- AWS Feed page (2026-12-11 install) -----------------------
    status, text = req(alice, "GET", "/aws-feed")
    check("signed-in GET /aws-feed is 200 with the AWS feed wrapper",
          status == 200 and "AWS Feed" in text
          and "Projected monthly cost increase" in text
          and "Earliest supported Start is 2026-12-11" in text
          and "SSM agent polling spike" in text
          and "i-04abda08044c43247" in text
          and "3.3.5828.0" in text
          and "CloudWatch: 0 in alarm, 0 insufficient data" in text
          and "AWS Health: 0 open issues" in text
          and "2 other notifications" in text
          and "Home screen, Oregon, December 11, 2026, 1240 PST" in text
          and "9 on top" in text
          and "9 on bottom" in text
          and "Cost forecast — color chart" in text
          and "AWS-FEED-DATA:BEGIN" in text
          and "AWS-FEED-DATA:END" in text
          and 'id="aws-feed-data"' in text)
    # Forecast figures are asserted data-driven, never hardcoded
    # (Dec 12, 2026 fix): the daily aws-feed-refresh rewrites the
    # numbers inside the AWS-FEED-DATA block, so literal dollar
    # amounts in this test went stale at every refresh — the Dec 11
    # CloudShell total "$1,030.10" broke the check above on Dec 12
    # when the refresh wrote $1,027.72. Instead, parse the page's
    # own aws-feed-data JSON (the same block the refresh writes)
    # and assert the page renders exactly the values it carries.
    _feed_match = re.search(
        r'id="aws-feed-data">\s*(\{.*?\})\s*</script>', text, re.S)
    try:
        _feed = json.loads(_feed_match.group(1)) if _feed_match else {}
    except ValueError:
        _feed = {}

    def _usd(v):
        return f"${v:,.2f}"

    # CloudShell month keys roll with the run window (e.g. december/
    # january in Dec 2026, january/february from Jan 1 2027), so take
    # every numeric cloudshell_forecast value rather than named months.
    _cloudshell_values = [
        v for v in _feed.get("cloudshell_forecast", {}).values()
        if isinstance(v, (int, float))
    ]
    _feed_values = [
        _feed.get("app_forecast", {}).get("december"),
        _feed.get("app_forecast", {}).get("january"),
        *_cloudshell_values,
        _feed.get("home", {}).get("billing_and_cost", {})
             .get("month_to_date_costs"),
    ]
    check("aws-feed renders the figures from its own data block",
          all(v is not None for v in _feed_values)
          and all(_usd(v) in text for v in _feed_values))
    try:
        noredir.open(BASE + "/aws-feed", timeout=10)
        anon_awsfeed = (None, "")
    except urllib.error.HTTPError as e:
        anon_awsfeed = (e.code, e.headers.get("Location", ""))
    check("anon GET /aws-feed redirects to sign-in",
          anon_awsfeed[0] == 303 and anon_awsfeed[1].endswith("/members/"))

    # -- Military Records page (2026-12-11 install) ---------------
    status, text = req(alice, "GET", "/military-records")
    check("signed-in GET /military-records is 200 with the aligned records",
          status == 200 and "Military Records" in text
          and "U.S. Navy" in text
          and "October 17, 2001" in text
          and "October 31, 2002" in text
          and "Honorable" in text
          and "RTC Great Lakes" in text
          and "UA439AA" in text
          and "Padilla, Eden" in text
          and "DNA REFERENCE SPECIMEN OBTAINED" in text
          and "Result ZERO" in text
          and "COMNAVMEDCOM" in text
          and "$552.47" in text
          and "Not service-connected" in text
          and "legal-sends/2026-12-11/" in text)
    try:
        noredir.open(BASE + "/military-records", timeout=10)
        anon_milrec = (None, "")
    except urllib.error.HTTPError as e:
        anon_milrec = (e.code, e.headers.get("Location", ""))
    check("anon GET /military-records redirects to sign-in",
          anon_milrec[0] == 303 and anon_milrec[1].endswith("/members/"))
    check("military records page shows the proof photo labels",
          "Immunization record — page 1 (proof)" in text
          and "Immunization record — page 2 (proof)" in text
          and "/members/military-records/sf601-page1.jpg" in text
          and "/members/military-records/sf601-page2.jpg" in text)
    for _pg in ("sf601-page1.jpg", "sf601-page2.jpg"):
        try:
            with alice.open(BASE + "/military-records/" + _pg,
                            timeout=10) as resp:
                _img = (resp.status,
                        resp.headers.get("Content-Type", ""),
                        resp.read(3))
        except urllib.error.HTTPError as e:
            _img = (e.code, "", b"")
        check("signed-in GET /military-records/%s serves the JPEG" % _pg,
              _img[0] == 200 and _img[1].startswith("image/jpeg")
              and _img[2] == b"\xff\xd8\xff")
        try:
            noredir.open(BASE + "/military-records/" + _pg, timeout=10)
            _anon_img = (None, "")
        except urllib.error.HTTPError as e:
            _anon_img = (e.code, e.headers.get("Location", ""))
        check("anon GET /military-records/%s redirects to sign-in" % _pg,
              _anon_img[0] == 303 and _anon_img[1].endswith("/members/"))

    # -- Screenshots gallery page (2026-12-12 install) -----------
    status, text = req(alice, "GET", "/screenshots")
    check("signed-in GET /screenshots is 200 with the gallery",
          status == 200 and "Screenshots" in text
          and "859 files" in text
          and "/members/screenshots/thumb/" in text
          and "/members/screenshots/item/" in text)
    try:
        noredir.open(BASE + "/screenshots", timeout=10)
        anon_shots = (None, "")
    except urllib.error.HTTPError as e:
        anon_shots = (e.code, e.headers.get("Location", ""))
    check("anon GET /screenshots redirects to sign-in",
          anon_shots[0] == 303 and anon_shots[1].endswith("/members/"))
    _thumb_m = re.search(r"/members/screenshots/thumb/(\d{4})\.jpg", text)
    _item_m = re.search(r"/members/screenshots/item/(\d{4})", text)
    check("gallery grid links a thumbnail and an item page",
          _thumb_m is not None and _item_m is not None)
    if _thumb_m:
        _thumb = "/screenshots/thumb/%s.jpg" % _thumb_m.group(1)
        try:
            with alice.open(BASE + _thumb, timeout=10) as resp:
                _timg = (resp.status,
                         resp.headers.get("Content-Type", ""),
                         resp.read(3))
        except urllib.error.HTTPError as e:
            _timg = (e.code, "", b"")
        check("signed-in GET %s serves the JPEG thumbnail" % _thumb,
              _timg[0] == 200 and _timg[1].startswith("image/jpeg")
              and _timg[2] == b"\xff\xd8\xff")
        try:
            noredir.open(BASE + _thumb, timeout=10)
            _anon_thumb = (None, "")
        except urllib.error.HTTPError as e:
            _anon_thumb = (e.code, e.headers.get("Location", ""))
        check("anon GET %s redirects to sign-in" % _thumb,
              _anon_thumb[0] == 303
              and _anon_thumb[1].endswith("/members/"))
    if _item_m:
        _item = "/screenshots/item/%s" % _item_m.group(1)
        status, text = req(alice, "GET", _item)
        check("signed-in GET %s is 200 with the larger view" % _item,
              status == 200 and "/members/screenshots/view/" in text
              and "Gallery" in text)
        try:
            noredir.open(BASE + _item, timeout=10)
            _anon_item = (None, "")
        except urllib.error.HTTPError as e:
            _anon_item = (e.code, e.headers.get("Location", ""))
        check("anon GET %s redirects to sign-in" % _item,
              _anon_item[0] == 303
              and _anon_item[1].endswith("/members/"))

    # -- Accounts Center page (2026-12-11 install) --------------
    status, text = req(alice, "GET", "/accounts-center")
    check("signed-in GET /accounts-center is 200 with the accounts wrapper",
          status == 200 and "Accounts Center" in text
          and "Profiles in this Accounts Center" in text
          and "https://www.facebook.com/taylor.sprecher" in text
          and "https://www.instagram.com/taylor.sprecher" in text
          and "https://www.threads.net/@taylor.sprecher" in text
          and "+1 (503) 939-1031" in text
          and "Muse — Jasmine" in text
          and "Pages you manage" in text
          and "Transgender Patient Awareness LLC" in text
          and "Facebook connection permissions" in text
          and "set to Allow, so nothing has to ask" in text
          and "1322 PST" in text)
    try:
        noredir.open(BASE + "/accounts-center", timeout=10)
        anon_acctcenter = (None, "")
    except urllib.error.HTTPError as e:
        anon_acctcenter = (e.code, e.headers.get("Location", ""))
    check("anon GET /accounts-center redirects to sign-in",
          anon_acctcenter[0] == 303 and anon_acctcenter[1].endswith("/members/"))

    # -- Secure Vault page (2026-12-11 install) --------------
    status, text = req(alice, "GET", "/vault")
    check("signed-in GET /vault is 200 with the vault manifest wrapper",
          status == 200 and "Secure Vault" in text
          and "Passwords stay in the vault" in text
          and "never shown on this page, never printed, and never scripted" in text
          and "Needs attention" in text
          and "facebook.com" in text
          and "taylorsprecher@gmail.com" in text
          and "Facebook rejected this login in the browser" in text
          and "instagram.com" in text
          and "taylor.sprecher" in text
          and "Saved logins on record" in text
          and "911transedu.net — t***om" in text
          and "authorize.net — t***r1" in text
          and "p3tips.com — 8***14" in text
          and "wisefax.com — t***er@g***.com" in text)
    try:
        noredir.open(BASE + "/vault", timeout=10)
        anon_vault = (None, "")
    except urllib.error.HTTPError as e:
        anon_vault = (e.code, e.headers.get("Location", ""))
    check("anon GET /vault redirects to sign-in",
          anon_vault[0] == 303 and anon_vault[1].endswith("/members/"))

    # -- Attack Watch page (2026-12-12 install) --------------
    status, text = req(alice, "GET", "/attack-watch")
    check("signed-in GET /attack-watch is 200 with the detection wrapper",
          status == 200 and "Attack Watch" in text
          and "How detection works" in text
          and "fleet log method" in text
          and "probe requests" in text
          and "NemesIIS" in text
          and "BoaForm" in text
          and "69 DROP rules" in text
          and "Account-defense watch" in text
          and "Fleet guard" in text
          and "ATTACK-WATCH-DATA:BEGIN" in text
          and "ATTACK-WATCH-DATA:END" in text
          and 'id="attack-watch-data"' in text
          and "/members/attack-watch/fleet-graph.png" in text
          and "/members/attack-watch/social-graph.png" in text)
    # Fleet figures are asserted data-driven, never hardcoded
    # (Dec 12, 2026 automation): the daily fleet-attacks-graph
    # rebuild refreshes the numbers inside the ATTACK-WATCH-DATA
    # block, so literal totals in this test would go stale at
    # every refresh. Instead, parse the page's own
    # attack-watch-data JSON (the same block the refresh writes)
    # and assert the page renders exactly the values it carries.
    _aw_match = re.search(
        r'id="attack-watch-data">\s*(\{.*?\})\s*</script>', text, re.S)
    try:
        _aw = json.loads(_aw_match.group(1)) if _aw_match else {}
    except ValueError:
        _aw = {}
    _aw_items = _aw.get("new_activity") or []
    check("attack-watch renders the figures from its own data block",
          bool(_aw)
          and _aw.get("requests") is not None
          and f"{_aw['requests']:,}" in text
          and _aw.get("ips") is not None
          and f"{_aw['ips']:,}" in text
          and _aw.get("pct_404") is not None
          and f"{_aw['pct_404']:.1f}%" in text
          and bool(_aw.get("probes_succeeded"))
          and _aw["probes_succeeded"] in text
          and bool(_aw.get("date_label"))
          and _aw["date_label"] in text
          and bool(_aw.get("caption"))
          and _aw["caption"] in text
          and len(_aw_items) > 0
          and all(item in text for item in _aw_items))
    try:
        noredir.open(BASE + "/attack-watch", timeout=10)
        anon_attackwatch = (None, "")
    except urllib.error.HTTPError as e:
        anon_attackwatch = (e.code, e.headers.get("Location", ""))
    check("anon GET /attack-watch redirects to sign-in",
          anon_attackwatch[0] == 303
          and anon_attackwatch[1].endswith("/members/"))
    for _g in ("fleet-graph.png", "social-graph.png"):
        try:
            with alice.open(BASE + "/attack-watch/" + _g,
                            timeout=10) as resp:
                _img = (resp.status,
                        resp.headers.get("Content-Type", ""),
                        resp.read(4))
        except urllib.error.HTTPError as e:
            _img = (e.code, "", b"")
        check("signed-in GET /attack-watch/%s serves the PNG" % _g,
              _img[0] == 200 and _img[1].startswith("image/png")
              and _img[2] == b"\x89PNG")
        try:
            noredir.open(BASE + "/attack-watch/" + _g, timeout=10)
            _anon_img = (None, "")
        except urllib.error.HTTPError as e:
            _anon_img = (e.code, e.headers.get("Location", ""))
        check("anon GET /attack-watch/%s redirects to sign-in" % _g,
              _anon_img[0] == 303 and _anon_img[1].endswith("/members/"))

    # -- 1ZilTB Phone & Air iOS page (2026-12-11 install) --------------
    status, text = req(alice, "GET", "/ziltb-phone")
    check("signed-in GET /ziltb-phone is 200 with the 1ZilTB Phone & Air iOS wrapper",
          status == 200 and "1ZilTB Phone &amp; Air iOS" in text
          and "The 1ZilTB Phone project" in text
          and "Grade 5 titanium" in text
          and "not a manufactured product" in text
          and "Air iOS — the Air platform with iOS" in text
          and "BlackBerry LAN" in text
          and "AirCore" in text
          and "members.911transedu.net/blackberry" in text
          and "Installed in full text — December 11, 2026" in text
          and "623 mirrored documents" in text)
    try:
        noredir.open(BASE + "/ziltb-phone", timeout=10)
        anon_ziltb = (None, "")
    except urllib.error.HTTPError as e:
        anon_ziltb = (e.code, e.headers.get("Location", ""))
    check("anon GET /ziltb-phone redirects to sign-in",
          anon_ziltb[0] == 303 and anon_ziltb[1].endswith("/members/"))

    # -- Apple Air Ecosystem microsite (2026-12-11 install) ------------
    status, text = req(alice, "GET", "/air-ecosystem")
    check("signed-in GET /air-ecosystem is 200 with the microsite index",
          status == 200 and "Apple Air Ecosystem" in text
          and "not manufactured products" in text
          and "/members/air-ecosystem/showcase" in text
          and "/members/air-ecosystem/watch" in text
          and "/members/air-ecosystem/tv-47" in text
          and "/members/air-ecosystem/tv" in text)
    check("signed-in GET /air-ecosystem carries the Manufacturing Spec section",
          status == 200 and "Manufacturing Spec" in text
          and "Air Ecosystem Manufacturing Spec" in text
          and "built December 11, 2026" in text
          and "14.2g" in text
          and "titanium" in text
          and "anodized aluminum mention is superseded" in text)
    check("signed-in GET /air-ecosystem carries the Gap Closure block",
          status == 200 and "Gap Closure addendum" in text
          and "14 gaps closed by standard" in text
          and "3 gaps closed by structure" in text
          and "2 gaps closed by Taylor" in text
          and "34 decisions still open" in text)
    try:
        noredir.open(BASE + "/air-ecosystem", timeout=10)
        anon_air = (None, "")
    except urllib.error.HTTPError as e:
        anon_air = (e.code, e.headers.get("Location", ""))
    check("anon GET /air-ecosystem redirects to sign-in",
          anon_air[0] == 303 and anon_air[1].endswith("/members/"))
    for slug, marker in (
            ("showcase", "Apple Air Ecosystem - Interactive Showcase"),
            ("watch", "Apple Air Watch - Interactive Prototype Showcase"),
            ("tv-47", "Apple Air TV 47"),
            ("tv", "Spatial Cinema")):
        status, text = req(alice, "GET", "/air-ecosystem/" + slug)
        check(f"signed-in GET /air-ecosystem/{slug} is 200 with the prototype",
              status == 200 and marker in text)
        try:
            noredir.open(BASE + "/air-ecosystem/" + slug, timeout=10)
            anon_sub = (None, "")
        except urllib.error.HTTPError as e:
            anon_sub = (e.code, e.headers.get("Location", ""))
        check(f"anon GET /air-ecosystem/{slug} redirects to sign-in",
              anon_sub[0] == 303 and anon_sub[1].endswith("/members/"))
    status, text = req(alice, "GET", "/air-ecosystem/nope")
    check("signed-in GET /air-ecosystem/nope is 404",
          status == 404)

    # -- Apple Air Ecosystem product pages (2026-12-11 install) -------
    status, text = req(alice, "GET", "/air-ecosystem")
    check("signed-in GET /air-ecosystem links both product pages",
          status == 200
          and "/members/air-ecosystem/air-watch" in text
          and "/members/air-ecosystem/air-computer" in text)
    status, text = req(alice, "GET", "/air-ecosystem/air-watch")
    check("signed-in GET /air-ecosystem/air-watch is 200 with the Watch specs",
          status == 200 and "Apple Air Watch" in text
          and "not a manufactured product" in text
          and "45mm" in text and "49mm Ultra" in text
          and "foam glass" in text
          and "Micro-Laser" in text and "10 million micro-lasers" in text
          and "A2 Spatial Neural Engine" in text
          and "Non-invasive Glucose Sensor" in text
          and "100m Water Resistant" in text
          and "14.2g" in text
          and "/members/air-ecosystem/watch" in text)
    try:
        noredir.open(BASE + "/air-ecosystem/air-watch", timeout=10)
        anon_airwatch = (None, "")
    except urllib.error.HTTPError as e:
        anon_airwatch = (e.code, e.headers.get("Location", ""))
    check("anon GET /air-ecosystem/air-watch redirects to sign-in",
          anon_airwatch[0] == 303 and anon_airwatch[1].endswith("/members/"))
    status, text = req(alice, "GET", "/air-ecosystem/air-computer")
    check("signed-in GET /air-ecosystem/air-computer is 200 with the Computer specs",
          status == 200 and "Apple Air Computer" in text
          and "not a manufactured product" in text
          and "Precision Machined Titanium Puck" in text
          and "M4 Max" in text
          and "128GB LPDDR5X" in text
          and "Passive Vapor Chamber" in text
          and "MagSafe Optical Bus" in text
          and "100 Gbps" in text
          and "/members/air-ecosystem/showcase" in text)
    try:
        noredir.open(BASE + "/air-ecosystem/air-computer", timeout=10)
        anon_aircomputer = (None, "")
    except urllib.error.HTTPError as e:
        anon_aircomputer = (e.code, e.headers.get("Location", ""))
    check("anon GET /air-ecosystem/air-computer redirects to sign-in",
          anon_aircomputer[0] == 303
          and anon_aircomputer[1].endswith("/members/"))

    # -- Apple Air Ecosystem Questions to Answer (2026-12-11) ---------
    status, text = req(alice, "GET", "/air-ecosystem")
    check("signed-in GET /air-ecosystem links the Questions page",
          status == 200
          and "/members/air-ecosystem/questions" in text)
    status, text = req(alice, "GET", "/air-ecosystem/questions")
    check("signed-in GET /air-ecosystem/questions is 200 with the 34 open decisions",
          status == 200 and "Questions to Answer" in text
          and "not manufactured products" in text
          and "E-1" in text and "E-10" in text
          and "W-1" in text and "W-9" in text
          and "T-1" in text and "T-11" in text
          and "V-1" in text and "V-3" in text
          and "X-1" in text
          and "14.2g" in text and "titanium" in text)
    try:
        noredir.open(BASE + "/air-ecosystem/questions", timeout=10)
        anon_airquestions = (None, "")
    except urllib.error.HTTPError as e:
        anon_airquestions = (e.code, e.headers.get("Location", ""))
    check("anon GET /air-ecosystem/questions redirects to sign-in",
          anon_airquestions[0] == 303
          and anon_airquestions[1].endswith("/members/"))

    # Fillable answers (2026-12-11, Taylor: "I can fill in my
    # options"): each question carries a field, one Save posts
    # the whole page, answers persist per account and are
    # private to it, an emptied field clears, anon is refused.
    status, text = req(alice, "GET", "/air-ecosystem/questions")
    check("signed-in GET /air-ecosystem/questions shows answer fields + Save",
          status == 200 and 'name="answer_E-1"' in text
          and 'name="answer_T-11"' in text
          and 'name="answer_X-1"' in text
          and "Save my answers" in text)
    status, text = req(alice, "POST", "/air-ecosystem/questions",
                       {"answer_E-1": "Meters and kilograms",
                        "answer_W-5": "Wi-Fi and Bluetooth only"})
    check("alice POST /air-ecosystem/questions saves + shows Saved",
          status == 200 and "Saved" in text
          and "Meters and kilograms" in text)
    status, text = req(alice, "GET", "/air-ecosystem/questions")
    check("alice's saved answers pre-fill on reload",
          status == 200 and "Meters and kilograms" in text
          and "Wi-Fi and Bluetooth only" in text)
    status, text = req(bob, "GET", "/air-ecosystem/questions")
    check("bob does NOT see alice's answers",
          status == 200 and "Meters and kilograms" not in text
          and "Wi-Fi and Bluetooth only" not in text)
    req(alice, "POST", "/air-ecosystem/questions",
        {"answer_E-1": "",
         "answer_W-5": "Wi-Fi and Bluetooth only"})
    status, text = req(alice, "GET", "/air-ecosystem/questions")
    check("an emptied answer is cleared on reload",
          status == 200 and "Meters and kilograms" not in text
          and "Wi-Fi and Bluetooth only" in text)
    try:
        noredir.open(urllib.request.Request(
            BASE + "/air-ecosystem/questions",
            data=urllib.parse.urlencode(
                {"answer_E-1": "x"}).encode(),
            method="POST"), timeout=10)
        anon_airq_post = (None, "")
    except urllib.error.HTTPError as e:
        anon_airq_post = (e.code, e.headers.get("Location", ""))
    check("anon POST /air-ecosystem/questions redirects to sign-in",
          anon_airq_post[0] == 303
          and anon_airq_post[1].endswith("/members/"))

    # Auto-approved seed (2026-12-11, Taylor: "Auto approve"):
    # the owner's fields start pre-filled with the 34 proposed
    # answers; other accounts stay empty; the seed runs once —
    # a later init never overwrites or restores an owner edit.
    # (The re-init at the top of this suite, after signup,
    # already fired the one-time seed for the owner account.)
    init_db()
    status, text = req(owner, "GET", "/air-ecosystem/questions")
    check("owner's questions are pre-filled by the seed (W-1 case-only)",
          status == 200 and "case-only" in text
          and "cast-glass stand" in text
          and "Stay optical/wireless-only" in text
          and "auto-approved on December 11, 2026" in text)
    status, text = req(carol, "GET", "/air-ecosystem/questions")
    check("carol's fields stay empty — the seed is owner-only",
          status == 200 and "case-only" not in text
          and "cast-glass stand" not in text
          and "auto-approved on December 11, 2026" not in text)
    edited = {"answer_" + q: a
              for q, a in AIR_APPROVED_ANSWERS.items()}
    edited["answer_W-1"] = "EDITED by owner: band included"
    status, text = req(owner, "POST", "/air-ecosystem/questions",
                       edited)
    check("owner edit + save still works after the seed",
          status == 200 and "Saved" in text
          and "EDITED by owner: band included" in text)
    init_db()
    status, text = req(owner, "GET", "/air-ecosystem/questions")
    check("seed is idempotent — re-init keeps the owner's edit",
          status == 200
          and "EDITED by owner: band included" in text
          and "case-only" not in text
          and "cast-glass stand" in text)

    # -- Apple TV wrapper (wired into the Stream Mic flow) --------------
    status, text = req(alice, "GET", "/appletv")
    check("signed-in GET /appletv is 200 with launcher + recording panel",
          status == 200 and "Cave — Apple TV" in text
          and "https://tv.apple.com" in text
          and "https://www.netflix.com" in text
          and "Akashic Record" in text
          and "https://hello-561655191769.us-west1.run.app" in text
          and "Start session" in text
          and "/members/stream/upload" in text)
    status, text = req(alice, "GET", "/appletv/")
    check("signed-in GET /appletv/ is 200 (trailing-slash form)",
          status == 200 and "Cave — Apple TV" in text
          and "/members/stream/upload" in text)
    flat = " ".join(text.split())
    check("appletv carries the 1ZilTB Phone & Air iOS section for 'Cave'",
          "1ZilTB Phone &amp; Air iOS" in flat
          and "not a manufactured product" in flat
          and "Air iOS — the Air platform with iOS" in flat
          and "hello-00016-rb6" in flat
          and "623 mirrored documents" in flat
          and "/members/ziltb-phone" in flat
          and "/blackberry" in flat)
    check("appletv carries the printer LAN-on-home-router mark (Dec 13, 1639 PST)",
          "Home printer — current state" in flat
          and "HP ENVY 4520" in flat
          and "LAN on home router" in flat
          and "1639 PST" in flat
          and "172.20.10.8" in flat
          and "OFF-LAN" in flat)
    check("appletv panel keeps the barriers and uses no read-token routes",
          "No automatic transcription" in text
          and "Phone calls are never recorded" in text
          and "/stream/sessions" not in text
          and "/stream/chunk" not in text)
    # The panel's session flow is the existing stream upload endpoint:
    # a chunk POSTed under an appletv- session lands via save_stream_chunk.
    chunk_req = urllib.request.Request(
        BASE + "/stream/upload?session=appletv-test1&seq=0&ext=webm",
        data=b"fixturechunk", method="POST")
    try:
        with urllib.request.urlopen(chunk_req, timeout=10) as resp:
            chunk_status, chunk_text = resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        chunk_status, chunk_text = e.code, e.read().decode()
    check("appletv session chunk lands through /stream/upload",
          chunk_status == 200 and chunk_text == "ok chunk-0000.webm"
          and os.path.isfile(os.path.join(
              _TMP, "stream", "appletv-test1", "chunk-0000.webm")))

    # -- Oregon City ARES page (Taylor's document, served as-is) ---------
    status, text = req(alice, "GET", "/ares")
    check("signed-in GET /ares is 200 with the ARES page as provided",
          status == 200 and "Oregon City ARES" in text
          and "Amateur Radio Emergency Service (OCARES)" in text
          and "Weekly Sunday Net" in text
          and "Active Roster" in text
          and "Taylor Sprecher" in text
          and "Repeater Coverage Map" in text
          and "Contact Us" in text)
    status, text = req(alice, "GET", "/ares/")
    check("signed-in GET /ares/ is 200 (trailing-slash form)",
          status == 200 and "Oregon City ARES" in text
          and "Weekly Sunday Net" in text
          and "Taylor Sprecher" in text)

    # -- Route A dialer, gate closed -------------------------------------
    # (No PHONE_PSTN_* env in this process, so the gate is closed —
    # the same state as the live deploy until Taylor configures it.)
    status, _ = req(anon, "POST", "/phone/api/dial",
                    {"to": "+15035550100"}, raw_json=True)
    check("anon POST /phone/api/dial is 401", status == 401)
    status, text = req(alice, "GET", "/phone")
    check("dialer renders not-configured while the gate is closed",
          status == 200 and "not switched on yet" in text
          and 'id="dialBtn" disabled' in text)
    status, text = req(alice, "POST", "/phone/api/dial",
                       {"to": "503-555-0100"}, raw_json=True)
    check("gate closed: dial refused 403 pstn_not_configured",
          status == 403
          and json.loads(text).get("error") == "pstn_not_configured")
    status, text = req(alice, "GET", "/phone/api/recent")
    pstn_rows = [r for r in json.loads(text)["calls"]
                 if r.get("rail") == "pstn"]
    check("blocked attempt is obligation-logged (rail pstn)",
          len(pstn_rows) == 1
          and pstn_rows[0]["outcome"] == "blocked"
          and pstn_rows[0]["dialed_number"] == "+15035550100"
          and pstn_rows[0]["from_phone"] == "+15039391031")
    status, text = req(alice, "POST", "/phone/api/dial",
                       {"to": "123"}, raw_json=True)
    check("gate closed: undialable number is 400 bad_number",
          status == 400
          and json.loads(text).get("error") == "bad_number")
    call_cols = {r["name"] for r in
                 _store_db.execute("PRAGMA table_info(phone_calls)")}
    check("migration: rail + dialed_number columns exist",
          "rail" in call_cols and "dialed_number" in call_cols)

    # -- Route A dialer, gate open over a fake transport ------------------
    # Dummy values exist only inside this test process; the fake
    # transport stands in for Bandwidth so no provider call is made.
    import base64 as _b64

    import app_pkg.config as _cfg
    import app_pkg.pstn as _pstn
    provider_calls = []

    def fake_transport(method, url, headers, body):
        provider_calls.append((method, url, headers, body))
        if url.endswith("/sessions"):
            return 201, {"id": "sess-fixture"}
        if url.endswith("/participants"):
            return 201, {"participant": {"id": "part-fixture"},
                         "token": "fixture-token"}
        if "/participants/" in url:
            return 200, {}
        return 404, {}

    _pstn._transport = fake_transport
    saved_gate = (
        _cfg.PHONE_PSTN_READY, _cfg.BANDWIDTH_ACCOUNT_ID,
        _cfg.BANDWIDTH_API_TOKEN, _cfg.BANDWIDTH_API_SECRET,
        _cfg.BANDWIDTH_APPLICATION_ID, _cfg.BANDWIDTH_CALLER_ID)
    _cfg.PHONE_PSTN_READY = True
    _cfg.BANDWIDTH_ACCOUNT_ID = "acct-fixture"
    _cfg.BANDWIDTH_API_TOKEN = "token-fixture"
    _cfg.BANDWIDTH_API_SECRET = "secret-fixture"
    _cfg.BANDWIDTH_APPLICATION_ID = "app-fixture"
    _cfg.BANDWIDTH_CALLER_ID = "+15035550199"
    try:
        status, text = req(alice, "GET", "/phone")
        check("gate open: dialer renders live, no secret rendered",
              status == 200 and 'id="dialStatus"' in text
              and "secret-fixture" not in text
              and "token-fixture" not in text)
        status, text = req(alice, "POST", "/phone/api/dial",
                           {"to": "(503) 555-0100"}, raw_json=True)
        body = json.loads(text)
        check("gate open: dial mints a session token",
              status == 200 and body.get("ok")
              and body.get("token") == "fixture-token"
              and body.get("session_id") == "sess-fixture"
              and body.get("dialed") == "+15035550100"
              and body.get("caller_id") == "+15035550199")
        urls = [u for _m, u, _h, _b in provider_calls]
        check("provider flow: session, participant, add-to-session",
              len(provider_calls) == 3
              and urls[0].endswith("/accounts/acct-fixture/sessions")
              and urls[1].endswith(
                  "/accounts/acct-fixture/participants")
              and urls[2].endswith(
                  "/sessions/sess-fixture/participants/part-fixture"))
        auth = provider_calls[0][2].get("Authorization", "")
        check("provider auth header is Basic token:secret",
              auth == "Basic " + _b64.b64encode(
                  b"token-fixture:secret-fixture").decode())
        status, text = req(alice, "GET", "/phone/api/recent")
        pstn_rows = [r for r in json.loads(text)["calls"]
                     if r.get("rail") == "pstn"]
        initiated = [r for r in pstn_rows
                     if r["outcome"] == "initiated"]
        check("simulated PSTN call is obligation-logged",
              len(initiated) == 1
              and initiated[0]["dialed_number"] == "+15035550100")
        status, text = req(owner, "GET", "/phone/api/log")
        pstn_rows = [r for r in json.loads(text)["calls"]
                     if r.get("rail") == "pstn"]
        check("owner log carries the pstn rows (blocked + initiated)",
              len(pstn_rows) == 2)
    finally:
        (_cfg.PHONE_PSTN_READY, _cfg.BANDWIDTH_ACCOUNT_ID,
         _cfg.BANDWIDTH_API_TOKEN, _cfg.BANDWIDTH_API_SECRET,
         _cfg.BANDWIDTH_APPLICATION_ID,
         _cfg.BANDWIDTH_CALLER_ID) = saved_gate
        _pstn._transport = None
    status, text = req(alice, "POST", "/phone/api/dial",
                       {"to": "+15035550100"}, raw_json=True)
    check("gate restored closed after the fake-transport tests",
          status == 403
          and json.loads(text).get("error") == "pstn_not_configured")

    failed = [n for n, ok in results if not ok]
    print(f"test_phone: {len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:", "; ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
