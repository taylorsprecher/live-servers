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

# 4. Controller wraps EVERY port at construction
ports = {name: SimulatedSerialPort(name, baudrate=9600)
         for name in ALL_SOURCES + ["COM3", "COM4"]}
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
assert snap["wrapper"]["total_violations"] == 0

# 5. End-to-end: a wrapped pair still forwards byte-identically
async def flow():
    ctl.ports["COM1"].feed(b"ping")
    await ctl._process_serial()
asyncio.run(flow())
assert bytes(ctl.ports["COM2"].wrapped_port.tx_capture) == b"ping"

print("wrapper checks: ALL PASSED")
