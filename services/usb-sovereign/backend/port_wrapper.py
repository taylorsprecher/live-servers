"""ProtectivePortWrapper — the protective wrapper for every pluggable
bridge port (Taylor, 2026-12-07: "Protect all Ports with wrapper" /
"USB USB-C. HDMI" / "All pluggable").

Every port object the controller holds — the USB pairs, the HDMI pair,
the USB-C uplinks, the mirror targets, and the ingest feeds — is
wrapped at controller construction, so no port is left as the
unprotected exception (Taylor's equal-protections standard,
2026-11-17).

The wrapper is a guard, not a filter:

* R1 byte purity is preserved absolutely — bytes pass through the
  wrapper unchanged; the wrapper never mutates, reframes, or drops a
  payload that the underlying port accepts.
* Writes and reads against a CLOSED port are refused (write returns
  0, read returns b"") and recorded as protection violations, instead
  of silently landing wherever the raw port would have put them.
* Every read/write is accounted (calls + bytes) per port, and the
  wrapper reports its connector type and violation count into the
  controller's status snapshot so a deploy can verify that all ports
  are wrapped and clean.
"""

import time

# Connector type per port name. The serial pairs and mirror targets
# are USB; Coort connects over Lightning (Taylor, 2026-12-13: "Coort
# to lightening"); the HDMI pair is HDMI; the cellular / ZilTB uplink
# modules connect over USB-C; the Cellular LAN port (Taylor,
# 2026-12-13: "Add cellular LAN TO CPORT") is a cellular interface;
# the remaining ingest feeds are internal interfaces and are wrapped
# under the same guard.
#
# Dual wire (Taylor, 2026-12-14: "Make Cport HDMI and USB all dual
# wire" / "Add Bluetooth to all" / "And cellular"): every USB and
# HDMI port carries a second, parallel wire — the _DW twin ports
# below keep the connector type of the port they mirror. The
# Bluetooth pair (COM_BT1/COM_BT2) connects over Bluetooth, the
# second cellular uplink CELL2 over USB-C like CELL, and the second
# Cellular LAN port CELL_LAN2 is a cellular interface like CELL_LAN.
CONNECTOR_TYPES = {
    "COM1": "USB", "COM2": "USB",
    "Sport": "USB", "Coort": "Lightning",
    "COM3": "USB", "COM4": "USB",
    "COM_HDMI1": "HDMI", "COM_HDMI2": "HDMI",
    "CELL": "USB-C", "ZILTB": "USB-C",
    "LH": "internal", "FSH": "internal", "BT": "internal",
    "WIFI": "internal", "LAN": "internal",
    "CELL_LAN": "cellular",
    # Dual-wire twins (2026-12-14): same connector as their original.
    "COM1_DW": "USB", "COM2_DW": "USB",
    "Sport_DW": "USB", "Coort_DW": "Lightning",
    "COM3_DW": "USB", "COM4_DW": "USB",
    "COM_HDMI1_DW": "HDMI", "COM_HDMI2_DW": "HDMI",
    # Bluetooth dual pair + second cellular paths (2026-12-14).
    "COM_BT1": "Bluetooth", "COM_BT2": "Bluetooth",
    "CELL2": "USB-C",
    "CELL_LAN2": "cellular",
    # Transport twins (2026-12-17): same connector as their original.
    "WIFI2": "internal", "LAN2": "internal", "BT2": "internal",
}


class ProtectivePortWrapper:
    """Wraps one port object with the protective guard."""

    def __init__(self, port, connector: str = "pluggable"):
        self._port = port
        self.connector = connector
        self.read_calls = 0
        self.write_calls = 0
        self.bytes_read = 0
        self.bytes_written = 0
        self.violations = 0
        self.last_violation = None

    # -- identity / passthrough attributes --------------------------
    @property
    def name(self):
        return self._port.name

    @property
    def baudrate(self):
        return self._port.baudrate

    @property
    def timeout(self):
        return self._port.timeout

    @timeout.setter
    def timeout(self, value):
        self._port.timeout = value

    @property
    def in_waiting(self) -> int:
        return self._port.in_waiting

    @property
    def is_open(self) -> bool:
        return self._port.is_open

    @property
    def bytes_received(self):
        return self._port.bytes_received

    @property
    def bytes_transmitted(self):
        return self._port.bytes_transmitted

    @property
    def frames_received(self):
        return getattr(self._port, "frames_received", 0)

    @property
    def tx_capture(self):
        return getattr(self._port, "tx_capture", bytearray())

    @property
    def last_feed_at(self):
        return getattr(self._port, "last_feed_at", None)

    @property
    def wrapped_port(self):
        """The underlying raw port (for plants that feed directly)."""
        return self._port

    # -- guarded operations ------------------------------------------
    def _violation(self, kind: str):
        self.violations += 1
        self.last_violation = {"kind": kind, "ts": time.time()}

    def read(self, n: int) -> bytes:
        if not self._port.is_open:
            self._violation("read_on_closed_port")
            return b""
        data = self._port.read(n)
        self.read_calls += 1
        self.bytes_read += len(data)
        return data

    def write(self, data: bytes) -> int:
        if not self._port.is_open:
            self._violation("write_on_closed_port")
            return 0
        written = self._port.write(data)  # R1: the exact bytes, unchanged
        self.write_calls += 1
        self.bytes_written += len(data)
        return written

    def feed(self, data: bytes):
        """External device push-in; refused once the port is closed."""
        if not self._port.is_open:
            self._violation("feed_on_closed_port")
            return
        self._port.feed(data)

    def close(self):
        self._port.close()

    # -- status -------------------------------------------------------
    def wrapper_status(self) -> dict:
        return {
            "connector": self.connector,
            "open": bool(self._port.is_open),
            "read_calls": self.read_calls,
            "write_calls": self.write_calls,
            "bytes_read": self.bytes_read,
            "bytes_written": self.bytes_written,
            "violations": self.violations,
            "last_violation": self.last_violation,
        }


def wrap_all_ports(ports: dict) -> dict:
    """Wrap every port in the dict; already-wrapped ports pass through."""
    wrapped = {}
    for name, port in ports.items():
        if isinstance(port, ProtectivePortWrapper):
            wrapped[name] = port
        else:
            wrapped[name] = ProtectivePortWrapper(
                port, connector=CONNECTOR_TYPES.get(name, "pluggable"))
    return wrapped
