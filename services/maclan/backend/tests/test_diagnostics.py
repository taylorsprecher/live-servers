"""Phase 2 diagnostics engine tests (Security Analyzer + HCI Inspector).

Run from backend/:  .venv/bin/python -m pytest tests/ -q
Uses a throwaway SQLite DB (MACLAN_DB_PATH) so the dev database is
never touched.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="maclan-test-")
os.environ["MACLAN_DB_PATH"] = str(Path(_TMP) / "test.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import diagnostics  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
client.__enter__()  # run startup: init_db + diagnostics persist binding


def _device(name_part: str) -> dict:
    devices = client.get("/api/devices").json()
    return next(d for d in devices if name_part in d["name"])


def test_hci_command_table_matches_filed_document():
    body = client.get("/api/diagnostics/hci/commands").json()
    table = {c["opcode"]: c["raw_hex"] for c in body["commands"]}
    assert table == {
        "HCI_Reset": "01 03 0C 00",
        "HCI_Set_Event_Mask": "01 01 0C 08 FF FB CF 8A 8B FF FF FF",
        "HCI_Write_LE_Host_Support": "01 6D 0C 02 01 00",
        "HCI_LE_Set_Scan_Enable": "01 0C 20 02 01 00",
        "HCI_Create_Connection": "01 05 04 0D 11 22 33 44 55 66 18 CC 01 00 00 00 00",
        "HCI_Disconnect": "01 06 04 03 01 00 13",
    }


def test_hci_exchange_logs_cmd_then_command_complete_evt():
    res = client.post("/api/diagnostics/hci/exchange", json={"opcode": "HCI_Reset"})
    assert res.status_code == 200
    cmd = res.json()["command"]
    assert cmd["direction"] == "HOST -> CTRL"
    assert cmd["type"] == "CMD"
    assert cmd["raw_hex"] == "01 03 0C 00"
    # The simulated controller answers after ~120 ms.
    deadline = time.time() + 3
    while time.time() < deadline:
        packets = client.get("/api/diagnostics/hci/packets").json()
        evts = [p for p in packets if p["type"] == "EVT"]
        if evts:
            break
        time.sleep(0.05)
    assert evts, "no Command_Complete event arrived"
    assert evts[0]["opcode"] == "HCI_Command_Complete"
    assert evts[0]["direction"] == "CTRL -> HOST"
    assert evts[0]["raw_hex"] == "0E 04 01 01 03 00"


def test_hci_exchange_rejects_unknown_opcode():
    res = client.post("/api/diagnostics/hci/exchange", json={"opcode": "HCI_Nope"})
    assert res.status_code == 422


def test_security_pairing_run_stages_and_session(monkeypatch):
    monkeypatch.setattr(diagnostics, "STAGE_DELAYS", (0.01, 0.01, 0.01))
    mx = _device("MX Master 3S")
    assert mx["state"] == "unpaired"
    res = client.post("/api/diagnostics/security/pair", json={"device_id": mx["id"]})
    assert res.status_code == 200

    deadline = time.time() + 5
    session = None
    while time.time() < deadline:
        state = client.get("/api/diagnostics/security").json()
        session = next(s for s in state["sessions"] if s["device_id"] == mx["id"])
        if session["stage"] == "complete":
            break
        time.sleep(0.05)
    assert session is not None and session["stage"] == "complete"
    assert session["encrypted"] is True
    assert session["cipher"] == "AES-128-CCM"
    assert session["link_key"] and len(session["link_key"].split(":")) == 16

    events = [e for e in state["events"] if e["device_id"] == mx["id"]]
    assert [e["status"] for e in events] == [
        "SEC_INIT", "PAIR_METHOD", "PASSKEY_REQ", "LINK_KEY", "AUTH_SUCCESS",
    ]
    assert "MX Master 3S" in events[0]["message"]
    # Completion advanced the device out of 'unpaired'.
    assert _device("MX Master 3S")["state"] == "paired"


def test_security_pair_rejects_unknown_and_non_bluetooth():
    assert client.post(
        "/api/diagnostics/security/pair", json={"device_id": 99999}
    ).status_code == 404
    router = _device("CenturyLink Router")
    assert client.post(
        "/api/diagnostics/security/pair", json={"device_id": router["id"]}
    ).status_code == 422


def test_security_pair_blocked_when_radio_off():
    client.put("/api/bluetooth", json={"power": False})
    try:
        airpods = _device("AirPods Max")
        res = client.post(
            "/api/diagnostics/security/pair", json={"device_id": airpods["id"]}
        )
        assert res.status_code == 409
    finally:
        client.put("/api/bluetooth", json={"power": True})


def test_device_actions_feed_hci_log():
    keychron = _device("Keychron K2")
    assert keychron["state"] == "paired"
    res = client.post(f"/api/devices/{keychron['id']}/connect")
    assert res.status_code == 200 and res.json()["state"] == "connected"
    res = client.post(f"/api/devices/{keychron['id']}/disconnect")
    assert res.status_code == 200 and res.json()["state"] == "paired"
    time.sleep(diagnostics.EVT_DELAY + 0.3)
    opcodes = [p["opcode"] for p in client.get("/api/diagnostics/hci/packets").json()]
    assert "HCI_Create_Connection" in opcodes
    assert "HCI_Disconnect" in opcodes


def test_diagnostics_output_persists_as_telemetry():
    rows = client.get("/api/telemetry?metric=smp_event&limit=50").json()
    assert rows, "SMP events were not persisted to telemetry"
    rows = client.get("/api/telemetry?metric=hci_packet&limit=50").json()
    assert rows, "HCI packets were not persisted to telemetry"
