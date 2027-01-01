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

Flow-state storage and lifetime (2026-12-18 fix): states live in
the site database (store.auth0_state_put/pop), NOT in process
memory, so an in-flight sign-in survives a container restart or
deploy. The TTL is 30 minutes — comfortably beyond Auth0's
15-minute email-code lifetime, because the state clock starts at
the password submit while the member still has to fetch and type
the code on a phone; at the old 10-minute TTL a slow-but-valid
return was rejected as an unknown/expired state. Every rejection
inside finish() is logged as one structured line via log_reject()
(branch + non-secret details only — never codes, tokens, the
client secret, or JWTs), because the original build logged
nothing and a systematically failing callback (a deployed client
secret Auth0 rejects at the token exchange: HTTP 401
access_denied) was indistinguishable from a user error.
"""
import base64
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config
from .sso import _rsa_sha256_verify
from .store import auth0_state_pop, auth0_state_put

_STATE_TTL = 1800
_SKEW = 120
_jwks_cache = {"at": 0, "keys": None}
_JWKS_TTL = 3600


class _Reject(Exception):
    """One callback rejection: a branch name, a human message for
    the ValueError the caller sees, and non-secret log fields."""

    def __init__(self, branch, message, **fields):
        super().__init__(message)
        self.branch = branch
        self.fields = fields


def log_reject(branch, **fields):
    """One structured diagnostic line per callback rejection.

    Fields carry only non-secret details (Auth0's own error
    strings, which check failed, ages in seconds). Callers must
    never pass codes, tokens, secrets, or JWT material here.
    """
    parts = [f"auth0 reject branch={branch}"]
    for key in sorted(fields):
        value = str(fields[key]).replace('"', "'").replace("\n", " ")
        parts.append(f'{key}="{value}"')
    print(" ".join(parts), flush=True)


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
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        # Auth0 answers a failed exchange with a JSON error body
        # (invalid_grant for a dead code; access_denied/401 when
        # the client authentication itself is rejected). Surface
        # its error fields — they are the diagnosis, and they
        # carry no secrets.
        error, description = "", ""
        try:
            doc = json.loads(err.read().decode("utf-8", "replace"))
            error = str(doc.get("error", ""))
            description = str(doc.get("error_description", ""))
        except Exception:
            pass
        raise _Reject(
            "token_exchange",
            f"token exchange failed: {error} {description}".strip(),
            http=err.code, error=error, error_description=description,
        ) from None
    except urllib.error.URLError as err:
        raise _Reject(
            "token_exchange_unreachable",
            f"token endpoint unreachable: {err.reason}",
            detail=str(err.reason),
        ) from None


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
def authorize_url(state, member_email):
    """The Auth0 /authorize URL for an existing flow state.

    Split out of begin() (2027-01-01) so the second-factor page
    (routes.py's /mfa page, part of the Auth0↔OAuth connection)
    can link a member back into the email-code flow for the
    state their password sign-in already created. begin()'s URL
    is byte-for-byte what it has always been.
    """
    params = {
        "response_type": "code",
        "client_id": config.AUTH0_CLIENT_ID,
        "redirect_uri": config.AUTH0_CALLBACK_URL,
        "scope": "openid email",
        "connection": "email",
        "login_hint": member_email,
        "state": state,
    }
    return "https://" + _domain() + "/authorize?" + urllib.parse.urlencode(params)


def begin(member_email):
    """Start a flow for member_email; returns (state, authorize_url).

    The state is random, single-use, and stored server-side in
    the site database for 30 minutes (see the module docstring
    for why it outlives Auth0's 15-minute code window and why it
    is not kept in process memory). The authorize URL pins
    Auth0's Passwordless Email connection and pre-fills the
    member's email as the login hint, so the second factor is a
    code Auth0 sends to that member's own inbox.
    """
    state = secrets.token_urlsafe(24)
    now = int(time.time())
    auth0_state_put(state, member_email, now, now - _STATE_TTL)
    return state, authorize_url(state, member_email)


def _verify_id_token(id_token):
    """Verify an Auth0 ID token; returns its claims.

    Raises _Reject naming the exact check that failed. The exp /
    nbf checks carry ±_SKEW seconds of leeway for clock skew
    between this host and Auth0; the signature, issuer, and
    audience checks are exact.
    """
    parts = id_token.split(".")
    if len(parts) != 3:
        raise _Reject("token_malformed", "malformed ID token")
    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        signature = int.from_bytes(_b64url_decode(parts[2]), "big")
    except Exception:
        raise _Reject("token_malformed", "malformed ID token") from None
    if header.get("alg") != "RS256":
        raise _Reject(
            "token_alg", "unsupported ID token alg",
            alg=str(header.get("alg", "")),
        )
    try:
        keys = _jwks()
    except ValueError:
        raise _Reject("jwks_empty", "JWKS carries no RSA keys") from None
    except Exception as exc:
        raise _Reject(
            "jwks_fetch", f"JWKS fetch failed: {exc!r}",
            detail=repr(exc),
        ) from None
    kid = header.get("kid", "")
    candidates = [k for k in keys if k["kid"] == kid] or keys
    signing_input = (parts[0] + "." + parts[1]).encode("ascii")
    for key in candidates:
        if _rsa_sha256_verify(signing_input, signature, key["n"], key["e"]):
            break
    else:
        raise _Reject(
            "token_signature", "ID token signature did not verify",
            kid=kid,
        )
    if claims.get("iss") != _issuer():
        raise _Reject("token_issuer", "bad issuer")
    audience = claims.get("aud")
    if isinstance(audience, list):
        audience_ok = config.AUTH0_CLIENT_ID in audience
    else:
        audience_ok = audience == config.AUTH0_CLIENT_ID
    if not audience_ok:
        raise _Reject("token_audience", "bad audience")
    now = int(time.time())
    exp = int(claims.get("exp", 0))
    if exp <= now - _SKEW:
        raise _Reject(
            "token_expired", "ID token expired",
            exp_age_s=now - exp, skew_s=_SKEW,
        )
    nbf = claims.get("nbf")
    if nbf is not None and int(nbf) > now + _SKEW:
        raise _Reject(
            "token_not_yet_valid", "ID token not yet valid",
            nbf_ahead_s=int(nbf) - now, skew_s=_SKEW,
        )
    return claims


def finish(code, state):
    """Complete a flow; returns the verified email claim.

    Raises ValueError on any failure: unknown or expired state,
    a failed token exchange, a bad signature, wrong issuer or
    audience, an expired token, or a token with no email. Every
    rejection is logged via log_reject() before the raise.
    """
    try:
        return _finish(code, state)
    except _Reject as rej:
        log_reject(rej.branch, **rej.fields)
        raise ValueError(str(rej)) from None
    except Exception as exc:
        log_reject("unexpected", detail=repr(exc))
        raise


def _finish(code, state):
    row = auth0_state_pop(state or "")
    if row is None:
        raise _Reject("state_unknown", "unknown state")
    age = int(time.time()) - row["at"]
    if age > _STATE_TTL:
        raise _Reject(
            "state_expired", "expired state",
            state_age_s=age, state_ttl_s=_STATE_TTL,
        )
    if not code:
        raise _Reject("no_code", "no authorization code")
    token_response = _exchange_code(code)
    id_token = token_response.get("id_token")
    if not id_token:
        raise _Reject("no_id_token", "token response carries no ID token")
    claims = _verify_id_token(id_token)
    email = (claims.get("email") or "").strip()
    if not email:
        raise _Reject("no_email", "no email in ID token")
    return email
