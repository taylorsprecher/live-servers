"""HTTP dispatch — the route inventory transcribed verbatim from the
monolith's Handler, plus the one allowed new route:
GET {BASE}/assets/fleet.css (the vendored design system)."""
import json
import os
import secrets
import shutil
import sqlite3
import time
import zipfile
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote, urlparse

from .auth import (
    create_session,
    hash_password,
    member_for_token,
    token_hash,
    verify_password,
)
from .catalog import (
    COLLECTION_BY_KEY,
    COLLECTION_CONTENT_TYPES,
    COLLECTION_EXTS,
    COURSE_BY_KEY,
    COURSE_KEYS,
    COURSES,
    UPLOAD_TARGETS,
    course_for_sale,
    grant_keys_for,
)
from .config import (
    AWS_IAM_LOGIN_URL,
    auth0_enabled,
    BASE,
    BITCOIN_DEPOSIT_ADDRESS,
    CASHAPP_CASHTAG,
    BTC_RATE_SOURCE,
    BUG_GUARD_ALLOW,
    BUG_GUARD_ENABLED,
    BUG_GUARD_REPORT_PATH,
    BUG_GUARD_STATE_PATH,
    CONTENT_DIR,
    MAX_UPLOAD_BYTES,
    MEMBER_UPLOAD_CONTENT_TYPES,
    MEMBER_UPLOAD_EXTS,
    MEMBER_UPLOAD_MAX_BYTES,
    FLEX_SNAPSHOT_TOKEN,
    OWNER_EMAIL,
    PLAID_SNAPSHOT_TOKEN,
    SESSION_DAYS,
    STREAM_READ_TOKEN,
)
from . import auth0_mfa, oauth_mfa, realpages, sso
from .bug_guard import BugGuard
from .ems import (
    PROTOCOLS as EMS_PROTOCOLS,
    evaluate as ems_evaluate,
    epcr_acs,
    epcr_hyperkalemia,
)
from .stream_store import (
    MAX_CHUNK_BYTES,
    list_stream_sessions,
    save_stream_chunk,
    stream_chunk_path,
)
from .phone_store import (
    all_calls as phone_all_calls,
    poll as phone_poll,
    present_members as phone_present,
    recent_calls as phone_recent,
    set_own_number as phone_set_number,
    signal as phone_signal,
    start_call as phone_start_call,
    touch_presence as phone_touch,
)
from .pstn import (
    dial as pstn_dial,
)
from .pages import (
    PAGE,
    all_buy_page,
    buy_page,
    approvals_page,
    bitcoin_approvals_page,
    mailboxes_page,
    desk_page,
    esc,
    home_page,
    member_upload_page,
    owner_reset_page,
    owner_paylinks_page,
    preview_page,
    upload_page,
    apps_page,
    connectivity_page,
    ssk_page,
    root_page,
    streamapp_page,
    appletv_page,
    ares_page,
    cport_page,
    cportlightning_page,
    emsapp_page,
    bluetooth_page,
    openscad_page,
    pythoncloud_page,
    appletvremote_page,
    xbox_page,
    wyze_page,
    wifi_page,
    playstation_page,
    linelock_page,
    vahealth_page,
    flexlegal_page,
    gcloud_page,
    appsync_page,
    guards_page,
    privacy_page,
    secure_checkout_page,
    payments_page,
    awsapi_page,
    fraud_page,
    melissa_page,
    ubereats_page,
    dochub_page,
    funds_page,
    awsfeed_page,
    militaryrecords_page,
    plasmatv_page,
    spiritconfirmed_page,
    screenshots_page,
    screenshot_item_page,
    instagram_page,
    instagram_item_page,
    teachbacks_page,
    accountscenter_page,
    vault_page,
    attackwatch_page,
    records_page,
    vaidme_page,
    ziltbphone_page,
    airecosystem_page,
    airecosystem_watch_page,
    airecosystem_computer_page,
    airecosystem_questions_page,
    celltowerlan_page,
    wrapper_page,
    dossier_page,
    npiprofiles_page,
    protocoltests_page,
    optuna_page,
    soullineage_page,
    bitkey_page,
    prototypes_page,
    lanicloud_page,
    emspackage_page,
    phonolium_page,
    phone_page,
    bodypalace_shell,
    words_page,
    fsh_page,
    stream_page,
    blocks_page,
    blocks_submit_page,
    blocks_admin_page,
)
from .store import (
    _db,
    _lock,
    _set_setting,
    consume_owner_reset_token,
    owner_reset_token_valid,
    AIR_QUESTION_IDS,
    add_block_submission,
    apps_data,
    auth0_clear_member,
    auth0_pending_peek,
    auth0_pending_pop,
    auth0_pending_put,
    auth0_pending_take_for_member,
    oauth_clear_member,
    oauth_state_pop,
    oauth_state_put,
    evaluate_block_submission,
    btc_quote,
    collection_files,
    grant_access,
    has_content_access,
    manual_order_target,
    member_access,
    normalize_phone_number,
    update_member_phone,
    member_upload_dir,
    member_upload_magic_ok,
    parse_multipart,
    flex_snapshot_save,
    plaid_snapshot_save,
    place_manual_order,
    product_dir,
    resolve_content_path,
    safe_join,
    sales_csv_text,
    sanitize_filename,
    save_air_answers,
    set_block_submission_status,
)


_GUARD = None


def _guard():
    """The one BugGuard for this process (built lazily; its state
    lives on the data volume)."""
    global _GUARD
    if _GUARD is None:
        _GUARD = BugGuard(
            BUG_GUARD_ENABLED, BUG_GUARD_STATE_PATH,
            BUG_GUARD_REPORT_PATH, BUG_GUARD_ALLOW)
    return _GUARD


# Auth0 MFA pending sign-ins (app_pkg/auth0_mfa.py): after a member
# passes the password step with Auth0 MFA switched on, the pending
# member id is stashed keyed by the Auth0 flow state (single-use,
# 30 minutes — matching auth0_mfa's state TTL) and NO session
# exists until the Auth0 callback verifies. The stash lives in
# the site database (store.auth0_pending_put/pop), NOT in process
# memory, so it survives a container restart/deploy mid-flow
# (2026-12-18 fix; the in-process dict lost in-flight sign-ins on
# every restart). Entries are popped on first use.
_AUTH0_PENDING_TTL = 1800


def _auth0_stash(state, member_id):
    now = int(time.time())
    auth0_pending_put(state, member_id, now, now - _AUTH0_PENDING_TTL)


def _auth0_take(state):
    """Pop the pending row for state; returns (member_id, age_s),
    or (None, None) when no row exists. The caller applies the
    TTL so an expired row can be logged with its age."""
    row = auth0_pending_pop(state or "")
    if row is None:
        return None, None
    return row["member_id"], int(time.time()) - row["at"]


# OAuth MFA pending sign-ins (app_pkg/oauth_mfa.py): the same
# stash pattern as Auth0's, keyed by the SSO flow's RelayState —
# after a member passes the password step with the OAuth provider
# armed, the pending member id is stashed (single-use, 30 minutes,
# in the site database via store.oauth_state_put/pop) and NO
# session exists until the SSO callback verifies the assertion
# and its email matches that member.
_OAUTH_PENDING_TTL = 1800


def _oauth_stash(state, member_id):
    now = int(time.time())
    oauth_state_put(state, member_id, now, now - _OAUTH_PENDING_TTL)


def _oauth_take(state):
    """Pop the pending row for state; returns (member_id, age_s),
    or (None, None) when no row exists. The caller applies the
    TTL so an expired row can be logged with its age."""
    row = oauth_state_pop(state or "")
    if row is None:
        return None, None
    return row["member_id"], int(time.time()) - row["at"]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # -- helpers ---------------------------------------------------------
    def _client_ip(self):
        # The gateway overwrites X-Real-IP with the real remote
        # address and the app port is loopback-only, so the header
        # is the client address; the socket peer is the fallback
        # for direct loopback calls (health checks).
        return (self.headers.get("X-Real-IP")
                or self.client_address[0] or "").strip()

    def _bug_blocked(self):
        """True when the bug guard refuses this request. The guard
        fails open: any error inside it allows the request, so the
        real site is never taken down by its own guard."""
        if not BUG_GUARD_ENABLED:
            return False
        try:
            return _guard().check(
                self._client_ip(), urlparse(self.path).path)
        except Exception:
            return False

    def send_html(self, body_html, status=200, extra_headers=None):
        data = body_html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, status=200, extra_headers=None):
        data = json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_csv(self, text, filename="sales.csv"):
        data = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header(
            "Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, path, extra_headers=None):
        headers = [("Location", path)] + (extra_headers or [])
        self.send_html("", status=303, extra_headers=headers)

    def _cookie_domain(self):
        # Domain=911transedu.net (Taylor, 2026-12-25 — the checkout
        # moved to the training site): on the site's own names the
        # session cookie is shared across the apex and every
        # subdomain, so a member who signs in on
        # members.911transedu.net is signed in on 911transedu.net
        # too, where the buy pages now live. The Auth0 callback
        # stays on the members host (its registered URL); this
        # cookie is what carries that session over to the training
        # site. Off-domain requests (loopback health checks, the
        # in-process tests) keep a host-only cookie — a Domain
        # attribute the request host cannot match would be dropped
        # by the client. Existing host-only cookies simply age
        # out — nobody's access (a database grant) is touched.
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        if host == "911transedu.net" or host.endswith(".911transedu.net"):
            return "; Domain=911transedu.net"
        return ""

    def session_cookie(self, token):
        return (
            "Set-Cookie",
            f"members_session={token}; Path={BASE}/{self._cookie_domain()}; "
            f"HttpOnly; SameSite=Lax; Max-Age={SESSION_DAYS * 86400}",
        )

    def clear_cookie(self):
        return (
            "Set-Cookie",
            f"members_session=; Path={BASE}/{self._cookie_domain()}; "
            "HttpOnly; SameSite=Lax; Max-Age=0",
        )

    def current_member(self):
        cookie = self.headers.get("Cookie", "")
        token = None
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("members_session="):
                token = part.split("=", 1)[1]
        return member_for_token(token), token

    def raw_body(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        return self.rfile.read(length) if length else b""

    def form(self):
        qs = parse_qs(self.raw_body().decode("utf-8"))
        return {k: v[0] for k, v in qs.items()}

    # -- AWS SSO (SAML 2.0 via IAM Identity Center) -------------------
    def _sso_login(self, parsed):
        if not sso.configured():
            return self.redirect(AWS_IAM_LOGIN_URL)
        qs = parse_qs(parsed.query)
        try:
            return self.redirect(sso.begin(qs.get("return", [""])[0]))
        except Exception:
            return self.send_html(
                "<h1>AWS sign-in is unavailable</h1>"
                "<p>Please sign in with your email and password.</p>",
                status=503,
            )

    def _sso_response(self):
        """The one SAMLResponse completion path, shared by
        {BASE}/sso/acs (the registered ACS the IdP posts to) and
        {BASE}/oauth/callback (the OAuth MFA flow's named
        callback route) — factored, never forked: both URLs run
        exactly this code. When the RelayState carries a pending
        OAuth MFA row, the response completes that second factor
        (_oauth_callback); otherwise it is the direct AWS
        sign-in, unchanged."""
        form = self.form()
        member_id, state_age = _oauth_take(form.get("RelayState", ""))
        if member_id is not None:
            return self._oauth_callback(form, member_id, state_age)
        try:
            identity, ret = sso.finish(
                form.get("SAMLResponse", ""), form.get("RelayState", "")
            )
        except Exception:
            return self.send_html(
                "<h1>AWS sign-in failed</h1><p>Please try again.</p>",
                status=400,
            )
        email = (identity.get("email") or "").strip().lower()
        if not email:
            return self.send_html(
                "<h1>AWS sign-in failed</h1>"
                "<p>That AWS account carries no email address.</p>",
                status=400,
            )
        with _lock:
            member = _db.execute(
                "SELECT * FROM members WHERE lower(email) = ?", (email,)
            ).fetchone()
        if member is None:
            return self.send_html(
                "<h1>No member account for that AWS sign-in</h1>"
                "<p>Sign in with your member email and password, or "
                "create an account first.</p>",
                status=403,
            )
        pending_state = auth0_pending_take_for_member(member["id"])
        if pending_state is not None:
            # The Auth0↔OAuth connection (2027-01-01): this SSO
            # landing completes the member's pending Auth0
            # second-factor sign-in — its pending and flow states
            # were consumed by the take above, so the email-code
            # link for it is dead — rather than minting a separate
            # session alongside the pending flow.
            oauth_mfa.log_connect(
                "pending_completed", member_id=member["id"])
            token = create_session(member["id"])
            return self.redirect(
                BASE + "/desk",
                extra_headers=[self.session_cookie(token)],
            )
        token = create_session(member["id"])
        return self.redirect(
            ret or (BASE + "/desk"),
            extra_headers=[self.session_cookie(token)],
        )

    def _oauth_callback(self, form, member_id, state_age):
        """Complete an OAuth MFA second factor (app_pkg/oauth_mfa.py).

        Reached from _sso_response when the SAMLResponse's
        RelayState carried a pending row: the pending member was
        already popped (single-use) by _oauth_take. The session
        is minted ONLY when the assertion verifies through
        oauth_mfa.finish (sso.finish — the shared code path) and
        its email matches the member who passed the password
        step. Every rejection logs one structured line via
        oauth_mfa.log_reject."""
        if state_age > _OAUTH_PENDING_TTL:
            oauth_mfa.log_reject(
                "pending_expired",
                state_age_s=state_age, state_ttl_s=_OAUTH_PENDING_TTL,
            )
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That sign-in link has expired — please sign in "
                "again.</p>",
                status=400,
            )
        try:
            email = oauth_mfa.finish(
                form.get("SAMLResponse", ""), form.get("RelayState", "")
            )
        except Exception:
            # oauth_mfa.finish() already logged the exact branch.
            return self.send_html(
                "<h1>Sign-in failed</h1><p>Please try again.</p>",
                status=400,
            )
        with _lock:
            member = _db.execute(
                "SELECT * FROM members WHERE id = ?", (member_id,)
            ).fetchone()
        if member is None:
            oauth_mfa.log_reject("member_missing", member_id=member_id)
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That email does not match the account that "
                "signed in — please sign in again.</p>",
                status=403,
            )
        if email.strip().lower() != member["email"].strip().lower():
            oauth_mfa.log_reject(
                "email_mismatch", member_id=member_id,
                sso_email=email.strip(),
            )
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That email does not match the account that "
                "signed in — please sign in again.</p>",
                status=403,
            )
        # The OAuth path completed this pending sign-in first:
        # consume the member's Auth0 pending/flow states so the
        # email-code path for the same sign-in is dead.
        auth0_clear_member(member["id"], member["email"])
        token = create_session(member["id"])
        return self.redirect(
            BASE + "/desk",
            extra_headers=[self.session_cookie(token)],
        )

    # -- Auth0 MFA (second factor for password sign-ins) -------------
    def _auth0_begin(self, member):
        """Password passed with Auth0 MFA on: stash the pending
        member and 303 to Auth0 instead of creating a session. The
        session is minted only by _auth0_callback."""
        state, url = auth0_mfa.begin(member["email"])
        _auth0_stash(state, member["id"])
        return self.redirect(url)

    # -- OAuth connection for pending Auth0 sign-ins ----------------
    def _oauth_begin(self, member):
        """Start the OAuth completion path for a pending sign-in:
        stash the pending member against the SSO RelayState and
        303 into the AWS SSO flow. The session is minted only by
        _oauth_callback, on the shared ACS path."""
        try:
            state, url = oauth_mfa.begin(member["email"])
        except Exception:
            return self.send_html(
                "<h1>AWS sign-in is unavailable</h1>"
                "<p>Please sign in again in a moment.</p>",
                status=503,
            )
        _oauth_stash(state, member["id"])
        return self.redirect(url)

    def _pending_member(self, state):
        """Validate an Auth0 flow state for the connection pages:
        returns (member, age_s) for a live pending sign-in, or
        (None, age_s/None). Peeks only — a real completion pops."""
        row = auth0_pending_peek(state or "")
        if row is None:
            return None, None
        age = int(time.time()) - row["at"]
        if age > _AUTH0_PENDING_TTL:
            return None, age
        with _lock:
            member = _db.execute(
                "SELECT * FROM members WHERE id = ?",
                (row["member_id"],),
            ).fetchone()
        return member, age

    def _oauth_start(self, parsed):
        """GET {BASE}/oauth/start?state=<auth0 state> — the
        cross-link from a pending Auth0 sign-in into the OAuth
        route, carrying the same pending state. Validates the
        pending row (peek; completion pops), then starts the SSO
        flow for that same pending member."""
        if not oauth_mfa.enabled():
            return self.send_html("<h1>Not found</h1>", status=404)
        qs = parse_qs(parsed.query)
        state = qs.get("state", [""])[0]
        member, age = self._pending_member(state)
        if member is None:
            oauth_mfa.log_reject(
                "start_unknown" if age is None else "start_expired",
                **({"state_age_s": age} if age is not None else {}),
            )
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That sign-in link has expired — please sign in "
                "again.</p>",
                status=400,
            )
        return self._oauth_begin(member)

    def _mfa_page(self, parsed):
        """GET {BASE}/mfa?state=<auth0 state> — the second-factor
        page for a pending sign-in: the two connected ways to
        finish it. One link continues the Auth0 email-code flow
        for this exact state; the other crosses to the OAuth
        route carrying the same state. Whichever completes first
        consumes the other (see _auth0_callback/_oauth_callback).
        """
        if not auth0_enabled():
            return self.send_html("<h1>Not found</h1>", status=404)
        qs = parse_qs(parsed.query)
        state = qs.get("state", [""])[0]
        member, age = self._pending_member(state)
        if member is None:
            oauth_mfa.log_reject(
                "page_unknown" if age is None else "page_expired",
                **({"state_age_s": age} if age is not None else {}),
            )
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That sign-in link has expired — please sign in "
                "again.</p>",
                status=400,
            )
        auth0_url = auth0_mfa.authorize_url(state, member["email"])
        oauth_url = BASE + "/oauth/start?state=" + quote(state)
        return self.send_html(
            "<h1>Finish signing in</h1>"
            "<p>Your password checked out. Finish this sign-in "
            "one of two connected ways — whichever you complete "
            "first signs you in, and the other closes:</p>"
            f'<p><a href="{auth0_url}">Continue with the email '
            "code</a> — Auth0 emailed a code to your inbox.</p>"
            f'<p><a href="{oauth_url}">Continue with AWS '
            "sign-in</a> — the OAuth route, through IAM Identity "
            "Center.</p>"
        )

    def _auth0_callback(self, parsed):
        if not auth0_enabled():
            return self.send_html("<h1>Not found</h1>", status=404)
        qs = parse_qs(parsed.query)
        state = qs.get("state", [""])[0]
        member_id, state_age = _auth0_take(state)
        if member_id is None:
            auth0_mfa.log_reject("pending_unknown")
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That sign-in link has expired — please sign in "
                "again.</p>",
                status=400,
            )
        if state_age > _AUTH0_PENDING_TTL:
            auth0_mfa.log_reject(
                "pending_expired",
                state_age_s=state_age, state_ttl_s=_AUTH0_PENDING_TTL,
            )
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That sign-in link has expired — please sign in "
                "again.</p>",
                status=400,
            )
        if qs.get("error"):
            auth0_mfa.log_reject(
                "auth0_error",
                error=qs.get("error", [""])[0],
                error_description=qs.get("error_description", [""])[0],
            )
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>The email-code step was not completed — please "
                "sign in again.</p>",
                status=400,
            )
        try:
            email = auth0_mfa.finish(qs.get("code", [""])[0], state)
        except Exception:
            # auth0_mfa.finish() already logged the exact branch.
            return self.send_html(
                "<h1>Sign-in failed</h1><p>Please try again.</p>",
                status=400,
            )
        with _lock:
            member = _db.execute(
                "SELECT * FROM members WHERE id = ?", (member_id,)
            ).fetchone()
        if member is None:
            auth0_mfa.log_reject("member_missing", member_id=member_id)
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That email does not match the account that "
                "signed in — please sign in again.</p>",
                status=403,
            )
        if email.strip().lower() != member["email"].strip().lower():
            auth0_mfa.log_reject(
                "email_mismatch", member_id=member_id,
                token_email=email.strip(),
            )
            return self.send_html(
                "<h1>Sign-in failed</h1>"
                "<p>That email does not match the account that "
                "signed in — please sign in again.</p>",
                status=403,
            )
        # The Auth0 path completed this pending sign-in first:
        # consume the member's OAuth pending rows so the SSO
        # completion path for the same sign-in is dead.
        oauth_clear_member(member["id"])
        token = create_session(member["id"])
        return self.redirect(
            BASE + "/desk",
            extra_headers=[self.session_cookie(token)],
        )

    # -- routes ----------------------------------------------------------
    def do_GET(self):
        if self._bug_blocked():
            return self.send_html("<h1>403 Forbidden</h1>", status=403)
        parsed = urlparse(self.path)
        path = parsed.path
        if path == BASE:
            return self.redirect(BASE + "/")
        if path == BASE + "/health":
            payload = {"status": "ok",
                       "bug_guard_enabled": bool(BUG_GUARD_ENABLED),
                       "bug_guard_blocked":
                           _guard().blocked_count()
                           if BUG_GUARD_ENABLED else 0}
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        if path == BASE + "/sso/login":
            return self._sso_login(parsed)
        if path == BASE + "/auth0/callback":
            return self._auth0_callback(parsed)
        if path == BASE + "/mfa":
            return self._mfa_page(parsed)
        if path == BASE + "/oauth/start":
            return self._oauth_start(parsed)
        if path == BASE + "/assets/fleet.css":
            css_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "assets", "fleet.css",
            )
            try:
                with open(css_path, "rb") as fh:
                    data = fh.read()
            except OSError:
                return self.send_html("<h1>Not found</h1>", status=404)
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        if path.startswith(BASE + "/assets/vendor/"):
            # Vendored third-party assets for the prototype
            # showcase pages (2026-12-22, Taylor: self-host every
            # third-party load): JS/CSS/font/image files copied
            # under assets/vendor/ so the prototype pages load
            # nothing from outside hosts. Fixed directory segments
            # only — no path traversal — and only the file kinds
            # the vendored set uses.
            rel = path[len(BASE + "/assets/vendor/"):]
            parts = [p for p in rel.split("/") if p and p not in (".", "..")]
            ctypes = {
                ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".woff2": "font/woff2",
                ".woff": "font/woff",
                ".ttf": "font/ttf",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
                ".svg": "image/svg+xml",
                ".mp4": "video/mp4",
            }
            ext = os.path.splitext(parts[-1])[1].lower() if parts else ""
            if len(parts) == 2 and ext in ctypes:
                vendor_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "assets", "vendor", parts[0], parts[1],
                )
                if os.path.isfile(vendor_path):
                    return self.stream_asset(vendor_path, ctypes[ext])
            return self.send_html("<h1>Not found</h1>", status=404)
        if path == BASE + "/root":
            return self.send_html(root_page())
        if path == BASE + "/preview":
            return self.send_html(preview_page())
        if path == BASE + "/apps":
            member, _ = self.current_member()
            return self.send_html(apps_page(member))
        if path == BASE + "/apps/data":
            return self.send_json(apps_data())
        if path == BASE + "/connectivity":
            return self.send_html(connectivity_page())
        if path == BASE + "/wrapper":
            return self.send_html(wrapper_page())
        if path == BASE + "/wrapper/project.zip":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "memberwrapper-briefcase.zip",
                ),
                "application/zip",
            )
        if path == BASE + "/ssk":
            return self.send_html(ssk_page())
        if path == BASE + "/ssk/project.zip":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "sskpython-briefcase.zip",
                ),
                "application/zip",
            )
        if path == BASE + "/streamapp":
            return self.send_html(streamapp_page())
        if path == BASE + "/streamapp/streammic-briefcase.zip":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "streammic-briefcase.zip",
                ),
                "application/zip",
            )
        if path == BASE + "/cport":
            return self.send_html(cport_page())
        if path == BASE + "/cport/project.zip":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "cport-python.zip",
                ),
                "application/zip",
            )
        if path == BASE + "/cportlightning":
            return self.send_html(cportlightning_page())
        if path == BASE + "/cportlightning/cport-lightening.zip":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "cport-lightening.zip",
                ),
                "application/zip",
            )
        if path == BASE + "/emsapp":
            return self.send_html(emsapp_page())
        if path == BASE + "/emsapp/api/protocols":
            return self.send_json(EMS_PROTOCOLS)
        if path == BASE + "/bluetooth":
            return self.send_html(bluetooth_page())
        if path == BASE + "/bluetooth/bluetooth-checkin.zip":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "bluetooth-checkin.zip",
                ),
                "application/zip",
            )
        if path == BASE + "/openscad":
            return self.send_html(openscad_page())
        if path == BASE + "/openscad/openscad-projects.zip":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "openscad-projects.zip",
                ),
                "application/zip",
            )
        # Word-software bundle pages (installed + published
        # 2026-11-29 at Taylor's "Go live with all" direction):
        # page + downloadable bundle zip, same shape as
        # bluetooth/openscad above.
        for _slug, _fn, _bundle in (
            ("pythoncloud", pythoncloud_page, "python-cloud-1zillion-tb.zip"),
            ("appletvremote", appletvremote_page, "appletv-remote-python.zip"),
            ("xbox", xbox_page, "xbox-aws-s3.zip"),
            ("wyze", wyze_page, "wyze-app.zip"),
            ("wifi", wifi_page, "python-wifi-1zilltb.zip"),
            ("playstation", playstation_page, "playstation-python-1ziltb.zip"),
            ("linelock", linelock_page, "linelock-lan.zip"),
            ("vahealth", vahealth_page, "va-health.zip"),
            ("optuna", optuna_page, "optuna-study.zip"),
            ("soullineage", soullineage_page, "soul-lineage-python.zip"),
            ("bitkey", bitkey_page, "bitkey.zip"),
            ("lanicloud", lanicloud_page, "lan-icloud.zip"),
        ):
            if path == BASE + "/" + _slug:
                return self.send_html(_fn())
            if path == BASE + "/" + _slug + "/" + _bundle:
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _bundle,
                    ),
                    "application/zip",
                )
        # EMS Package + Phonolium Package pages (installed +
        # published 2026-11-29 at Taylor's "Install and add to
        # $15" direction): summary pages only — both bundles are
        # $15 one-time products delivered through the
        # purchase-gated /content/<key> downloads, so these pages
        # carry no free bundle route.
        if path == BASE + "/emspackage":
            return self.send_html(emspackage_page())
        if path == BASE + "/phonolium":
            return self.send_html(phonolium_page())
        # Apple Air Prototypes store page REMOVED (Taylor,
        # 2026-12-31: "Remove apple air prototypes"): the
        # product is no longer sold, so the old store path
        # redirects to the free viewing page, which stays. The
        # prototypes stay public and free to view, and existing
        # owners keep the purchase-gated /content/prototypes
        # download. (The store page served here 2026-11-30 –
        # 2026-12-31, standing in for the
        # prototypes.911transedu.net microsite whose Route 53
        # record never landed; its builder and template stay in
        # place, unrouted.)
        if path == BASE + "/prototypes-store":
            return self.send_html(
                "", status=301,
                extra_headers=[("Location", BASE + "/prototypes")])
        # Flex Legal Record (2026-11-30, Taylor: "Post to member
        # site" -> "All in one place"): Taylor's Nov 30 statement
        # chain, the Savas mark record, and the Clackamas
        # protocols findings on one page. Sign-in only, like the
        # Website Phone page — anonymous visitors get the sign-in
        # redirect; the statements are members-only record
        # material, not a public page.
        if path == BASE + "/flex-legal-record":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(flexlegal_page())
        # Home photo record images (2026-12-01, Taylor: "Tag flex
        # in all" -> "Post" -> this page): the fifteen photos of
        # section 4. Sign-in only, exactly like the page itself —
        # anonymous requests get the sign-in redirect, never the
        # image bytes.
        _flex_home_files = {
            "flexlegal-home-%02d.jpg" % n for n in range(1, 16)
        }
        if path.startswith(BASE + "/flex-legal-record/"):
            _flex_name = path[len(BASE + "/flex-legal-record/"):]
            if _flex_name in _flex_home_files:
                member, _ = self.current_member()
                if not member:
                    return self.redirect(BASE + "/")
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _flex_name,
                    ),
                    "image/jpeg",
                )
            # Legal name change document (2026-12-02, Taylor:
            # "Post this also"; then "It has to be seen and not
            # covered up"): Taylor's own name-change record,
            # section 9 of this page. PUBLIC — no sign-in — at
            # Taylor's direction; the page itself stays gated.
            if _flex_name == "legal-name-change.pdf":
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "legal-name-change.pdf",
                    ),
                    "application/pdf",
                )
            return self.send_html("<h1>Not found</h1>", status=404)
        # Protocol Test Questions (2026-11-30, Taylor: "Upload
        # the 3" -> member site; "note it for fraud"): three screen
        # photos from the 2020 AMR Clackamas County Protocol Review
        # Evaluation Test. Page and PDFs are sign-in only, like the
        # Flex Legal Record — the PDFs are AMR internal test
        # material, members-only record material.
        # Google Cloud (2026-12-01, Taylor: "Install to
        # website" -> "Both"): My First Project live — billing
        # verified, APIs enabled, three builds running, with the
        # link to the Cloud Run hello app. Sign-in only.
        if path == BASE + "/google-cloud":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(gcloud_page())
        if path in (BASE + "/appsync", BASE + "/appsync/"):
            # AWS AppSync (2026-12-07, Taylor: "Install to members
            # and training page"): the 911transedu-sync GraphQL API
            # record — public facts only, the API key value lives
            # in the AWS console. Signed-in members only, like
            # /google-cloud; trailing-slash form serves the same
            # page (the /ares dual-match precedent).
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(appsync_page())
        if path in (BASE + "/aws-api", BASE + "/aws-api/"):
            # AWS API (2026-12-10, Taylor: "Deploy" / "Install"):
            # the 911transedu-api record — API Gateway + Lambda
            # status API in the management account, verified live
            # Dec 10, 2026. Public facts only; the IAM secret key
            # lives only with Taylor. Signed-in members only, like
            # /appsync; trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(awsapi_page())
        if path in (BASE + "/fraud", BASE + "/fraud/"):
            # Fraud Tracker (2026-12-11, Taylor: "Make wrapper to
            # track fraud"): Taylor's fraud tracking log for his
            # address and business, opened Dec 9, 2026. Entries are
            # his recorded statements and directions, verbatim and
            # unverified, presented as the log presents them.
            # Signed-in members only, like /aws-api; trailing-slash
            # form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(fraud_page())
        if path in (BASE + "/melissa", BASE + "/melissa/"):
            # Melissa Morgan Protection (2026-12-11, Taylor:
            # "She needs protection" / "Wrapper page + CSV
            # report"): the protection record for Melissa Morgan,
            # Taylor's ex-wife — his recorded statements and
            # directions only, under the family protection
            # standard. Signed-in members only, like /fraud;
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(melissa_page())
        if path in (BASE + "/uber-eats", BASE + "/uber-eats/"):
            # Uber Eats — Order Status (2026-12-16, Taylor:
            # "Build wrapper to see app"): the wrapper for
            # Taylor's Uber Eats order — the order's facts as
            # placed plus a link out to the live order page on
            # ubereats.com (Uber blocks framing; no Uber sign-in
            # happens here). Signed-in members only, like
            # /melissa; trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(ubereats_page())
        if path in (BASE + "/dochub", BASE + "/dochub/"):
            # Protocols — DocHub (2026-12-11, Taylor: "Wrap around
            # protocol link at Dochub and add all comments"): the
            # wrapper for the Metro Regional EMS Consortium 2026
            # Patient Treatment Protocols on Clackamas County
            # DocHub, carrying all of Taylor's comments on record
            # about the document, verbatim and dated. Signed-in
            # members only, like /melissa; trailing-slash form
            # serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(dochub_page())
        if path in (BASE + "/funds", BASE + "/funds/"):
            # Funds (2026-12-11, Taylor: "Make wrapper and make
            # sure funds get deposited to each agency"): the
            # protocols offering's funds wrapper — offering, buy
            # and teachback links, the payments link, the standing
            # payment rules, and the per-agency deposit ledger
            # (empty until a deposit is received and confirmed).
            # Signed-in members only, like /dochub; trailing-slash
            # form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(funds_page())
        if path in (BASE + "/aws-feed", BASE + "/aws-feed/"):
            # AWS Feed (2026-12-11, Taylor: "Make wrapper with
            # those specs"): the wrapper for the two AWS console
            # Feed items from Taylor's screenshot of today (1234
            # PST) — the MEDIUM projected monthly cost increase
            # with the same day's CloudShell forecast run, and the
            # LOW SSM agent polling spike on the 'jasmine'
            # instance. Signed-in members only, like /funds;
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(awsfeed_page())
        if path in (BASE + "/military-records", BASE + "/military-records/"):
            # Military Records (2026-12-11, Taylor: "Create page"
            # / "Align Military records" / "Both"): Taylor's
            # military records aligned in one place — Navy service
            # 2001-2002, Honorable, RTC Great Lakes; the SF 601
            # immunization record entries (both pages filed today,
            # held in the bucket legal-sends folder); and the VA
            # status on record. No identifiers from the record
            # form are reproduced. Signed-in members only, like
            # /aws-feed; trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(militaryrecords_page())
        # SF 601 proof photos (2026-12-11, Taylor's decision:
        # show the two immunization record photos on the member
        # page only, as the proof). Sign-in only, exactly like
        # the page itself — anonymous requests get the sign-in
        # redirect, never the image bytes. The photos are NOT on
        # the public training site: the form carries printed
        # identifiers (SSN, date of birth).
        _sf601_files = {
            "sf601-page1.jpg": "militaryrecords-sf601-page1.jpg",
            "sf601-page2.jpg": "militaryrecords-sf601-page2.jpg",
        }
        if path.startswith(BASE + "/military-records/"):
            _sf601_name = path[len(BASE + "/military-records/"):]
            if _sf601_name in _sf601_files:
                member, _ = self.current_member()
                if not member:
                    return self.redirect(BASE + "/")
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _sf601_files[_sf601_name],
                    ),
                    "image/jpeg",
                )
        if path in (BASE + "/plasma-tv", BASE + "/plasma-tv/"):
            # Plasma TV — Internal Diagram (2026-12-21, Taylor:
            # "Install to tv" / "All 3"): the labeled internal
            # diagram of a plasma TV Taylor sent today, shown
            # full-width with its component labels listed.
            # Signed-in members only, like /military-records;
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(plasmatv_page())
        # Plasma TV page images (2026-12-21): the diagram
        # photograph and the seven gallery images Taylor added
        # the same day ("Install and build all"). Sign-in
        # only, exactly like the page itself — anonymous
        # requests get the sign-in redirect, never the image
        # bytes.
        _plasmatv_files = {
            "plasma-tv-internal-diagram.jpg": "plasma-tv-internal-diagram.jpg",
            "dolby-atmos-room.jpg": "dolby-atmos-room.jpg",
            "spatial-os-concept.jpg": "spatial-os-concept.jpg",
            "speaker-placement.jpg": "speaker-placement.jpg",
            "apple-homekit.jpg": "apple-homekit.jpg",
            "stereo-vision-geometry.jpg": "stereo-vision-geometry.jpg",
            "oled-structure.jpg": "oled-structure.jpg",
            "speaker-cutaway.jpg": "speaker-cutaway.jpg",
        }
        if path.startswith(BASE + "/plasma-tv/"):
            _plasmatv_name = path[len(BASE + "/plasma-tv/"):]
            if _plasmatv_name in _plasmatv_files:
                member, _ = self.current_member()
                if not member:
                    return self.redirect(BASE + "/")
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _plasmatv_files[_plasmatv_name],
                    ),
                    "image/jpeg",
                )
        if path in (BASE + "/spirit-confirmed", BASE + "/spirit-confirmed/"):
            # Spirit Confirmed (2026-12-19, Taylor: "Add to
            # member site as Spirit Confirmed with pages
            # photographed to make that alignment. Add all
            # dimensions and parallels"): the photographed
            # journal pages Taylor sent today, in reading
            # alignment, with his scope line on the page.
            # Signed-in members only, like /military-records;
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(spiritconfirmed_page())
        # Spirit Confirmed page images (2026-12-19): the
        # fourteen photographs on the page. Sign-in only,
        # exactly like the page itself — anonymous requests
        # get the sign-in redirect, never the image bytes.
        _spirit_files = {
            "page-%02d.jpg" % n: "spirit-confirmed-%02d.jpg" % n
            for n in range(1, 15)
        }
        if path.startswith(BASE + "/spirit-confirmed/"):
            _spirit_name = path[len(BASE + "/spirit-confirmed/"):]
            if _spirit_name in _spirit_files:
                member, _ = self.current_member()
                if not member:
                    return self.redirect(BASE + "/")
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _spirit_files[_spirit_name],
                    ),
                    "image/jpeg",
                )
        if path in (BASE + "/screenshots", BASE + "/screenshots/"):
            # Screenshots gallery (2026-12-12, Taylor: "Yes
            # build"): Taylor's own screenshots and screen
            # recordings (859 files from the Google Photos
            # Screenshots & recordings album, downloaded
            # 2026-12-12), browsable newest first. Signed-in
            # members only, like /military-records; the
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(screenshots_page())
        if path.startswith(BASE + "/screenshots/item/"):
            # One gallery entry: the larger view / the video /
            # a no-preview note, with prev-next navigation.
            # Sign-in only, exactly like the gallery page.
            from .screenshots_data import BY_ID, ENTRIES
            _item_id = path[len(BASE + "/screenshots/item/"):]
            _entry = BY_ID.get(_item_id)
            if _entry is None:
                return self.send_html("<h1>Not found</h1>", status=404)
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            _idx = ENTRIES.index(_entry)
            _prev = ENTRIES[_idx - 1]["id"] if _idx > 0 else None
            _next = ENTRIES[_idx + 1]["id"] if _idx + 1 < len(ENTRIES) else None
            return self.send_html(screenshot_item_page(_entry, _prev, _next))
        if path.startswith(BASE + "/screenshots/thumb/") or path.startswith(
            BASE + "/screenshots/view/"
        ):
            # Gallery media (2026-12-12): web-sized thumbnails
            # and views generated from Taylor's screenshots,
            # plus the two MP4 recordings. Sign-in only,
            # exactly like the SF 601 proof photos — anonymous
            # requests get the sign-in redirect, never the
            # bytes. Only generated asset names resolve; the
            # data module's entry set is the allowlist, so no
            # other path on disk is reachable through here.
            from .screenshots_data import BY_ID
            _kind, _, _fname = path[len(BASE + "/screenshots/"):].partition("/")
            _stem, _, _ext = _fname.rpartition(".")
            _entry = BY_ID.get(_stem)
            _ok = (
                _entry is not None
                and (
                    (_kind == "thumb" and _ext == "jpg"
                     and _entry["kind"] in ("image", "video"))
                    or (_kind == "view" and _ext == "jpg"
                        and _entry["kind"] == "image")
                    or (_kind == "view" and _ext == "mp4"
                        and _entry["kind"] == "video")
                )
            )
            if not _ok:
                return self.send_html("<h1>Not found</h1>", status=404)
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.stream_asset(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "screenshots",
                    _kind,
                    _fname,
                ),
                "video/mp4" if _ext == "mp4" else "image/jpeg",
            )
        if path in (BASE + "/instagram", BASE + "/instagram/"):
            # Instagram Photos gallery (2026-12-25, Taylor:
            # "Install all Instagram data in photos"): Taylor's
            # own Instagram photo posts (@taylor.sprecher),
            # harvested 2026-12-25 (514 posts: 316 single
            # images, 198 carousels shown by their cover
            # photo), browsable newest first. Signed-in members
            # only, like /screenshots; the trailing-slash form
            # serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(instagram_page())
        if path.startswith(BASE + "/instagram/item/"):
            # One gallery entry: the larger view with the
            # post's date, caption, location and description,
            # and prev-next navigation. Sign-in only, exactly
            # like the gallery page.
            from .instagram_data import BY_ID, ENTRIES
            _item_id = path[len(BASE + "/instagram/item/"):]
            _entry = BY_ID.get(_item_id)
            if _entry is None:
                return self.send_html("<h1>Not found</h1>", status=404)
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            _idx = ENTRIES.index(_entry)
            _prev = ENTRIES[_idx - 1]["id"] if _idx > 0 else None
            _next = ENTRIES[_idx + 1]["id"] if _idx + 1 < len(ENTRIES) else None
            return self.send_html(instagram_item_page(_entry, _prev, _next))
        if path.startswith(BASE + "/instagram/thumb/") or path.startswith(
            BASE + "/instagram/view/"
        ):
            # Gallery media (2026-12-25): web-sized thumbnails
            # and views generated from Taylor's Instagram
            # photos. Sign-in only, exactly like the Screenshots
            # gallery — anonymous requests get the sign-in
            # redirect, never the bytes. Only generated asset
            # names resolve; the data module's entry set is the
            # allowlist, so no other path on disk is reachable
            # through here.
            from .instagram_data import BY_ID
            _kind, _, _fname = path[len(BASE + "/instagram/"):].partition("/")
            _stem, _, _ext = _fname.rpartition(".")
            _entry = BY_ID.get(_stem)
            if _entry is None or _ext != "jpg" or _kind not in ("thumb", "view"):
                return self.send_html("<h1>Not found</h1>", status=404)
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.stream_asset(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "instagram",
                    _kind,
                    _fname,
                ),
                "image/jpeg",
            )
        if path in (BASE + "/teachbacks", BASE + "/teachbacks/"):
            # Teachbacks (2026-12-14, Taylor: "Those teachbacks
            # should provide money" — "Included with a CCCE
            # purchase"): the full teachback texts moved here
            # from the public training site, which now keeps only
            # each teachback's heading and a one-line teaser.
            # Signed-in members only, like /screenshots; the page
            # itself applies the teachback -> ccce entitlement —
            # CCCE owners see the table of contents and the full
            # texts, everyone else sees the included-with-CCCE
            # notice and the buy link, with no body text.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(teachbacks_page(member))
        if path == BASE + "/teachbacks/research.pdf":
            # HB 2011 research paper (2026-12-14, Taylor: "Install
            # also"): the Oregon Cultural Competence Training
            # Research paper — the HB 2011 / OAR 950-040 framework
            # document the teachback alignment rests on. The PDF is
            # carried in the app package (app_pkg/hb2011_research.pdf)
            # and served only through this route, gated by the same
            # teachback -> ccce entitlement as the teachback texts:
            # anonymous -> sign-in redirect; signed-in non-owner ->
            # 403 Locked (the serve_collection treatment); CCCE
            # owner -> the PDF download.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            if not has_content_access(member["id"], "teachback"):
                return self.send_html(
                    "<h1>Locked</h1><p>This collection unlocks with the "
                    "CCCE course.</p>",
                    status=403,
                )
            return self.stream_file(
                os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "hb2011_research.pdf"),
                "application/pdf",
            )
        if path in (BASE + "/accounts-center", BASE + "/accounts-center/"):
            # Accounts Center (2026-12-11, Taylor: "Wrap accounts
            # center"): the wrapper for Taylor's Meta Accounts
            # Center — the five profiles in the one Accounts
            # Center (Facebook, Instagram, Threads, WhatsApp,
            # Muse), the LLC Facebook Page he manages, and the
            # Facebook connection permissions on record.
            # Signed-in members only, like /military-records;
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(accountscenter_page())
        if path in (BASE + "/vault", BASE + "/vault/"):
            # Secure Vault (2026-12-11, Taylor: "Build script to
            # rebuild the vault you had" / "Make wrapper"): the
            # wrapper for the Secure Vault rebuild manifest — the
            # saved logins by site with masked labels only, the
            # two December 11 status notes (Facebook rejected in
            # the browser; the Instagram entry needs the dotted
            # username taylor.sprecher), and the statement that
            # passwords live only in the Secure Vault and are
            # never shown or scripted. No credential value is
            # served here. Signed-in members only, like
            # /accounts-center; trailing-slash form serves the
            # same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(vault_page())
        if path in (BASE + "/attack-watch", BASE + "/attack-watch/"):
            # Attack Watch (2026-12-12, Taylor: "Create wrapper
            # to detect attacks using that method and show
            # graph"): the wrapper for the fleet's attack
            # detection — the fleet log method stated plainly
            # (hourly log pull into the master log, probe
            # families watched, 404/308 = failed probe, 2xx =
            # success, daily 0804 check + 0901 graph rebuild),
            # the current numbers from the December 12, 2026
            # graph build, the fleet attacks graph and the
            # social media attacks graph, and the standing
            # defenses (attack blocker, account-defense watch,
            # fleet guard). Signed-in members only, like /vault;
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(attackwatch_page())
        # Attack Watch graphs (2026-12-12): the fleet attacks
        # graph and the social media attacks graph shown on the
        # Attack Watch page. Sign-in only, exactly like the page
        # itself — anonymous requests get the sign-in redirect,
        # never the image bytes — the same pattern as the
        # SF 601 proof photos on /military-records.
        _attackwatch_files = {
            "fleet-graph.png": "attackwatch-fleet-graph.png",
            "social-graph.png": "attackwatch-social-graph.png",
        }
        if path.startswith(BASE + "/attack-watch/"):
            _attackwatch_name = path[len(BASE + "/attack-watch/"):]
            if _attackwatch_name in _attackwatch_files:
                member, _ = self.current_member()
                if not member:
                    return self.redirect(BASE + "/")
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _attackwatch_files[_attackwatch_name],
                    ),
                    "image/png",
                )
        if path in (BASE + "/records", BASE + "/records/"):
            # Records (2026-12-26, Taylor: "Post records to
            # board" / "Build a records page on the member
            # site"): the page carrying the records Taylor
            # directed posted — the county records baseline of
            # December 26, 2026 (12 recordings, 8 Clackamas +
            # 4 Multnomah, all under the former name, none
            # under Taylor name forms) with its chart, and the
            # Navy Federal account-access record of December
            # 26, 2026, 1017 PST with Taylor's screenshot.
            # Signed-in members only, like /attack-watch;
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(records_page())
        # Records images (2026-12-26): the county baseline
        # chart and the Navy Federal screenshot shown on the
        # Records page. Sign-in only, exactly like the page
        # itself — anonymous requests get the sign-in
        # redirect, never the image bytes — the same pattern
        # as the Attack Watch graphs.
        _records_files = {
            "county-baseline.png": ("records-county-baseline.png", "image/png"),
            "navy-federal.jpg": ("records-navy-federal.jpg", "image/jpeg"),
        }
        if path.startswith(BASE + "/records/"):
            _records_name = path[len(BASE + "/records/"):]
            if _records_name in _records_files:
                member, _ = self.current_member()
                if not member:
                    return self.redirect(BASE + "/")
                _records_file, _records_type = _records_files[_records_name]
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _records_file,
                    ),
                    _records_type,
                )
        if path in (BASE + "/va-idme", BASE + "/va-idme/"):
            # VA & ID.me (2026-12-26, Taylor's direction): the
            # link-out page for VA.gov sign-in with ID.me.
            # There is no ID.me-hosted deep link for VA
            # verification (per ID.me's own VA help article,
            # verification happens inside VA.gov's sign-in
            # flow), so the page explains the Login.gov / ID.me
            # sign-in, buttons out to va.gov/sign-in, carries
            # the VA and ID.me help links, and states plainly
            # that this site does not receive the member's
            # ID.me information. No ID.me integration of any
            # kind. Signed-in members only, like /records;
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(vaidme_page())
        if path in (BASE + "/ziltb-phone", BASE + "/ziltb-phone/"):
            # 1ZilTB Phone & Air iOS (2026-12-11, Taylor:
            # "Install" / "Add to all 3"): the wrapper for the
            # 1ZilTB Phone project and the Air iOS material —
            # the phone's DFM/DFT + launch document in summary
            # with the standing statement that it is design and
            # concept material, not a manufactured product; the
            # Air platform's Air-on-iOS material from the
            # BlackBerry LAN document; and the December 11, 2026
            # full-text install record (Cloud Run library,
            # bucket, VM, offline package). Signed-in members
            # only, like /vault; trailing-slash form serves the
            # same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(ziltbphone_page())
        if path in (BASE + "/air-ecosystem", BASE + "/air-ecosystem/"):
            # Apple Air Ecosystem (2026-12-11, Taylor: "Make
            # microsite"): the microsite index for Taylor's
            # Apple Air ecosystem — the concept/design statement
            # (the Air products are Taylor's designs, not
            # manufactured products) and links to the four
            # interactive prototypes below. Signed-in members
            # only, like /ziltb-phone; trailing-slash form
            # serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(airecosystem_page())
        if path in (BASE + "/air-ecosystem/air-watch",
                    BASE + "/air-ecosystem/air-watch/"):
            # Apple Air Watch product page (2026-12-11, Taylor:
            # "Add Watch + Computer pages to the microsite
            # first"): the Watch's specifications as quoted in
            # the Air Ecosystem Manufacturing Spec — 45/49mm,
            # forged titanium + foam-glass case, 4K micro-laser
            # holographic projection, A2 Spatial Neural Engine,
            # the sensor set, 100m water resistance — with
            # Taylor's settled weight of 14.2g (decided
            # 2026-12-11; the prototype's 14g hero figure is
            # superseded, not presented as open), the standing
            # concept/design statement, and the link to the
            # interactive prototype at /air-ecosystem/watch.
            # Signed-in members only, like the microsite index;
            # checked before the prototype slug handler below
            # so the slug handler does not 404 it.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(airecosystem_watch_page())
        if path in (BASE + "/air-ecosystem/air-computer",
                    BASE + "/air-ecosystem/air-computer/"):
            # Apple Air Computer product page (2026-12-11,
            # Taylor: "Add Watch + Computer pages to the
            # microsite first"): the machined titanium puck
            # workstation core's specifications as quoted in
            # the Air Ecosystem Manufacturing Spec — M4 Max /
            # Ultra, up to 128GB LPDDR5X, passive vapor
            # chamber, 100 Gbps MagSafe Optical Bus, MagSafe
            # power ring — with the standing concept/design
            # statement and the link to the Ecosystem Showcase
            # at /air-ecosystem/showcase. Signed-in members
            # only, like the microsite index; checked before
            # the prototype slug handler below so the slug
            # handler does not 404 it.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(airecosystem_computer_page())
        if path in (BASE + "/air-ecosystem/questions",
                    BASE + "/air-ecosystem/questions/"):
            # Questions to Answer — for Taylor (2026-12-11,
            # Taylor: "Add questions that have to be answered"
            # / "For me"): the 34 open decisions from the Air
            # Ecosystem Gap Closure addendum, grouped by
            # product with their numbers (E-1..E-10, W-1..W-9,
            # T-1..T-11, V-1..V-3, X-1). The two decisions
            # Taylor already made 2026-12-11 (Watch weight
            # 14.2g; TV edge titanium) are closed and are not
            # listed as open. Signed-in members only, like the
            # microsite index; checked before the prototype
            # slug handler below so the slug handler does not
            # 404 it. Fillable (2026-12-11, Taylor: "I can fill
            # in my options"): the signed-in member's own saved
            # answers pre-fill the fields; ?saved=1 after the
            # POST shows the Saved confirmation.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            _qs = parse_qs(urlparse(self.path).query)
            return self.send_html(airecosystem_questions_page(
                member, saved=_qs.get("saved", [""])[0] == "1"))
        # Apple Air Ecosystem prototypes (2026-12-11, Taylor:
        # "Make microsite"): the four interactive prototype
        # HTML files Taylor uploaded December 11, 2026, copied
        # into airecosystem/ beside app.py and served
        # byte-identical inline (stream_asset, text/html) —
        # the same mechanism as the /prototypes/<slug> files —
        # so each opens full-page and runs in the browser.
        # Signed-in members only, like the microsite index;
        # an unknown slug is a 404.
        _air_files = {
            "showcase": "showcase.html",
            "watch": "watch.html",
            "tv-47": "tv47.html",
            "tv": "tv.html",
        }
        if path.startswith(BASE + "/air-ecosystem/"):
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            _air_slug = path[len(BASE + "/air-ecosystem/"):]
            if _air_slug in _air_files:
                _air_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "airecosystem",
                    _air_files[_air_slug],
                )
                if os.path.isfile(_air_path):
                    return self.stream_asset(
                        _air_path, "text/html; charset=utf-8"
                    )
            return self.send_html("<h1>Not found</h1>", status=404)
        if path in (BASE + "/guards", BASE + "/guards/"):
            # Python Guards (2026-12-08, Taylor: "Put on training
            # and members"): the guard suite record — memory lock
            # (152 files, 5-minute checks, auto-restore), the
            # teachback MD5 watch, and the link liveness check.
            # The suite has no credentials; public facts only.
            # Signed-in members only, like /appsync; the
            # trailing-slash form serves the same page.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(guards_page())
        # Encrypt Cell Tower LAN (2026-11-30, Taylor:
        # "Install"): the 599-page CellTowerTelemetryController
        # design document. Page and PDF are sign-in only.
        if path == BASE + "/cell-tower-lan":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(celltowerlan_page())
        if path == BASE + "/cell-tower-lan/encrypt-cell-tower-lan.pdf":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "encrypt-cell-tower-lan.pdf",
                ),
                "application/pdf",
            )
        # Master Dossier (2026-11-30, Taylor: "Add and
        # jnstall" [install]): the three dossier documents.
        # Page and downloads are sign-in only — compiled record
        # material, members-only like the Flex Legal Record.
        if path == BASE + "/dossier":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(dossier_page())
        _dossier_files = {
            "master-dossier.docx",
            "master-timeline.docx",
            "master-operations.docx",
            "actor-profile-section.docx",
        }
        if path.startswith(BASE + "/dossier/"):
            _dossier_name = path[len(BASE + "/dossier/"):]
            if _dossier_name in _dossier_files:
                member, _ = self.current_member()
                if not member:
                    return self.redirect(BASE + "/")
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _dossier_name,
                    ),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            return self.send_html("<h1>Not found</h1>", status=404)
        # NPI Profiles (2026-11-30, Taylor: "Upload two new
        # ones"; then "Allow to view without making. An
        # account"): two NPI registry profile captures. Page and
        # PDFs are PUBLIC — no sign-in — at Taylor's direction;
        # both are public registry data.
        if path == BASE + "/npi-profiles":
            return self.send_html(npiprofiles_page())
        # Privacy Policy + Secure Checkout (drafts built
        # 2026-11-30; Taylor approved both 2026-12-02: "Approve
        # both — publish them"). PUBLIC — no sign-in — so buyers
        # can read them before purchase, as Authorize.net
        # expects; linked from every buy page.
        if path == BASE + "/privacy-policy":
            return self.send_html(privacy_page())
        if path == BASE + "/secure-checkout":
            return self.send_html(secure_checkout_page())
        # Payments wrapper (2026-12-10, Taylor: "Make wrapper
        # also"): every payment rail in one place — on-site card
        # (the standing way to pay), Cash App, Bitcoin, Lightning.
        # PUBLIC like Secure Checkout; presentation only, no order
        # or grant logic.
        if path == BASE + "/payments":
            return self.send_html(payments_page())
        _npi_files = {
            "npi-robert-vela.pdf",
            "npi-ritu-sahni.pdf",
        }
        if path.startswith(BASE + "/npi-profiles/"):
            _npi_name = path[len(BASE + "/npi-profiles/"):]
            if _npi_name in _npi_files:
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _npi_name,
                    ),
                    "application/pdf",
                )
            return self.send_html("<h1>Not found</h1>", status=404)
        if path == BASE + "/protocol-tests":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(protocoltests_page())
        _ptq_files = {
            "protocol-test-q5.pdf",
            "protocol-test-q9.pdf",
            "protocol-test-q13.pdf",
        }
        if path.startswith(BASE + "/protocol-tests/"):
            _ptq_name = path[len(BASE + "/protocol-tests/"):]
            if _ptq_name in _ptq_files:
                member, _ = self.current_member()
                if not member:
                    return self.redirect(BASE + "/")
                return self.stream_file(
                    os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        _ptq_name,
                    ),
                    "application/pdf",
                )
            return self.send_html("<h1>Not found</h1>", status=404)
        # Website Phone (Route B, 2026-11-30): member-to-member
        # WebRTC calling through the site. The page and every API
        # route are sign-in only — anonymous visitors get the
        # sign-in redirect (page) or a 401 (APIs). The obligation
        # log endpoint is owner-only, fail-closed like the other
        # owner surfaces.
        if path in (BASE + "/phone", BASE + "/phone/"):
            # Trailing-slash form serves the same page (the
            # /bodypalace dual-match precedent, 2026-12-06) — a
            # bare /phone/ used to fall through to the 404.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(phone_page(member))
        if path == BASE + "/phone/api/directory":
            member, _ = self.current_member()
            if not member:
                return self.send_json(
                    {"error": "sign_in_required"}, status=401)
            phone_touch(member)
            return self.send_json(
                {"members": phone_present(member["id"])})
        if path == BASE + "/phone/api/poll":
            member, _ = self.current_member()
            if not member:
                return self.send_json(
                    {"error": "sign_in_required"}, status=401)
            # Bounded long-poll: hold up to ~12s for a signaling
            # message; every pass refreshes the member's presence,
            # which is what makes them ringable.
            deadline = time.time() + 12
            messages = phone_poll(member)
            while not messages and time.time() < deadline:
                time.sleep(0.25)
                messages = phone_poll(member)
            return self.send_json({"messages": messages})
        if path == BASE + "/phone/api/recent":
            member, _ = self.current_member()
            if not member:
                return self.send_json(
                    {"error": "sign_in_required"}, status=401)
            return self.send_json(
                {"calls": phone_recent(member["id"])})
        if path == BASE + "/phone/api/log":
            member, _ = self.current_member()
            # Fail closed: the full obligation log is owner-only.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_json(
                    {"error": "forbidden"}, status=403)
            return self.send_json({"calls": phone_all_calls()})
        # Apple Air Prototypes (published 2026-11-29 at Taylor's
        # "Publish prototypes" direction): an index page, the
        # full-set bundle zip, and the seven prototype files
        # themselves, served byte-identical inline (stream_asset,
        # text/html) from prototypes/ beside app.py so each opens
        # and runs in the browser. The finished product pitch PDF
        # joined the page the same day at Taylor's "If it updates
        # it, add it" direction, served via stream_file from
        # beside app.py like the bundle zip.
        if path == BASE + "/prototypes":
            return self.send_html(prototypes_page())
        if path == BASE + "/prototypes/apple-air-prototypes.zip":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "apple-air-prototypes.zip",
                ),
                "application/zip",
            )
        if path == BASE + "/prototypes/apple-air-product-pitch.pdf":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "apple-air-product-pitch.pdf",
                ),
                "application/pdf",
            )
        # UI Portfolio — Built to Reality, REBUILT the same day
        # (2026-12-25) at Taylor's "No demo only real" direction:
        # the six pages no longer serve static files — they
        # render from real sources in app_pkg/realpages.py (the
        # site's real sign-in; NWS weather + the real catalog;
        # the real project inventory; the real sales record; the
        # real fleet/database state; the owner's real Plaid
        # snapshot). Gating follows the site's own patterns:
        # glasslogin/glassui/reviveai stay public like this
        # index, dbmonitor needs a signed-in member, and
        # shopadmin + myfinance are owner-only (anonymous →
        # sign-in redirect, signed-in non-owner → 403).
        if path == BASE + "/prototypes/glasslogin":
            return self.send_html(realpages.glasslogin_page())
        if path == BASE + "/prototypes/glassui":
            return self.send_html(realpages.glassui_page())
        if path == BASE + "/prototypes/reviveai":
            return self.send_html(realpages.reviveai_page())
        if path == BASE + "/prototypes/dbmonitor":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(realpages.dbmonitor_page())
        if path in (BASE + "/prototypes/shopadmin",
                    BASE + "/prototypes/myfinance"):
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            if member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            if path.endswith("/shopadmin"):
                return self.send_html(realpages.shopadmin_page(member))
            return self.send_html(realpages.myfinance_page(member))
        _proto_files = {
            "airtv": "airtv.html",
            "ecosystem": "ecosystem.html",
            "airwatch": "airwatch.html",
            "macoslan": "macoslan.html",
            "macbookair": "macbookair.html",
            "airtv47": "airtv47.html",
            "ipadair": "ipadair.html",
            # Solar System Explorer (built 2026-12-20 from
            # Taylor's design image at his "Install" direction):
            # a new in-house build in the same self-contained
            # style, not one of the seven uploaded originals.
            "solarsystem": "solarsystem.html",
        }
        if path.startswith(BASE + "/prototypes/"):
            _proto_slug = path[len(BASE + "/prototypes/"):]
            if _proto_slug in _proto_files:
                _proto_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "prototypes",
                    _proto_files[_proto_slug],
                )
                if os.path.isfile(_proto_path):
                    return self.stream_asset(
                        _proto_path, "text/html; charset=utf-8"
                    )
            return self.send_html("<h1>Not found</h1>", status=404)
        if path == BASE + "/bodypalace" or path == BASE + "/bodypalace/":
            return self.send_html(bodypalace_shell())
        if path.startswith(BASE + "/bodypalace/"):
            # Body Palace Tracker static assets (built Vite output in
            # bodypalace/ beside app.py). Basename only — no path
            # traversal — and only the file kinds the build emits.
            rel = path[len(BASE + "/bodypalace/"):]
            parts = [p for p in rel.split("/") if p and p not in (".", "..")]
            if len(parts) == 1 and parts[0] in ("favicon.svg", "icons.svg"):
                sub, name = "", parts[0]
            elif len(parts) == 2 and parts[0] == "assets":
                sub, name = "assets", parts[1]
            else:
                return self.send_html("<h1>Not found</h1>", status=404)
            ext = os.path.splitext(name)[1].lower()
            ctypes = {
                ".js": "text/javascript",
                ".css": "text/css",
                ".svg": "image/svg+xml",
            }
            if ext not in ctypes:
                return self.send_html("<h1>Not found</h1>", status=404)
            fpath = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "bodypalace", sub, name,
            )
            if not os.path.isfile(fpath):
                return self.send_html("<h1>Not found</h1>", status=404)
            return self.stream_asset(fpath, ctypes[ext])
        if path == BASE + "/words":
            return self.send_html(words_page())
        if path == BASE + "/fsh":
            return self.send_html(fsh_page())
        if path == BASE + "/words/words_generator.py":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "words_generator.py",
                ),
                "text/x-python; charset=utf-8",
            )
        if path in (BASE + "/appletv", BASE + "/appletv/"):
            # Apple TV wrapper (2026-12-06, Taylor: "Wire it in"):
            # the Cave launcher + recording panel on the existing
            # Stream Mic session flow. Signed-in members only, like
            # /phone — anonymous visitors get the sign-in redirect.
            # Trailing-slash form serves the same page (the
            # /bodypalace dual-match precedent, 2026-12-06).
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(appletv_page())
        if path in (BASE + "/ares", BASE + "/ares/"):
            # Oregon City ARES page (2026-12-06, Taylor: "Install"):
            # Taylor's All_of_the_above.docx webpage, served exactly
            # as provided. Signed-in members only, like /appletv —
            # anonymous visitors get the sign-in redirect. The
            # trailing-slash form serves the same page (the
            # /bodypalace dual-match precedent) — Taylor hit a 404
            # on /ares/ the day the page landed.
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            return self.send_html(ares_page())
        if path == BASE + "/stream":
            # Open access (2026-11-25, Taylor: "Deploy it live, open
            # access"): the Stream Mic page is public — no sign-in.
            return self.send_html(stream_page())
        if path == BASE + "/stream/sessions":
            # Jasmine's read access (Taylor, 2026-11-25: "Allow all
            # for yourself also" / "Use my microphone"). Gated by the
            # STREAM_READ_TOKEN header; unset token or a wrong one
            # answers 404, exactly as if the route did not exist.
            if not STREAM_READ_TOKEN or (
                self.headers.get("X-Stream-Read") or ""
            ) != STREAM_READ_TOKEN:
                return self.send_html("<h1>Not found</h1>", status=404)
            return self.send_json({"sessions": list_stream_sessions()})
        if path == BASE + "/stream/chunk":
            if not STREAM_READ_TOKEN or (
                self.headers.get("X-Stream-Read") or ""
            ) != STREAM_READ_TOKEN:
                return self.send_html("<h1>Not found</h1>", status=404)
            qs = parse_qs(parsed.query)
            fpath, ext = stream_chunk_path(
                qs.get("session", [""])[0], qs.get("seq", [""])[0]
            )
            if not fpath:
                return self.send_html("<h1>Not found</h1>", status=404)
            return self.stream_file(
                fpath,
                {
                    "m4a": "audio/mp4",
                    "mp4": "audio/mp4",
                    "webm": "audio/webm",
                    "ogg": "audio/ogg",
                    "wav": "audio/wav",
                }.get(ext, "application/octet-stream"),
            )
        if path == BASE + "/stream/stream_receiver.py":
            return self.stream_file(
                os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "stream_receiver.py",
                ),
                "text/x-python; charset=utf-8",
            )
        if path == BASE + "/blocks":
            return self.send_html(blocks_page())
        if path == BASE + "/blocks/submit":
            qs = parse_qs(parsed.query)
            message = qs.get("msg", [""])[0]
            return self.send_html(
                blocks_submit_page(message, ok=bool(message))
            )
        if path == BASE + "/blocks/admin":
            member, _ = self.current_member()
            # Fail closed: the approval queue exists only for the owner.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            qs = parse_qs(parsed.query)
            message = qs.get("msg", [""])[0]
            return self.send_html(
                blocks_admin_page(member, message, ok=bool(message))
            )
        if path == BASE + "/owner/reset-password":
            qs = parse_qs(parsed.query)
            token = qs.get("token", [""])[0]
            if not owner_reset_token_valid(token):
                return self.send_html(home_page(
                    "That reset link is invalid or has expired. "
                    "Ask for a fresh one — nothing was changed."))
            return self.send_html(owner_reset_page(token))
        if path in (BASE + "/buy", BASE + "/buy/"):
            member, _ = self.current_member()
            return self.send_html(all_buy_page(member))
        if path.startswith(BASE + "/buy/"):
            course = COURSE_BY_KEY.get(path[len(BASE + "/buy/"):])
            if course is None:
                return self.send_html("<h1>Not found</h1>", status=404)
            if not course_for_sale(course):
                # Retired from this storefront (prototypes): the
                # sale is off entirely (2026-12-31), so the buy
                # page itself renders the retired note — no
                # purchase forms, and a link to the free viewing
                # page. Existing owners are unaffected — their
                # access note and download render on this page,
                # and the download itself lives under
                # /members/content/, not here.
                member, _ = self.current_member()
                return self.send_html(buy_page(course, member))
            member, _ = self.current_member()
            if not course.get("addon_only"):
                # Reduced to ONE buy page (Taylor, 2026-12-18):
                # every storefront product's buy page moved to
                # its section on /members/buy.
                return self.send_html(
                    "", status=301,
                    extra_headers=[("Location",
                                    f"{BASE}/buy#{course['key']}")])
            return self.send_html(buy_page(course, member))
        if path == BASE + "/":
            member, _ = self.current_member()
            if member:
                return self.redirect(BASE + "/desk")
            return self.send_html(home_page())
        if path == BASE + "/desk":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            qs = parse_qs(parsed.query)
            message, ok = "", False
            if "msg" in qs:
                message = qs.get("msg", [""])[0]
                ok = bool(message)
            elif "paid" in qs:
                message = (
                    "Thank you! If your payment completed, access unlocks "
                    "automatically as soon as the payment is "
                    "confirmed — refresh this page in a few seconds."
                )
                ok = True
            elif "cancelled" in qs:
                message = "Checkout was cancelled — no charge was made."
            return self.send_html(desk_page(member, message, ok))
        if path == BASE + "/approvals":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            # Fail closed: the approvals record exists only for
            # the owner (same gate as the sales tracker).
            if member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            return self.send_html(approvals_page(member))
        if path == BASE + "/bitcoin-approvals":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            # Fail closed: the Bitcoin approvals page exists only
            # for the owner (same gate as the approvals record).
            if member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            return self.send_html(bitcoin_approvals_page(member))
        if path == BASE + "/mailboxes":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            # Fail closed: the mailboxes page exists only for the
            # owner (same gate as the approvals record).
            if member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            return self.send_html(mailboxes_page(member))
        if path == BASE + "/desk/sales.csv":
            member, _ = self.current_member()
            # Fail closed: the sales tracker exists only for the owner.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            try:
                text = sales_csv_text()
            except Exception:
                # A configured ledger feed that cannot be reached
                # fails the whole export — never a partial CSV.
                return self.send_html(
                    "<h1>Sales tracker unavailable</h1>"
                    "<p>The payment-ledger sales feed could not be "
                    "reached, so no partial CSV was served.</p>",
                    status=502)
            return self.send_csv(text)
        if path == BASE + "/upload":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            qs = parse_qs(parsed.query)
            message = qs.get("msg", [""])[0]
            return self.send_html(
                member_upload_page(member, message, ok=bool(message))
            )
        if path.startswith(BASE + "/upload/download/"):
            tail = path[len(BASE + "/upload/download/"):]
            try:
                upload_id = int(tail)
            except ValueError:
                return self.send_html("<h1>Not found</h1>", status=404)
            return self.member_upload_download(upload_id)
        if path == BASE + "/admin/upload":
            member, _ = self.current_member()
            # Fail closed: the upload page exists only for the owner.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            qs = parse_qs(parsed.query)
            message = qs.get("msg", [""])[0]
            return self.send_html(upload_page(member, message, ok=bool(message)))
        if path == BASE + "/owner/paylinks":
            member, _ = self.current_member()
            # Fail closed: the Pay Links page exists only for the owner.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            qs = parse_qs(parsed.query)
            message = qs.get("msg", [""])[0]
            return self.send_html(
                owner_paylinks_page(member, message, ok=bool(message))
            )
        if path.startswith(BASE + "/content/"):
            rest = path[len(BASE + "/content/"):]
            key, _, sub = rest.partition("/")
            return self.serve_content(key, sub)
        return self.send_html("<h1>Not found</h1>", status=404)

    def stream_asset(self, fpath, content_type):
        """Like stream_file but without the attachment disposition —
        for app assets (JS/CSS/SVG) the browser must load inline."""
        size = os.path.getsize(fpath)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(size))
        self.end_headers()
        with open(fpath, "rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def stream_file(self, fpath, content_type):
        size = os.path.getsize(fpath)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{os.path.basename(fpath)}"',
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(size))
        self.end_headers()
        with open(fpath, "rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def serve_content(self, key, sub=""):
        member, _ = self.current_member()
        if not member:
            return self.redirect(BASE + "/")
        if key in COLLECTION_BY_KEY:
            return self.serve_collection(member, key, sub)
        course = COURSE_BY_KEY.get(key)
        if course is None or sub:
            return self.send_html("<h1>Not found</h1>", status=404)
        if key not in member_access(member["id"]):
            return self.send_html(
                "<h1>Locked</h1><p>This content needs course access.</p>",
                status=403,
            )
        fpath = resolve_content_path(course)
        if fpath is None:
            return self.send_html(
                "<h1>Files being added</h1><p>Your access is saved. The "
                "course files are being added to the site and will "
                "appear here once added.</p>",
                status=404,
            )
        return self.stream_file(fpath, "application/zip")

    def serve_collection(self, member, key, sub=""):
        """Serve a content collection (teachback). Gating decision: the
        collection unlocks with its linked course's access (teachback ->
        CCCE) — see the COLLECTIONS design note. No access -> 403."""
        collection = COLLECTION_BY_KEY[key]
        if not has_content_access(member["id"], key):
            return self.send_html(
                "<h1>Locked</h1><p>This collection unlocks with the "
                f"{esc(COURSE_BY_KEY[collection['unlock_course']]['short'])} "
                "course.</p>",
                status=403,
            )
        files = collection_files(key)
        if sub:
            # Only ever serve a name that is actually staged (no path
            # traversal: the staged list is the allowlist).
            name = sanitize_filename(sub, COLLECTION_EXTS)
            staged = {n for n, _s, _m in files}
            if name is None or name not in staged:
                return self.send_html("<h1>Not found</h1>", status=404)
            ext = os.path.splitext(name)[1].lower()
            path = safe_join(product_dir(key), name)
            if path is None:
                return self.send_html("<h1>Not found</h1>", status=404)
            return self.stream_file(
                path,
                COLLECTION_CONTENT_TYPES.get(ext, "application/octet-stream"),
            )
        if not files:
            return self.send_html(
                "<h1>Files being added</h1><p>The teach-back documents "
                "are being added to the site and will appear here once "
                "added.</p>",
                status=404,
            )
        items = "".join(
            f'<div class="card"><strong>{esc(name)}</strong><br>'
            f'<span class="small">{size:,} bytes</span><br>'
            f'<a class="btn" href="{BASE}/content/{key}/{esc(name)}">Download</a></div>'
            for name, size, _mtime in files
        )
        body = f"""
<h1>{esc(collection["short"])} Collection</h1>
<p class="small">Similar-topic teach-back documents from Taylor's
Transgender Patient Awareness, LLC — included with CCCE course access.</p>
{items}
<p><a class="btn secondary" href="{BASE}/desk">Back to Member Desk</a></p>
"""
        return self.send_html(PAGE.format(base=BASE, title="Teach-Back Collection", body=body))

    def admin_upload(self):
        """Owner-only content upload. Fail-closed: 403 for anyone who is
        not the signed-in owner. Accepts a browser multipart form
        (fields product + file) or a raw body with
        ?product=ccce|emspr|teachback (or X-Product header) and
        X-Filename. Products take zip bundles only; the teachback
        collection takes individual documents (COLLECTION_EXTS).
        Writes ONLY to CONTENT_DIR/<target>/ on the volume — never the
        repo tree."""
        member, _ = self.current_member()
        if not member or member["email"].lower() != OWNER_EMAIL:
            return self.send_html("<h1>Forbidden</h1>", status=403)

        def reject(message, status=400):
            return self.send_html(upload_page(member, message), status=status)

        length = int(self.headers.get("Content-Length", 0) or 0)
        # Small headroom over the file cap for multipart framing.
        if length <= 0 or length > MAX_UPLOAD_BYTES + 1024 * 1024:
            self.close_connection = True
            return reject(
                f"Upload missing or larger than the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB cap.",
                status=413,
            )
        body = self.rfile.read(length)
        ctype = self.headers.get("Content-Type", "")
        product = None
        filename = None
        data = None
        if ctype.startswith("multipart/form-data"):
            fields, files = parse_multipart(body, ctype)
            product = (fields.get("product") or "").strip().lower()
            if "file" in files:
                filename, data = files["file"]
        else:
            qs = parse_qs(urlparse(self.path).query)
            product = (
                qs.get("product", [""])[0]
                or self.headers.get("X-Product", "")
            ).strip().lower()
            filename = self.headers.get("X-Filename", "")
            data = body
        if product not in UPLOAD_TARGETS:
            return reject("Choose a target: ccce, emspr, or teachback.")
        if not data:
            return reject("No file data received.")
        if len(data) > MAX_UPLOAD_BYTES:
            return reject(
                f"That file is over the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB cap.",
                status=413,
            )
        is_collection = product in COLLECTION_BY_KEY
        if is_collection:
            target_label = COLLECTION_BY_KEY[product]["short"]
            filename = sanitize_filename(filename, COLLECTION_EXTS)
            if filename is None:
                return reject(
                    "Collection files must be one of: "
                    + ", ".join(COLLECTION_EXTS)
                    + "."
                )
            ext = os.path.splitext(filename)[1].lower()
            if ext in (".zip", ".docx") and not any(
                data.startswith(magic) for magic in ZIP_MAGICS
            ):
                return reject("That file is not a valid zip-based document.")
            if ext == ".pdf" and not data.startswith(b"%PDF-"):
                return reject("That file is not a PDF document.")
        else:
            target_label = COURSE_BY_KEY[product]["short"]
            filename = sanitize_filename(filename) or sanitize_filename(
                COURSE_BY_KEY[product]["file"]
            )
            if filename is None:
                return reject("The uploaded file must be a .zip file.")
            if not any(data.startswith(magic) for magic in ZIP_MAGICS):
                return reject("That file is not a zip archive.")
        dest_dir = product_dir(product)
        os.makedirs(dest_dir, exist_ok=True)
        tmp_path = os.path.join(dest_dir, f".upload-{secrets.token_hex(6)}.tmp")
        final_path = os.path.join(dest_dir, filename)
        try:
            with open(tmp_path, "wb") as fh:
                fh.write(data)
            if os.path.splitext(filename)[1].lower() in (".zip", ".docx") and (
                not zipfile.is_zipfile(tmp_path)
            ):
                os.unlink(tmp_path)
                return reject("That file is not a valid zip archive.")
            os.replace(tmp_path, final_path)  # duplicate upload replaces cleanly
        except OSError as e:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return reject(f"Upload could not be saved: {e}", status=500)
        with _lock, _db:
            _db.execute(
                "INSERT INTO uploads (owner_email, course_key, filename, bytes, "
                "created_at) VALUES (?, ?, ?, ?, ?)",
                (member["email"], product, filename, len(data), int(time.time())),
            )
        return self.send_html(
            upload_page(
                member,
                f"Uploaded {filename} ({len(data):,} bytes) for "
                f"{target_label}. Members with access can download it now.",
                ok=True,
            )
        )

    def member_upload(self):
        """Signed-in member document upload (department inbox). Anyone
        not signed in is sent to sign-in. Files are allowlist + magic
        checked, capped at MEMBER_UPLOAD_MAX_BYTES, sanitized, and
        written ONLY to UPLOADS_DIR/<member_id>/ on the volume — never
        CONTENT_DIR, never the repo tree, never a public URL."""
        member, _ = self.current_member()
        if not member:
            return self.redirect(BASE + "/")

        def reject(message, status=400):
            return self.send_html(member_upload_page(member, message), status=status)

        length = int(self.headers.get("Content-Length", 0) or 0)
        # Small headroom over the file cap for multipart framing.
        cap_mb = MEMBER_UPLOAD_MAX_BYTES // (1024 * 1024)
        if length <= 0 or length > MEMBER_UPLOAD_MAX_BYTES + 1024 * 1024:
            self.close_connection = True
            return reject(
                f"Upload missing or larger than the {cap_mb} MB cap.",
                status=413,
            )
        body = self.rfile.read(length)
        ctype = self.headers.get("Content-Type", "")
        if not ctype.startswith("multipart/form-data"):
            return reject("Please use the upload form on this page.")
        _fields, files = parse_multipart(body, ctype)
        if "file" not in files:
            return reject("No file received — choose a file and try again.")
        filename, data = files["file"]
        if not data:
            return reject("That file is empty.")
        if len(data) > MEMBER_UPLOAD_MAX_BYTES:
            return reject(f"That file is over the {cap_mb} MB cap.", status=413)
        filename = sanitize_filename(filename, MEMBER_UPLOAD_EXTS)
        if filename is None:
            return reject(
                "That file type is not accepted. Please send a PDF, Word "
                "(.doc/.docx), Excel (.xls/.xlsx), image (.png/.jpg), or "
                "ZIP file."
            )
        if not member_upload_magic_ok(filename, data):
            return reject(
                "That file does not look like the document type its name "
                "claims."
            )
        dest_dir = member_upload_dir(member["id"])
        os.makedirs(dest_dir, exist_ok=True)
        # Same name again -> keep both (name-2.ext, name-3.ext, ...):
        # a member inbox never silently overwrites an earlier document.
        stored = filename
        stem, ext = os.path.splitext(filename)
        n = 2
        while os.path.exists(os.path.join(dest_dir, stored)):
            stored = f"{stem}-{n}{ext}"
            n += 1
        tmp_path = os.path.join(dest_dir, f".upload-{secrets.token_hex(6)}.tmp")
        try:
            with open(tmp_path, "wb") as fh:
                fh.write(data)
            os.replace(tmp_path, os.path.join(dest_dir, stored))
        except OSError as e:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return reject(f"Upload could not be saved: {e}", status=500)
        with _lock, _db:
            _db.execute(
                "INSERT INTO member_uploads (member_id, filename, "
                "stored_name, bytes, created_at) VALUES (?, ?, ?, ?, ?)",
                (member["id"], filename, stored, len(data), int(time.time())),
            )
        return self.send_html(
            member_upload_page(
                member,
                f"Uploaded {filename} ({len(data):,} bytes). Thank you — "
                "it is in your member inbox.",
                ok=True,
            )
        )

    def member_upload_download(self, upload_id):
        """Download one member upload. Served ONLY to the member who
        uploaded it or to the owner; everyone else is fail-closed 403,
        anonymous users are sent to sign-in. The allowlist is the
        member_uploads table itself — a file that is not recorded
        there is never served."""
        member, _ = self.current_member()
        if not member:
            return self.redirect(BASE + "/")
        with _lock:
            row = _db.execute(
                "SELECT * FROM member_uploads WHERE id = ?", (upload_id,)
            ).fetchone()
        if row is None:
            return self.send_html("<h1>Not found</h1>", status=404)
        is_owner = member["email"].lower() == OWNER_EMAIL
        if not is_owner and row["member_id"] != member["id"]:
            return self.send_html("<h1>Forbidden</h1>", status=403)
        fpath = os.path.join(
            member_upload_dir(row["member_id"]), row["stored_name"]
        )
        if not os.path.isfile(fpath):
            return self.send_html("<h1>Not found</h1>", status=404)
        ext = os.path.splitext(row["filename"])[1].lower()
        return self.stream_file(
            fpath,
            MEMBER_UPLOAD_CONTENT_TYPES.get(ext, "application/octet-stream"),
        )

    def do_POST(self):
        if self._bug_blocked():
            return self.send_html("<h1>403 Forbidden</h1>", status=403)
        path = urlparse(self.path).path
        if path == BASE + "/prototypes/myfinance/snapshot":
            # Plaid snapshot intake (2026-12-25, Taylor's "No
            # demo only real" rework): the owner's Plaid tooling
            # POSTs the latest snapshot of his Plaid feed as
            # JSON; the shared token is the only credential, and
            # an unset token fails closed at 404 (the stream
            # read-token shape). The document is stored verbatim
            # on the data volume; the owner-only My Finance page
            # renders from it. Raw JSON body, not a form.
            if not PLAID_SNAPSHOT_TOKEN:
                return self.send_html("<h1>Not found</h1>", status=404)
            supplied = self.headers.get("X-Snapshot-Token") or ""
            if not secrets.compare_digest(supplied, PLAID_SNAPSHOT_TOKEN):
                return self.send_json({"error": "forbidden"}, status=403)
            try:
                doc = json.loads(self.raw_body() or b"{}")
            except Exception:
                return self.send_json({"error": "bad json"}, status=400)
            if not isinstance(doc, dict) \
                    or not isinstance(doc.get("accounts"), list):
                return self.send_json(
                    {"error": "bad snapshot"}, status=400)
            plaid_snapshot_save(doc)
            return self.send_json({"ok": True})
        if path == BASE + "/prototypes/myfinance/flex-snapshot":
            # Flex screenshot snapshot intake (2026-12-25): the
            # Amazon Flex Debit account (Green Dot Bank) is not
            # on Plaid, so when Taylor sends a balance screenshot
            # the figure it shows is POSTed here as JSON — the
            # Business Checking 3003 screenshot pattern. Its own
            # token (FLEX_SNAPSHOT_TOKEN) is the only credential,
            # separate from the Plaid intake's; an unset token
            # fails closed at 404. The document carries exactly
            # what the screenshot showed (balance, the
            # screenshot's own timestamp, the visible recent
            # transactions); the owner-only My Finance page
            # renders it dated and labeled as a screenshot, never
            # as a live feed. Raw JSON body, not a form.
            if not FLEX_SNAPSHOT_TOKEN:
                return self.send_html("<h1>Not found</h1>", status=404)
            supplied = self.headers.get("X-Snapshot-Token") or ""
            if not secrets.compare_digest(supplied, FLEX_SNAPSHOT_TOKEN):
                return self.send_json({"error": "forbidden"}, status=403)
            try:
                doc = json.loads(self.raw_body() or b"{}")
            except Exception:
                return self.send_json({"error": "bad json"}, status=400)
            balance = doc.get("balance") if isinstance(doc, dict) \
                else None
            if not isinstance(doc, dict) \
                    or isinstance(balance, bool) \
                    or not isinstance(balance, (int, float)) \
                    or not str(doc.get("screenshot_at") or "").strip() \
                    or ("transactions" in doc
                        and not isinstance(doc["transactions"], list)):
                return self.send_json(
                    {"error": "bad snapshot"}, status=400)
            flex_snapshot_save(doc)
            return self.send_json({"ok": True})
        if path == BASE + "/sso/acs":
            return self._sso_response()
        if path == BASE + "/oauth/callback":
            return self._sso_response()
        if path == BASE + "/admin/upload":
            return self.admin_upload()
        if path == BASE + "/upload":
            return self.member_upload()
        if path == BASE + "/stream/upload":
            # Stream Mic chunk intake (2026-11-24; open access kept
            # 2026-11-25 at Taylor's direction while the stream code
            # reverted to the original build). Public, raw body (not
            # a form): the phone page POSTs one audio chunk per 10
            # seconds with session/seq/ext in the query.
            qs = parse_qs(urlparse(self.path).query)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_CHUNK_BYTES:
                return self.send_html("bad size", status=400)
            data = self.rfile.read(length)
            ok, msg = save_stream_chunk(
                qs.get("session", [""])[0],
                qs.get("seq", [""])[0],
                qs.get("ext", [""])[0],
                data,
            )
            return self.send_html(
                ("ok " + msg) if ok else ("error " + msg),
                status=200 if ok else 400,
            )
        if path == BASE + "/emsapp/api/evaluate" or path == BASE + "/emsapp/api/epcr":
            # EMS Protocol APP JSON APIs (2026-11-26): the safety-gate
            # evaluator and the ePCR smart-phrase generators. Public,
            # stateless, nothing stored.
            try:
                payload = json.loads(self.raw_body() or b"{}")
            except (ValueError, UnicodeDecodeError):
                return self.send_json({"error": "bad json"}, status=400)
            if path.endswith("/evaluate"):
                return self.send_json(ems_evaluate(payload))
            kind = payload.get("kind")
            fields = payload.get("fields") or {}
            if kind == "acs":
                return self.send_json({"text": epcr_acs(fields)})
            if kind == "hyperkalemia":
                return self.send_json({"text": epcr_hyperkalemia(fields)})
            return self.send_json({"error": "unknown kind"}, status=400)
        if path in (BASE + "/phone/api/call", BASE + "/phone/api/signal",
                    BASE + "/phone/api/number", BASE + "/phone/api/dial"):
            # Website Phone signaling (Route B, 2026-11-30): JSON
            # bodies, signed-in members only, and a member may only
            # signal on a call they are a party to (phone_store
            # enforces it). Media never passes through here — this
            # is WebRTC setup metadata only. The /number endpoint
            # saves the signed-in member's OWN phone number (the
            # session's member row is the only one it can touch).
            member, _ = self.current_member()
            if not member:
                return self.send_json(
                    {"error": "sign_in_required"}, status=401)
            try:
                payload = json.loads(self.raw_body() or b"{}")
            except (ValueError, UnicodeDecodeError):
                return self.send_json({"error": "bad json"}, status=400)
            if path == BASE + "/phone/api/number":
                ok, result = phone_set_number(
                    member, payload.get("phone_number", ""))
                if ok:
                    return self.send_json(
                        {"ok": True, "phone_number": result})
                return self.send_json(
                    {"ok": False, "error": result}, status=400)
            if path == BASE + "/phone/api/dial":
                # Route A dialer (2026-11-30, Taylor: "Allow any
                # number to be called"): pstn.dial enforces the
                # configuration gate itself and obligation-logs
                # every attempt; while unconfigured the attempt is
                # refused 403 and no provider call is made.
                ok, result = pstn_dial(member, payload.get("to", ""))
                if ok:
                    return self.send_json(dict({"ok": True}, **result))
                status = {
                    "bad_number": 400,
                    "pstn_not_configured": 403,
                }.get(result, 502)
                return self.send_json(
                    {"ok": False, "error": result}, status=status)
            if path == BASE + "/phone/api/call":
                ok, result = phone_start_call(
                    member,
                    str(payload.get("to", "")).strip(),
                    payload.get("offer"),
                )
                if ok:
                    return self.send_json(
                        {"ok": True, "call_id": result})
                status = {
                    "not_found": 404, "self": 400, "bad_offer": 400,
                    "busy": 409, "offline": 409,
                }.get(result, 400)
                return self.send_json(
                    {"ok": False, "error": result}, status=status)
            ok, err = phone_signal(
                member,
                str(payload.get("call_id", "")),
                str(payload.get("kind", "")),
                payload.get("payload"),
            )
            if ok:
                return self.send_json({"ok": True})
            status = {"not_found": 404, "forbidden": 403}.get(err, 400)
            return self.send_json(
                {"ok": False, "error": err}, status=status)
        form = self.form()
        if path == BASE + "/air-ecosystem/questions":
            # Questions to Answer — save (2026-12-11, Taylor:
            # "I can fill in my options"): one POST saves the
            # whole page. Signed-in members only — the session
            # member is the only account the save can touch, so
            # answers stay private to the account that wrote
            # them. Like every form on this site it rides the
            # SameSite=Lax session cookie; there is no separate
            # CSRF token anywhere in the site's forms. An empty
            # field clears that answer (store layer).
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            save_air_answers(member["id"], {
                qid: form.get("answer_" + qid, "")
                for qid in AIR_QUESTION_IDS
            })
            return self.redirect(
                BASE + "/air-ecosystem/questions?saved=1")
        if path == BASE + "/owner/paylinks":
            member, _ = self.current_member()
            # Fail closed: only the owner can save or clear Pay Links.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            links = {}
            for c in COURSES:
                v = form.get(f"godaddy_link_{c['key']}", "").strip()
                if v and not v.startswith("https://"):
                    return self.send_html(owner_paylinks_page(
                        member,
                        "That link doesn't look right — a Pay Link "
                        "starts with https://. Nothing was saved.",
                    ))
                links[c["key"]] = v
            for key, v in links.items():
                _set_setting(f"godaddy_link_{key}", v)
            return self.redirect(
                BASE + "/owner/paylinks?msg=" + quote(
                    "Pay links saved — each buy page now shows the "
                    "card button for the links you set."
                )
            )
        if path == BASE + "/blocks/submit":
            # Public submission (2026-11-22, Taylor: anyone submits,
            # Taylor approves). Lands as 'pending'; never rendered
            # until the owner approves it on /blocks/admin.
            name = form.get("name", "").strip()[:60]
            station = form.get("station", "").strip()[:60]
            block_date = form.get("block_date", "").strip()[:10]
            start_time = form.get("start_time", "").strip()[:5]
            end_time = form.get("end_time", "").strip()[:5]
            pay = form.get("pay", "").strip()[:20]
            notes = form.get("notes", "").strip()[:1000]
            if not (name and station and block_date and pay):
                return self.send_html(blocks_submit_page(
                    "Name, station, block date and pay are required — "
                    "nothing was sent."))
            # Auto-approval (Taylor, 2026-11-22): a submission that
            # meets every posted criterion posts immediately; any
            # other waits in the owner's queue — never auto-rejected.
            fails = evaluate_block_submission(
                name, station, block_date, start_time, end_time,
                pay, notes)
            if not fails:
                add_block_submission(name, station, block_date,
                                     start_time, end_time, pay,
                                     notes, status="approved")
                return self.redirect(
                    BASE + "/blocks/submit?msg=" + quote(
                        "Posted — your block met the criteria and "
                        "is live on the Blocks page now."))
            add_block_submission(name, station, block_date,
                                 start_time, end_time, pay, notes)
            return self.redirect(
                BASE + "/blocks/submit?msg=" + quote(
                    "Sent — your block didn't meet the auto-post "
                    "criteria, so it's in Taylor's approval queue "
                    "for a personal look."))
        if path == BASE + "/blocks/admin":
            member, _ = self.current_member()
            # Fail closed: only the owner can approve or reject.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            action = form.get("action", "")
            new_status = {"approve": "approved",
                          "reject": "rejected"}.get(action)
            try:
                sub_id = int(form.get("id", ""))
            except ValueError:
                sub_id = 0
            if new_status and sub_id and set_block_submission_status(
                    sub_id, new_status):
                verdict = ("approved — it is live on the Blocks page"
                           if new_status == "approved" else
                           "rejected — it is not public")
                return self.redirect(
                    BASE + "/blocks/admin?msg=" + quote(
                        f"Submission {verdict}."))
            return self.redirect(
                BASE + "/blocks/admin?msg=" + quote(
                    "That action didn't apply — refresh and try again."))
        if path == BASE + "/signup":
            name = form.get("name", "").strip()
            email = form.get("email", "").strip()
            password = form.get("password", "")
            if not name or "@" not in email or len(password) < 8:
                return self.send_html(
                    home_page("Please give a name, a valid email, and a password of 8+ characters.")
                )
            salt_hex, hash_hex = hash_password(password)
            try:
                with _lock, _db:
                    cur = _db.execute(
                        "INSERT INTO members (name, email, pw_salt, pw_hash, created_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (name, email, salt_hex, hash_hex, int(time.time())),
                    )
                    member_id = cur.lastrowid
            except sqlite3.IntegrityError:
                return self.send_html(
                    home_page("That email is already registered — please sign in instead.")
                )
            if auth0_enabled():
                # New account, password accepted: Auth0 email code
                # is the second factor before the first session.
                with _lock:
                    new_member = _db.execute(
                        "SELECT * FROM members WHERE id = ?",
                        (member_id,),
                    ).fetchone()
                return self._auth0_begin(new_member)
            token = create_session(member_id)
            return self.redirect(BASE + "/desk", extra_headers=[self.session_cookie(token)])
        if path == BASE + "/signin":
            email = form.get("email", "").strip()
            password = form.get("password", "")
            with _lock:
                row = _db.execute(
                    "SELECT * FROM members WHERE email = ?", (email,)
                ).fetchone()
            if row is None or not verify_password(password, row["pw_salt"], row["pw_hash"]):
                return self.send_html(home_page("Sign-in failed: wrong email or password."))
            if auth0_enabled():
                # Password passed: no session yet — Auth0's email
                # code is the second factor (see _auth0_callback).
                # The pending sign-in this creates can also be
                # completed through the connected OAuth route
                # (see _oauth_start / _oauth_callback).
                return self._auth0_begin(row)
            token = create_session(row["id"])
            return self.redirect(BASE + "/desk", extra_headers=[self.session_cookie(token)])
        if path == BASE + "/signout":
            _, token = self.current_member()
            if token:
                with _lock, _db:
                    _db.execute(
                        "DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),)
                    )
            return self.redirect(BASE + "/", extra_headers=[self.clear_cookie()])
        if path == BASE + "/bitcoin/order":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            course = COURSE_BY_KEY.get(form.get("course_key", ""))
            if course is None:
                return self.send_html("<h1>Bad request</h1>", status=400)
            if course["key"] in member_access(member["id"]):
                return self.send_html(desk_page(member, "You already have access to this.", ok=True))
            if not course_for_sale(course):
                # Retired from this storefront (prototypes,
                # 2026-11-30): no new order on any rail. Owners
                # never reach this line (access check above).
                return self.send_html(desk_page(
                    member,
                    "That product is no longer sold on this site. "
                    "Nothing was ordered."))
            # Order resolution (store.manual_order_target):
            # every product records as itself at its catalog
            # price — the EMS Package at its combined $20 — and
            # the Phonolium Package, no longer sold separately
            # since the 2026-12-31 combination, is refused. A
            # stale addon form field is ignored.
            order_key, usd_cents, refusal = manual_order_target(
                member["id"], course,
                addon_requested=form.get("addon") == "phonolium")
            if refusal:
                return self.send_html(desk_page(member, refusal))
            btc_amount, _rate = btc_quote(usd_cents)
            if BITCOIN_DEPOSIT_ADDRESS:
                # Deposit-address form (Taylor, 2026-12-12): the
                # order records in USD as pending either way. With
                # a live quote the recorded amount is that quote;
                # without one the order still records — the BTC
                # amount is quoted at deposit time, never a stale
                # rate — and the buyer sends to the address.
                if btc_amount is not None:
                    amount_text = f"{btc_amount} BTC"
                    detail = (
                        f"Cash App {BITCOIN_DEPOSIT_ADDRESS}"
                        f" · {BTC_RATE_SOURCE}")
                    send_text = (
                        f"Send {btc_amount} BTC in Cash App to "
                        f"{BITCOIN_DEPOSIT_ADDRESS} with your "
                        f"account email in the payment note")
                else:
                    amount_text = (
                        f"${usd_cents / 100:,.2f} in Bitcoin — BTC "
                        "amount quoted at deposit time")
                    detail = (
                        f"Cash App {BITCOIN_DEPOSIT_ADDRESS}"
                        " · BTC amount quoted at deposit time")
                    send_text = (
                        f"Send the Bitcoin value of "
                        f"${usd_cents / 100:,.2f} — the BTC amount "
                        f"is quoted at deposit time — in Cash App "
                        f"to {BITCOIN_DEPOSIT_ADDRESS} with your "
                        f"account email in the payment note")
                place_manual_order(
                    member["id"], order_key, "bitcoin", usd_cents,
                    amount_text, detail)
                return self.send_html(
                    desk_page(
                        member,
                        "Bitcoin order recorded — it is awaiting "
                        f"payment. {send_text}; your access opens "
                        "when the payment is confirmed. To open it "
                        "right now, pay by card on the buy page — "
                        "card payment is live.",
                        ok=True,
                    )
                )
            if btc_amount is None:
                return self.send_html(
                    desk_page(member, "The Bitcoin rate is unavailable right now — please try again shortly.")
                )
            place_manual_order(
                member["id"], order_key, "bitcoin", usd_cents,
                f"{btc_amount} BTC",
                f"Cash App {CASHAPP_CASHTAG} · {BTC_RATE_SOURCE}")
            return self.send_html(
                desk_page(
                    member,
                    f"Bitcoin order recorded — it is awaiting payment. "
                    f"Send {btc_amount} BTC to {CASHAPP_CASHTAG} inside "
                    "Cash App with your account email in the payment "
                    "note; your access opens when the payment is "
                    "confirmed. To open it right now, pay by card on "
                    "the buy page — card payment is live.",
                    ok=True,
                )
            )
        if path == BASE + "/godaddy/order":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            course = COURSE_BY_KEY.get(form.get("course_key", ""))
            if course is None:
                return self.send_html("<h1>Bad request</h1>", status=400)
            if course["key"] in member_access(member["id"]):
                return self.send_html(desk_page(member, "You already have access to this.", ok=True))
            if not course_for_sale(course):
                # Retired from this storefront (prototypes,
                # 2026-11-30): no new order on any rail. Owners
                # never reach this line (access check above).
                return self.send_html(desk_page(
                    member,
                    "That product is no longer sold on this site. "
                    "Nothing was ordered."))
            # The GoDaddy Pay Link's amount is fixed by the
            # owner-saved link, so this rail records the plain
            # product only, at its catalog price (the combined
            # $20 for the EMS Package).
            order_key, usd_cents, refusal = manual_order_target(
                member["id"], course, allow_addon_only=False)
            if refusal:
                return self.send_html(desk_page(member, refusal))
            amount_text = f"${usd_cents / 100:.2f}"
            place_manual_order(
                member["id"], order_key, "godaddy", usd_cents,
                amount_text, "GoDaddy Pay Link")
            return self.send_html(
                desk_page(
                    member,
                    f"Card order recorded — it is awaiting payment. "
                    f"Pay {amount_text} through the GoDaddy Pay Link on "
                    "the buy page; your access opens when the payment "
                    "is confirmed. Or pay by card right on this site — "
                    "card payment is live there.",
                    ok=True,
                )
            )
        if path == BASE + "/cashapp/order":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            course = COURSE_BY_KEY.get(form.get("course_key", ""))
            if course is None:
                return self.send_html("<h1>Bad request</h1>", status=400)
            if course["key"] in member_access(member["id"]):
                return self.send_html(desk_page(member, "You already have access to this.", ok=True))
            if not course_for_sale(course):
                # Retired from this storefront (prototypes,
                # 2026-11-30): no new order on any rail. Owners
                # never reach this line (access check above).
                return self.send_html(desk_page(
                    member,
                    "That product is no longer sold on this site. "
                    "Nothing was ordered."))
            # Order resolution (store/manual_order_target):
            # see the Bitcoin route — every product records as
            # itself at its catalog price; Phonolium, no longer
            # sold separately, is refused.
            order_key, usd_cents, refusal = manual_order_target(
                member["id"], course,
                addon_requested=form.get("addon") == "phonolium")
            if refusal:
                return self.send_html(desk_page(member, refusal))
            amount_text = f"${usd_cents / 100:.2f}"
            place_manual_order(
                member["id"], order_key, "cashapp", usd_cents,
                amount_text, CASHAPP_CASHTAG)
            return self.send_html(
                desk_page(
                    member,
                    f"Cash App order recorded — it is awaiting payment. "
                    f"Send {amount_text} to {CASHAPP_CASHTAG} with your "
                    "account email in the note; your access opens when "
                    "the payment is confirmed. To open it right now, "
                    "pay by card on the buy page — card payment is live.",
                    ok=True,
                )
            )
        if path == BASE + "/manual/confirm":
            member, _ = self.current_member()
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            try:
                order_id = int(form.get("order_id", ""))
            except ValueError:
                return self.send_html("<h1>Bad request</h1>", status=400)
            with _lock, _db:
                row = _db.execute(
                    "SELECT * FROM manual_orders WHERE id = ? AND status = 'pending'",
                    (order_id,),
                ).fetchone()
                if row:
                    _db.execute(
                        "UPDATE manual_orders SET status = 'confirmed', "
                        "confirmed_at = ?, confirmed_by = ? WHERE id = ?",
                        (int(time.time()), member["email"], order_id),
                    )
                    # An ordinary order grants its own product;
                    # a mapped order key grants its set (the
                    # combined EMS Package opens both products;
                    # the pre-combination bundle and add-on keys
                    # still grant exactly what they granted when
                    # sold — catalog.grant_keys_for).
                    for key in grant_keys_for(row["course_key"]):
                        _db.execute(
                            "INSERT OR IGNORE INTO access (member_id, course_key) VALUES (?, ?)",
                            (row["member_id"], key),
                        )
            # The Bitcoin approvals page confirms through this
            # same route and returns to itself (Taylor, 2026-12-31);
            # every other confirm returns to the Member Desk.
            if form.get("return", "") == "bitcoin":
                return self.redirect(BASE + "/bitcoin-approvals")
            return self.redirect(BASE + "/desk")
        if path == BASE + "/owner/reset-password":
            # One-time owner reset (Taylor, 2026-12-13: "Build the
            # fix"). No sign-in is possible here — the token minted
            # by ops/owner_reset.py is the credential, it is
            # re-validated on every post, and the account it can
            # reset is fixed to the owner server-side.
            token = form.get("token", "")
            if not owner_reset_token_valid(token):
                return self.send_html(home_page(
                    "That reset link is invalid or has expired. "
                    "Ask for a fresh one — nothing was changed."))
            new_password = form.get("new_password", "")
            confirm_password = form.get("confirm_password", "")
            if len(new_password) < 8:
                return self.send_html(owner_reset_page(
                    token,
                    "Password not set: passwords need 8+ characters, "
                    "the same rule as sign-up."))
            if new_password != confirm_password:
                return self.send_html(owner_reset_page(
                    token,
                    "Password not set: the two passwords did not match."))
            with _lock:
                owner = _db.execute(
                    "SELECT * FROM members WHERE lower(email) = ?",
                    (OWNER_EMAIL.lower(),),
                ).fetchone()
            if owner is None:
                return self.send_html(home_page(
                    "No owner account exists yet — nothing was changed."))
            salt_hex, hash_hex = hash_password(new_password)
            with _lock, _db:
                _db.execute(
                    "UPDATE members SET pw_salt = ?, pw_hash = ? WHERE id = ?",
                    (salt_hex, hash_hex, owner["id"]),
                )
                # A fresh password signs the owner out everywhere;
                # the next sign-in uses the new password.
                _db.execute(
                    "DELETE FROM sessions WHERE member_id = ?",
                    (owner["id"],),
                )
            consume_owner_reset_token()
            return self.send_html(home_page(
                "Owner password set — sign in with the new password.",
                ok=True))
        if path == BASE + "/owner/set-password":
            member, _ = self.current_member()
            # Fail closed: only the owner can set a member's password.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            try:
                target_id = int(form.get("member_id", ""))
            except ValueError:
                return self.send_html("<h1>Bad request</h1>", status=400)
            new_password = form.get("new_password", "")
            confirm_password = form.get("confirm_password", "")
            with _lock:
                target = _db.execute(
                    "SELECT * FROM members WHERE id = ?", (target_id,)
                ).fetchone()
            if target is None:
                return self.send_html(desk_page(
                    member,
                    "Password not set: that member account was not found.",
                ))
            if len(new_password) < 8:
                return self.send_html(desk_page(
                    member,
                    "Password not set: passwords need 8+ characters, "
                    "the same rule as sign-up.",
                ))
            if new_password != confirm_password:
                return self.send_html(desk_page(
                    member,
                    "Password not set: the two passwords did not match.",
                ))
            salt_hex, hash_hex = hash_password(new_password)
            with _lock, _db:
                _db.execute(
                    "UPDATE members SET pw_salt = ?, pw_hash = ? WHERE id = ?",
                    (salt_hex, hash_hex, target_id),
                )
                if target_id != member["id"]:
                    # A fresh password signs the member out everywhere;
                    # their next sign-in uses the new password.
                    _db.execute(
                        "DELETE FROM sessions WHERE member_id = ?",
                        (target_id,),
                    )
            return self.redirect(
                BASE + "/desk?msg=" + quote(
                    f"Password set for {target['name']} "
                    f"({target['email']}) — they can sign in with "
                    "it now."
                )
            )
        if path == BASE + "/owner/set-phone":
            member, _ = self.current_member()
            # Fail closed: only the owner can set a member's phone
            # number (the Website Phone obligation identifier),
            # mirroring the set-password tool above.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            try:
                target_id = int(form.get("member_id", ""))
            except ValueError:
                return self.send_html("<h1>Bad request</h1>", status=400)
            with _lock:
                target = _db.execute(
                    "SELECT * FROM members WHERE id = ?", (target_id,)
                ).fetchone()
            if target is None:
                return self.send_html(desk_page(
                    member,
                    "Phone number not set: that member account was "
                    "not found.",
                ))
            value = normalize_phone_number(form.get("phone_number", ""))
            if value is None:
                return self.send_html(desk_page(
                    member,
                    "Phone number not set: that number does not "
                    "look complete — check it and try again.",
                ))
            update_member_phone(target_id, value)
            return self.redirect(
                BASE + "/desk?msg=" + quote(
                    f"Phone number for {target['name']} "
                    f"({target['email']}) is now "
                    f"{value or 'cleared'}."
                )
            )
        if path == BASE + "/access":
            member, _ = self.current_member()
            # Fail closed: only the owner can grant/revoke.
            if not member or member["email"].lower() != OWNER_EMAIL:
                return self.send_html("<h1>Forbidden</h1>", status=403)
            try:
                target_id = int(form.get("member_id", ""))
            except ValueError:
                return self.send_html("<h1>Bad request</h1>", status=400)
            course_key = form.get("course_key", "")
            action = form.get("action", "")
            if course_key not in COURSE_KEYS or action not in ("grant", "revoke"):
                return self.send_html("<h1>Bad request</h1>", status=400)
            with _lock, _db:
                if action == "grant":
                    _db.execute(
                        "INSERT OR IGNORE INTO access (member_id, course_key) VALUES (?, ?)",
                        (target_id, course_key),
                    )
                else:
                    _db.execute(
                        "DELETE FROM access WHERE member_id = ? AND course_key = ?",
                        (target_id, course_key),
                    )
            return self.redirect(BASE + "/desk")
        if path == BASE + "/delete-account":
            member, _ = self.current_member()
            if not member:
                return self.redirect(BASE + "/")
            if not verify_password(form.get("password", ""), member["pw_salt"], member["pw_hash"]):
                return self.send_html(desk_page(member, "Delete failed: wrong password."))
            with _lock, _db:
                _db.execute("DELETE FROM access WHERE member_id = ?", (member["id"],))
                _db.execute("DELETE FROM sessions WHERE member_id = ?", (member["id"],))
                _db.execute("DELETE FROM manual_orders WHERE member_id = ?", (member["id"],))
                _db.execute("DELETE FROM payments WHERE member_id = ?", (member["id"],))
                _db.execute("DELETE FROM member_uploads WHERE member_id = ?", (member["id"],))
                _db.execute("DELETE FROM members WHERE id = ?", (member["id"],))
            # The member's inbox files go with the account.
            shutil.rmtree(member_upload_dir(member["id"]), ignore_errors=True)
            return self.redirect(BASE + "/", extra_headers=[self.clear_cookie()])
        return self.send_html("<h1>Not found</h1>", status=404)
