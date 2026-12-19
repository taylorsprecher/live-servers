"""Auth0 MFA — OIDC authorization-code flow as the second factor
for member sign-ins.

Taylor, 2026-12-18: "Use Auth0 as MFA for the website" — scope:
ALL member sign-ins on the member site.

Design: the site's own password sign-in stays factor 1. After a
successful password sign-in (and only then), routes.py calls
begin() and 303s the browser to Auth0's /authorize with Auth0's
Passwordless Email connection (connection=email) and the member's
email as login_hint: Auth0 emails a code to the member's own
inbox, the member completes that step on Auth0's hosted page, and
Auth0 redirects back to {BASE}/auth0/callback with a code.
routes.py calls finish(), which exchanges the code at Auth0's
/oauth/token, verifies the ID token's RS256 signature against
Auth0's JWKS, checks issuer/audience/expiry, and returns the
verified email claim. routes.py creates the member session only
when that email matches the member who passed the password step.

Everything is stdlib — the member site ships no dependencies — so
the token exchange is urllib and the RS256 verification reuses
sso.py's hand-rolled PKCS#1 v1.5 / SHA-256 verifier (JWKS supplies
the RSA modulus/exponent directly as base64url, so no X.509
walking is needed here).

While any of AUTH0_DOMAIN / AUTH0_CLIENT_ID / AUTH0_CLIENT_SECRET
is unset, config.auth0_enabled() is False, routes.py never calls
into this module, and sign-in behaves exactly as before.
"""
import base64
import json
import secrets
import time
import urllib.parse
import urllib.request

from . import config
from .sso import _rsa_sha256_verify

_STATE_TTL = 600
_SKEW = 120
_states = {}
_jwks_cache = {"at": 0, "keys": None}
_JWKS_TTL = 3600


def _domain():
    domain = config.AUTH0_DOMAIN.strip()
    for prefix in ("https://", "http://"):
        if domain.startswith(prefix):
            domain = domain[len(prefix):]
    return domain.rstrip("/")


def _issuer():
    return "https://" + _domain() + "/"


# ------------------------------------------------------------------
# Network helpers (module-level so tests can stub them)
# ------------------------------------------------------------------
def _fetch_json(url):
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _exchange_code(code):
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "client_id": config.AUTH0_CLIENT_ID,
        "client_secret": config.AUTH0_CLIENT_SECRET,
        "code": code,
        "redirect_uri": config.AUTH0_CALLBACK_URL,
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://" + _domain() + "/oauth/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(request, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _jwks():
    now = int(time.time())
    if _jwks_cache["keys"] is not None and now - _jwks_cache["at"] < _JWKS_TTL:
        return _jwks_cache["keys"]
    doc = _fetch_json("https://" + _domain() + "/.well-known/jwks.json")
    keys = []
    for jwk in doc.get("keys", []):
        if jwk.get("kty") != "RSA":
            continue
        n = int.from_bytes(_b64url_decode(jwk["n"]), "big")
        e = int.from_bytes(_b64url_decode(jwk["e"]), "big")
        keys.append({"kid": jwk.get("kid", ""), "n": n, "e": e})
    if not keys:
        raise ValueError("JWKS carries no RSA keys")
    _jwks_cache["keys"] = keys
    _jwks_cache["at"] = now
    return keys


def _b64url_decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


# ------------------------------------------------------------------
# The flow
# ------------------------------------------------------------------
def begin(member_email):
    """Start a flow for member_email; returns (state, authorize_url).

    The state is random, single-use, and remembered server-side
    for 10 minutes, mirroring sso.py's state handling. The
    authorize URL pins Auth0's Passwordless Email connection and
    pre-fills the member's email as the login hint, so the second
    factor is a code Auth0 sends to that member's own inbox.
    """
    state = secrets.token_urlsafe(24)
    now = int(time.time())
    for old in [s for s, v in _states.items() if now - v["at"] > _STATE_TTL]:
        del _states[old]
    _states[state] = {"email": member_email, "at": now}
    params = {
        "response_type": "code",
        "client_id": config.AUTH0_CLIENT_ID,
        "redirect_uri": config.AUTH0_CALLBACK_URL,
        "scope": "openid email",
        "connection": "email",
        "login_hint": member_email,
        "state": state,
    }
    url = "https://" + _domain() + "/authorize?" + urllib.parse.urlencode(params)
    return state, url


def _verify_id_token(id_token):
    """Verify an Auth0 ID token; returns its claims. Raises ValueError."""
    parts = id_token.split(".")
    if len(parts) != 3:
        raise ValueError("malformed ID token")
    header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
    if header.get("alg") != "RS256":
        raise ValueError("unsupported ID token alg")
    claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    signature = int.from_bytes(_b64url_decode(parts[2]), "big")
    keys = _jwks()
    kid = header.get("kid", "")
    candidates = [k for k in keys if k["kid"] == kid] or keys
    signing_input = (parts[0] + "." + parts[1]).encode("ascii")
    for key in candidates:
        if _rsa_sha256_verify(signing_input, signature, key["n"], key["e"]):
            break
    else:
        raise ValueError("ID token signature did not verify")
    if claims.get("iss") != _issuer():
        raise ValueError("bad issuer")
    audience = claims.get("aud")
    if isinstance(audience, list):
        audience_ok = config.AUTH0_CLIENT_ID in audience
    else:
        audience_ok = audience == config.AUTH0_CLIENT_ID
    if not audience_ok:
        raise ValueError("bad audience")
    now = int(time.time())
    if int(claims.get("exp", 0)) <= now - _SKEW:
        raise ValueError("ID token expired")
    nbf = claims.get("nbf")
    if nbf is not None and int(nbf) > now + _SKEW:
        raise ValueError("ID token not yet valid")
    return claims


def finish(code, state):
    """Complete a flow; returns the verified email claim.

    Raises ValueError on any failure: unknown or expired state,
    a failed token exchange, a bad signature, wrong issuer or
    audience, an expired token, or a token with no email.
    """
    entry = _states.pop(state or "", None)
    if entry is None or int(time.time()) - entry["at"] > _STATE_TTL:
        raise ValueError("unknown or expired state")
    if not code:
        raise ValueError("no authorization code")
    token_response = _exchange_code(code)
    id_token = token_response.get("id_token")
    if not id_token:
        raise ValueError("token response carries no ID token")
    claims = _verify_id_token(id_token)
    email = (claims.get("email") or "").strip()
    if not email:
        raise ValueError("no email in ID token")
    return email
