# MacLAN native/ — Phase 3 SwiftUI shell

Status as of 2026-12-22: **app shell written, UNCOMPILED.** There is no
Swift toolchain or Apple SDK in the Linux build VM, so nothing here
has been compiler-checked. First compile happens in Xcode on Taylor's
Mac (or a macOS CI runner); expect one fix round (plan finding F11).

## Engine lineage — Taylor's decisions (2026-12-22)

- **Canonical diagnostic engine: the Python/FastAPI backend**
  (`../backend/app/diagnostics.py`). The native app mirrors its API
  shape (`Models.swift`) rather than carrying its own engine logic.
- **Bluetooth: real CoreBluetooth**, not either simulated engine.
  `CoreBluetoothManager.swift` runs an actual `CBCentralManager`
  (scan → connect → GATT service/characteristic discovery → reads).

### File map

| File | Role |
|---|---|
| `MacLANApp.swift` | `@main` app entry (the shell F7 said was missing) |
| `BluetoothView.swift` | Main window over the real manager |
| `CoreBluetoothManager.swift` | Real CoreBluetooth central engine |
| `Models.swift` | Codable mirrors of the Python API + `DiagnosticsAPI` read client |
| `BluetoothDiagnosticEngine.swift` | **Superseded** — variant 1 simulated engine + view, as filed 2026-11-10. Kept for reference only; **exclude from the app target** (it also defines a `SidebarItemView`, which would collide with `BluetoothView.swift`). Its F10 defects (unused `isScanning`, stale-index capture, unbounded log) are moot here and fixed by design in `CoreBluetoothManager`. |
| `BluetoothSimulator.swift` | **Superseded** — variant 2 compact simulator sketch, as filed 2026-11-10. Kept for reference only; **exclude from the app target**. |

Canonical lineage: variant 1's structure (models + sidebar/panel/log
layout) carried forward; its simulated engine replaced by the real
CoreBluetooth manager. Variant 2 is retired.

## Building on the Mac

1. Create an Xcode project (App, SwiftUI, bundle id under
   `net.911transedu`, macOS 13+ deployment target).
2. Add `MacLANApp.swift`, `BluetoothView.swift`,
   `CoreBluetoothManager.swift`, `Models.swift` to the app target.
   Leave the two superseded files out of the target.
3. Add to Info.plist: `NSBluetoothAlwaysUsageDescription` — macOS
   refuses Bluetooth access without it.
4. Build (⌘B), fix the first-compile list, then run: toggle scan,
   confirm real peripherals appear with RSSI, connect to one and
   watch service/characteristic lines land in the log.
