// MacLAN Phase 3 — real CoreBluetooth engine (added 2026-12-22).
//
// Taylor's decision: real CoreBluetooth, not the simulated engines in
// the filed variants. This manager owns a CBCentralManager and runs
// the actual central flow — state tracking, scanning, connect /
// disconnect, service + characteristic discovery, and value reads —
// publishing what it finds for BluetoothView.
//
// Plan-finding fixes carried over from the simulated port (F10):
// peripherals are always re-resolved by identifier (never by a
// captured array index), the log is capped, and isScanning reflects
// the real scan state.
//
// UNCOMPILED: written in the Linux build VM (no Swift toolchain /
// Apple SDKs). First compile happens in Xcode on Taylor's Mac; see
// native/README.md. The app's Info.plist needs
// NSBluetoothAlwaysUsageDescription before macOS will allow scanning.

import Foundation
import CoreBluetooth

struct BTPeripheral: Identifiable {
    let id: UUID // CBPeripheral.identifier
    let peripheral: CBPeripheral
    var name: String
    var rssi: Int
    var isConnected: Bool
    var serviceUUIDs: [String]
}

final class CoreBluetoothManager: NSObject, ObservableObject {
    @Published private(set) var state: CBManagerState = .unknown
    @Published private(set) var isScanning = false
    @Published private(set) var peripherals: [BTPeripheral] = []
    @Published private(set) var logs: [String] = []

    private var central: CBCentralManager!
    private let maxLogLines = 300

    override init() {
        super.init()
        central = CBCentralManager(delegate: self, queue: .main)
    }

    var stateLabel: String {
        switch state {
        case .poweredOn: return "Powered On"
        case .poweredOff: return "Powered Off"
        case .unauthorized: return "Unauthorized"
        case .unsupported: return "Unsupported"
        case .resetting: return "Resetting"
        default: return "Unknown"
        }
    }

    // MARK: - Scan / connect controls

    func toggleScan() {
        isScanning ? stopScan() : startScan()
    }

    func startScan() {
        guard state == .poweredOn else {
            log("Scan refused — Bluetooth state is \(stateLabel)")
            return
        }
        central.scanForPeripherals(
            withServices: nil,
            options: [CBCentralManagerScanOptionAllowDuplicatesKey: false]
        )
        isScanning = true
        log("Scanning for peripherals…")
    }

    func stopScan() {
        central.stopScan()
        isScanning = false
        log("Scan stopped (\(peripherals.count) peripheral(s) seen)")
    }

    func toggleConnection(_ record: BTPeripheral) {
        // Re-resolve by identifier at action time (F10) — the record
        // passed in is a snapshot and may be stale.
        guard let current = peripherals.first(where: { $0.id == record.id }) else { return }
        if current.isConnected {
            central.cancelPeripheralConnection(current.peripheral)
        } else {
            log("Connecting to \(current.name)…")
            central.connect(current.peripheral, options: nil)
        }
    }

    // MARK: - Log (capped — F10)

    func log(_ message: String) {
        let formatter = DateFormatter()
        formatter.dateFormat = "HH:mm:ss.SSS"
        logs.append("[\(formatter.string(from: Date()))] \(message)")
        if logs.count > maxLogLines {
            logs.removeFirst(logs.count - maxLogLines)
        }
    }

    private func upsert(_ peripheral: CBPeripheral, name: String, rssi: Int) {
        if let idx = peripherals.firstIndex(where: { $0.id == peripheral.identifier }) {
            peripherals[idx].name = name
            peripherals[idx].rssi = rssi
        } else {
            peripherals.append(BTPeripheral(
                id: peripheral.identifier,
                peripheral: peripheral,
                name: name,
                rssi: rssi,
                isConnected: peripheral.state == .connected,
                serviceUUIDs: []
            ))
        }
    }

    private func setConnected(_ peripheral: CBPeripheral, _ connected: Bool) {
        guard let idx = peripherals.firstIndex(where: { $0.id == peripheral.identifier }) else { return }
        peripherals[idx].isConnected = connected
    }
}

// MARK: - CBCentralManagerDelegate

extension CoreBluetoothManager: CBCentralManagerDelegate {
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        state = central.state
        log("Bluetooth state: \(stateLabel)")
        if state != .poweredOn && isScanning {
            isScanning = false
        }
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                        advertisementData: [String: Any], rssi RSSI: NSNumber) {
        let advertised = advertisementData[CBAdvertisementDataLocalNameKey] as? String
        let name = advertised ?? peripheral.name ?? "Unknown device"
        let isNew = peripherals.first(where: { $0.id == peripheral.identifier }) == nil
        upsert(peripheral, name: name, rssi: RSSI.intValue)
        if isNew {
            log("Discovered \(name) — RSSI \(RSSI.intValue) dBm")
        }
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        setConnected(peripheral, true)
        log("Connected to \(peripheral.name ?? "device") — discovering services")
        peripheral.delegate = self
        peripheral.discoverServices(nil)
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral,
                        error: Error?) {
        log("Failed to connect to \(peripheral.name ?? "device"): \(error?.localizedDescription ?? "unknown error")")
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral,
                        error: Error?) {
        setConnected(peripheral, false)
        log("Disconnected from \(peripheral.name ?? "device")")
    }
}

// MARK: - CBPeripheralDelegate (GATT discovery + reads)

extension CoreBluetoothManager: CBPeripheralDelegate {
    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        guard let services = peripheral.services else { return }
        if let idx = peripherals.firstIndex(where: { $0.id == peripheral.identifier }) {
            peripherals[idx].serviceUUIDs = services.map { $0.uuid.uuidString }
        }
        for service in services {
            log("Service \(service.uuid.uuidString) — discovering characteristics")
            peripheral.discoverCharacteristics(nil, for: service)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService,
                    error: Error?) {
        guard let characteristics = service.characteristics else { return }
        for characteristic in characteristics {
            log("Characteristic \(characteristic.uuid.uuidString) on \(service.uuid.uuidString) — properties \(characteristic.properties.rawValue)")
            if characteristic.properties.contains(.read) {
                peripheral.readValue(for: characteristic)
            }
            if characteristic.properties.contains(.notify) {
                peripheral.setNotifyValue(true, for: characteristic)
            }
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic,
                    error: Error?) {
        let hex = characteristic.value?.map { String(format: "%02X", $0) }.joined(separator: " ") ?? "(no value)"
        log("Value \(characteristic.uuid.uuidString): \(hex)")
    }
}
