"""Environment configuration — same names, same defaults as the monolith."""
import os


BASE = os.environ.get("BASE_PATH", "/members").rstrip("/")


DB_PATH = os.environ.get("MEMBERS_DB_PATH", "/data/members.db")


CONTENT_DIR = os.environ.get("CONTENT_DIR", "/data/content")


PORT = int(os.environ.get("PORT", "8000"))


PUBLIC_BASE_URL = os.environ.get(
    "PUBLIC_BASE_URL", "https://members.911transedu.net"
).rstrip("/")


OWNER_EMAIL = "taylorsprecher@gmail.com"

# AWS IAM login option (Taylor, 2026-12-16: "Add Iam login option" —
# chosen for the Replit app, live-servers.replit.app): the sign-in
# page shows a "Sign in with AWS IAM" button linking to the IAM
# Identity Center portal for the Index Zero account. It is a link
# out to AWS's own sign-in — this site never sees AWS credentials.
AWS_IAM_LOGIN_URL = os.environ.get(
    "AWS_IAM_LOGIN_URL",
    "https://ssoins-72231215a7469378.portal.us-east-1.app.aws",
).rstrip("/")

# AWS SSO sign-in (Taylor, 2026-12-16: "Build real AWS SSO into the
# site — AWS sign-in actually logs you in and lands you back on the
# site"): the member site as a SAML 2.0 service provider against
# the "911transedu Member Site" application in IAM Identity Center
# (created 2026-12-16; Taylor's Identity Center user is assigned to
# it; its Subject and "email" attribute both carry ${user:email}).
# See app_pkg/sso.py for the flow. The IdP metadata URL is a public
# document — sign-in URL, issuer and signing certificate, no
# secrets — so it lives here as a default. (The OAuth 2.0 route was
# tried first the same day: Identity Center's OAuth wizard only
# offers a trusted-token-issuer exchange against an outside IdP, so
# SAML is the route where AWS itself signs the user in.) While the
# metadata URL is unset, the AWS button links to the access portal
# above, exactly as before.
SSO_SAML_METADATA_URL = os.environ.get("SSO_SAML_METADATA_URL") or (
    "https://portal.sso.us-east-1.amazonaws.com/saml/metadata/"
    "MzkyMzQ5MTA2NDU4X2lucy03MjIzZmY1ODc0ZTAzMDhm"
)
SSO_SAML_AUDIENCE = os.environ.get(
    "SSO_SAML_AUDIENCE", PUBLIC_BASE_URL + BASE + "/sso/metadata"
)
SSO_SAML_ACS_URL = os.environ.get(
    "SSO_SAML_ACS_URL", PUBLIC_BASE_URL + BASE + "/sso/acs"
)
# One extra permitted post-sign-in landing besides the member site
# itself: the training site, whose AWS button starts the flow here
# with this URL as its return. Set in the host .env when that button
# is wired.
SSO_EXTRA_RETURN_URL = os.environ.get("SSO_EXTRA_RETURN_URL", "")

# Auth0 MFA for member sign-ins (Taylor, 2026-12-18: "Use Auth0 as
# MFA for the website" — scope: ALL member sign-ins). The site's own
# password stays factor 1; after a successful password sign-in the
# member is redirected to Auth0 (OIDC authorization-code flow) using
# Auth0's Passwordless Email connection as factor 2 — Auth0 emails a
# code/link to the member's own inbox — and only a verified Auth0
# ID token on the callback creates the member session. See
# app_pkg/auth0_mfa.py for the flow. Same exists-only-while-
# configured discipline as the gates above: all three values must
# be present in the host .env (docker-compose passes them through);
# with any of them unset/empty, auth0_enabled() is False and sign-in
# behaves exactly as it did before this existed. The client secret
# is a secret — read here, used only in auth0_mfa.py's token
# exchange, never rendered or logged. (Empty-string env counts as
# unset — the Dec 16 SSO lesson: compose passes ${VAR:-}, so an
# unset host value arrives as "" and must fall back via `or`.)
AUTH0_DOMAIN = (os.environ.get("AUTH0_DOMAIN") or "").strip()
AUTH0_CLIENT_ID = (os.environ.get("AUTH0_CLIENT_ID") or "").strip()
AUTH0_CLIENT_SECRET = (os.environ.get("AUTH0_CLIENT_SECRET") or "").strip()
AUTH0_CALLBACK_URL = (
    os.environ.get("AUTH0_CALLBACK_URL")
    or PUBLIC_BASE_URL + BASE + "/auth0/callback"
)


def auth0_enabled():
    return bool(AUTH0_DOMAIN and AUTH0_CLIENT_ID and AUTH0_CLIENT_SECRET)


SESSION_DAYS = 30


PBKDF2_ROUNDS = 200_000

# Bitcoin sent INSIDE Cash App is received at the cashtag below
# (Taylor, 2026-11-12). The separate on-chain deposit address
# Taylor added on 2026-12-12 is its own setting further down
# (BITCOIN_DEPOSIT_ADDRESS).
CASHAPP_CASHTAG = os.environ.get("CASHAPP_CASHTAG") or "$taylorsprecher2026"

# Bitcoin Lightning (Taylor, 2026-12-10: "Add lightning"): every Cash App
# $cashtag carries a Lightning Address of the form cashtag@cash.app, and
# bitcoin sent to it over the Lightning Network lands in that account's
# Bitcoin balance — the same balance the in-Cash-App Bitcoin rail above
# pays into. Derived from the cashtag so the two can never drift apart.
CASHAPP_LIGHTNING_ADDRESS = (
    os.environ.get("CASHAPP_LIGHTNING_ADDRESS")
    or (CASHAPP_CASHTAG.lstrip("$") + "@cash.app")
)

# Bitcoin on-chain deposit address (Taylor, 2026-12-12: "Deploy
# fix to convert and deposit" — he sends his Cash App Bitcoin
# deposit address and it lands in the host .env under this name;
# docker-compose passes it through from there). This supersedes
# the 2026-11-12 state, when no deposit address existed. While
# the value is EMPTY the buy pages keep the in-Cash-App Bitcoin
# wording above and no address is shown or implied; once set,
# the Bitcoin section on every buy page shows the address
# copy-ready on its own line with the product's USD price and
# the live BTC quote, and Bitcoin orders record against the
# address. The address is a receive-only public identifier,
# rendered on the buy pages by design — the same treatment as
# the Lightning address above. It is never defaulted or derived:
# an unset value stays empty.
BITCOIN_DEPOSIT_ADDRESS = (
    os.environ.get("BITCOIN_DEPOSIT_ADDRESS") or ""
).strip()


# ACH (eCheck) checkout on the buy pages. The section renders only
# when ALL THREE hold — an "exists only while configured" section:
#   * AUTHNET_ECHECK_ENABLED=1 (the same switch the payment
#     ledger's eCheck gate reads; one host .env entry arms both),
#   * the Authorize.net API Login ID is present,
#   * the Authorize.net PUBLIC Client Key is present.
# The Login ID and Client Key are browser-public identifiers by
# design (Accept.js authData; the Client Key "may safely be stored
# in a website" per Authorize.net) — the Transaction Key is a
# secret, is never configured here, and never appears on a page.
# Bank routing/account numbers are tokenized by Accept.js in the
# buyer's browser and never reach this service.
AUTHNET_ECHECK_ENABLED = (os.environ.get("AUTHNET_ECHECK_ENABLED") or "") == "1"
AUTHNET_API_LOGIN_ID = (os.environ.get("AUTHNET_API_LOGIN_ID") or "").strip()
AUTHNET_CLIENT_KEY = (os.environ.get("AUTHNET_CLIENT_KEY") or "").strip()
AUTHNET_ENV = (os.environ.get("AUTHNET_ENV") or "production").strip().lower()
if AUTHNET_ENV not in ("production", "sandbox"):
    AUTHNET_ENV = "production"
ACH_CHECKOUT_READY = bool(
    AUTHNET_ECHECK_ENABLED and AUTHNET_API_LOGIN_ID and AUTHNET_CLIENT_KEY
)

# Card checkout on the buy pages (Taylor, 2026-11-30: "Or Card
# ACH" — card purchases process and grant automatically, like
# ACH). Same exists-only-while-configured discipline, its own
# switch: AUTHNET_CARD_ENABLED=1 in the host .env (upserted by
# the deploy-members workflow's enable_card input) plus the same
# two browser-public Accept.js identifiers. The ledger side
# needs no second switch for cards — its base processor gate
# (AUTHNET_ENABLED + credentials) is the card gate, and the
# checkout route refuses 503 while that is off, so this section
# can never take a payment the ledger would refuse.
AUTHNET_CARD_ENABLED = (os.environ.get("AUTHNET_CARD_ENABLED") or "") == "1"
CARD_CHECKOUT_READY = bool(
    AUTHNET_CARD_ENABLED and AUTHNET_API_LOGIN_ID and AUTHNET_CLIENT_KEY
)

# Auto-renew offer inside the ACH section: the checkbox renders
# only when the ACH checkout itself renders AND the renewal switch
# is on. The same host .env entry (AUTHNET_RENEWAL_ENABLED) arms
# the payment ledger's renewal gate — the ledger refuses
# enrollment while its own switch is off.
AUTHNET_RENEWAL_ENABLED = (os.environ.get("AUTHNET_RENEWAL_ENABLED") or "") == "1"
RENEWAL_OFFER_READY = bool(ACH_CHECKOUT_READY and AUTHNET_RENEWAL_ENABLED)
ACCEPT_JS_URL = (
    "https://jstest.authorize.net/v1/Accept.js"
    if AUTHNET_ENV == "sandbox"
    else "https://js.authorize.net/v1/Accept.js"
)


# Website Phone Route A — calling ANY real phone number through a
# provider (Taylor, 2026-11-30: "Allow any number to be called";
# provider chosen by Taylor: Bandwidth). Same "exists only while
# configured" discipline as the ACH gate above: the dialer renders
# live and the server will mint a provider session ONLY when the
# switch is on, the provider names Bandwidth, AND every Bandwidth
# value is present in the host .env. The API token/secret are
# secrets — they are read here and used only inside
# app_pkg/pstn.py's provider calls; they are never rendered,
# logged, or committed. With any value missing the feature is
# simply not configured and the dialer shows its not-switched-on
# state. No credentials exist yet (2026-11-30), so the live state
# is NOT CONFIGURED until Taylor creates the Bandwidth account and
# the values land in the host .env via the Secure Vault flow.
PHONE_PSTN_ENABLED = (os.environ.get("PHONE_PSTN_ENABLED") or "") == "1"
PHONE_PSTN_PROVIDER = (
    os.environ.get("PHONE_PSTN_PROVIDER") or ""
).strip().lower()
BANDWIDTH_ACCOUNT_ID = (os.environ.get("BANDWIDTH_ACCOUNT_ID") or "").strip()
BANDWIDTH_API_TOKEN = (os.environ.get("BANDWIDTH_API_TOKEN") or "").strip()
BANDWIDTH_API_SECRET = (os.environ.get("BANDWIDTH_API_SECRET") or "").strip()
BANDWIDTH_APPLICATION_ID = (
    os.environ.get("BANDWIDTH_APPLICATION_ID") or ""
).strip()
BANDWIDTH_CALLER_ID = (os.environ.get("BANDWIDTH_CALLER_ID") or "").strip()
PHONE_PSTN_READY = bool(
    PHONE_PSTN_ENABLED
    and PHONE_PSTN_PROVIDER == "bandwidth"
    and BANDWIDTH_ACCOUNT_ID
    and BANDWIDTH_API_TOKEN
    and BANDWIDTH_API_SECRET
    and BANDWIDTH_APPLICATION_ID
    and BANDWIDTH_CALLER_ID
)


# Sales tracker CSV (owner desk download, Taylor 2026-11-29:
# "Make trackable through CSV"). Manual-rail orders live in this
# service's own database, but card/ACH charges live only in the
# payment ledger, so the export pulls them from the ledger's
# admin-gated sales feed over the fleet network, presenting the
# same X-Admin-Token the ledger checks. Fail-closed discipline:
# both default empty — with no URL configured the export carries
# member-site records only; with a URL configured, a failed pull
# fails the whole export (502) rather than serving a partial CSV.
PAYLEDGER_SALES_URL = (os.environ.get("PAYLEDGER_SALES_URL") or "").strip()
PAYLEDGER_ADMIN_TOKEN = (os.environ.get("PAYLEDGER_ADMIN_TOKEN") or "").strip()


# Plaid snapshot for the My Dashboard finance page (Taylor,
# 2026-12-25: "No demo only real"). The owner's Plaid feed is read
# on the owner's own tooling (the fraud-watch pattern: the Plaid
# connector CLI on Jasmine's VM, credentials never in this
# service) and the resulting snapshot JSON is POSTed to
# /members/prototypes/myfinance/snapshot, gated by
# PLAID_SNAPSHOT_TOKEN (host .env only, set from the repo secret
# of the same name by the deploy-members workflow; unset = the
# endpoint fails closed at 404 and the page shows its honest
# no-snapshot state). The snapshot lives on the data volume,
# beside the database, never in the repo. Business Checking 3003
# is NOT in Plaid, so it can never appear in a snapshot.
PLAID_SNAPSHOT_PATH = os.environ.get(
    "PLAID_SNAPSHOT_PATH",
    os.path.join(os.path.dirname(DB_PATH), "plaid_snapshot.json"))
_PLAID_TOKEN_ENV = "PLAID_SNAPSHOT_" + "TOKEN"
PLAID_SNAPSHOT_TOKEN = (os.environ.get(_PLAID_TOKEN_ENV) or "").strip()


# Flex screenshot snapshot for the same My Finance page (Taylor,
# 2026-12-25). The Amazon Flex Debit account is held at Green Dot
# Bank and is NOT on Plaid (Taylor verified this himself
# 2026-12-25), so its real-data route is the Business Checking
# 3003 pattern: a screenshot Taylor sends. The balance figure and
# its screenshot timestamp land through a token-gated intake,
# POST /members/prototypes/myfinance/flex-snapshot, gated by
# FLEX_SNAPSHOT_TOKEN (host .env only, set from the repo secret
# of the same name by the deploy-members workflow,
# ops/set-flex-snapshot-token.sh; unset = the endpoint fails
# closed at 404 and the page shows its honest no-screenshot
# state). The snapshot lives on the data volume beside the Plaid
# snapshot, never in the repo. The page always renders the figure
# dated and labeled as from Taylor's screenshot — never as a
# live feed or a current balance beyond that timestamp.
FLEX_SNAPSHOT_PATH = os.environ.get(
    "FLEX_SNAPSHOT_PATH",
    os.path.join(os.path.dirname(DB_PATH), "flex_snapshot.json"))
_FLEX_TOKEN_ENV = "FLEX_SNAPSHOT_" + "TOKEN"
FLEX_SNAPSHOT_TOKEN = os.environ.get(_FLEX_TOKEN_ENV, "").strip()


BTC_RATE_URL = "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd"


BTC_RATE_SOURCE = "CoinGecko (api.coingecko.com simple/price, USD)"


MAX_UPLOAD_BYTES = 100 * 1024 * 1024


ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")


OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# Member (department) uploads: a per-member inbox on the same volume,
# deliberately OUTSIDE CONTENT_DIR so member files can never be served
# as course content or reached by a public URL.
UPLOADS_DIR = os.environ.get("UPLOADS_DIR", "/data/uploads")
STREAM_DIR = os.environ.get("STREAM_DIR", "/data/stream")
# Jasmine's read access to the stream store (Taylor, 2026-11-25:
# "Allow all for yourself also" / "Trigger live" / "Use my
# microphone"). The token arrives only via the environment; when it
# is unset the read routes fail closed (404, as if absent). The
# value is never stored in the repo or logged.
STREAM_READ_TOKEN = (os.environ.get("STREAM_READ_TOKEN") or "").strip()


MEMBER_UPLOAD_MAX_BYTES = 25 * 1024 * 1024


# Bug guard (app_pkg/bug_guard.py; Taylor, 2026-11-22): blocks
# attack-probe traffic inside the app and reports every block to
# a file on the volume. Fail-closed switch, same discipline as
# the Authorize.net gates: MEMBERS_BUG_GUARD_ENABLED=1 in the
# host .env (set via ops/set-bug-guard-enabled.sh through the
# deploy-members workflow's enable_bug_guard input). State and
# report live on the data volume, outside CONTENT_DIR, so they
# can never be served as content.
BUG_GUARD_ENABLED = (os.environ.get("MEMBERS_BUG_GUARD_ENABLED") or "") == "1"
BUG_GUARD_STATE_PATH = os.environ.get(
    "BUG_GUARD_STATE_PATH", "/data/bug_guard_state.json")
BUG_GUARD_REPORT_PATH = os.environ.get(
    "BUG_GUARD_REPORT_PATH", "/data/bug_guard_report.log")
BUG_GUARD_ALLOW = [
    s.strip() for s in
    (os.environ.get("MEMBERS_BUG_GUARD_ALLOW") or "").split(",")
    if s.strip()
]


MEMBER_UPLOAD_EXTS = (
    ".pdf", ".doc", ".docx", ".xls", ".xlsx",
    ".png", ".jpg", ".jpeg", ".zip",
)


MEMBER_UPLOAD_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".zip": "application/zip",
}
