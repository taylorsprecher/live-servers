// MacLAN Phase 3 — app entry point (added 2026-12-22).
//
// The missing @main shell the filed Swift variants never had (plan
// finding F7). Presents BluetoothView, which is backed by the real
// CoreBluetoothManager — not a simulated engine (Taylor's decision,
// 2026-12-22: real CoreBluetooth).
//
// UNCOMPILED: written in the Linux build VM, which has no Swift
// toolchain or Apple SDKs. First compile happens in Xcode on Taylor's
// Mac (see native/README.md). Expect one fix round.

import SwiftUI

@main
struct MacLANApp: App {
    var body: some Scene {
        WindowGroup {
            BluetoothView()
        }
    }
}
