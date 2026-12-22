// MacLAN Phase 3 — SwiftUI native port (variant 1, as provided 2026-11-10)
// Full Bluetooth diagnostic engine + NativeDiagnosticView.

import SwiftUI
import CoreBluetooth

// MARK: - 1. State Models
enum DeviceRole: String, Codable {
    case panHost = "PAN Host"
    case audio = "Audio"
    case keyboard = "Keyboard"
    case mouse = "Mouse"
}

struct SimulatedBTDevice: Identifiable, Equatable {
    let id = UUID()
    let name: String
    let role: DeviceRole
    var isConnected: Bool
    var isPaired: Bool
    var batteryLevel: Int?
    var rssi: Int
}

// MARK: - 2. Core Bluetooth State Engine
class BluetoothDiagnosticEngine: ObservableObject {
    @Published var isPowerOn: Bool = true
    @Published var isScanning: Bool = false
    @Published var devices: [SimulatedBTDevice] = []
    @Published var consoleLogs: [String] = []

    init() {
        seedInitialDevices()
    }

    func seedInitialDevices() {
        devices = [
            SimulatedBTDevice(name: "1ZilTB Phone Connection", role: .panHost, isConnected: false, isPaired: true, batteryLevel: nil, rssi: -35),
            SimulatedBTDevice(name: "AirPods Max", role: .audio, isConnected: true, isPaired: true, batteryLevel: 88, rssi: -42),
            SimulatedBTDevice(name: "Keychron K2 Keyboard", role: .keyboard, isConnected: false, isPaired: true, batteryLevel: nil, rssi: -65),
            SimulatedBTDevice(name: "MX Master 3S", role: .mouse, isConnected: false, isPaired: false, batteryLevel: nil, rssi: -58)
        ]
    }

    func togglePower() {
        isPowerOn.toggle()
        let status = isPowerOn ? "ENABLED" : "DISABLED"
        log("Bluetooth Radio state changed: \(status)")
        if !isPowerOn {
            devices = devices.map { var d = $0; d.isConnected = false; return d }
        }
    }

    func toggleDeviceConnection(_ device: SimulatedBTDevice) {
        guard isPowerOn, let index = devices.firstIndex(where: { $0.id == device.id }) else { return }

        if !devices[index].isPaired {
            log("SMP: Initiating pairing handshake with \(device.name)...")
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) {
                self.devices[index].isPaired = true
                self.devices[index].isConnected = true
                self.log("AES-128-CCM Link Key established with \(device.name)")
            }
        } else {
            devices[index].isConnected.toggle()
            let stateStr = devices[index].isConnected ? "Connected" : "Disconnected"
            log("HCI: Device \(device.name) \(stateStr)")
        }
    }

    func log(_ message: String) {
        let formatter = DateFormatter()
        formatter.dateFormat = "HH:mm:ss.SSS"
        let timestamp = formatter.string(from: Date())
        consoleLogs.append("[\(timestamp)] \(message)")
    }
}

// MARK: - 3. Main macOS Diagnostic Window UI
struct NativeDiagnosticView: View {
    @StateObject private var engine = BluetoothDiagnosticEngine()

    var body: some View {
        HStack(spacing: 0) {
            // Sidebar Navigation
            VStack(alignment: .leading, spacing: 8) {
                Text("INTERFACES")
                    .font(.caption2)
                    .fontWeight(.bold)
                    .foregroundColor(.secondary)
                    .padding(.horizontal, 12)

                SidebarItemView(title: "USB Ethernet", icon: "network", status: "Connected", isActive: false)
                SidebarItemView(title: "Bluetooth", icon: "bolt.horizontal", status: engine.isPowerOn ? "On" : "Off", isActive: true)
                SidebarItemView(title: "Wi-Fi", icon: "wifi", status: "Inactive", isActive: false)

                Spacer()
            }
            .padding(.vertical, 12)
            .frame(width: 180)
            .background(Color(NSColor.windowBackgroundColor))

            Divider()

            // Main Bluetooth Panel
            VStack(spacing: 16) {
                // Header Status Card
                HStack {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text("Bluetooth Settings & Tethering")
                                .font(.headline)
                            Text(engine.isPowerOn ? "Enabled" : "Disabled")
                                .font(.caption2)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 2)
                                .background(engine.isPowerOn ? Color.green.opacity(0.2) : Color.red.opacity(0.2))
                                .foregroundColor(engine.isPowerOn ? .green : .red)
                                .clipShape(Capsule())
                        }
                        Text("Discoverable as \"MacBook Pro (1ZilTB)\"")
                            .font(.subheadline)
                            .foregroundColor(.secondary)
                    }

                    Spacer()

                    Toggle("Power", isOn: Binding(
                        get: { engine.isPowerOn },
                        set: { _ in engine.togglePower() }
                    ))
                    .toggleStyle(.switch)
                }
                .padding()
                .background(Color(NSColor.controlBackgroundColor))
                .cornerRadius(10)

                // Device List Table
                VStack(alignment: .leading, spacing: 10) {
                    Text("Nearby Peripherals")
                        .font(.subheadline)
                        .fontWeight(.semibold)

                    ForEach(engine.devices) { device in
                        HStack {
                            VStack(alignment: .leading) {
                                HStack {
                                    Text(device.name).font(.body).fontWeight(.medium)
                                    if device.role == .panHost {
                                        Text("PAN Host")
                                            .font(.caption2)
                                            .padding(.horizontal, 6)
                                            .background(Color.blue.opacity(0.2))
                                            .foregroundColor(.blue)
                                            .cornerRadius(4)
                                    }
                                }
                                Text(device.isConnected ? "Connected" : (device.isPaired ? "Paired" : "Unpaired"))
                                    .font(.caption)
                                    .foregroundColor(device.isConnected ? .green : .secondary)
                            }

                            Spacer()

                            Text("\(device.rssi) dBm")
                                .font(.caption)
                                .fontDesign(.monospaced)
                                .foregroundColor(.secondary)

                            Button(device.isConnected ? "Disconnect" : (device.isPaired ? "Connect" : "Pair")) {
                                engine.toggleDeviceConnection(device)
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

                // Console Inspector Output
                VStack(alignment: .leading, spacing: 4) {
                    Text("HCI & Security Log Terminal")
                        .font(.caption)
                        .fontWeight(.semibold)

                    ScrollViewReader { proxy in
                        ScrollView {
                            VStack(alignment: .leading, spacing: 2) {
                                ForEach(engine.consoleLogs, id: \.self) { log in
                                    Text(log)
                                        .font(.system(.caption2, design: .monospaced))
                                        .foregroundColor(.green)
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .frame(height: 100)
                        .padding(8)
                        .background(Color.black)
                        .cornerRadius(6)
                    }
                }

                Spacer()
            }
            .padding()
            .background(Color(NSColor.underPageBackgroundColor))
        }
        .frame(minWidth: 720, minHeight: 520)
    }
}

// Sidebar Subview Helper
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
