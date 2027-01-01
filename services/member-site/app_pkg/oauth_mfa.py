"""OAuth connection for pending Auth0 second-factor sign-ins.

Taylor, 2026-12-18: "Use Auth0 as MFA for the website" — scope:
ALL member sign-ins; Auth0's Passwordless Email code is factor 2
(app_pkg/auth0_mfa.py), unchanged. Taylor, 2027-01-01: "Those two
have to connect" — Auth0 and OAuth (the AWS SSO sign-in,
app_pkg/sso.py, SAML via IAM Identity Center) must work as ONE
connected system, both live. This module is that connection.

How the connection works (site level; the Auth0 tenant itself is
not reconfigured — this environment holds no Auth0 Management
API access, only the application credentials the OIDC flow uses):

  * A password sign-in starts the Auth0 flow exactly as before:
    routes.py stashes the pending member in the site database
    keyed by the Auth0 flow state (store.auth0_pending_*).
  * That same pending sign-in can ALSO be completed through the
    AWS SSO route: the second-factor page ({BASE}/mfa, rendered
    by routes.py) links across to {BASE}/oauth/start carrying
    the Auth0 state; oauth/start validates the pending row and
    calls this module's begin(), which 303s the browser into the
    SSO flow with the pending member stashed against the SSO
    RelayState (store.oauth_state_*).
  * AWS posts the signed SAMLResponse to the site's registered
    ACS, {BASE}/sso/acs — the same endpoint the direct AWS
    sign-in uses, because the ACS URL is baked into the
    AuthnRequest and the IdP application, and sso.finish()
    enforces that Recipient. The ACS handler is factored in
    routes.py so the direct sign-in and this completion share
    one verification path (never a fork); {BASE}/oauth/callback
    is registered to that same factored handler as this flow's
    named callback route (and is the return URL begin() records).
  * The session is minted ONLY when the assertion verifies
    through this module's finish() (sso.finish — the shared code
    path) and its email matches the member who passed the
    password step.
  * Whichever path completes first wins: completion consumes
    the pending rows on BOTH sides (routes.py clears the
    member's Auth0 pending/flow states on an OAuth completion,
    and the member's OAuth states on an Auth0 completion), so
    the losing path's link dies with the sign-in it belonged to.
  * The connection also runs in the other direction: when an
    independently started AWS SSO sign-in lands at the ACS and a
    pending Auth0 sign-in exists for the same member, the SSO
    landing completes THAT pending sign-in (its states are
    consumed, the session lands on the desk) instead of minting
    a separate session alongside it. See routes.py _sso_response.

Pending-state storage and lifetime: the OAuth-side stash lives
in the site database (store.oauth_state_put/pop), keyed by the
SSO flow's RelayState, single-use, with the same 30-minute TTL
as the Auth0 stash — so an in-flight sign-in survives a container
restart/deploy, as the Dec 18, 2026 Auth0 fix established. The
SSO flow's own request state stays in sso.py's in-process store
with its 10-minute TTL, exactly as the direct AWS sign-in has
always kept it; an OAuth completion attempted after that is
rejected by sso.finish() as an unknown/expired state and logged
here, while the Auth0 pending sign-in itself remains completable
through the email code until its own 30 minutes run out.

Every rejection is logged as one structured line via
log_reject() (branch + non-secret details only — never assertion
material, tokens, or secrets), the same discipline
auth0_mfa.log_reject established after the original Auth0 build
logged nothing and a systematic failure was indistinguishable
from a user error. Connection events (an SSO landing completing
a pending Auth0 sign-in) are logged via log_connect().
"""
import urllib.parse

from . import sso
from .config import BASE, PUBLIC_BASE_URL

_STATE_TTL = 1800


def log_reject(branch, **fields):
    """One structured diagnostic line per completion rejection.

    Fields carry only non-secret details (which check failed,
    ages in seconds, the verified email on a mismatch — the same
    field auth0_mfa logs). Callers must never pass SAMLResponses,
    tokens, or secrets here.
    """
    parts = [f"oauth reject branch={branch}"]
    for key in sorted(fields):
        value = str(fields[key]).replace('"', "'").replace("\n", " ")
        parts.append(f'{key}="{value}"')
    print(" ".join(parts), flush=True)


def log_connect(branch, **fields):
    """One structured line per connection event (non-secret
    fields only), e.g. an SSO landing completing a pending
    Auth0 sign-in."""
    parts = [f"oauth connect branch={branch}"]
    for key in sorted(fields):
        value = str(fields[key]).replace('"', "'").replace("\n", " ")
        parts.append(f'{key}="{value}"')
    print(" ".join(parts), flush=True)


def enabled():
    """True while the OAuth connection is available: the SSO
    flow is configured. (Auth0's arming is config.auth0_enabled()
    and is independent — both providers are live at once.)"""
    return sso.configured()


def callback_url():
    """This flow's named callback route (see the module docstring
    for why the SAMLResponse itself lands on the shared ACS)."""
    return PUBLIC_BASE_URL + BASE + "/oauth/callback"


def begin(member_email):
    """Start an SSO flow for a pending sign-in; returns
    (state, sso_url).

    The state is the SSO flow's RelayState (random, single-use,
    generated inside sso.begin and carried in the returned URL's
    query); routes.py stashes the pending member against it via
    store.oauth_state_put. The return URL recorded with the flow
    is this module's callback route. member_email is accepted for
    contract parity with auth0_mfa.begin — the SAML flow has no
    login hint to pin; the email binding is enforced at
    completion by comparing the verified assertion email against
    the pending member's account email.
    """
    url = sso.begin(callback_url())
    params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    state = params["RelayState"][0]
    return state, url


def finish(response_b64, relay_state):
    """Complete a flow; returns the verified assertion email.

    The verification itself is sso.finish() — the same code path
    the direct AWS sign-in's ACS uses (signature, issuer,
    audience, recipient, validity window, InResponseTo, and the
    single-use state pop all live there). Raises ValueError on
    any failure; every rejection is logged via log_reject()
    before the raise.
    """
    try:
        identity, _ret = sso.finish(response_b64, relay_state)
    except ValueError as exc:
        log_reject("sso_finish", detail=str(exc))
        raise
    except Exception as exc:
        log_reject("unexpected", detail=repr(exc))
        raise
    email = (identity.get("email") or "").strip()
    if not email:
        log_reject("no_email")
        raise ValueError("no email in assertion")
    return email
