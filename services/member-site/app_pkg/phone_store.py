"""Website Phone (Route B) — WebRTC signaling + the obligation log.

Built 2026-11-30 at Taylor's direction ("Make phone through website
keep obligation under phone to website" -> Route B scoped -> "Start
with Route B"). Signed-in members call each other through the member
site: the browser media is WebRTC peer-to-peer, so NO audio ever
touches or is stored on this server — this module only brokers the
signaling exchange (offer/answer/ICE + ring state) between the two
signed-in parties of a call and writes the obligation log.

Obligation model ("keep obligation under phone to website"): a call
can only be placed from a signed-in member session, and every call —
placed, answered, declined, missed, cancelled — is written to the
append-only phone_calls table in the members database under the
initiating account (from/to member ids + emails, timestamps,
duration, outcome). Members see their own recent calls; the full
log is owner-only (the routes fail closed).

Presence is in-memory and deliberate: a member can only be rung
while their Website Phone page is open and polling. Signaling state
is in-memory too (single-process app); the obligation log in SQLite
is the durable record. Nothing here accepts input from anyone but
the two authenticated parties of a call.
"""
import secrets
import threading
import time

from .store import (
    _db,
    _lock as _db_lock,
    normalize_phone_number,
    update_member_phone,
)


_lock = threading.Lock()
_presence = {}  # member_id -> {"name", "email", "phone", "seen"}
_calls = {}     # call_id -> {"from_id", "to_id", "state", "created", "connected"}
_queues = {}    # member_id -> [message dict, ...]

PRESENCE_TTL = 30    # seconds since last poll/heartbeat to count as present
RING_TIMEOUT = 75    # seconds a call may ring before it is marked missed
MAX_SDP_CHARS = 65536
MAX_ICE_PER_CALL = 300


# -- phone numbers ------------------------------------------------------

def _member_phone(member):
    """The phone number on a member row, or '' when unset (or when
    the row predates the phone_number column)."""
    try:
        return member["phone_number"] or ""
    except (IndexError, KeyError):
        return ""


def set_own_number(member, raw):
    """Save the signed-in member's own phone number — the route
    only ever passes the session's own member row, so one member
    can never set another's number. Returns (True, stored_value)
    or (False, 'bad_number'). Empty input clears the number."""
    value = normalize_phone_number(raw)
    if value is None:
        return False, "bad_number"
    update_member_phone(member["id"], value)
    with _lock:
        if member["id"] in _presence:
            _presence[member["id"]]["phone"] = value
    return True, value


# -- presence -----------------------------------------------------------

def touch_presence(member):
    with _lock:
        _presence[member["id"]] = {
            "name": member["name"],
            "email": member["email"],
            "phone": _member_phone(member),
            "seen": int(time.time()),
        }


def present_members(exclude_id):
    """Members whose phone page is open right now (polling within
    the TTL), excluding the requester. Names/emails/phone numbers
    come from the presence record the member's own session
    registered — the directory is only ever served to signed-in
    members."""
    _expire_calls()
    now = int(time.time())
    with _lock:
        return [
            {"id": mid, "name": p["name"], "email": p["email"],
             "phone": p.get("phone", "")}
            for mid, p in sorted(_presence.items())
            if mid != exclude_id and now - p["seen"] <= PRESENCE_TTL
        ]


def _is_present(member_id):
    p = _presence.get(member_id)
    return bool(p) and int(time.time()) - p["seen"] <= PRESENCE_TTL


# -- obligation log -----------------------------------------------------

def _log_start(call_id, caller, callee, now):
    with _db_lock, _db:
        _db.execute(
            "INSERT INTO phone_calls (call_id, from_member_id, from_email, "
            "from_phone, to_member_id, to_email, to_phone, initiated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (call_id, caller["id"], caller["email"],
             _member_phone(caller), callee["id"], callee["email"],
             _member_phone(callee), now),
        )


def _log_connected(call_id, now):
    with _db_lock, _db:
        _db.execute(
            "UPDATE phone_calls SET connected_at = ? WHERE call_id = ?",
            (now, call_id),
        )


def _log_finish(call_id, outcome, now, connected_at=None):
    duration = (now - connected_at) if connected_at else None
    with _db_lock, _db:
        _db.execute(
            "UPDATE phone_calls SET ended_at = ?, duration_seconds = ?, "
            "outcome = ? WHERE call_id = ?",
            (now, duration, outcome, call_id),
        )


def _row_dict(r):
    return {
        "call_id": r["call_id"],
        "rail": r["rail"] or "site",
        "dialed_number": r["dialed_number"] or "",
        "from_email": r["from_email"],
        "from_phone": r["from_phone"] or "",
        "to_email": r["to_email"],
        "to_phone": r["to_phone"] or "",
        "initiated_at": r["initiated_at"],
        "connected_at": r["connected_at"],
        "ended_at": r["ended_at"],
        "duration_seconds": r["duration_seconds"],
        "outcome": r["outcome"] or "in progress",
    }


def log_pstn_attempt(member, dialed_number, outcome):
    """One obligation-log row for a Route A dialer attempt
    (app_pkg/pstn.py). The callee is not a member: to_member_id
    is 0, to_email '', and the dialed number itself is the record
    (dialed_number, mirrored into to_phone). The provider carries
    the media, so the server never learns a duration — the row is
    complete at insert (initiated = ended = now, no duration).
    Outcomes: initiated (session minted), blocked (PSTN not
    configured), failed (provider error). Returns the call_id."""
    now = int(time.time())
    call_id = "pstn-" + secrets.token_urlsafe(9)
    with _db_lock, _db:
        _db.execute(
            "INSERT INTO phone_calls (call_id, rail, from_member_id, "
            "from_email, from_phone, to_member_id, to_email, "
            "to_phone, dialed_number, initiated_at, ended_at, "
            "outcome) VALUES (?, 'pstn', ?, ?, ?, 0, '', ?, ?, ?, "
            "?, ?)",
            (call_id, member["id"], member["email"],
             _member_phone(member), dialed_number, dialed_number,
             now, now, outcome),
        )
    return call_id


def recent_calls(member_id, limit=20):
    """The obligation log for one account: calls they placed or
    received, newest first."""
    with _db_lock:
        rows = _db.execute(
            "SELECT * FROM phone_calls WHERE from_member_id = ? "
            "OR to_member_id = ? ORDER BY initiated_at DESC, id DESC "
            "LIMIT ?",
            (member_id, member_id, int(limit)),
        ).fetchall()
    return [_row_dict(r) for r in rows]


def all_calls(limit=50):
    """The full obligation log — owner only; the route enforces it."""
    with _db_lock:
        rows = _db.execute(
            "SELECT * FROM phone_calls ORDER BY initiated_at DESC, "
            "id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [_row_dict(r) for r in rows]


# -- call lifecycle -----------------------------------------------------

def _queue(member_id, message):
    _queues.setdefault(member_id, []).append(message)


def _party(call, member_id):
    if member_id == call["from_id"]:
        return "from"
    if member_id == call["to_id"]:
        return "to"
    return None


def _peer_id(call, member_id):
    return call["to_id"] if member_id == call["from_id"] else call["from_id"]


def _busy(member_id):
    return any(
        member_id in (c["from_id"], c["to_id"]) for c in _calls.values()
    )


def _finish(call_id, outcome, now):
    call = _calls.pop(call_id, None)
    if call is None:
        return
    _log_finish(call_id, outcome, now, call.get("connected"))
    peer_msg = {"type": "ended", "call_id": call_id, "outcome": outcome}
    _queue(call["from_id"], dict(peer_msg))
    _queue(call["to_id"], dict(peer_msg))


def _expire_calls():
    """Ringing calls that outlive RING_TIMEOUT become 'missed' —
    lazily, whenever the store is next touched."""
    now = int(time.time())
    with _lock:
        stale = [
            cid for cid, c in _calls.items()
            if c["state"] == "ringing" and now - c["created"] > RING_TIMEOUT
        ]
    for cid in stale:
        with _lock:
            call = _calls.get(cid)
        if call is not None:
            _finish(cid, "missed", now)


def start_call(caller, to_email, offer_sdp):
    """Place a call. Returns (True, call_id) or (False, error_code).
    Error codes: not_found, self, offline, busy, bad_offer. An
    offline or busy callee is still an obligation: the attempt is
    logged with outcome 'missed'."""
    _expire_calls()
    if not isinstance(offer_sdp, dict) or len(str(offer_sdp)) > MAX_SDP_CHARS:
        return False, "bad_offer"
    with _db_lock:
        callee = _db.execute(
            "SELECT * FROM members WHERE email = ?", (to_email or "",)
        ).fetchone()
    if callee is None:
        return False, "not_found"
    if callee["id"] == caller["id"]:
        return False, "self"
    now = int(time.time())
    call_id = secrets.token_urlsafe(12)
    with _lock:
        if _busy(caller["id"]):
            return False, "busy"
        if not _is_present(callee["id"]) or _busy(callee["id"]):
            # Logged below, outside the signaling lock.
            missed = True
        else:
            missed = False
            _calls[call_id] = {
                "from_id": caller["id"],
                "to_id": callee["id"],
                "state": "ringing",
                "created": now,
                "connected": None,
                "ice": 0,
            }
            _queue(callee["id"], {
                "type": "offer",
                "call_id": call_id,
                "from": {"id": caller["id"], "name": caller["name"],
                         "email": caller["email"],
                         "phone": _member_phone(caller)},
                "sdp": offer_sdp,
            })
    if missed:
        _log_start(call_id, caller, callee, now)
        _log_finish(call_id, "missed", now)
        return False, "offline"
    _log_start(call_id, caller, callee, now)
    return True, call_id


def signal(member, call_id, kind, payload):
    """Relay one signaling message and apply its state transition.
    Returns (True, None) or (False, error_code): not_found (no such
    open call), forbidden (not a party), bad_state, bad_kind,
    bad_payload. Kinds: answer (callee accepts — the answer SDP IS
    the acceptance), decline, hangup, cancel, ice."""
    _expire_calls()
    now = int(time.time())
    with _lock:
        call = _calls.get(call_id)
        if call is None:
            return False, "not_found"
        role = _party(call, member["id"])
        if role is None:
            return False, "forbidden"
        peer = _peer_id(call, member["id"])
        if kind == "answer":
            if role != "to" or call["state"] != "ringing":
                return False, "bad_state"
            if not isinstance(payload, dict) or len(str(payload)) > MAX_SDP_CHARS:
                return False, "bad_payload"
            call["state"] = "connected"
            call["connected"] = now
            _queue(peer, {"type": "answer", "call_id": call_id,
                          "sdp": payload})
            outcome = ("connected", None)
        elif kind == "ice":
            if call["state"] not in ("ringing", "connected"):
                return False, "bad_state"
            call["ice"] += 1
            if call["ice"] > MAX_ICE_PER_CALL:
                return False, "bad_payload"
            _queue(peer, {"type": "ice", "call_id": call_id,
                          "candidate": payload})
            outcome = (None, None)
        elif kind == "decline":
            if role != "to" or call["state"] != "ringing":
                return False, "bad_state"
            outcome = ("finish", "declined")
        elif kind in ("hangup", "cancel"):
            if call["state"] == "connected":
                outcome = ("finish", "answered")
            elif role == "from":
                outcome = ("finish", "cancelled")
            else:
                outcome = ("finish", "declined")
        else:
            return False, "bad_kind"
    action, value = outcome
    if action == "connected":
        _log_connected(call_id, now)
    elif action == "finish":
        with _lock:
            call = _calls.get(call_id)
        if call is not None:
            _finish(call_id, value, now)
    return True, None


def poll(member):
    """Refresh the member's presence and drain their signaling
    queue. The page polls continuously while open — presence IS the
    poll, so closing the page makes the member unringable within
    PRESENCE_TTL seconds."""
    touch_presence(member)
    _expire_calls()
    with _lock:
        messages = _queues.pop(member["id"], [])
    return messages
