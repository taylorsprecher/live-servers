// MacLAN Phase 3 — main window, backed by the real
// CoreBluetoothManager (added 2026-12-22). Layout follows the filed
// variant-1 view (sidebar + device panel + log terminal), but every
// row is a real discovered peripheral and every action is a real
// CoreBluetooth call — no simulated state.
//
// UNCOMPILED: first build happens in Xcode on Taylor's Mac.

import SwiftUI

struct BluetoothView: View {
    @StateObject private var bluetooth = CoreBluetoothManager()

    var body: some View {
        HStack(spacing: 0) {
            // Sidebar
            VStack(alignment: .leading, spacing: 8) {
                Text("INTERFACES")
                    .font(.caption2)
                    .fontWeight(.bold)
                    .foregroundColor(.secondary)
                    .padding(.horizontal, 12)

                SidebarItemView(title: "USB Ethernet", icon: "network", status: "—", isActive: false)
                SidebarItemView(title: "Bluetooth", icon: "bolt.horizontal",
                                status: bluetooth.stateLabel, isActive: true)
                SidebarItemView(title: "Wi-Fi", icon: "wifi", status: "—", isActive: false)

                Spacer()
            }
            .padding(.vertical, 12)
            .frame(width: 180)
            .background(Color(NSColor.windowBackgroundColor))

            Divider()

            // Main panel
            VStack(spacing: 16) {
                HStack {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text("Bluetooth — Real Devices")
                                .font(.headline)
                            Text(bluetooth.stateLabel)
                                .font(.caption2)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 2)
                                .background(bluetooth.isScanning ? Color.green.opacity(0.2) : Color.gray.opacity(0.2))
                                .foregroundColor(bluetooth.isScanning ? .green : .secondary)
                                .clipShape(Capsule())
                        }
                        Text("CoreBluetooth central — scan, connect, GATT discovery")
                            .font(.subheadline)
                            .foregroundColor(.secondary)
                    }

                    Spacer()

                    Button(bluetooth.isScanning ? "Stop Scan" : "Start Scan") {
                        bluetooth.toggleScan()
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(bluetooth.state != .poweredOn)
                }
                .padding()
                .background(Color(NSColor.controlBackgroundColor))
                .cornerRadius(10)

                VStack(alignment: .leading, spacing: 10) {
                    Text("Discovered Peripherals")
                        .font(.subheadline)
                        .fontWeight(.semibold)

                    if bluetooth.peripherals.isEmpty {
                        Text(bluetooth.isScanning
                             ? "Scanning — nothing found yet."
                             : "Not scanning. Start a scan to discover real devices.")
                            .font(.caption)
                            .foregroundColor(.secondary)
                    }

                    ForEach(bluetooth.peripherals) { record in
                        HStack {
                            VStack(alignment: .leading) {
                                Text(record.name).font(.body).fontWeight(.medium)
                                Text(record.isConnected
                                     ? "Connected · \(record.serviceUUIDs.count) service(s)"
                                     : "Not connected")
                                    .font(.caption)
                                    .foregroundColor(record.isConnected ? .green : .secondary)
                            }

                            Spacer()

                            Text("\(record.rssi) dBm")
                                .font(.caption)
                                .fontDesign(.monospaced)
                                .foregroundColor(.secondary)

                            Button(record.isConnected ? "Disconnect" : "Connect") {
                                bluetooth.toggleConnection(record)
                            }
                            .buttonStyle(.bordered)
                        }
                        .padding(8)
                        .background(Color(NSColor.controlBackgroundColor).opacity(0.5))
                        .cornerRadius(6)
                    }
                }
                .padding()
                .background(Color(NSColor.controlBackgroundColor))
                .cornerRadius(10)

                VStack(alignment: .leading, spacing: 4) {
                    Text("CoreBluetooth Log")
                        .font(.caption)
                        .fontWeight(.semibold)

                    ScrollView {
                        VStack(alignment: .leading, spacing: 2) {
                            ForEach(Array(bluetooth.logs.enumerated()), id: \.offset) { _, line in
                                Text(line)
                                    .font(.system(.caption2, design: .monospaced))
                                    .foregroundColor(.green)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(height: 120)
                    .padding(8)
                    .background(Color.black)
                    .cornerRadius(6)
                }

                Spacer()
            }
            .padding()
            .background(Color(NSColor.underPageBackgroundColor))
        }
        .frame(minWidth: 760, minHeight: 540)
    }
}

// Sidebar row helper (carried over from the filed variant-1 view).
struct SidebarItemView: View {
    let title: String
    let icon: String
    let status: String
    let isActive: Bool

    var body: some View {
        HStack {
            Image(systemName: icon)
                .frame(width: 20)
            VStack(alignment: .leading) {
                Text(title).font(.caption).fontWeight(.semibold)
                Text(status).font(.caption2).foregroundColor(.secondary)
            }
            Spacer()
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(isActive ? Color.accentColor.opacity(0.15) : Color.clear)
        .cornerRadius(6)
        .padding(.horizontal, 4)
    }
}
