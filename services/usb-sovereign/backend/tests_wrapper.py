"""Protective wrapper checks (Taylor, 2026-12-07: all pluggable ports
wrapped — USB, USB-C, HDMI). Plain-assert style, same as the suite."""
import asyncio
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from simulated_ports import SimulatedSerialPort
from port_wrapper import ProtectivePortWrapper, wrap_all_ports, CONNECTOR_TYPES
from controller import UnifiedSerialController, EventLog, ALL_SOURCES
from sinks import MqttIoTStubSink, S3BatchLoggerStub, DynamoDbStubSink

# 1. Byte purity: bytes pass through unchanged (R1)
raw = SimulatedSerialPort("COM1", baudrate=9600)
w = ProtectivePortWrapper(raw, connector="USB")
payload = bytes(range(256))
w.feed(payload)
assert raw.in_waiting == 256
out = w.read(w.in_waiting)
assert out == payload, "wrapper must not mutate bytes"
w.write(b"\x41\xa0mirror")
assert bytes(raw.tx_capture) == b"\x41\xa0mirror"
assert w.bytes_read == 256 and w.bytes_written == 8
assert w.violations == 0

# 2. Closed-port guard: write/read/feed refused + violation recorded
raw.close()
assert w.write(b"x") == 0
assert w.read(1) == b""
w.feed(b"y")
assert w.violations == 3
assert w.last_violation["kind"] == "feed_on_closed_port"
assert raw.bytes_transmitted == 8, "refused write must not reach the port"

# 3. Connector map covers the named types
assert CONNECTOR_TYPES["COM_HDMI1"] == "HDMI"
assert CONNECTOR_TYPES["CELL"] == "USB-C"
assert CONNECTOR_TYPES["ZILTB"] == "USB-C"
assert CONNECTOR_TYPES["Sport"] == "USB"
assert CONNECTOR_TYPES["Coort"] == "Lightning"
assert CONNECTOR_TYPES["CELL_LAN"] == "cellular"

# 3b. Dual wire (2026-12-14): twins keep their original's connector;
# the Bluetooth pair is Bluetooth; the second cellular paths match
# the first (USB-C uplink, cellular LAN).
assert CONNECTOR_TYPES["COM1_DW"] == "USB"
assert CONNECTOR_TYPES["COM2_DW"] == "USB"
assert CONNECTOR_TYPES["Sport_DW"] == "USB"
assert CONNECTOR_TYPES["Coort_DW"] == "Lightning"
assert CONNECTOR_TYPES["COM3_DW"] == "USB"
assert CONNECTOR_TYPES["COM4_DW"] == "USB"
assert CONNECTOR_TYPES["COM_HDMI1_DW"] == "HDMI"
assert CONNECTOR_TYPES["COM_HDMI2_DW"] == "HDMI"
assert CONNECTOR_TYPES["COM_BT1"] == "Bluetooth"
assert CONNECTOR_TYPES["COM_BT2"] == "Bluetooth"
assert CONNECTOR_TYPES["CELL2"] == "USB-C"
assert CONNECTOR_TYPES["CELL_LAN2"] == "cellular"

# 4. Controller wraps EVERY port at construction
ports = {name: SimulatedSerialPort(name, baudrate=9600)
         for name in ALL_SOURCES + ["COM3", "COM4", "COM3_DW", "COM4_DW"]}
ctl = UnifiedSerialController(ports, MqttIoTStubSink(), S3BatchLoggerStub(),
                              DynamoDbStubSink(), EventLog())
assert all(isinstance(p, ProtectivePortWrapper)
           for p in ctl.ports.values()), "no port may be left unwrapped"
snap = ctl.status_snapshot()
assert snap["wrapper"]["all_wrapped"] is True
assert snap["wrapper"]["wrapped_ports"] == len(ports)
assert snap["wrapper"]["ports"]["COM_HDMI1"]["connector"] == "HDMI"
assert snap["wrapper"]["ports"]["CELL"]["connector"] == "USB-C"
assert snap["wrapper"]["ports"]["Coort"]["connector"] == "Lightning"
assert snap["wrapper"]["ports"]["CELL_LAN"]["connector"] == "cellular"
assert snap["wrapper"]["ports"]["COM1_DW"]["connector"] == "USB"
assert snap["wrapper"]["ports"]["COM_HDMI1_DW"]["connector"] == "HDMI"
assert snap["wrapper"]["ports"]["COM_BT1"]["connector"] == "Bluetooth"
assert snap["wrapper"]["ports"]["CELL2"]["connector"] == "USB-C"
assert snap["wrapper"]["ports"]["CELL_LAN2"]["connector"] == "cellular"
assert snap["wrapper"]["total_violations"] == 0

# 4b. Dual-wire status section names every second wire
dw = snap["dual_wire"]
assert {"pair": "COM1<->COM2", "twin_pair": "COM1_DW<->COM2_DW"} in dw["twin_pairs"]
assert {"pair": "Sport<->Coort", "twin_pair": "Sport_DW<->Coort_DW"} in dw["twin_pairs"]
assert {"pair": "COM_HDMI1<->COM_HDMI2",
        "twin_pair": "COM_HDMI1_DW<->COM_HDMI2_DW"} in dw["twin_pairs"]
assert dw["bluetooth_pair"] == "COM_BT1<->COM_BT2"
assert dw["cellular_uplinks"] == ["CELL", "CELL2"]
assert dw["cellular_lan_ports"] == ["CELL_LAN", "CELL_LAN2"]
assert dw["mirror_twins"] == {"COM3": "COM3_DW", "COM4": "COM4_DW"}

# 5. End-to-end: a wrapped pair still forwards byte-identically
async def flow():
    ctl.ports["COM1"].feed(b"ping")
    await ctl._process_serial()
asyncio.run(flow())
assert bytes(ctl.ports["COM2"].wrapped_port.tx_capture) == b"ping"

# 6. Dual wire end-to-end: twin pairs and the Bluetooth pair forward
# byte-identically, independently of their first wires; a mirrored
# surge frame lands on BOTH mirror wires.
async def dual_flow():
    ctl.ports["COM1_DW"].feed(b"wire2")
    ctl.ports["COM_HDMI2_DW"].feed(b"hdmi2")
    ctl.ports["COM_BT1"].feed(b"bt-pair")
    ctl.ports["LH"].feed(b"\x41\xa0\x30SURGE")
    await ctl._process_serial()
asyncio.run(dual_flow())
assert bytes(ctl.ports["COM2_DW"].wrapped_port.tx_capture) == b"wire2"
assert bytes(ctl.ports["COM_HDMI1_DW"].wrapped_port.tx_capture) == b"hdmi2"
assert bytes(ctl.ports["COM_BT2"].wrapped_port.tx_capture) == b"bt-pair"
assert bytes(ctl.ports["COM3"].wrapped_port.tx_capture) == b"\x41\xa0\x30SURGE"
assert bytes(ctl.ports["COM3_DW"].wrapped_port.tx_capture) == b"\x41\xa0\x30SURGE"
assert ctl.mirror_stats["COM3_DW"]["frames"] == 1
snap = ctl.status_snapshot()
assert snap["mirrors"]["COM3_DW"]["twin_of"] == "COM3"
assert snap["wrapper"]["total_violations"] == 0

print("wrapper checks: ALL PASSED")
