#!/usr/bin/env python3
"""Tests for the Auth0↔OAuth connection (app_pkg/oauth_mfa.py).

Taylor, 2027-01-01: "Those two have to connect" — Auth0 (the
email-code second factor on ALL sign-ins, unchanged) and OAuth
(the AWS SSO sign-in, app_pkg/sso.py) work as one connected
system. Stands the real app up on an ephemeral port against a
throwaway SQLite DB (the test_auth0.py pattern), with Auth0
configured, and proves:

  * the second-factor page ({BASE}/mfa?state=...) for a pending
    sign-in links BOTH ways: back into the Auth0 email-code flow
    for the same state, and across to the OAuth route carrying
    the same state — and looking at it consumes nothing;
  * the OAuth start route validates the pending state (unknown
    state rejected), 303s into the SSO flow, and stashes the
    pending member against the SSO RelayState;
  * an OAuth completion (verified SAML assertion, email match)
    mints the session for the pending member AND consumes the
    Auth0 pending/flow states — the email-code callback for the
    same sign-in is then dead;
  * an Auth0 completion consumes the OAuth linkage the same way
    (whichever completes first wins);
  * an independently started AWS SSO landing completes a
    pending Auth0 sign-in for the same member (states consumed,
    desk landing, connection event logged) instead of minting a
    separate session alongside it;
  * a verified assertion for a DIFFERENT email completes
    nothing: 403, no session, and the pending Auth0 sign-in
    stays open;
  * an OAuth completion attempted after the SSO flow state is
    gone fails closed and leaves the Auth0 pending sign-in open.

The SAML side reuses test_sso.py's signed fixtures (the
assertion's email is taylorsprecher@gmail.com); the Auth0 side
stubs auth0_mfa's network seams exactly like test_auth0.py, with
ID tokens minted here against a throwaway RSA key.
"""
import base64
import contextlib
import hashlib
import io
import json
import math
import os
import random
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

_TMP = tempfile.mkdtemp(prefix="oauth-connect-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")
os.environ["AUTH0_DOMAIN"] = "tenant-test.us.auth0.com"
os.environ["AUTH0_CLIENT_ID"] = "test-client-id"
os.environ["AUTH0_CLIENT_SECRET"] = "test-client-secret"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_sso  # noqa: E402  (signed SAML fixtures + IdP constants)
from app_pkg import auth0_mfa, config, sso  # noqa: E402
from app_pkg.auth import hash_password, member_for_token  # noqa: E402
from app_pkg.routes import Handler  # noqa: E402
from app_pkg.store import _db, _lock, init_db  # noqa: E402

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"
DOMAIN = "tenant-test.us.auth0.com"
ISSUER = f"https://{DOMAIN}/"
SSO_URL = test_sso.SSO_URL

OWNER_EMAIL = "taylorsprecher@gmail.com"  # the fixture assertion's email
OWNER_PASSWORD = "password123"
OTHER_EMAIL = "other@example.com"
OTHER_PASSWORD = "password456"


def _make_member(email, password):
    salt_hex, hash_hex = hash_password(password)
    with _lock, _db:
        cur = _db.execute(
            "INSERT INTO members (name, email, pw_salt, pw_hash, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("Member", email, salt_hex, hash_hex, int(time.time())),
        )
        return cur.lastrowid


OWNER_ID = _make_member(OWNER_EMAIL, OWNER_PASSWORD)
OTHER_ID = _make_member(OTHER_EMAIL, OTHER_PASSWORD)

# Seed the IdP metadata cache so sso.begin/finish never fetch.
sso._metadata_cache["doc"] = {
    "entity_id": test_sso.ENTITY_ID,
    "sso_url": test_sso.SSO_URL,
    "certs": [base64.b64decode(test_sso.CERT_DER_B64)],
}
sso._metadata_cache["at"] = int(time.time())


# ------------------------------------------------------------------
# Auth0 side: throwaway RSA key + JWT minting (test_auth0.py pattern)
# ------------------------------------------------------------------
def _is_probable_prime(n, rng, rounds=8):
    if n < 2:
        return False
    for small in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % small == 0:
            return n == small
    d = n - 1
    r = 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = rng.randrange(2, n - 1)
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _gen_prime(bits, rng):
    while True:
        candidate = rng.getrandbits(bits) | (1 << (bits - 1)) | 1
        if _is_probable_prime(candidate, rng):
            return candidate


def _gen_keypair(rng):
    while True:
        p = _gen_prime(512, rng)
        q = _gen_prime(512, rng)
        if p == q:
            continue
        n = p * q
        if n.bit_length() != 1024:
            continue
        e = 65537
        d = pow(e, -1, math.lcm(p - 1, q - 1))
        return n, e, d


_RNG = random.SystemRandom()
N, E, D = _gen_keypair(_RNG)
_SHA256_DIGESTINFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign(signing_input, n, d):
    k = (n.bit_length() + 7) // 8
    tail = _SHA256_DIGESTINFO + hashlib.sha256(signing_input).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(tail) - 3) + b"\x00" + tail
    sig = pow(int.from_bytes(em, "big"), d, n)
    return sig.to_bytes(k, "big")


def _mint(email):
    header = {"alg": "RS256", "typ": "JWT", "kid": "test-key-1"}
    claims = {
        "iss": ISSUER,
        "aud": config.AUTH0_CLIENT_ID,
        "sub": "email|test-user",
        "email": email,
        "iat": int(time.time()),
        "exp": int(time.time()) + 600,
    }
    signing_input = (
        _b64url(json.dumps(header).encode())
        + "."
        + _b64url(json.dumps(claims).encode())
    ).encode("ascii")
    return signing_input.decode("ascii") + "." + _b64url(_sign(signing_input, N, D))


JWKS = {
    "keys": [
        {
            "kty": "RSA",
            "kid": "test-key-1",
            "n": _b64url(N.to_bytes((N.bit_length() + 7) // 8, "big")),
            "e": _b64url(E.to_bytes((E.bit_length() + 7) // 8, "big")),
        }
    ]
}

TOKENS = {}
auth0_mfa._fetch_json = lambda url: JWKS  # noqa: E731
auth0_mfa._exchange_code = lambda code: {"id_token": TOKENS[code]}


# ------------------------------------------------------------------
# HTTP helpers (no redirect following — the 303s are the subject)
# ------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def fetch(path, data=None, cookie=None):
    url = path if path.startswith("http") else BASE + path
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method="POST" if data is not None else "GET")
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with _OPENER.open(req, timeout=10) as resp:
            return resp.status, resp.headers, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, err.headers, err.read().decode("utf-8", "replace")


def fetch_capturing_log(path, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = fetch(path, **kw)
    return result, buf.getvalue()


def session_cookie(headers):
    raw = headers.get("Set-Cookie", "") or ""
    for part in raw.split(";"):
        part = part.strip()
        if part.startswith("members_session=") and len(part) > len("members_session="):
            return part
    return None


def session_member(headers):
    cookie = session_cookie(headers)
    if cookie is None:
        return None
    return member_for_token(cookie.split("=", 1)[1])


def query_of(location):
    return urllib.parse.parse_qs(urllib.parse.urlparse(location).query)


def password_signin(email, password):
    """Password step; returns the Auth0 flow state from the 303."""
    status, headers, _ = fetch("/signin", data={"email": email, "password": password})
    assert status == 303, status
    location = headers.get("Location", "")
    assert location.startswith(f"https://{DOMAIN}/authorize?"), location
    assert session_cookie(headers) is None, "no session before a second factor"
    return query_of(location)["state"][0]


def oauth_start(state):
    """Follow the connection's OAuth cross-link; returns the
    SSO RelayState from the 303 into the Identity Center flow."""
    status, headers, _ = fetch(f"/oauth/start?state={state}")
    assert status == 303, status
    location = headers.get("Location", "")
    assert location.startswith(SSO_URL + "?SAMLRequest="), location[:100]
    return query_of(location)["RelayState"][0]


def post_assertion(relay_state):
    """POST the signed fixture assertion to the shared ACS,
    seeded so it answers the flow that produced relay_state."""
    sso._states[relay_state]["request_id"] = "_testreq123"
    return fetch(
        "/sso/acs",
        data={"SAMLResponse": test_sso.RESPONSE_OK_B64, "RelayState": relay_state},
    )


def db_value(sql, params):
    with _lock:
        row = _db.execute(sql, params).fetchone()
    return None if row is None else row[0]


def pending_row(state):
    return db_value(
        "SELECT member_id FROM auth0_pending WHERE state = ?", (state,))


def flow_row(state):
    return db_value(
        "SELECT email FROM auth0_flow_states WHERE state = ?", (state,))


def oauth_row(relay_state):
    return db_value(
        "SELECT member_id FROM oauth_states WHERE state = ?", (relay_state,))


results = []


def check(name, fn):
    try:
        fn()
    except Exception as exc:
        results.append((name, False, repr(exc)))
        print(f"FAIL {name}: {exc!r}")
    else:
        results.append((name, True, ""))
        print(f"ok   {name}")


# ------------------------------------------------------------------
# The connection behavior
# ------------------------------------------------------------------
def mfa_page_links_both_ways():
    state = password_signin(OWNER_EMAIL, OWNER_PASSWORD)
    status, _, body = fetch(f"/mfa?state={state}")
    assert status == 200, status
    assert f"https://{DOMAIN}/authorize?" in body, body
    assert f"state={state}" in body, body  # Auth0 link, same state
    assert f"/members/oauth/start?state={state}" in body, body
    # Looking at the page consumes nothing: both rows survive.
    assert pending_row(state) == OWNER_ID
    assert flow_row(state) == OWNER_EMAIL


def mfa_page_unknown_state():
    status, headers, _ = fetch("/mfa?state=no-such-state")
    assert status == 400, status
    assert session_cookie(headers) is None


def oauth_start_validates_and_stashes():
    state = password_signin(OWNER_EMAIL, OWNER_PASSWORD)
    relay = oauth_start(state)
    assert oauth_row(relay) == OWNER_ID
    # The pending Auth0 sign-in is untouched by starting OAuth.
    assert pending_row(state) == OWNER_ID


def oauth_start_unknown_state():
    status, headers, _ = fetch("/oauth/start?state=no-such-state")
    assert status == 400, status
    assert session_cookie(headers) is None


def oauth_completes_pending_signin():
    state = password_signin(OWNER_EMAIL, OWNER_PASSWORD)
    relay = oauth_start(state)
    status, headers, _ = post_assertion(relay)
    assert status == 303, status
    assert headers.get("Location", "").endswith("/members/desk")
    member = session_member(headers)
    assert member is not None and member["id"] == OWNER_ID, member
    # Whichever completes first wins: the Auth0 side is consumed.
    assert pending_row(state) is None
    assert flow_row(state) is None
    status, headers, _ = fetch(f"/auth0/callback?code=any&state={state}")
    assert status == 400, status
    assert session_cookie(headers) is None


def auth0_completion_consumes_oauth_linkage():
    state = password_signin(OWNER_EMAIL, OWNER_PASSWORD)
    relay = oauth_start(state)
    assert oauth_row(relay) == OWNER_ID
    TOKENS["connect-code"] = _mint(OWNER_EMAIL)
    status, headers, _ = fetch(
        f"/auth0/callback?code=connect-code&state={state}")
    assert status == 303, status
    member = session_member(headers)
    assert member is not None and member["id"] == OWNER_ID, member
    assert oauth_row(relay) is None, "OAuth linkage must be consumed"


def sso_landing_completes_pending():
    state = password_signin(OWNER_EMAIL, OWNER_PASSWORD)
    # An independently started AWS sign-in (the site's AWS button).
    status, headers, _ = fetch("/sso/login")
    assert status == 303, status
    relay = query_of(headers.get("Location", ""))["RelayState"][0]
    sso._states[relay]["request_id"] = "_testreq123"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        status, headers, _ = fetch(
            "/sso/acs",
            data={"SAMLResponse": test_sso.RESPONSE_OK_B64,
                  "RelayState": relay},
        )
    log = buf.getvalue()
    assert status == 303, status
    assert headers.get("Location", "").endswith("/members/desk")
    member = session_member(headers)
    assert member is not None and member["id"] == OWNER_ID, member
    assert "branch=pending_completed" in log, log
    assert pending_row(state) is None
    assert flow_row(state) is None


def oauth_completion_email_mismatch():
    state = password_signin(OTHER_EMAIL, OTHER_PASSWORD)
    relay = oauth_start(state)
    status, headers, _ = post_assertion(relay)  # assertion is OWNER's
    assert status == 403, status
    assert session_cookie(headers) is None
    # The failed OAuth attempt leaves the Auth0 sign-in open.
    assert pending_row(state) == OTHER_ID


def oauth_completion_dead_sso_state_fails_closed():
    state = password_signin(OWNER_EMAIL, OWNER_PASSWORD)
    relay = oauth_start(state)
    del sso._states[relay]  # the SSO flow state is gone (its TTL ran out)
    status, headers, _ = fetch(
        "/sso/acs",
        data={"SAMLResponse": test_sso.RESPONSE_OK_B64, "RelayState": relay},
    )
    assert status == 400, status
    assert session_cookie(headers) is None
    assert pending_row(state) == OWNER_ID


def main():
    check("mfa page links both connected ways, consumes nothing",
          mfa_page_links_both_ways)
    check("mfa page: unknown state rejected", mfa_page_unknown_state)
    check("oauth start validates + stashes the pending member",
          oauth_start_validates_and_stashes)
    check("oauth start: unknown state rejected", oauth_start_unknown_state)
    check("oauth completion mints + consumes the Auth0 side",
          oauth_completes_pending_signin)
    check("auth0 completion consumes the OAuth linkage",
          auth0_completion_consumes_oauth_linkage)
    check("sso landing completes a pending Auth0 sign-in",
          sso_landing_completes_pending)
    check("oauth completion: email mismatch rejected, pending stays",
          oauth_completion_email_mismatch)
    check("oauth completion: dead SSO state fails closed",
          oauth_completion_dead_sso_state_fails_closed)
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed} passed, {len(results) - passed} failed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
