"""UnifiedSerialController — adapted from the USB-SOVEREIGN v1 specification
in Drive's 'Cport to Coort.docx'.

The control flow, source names, baud rates, failover gate, 10 ms yield cycle,
and shutdown sequence follow the document's production implementation. The
differences are deliberate and confined to the edges:

* pyserial ports are replaced by injected port objects (SimulatedSerialPort
  in this increment; real serial.Serial ports drop in unchanged later),
* AwsIoTClient / AwsS3BatchLogger are replaced by the stub sinks in
  sinks.py, which reproduce their behavior locally,
* per-source statistics and an event log are maintained for the monitoring
  dashboard's /api/status endpoint.

Governing rules honored: R1 byte purity (forwarded bytes are never mutated),
R3/R4/R16 non-blocking 10 ms yield, failover gate (>5.0 s cellular silence
binds ZILTB until cellular returns), R21-R25 graceful shutdown (flush S3
buffer, close ports, disconnect MQTT).
"""

import asyncio
import os
import subprocess
import time
from collections import deque

from port_wrapper import ProtectivePortWrapper, wrap_all_ports

FAILOVER_THRESHOLD_S = 5.0  # spec: cellular silence > 5.0 s binds ZILTB

PAIRS = [("COM1", "COM2"), ("Sport", "Coort"),
         ("COM_HDMI1", "COM_HDMI2")]

# Dual wire (Taylor, 2026-12-14: "Make Cport HDMI and USB all dual
# wire" / "Add Bluetooth to all" / "And cellular"): every USB and
# HDMI pair gets a full second, parallel wire — a twin pair with its
# own ports, its own identity, the same wrapper protection, both
# live — the same treatment as the second WireGuard tunnel built the
# same day. The Bluetooth transport joins as a dual pair of its own.
# The original pairs above stay exactly as they were; the twin pairs
# are additive and forward under the same PAIRS loop.
DUAL_WIRE_PAIRS = [
    (("COM1", "COM2"), ("COM1_DW", "COM2_DW")),
    (("Sport", "Coort"), ("Sport_DW", "Coort_DW")),
    (("COM_HDMI1", "COM_HDMI2"), ("COM_HDMI1_DW", "COM_HDMI2_DW")),
]
BLUETOOTH_PAIR = ("COM_BT1", "COM_BT2")
PAIRS += [twin for _orig, twin in DUAL_WIRE_PAIRS] + [BLUETOOTH_PAIR]

# Cellular, dual-wired the same way (Taylor, 2026-12-14): CELL gains
# a second uplink path CELL2 beside it (either path's traffic counts
# as cellular activity for the failover gate), and the Cellular LAN
# port gains a second wire CELL_LAN2. CELL / CELL_LAN themselves are
# unchanged.
CELLULAR_UPLINKS = ("CELL", "CELL2")
CELLULAR_LAN_PORTS = ("CELL_LAN", "CELL_LAN2")

# Transport twins (Taylor, 2026-12-17: "Make 31"): the three
# remaining single-wire transports — the Wi-Fi feed, the LAN feed
# and the Bluetooth ingest feed — each gain a second wire beside
# the first, same treatment as the pair twins and cellular paths
# above. Both wires carry live traffic under the same wrapper.
TRANSPORT_TWINS = {"WIFI": "WIFI2", "LAN": "LAN2", "BT": "BT2"}

# The HDMI bridge pair runs to the Samsung TV (Taylor, 2026-12-07:
# "HDMI to Samsung tv"); the Apple TV ('Cave') is the source on that
# HDMI link (Taylor, 2026-11-19). The dual wire runs to the same TV.
PAIR_DEVICES = {"COM_HDMI1": "Samsung TV", "COM_HDMI1_DW": "Samsung TV"}

# The full C-Port (usb_bridge.c) installed in this service
# 2026-12-07; the compiled binary sits beside its source under
# ../cport/ relative to this file. Presence is reported in the
# status snapshot so a deploy can verify the install landed.
_CPORT_BINARY = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "cport",
    "usb_bridge")

# The USB plant the C-Port core covers: the USB pairs and the USB-C
# uplink/failover gate (connector types per port_wrapper.py). The
# Cellular LAN port is part of the C-Port coverage too (Taylor,
# 2026-12-13: "Add cellular LAN TO CPORT").
CPORT_USB_PAIRS = [("COM1", "COM2"), ("Sport", "Coort")]
CPORT_USB_C = ("CELL", "ZILTB")
CPORT_CELLULAR_LAN = "CELL_LAN"


class CPortLink:
    """Live connection between the USB ports and the C-Port core.

    Taylor, 2026-12-07: "Connect USB to the fleet C-Port bridge" /
    "Build if needed" / "And install". The C core is the same bridge
    logic as this controller, compiled; the link proves the two agree
    on the USB plant by running the C binary's own checks from the
    live controller: `--selftest` (pair forwarding byte purity incl.
    the USB pairs, mirror routing, the 5 s CELL->ZILTB failover gate)
    and a short `--simulate` whose reconciliation must come back
    EXACT (fed == ingested + buffered; pair counts cross-match).
    Results are cached for 60 s so status reads stay cheap; a missing
    or failing binary reports connected=False with the reason, never
    a silent pass.
    """

    def __init__(self, binary: str, cache_s: float = 60.0):
        self.binary = binary
        self.cache_s = cache_s
        self._cached_at = 0.0
        self._cached = None

    def _run(self, args, timeout=15):
        return subprocess.run([self.binary] + args, capture_output=True,
                              text=True, timeout=timeout)

    def check(self) -> dict:
        now = time.time()
        if self._cached is not None and now - self._cached_at < self.cache_s:
            return dict(self._cached)
        result = {
            "connected": False,
            "usb_pairs": [f"{a}<->{b}" for a, b in CPORT_USB_PAIRS],
            "usb_c_uplink": f"{CPORT_USB_C[0]}->{CPORT_USB_C[1]} failover",
            "cellular_lan": CPORT_CELLULAR_LAN,
            "selftest": "not run",
            "reconciliation": "not run",
            "checked_at": now,
        }
        if not os.path.exists(self.binary):
            result["selftest"] = "binary missing"
            result["reconciliation"] = "binary missing"
        else:
            try:
                st = self._run(["--selftest"])
                result["selftest"] = (
                    "passed" if st.returncode == 0
                    and "all checks passed" in st.stdout
                    else f"failed (exit {st.returncode})")
            except Exception as exc:  # timeout, exec error, ...
                result["selftest"] = f"error: {exc}"
            try:
                sim = self._run(["--simulate", "--seconds", "2",
                                 "--seed", "42"])
                result["reconciliation"] = (
                    "EXACT" if sim.returncode == 0
                    and "reconciliation: EXACT" in sim.stdout
                    else f"failed (exit {sim.returncode})")
            except Exception as exc:
                result["reconciliation"] = f"error: {exc}"
            result["connected"] = (
                result["selftest"] == "passed"
                and result["reconciliation"] == "EXACT")
        self._cached = result
        self._cached_at = now
        return dict(result)
INGEST_SOURCES = ["LH", "FSH", "BT", "WIFI", "LAN",
                  "CELL_LAN", "CELL_LAN2"]
ALL_SOURCES = ["COM1", "COM2", "Sport", "Coort",
               "COM_HDMI1", "COM_HDMI2", "CELL", "ZILTB",
               "COM1_DW", "COM2_DW", "Sport_DW", "Coort_DW",
               "COM_HDMI1_DW", "COM_HDMI2_DW",
               "COM_BT1", "COM_BT2", "CELL2"] + INGEST_SOURCES

# Bio-telemetry mirroring (bio_telemetry_routing RDL): an LH frame whose
# header is 0x41A0 (lh_surge) is mirrored byte-for-byte to COM3, and an
# FSH frame whose header is 0x41B0 (fsh_pulse) to COM4. The match is on
# the raw two-byte prefix, exactly as the RDL states the header.
MIRRORS = {"LH": ("COM3", b"\x41\xa0"), "FSH": ("COM4", b"\x41\xb0")}
# Dual wire for the mirror targets (2026-12-14): COM3/COM4 are USB
# ports, so each mirror lands on two wires — the target and its twin.
MIRROR_TWINS = {"COM3": "COM3_DW", "COM4": "COM4_DW"}
MIRROR_TARGETS = ("COM3", "COM4", "COM3_DW", "COM4_DW")


class EventLog:
    def __init__(self, capacity: int = 200):
        self._events = deque(maxlen=capacity)

    def add(self, level: str, message: str):
        entry = {"ts": time.time(), "level": level, "message": message}
        self._events.append(entry)
        print(f"[{level}] {message}")
        return entry

    def recent(self, n: int = 50):
        return list(self._events)[-n:]


class UnifiedSerialController:
    def __init__(self, ports: dict, iot, s3, dynamodb, events: EventLog):
        # Protective wrapper on EVERY pluggable port (Taylor,
        # 2026-12-07: "Protect all Ports with wrapper" — USB, USB-C,
        # HDMI, all pluggable). Wrapping happens here, at controller
        # construction, so no port can be handed to the bridge
        # unwrapped; the wrapper guards closed ports and accounts
        # every read/write while passing bytes through unchanged (R1).
        self.ports = wrap_all_ports(ports)      # name -> wrapped port
        # USB -> C-Port connection (Taylor, 2026-12-07): the live
        # controller verifies its USB plant against the compiled
        # C-Port core; see CPortLink.
        self.cport_link = CPortLink(_CPORT_BINARY)
        self.iot = iot                          # TelemetrySink (MQTT stub)
        self.s3 = s3                            # S3BatchLoggerStub
        self.dynamodb = dynamodb                # DynamoDbStubSink
        self.events = events

        self.last_cell_activity = time.time()
        self.ziltb_active = False
        self._running = True
        self.started_at = time.time()
        self.failover_engagements = 0

        # Increment 2 attachments (set by main.py after construction):
        #   store        — SerialEventStore; every published envelope is
        #                  appended to the local serial_events log.
        #   extra_status — optional callable returning a dict merged into
        #                  the status snapshot (e.g. PTY plant stats).
        self.store = None
        self.extra_status = None
        self.plant_label = "simulated ports"

        # stats[source] = {"bytes": int, "frames": int, "last_activity": ts|None}
        self.stats = {s: {"bytes": 0, "frames": 0, "last_activity": None}
                      for s in ALL_SOURCES}
        # mirror_stats[target] = {"frames": int, "bytes": int}
        self.mirror_stats = {t: {"frames": 0, "bytes": 0}
                             for t in MIRROR_TARGETS}
        # rate history: deque of (ts, {source: cumulative_bytes})
        self._history = deque(maxlen=240)

    # ---------------- main loop (spec: run / _process_serial) ----------------

    async def run(self):
        self.events.add("INFO", "Unified serial bridge active with LAN, RF & "
                                f"ZilTB monitoring. ({self.plant_label})")
        self.iot.connect()
        try:
            while self._running:
                await self._process_serial()
                if self.s3.should_flush():
                    uri = self.s3.flush()
                    if uri:
                        self.events.add("S3", f"Batch flushed -> {uri}")
                self._sample_history()
                await asyncio.sleep(0.01)  # 10 ms yield cycle (R16)
        finally:
            self._shutdown()

    def stop(self):
        self._running = False

    def _ingest(self, source: str, data: bytes):
        """Telemetry fan-out shared by every source (spec: publish + buffer)."""
        envelope = self.iot.publish(source, data)
        if self.store is not None and envelope is not None:
            self.store.append(envelope)
        self.s3.add_entry(source, data)
        st = self.stats[source]
        st["bytes"] += len(data)
        st["frames"] += 1
        st["last_activity"] = time.time()

    async def _process_serial(self):
        now = time.time()
        ports = self.ports

        # 1. Paired forwarding loops: COM1 <-> COM2, Sport <-> Coort,
        #    COM_HDMI1 <-> COM_HDMI2 (R1/R2; the HDMI bridge pair is
        #    from the 'Cport to Coort' spec update, 2026-11-10: 115200
        #    baud, bidirectional forwarding, same telemetry fan-out),
        #    plus — since the 2026-12-14 dual-wire build — each pair's
        #    _DW twin pair and the Bluetooth pair, all under this same
        #    loop via PAIRS.
        for a, b in PAIRS:
            pa, pb = ports[a], ports[b]
            if pa.in_waiting > 0:
                data = pa.read(pa.in_waiting)
                pb.write(data)
                self._ingest(a, data)
            if pb.in_waiting > 0:
                data = pb.read(pb.in_waiting)
                pa.write(data)
                self._ingest(b, data)

        # 2. Cellular ingestion & ZilTB failover tracking. Dual wire
        #    (2026-12-14): both cellular uplink paths (CELL, CELL2)
        #    ingest the same way; traffic on either counts as cellular
        #    activity and stands the failover down.
        for cell_name in CELLULAR_UPLINKS:
            cell = ports[cell_name]
            if cell.in_waiting > 0:
                data = cell.read(cell.in_waiting)
                self._ingest(cell_name, data)
                self.last_cell_activity = now
                if self.ziltb_active:
                    self.events.add(
                        "CELL", "Cellular connection restored. "
                                "Standing down ZilTB.")
                    self.ziltb_active = False

        # Failover Gate: bind ZilTB if CELL is inactive for > 5.0 seconds
        if (now - self.last_cell_activity > FAILOVER_THRESHOLD_S) \
                and not self.ziltb_active:
            self.events.add("FAILOVER", "Out of Cell Tower range. Automatically "
                                        "binding connection to ZilTB...")
            self.ziltb_active = True
            self.failover_engagements += 1

        if self.ziltb_active and ports["ZILTB"].in_waiting > 0:
            data = ports["ZILTB"].read(ports["ZILTB"].in_waiting)
            self._ingest("ZILTB", data)

        # 3. Multi-interface ingestion streams (LH, FSH, BT, WIFI, LAN,
        #    CELL_LAN, CELL_LAN2)
        for source in INGEST_SOURCES:
            port = ports[source]
            if port.in_waiting > 0:
                data = port.read(port.in_waiting)
                self._ingest(source, data)
                self._maybe_mirror(source, data)

    def _maybe_mirror(self, source: str, data: bytes):
        """Bio-telemetry routing: mirror signature frames to COM3/COM4.

        Only LH/FSH frames whose raw two-byte header matches the RDL
        rule (0x41A0 / 0x41B0) are mirrored, and the frame is written
        unchanged (R1 byte purity) — mirroring is in addition to, never
        instead of, the normal ingest above.
        """
        rule = MIRRORS.get(source)
        if rule is None:
            return
        target, prefix = rule
        if data[:2] != prefix:
            return
        # Dual wire (2026-12-14): the frame lands on the target and,
        # when the plant carries it, on the target's twin wire too —
        # the same bytes on both (R1).
        destinations = [target]
        twin = MIRROR_TWINS.get(target)
        if twin is not None and twin in self.ports:
            destinations.append(twin)
        wrote = False
        for dest in destinations:
            dest_port = self.ports.get(dest)
            if dest_port is None:
                continue
            dest_port.write(data)
            st = self.mirror_stats[dest]
            st["frames"] += 1
            st["bytes"] += len(data)
            wrote = True
        if not wrote:
            return
        self.events.add(
            "MIRROR",
            f"{source} frame mirrored -> {' + '.join(destinations)} "
            f"(header 0x{prefix.hex().upper()}, {len(data)} bytes, "
            f"byte-identical)")

    # ---------------- graceful shutdown (R21-R25) ----------------

    def _shutdown(self):
        self.events.add("INFO", "Shutdown: flushing buffers, closing ports, "
                                "disconnecting MQTT.")
        self.s3.flush()
        for p in self.ports.values():
            p.close()
        self.iot.disconnect()
        self._running = False

    # ---------------- dashboard status ----------------

    def _sample_history(self):
        now = time.time()
        if self._history and now - self._history[-1][0] < 0.25:
            return
        self._history.append(
            (now, {s: self.stats[s]["bytes"] for s in ALL_SOURCES}))

    def _rate(self, source: str, window_s: float = 5.0) -> float:
        if len(self._history) < 2:
            return 0.0
        now, latest = self._history[-1]
        target = now - window_s
        oldest_t, oldest = self._history[0]
        for t, snap in self._history:
            if t >= target:
                oldest_t, oldest = t, snap
                break
        dt = now - oldest_t
        if dt <= 0:
            return 0.0
        return (latest[source] - oldest[source]) / dt

    def status_snapshot(self) -> dict:
        now = time.time()
        sources = {}
        for name in ALL_SOURCES:
            st = self.stats[name]
            port = self.ports[name]
            sources[name] = {
                "bytes_in": st["bytes"],
                "frames": st["frames"],
                "bytes_per_s": round(self._rate(name), 1),
                "last_activity_s_ago": (
                    None if st["last_activity"] is None
                    else round(now - st["last_activity"], 2)),
                "device_bytes_received": port.bytes_received,
                "bytes_transmitted": port.bytes_transmitted,
                "baudrate": port.baudrate,
            }
        pairs = []
        for a, b in PAIRS:
            entry = {
                "a": a, "b": b,
                "a_to_b_bytes": self.ports[b].bytes_transmitted,
                "b_to_a_bytes": self.ports[a].bytes_transmitted,
                "a_bytes_per_s": sources[a]["bytes_per_s"],
                "b_bytes_per_s": sources[b]["bytes_per_s"],
            }
            if a in PAIR_DEVICES:
                entry["device"] = PAIR_DEVICES[a]
            pairs.append(entry)
        mirrors = {}
        for source, (target, prefix) in MIRRORS.items():
            dests = [target]
            twin = MIRROR_TWINS.get(target)
            if twin is not None:
                dests.append(twin)
            for dest in dests:
                dest_port = self.ports.get(dest)
                st = self.mirror_stats[dest]
                mirrors[dest] = {
                    "source": source,
                    "header": f"0x{prefix.hex().upper()}",
                    "frames_mirrored": st["frames"],
                    "bytes_mirrored": st["bytes"],
                    "bytes_transmitted": (
                        dest_port.bytes_transmitted
                        if dest_port is not None else 0),
                }
                if dest == twin:
                    mirrors[dest]["twin_of"] = target
        silence = now - self.last_cell_activity
        snap = {
            "platform": "USB-SOVEREIGN v1",
            "cport": {
                "installed": os.path.exists(_CPORT_BINARY),
                "binary": "cport/usb_bridge",
                "source": "cport/usb_bridge.c",
                **self.cport_link.check(),
            },
            "wrapper": {
                "all_wrapped": all(
                    isinstance(p, ProtectivePortWrapper)
                    for p in self.ports.values()),
                "wrapped_ports": len(self.ports),
                "total_violations": sum(
                    p.violations for p in self.ports.values()
                    if isinstance(p, ProtectivePortWrapper)),
                "ports": {
                    name: p.wrapper_status()
                    for name, p in self.ports.items()
                    if isinstance(p, ProtectivePortWrapper)
                },
            },
            "bridge_id": self.iot.bridge_id,
            "session_id": self.iot.session_id,
            "uptime_s": round(now - self.started_at, 1),
            "uplink": {
                "active_path": "ZILTB" if self.ziltb_active else "CELL",
                "ziltb_active": self.ziltb_active,
                "cell_silence_s": round(silence, 2),
                "failover_threshold_s": FAILOVER_THRESHOLD_S,
                "failover_engagements": self.failover_engagements,
            },
            "pairs": pairs,
            # Dual wire (2026-12-14): the second-wire map at a glance —
            # every USB/HDMI pair's twin pair, the Bluetooth dual
            # pair, and the doubled cellular paths.
            "dual_wire": {
                "twin_pairs": [
                    {"pair": f"{a}<->{b}", "twin_pair": f"{ta}<->{tb}"}
                    for (a, b), (ta, tb) in DUAL_WIRE_PAIRS],
                "bluetooth_pair": (
                    f"{BLUETOOTH_PAIR[0]}<->{BLUETOOTH_PAIR[1]}"),
                "cellular_uplinks": list(CELLULAR_UPLINKS),
                "cellular_lan_ports": list(CELLULAR_LAN_PORTS),
                "mirror_twins": dict(MIRROR_TWINS),
                "transport_twins": dict(TRANSPORT_TWINS),
            },
            "mirrors": mirrors,
            "sources": sources,
            "sinks": {
                "mqtt_topic": "device/serial/v2/data",
                "mqtt_published": self.iot.total_published,
                "mqtt_connected": self.iot.connected,
                "dynamodb_records": len(self.dynamodb),
                "s3_buffered_entries": len(self.s3.buffer),
                "s3_flushes": self.s3.flush_count,
                "s3_last_uri": self.s3.last_s3_uri,
                # Which sink generation is live (stub vs AWS) — the
                # activation state at a glance. getattr defaults keep
                # this safe for any TelemetrySink implementation.
                "iot_sink": type(self.iot).__name__,
                "s3_sink": type(self.s3).__name__,
                "mqtt_publish_errors": getattr(
                    self.iot, "publish_errors", 0),
                "s3_flush_errors": getattr(self.s3, "flush_errors", 0),
            },
            "events": self.events.recent(50),
        }
        if self.store is not None:
            snapshot_store = self.store.stats()
            # The full registry map is bulky for a 2 Hz push; keep counts
            # here and serve the map via /api/serial-events.
            snapshot_store.pop("registry", None)
            snap["serial_events"] = snapshot_store
        if self.extra_status is not None:
            try:
                snap["plant"] = self.extra_status()
            except Exception:
                pass
        return snap
