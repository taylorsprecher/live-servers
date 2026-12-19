#!/usr/bin/env python3
"""Tests for Auth0 MFA on member sign-ins (app_pkg/auth0_mfa.py).

Taylor, 2026-12-18: "Use Auth0 as MFA for the website" — ALL
member sign-ins. Stands the real app up on an ephemeral port
against a throwaway SQLite DB (the test_storefront.py pattern),
with the Auth0 tenant values set in the environment before import,
and proves:

  * with the config switched OFF (any value empty), password
    sign-in behaves exactly as before — session cookie + desk —
    and the Auth0 callback route is a plain 404;
  * with it ON, a correct password sign-in creates NO session and
    303s to Auth0's /authorize with connection=email and the
    member's email as login_hint;
  * the callback with a properly signed Auth0 ID token for the
    same email (case-insensitive) creates the session and lands
    on the desk;
  * a verified token for a DIFFERENT email creates no session;
  * a token with a bad signature creates no session;
  * an expired/replayed flow state creates no session;
  * signup is gated the same way (no session before the callback).

The Auth0 network calls are stubbed at auth0_mfa's helper seams
(_exchange_code / _fetch_json): the token endpoint returns ID
tokens minted here with a throwaway RSA key, and the JWKS endpoint
serves that key — so the production RS256 verifier runs for real.
"""
import base64
import hashlib
import http.cookiejar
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

_TMP = tempfile.mkdtemp(prefix="auth0-test-")
os.environ["MEMBERS_DB_PATH"] = os.path.join(_TMP, "members.db")
os.environ["CONTENT_DIR"] = os.path.join(_TMP, "content")
os.environ["UPLOADS_DIR"] = os.path.join(_TMP, "uploads")
os.environ["AUTH0_DOMAIN"] = "tenant-test.us.auth0.com"
os.environ["AUTH0_CLIENT_ID"] = "test-client-id"
os.environ["AUTH0_CLIENT_SECRET"] = "test-client-secret"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app_pkg import auth0_mfa, config  # noqa: E402
from app_pkg.auth import hash_password, member_for_token  # noqa: E402
from app_pkg.routes import Handler  # noqa: E402
import app_pkg.routes as routes  # noqa: E402
from app_pkg.store import _db, _lock, init_db  # noqa: E402

init_db()
_SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
_PORT = _SERVER.server_address[1]
threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{_PORT}/members"
DOMAIN = "tenant-test.us.auth0.com"
ISSUER = f"https://{DOMAIN}/"

MEMBER_EMAIL = "buyer@example.com"
MEMBER_PASSWORD = "password123"


def _make_member(email=MEMBER_EMAIL, password=MEMBER_PASSWORD):
    salt_hex, hash_hex = hash_password(password)
    with _lock, _db:
        cur = _db.execute(
            "INSERT INTO members (name, email, pw_salt, pw_hash, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("Buyer", email, salt_hex, hash_hex, int(time.time())),
        )
        return cur.lastrowid


MEMBER_ID = _make_member()


# ------------------------------------------------------------------
# Throwaway RSA key + JWT minting (test-side mirror of the verifier)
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
N2, E2, D2 = _gen_keypair(_RNG)  # the "wrong" key for bad-signature tests

_SHA256_DIGESTINFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign(signing_input, n, d):
    k = (n.bit_length() + 7) // 8
    tail = _SHA256_DIGESTINFO + hashlib.sha256(signing_input).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(tail) - 3) + b"\x00" + tail
    sig = pow(int.from_bytes(em, "big"), d, n)
    return sig.to_bytes(k, "big")


def _mint(email, n=N, d=D, kid="test-key-1", exp_offset=600):
    header = {"alg": "RS256", "typ": "JWT", "kid": kid}
    claims = {
        "iss": ISSUER,
        "aud": config.AUTH0_CLIENT_ID,
        "sub": "email|test-user",
        "email": email,
        "iat": int(time.time()),
        "exp": int(time.time()) + exp_offset,
    }
    signing_input = (
        _b64url(json.dumps(header).encode())
        + "."
        + _b64url(json.dumps(claims).encode())
    ).encode("ascii")
    return signing_input.decode("ascii") + "." + _b64url(_sign(signing_input, n, d))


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

TOKENS = {}  # authorization code -> id_token the stub hands back


def _stub_fetch_json(url):
    assert url == f"https://{DOMAIN}/.well-known/jwks.json", url
    return JWKS


def _stub_exchange_code(code):
    return {"id_token": TOKENS[code], "token_type": "Bearer"}


auth0_mfa._fetch_json = _stub_fetch_json
auth0_mfa._exchange_code = _stub_exchange_code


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


def session_cookie(headers):
    raw = headers.get("Set-Cookie", "") or ""
    for part in raw.split(";"):
        part = part.strip()
        if part.startswith("members_session=") and len(part) > len("members_session="):
            return part
    return None


def signin():
    return fetch(
        "/signin", data={"email": MEMBER_EMAIL, "password": MEMBER_PASSWORD}
    )


def state_from(location):
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
    return qs["state"][0], qs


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


def set_enabled(on):
    config.AUTH0_DOMAIN = DOMAIN if on else ""
    config.AUTH0_CLIENT_ID = "test-client-id" if on else ""
    config.AUTH0_CLIENT_SECRET = "test-client-secret" if on else ""


# ------------------------------------------------------------------
# Disabled: sign-in unchanged, callback 404
# ------------------------------------------------------------------
def disabled_signin_unchanged():
    set_enabled(False)
    assert not config.auth0_enabled()
    status, headers, _ = signin()
    assert status == 303, status
    assert headers.get("Location", "").endswith("/members/desk"), headers.get("Location")
    cookie = session_cookie(headers)
    assert cookie, "disabled sign-in must create a session"
    token = cookie.split("=", 1)[1]
    assert member_for_token(token) is not None


def disabled_callback_404():
    set_enabled(False)
    status, headers, _ = fetch("/auth0/callback?code=x&state=y")
    assert status == 404, status
    assert session_cookie(headers) is None


# ------------------------------------------------------------------
# Enabled: the gate and the callback outcomes
# ------------------------------------------------------------------
def enabled_signin_redirects_without_session():
    set_enabled(True)
    assert config.auth0_enabled()
    status, headers, _ = signin()
    assert status == 303, status
    location = headers.get("Location", "")
    assert location.startswith(f"https://{DOMAIN}/authorize?"), location
    assert session_cookie(headers) is None, "no session before the callback"
    state, qs = state_from(location)
    assert qs["response_type"] == ["code"], qs
    assert qs["connection"] == ["email"], qs
    assert qs["login_hint"] == [MEMBER_EMAIL], qs
    assert qs["scope"] == ["openid email"], qs
    assert qs["redirect_uri"][0].endswith("/members/auth0/callback"), qs
    assert state in routes._auth0_pending, "pending member not stashed"


def _begin_flow():
    status, headers, _ = signin()
    assert status == 303, status
    return state_from(headers.get("Location", ""))[0]


def enabled_callback_happy_path():
    set_enabled(True)
    state = _begin_flow()
    # Auth0 returns the email in a different case — match is
    # case-insensitive against the pending member.
    TOKENS["good-code"] = _mint("Buyer@Example.COM")
    status, headers, _ = fetch(f"/auth0/callback?code=good-code&state={state}")
    assert status == 303, status
    assert headers.get("Location", "").endswith("/members/desk"), headers.get("Location")
    cookie = session_cookie(headers)
    assert cookie, "happy-path callback must create the session"
    member = member_for_token(cookie.split("=", 1)[1])
    assert member is not None and member["id"] == MEMBER_ID, member


def enabled_callback_replay_rejected():
    set_enabled(True)
    state = _begin_flow()
    TOKENS["replay-code"] = _mint(MEMBER_EMAIL)
    url = f"/auth0/callback?code=replay-code&state={state}"
    status, _, _ = fetch(url)
    assert status == 303, status
    status, headers, _ = fetch(url)
    assert status == 400, status
    assert session_cookie(headers) is None


def enabled_callback_wrong_email():
    set_enabled(True)
    state = _begin_flow()
    TOKENS["wrong-email-code"] = _mint("someone-else@example.com")
    status, headers, _ = fetch(
        f"/auth0/callback?code=wrong-email-code&state={state}"
    )
    assert status == 403, status
    assert session_cookie(headers) is None


def enabled_callback_bad_signature():
    set_enabled(True)
    state = _begin_flow()
    # Signed with the wrong private key; JWKS still serves key 1.
    TOKENS["bad-sig-code"] = _mint(MEMBER_EMAIL, n=N2, d=D2)
    status, headers, _ = fetch(f"/auth0/callback?code=bad-sig-code&state={state}")
    assert status == 400, status
    assert session_cookie(headers) is None


def enabled_callback_expired_state():
    set_enabled(True)
    state = _begin_flow()
    routes._auth0_pending[state]["at"] = int(time.time()) - 700
    auth0_mfa._states[state]["at"] = int(time.time()) - 700
    TOKENS["expired-state-code"] = _mint(MEMBER_EMAIL)
    status, headers, _ = fetch(
        f"/auth0/callback?code=expired-state-code&state={state}"
    )
    assert status == 400, status
    assert session_cookie(headers) is None


def enabled_signup_gated():
    set_enabled(True)
    status, headers, _ = fetch(
        "/signup",
        data={
            "name": "New Member",
            "email": "newbie@example.com",
            "password": "password456",
        },
    )
    assert status == 303, status
    location = headers.get("Location", "")
    assert location.startswith(f"https://{DOMAIN}/authorize?"), location
    assert session_cookie(headers) is None


def main():
    check("disabled: sign-in unchanged (session + desk)", disabled_signin_unchanged)
    check("disabled: callback route is 404", disabled_callback_404)
    check("enabled: sign-in 303s to Auth0, no session", enabled_signin_redirects_without_session)
    check("enabled: callback happy path creates the session", enabled_callback_happy_path)
    check("enabled: replayed state rejected", enabled_callback_replay_rejected)
    check("enabled: wrong email rejected, no session", enabled_callback_wrong_email)
    check("enabled: bad signature rejected, no session", enabled_callback_bad_signature)
    check("enabled: expired state rejected, no session", enabled_callback_expired_state)
    check("enabled: signup gated the same way", enabled_signup_gated)
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed} passed, {len(results) - passed} failed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
