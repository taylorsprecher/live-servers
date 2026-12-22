// MacLAN Phase 3 — Codable mirrors of the Python engine's API shape
// (added 2026-12-22).
//
// Taylor's decision: the Python/FastAPI backend is the canonical
// diagnostic engine. These structs mirror its JSON exactly (backend
// app/main.py + app/diagnostics.py), so the native app reads and — in
// a later pass — reports against the same /api/* shapes the React
// Diagnostics panel uses. DiagnosticsAPI is the read side of that
// contract; the live Bluetooth work itself is CoreBluetoothManager.

import Foundation

struct MacLANDevice: Codable, Identifiable {
    let id: Int
    let name: String
    let kind: String
    let role: String
    let mac: String?
    let ip: String?
    let state: String
    let battery: Int?
    let lastSeen: Double?

    enum CodingKeys: String, CodingKey {
        case id, name, kind, role, mac, ip, state, battery
        case lastSeen = "last_seen"
    }
}

struct HciPacketDTO: Codable, Identifiable {
    let id: Int
    let ts: Double
    let tMs: Double
    let direction: String
    let type: String
    let opcode: String
    let rawHex: String

    enum CodingKeys: String, CodingKey {
        case id, ts, direction, type, opcode
        case tMs = "t_ms"
        case rawHex = "raw_hex"
    }
}

struct SecurityEventDTO: Codable, Identifiable {
    let id: Int
    let ts: Double
    let time: String
    let deviceId: Int
    let status: String
    let message: String

    enum CodingKeys: String, CodingKey {
        case id, ts, time, status, message
        case deviceId = "device_id"
    }
}

struct SecuritySessionDTO: Codable, Identifiable {
    var id: Int { deviceId }
    let deviceId: Int
    let deviceName: String
    let encrypted: Bool
    let linkKey: String?
    let cipher: String?
    let stage: String
    let startedAt: Double
    let completedAt: Double?

    enum CodingKeys: String, CodingKey {
        case encrypted, cipher, stage
        case deviceId = "device_id"
        case deviceName = "device_name"
        case linkKey = "link_key"
        case startedAt = "started_at"
        case completedAt = "completed_at"
    }
}

struct SecurityStateDTO: Codable {
    let sessions: [SecuritySessionDTO]
    let events: [SecurityEventDTO]
}

/// Read-side client for the Python engine's diagnostics API.
struct DiagnosticsAPI {
    var baseURL = URL(string: "http://localhost:8000")!

    func devices() async throws -> [MacLANDevice] {
        try await get("/api/devices")
    }

    func hciPackets(limit: Int = 80) async throws -> [HciPacketDTO] {
        try await get("/api/diagnostics/hci/packets?limit=\(limit)")
    }

    func securityState() async throws -> SecurityStateDTO {
        try await get("/api/diagnostics/security")
    }

    private func get<T: Decodable>(_ path: String) async throws -> T {
        let url = baseURL.appendingPathComponent(path)
        let (data, _) = try await URLSession.shared.data(from: url)
        return try JSONDecoder().decode(T.self, from: data)
    }
}
