# Full C-Port — installed in USB-SOVEREIGN

Installed 2026-12-07 at Taylor's direction ("Full C-Port to USB" /
"Install" / "Put into usb drive also"): the complete C port of the
USB-SOVEREIGN serial bridge core, `usb_bridge.c` (single portable
C99 file, standard library only), now ships inside this service.

- Source: `cport/usb_bridge.c` — byte-identical to Taylor's filed
  original (MD5 6b493b3a8d96969cbc0d99fcc52d54c2).
- Build (in the service image, builder stage):
  `cc -O2 -std=c99 -Wall -Wextra -o usb_bridge cport/usb_bridge.c -lm`
  and the binary's `--selftest` runs during the image build — a
  failed selftest fails the build.
- The compiled binary lands at `/app/cport/usb_bridge` in the
  container; the status API reports it under `"cport"`.
- Coverage: all three bidirectional pairs (COM1<->COM2,
  Sport<->Coort, COM_HDMI1<->COM_HDMI2), the 5-second
  cellular-to-ZILTB failover gate, and 41A0/41B0 bio-telemetry
  mirroring to COM3/COM4 — behavior-identical to the Python
  controller it was ported from.
- HDMI endpoint: the Samsung TV (Taylor, 2026-12-07: "HDMI to
  Samsung tv"). The Apple TV ('Cave') is the source on that HDMI
  link (Taylor, 2026-11-19).

The Python controller remains the live service; the C port is the
installed full C implementation of the same core, self-tested on
every build.

## USB connected to the C-Port (2026-12-07)

Taylor: "Connect USB to the fleet C-Port bridge" / "Build if
needed" / "And install". `backend/controller.py`'s `CPortLink`
connects the live USB plant to the compiled C core: the controller
runs the binary's `--selftest` (USB pair forwarding byte purity,
mirror routing, the 5 s CELL->ZILTB USB-C failover gate) and a
short `--simulate` whose reconciliation must return EXACT, cached
for 60 s. The status snapshot's `cport` section reports
`connected`, the covered `usb_pairs` (COM1<->COM2, Sport<->Coort),
the `usb_c_uplink`, and both check results — a missing or failing
binary reports `connected: false` with the reason, never a silent
pass. Checks: `backend/tests_cport.py`.
