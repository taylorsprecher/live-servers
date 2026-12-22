// MacLAN Phase 3 — SwiftUI native port (variant 2, as provided 2026-11-10)
// Compact BluetoothSimulator + DiagnosticView.

import SwiftUI
import CoreBluetooth

// MARK: - Core State Manager
class BluetoothSimulator: ObservableObject {
    @Published var activeDevices: [SimulatedDevice] = []
    @Published var isScanning: Bool = false
    
    func toggleScan() {
        isScanning.toggle()
        if isScanning {
            // Inject mock devices
            activeDevices.append(SimulatedDevice(name: "AirPods Max", rssi: -45, isConnected: true))
            activeDevices.append(SimulatedDevice(name: "1ZilTB Host", rssi: -32, isConnected: true))
        } else {
            activeDevices.removeAll()
        }
    }
}

struct SimulatedDevice: Identifiable {
    let id = UUID()
    let name: String
    let rssi: Int
    var isConnected: Bool
}

// MARK: - Main Diagnostic View
struct DiagnosticView: View {
    @StateObject private var simulator = BluetoothSimulator()
    
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Toolbar
            HStack {
                Text("MacLAN BLE Diagnostic")
                    .font(.headline)
                Spacer()
                Button(simulator.isScanning ? "Stop Scan" : "Start Scan") {
                    simulator.toggleScan()
                }
                .buttonStyle(.borderedProminent)
                .tint(simulator.isScanning ? .red : .blue)
            }
            .padding()
            .background(Color(nsColor: .windowBackgroundColor))
            
            Divider()
            
            // Device List
            List(simulator.activeDevices) { device in
                HStack {
                    VStack(alignment: .leading) {
                        Text(device.name).font(.subheadline.bold())
                        Text(device.isConnected ? "Connected" : "Disconnected")
                            .font(.caption)
                            .foregroundColor(device.isConnected ? .green : .gray)
                    }
                    Spacer()
                    Text("\(device.rssi) dBm")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundColor(.cyan)
                }
                .padding(.vertical, 4)
            }
        }
        .frame(minWidth: 400, minHeight: 300)
    }
}
