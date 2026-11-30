"""Website Phone Route A — PSTN provider adapter (Bandwidth).

Built 2026-11-30 at Taylor's direction ("Allow any number to be
called"; provider chosen by Taylor: Bandwidth). This is the
server half of calling real phone numbers from /members/phone:

  * The configuration gate lives in app_pkg/config.py
    (PHONE_PSTN_READY — the fleet's "exists only while
    configured" pattern, same discipline as the Authorize.net ACH
    gate). Nothing in this module runs a provider call unless the
    gate is fully satisfied.
  * When configured, the server mints a short-lived Bandwidth
    WebRTC session + participant token for the signed-in member
    (Bandwidth's documented flow: POST /sessions, POST
    /participants, PUT the participant into the session, hand the
    returned token to the browser). The browser's Bandwidth WebRTC
    SDK then places the call with that token, and Bandwidth
    bridges WebRTC to the phone network. Media never touches this
    server.
  * Every dial attempt is written to the obligation log
    (phone_store.log_pstn_attempt) under the initiating account —
    including attempts refused because the gate is closed
    (outcome 'blocked'). Per-minute costs, once the account
    exists, belong to the initiating account by the same
    obligation model; NO billing is built here.
  * No call recording anywhere, ever (Taylor's standing rule):
    nothing in this flow asks the provider to record.

Secrets (BANDWIDTH_API_TOKEN / BANDWIDTH_API_SECRET) are read
from config and used only to build the provider's Basic-auth
header inside a request. They are never rendered, logged,
returned to the browser, or committed. The request shapes follow
Bandwidth's published WebRTC API pattern (base
https://api.webrtc.bandwidth.com/v1/accounts/{accountId}); they
have NOT been exercised against a live Bandwidth account — no
credentials exist yet — so the first live dial after the account
is created is the real proof, and the fake-transport tests pin
this side of the contract (URLs, auth header, token extraction).

The HTTP transport is injectable (`_transport`) so tests drive
the whole flow in-process with a fake; production uses urllib.
"""
import base64
import json
import re
import urllib.error
import urllib.request

from . import config
from .phone_store import log_pstn_attempt


API_BASE = "https://api.webrtc.bandwidth.com/v1/accounts"


class PstnError(Exception):
    """A provider call failed or answered something unusable."""


def pstn_ready():
    """The Route A gate, read live from config so the state the
    page renders and the state the dial endpoint enforces can
    never drift apart."""
    return bool(config.PHONE_PSTN_READY)


_DIAL_RE = re.compile(r"^\+[1-9]\d{6,14}$")


def normalize_dial_number(raw):
    """Normalize a dialed number to E.164-ish form, or None.

    Strips spaces/dashes/parentheses/dots; a bare 10-digit US
    number gains +1, an 11-digit number starting with 1 gains +.
    Anything else without a leading + is refused — Route A dials
    the real phone network, so the number must be unambiguous."""
    text = (raw or "").strip()
    if not text:
        return None
    digits = re.sub(r"\D", "", text)
    if text.startswith("+"):
        candidate = "+" + digits
    elif len(digits) == 10:
        candidate = "+1" + digits
    elif len(digits) == 11 and digits.startswith("1"):
        candidate = "+" + digits
    else:
        return None
    return candidate if _DIAL_RE.match(candidate) else None


# -- transport ----------------------------------------------------------

_transport = None  # tests substitute a fake; None = urllib


def _urllib_transport(method, url, headers, body):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(raw) if raw else {}
        except ValueError:
            parsed = {}
        return exc.code, parsed
    except Exception as exc:
        raise PstnError(f"provider unreachable: {type(exc).__name__}")


def _call(method, path, body=None):
    """One authenticated provider API call. Returns the parsed
    JSON body on a 2xx; raises PstnError otherwise. The auth
    header is built here and never leaves the request."""
    url = f"{API_BASE}/{config.BANDWIDTH_ACCOUNT_ID}{path}"
    auth = base64.b64encode(
        f"{config.BANDWIDTH_API_TOKEN}:{config.BANDWIDTH_API_SECRET}"
        .encode("utf-8")
    ).decode("ascii")
    headers = {
        "Authorization": f"Basic {auth}",
        "Content-Type": "application/json",
        "User-Agent": "member-site website-phone/1.0",
    }
    transport = _transport or _urllib_transport
    status, parsed = transport(method, url, headers, body)
    if not (200 <= status < 300) or not isinstance(parsed, dict):
        raise PstnError(f"provider answered status {status}")
    return parsed


# -- session minting ------------------------------------------------------

def create_call_session(member):
    """Create a Bandwidth WebRTC session + browser participant
    for the signed-in member and return {"session_id",
    "participant_id", "token"}. The token is the only credential
    the browser ever sees, and it is scoped to this participant.
    Raises PstnError on any provider failure."""
    session = _call("POST", "/sessions", {
        "tag": f"website-phone-member-{member['id']}",
    })
    session_id = session.get("id")
    if not session_id:
        raise PstnError("provider session had no id")
    created = _call("POST", "/participants", {
        "tag": f"member-{member['id']}",
        "publishPermissions": ["AUDIO"],
        "deviceType": "DESKTOP",
    })
    participant = created.get("participant") or {}
    participant_id = participant.get("id")
    token = created.get("token")
    if not participant_id or not token:
        raise PstnError("provider participant had no id/token")
    _call("PUT", f"/sessions/{session_id}/participants/{participant_id}",
          {"sessionId": session_id})
    return {
        "session_id": session_id,
        "participant_id": participant_id,
        "token": token,
    }


def dial(member, raw_number):
    """One dialer attempt from the signed-in member. Returns
    (True, result_dict) or (False, error_code): bad_number,
    pstn_not_configured, provider_error. Every attempt that
    carries a dialable number is obligation-logged, configured
    or not."""
    number = normalize_dial_number(raw_number)
    if number is None:
        return False, "bad_number"
    if not pstn_ready():
        log_pstn_attempt(member, number, "blocked")
        return False, "pstn_not_configured"
    try:
        session = create_call_session(member)
    except PstnError:
        log_pstn_attempt(member, number, "failed")
        return False, "provider_error"
    log_pstn_attempt(member, number, "initiated")
    return True, {
        "token": session["token"],
        "session_id": session["session_id"],
        "dialed": number,
        "caller_id": config.BANDWIDTH_CALLER_ID,
    }
