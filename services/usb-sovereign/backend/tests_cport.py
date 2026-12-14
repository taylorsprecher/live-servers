"""USB -> C-Port connection checks (Taylor, 2026-12-07: "Connect USB
to the fleet C-Port bridge" / "Build if needed" / "And install").
Plain-assert style, same as the suite."""
import os
import stat
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from controller import (CPortLink, CPORT_USB_PAIRS, CPORT_USB_C,
                        CPORT_CELLULAR_LAN, DUAL_WIRE_PAIRS,
                        BLUETOOTH_PAIR, CELLULAR_UPLINKS,
                        CELLULAR_LAN_PORTS, PAIRS)


def _fake_binary(body: str) -> str:
    fd, path = tempfile.mkstemp(prefix="fake_usb_bridge_", text=True)
    with os.fdopen(fd, "w") as fh:
        fh.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


PASSING = """#!/bin/sh
if [ "$1" = "--selftest" ]; then
  echo "PASS pair forwarding"
  echo "selftest: all checks passed"
  exit 0
fi
echo "reconciliation: EXACT (fed == ingested)"
exit 0
"""

FAILING = """#!/bin/sh
echo "selftest: FAILURES present"
exit 1
"""

# 1. Passing C core -> connected, USB plant named
link = CPortLink(_fake_binary(PASSING), cache_s=60.0)
res = link.check()
assert res["connected"] is True, res
assert res["selftest"] == "passed"
assert res["reconciliation"] == "EXACT"
assert res["usb_pairs"] == ["COM1<->COM2", "Sport<->Coort"]
assert res["usb_c_uplink"] == "CELL->ZILTB failover"
assert res["cellular_lan"] == "CELL_LAN"
assert CPORT_USB_PAIRS == [("COM1", "COM2"), ("Sport", "Coort")]
assert CPORT_USB_C == ("CELL", "ZILTB")
assert CPORT_CELLULAR_LAN == "CELL_LAN"

# 1b. Dual wire (2026-12-14) is additive: the C-Port core plant above
# is untouched, and the twin pairs / Bluetooth pair / second cellular
# paths live alongside it in the controller's pair model.
assert DUAL_WIRE_PAIRS == [
    (("COM1", "COM2"), ("COM1_DW", "COM2_DW")),
    (("Sport", "Coort"), ("Sport_DW", "Coort_DW")),
    (("COM_HDMI1", "COM_HDMI2"), ("COM_HDMI1_DW", "COM_HDMI2_DW")),
]
assert BLUETOOTH_PAIR == ("COM_BT1", "COM_BT2")
assert CELLULAR_UPLINKS == ("CELL", "CELL2")
assert CELLULAR_LAN_PORTS == ("CELL_LAN", "CELL_LAN2")
for _orig, twin in DUAL_WIRE_PAIRS:
    assert twin in PAIRS
assert BLUETOOTH_PAIR in PAIRS
assert ("COM1", "COM2") in PAIRS and ("Sport", "Coort") in PAIRS
assert ("COM_HDMI1", "COM_HDMI2") in PAIRS

# 2. Failing C core -> not connected, reason shown (never a silent pass)
link = CPortLink(_fake_binary(FAILING), cache_s=60.0)
res = link.check()
assert res["connected"] is False, res
assert res["selftest"].startswith("failed"), res

# 3. Missing binary -> not connected, stated plainly
link = CPortLink("/nonexistent/cport/usb_bridge", cache_s=60.0)
res = link.check()
assert res["connected"] is False, res
assert res["selftest"] == "binary missing"

# 4. Cache: a second check inside the window does not re-run the binary
path = _fake_binary(PASSING)
link = CPortLink(path, cache_s=60.0)
first = link.check()
os.remove(path)  # binary vanishes; cached result must still serve
second = link.check()
assert second["connected"] is True and second["checked_at"] == first["checked_at"]

print("tests_cport: ALL PASSED")
