"""Data layer — SQLite store, settings, content staging, uploads,
and the websites data feed. Schema statements and queries verbatim."""
import csv
import datetime
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import zipfile

from .catalog import (
    ADDON,
    COLLECTION_BY_KEY,
    COURSE_BY_KEY,
    COURSE_KEYS,
    COURSES,
    ORDER_KEY_NAMES,
    grant_keys_for,
)
from .config import (
    BTC_RATE_URL,
    CONTENT_DIR,
    DB_PATH,
    OLE_MAGIC,
    OWNER_EMAIL,
    PAYLEDGER_ADMIN_TOKEN,
    PAYLEDGER_SALES_URL,
    FLEX_SNAPSHOT_PATH,
    PLAID_SNAPSHOT_PATH,
    UPLOADS_DIR,
    ZIP_MAGICS,
)


_lock = threading.Lock()


_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.row_factory = sqlite3.Row


def init_db():
    os.makedirs(CONTENT_DIR, exist_ok=True)
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    with _lock, _db:
        _db.executescript(
            """
            CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                pw_salt TEXT NOT NULL,
                pw_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                member_id INTEGER NOT NULL REFERENCES members(id),
                expires_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS access (
                member_id INTEGER NOT NULL REFERENCES members(id),
                course_key TEXT NOT NULL,
                PRIMARY KEY (member_id, course_key)
            );
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL,
                course_key TEXT NOT NULL,
                external_id TEXT UNIQUE,
                external_event_id TEXT,
                amount_cents INTEGER,
                currency TEXT,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS manual_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL,
                course_key TEXT NOT NULL,
                method TEXT NOT NULL,
                usd_cents INTEGER NOT NULL,
                amount_text TEXT NOT NULL,
                detail TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at INTEGER NOT NULL,
                confirmed_at INTEGER,
                confirmed_by TEXT
            );
            CREATE TABLE IF NOT EXISTS ledger_grants (
                order_id TEXT PRIMARY KEY,
                member_id INTEGER,
                course_key TEXT NOT NULL DEFAULT '',
                trans_id TEXT NOT NULL DEFAULT '',
                granted INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS historical_sales (
                ref TEXT PRIMARY KEY,
                buyer_name TEXT NOT NULL,
                buyer_email TEXT NOT NULL DEFAULT '',
                buyer_phone TEXT NOT NULL DEFAULT '',
                course_key TEXT NOT NULL,
                method TEXT NOT NULL DEFAULT 'godaddy',
                usd_cents INTEGER NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                backfilled_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS uploads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_email TEXT NOT NULL,
                course_key TEXT NOT NULL,
                filename TEXT NOT NULL,
                bytes INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS member_uploads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id),
                filename TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                bytes INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS block_submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                station TEXT NOT NULL,
                block_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                pay TEXT NOT NULL,
                notes TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS air_answers (
                member_id INTEGER NOT NULL REFERENCES members(id),
                question TEXT NOT NULL,
                answer TEXT NOT NULL DEFAULT '',
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (member_id, question)
            );
            CREATE TABLE IF NOT EXISTS phone_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_id TEXT NOT NULL UNIQUE,
                from_member_id INTEGER NOT NULL,
                from_email TEXT NOT NULL,
                to_member_id INTEGER NOT NULL,
                to_email TEXT NOT NULL,
                initiated_at INTEGER NOT NULL,
                connected_at INTEGER,
                ended_at INTEGER,
                duration_seconds INTEGER,
                outcome TEXT
            );
            CREATE TABLE IF NOT EXISTS auth0_flow_states (
                state TEXT PRIMARY KEY,
                email TEXT NOT NULL,
                at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS auth0_pending (
                state TEXT PRIMARY KEY,
                member_id INTEGER NOT NULL,
                at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS oauth_states (
                state TEXT PRIMARY KEY,
                member_id INTEGER NOT NULL,
                at INTEGER NOT NULL
            );
            """
        )
        # Column migration: historical_sales was first deployed
        # without buyer_phone; CREATE TABLE IF NOT EXISTS does not
        # add columns to an existing table, so add any missing one.
        _hist_cols = {
            r["name"]
            for r in _db.execute("PRAGMA table_info(historical_sales)")
        }
        if _hist_cols and "buyer_phone" not in _hist_cols:
            _db.execute(
                "ALTER TABLE historical_sales "
                "ADD COLUMN buyer_phone TEXT NOT NULL DEFAULT ''"
            )
        # Column migrations (2026-11-30, Website Phone numbers;
        # Taylor: "Add phone numbers to that"): members.phone_number
        # binds the Website Phone obligation to the member's phone,
        # and phone_calls.from_phone / to_phone snapshot the numbers
        # on the two accounts at call time. Same idempotent pattern
        # as buyer_phone above.
        _member_cols = {
            r["name"] for r in _db.execute("PRAGMA table_info(members)")
        }
        if _member_cols and "phone_number" not in _member_cols:
            _db.execute(
                "ALTER TABLE members ADD COLUMN phone_number TEXT"
            )
        _call_cols = {
            r["name"]
            for r in _db.execute("PRAGMA table_info(phone_calls)")
        }
        if _call_cols and "from_phone" not in _call_cols:
            _db.execute(
                "ALTER TABLE phone_calls "
                "ADD COLUMN from_phone TEXT NOT NULL DEFAULT ''"
            )
        if _call_cols and "to_phone" not in _call_cols:
            _db.execute(
                "ALTER TABLE phone_calls "
                "ADD COLUMN to_phone TEXT NOT NULL DEFAULT ''"
            )
        # Route A columns (2026-11-30, PSTN dialer): rail marks
        # which network carried the call ('site' for Route B
        # member-to-member, 'pstn' for dialer calls to real
        # numbers); dialed_number records the PSTN destination
        # (the callee is not a member on that rail).
        if _call_cols and "rail" not in _call_cols:
            _db.execute(
                "ALTER TABLE phone_calls "
                "ADD COLUMN rail TEXT NOT NULL DEFAULT 'site'"
            )
        if _call_cols and "dialed_number" not in _call_cols:
            _db.execute(
                "ALTER TABLE phone_calls "
                "ADD COLUMN dialed_number TEXT NOT NULL DEFAULT ''"
            )
    # One-time seed of the owner's auto-approved Air Ecosystem
    # answers (2026-12-11); a no-op once seeded, and while the
    # owner account does not exist yet.
    seed_owner_air_answers()


# ------------------------------------------------------------------
# Auth0 MFA flow state (app_pkg/auth0_mfa.py + routes.py pending
# stash). These rows live in the site database on the data volume
# — NOT in process memory — so an in-flight Auth0 sign-in survives
# a container restart/deploy (2026-12-18 fix: the in-process dicts
# lost every in-flight flow on restart, and the callback then
# rejected a valid Auth0 return as an unknown state). Single-use:
# the pop helpers delete the row as they read it. The cutoff
# argument on the put helpers purges rows older than the flow TTL
# so the tables cannot grow without bound.
# ------------------------------------------------------------------
def auth0_state_put(state, email, at, cutoff):
    with _lock, _db:
        _db.execute(
            "DELETE FROM auth0_flow_states WHERE at < ?", (cutoff,))
        _db.execute(
            "INSERT OR REPLACE INTO auth0_flow_states "
            "(state, email, at) VALUES (?, ?, ?)",
            (state, email, at),
        )


def auth0_state_pop(state):
    """Remove and return the flow-state row for state, or None."""
    with _lock, _db:
        row = _db.execute(
            "SELECT email, at FROM auth0_flow_states WHERE state = ?",
            (state,),
        ).fetchone()
        if row is not None:
            _db.execute(
                "DELETE FROM auth0_flow_states WHERE state = ?",
                (state,),
            )
        return row


def auth0_pending_put(state, member_id, at, cutoff):
    with _lock, _db:
        _db.execute(
            "DELETE FROM auth0_pending WHERE at < ?", (cutoff,))
        _db.execute(
            "INSERT OR REPLACE INTO auth0_pending "
            "(state, member_id, at) VALUES (?, ?, ?)",
            (state, member_id, at),
        )


def auth0_pending_pop(state):
    """Remove and return the pending-member row for state, or None."""
    with _lock, _db:
        row = _db.execute(
            "SELECT member_id, at FROM auth0_pending WHERE state = ?",
            (state,),
        ).fetchone()
        if row is not None:
            _db.execute(
                "DELETE FROM auth0_pending WHERE state = ?",
                (state,),
            )
        return row


# ------------------------------------------------------------------
# OAuth MFA pending sign-ins (app_pkg/oauth_mfa.py + routes.py).
# Same discipline as the Auth0 stash above: rows live in the site
# database on the data volume, keyed by the SSO flow's RelayState,
# single-use (pop deletes as it reads), with the same 30-minute
# TTL — the put helper's cutoff argument purges older rows so the
# table cannot grow without bound. The SSO flow's own request
# state stays in app_pkg/sso.py (its 10-minute in-process states),
# exactly as the direct AWS sign-in has always kept it.
# ------------------------------------------------------------------
def oauth_state_put(state, member_id, at, cutoff):
    with _lock, _db:
        _db.execute(
            "DELETE FROM oauth_states WHERE at < ?", (cutoff,))
        _db.execute(
            "INSERT OR REPLACE INTO oauth_states "
            "(state, member_id, at) VALUES (?, ?, ?)",
            (state, member_id, at),
        )


def oauth_state_pop(state):
    """Remove and return the pending-member row for state, or None."""
    with _lock, _db:
        row = _db.execute(
            "SELECT member_id, at FROM oauth_states WHERE state = ?",
            (state,),
        ).fetchone()
        if row is not None:
            _db.execute(
                "DELETE FROM oauth_states WHERE state = ?",
                (state,),
            )
        return row


# ------------------------------------------------------------------
# Auth0↔OAuth connection helpers (2027-01-01, Taylor: "Those two
# have to connect"). The pending Auth0 sign-in and its OAuth
# completion path share one fate — whichever completes first
# consumes the other's rows, so the losing path's link dies with
# the sign-in it belonged to.
# ------------------------------------------------------------------
def auth0_pending_peek(state):
    """Return the pending-member row for state WITHOUT consuming
    it, or None. The second-factor page and the OAuth start route
    validate a state before linking into a flow; only a real
    completion pops."""
    with _lock:
        return _db.execute(
            "SELECT member_id, at FROM auth0_pending WHERE state = ?",
            (state,),
        ).fetchone()


def auth0_pending_take_for_member(member_id):
    """Consume the newest pending Auth0 sign-in for a member:
    pop its pending row AND its flow state, returning the state,
    or None when the member has no pending sign-in. Used when an
    AWS SSO landing completes that pending sign-in (routes.py's
    _sso_response), so the Auth0 callback for it dies too."""
    with _lock, _db:
        row = _db.execute(
            "SELECT state FROM auth0_pending WHERE member_id = ? "
            "ORDER BY at DESC LIMIT 1",
            (member_id,),
        ).fetchone()
        if row is None:
            return None
        state = row["state"]
        _db.execute(
            "DELETE FROM auth0_pending WHERE state = ?", (state,))
        _db.execute(
            "DELETE FROM auth0_flow_states WHERE state = ?", (state,))
        return state


def auth0_clear_member(member_id, email):
    """Drop every Auth0 flow/pending row for a member (called
    when the OAuth path completes their sign-in first)."""
    with _lock, _db:
        _db.execute(
            "DELETE FROM auth0_pending WHERE member_id = ?",
            (member_id,))
        _db.execute(
            "DELETE FROM auth0_flow_states WHERE email = ?", (email,))


def oauth_clear_member(member_id):
    """Drop every OAuth pending row for a member (called when
    the Auth0 path completes their sign-in first)."""
    with _lock, _db:
        _db.execute(
            "DELETE FROM oauth_states WHERE member_id = ?",
            (member_id,))


def _setting(key):
    """One row of the settings table (owner-saved site configuration)."""
    try:
        with _lock:
            row = _db.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else ""
    except Exception:
        return ""


def _set_setting(key, value):
    with _lock, _db:
        if value:
            _db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
        else:
            _db.execute("DELETE FROM settings WHERE key = ?", (key,))


# Owner password reset (Taylor, 2026-12-13: "Build the fix"). The
# site held an old password hash for the owner account while the
# Secure Vault held the new password, and the site had no reset
# route at all — the owner was locked out of his own roster. The
# reset is a one-time token: ops/owner_reset.py (run inside the
# container by the owner-reset-link workflow, on Taylor's say-so)
# mints it, only its SHA-256 hash and a 24-hour expiry are stored
# here, and the reset page it unlocks can set ONLY the owner
# account's password. A successful reset consumes the token and
# signs the owner out everywhere, so the next sign-in uses the
# new password.
OWNER_RESET_TTL_SECONDS = 24 * 3600


def _owner_reset_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_owner_reset_token():
    token = secrets.token_urlsafe(32)
    _set_setting("owner_reset_token_hash", _owner_reset_hash(token))
    _set_setting(
        "owner_reset_expires",
        str(int(time.time()) + OWNER_RESET_TTL_SECONDS),
    )
    return token


def owner_reset_token_valid(token):
    if not token:
        return False
    stored = _setting("owner_reset_token_hash")
    if not stored:
        return False
    try:
        expires = int(_setting("owner_reset_expires") or "0")
    except ValueError:
        return False
    if expires <= int(time.time()):
        return False
    return secrets.compare_digest(_owner_reset_hash(token), stored)


def consume_owner_reset_token():
    _set_setting("owner_reset_token_hash", "")
    _set_setting("owner_reset_expires", "")


# The 34 open Air Ecosystem decisions on the Questions to Answer
# page (/air-ecosystem/questions), by their numbers in the Gap
# Closure addendum (2026-12-11): Ecosystem E-1..E-10, Air Watch
# W-1..W-9, Air TV 47-inch T-1..T-11, Air TV vOS V-1..V-3, factory
# X-1. The two conflicts Taylor already decided 2026-12-11 (Watch
# weight 14.2g; TV edge titanium) are closed and are NOT in this
# list. Taylor made the page fillable 2026-12-11 ("I can fill in
# my options"): each signed-in member's answers are their own —
# saved per account in air_answers, shown only to that account.
AIR_QUESTION_IDS = tuple(
    [f"E-{n}" for n in range(1, 11)]
    + [f"W-{n}" for n in range(1, 10)]
    + [f"T-{n}" for n in range(1, 12)]
    + [f"V-{n}" for n in range(1, 4)]
    + ["X-1"]
)


def air_answers_for(member_id):
    """This member's saved Air Ecosystem answers, {question: answer}.

    Only rows for the given member are ever read — one account
    never sees another account's answers."""
    with _lock:
        rows = _db.execute(
            "SELECT question, answer FROM air_answers "
            "WHERE member_id = ?",
            (member_id,),
        ).fetchall()
    return {r["question"]: r["answer"] for r in rows}


def save_air_answers(member_id, answers):
    """Save one member's Air Ecosystem answers (fillable Questions
    page, 2026-12-11). `answers` maps question number -> text for
    the known AIR_QUESTION_IDS only; a non-empty answer upserts
    its row, an empty answer clears it (the row is deleted)."""
    now = int(time.time())
    with _lock, _db:
        for question in AIR_QUESTION_IDS:
            answer = str(answers.get(question, "") or "").strip()
            if answer:
                _db.execute(
                    "INSERT INTO air_answers "
                    "(member_id, question, answer, updated_at) "
                    "VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(member_id, question) DO UPDATE SET "
                    "answer = excluded.answer, "
                    "updated_at = excluded.updated_at",
                    (member_id, question, answer, now),
                )
            else:
                _db.execute(
                    "DELETE FROM air_answers "
                    "WHERE member_id = ? AND question = ?",
                    (member_id, question),
                )


# The 34 Air Ecosystem answers Taylor auto-approved 2026-12-11
# ("Auto approve", 1750 PST): Jasmine's proposals in
# Air_Ecosystem_Proposed_Answers_2026-12-11.md, answer texts
# only (no Why lines). Seeded once into the OWNER's air_answers
# by seed_owner_air_answers below; the owner can edit or clear
# any of them on the Questions page and the change stands.
AIR_APPROVED_ANSWERS = {
    "E-1": "Air Display: panel depth 12 mm on its cast-glass stand, stand footprint 300 × 220 mm, weight 14 kg. Air Computer puck: 110 mm diameter × 32 mm high, 0.9 kg. Air Drive puck: same 110 mm footprint × 14 mm high, 0.45 kg each.",
    "E-2": "Gamut DCI-P3 99% with a BT.2020 coverage target; HDR formats Dolby Vision, HDR10, and HLG all licensed; rigid panel; panel dual-sourced (no single supplier locked in).",
    "E-3": "Air Display PSU 240 W max; Air Computer 140 W delivered over the MagSafe power ring; Air Drive 30 W drawn through the stack; standby ≤0.5 W per unit.",
    "E-4": "Stay optical/wireless-only. No added ports on any unit.",
    "E-5": "Cabled mode on OM4 multimode fiber, minimum bend radius 30 mm, design link budget with ≥6 dB margin at the full 100 Gbps; the stacked ring interface follows the contact-ring geometry the prototype shows.",
    "E-6": "Air Computer ships in two memory SKUs — 64GB and 128GB LPDDR5X. Air Drive uses TLC NAND, dual-vendor qualified.",
    "E-7": "First production run 1,000 units of each; yield target ≥90% at ramp; unit cost targets — Air Display $1,800, Air Computer $1,200, Air Drive (4TB) $450.",
    "E-8": "IP54 for all three units; operating range 0–35 °C, 10–80% RH non-condensing; packaged drop/shock proven by ISTA 3A testing.",
    "E-9": "Both — M4 Max as the base SKU, M4 Ultra as the top SKU.",
    "E-10": "Enclosure surface temperature ≤45 °C under full sustained load; per-unit acoustic calibration of the 8 glass transducers to ±1 dB; optical link passes only at full 100 Gbps with bit-error rate below 1×10⁻¹²; stack mate/de-mate durability ≥5,000 cycles.",
    "W-1": "14.2 g is the case-only weight, band excluded.",
    "W-2": "Case thickness 9.8 mm; lug width 24 mm (45mm case) and 26 mm (49mm case); quick-release lug interface fixed in a controlled interface drawing before tooling.",
    "W-3": 'Throw distance 15–60 cm; field of view 40° diagonal; "4K" means 3840×2160 equivalent projected resolution.',
    "W-4": "Storage cell 120 mAh; harvester floor 500 µW combined output under reference conditions (200 lux indoor light plus normal wrist motion); guaranteed runtime 24 hours with zero harvesting.",
    "W-5": "Ship Wi-Fi, Bluetooth, NFC, and UWB. No cellular and no GNSS in version 1.",
    "W-6": "15 W charging, and a charger is included in the box.",
    "W-7": "Grade 5 Ti-6Al-4V (per ASTM B265) for the case; foam-glass composition fixed as a controlled material specification at design freeze.",
    "W-8": "Glucose design target: within ±15 mg/dL of reference below 100 mg/dL and within ±15% at or above 100 mg/dL; hydration target ±3%; spectrography sensor gets a factory two-point calibration against reference standards, with per-unit coefficients stored at provisioning.",
    "W-9": "Confirm $699 (45mm) and $799 (49mm) as the price targets; first production run 5,000 units; unit cost target ≤$350.",
    "T-1": "3840×2160 resolution, 120Hz refresh, OLED panel (tandem stack, no separate backlight), 1,000 nits sustained brightness, DCI-P3 99% gamut, HDR support for Dolby Vision, HDR10, and HLG.",
    "T-2": "Grade 5 Ti-6Al-4V with a bead-blasted matte natural-titanium finish.",
    "T-3": "Weight 11.5 kg; central pedestal stand in matching titanium; VESA 300×300 mount (MIS-F family); packaging 1150 × 700 × 140 mm.",
    "T-4": "Typical consumption 120 W, maximum 180 W; universal input 100–240 V, 50/60 Hz; standby ≤0.5 W.",
    "T-5": "Yes — a slim rechargeable (USB-C) remote ships in the box; the Air Watch and iPhone act as secondary controls.",
    "T-6": "2× HDMI 2.1, 1× USB-C, 1× Ethernet. No optical port and no tuner.",
    "T-7": "AirNet 6E is Wi-Fi 6E (IEEE 802.11ax, 6 GHz). Bluetooth: yes, 5.3.",
    "T-8": "60 W total amplification; 20 mm spatial tweeters and a 65 mm force-cancelling woofer pair; frequency response 55 Hz–20 kHz; Ambilight array of 120 LEDs in 24 zones.",
    "T-9": "Structured-light TrueDepth, range 0.3–4 m; privacy provisions are a hardware camera shutter, a microphone mute switch, and an on-screen indicator whenever sensing is active.",
    "T-10": "First production run 2,500 units; unit cost target ≤$900; price target $1,999.",
    "T-11": "Stereoscopic left/right registration within 0.5 pixel; beamforming calibration to ±1 dB and ±2°; Ambilight sync latency ≤40 ms with color error ΔE ≤3.",
    "V-1": "Same product. vOS 3.0 is the 47-inch Air TV's software, and the interactive prototype file is its software specification; BOM template B3 and the Product 3 closures apply.",
    "V-2": "The 47-inch hardware as already specified: M3 Pro plus R2 Spatial, with 16GB memory and 128GB storage as the platform minimums.",
    "V-3": "Sustained wireless throughput ≥150 Mbps and added motion-to-photon latency ≤20 ms for 8K Spatial AirPlay.",
    "X-1": "Final assembly in the USA. Any factory must run an ISO 9001 quality system — and ISO 13485 for the Air Watch medical build — and no factory or country change happens without Taylor's approval.",
}


def seed_owner_air_answers():
    """One-time seed of the owner's auto-approved Air answers.

    Looks up the OWNER_EMAIL member row; if none exists yet
    (fresh install before the owner has signed up) it does
    nothing, and a later init seeds once the account exists.
    Seeding is INSERT OR IGNORE per question — an answer the
    owner already has is never overwritten — and a settings
    flag records the seeded member id, so later inits skip
    entirely: an answer the owner edited or cleared after the
    seed is never restored. Other accounts are never touched."""
    with _lock:
        row = _db.execute(
            "SELECT id FROM members WHERE LOWER(email) = ?",
            (OWNER_EMAIL.lower(),),
        ).fetchone()
    if row is None:
        return
    owner_id = row["id"]
    if _setting("air_answers_seeded_owner") == str(owner_id):
        return
    now = int(time.time())
    with _lock, _db:
        for question, answer in AIR_APPROVED_ANSWERS.items():
            _db.execute(
                "INSERT OR IGNORE INTO air_answers "
                "(member_id, question, answer, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (owner_id, question, answer, now),
            )
    _set_setting("air_answers_seeded_owner", str(owner_id))


def godaddy_link(course_key):
    """The GoDaddy Pay Link the owner saved for a product on the
    owner Pay Links page, or "" — card payments run on these links
    (Taylor, 2026-11-15: "Use GoDaddy Pay Links for cards"), so the
    site needs no processor keys of its own for the card rail."""
    return _setting(f"godaddy_link_{course_key}")


def any_godaddy_link():
    return any(godaddy_link(c["key"]) for c in COURSES)


def member_access(member_id):
    with _lock:
        rows = _db.execute(
            "SELECT course_key FROM access WHERE member_id = ?", (member_id,)
        ).fetchall()
    return {r["course_key"] for r in rows}


# -- Rest-of-2026 promo: buy one, get every package
# (Taylor, 2026-12-18: "For the rest of the year automate every
# package when one is paid for" — confirmed: any payment through
# Dec 31, 2026 auto-grants all products). Access only ever lands
# on an account after a payment, so the sweep below expands any
# member holding at least one product to EVERY catalog product.
# It runs with the ledger grant sweep in server.py. Grants are
# never revoked, so promo access stays after the promo ends.
PROMO_ALL_ACCESS_END = 1798790400  # 2027-01-01 00:00 America/Los_Angeles


def promo_all_access_active(now=None):
    return (now if now is not None else time.time()) < PROMO_ALL_ACCESS_END


def promo_expand_all_access(now=None):
    """Grant every catalog product to every member who already
    holds at least one — the rest-of-2026 buy-one-get-all promo.
    Returns the list of new (member_id, course_key) grants."""
    if not promo_all_access_active(now):
        return []
    grants = []
    with _lock, _db:
        member_ids = [
            r["member_id"]
            for r in _db.execute(
                "SELECT DISTINCT member_id FROM access").fetchall()
        ]
        for member_id in member_ids:
            for key in COURSE_KEYS:
                cur = _db.execute(
                    "INSERT OR IGNORE INTO access "
                    "(member_id, course_key) VALUES (?, ?)",
                    (member_id, key),
                )
                if cur.rowcount:
                    grants.append((member_id, key))
    return grants


def grant_access(member_id, course_key):
    with _lock, _db:
        _db.execute(
            "INSERT OR IGNORE INTO access (member_id, course_key) VALUES (?, ?)",
            (member_id, course_key),
        )


# -- Manual-rail orders: payment enforced (Taylor, 2026-12-01:
# "State the payment is live, and enforce it as the standing way
# to pay" — the on-site card payment is LIVE (first approved
# charge 2026-12-01, trans 81936576073) and is the standing way
# to pay; access follows PAYMENT, never a self-report). This
# supersedes the 2026-11-30 automatic-processing direction for
# the manual rails: recording a Cash App / Bitcoin / GoDaddy
# order now records it as 'pending' — AWAITING PAYMENT — and
# grants NOTHING. The grant happens only when the owner confirms
# receipt (the Member Desk "Confirm receipt — unlock" action,
# /members/manual/confirm) or grants from the desk roster.
# Card/ACH purchases are untouched: their access is granted by
# the ledger pipeline only on an APPROVED charge — payment
# itself, already enforced. That pipeline is
# grant_approved_ledger_sales() below (run on a sweep by the
# server): it reads the ledger's sales feed and grants each
# completed card/ACH sale to the buyer's account.

AUTO_PROCESSED_BY = "auto-processed"


def manual_order_target(member_id, course, addon_requested=False,
                        allow_addon_only=True):
    """Resolve a manual-rail order request to the order key and
    USD cents to record, or to a refusal.

    Returns (order_key, usd_cents, refusal) — refusal is None
    when the order may be recorded.

    Since the combination (Taylor, 2026-12-31: "Combine EMS
    PACKAGE WITH Phonolium package") every product records as
    itself at its catalog price — the EMS Package at its
    combined $20 — and the add-on-only product (phonolium) is
    refused for everyone: it is no longer sold on its own or
    as an add-on, it is included with the EMS Package. The
    addon_requested / allow_addon_only parameters stay in the
    signature because the order routes still pass them; they
    no longer change the resolution.

    The 2026-12-11 add-on rules this function used to apply
    (an EMS Package owner could record the $5 phonoliumaddon
    order; a requested add-on on the EMS Package recorded the
    $20 emsbundle order) are retired with the sale. Orders
    already recorded under those keys are untouched: they
    still confirm and grant through catalog.grant_keys_for,
    which keeps their mappings."""
    if course.get("addon_only"):
        return None, None, (
            "The Phonolium Package is no longer sold on its own "
            "— it is included with the EMS Package. Nothing was "
            "ordered.")
    return course["key"], course["cents"], None


def place_manual_order(member_id, course_key, method, usd_cents,
                       amount_text, detail):
    """Record a manual-rail order as awaiting payment. Grants
    nothing: access follows payment (owner-confirmed receipt),
    never the recording itself. Returns the new order id."""
    now = int(time.time())
    with _lock, _db:
        cur = _db.execute(
            "INSERT INTO manual_orders (member_id, course_key, method, "
            "usd_cents, amount_text, detail, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
            (member_id, course_key, method, usd_cents, amount_text,
             detail, now),
        )
        return cur.lastrowid


def auto_process_pending_orders():
    """RETIRED 2026-12-01 (payment enforcement): the sweep that
    granted access for every pending manual order without any
    payment check. Kept as a no-op so the old sweep script fails
    safe — it reports that enforcement replaced it — instead of
    granting. Pending orders are now granted one by one by the
    owner's Confirm receipt action as payments are verified."""
    return []


def processed_manual_orders(limit=100):
    """The manual-rail half of the approvals record: processed
    (status='confirmed') orders, newest first, buyer joined."""
    with _lock:
        return _db.execute(
            "SELECT o.*, m.name AS member_name, m.email AS member_email, "
            "m.phone_number AS member_phone FROM manual_orders o "
            "JOIN members m ON m.id = o.member_id "
            "WHERE o.status = 'confirmed' "
            "ORDER BY o.created_at DESC, o.id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()


def pending_manual_order_count():
    with _lock:
        return _db.execute(
            "SELECT COUNT(*) AS n FROM manual_orders "
            "WHERE status = 'pending'"
        ).fetchone()["n"]


# -- Real-data feeds for the UI Portfolio pages (Taylor,
# 2026-12-25: "No demo only real"). Every figure the Shop Admin
# and Database Monitoring pages show comes from one of the
# functions below or from sales_rows() — the site's own records,
# read at request time.

def db_stats():
    """Live counts from this service's own database, plus the
    database file's size on the volume. Read at request time by
    the Database Monitoring page; nothing is cached or invented."""
    def count(sql, args=()):
        with _lock:
            return _db.execute(sql, args).fetchone()["n"]
    try:
        db_bytes = os.path.getsize(DB_PATH)
    except OSError:
        db_bytes = 0
    now = int(time.time())
    return {
        "db_bytes": db_bytes,
        "members": count("SELECT COUNT(*) AS n FROM members"),
        "active_sessions": count(
            "SELECT COUNT(*) AS n FROM sessions WHERE expires_at > ?",
            (now,)),
        "access_grants": count("SELECT COUNT(*) AS n FROM access"),
        "orders_pending": count(
            "SELECT COUNT(*) AS n FROM manual_orders "
            "WHERE status = 'pending'"),
        "orders_confirmed": count(
            "SELECT COUNT(*) AS n FROM manual_orders "
            "WHERE status = 'confirmed'"),
        "ledger_grants": count(
            "SELECT COUNT(*) AS n FROM ledger_grants"),
        "member_uploads": count(
            "SELECT COUNT(*) AS n FROM member_uploads"),
    }


def plaid_snapshot_load():
    """The owner's Plaid snapshot JSON, or None when no snapshot
    has landed yet. Written only by plaid_snapshot_save() from
    the token-gated snapshot endpoint; read by the owner-only
    My Dashboard page. A corrupt file reads as no snapshot —
    the page shows its honest empty state rather than errors."""
    try:
        with open(PLAID_SNAPSHOT_PATH, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or "accounts" not in doc:
        return None
    return doc


def plaid_snapshot_save(doc):
    """Persist a Plaid snapshot atomically (temp file + rename on
    the same volume). The doc is the refresh tool's JSON:
    retrieved_at, accounts, transactions."""
    tmp = PLAID_SNAPSHOT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    os.replace(tmp, PLAID_SNAPSHOT_PATH)


def flex_snapshot_load():
    """Taylor's Flex Debit screenshot snapshot, or None when no
    screenshot has landed yet. The Amazon Flex Debit account
    (Green Dot Bank) is not on Plaid, so a screenshot Taylor
    sends is its real-data route — the Business Checking 3003
    pattern. Written only by flex_snapshot_save() from the
    token-gated flex-snapshot endpoint; read by the owner-only
    My Finance page, which renders the figure dated and labeled
    as from his screenshot, never as a live feed. A corrupt file
    reads as no snapshot — the page shows its honest empty
    state rather than errors."""
    try:
        with open(FLEX_SNAPSHOT_PATH, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or "balance" not in doc \
            or "screenshot_at" not in doc:
        return None
    return doc


def flex_snapshot_save(doc):
    """Persist a Flex screenshot snapshot atomically (temp file +
    rename on the same volume). The doc carries exactly what the
    screenshot showed: balance, screenshot_at (the screenshot's
    own timestamp), and optionally the recent transactions
    visible in it."""
    tmp = FLEX_SNAPSHOT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    os.replace(tmp, FLEX_SNAPSHOT_PATH)


def normalize_phone_number(raw):
    """Light normalization for a member's phone number: strip
    spaces, dashes, parentheses and dots, keep a leading '+'.
    These are contact/obligation identifiers — Route B never dials
    them — so formats are not rejected aggressively. Returns ''
    for empty input (which clears the number) and None for
    non-empty input with an implausible digit count."""
    text = (raw or "").strip()
    if not text:
        return ""
    plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if not (7 <= len(digits) <= 15):
        return None
    return ("+" if plus else "") + digits


def update_member_phone(member_id, normalized):
    """Store an already-normalized phone number on a member
    account ('' clears it; the column is nullable, so unset and
    cleared both read back as '')."""
    with _lock, _db:
        _db.execute(
            "UPDATE members SET phone_number = ? WHERE id = ?",
            (normalized or None, int(member_id)),
        )


def member_phone_number(member_id):
    """The member's saved phone number, or '' when unset."""
    with _lock:
        row = _db.execute(
            "SELECT phone_number FROM members WHERE id = ?",
            (int(member_id),),
        ).fetchone()
    return (row["phone_number"] or "") if row else ""


def member_upload_dir(member_id):
    """Per-member inbox directory on the volume (never public)."""
    return os.path.join(UPLOADS_DIR, str(member_id))


def member_uploads(member_id):
    with _lock:
        return _db.execute(
            "SELECT * FROM member_uploads WHERE member_id = ? "
            "ORDER BY created_at DESC",
            (member_id,),
        ).fetchall()


def all_member_uploads():
    """Every member upload, newest first, with the uploader's identity
    (owner view)."""
    with _lock:
        return _db.execute(
            "SELECT u.*, m.name AS member_name, m.email AS member_email "
            "FROM member_uploads u JOIN members m ON m.id = u.member_id "
            "ORDER BY u.created_at DESC"
        ).fetchall()


def member_upload_magic_ok(filename, data):
    """Sniff that the bytes match the document type the name claims."""
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".pdf":
        return data.startswith(b"%PDF-")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext in (".zip", ".docx", ".xlsx"):
        return any(data.startswith(magic) for magic in ZIP_MAGICS)
    if ext in (".doc", ".xls"):
        return data.startswith(OLE_MAGIC)
    return False


def product_dir(course_key):
    return os.path.join(CONTENT_DIR, course_key)


def safe_join(root, *parts):
    """Join path components and require the resolved result to stay under root."""
    root_real = os.path.realpath(root)
    path_real = os.path.realpath(os.path.join(root_real, *parts))
    if os.path.commonpath((root_real, path_real)) != root_real:
        return None
    return path_real


def staged_files(course_key):
    """Zip files staged for a product: [(filename, size, mtime), ...]."""
    out = []
    d = safe_join(CONTENT_DIR, course_key)
    if d is None:
        return out
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            path = safe_join(d, name)
            if path is None:
                continue
            if os.path.isfile(path) and name.lower().endswith(".zip"):
                out.append((name, os.path.getsize(path), int(os.path.getmtime(path))))
    return out


def resolve_content_path(course):
    """The file a download for this product serves, or None.

    Order: the canonical bundle name inside CONTENT_DIR/<product>/, then
    the newest zip staged there, then the legacy bundle at
    CONTENT_DIR/<bundle file> (pre-upload-path staging location).
    """
    files = staged_files(course["key"])
    for name, _size, _mtime in files:
        if name == course["file"]:
            return safe_join(product_dir(course["key"]), name)
    if files:
        newest = max(files, key=lambda f: f[2])
        return safe_join(product_dir(course["key"]), newest[0])
    legacy = safe_join(CONTENT_DIR, course["file"])
    if legacy is None:
        return None
    if os.path.isfile(legacy):
        return legacy
    return None


def content_available(course):
    return resolve_content_path(course) is not None


def sanitize_filename(name, allowed_exts=(".zip",)):
    """Reduce an uploaded filename to a safe basename with an allowed
    extension, or None."""
    name = os.path.basename((name or "").strip().replace("\\", "/"))
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    if not name or name.startswith("."):
        return None
    if os.path.splitext(name)[1].lower() not in allowed_exts:
        return None
    if len(name) > 120:
        return None
    return name


def collection_files(collection_key):
    """All files staged in a collection: [(filename, size, mtime), ...]."""
    out = []
    d = safe_join(CONTENT_DIR, collection_key)
    if d is None:
        return out
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            path = safe_join(d, name)
            if path is None:
                continue
            if os.path.isfile(path) and not name.startswith("."):
                out.append((name, os.path.getsize(path), int(os.path.getmtime(path))))
    return out


def has_content_access(member_id, key):
    """Access check for products AND collections. Collections unlock via
    their linked course (teachback -> ccce; see COLLECTIONS note above)."""
    granted = member_access(member_id)
    if key in COLLECTION_BY_KEY:
        return COLLECTION_BY_KEY[key]["unlock_course"] in granted
    return key in granted


def parse_multipart(body, content_type):
    """Minimal stdlib multipart/form-data parser.

    Returns (fields, files): fields maps name -> str; files maps
    name -> (filename, bytes). Good enough for one browser form.
    """
    fields, files = {}, {}
    m = re.search(r"boundary=([^;]+)", content_type or "")
    if not m:
        return fields, files
    boundary = m.group(1).strip().strip('"').encode("utf-8")
    delimiter = b"--" + boundary
    for part in body.split(delimiter):
        if part in (b"", b"--", b"--\r\n", b"\r\n"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        if part == b"--":
            break
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        headers = {}
        for line in head.split(b"\r\n"):
            if b":" in line:
                k, v = line.split(b":", 1)
                headers[k.strip().lower().decode("utf-8", "replace")] = (
                    v.strip().decode("utf-8", "replace")
                )
        disp = headers.get("content-disposition", "")
        name_m = re.search(r'name="([^"]*)"', disp)
        if not name_m:
            continue
        name = name_m.group(1)
        file_m = re.search(r'filename="([^"]*)"', disp)
        if file_m is not None:
            files[name] = (file_m.group(1), data)
        else:
            fields[name] = data.decode("utf-8", "replace")
    return fields, files


def btc_quote(usd_cents):
    """Return (btc_amount_str, rate) quoted from CoinGecko, or (None, None)."""
    try:
        req = urllib.request.Request(
            BTC_RATE_URL, headers={"User-Agent": "member-site/1.0"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            rate = float(json.loads(resp.read().decode("utf-8"))["bitcoin"]["usd"])
        btc = (usd_cents / 100.0) / rate
        return f"{btc:.8f}", rate
    except Exception:
        return None, None


APPS_DATA_CACHE = {"at": 0.0, "data": None}


APPS_DATA_LOCK = threading.Lock()


APPS_DATA_TTL = 120


def _live_check(url):
    """One honest reachability check: status, timing, page title."""
    started = time.time()
    out = {
        "checked_url": url,
        "reachable": False,
        "http_status": None,
        "response_ms": None,
        "page_title": None,
        "error": None,
    }
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "911transedu-apps-feed/1.0"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            out["http_status"] = resp.status
            out["reachable"] = 200 <= resp.status < 400
            body = resp.read(65536)
        match = re.search(rb"<title[^>]*>(.*?)</title>", body, re.I | re.S)
        if match:
            out["page_title"] = (
                match.group(1).decode("utf-8", "replace").strip()[:200]
            )
    except Exception as exc:  # surfaced in the feed, never hidden
        out["error"] = "%s: %s" % (type(exc).__name__, exc)
    out["response_ms"] = int((time.time() - started) * 1000)
    return out


def websites_data():
    """All three websites, every field, as one JSON-ready record."""
    main_site = {
        "key": "main-site",
        "name": "911transedu.net — Main Site",
        "url": "https://911transedu.net",
        "domain": "911transedu.net",
        "role": "Main public website for Taylor's Transgender Patient Awareness, LLC",
        "platform": "GoDaddy Website Builder; GoDaddy is also the registrar and DNS host",
        "live_check": _live_check("https://911transedu.net"),
        "on_the_site": [
            "The company's main public website, built with GoDaddy's builder",
            "Kept as-is — owner decision 2026-11-13",
        ],
        "notes": "One of Taylor's three websites (owner record, 2026-11-13).",
    }
    training_site = {
        "key": "training-site",
        "name": "EMS Training Website",
        "url": "https://ems.911transedu.net",
        "public_link": "https://muse.ai/s/911transedu-net-website-xkk6xaxm0ib1ak/-hQ_ySKdwECtNsqmEyusrdqJDfrhiRX9-5oxqk2dnI4",
        "domain": "ems.911transedu.net",
        "role": "EMS training website — teach-backs, the Medical Wing, course information",
        "platform": "Muse web app, published at the public link; built and versioned by Jasmine",
        "version": "v251 (2026-11-15) — Medical Wing expansion",
        "sections_count": 233,
        "live_check": _live_check("https://ems.911transedu.net"),
        "on_the_site": [
            "The Medical Wing — hub gathering 47 medical sections in 5 rooms",
            "All Teachbacks — 20 teach-backs, 16 groups, 42 links",
            "Amazon Hub teach-back (Flex tag)",
            "TTY Dictionary — connection terms & how data flows, per app",
            "OHA CCCE approval letter — Transgender Emergency Medicine, approved through August 5, 2029",
            "2019 Field Reference Guide sections",
            "Buy buttons point at the member site: CCCE course $15, EMSPR protocols $6,000",
        ],
        "notes": "New versions are published automatically (owner rule, 2026-11-08). The ems.911transedu.net address can lag the public link right after an update.",
    }
    member_server = {
        "key": "member-server",
        "name": "Member Server",
        "url": "https://members.911transedu.net",
        "domain": "members.911transedu.net",
        "role": "Member accounts, course sales, company portals, files library, apps hub, and the live-server gateway",
        "platform": "Taylor's own server — AWS EC2 host running the live-servers suite behind an nginx gateway on port 443",
        "live_check": {
            "source": "self — this server is answering the pull",
            "reachable": True,
            "http_status": 200,
        },
        "on_the_site": [
            "Member Desk — accounts, courses, owner roster",
            "Buy pages — CCCE course, EMSPR protocols, EMS Training Packet, Apple Air Prototypes, EMS Package, and Phonolium Package (Cash App)",
            "Department upload page",
            "Five company portals",
            "Files library",
            "Member & Server Apps hub (this app)",
            "SyncFlow demo",
        ],
        "products": [
            {
                "name": "Transgender Emergency Medicine — CCCE Course",
                "price": "$15",
                "cadence": "every two years, per provider",
                "buy_url": "https://911transedu.net/buy/ccce",
                "payment": "By credit/debit card through the product's GoDaddy Pay Link when the owner has saved one on the owner Pay Links page (buyer records the order on the site; access opens automatically — no confirmation wait), or Cash App to $taylorsprecher2026 — buyer puts their account email in the payment note; access opens automatically when the order is recorded.",
                "includes": "CCCE_Course_Files.zip",
            },
            {
                "name": "EMSPR Protocols",
                "price": "$6,000",
                "cadence": "every year",
                "buy_url": "https://911transedu.net/buy/emspr",
                "payment": "By credit/debit card through the product's GoDaddy Pay Link when the owner has saved one on the owner Pay Links page (buyer records the order on the site; access opens automatically — no confirmation wait), or Cash App to $taylorsprecher2026 — buyer puts their account email in the payment note; access opens automatically when the order is recorded.",
                "includes": "The full EMS protocol package; CCCE course files included",
            },
            {
                "name": "EMS Training Packet — Transgender & Non-Binary Patient Care",
                "price": "$15",
                "cadence": "one-time purchase (no auto-renewal)",
                "buy_url": "https://911transedu.net/buy/packet",
                "payment": "By credit/debit card through the product's GoDaddy Pay Link when the owner has saved one on the owner Pay Links page (buyer records the order on the site; access opens automatically — no confirmation wait), or Cash App to $taylorsprecher2026 — buyer puts their account email in the payment note; access opens automatically when the order is recorded.",
                "includes": "ems-training-packet.zip — Component 1 (EMS Quick Reference Card) and Component 2 (EMS Classroom Training Handout), August 2026; Component 3 is not yet available",
            },
            {
                "name": "Apple Air Prototypes — Full Set (7 Interactive Prototypes)",
                "price": "$15",
                "cadence": "one-time purchase (no auto-renewal)",
                "buy_url": "https://911transedu.net/buy/prototypes",
                "payment": "By credit/debit card through the product's GoDaddy Pay Link when the owner has saved one on the owner Pay Links page (buyer records the order on the site; access opens automatically — no confirmation wait), or Cash App to $taylorsprecher2026 — buyer puts their account email in the payment note; access opens automatically when the order is recorded.",
                "includes": "apple-air-prototypes.zip — all seven interactive prototypes; they also stay free to view in the browser on the Apple Air Prototypes page",
            },
            {
                "name": "EMS Package",
                "price": "$20",
                "cadence": "one-time purchase (no auto-renewal)",
                "buy_url": "https://911transedu.net/buy/emspackage",
                "payment": "By credit/debit card through the product's GoDaddy Pay Link when the owner has saved one on the owner Pay Links page (buyer records the order on the site; access opens automatically — no confirmation wait), or Cash App to $taylorsprecher2026 — buyer puts their account email in the payment note; access opens automatically when the order is recorded.",
                "includes": "ems-package.zip — the EMS Package document (original + full text rendering + README): Phonolium matrix analyses, the EMS/clinical training audit log, the legal/evidentiary audit bundle log, and the ACS + Cyanide word-matrix extractions; a distinct document from the EMS Training Packet. Since 2026-12-31 the Phonolium Package is included: one purchase opens both packages",
            },
            {
                "name": "Phonolium Package — Complete Reference and Study Guide",
                "price": "Included with the EMS Package",
                "cadence": "one-time purchase (no auto-renewal)",
                "buy_url": "https://911transedu.net/buy/phonolium",
                "payment": "Not sold separately — since 2026-12-31 the Phonolium Package comes with the EMS Package ($20); one EMS Package purchase opens both packages on the buyer's account.",
                "includes": "phonolium-package.zip — the complete reference and study guide for the Phonolium word-matrix system (original Word document + full text rendering + README): structural evolution, full matrix flowchart, practice problem set, manual reference",
            },
        ],
        "portals": [
            {"name": "Hillsboro Fire & Rescue", "url": "https://members.911transedu.net/portal/hillsboro"},
            {"name": "Woodburn Ambulance", "url": "https://members.911transedu.net/portal/woodburn"},
            {"name": "Monitor RFPD", "url": "https://members.911transedu.net/portal/monitor"},
            {"name": "OHA EMS", "url": "https://members.911transedu.net/portal/oha"},
            {"name": "State of Maine", "url": "https://members.911transedu.net/portal/maine"},
        ],
        "files_library": {
            "url": "https://members.911transedu.net/files/",
            "entries_listed": 1088,
            "downloadable_files": 747,
            "downloadable_size": "214.4 MB",
            "on_file_available_on_request": 255,
            "held_name_only_no_download": 66,
            "counts_as_of": "2026-11-13",
            "held_note": "Held entries are paid course material, credential/SENSITIVE items, and other people's private records — listed by name only, never downloadable",
        },
        "apps_hub": {
            "url": "https://members.911transedu.net/members/apps",
            "data_feed": "https://members.911transedu.net/members/apps/data",
        },
        "notes": "Sales run on this server only (owner decision, 2026-11-12). Cards run through GoDaddy Pay Links (owner's choice, 2026-11-15): one link per product saved on the owner Pay Links page, buyers record an order on the site, unlock confirmed in the roster; Pay Links are one-time per period on each product's cadence. Cash App to $taylorsprecher2026 remains the no-fee option.",
    }
    live_servers = [
        {"name": "MacLAN", "url": "https://maclan.911transedu.net", "gateway_path": "/maclan/", "purpose": "Dashboard for the Macs and the home network", "access": "Public page"},
        {"name": "Xbox Cloud Saves", "url": "https://xbox.911transedu.net", "gateway_path": "/xbox/", "purpose": "Back up and restore Xbox save files through the cloud", "access": "Public page"},
        {"name": "Wyze Bridge", "url": "https://wyze.911transedu.net", "gateway_path": "/wyze/", "purpose": "Camera bridge status page — a status/dashboard demo; the real bridge needs a home-LAN host", "access": "Public page"},
        {"name": "USB-SOVEREIGN", "url": "https://usb.911transedu.net", "gateway_path": "/usb/", "purpose": "Serial bridge control for USB devices, Python-powered", "access": "Public page"},
        {"name": "AirCore", "url": "https://aircore.911transedu.net", "gateway_path": "/aircore/", "purpose": "The BlackBerry LAN bridge", "access": "Public page"},
        {"name": "FMP-1.0", "url": "https://fmp.911transedu.net", "gateway_path": "/fmp/", "purpose": "Forensic Motion Protocol — motion capture and review", "access": "Public page"},
        {"name": "Cell Tower LAN", "url": "https://celltower.911transedu.net", "gateway_path": "/celltower/", "purpose": "Cell tower and LAN signal watch; Dashboard 2 at /celltower/dashboard2.html", "access": "Public page"},
        {"name": "Spec Matrix", "url": "https://specmatrix.911transedu.net", "gateway_path": "/specmatrix/", "purpose": "Every live server's spec sheet, side by side", "access": "Public page"},
        {"name": "SyncFlow", "url": "https://members.911transedu.net/syncflow/", "gateway_path": "/syncflow/", "purpose": "SyncFlow demo", "access": "Public page — demo data only"},
        {"name": "Personal proxy", "url": None, "gateway_path": "/proxy (via the specmatrix vhost)", "purpose": "Shadowsocks proxy; clients exit with the server's address", "access": "Private — share link held by the owner only, never published"},
        {"name": "WireGuard VPN", "url": None, "endpoint": "52.41.84.116, UDP 51820 (published directly on the host)", "purpose": "Phone VPN — full tunnel; peers: taylor (owner's phone) and phone2–phone5, reserved for 911app downloaders, one config each", "access": "Config issued per person by the owner; key material is never a field in this feed"},
    ]
    return {
        "feed": "911transedu websites — all fields",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "owner_local_timezone": "America/Los_Angeles",
        "websites": [main_site, training_site, member_server],
        "live_servers": live_servers,
        "pull": {
            "this_feed_json": "https://members.911transedu.net/members/apps/data",
            "apps_hub": "https://members.911transedu.net/members/apps",
        },
    }


def apps_data():
    """The websites feed, cached briefly so pulls stay cheap."""
    now = time.time()
    with APPS_DATA_LOCK:
        cached = APPS_DATA_CACHE["data"]
        if cached is not None and now - APPS_DATA_CACHE["at"] < APPS_DATA_TTL:
            return cached
    data = websites_data()
    with APPS_DATA_LOCK:
        APPS_DATA_CACHE["at"] = time.time()
        APPS_DATA_CACHE["data"] = data
    return data


# -- Community Flex blocks (2026-11-22, Taylor: "Allow others to put
# theirs out" — anyone may submit, Taylor approves each one first).
# Nothing with status != 'approved' is ever rendered publicly.

def add_block_submission(name, station, block_date, start_time,
                         end_time, pay, notes, status="pending"):
    if status not in ("pending", "approved", "rejected"):
        status = "pending"
    with _lock, _db:
        cur = _db.execute(
            "INSERT INTO block_submissions (name, station, block_date, "
            "start_time, end_time, pay, notes, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (name, station, block_date, start_time, end_time, pay,
             notes, status, int(time.time())),
        )
        return cur.lastrowid


def block_submissions(status=None):
    with _lock:
        if status:
            return _db.execute(
                "SELECT * FROM block_submissions WHERE status = ? "
                "ORDER BY created_at DESC, id DESC",
                (status,),
            ).fetchall()
        return _db.execute(
            "SELECT * FROM block_submissions "
            "ORDER BY created_at DESC, id DESC"
        ).fetchall()


def set_block_submission_status(sub_id, status):
    if status not in ("pending", "approved", "rejected"):
        return False
    with _lock, _db:
        cur = _db.execute(
            "UPDATE block_submissions SET status = ? WHERE id = ?",
            (status, int(sub_id)),
        )
        return cur.rowcount > 0


# -- Auto-approval criteria for community blocks (Taylor, 2026-11-22:
# "Put up automatic criteria for approval. And post upon that
# criteria" — the criteria below, approved by Taylor as proposed).
# A submission that passes EVERY check posts immediately; one that
# fails any check waits in the owner's queue, never auto-rejected.
# This list is the single source: it drives the evaluator and is
# rendered verbatim on the submit page and the approval queue page.

BLOCK_AUTO_CRITERIA = [
    "Complete — name, station, block date, and pay are all filled in.",
    "Real date — the block date is a valid date and not in the future.",
    "Sane pay — pay reads as a dollar amount between $1 and $500.",
    "Station shape — the station is a short code of letters and "
    "numbers, like DPD2 or VOR3.",
    "No links — no web addresses anywhere in the entry.",
    "No contact info — no email addresses or phone numbers.",
    "Clean language — no profanity or abuse.",
    "Not a duplicate — not the same name, station, date, and pay "
    "as an entry already posted or waiting.",
]

_BLOCK_LINK_RE = re.compile(
    r"https?://|www\.|\.(com|net|org|io|co|me|tv|info|biz|xyz|"
    r"online|site|app)\b",
    re.IGNORECASE,
)
_BLOCK_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_BLOCK_PHONE_RE = re.compile(
    r"(\+?1[\s.\-]?)?\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}|\b\d{10}\b"
)
_BLOCK_STATION_RE = re.compile(r"^[A-Za-z0-9]{2,10}$")
_BLOCK_BAD_WORDS = (
    "fuck", "shit", "bitch", "bastard", "asshole", "whore", "slut",
    "nigger", "nigga", "faggot", "retard", "cunt", "dickhead",
    "motherfucker",
)
_BLOCK_BAD_RE = re.compile(
    r"\b(" + "|".join(re.escape(w) for w in _BLOCK_BAD_WORDS) + r")\b",
    re.IGNORECASE,
)


def _block_pay_value(pay):
    """Dollar value of a pay string, or None if it doesn't parse."""
    cleaned = re.sub(r"[$,\s]", "", pay or "")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def evaluate_block_submission(name, station, block_date, start_time,
                              end_time, pay, notes):
    """Return the list of auto-approval checks this submission
    fails (empty list = post it now). Mirrors BLOCK_AUTO_CRITERIA
    in order."""
    fails = []
    name = (name or "").strip()
    station = (station or "").strip()
    block_date = (block_date or "").strip()
    pay = (pay or "").strip()
    notes = notes or ""
    everything = " ".join(
        [name, station, block_date, pay, notes,
         start_time or "", end_time or ""]
    )

    # 1. Complete.
    if not (name and station and block_date and pay):
        fails.append("complete")

    # 2. Real date, not in the future (one day of grace for
    # timezone edges — the server runs UTC, drivers are behind it).
    try:
        day = datetime.date.fromisoformat(block_date)
        if day > datetime.date.today() + datetime.timedelta(days=1):
            fails.append("date")
    except ValueError:
        fails.append("date")

    # 3. Sane pay.
    value = _block_pay_value(pay)
    if value is None or not (1 <= value <= 500):
        fails.append("pay")

    # 4. Station shape.
    if not _BLOCK_STATION_RE.match(station):
        fails.append("station")

    # 5. No links.
    if _BLOCK_LINK_RE.search(everything):
        fails.append("links")

    # 6. No contact info.
    if _BLOCK_EMAIL_RE.search(everything) or \
            _BLOCK_PHONE_RE.search(everything):
        fails.append("contact")

    # 7. Clean language.
    if _BLOCK_BAD_RE.search(everything):
        fails.append("language")

    # 8. Not a duplicate of a posted or waiting entry.
    if name and station and block_date and value is not None:
        with _lock:
            rows = _db.execute(
                "SELECT name, station, block_date, pay FROM "
                "block_submissions WHERE status IN ('pending', "
                "'approved')"
            ).fetchall()
        for r in rows:
            if (
                r["name"].strip().lower() == name.lower()
                and r["station"].strip().upper() == station.upper()
                and r["block_date"].strip() == block_date
                and _block_pay_value(r["pay"]) == value
            ):
                fails.append("duplicate")
                break

    return fails


# -- Sales tracker (Taylor, 2026-11-29: "Make trackable through
# CSV" / "TRACKABLE"). One unified record of every order/sale the
# site knows about, across every rail:
#   * manual_orders — the manual rails recorded on this site:
#     Cash App ('cashapp'), GoDaddy Pay Link card orders
#     ('godaddy'), and Bitcoin ('bitcoin') — auto-processed at
#     placement since 2026-11-30 (access granted immediately, the
#     row stamped confirmed_by='auto-processed').
#   * payments — the legacy payments table (no rail was ever
#     recorded on it, so its rows export with rail 'unknown').
#   * the payment ledger's sales feed — Authorize.net card/ACH
#     charges, which live only in that service; pulled through its
#     admin-gated GET /ledger/sales rather than duplicated here.
# The owner downloads it at /members/desk/sales.csv; the same
# builder generates the owner's snapshot file.

SALES_CSV_COLUMNS = [
    "date_time",
    "order_id",
    "product_key",
    "product_name",
    "amount_usd",
    "rail",
    "buyer_email",
    "status",
    "grant_state",
]


def _pacific_iso(epoch):
    """ISO-8601 timestamp in America/Los_Angeles for a Unix epoch.

    The US Pacific DST rules are computed directly (PDT runs from
    the second Sunday of March at 02:00 local to the first Sunday
    of November at 02:00 local) so the slim container needs no
    tzdata package.
    """
    epoch = int(epoch)
    utc = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)

    def nth_sunday(year, month, n):
        first = datetime.date(year, month, 1)
        offset = (6 - first.weekday()) % 7  # weekday(): Sunday == 6
        return first + datetime.timedelta(days=offset + 7 * (n - 1))

    start = datetime.datetime.combine(
        nth_sunday(utc.year, 3, 2), datetime.time(10, 0),
        datetime.timezone.utc)  # 02:00 PST = 10:00 UTC
    end = datetime.datetime.combine(
        nth_sunday(utc.year, 11, 1), datetime.time(9, 0),
        datetime.timezone.utc)  # 02:00 PDT = 09:00 UTC
    hours = -7 if start <= utc < end else -8
    local = utc + datetime.timedelta(hours=hours)
    return local.strftime("%Y-%m-%dT%H:%M:%S") + f"{hours:+03d}:00"


def ledger_sales():
    """Card/ACH sales rows from the payment ledger's sales feed.

    Returns [] when no feed is configured. Raises on any failure —
    the caller fails the whole export rather than serving a
    partial CSV.
    """
    if not PAYLEDGER_SALES_URL:
        return []
    req = urllib.request.Request(
        PAYLEDGER_SALES_URL,
        headers={
            "User-Agent": "member-site sales-tracker/1.0",
            "X-Admin-Token": PAYLEDGER_ADMIN_TOKEN,
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        doc = json.loads(resp.read().decode("utf-8"))
    return doc.get("sales") or []


# -- Card/ACH grants: access follows the approved charge
# (Taylor, 2026-12-09: "Always flip on once payment is received"
# — for all payers). The buy-page card/ACH checkouts run entirely
# in the payment-ledger service: an approved charge is captured
# there and appears in its sales feed, but the ledger cannot
# write this site's access table. This sweep is the pipeline the
# enforcement comments above describe: it reads the feed and
# turns each completed card/ACH sale into the buyer's access
# here, so the grant lands at the approved charge — never on a
# manual-rail recording, which still waits for the owner's
# Confirm receipt.

def grant_approved_ledger_sales():
    """Grant access for approved Authorize.net card/ACH charges.

    For every sales-feed row not processed before whose status is
    'completed' (an approved, captured charge) on the card or ACH
    rail, with a buyer email that names a member account and a
    product in the catalog: grant the product to that account,
    and close out any still-pending manual order the same member
    holds for the same product — the order is paid, by the
    charge — stamped confirmed_by AUTO_PROCESSED_BY, so the
    record never claims the owner confirmed a manual payment.

    Each evaluated sale is recorded in ledger_grants by its
    ledger order id, so a sale grants exactly once and an owner's
    later revocation is never overridden by an old charge. A sale
    whose buyer email has not landed yet (the ledger reads it
    back from the checkout receipt, written just after the charge
    commits) is left unrecorded for the next sweep. Manual-rail
    rows are never created or granted here beyond the close-out
    above. Returns the list of (member_id, course_key) grants.
    Raises when the feed cannot be read — the caller fails soft.
    """
    sales = ledger_sales()
    now = int(time.time())
    with _lock:
        processed = {
            r["order_id"]
            for r in _db.execute("SELECT order_id FROM ledger_grants")
        }
        member_by_email = {
            r["email"].lower(): r["id"]
            for r in _db.execute("SELECT id, email FROM members").fetchall()
        }
    grants = []
    for s in sales:
        order_id = s.get("order_id") or ""
        if not order_id or order_id in processed:
            continue
        if (s.get("status") or "") != "completed":
            continue
        if (s.get("rail") or "") not in ("card", "ach"):
            continue
        email = (s.get("buyer_email") or "").strip().lower()
        if not email:
            continue
        product_key = s.get("product_key") or ""
        member_id = member_by_email.get(email)
        # A sale's product key usually names one catalog product;
        # the add-on order keys (catalog.ORDER_GRANT_KEYS) name
        # the set their purchase opens — the $20 EMS Package +
        # Phonolium bundle grants both, the $5 add-on grants
        # Phonolium alone (Taylor, 2026-12-11).
        grant_keys = grant_keys_for(product_key)
        granted_keys = []
        with _lock, _db:
            if member_id is not None and all(
                    k in COURSE_BY_KEY for k in grant_keys):
                for key in grant_keys:
                    cur = _db.execute(
                        "INSERT OR IGNORE INTO access "
                        "(member_id, course_key) VALUES (?, ?)",
                        (member_id, key),
                    )
                    if cur.rowcount:
                        granted_keys.append(key)
                # The charge pays the buyer's pending manual
                # orders for what it bought: each granted product,
                # and an order recorded under the sale's own key
                # (a pending $20 bundle order is paid by the $20
                # bundle charge).
                for key in set(grant_keys) | {product_key}:
                    _db.execute(
                        "UPDATE manual_orders SET status = 'confirmed', "
                        "confirmed_at = ?, confirmed_by = ? "
                        "WHERE member_id = ? AND course_key = ? "
                        "AND status = 'pending'",
                        (now, AUTO_PROCESSED_BY, member_id, key),
                    )
            _db.execute(
                "INSERT OR IGNORE INTO ledger_grants "
                "(order_id, member_id, course_key, trans_id, granted, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (order_id, member_id, product_key,
                 s.get("trans_id") or "", 1 if granted_keys else 0, now),
            )
        processed.add(order_id)
        grants.extend((member_id, key) for key in granted_keys)
    return grants


def _product_name(product_key):
    if product_key in ORDER_KEY_NAMES:
        return ORDER_KEY_NAMES[product_key]
    course = COURSE_BY_KEY.get(product_key)
    return course["name"] if course else product_key


def _sales_db_part():
    """The site-database rows of sales_rows() (manual-rail
    orders, legacy payments, historical sales) plus the access /
    member lookups the ledger half also needs. Returns
    (rows, access_by_member, member_by_email)."""
    rows = []
    with _lock:
        manual = _db.execute(
            "SELECT o.*, m.email AS member_email FROM manual_orders o "
            "JOIN members m ON m.id = o.member_id"
        ).fetchall()
        legacy = _db.execute(
            "SELECT p.*, m.email AS member_email FROM payments p "
            "JOIN members m ON m.id = p.member_id"
        ).fetchall()
        historical = _db.execute(
            "SELECT * FROM historical_sales"
        ).fetchall()
        access_by_member = {}
        for r in _db.execute(
            "SELECT member_id, course_key FROM access"
        ).fetchall():
            access_by_member.setdefault(r["member_id"], set()).add(
                r["course_key"])
        member_by_email = {
            r["email"].lower(): r["id"]
            for r in _db.execute("SELECT id, email FROM members").fetchall()
        }

    for o in manual:
        granted = o["course_key"] in access_by_member.get(o["member_id"], set())
        rows.append({
            "epoch": o["created_at"],
            "date_time": _pacific_iso(o["created_at"]),
            "order_id": f"manual-{o['id']}",
            "product_key": o["course_key"],
            "product_name": _product_name(o["course_key"]),
            "amount_usd": f"{o['usd_cents'] / 100:.2f}",
            "rail": o["method"],
            "buyer_email": o["member_email"],
            "status": {"pending": "pending",
                       "confirmed": "completed"}.get(o["status"], o["status"]),
            "grant_state": "granted" if granted else "not_granted",
        })
    for p in legacy:
        granted = p["course_key"] in access_by_member.get(p["member_id"], set())
        rows.append({
            "epoch": p["created_at"],
            "date_time": _pacific_iso(p["created_at"]),
            "order_id": f"payment-{p['id']}",
            "product_key": p["course_key"],
            "product_name": _product_name(p["course_key"]),
            "amount_usd": (f"{p['amount_cents'] / 100:.2f}"
                           if p["amount_cents"] is not None else ""),
            "rail": "unknown",
            "buyer_email": p["member_email"],
            "status": "completed",
            "grant_state": "granted" if granted else "not_granted",
        })
    for h in historical:
        member_id = member_by_email.get((h["buyer_email"] or "").lower())
        if member_id is None and h["buyer_phone"]:
            # Phone-only buyers hold phone-keyed accounts (their
            # phone digits are the account identifier).
            member_id = member_by_email.get(h["buyer_phone"])
        granted = bool(
            member_id
            and h["course_key"] in access_by_member.get(member_id, set()))
        rows.append({
            "epoch": h["created_at"],
            "date_time": _pacific_iso(h["created_at"]),
            "order_id": h["ref"],
            "product_key": h["course_key"],
            "product_name": _product_name(h["course_key"]),
            "amount_usd": f"{h['usd_cents'] / 100:.2f}",
            "rail": h["method"],
            "buyer_email": h["buyer_email"],
            "status": "completed",
            "grant_state": "granted" if granted else "not_granted",
        })
    return rows, access_by_member, member_by_email


def sales_rows_db_only():
    """The site-database half of sales_rows(), newest first —
    everything except the payment-ledger feed rows. Used by the
    Shop Admin page as its fallback when the ledger feed does
    not answer, so the page still shows real (if partial)
    figures with a banner saying which rows are missing.
    sales_rows() itself keeps its fail-whole contract for the
    CSV export."""
    rows, _, _ = _sales_db_part()
    rows.sort(key=lambda r: (-r["epoch"], r["order_id"]))
    return rows


def sales_rows():
    """Every recorded order/sale across all rails, newest first.

    Each row is a dict keyed by SALES_CSV_COLUMNS plus 'epoch'
    (the sort key). grant_state is read from the access table:
    'granted' when the buyer's account holds the product.
    """
    rows, access_by_member, member_by_email = _sales_db_part()
    for s in ledger_sales():
        try:
            epoch = int(datetime.datetime.fromisoformat(
                (s.get("created_at") or "").replace("Z", "+00:00")
            ).timestamp())
        except (ValueError, OverflowError):
            epoch = 0
        product_key = s.get("product_key") or ""
        member_id = member_by_email.get((s.get("buyer_email") or "").lower())
        granted = bool(
            member_id and product_key
            and any(k in access_by_member.get(member_id, set())
                    for k in grant_keys_for(product_key)))
        amount_minor = s.get("amount_minor")
        rows.append({
            "epoch": epoch,
            "date_time": _pacific_iso(epoch) if epoch else (s.get("created_at") or ""),
            "order_id": s.get("order_id") or "",
            "product_key": product_key,
            "product_name": _product_name(product_key) if product_key else "",
            "amount_usd": (f"{amount_minor / 100:.2f}"
                           if amount_minor is not None else ""),
            "rail": s.get("rail") or "unknown",
            "buyer_email": s.get("buyer_email") or "",
            "status": s.get("status") or "",
            "grant_state": "granted" if granted else "not_granted",
        })
    rows.sort(key=lambda r: (-r["epoch"], r["order_id"]))
    return rows


def sales_csv_text():
    """The full sales tracker CSV (header + all rows)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(SALES_CSV_COLUMNS)
    for row in sales_rows():
        writer.writerow([row[col] for col in SALES_CSV_COLUMNS])
    return buf.getvalue()


HISTORICAL_BACKFILL_NOTE = (
    "Historical GoDaddy sale backfilled 2026-11-29 at Taylor's direction"
)


def backfill_historical_sales(sales):
    """Insert historical (off-site) sales into historical_sales.

    Each sale is a dict with keys: ref (the export's order_id,
    'HIST-'-prefixed, the idempotency key), buyer_name, buyer_email
    ('' for phone-only buyers), buyer_phone (digits, '' when the
    buyer has an email; used to match phone-keyed accounts for
    grant_state), course_key, method (rail),
    usd_cents, sale_date ('YYYY-MM-DD'). The stored created_at is
    noon UTC on the sale date, which renders as the same calendar
    date in America/Los_Angeles. INSERT OR IGNORE on ref makes
    re-runs no-ops. These records never create member accounts and
    never grant access. Returns (inserted, skipped_existing).
    """
    inserted = 0
    skipped = 0
    now = int(time.time())
    with _lock, _db:
        for s in sales:
            day = datetime.date.fromisoformat(s["sale_date"])
            epoch = int(datetime.datetime(
                day.year, day.month, day.day, 12, 0,
                tzinfo=datetime.timezone.utc).timestamp())
            cur = _db.execute(
                "INSERT OR IGNORE INTO historical_sales "
                "(ref, buyer_name, buyer_email, buyer_phone, course_key, "
                "method, usd_cents, note, created_at, backfilled_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (s["ref"], s["buyer_name"], s["buyer_email"],
                 s.get("buyer_phone", ""), s["course_key"], s["method"],
                 int(s["usd_cents"]), HISTORICAL_BACKFILL_NOTE, epoch, now),
            )
            if cur.rowcount:
                inserted += 1
            else:
                skipped += 1
    return inserted, skipped
