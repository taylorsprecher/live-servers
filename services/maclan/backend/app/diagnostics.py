"""
MacLAN Phase 2 diagnostics — the canonical diagnostic engine (Python).

Taylor, 2026-12-22: the diagnostic engine logic lives in this backend,
not in the browser or the Swift shells. This module implements, in
Python, the two subsystems from the filed MacLAN diagnostic document
(2026-11-10, variant 1), adapted to this build:

- Security & Encryption Analyzer — a staged SMP pairing simulation
  (method selection -> passkey display -> LTK derivation + AES-128-CCM
  link encryption). The browser original staged the steps with
  setTimeout and rendered DOM rows; here the staging runs on a worker
  thread, events land in an in-memory store the API serves, and every
  event is also persisted as telemetry through the callback main.py
  binds at startup.

- HCI Command Inspector — the six-command HCI table from the document,
  a packet log (host->controller commands and controller->host events),
  and command exchanges: a CMD packet is logged immediately and the
  simulated HCI_Command_Complete event follows after EVT_DELAY.

Defects in the filed snippets fixed here (plan findings F1-F4, F10):
no DOM ids, no global toast() (the panel surfaces completion through
the session state the API returns), no browser-global state shape, and
all stores are capped so logs cannot grow unbounded.

State is process-local (this is a local dev build; device/network state
lives in SQLite as before). Packet/event ids are monotonic per process.
"""

import random
import secrets
import threading
import time

# ---------------------------------------------------------------------------
# HCI command table — verbatim from the filed variant-1 document.
# ---------------------------------------------------------------------------
HCI_COMMAND_TABLE = {
    "HCI_Reset": "01 03 0C 00",
    "HCI_Set_Event_Mask": "01 01 0C 08 FF FB CF 8A 8B FF FF FF",
    "HCI_Write_LE_Host_Support": "01 6D 0C 02 01 00",
    "HCI_LE_Set_Scan_Enable": "01 0C 20 02 01 00",
    "HCI_Create_Connection": "01 05 04 0D 11 22 33 44 55 66 18 CC 01 00 00 00 00",
    "HCI_Disconnect": "01 06 04 03 01 00 13",
}

EVT_DELAY = 0.12  # seconds; the document's simulated controller latency
# SMP stage gaps in seconds (the document staged at 400 / 800 / 1400 ms).
STAGE_DELAYS = (0.4, 0.4, 0.6)

MAX_PACKETS = 300
MAX_EVENTS = 300

_STARTED = time.monotonic()
_lock = threading.Lock()
_next_id = 1

_packets: list[dict] = []          # newest last; API serves newest first
_events: list[dict] = []           # chronological (terminal order)
_sessions: dict[int, dict] = {}    # device_id -> pairing session

# Persistence callback bound by main.py: fn(source, metric, payload).
_persist = None


def bind_persist(fn) -> None:
    global _persist
    _persist = fn


def _emit(source: str, metric: str, payload: dict) -> None:
    if _persist is not None:
        try:
            _persist(source, metric, payload)
        except Exception:
            pass  # diagnostics must never take the API down


def _alloc_id() -> int:
    global _next_id
    with _lock:
        i = _next_id
        _next_id += 1
        return i


def _now_ms() -> float:
    """Milliseconds since process start — the server-side analogue of
    the document's performance.now() packet timestamps."""
    return round((time.monotonic() - _STARTED) * 1000, 2)


# ---------------------------------------------------------------------------
# HCI Command Inspector
# ---------------------------------------------------------------------------
def log_hci_packet(direction: str, ptype: str, opcode: str, raw_hex: str) -> dict:
    packet = {
        "id": _alloc_id(),
        "ts": time.time(),
        "t_ms": _now_ms(),
        "direction": direction,
        "type": ptype,
        "opcode": opcode,
        "raw_hex": raw_hex,
    }
    with _lock:
        _packets.append(packet)
        del _packets[:-MAX_PACKETS]
    _emit("hci-inspector", "hci_packet", packet)
    return packet


def list_packets(limit: int = 100) -> list[dict]:
    with _lock:
        return list(reversed(_packets))[:limit]


def command_table() -> list[dict]:
    return [
        {"opcode": name, "raw_hex": raw} for name, raw in HCI_COMMAND_TABLE.items()
    ]


def _log_command_complete(cmd_hex: str) -> None:
    time.sleep(EVT_DELAY)
    log_hci_packet(
        "CTRL -> HOST", "EVT", "HCI_Command_Complete",
        f"0E 04 01 {cmd_hex[:5]} 00",
    )


def log_exchange(opcode: str) -> dict:
    """Log one host command plus its simulated Command_Complete event.

    Returns the CMD packet; the EVT lands EVT_DELAY later, exactly as
    the filed snippet behaved (120 ms setTimeout).
    """
    raw = HCI_COMMAND_TABLE[opcode]
    packet = log_hci_packet("HOST -> CTRL", "CMD", opcode, raw)
    threading.Thread(target=_log_command_complete, args=(raw,), daemon=True).start()
    return packet


# ---------------------------------------------------------------------------
# Security & Encryption Analyzer
# ---------------------------------------------------------------------------
def _log_event(device_id: int, status: str, message: str) -> dict:
    event = {
        "id": _alloc_id(),
        "ts": time.time(),
        "time": time.strftime("%H:%M:%S", time.localtime()),
        "device_id": device_id,
        "status": status,
        "message": message,
    }
    with _lock:
        _events.append(event)
        del _events[:-MAX_EVENTS]
    _emit("security-analyzer", "smp_event", event)
    return event


def list_events(device_id: int | None = None, limit: int = 200) -> list[dict]:
    with _lock:
        events = _events
        if device_id is not None:
            events = [e for e in events if e["device_id"] == device_id]
        return list(events)[-limit:]


def list_sessions() -> list[dict]:
    with _lock:
        return [dict(s) for s in _sessions.values()]


def session_for(device_id: int) -> dict | None:
    with _lock:
        s = _sessions.get(device_id)
        return dict(s) if s else None


def generate_link_key() -> str:
    return ":".join(f"{secrets.randbelow(256):02X}" for _ in range(16))


def run_pairing(device_id: int, device_name: str,
                delays: tuple = STAGE_DELAYS, on_complete=None) -> dict:
    """Run the staged SMP simulation for one device (blocking).

    Stages mirror the filed variant-1 analyzer: SEC_INIT, PAIR_METHOD
    (Numeric Comparison / LE Secure Connections), PASSKEY_REQ with a
    random 6-digit passkey, then LINK_KEY (fresh LTK) + AUTH_SUCCESS
    and an encrypted session record. `on_complete(device_id)` runs once
    at the end (main.py uses it to advance the device state).
    """
    session = {
        "device_id": device_id,
        "device_name": device_name,
        "encrypted": False,
        "link_key": None,
        "cipher": None,
        "stage": "initiated",
        "started_at": time.time(),
        "completed_at": None,
    }
    with _lock:
        _sessions[device_id] = session

    _log_event(device_id, "SEC_INIT",
               f"Initiating Security Manager Protocol (SMP) for {device_name}...")
    time.sleep(delays[0])
    session["stage"] = "pairing_method"
    _log_event(device_id, "PAIR_METHOD",
               "Selected Pairing Method: Numeric Comparison / LE Secure Connections")
    time.sleep(delays[1])
    session["stage"] = "passkey"
    passkey = random.randint(100000, 999999)
    _log_event(device_id, "PASSKEY_REQ", f"Confirm Passkey Display: [ {passkey} ]")
    time.sleep(delays[2])

    link_key = generate_link_key()
    session.update({
        "encrypted": True,
        "link_key": link_key,
        "cipher": "AES-128-CCM",
        "stage": "complete",
        "completed_at": time.time(),
    })
    _log_event(device_id, "LINK_KEY", f"Generated Long Term Key (LTK): {link_key}")
    _log_event(device_id, "AUTH_SUCCESS",
               "Link Encrypted successfully via AES-128-CCM.")
    if on_complete is not None:
        on_complete(device_id)
    return dict(session)


def start_pairing(device_id: int, device_name: str, on_complete=None) -> dict:
    """Spawn the staged pairing run on a daemon thread; returns the
    freshly-created session snapshot (stage 'initiated')."""
    placeholder = {
        "device_id": device_id,
        "device_name": device_name,
        "encrypted": False,
        "link_key": None,
        "cipher": None,
        "stage": "initiated",
        "started_at": time.time(),
        "completed_at": None,
    }
    with _lock:
        _sessions[device_id] = placeholder
    threading.Thread(
        target=run_pairing, args=(device_id, device_name),
        kwargs={"on_complete": on_complete}, daemon=True,
    ).start()
    return dict(placeholder)
