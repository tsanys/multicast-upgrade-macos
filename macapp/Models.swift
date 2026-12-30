import Foundation

extension Dictionary where Key == String, Value == Any {
    func str(_ key: String, _ fallback: String = "") -> String {
        if let value = self[key] as? String { return value }
        if let value = self[key] as? NSNumber { return value.stringValue }
        return fallback
    }

    func int(_ key: String, _ fallback: Int = 0) -> Int {
        if let value = self[key] as? NSNumber { return value.intValue }
        if let value = self[key] as? String, let parsed = Int(value) { return parsed }
        return fallback
    }

    func double(_ key: String, _ fallback: Double = 0) -> Double {
        if let value = self[key] as? NSNumber { return value.doubleValue }
        if let value = self[key] as? String, let parsed = Double(value) { return parsed }
        return fallback
    }

    func bool(_ key: String, _ fallback: Bool = false) -> Bool {
        if let value = self[key] as? NSNumber { return value.boolValue }
        if let value = self[key] as? Bool { return value }
        if let value = self[key] as? String {
            return ["1", "true", "yes", "on"].contains(value.lowercased())
        }
        return fallback
    }

    func dict(_ key: String) -> [String: Any]? {
        self[key] as? [String: Any]
    }

    func dictArray(_ key: String) -> [[String: Any]] {
        (self[key] as? [[String: Any]]) ?? []
    }

    func stringArray(_ key: String) -> [String] {
        if let values = self[key] as? [String] { return values }
        if let values = self[key] as? [Any] { return values.compactMap { $0 as? String } }
        return []
    }
}

enum AppSection: String, CaseIterable, Identifiable {
    case gala
    case legacy

    var id: String { rawValue }

    var title: String {
        switch self {
        case .gala: return "Gala v1.3"
        case .legacy: return "Legacy 0x88BE"
        }
    }

    var subtitle: String {
        switch self {
        case .gala: return "UDP multicast · 225.0.0.0:9999"
        case .legacy: return "Raw Ethernet · discovery & upgrade"
        }
    }

    var icon: String {
        switch self {
        case .gala: return "dot.radiowaves.left.and.right"
        case .legacy: return "network"
        }
    }
}

struct InterfaceModel: Identifiable, Hashable {
    let name: String
    let mac: String
    let ip: String
    let ipv4s: [String]
    let description: String
    let isWifi: Bool
    let isUp: Bool?

    var id: String { name }

    init?(dict: [String: Any]) {
        let name = dict.str("name")
        guard !name.isEmpty else { return nil }
        self.name = name
        self.mac = dict.str("mac")
        self.ip = dict.str("ip")
        let addresses = dict.stringArray("ipv4s")
        self.ipv4s = addresses
        self.description = dict.str("description")
        self.isWifi = dict.bool("is_wifi")
        if let number = dict["is_up"] as? NSNumber {
            self.isUp = number.boolValue
        } else if let value = dict["is_up"] as? Bool {
            self.isUp = value
        } else {
            self.isUp = nil
        }
    }

    var addresses: [String] {
        if !ipv4s.isEmpty { return ipv4s }
        return ip.isEmpty ? [] : [ip]
    }

    var kindLabel: String {
        if isWifi { return "Wi-Fi" }
        if !description.isEmpty { return description }
        return "Ethernet"
    }

    var linkUp: Bool { isUp != false }

    var pickerLabel: String {
        let link = isUp == false ? " · link down" : ""
        return "\(name) · \(kindLabel)\(link)"
    }
}

struct NetworkOption: Identifiable, Hashable {
    let interfaceName: String
    let interfaceKind: String
    let mac: String
    let ip: String
    let isWifi: Bool

    var id: String { "\(interfaceName)|\(ip)" }
    var title: String { "\(interfaceName) · \(ip)" }
    var subtitle: String { "\(interfaceKind) · \(isWifi ? "Wi-Fi" : "Wired") · \(mac)" }
}

struct SelectedFile: Equatable {
    let path: String
    let name: String
    let size: Int

    var sizeText: String { FirmwareModel.formatBytes(size) }
}

struct GalaFileModel: Identifiable, Hashable {
    let key: String
    let label: String
    let name: String
    let path: String
    let size: Int
    let fileType: Int

    var id: String { key }

    init?(dict: [String: Any]) {
        let key = dict.str("key")
        guard !key.isEmpty else { return nil }
        self.key = key
        self.label = dict.str("label", key.capitalized)
        self.name = dict.str("name")
        self.path = dict.str("path")
        self.size = dict.int("size")
        self.fileType = dict.int("type")
    }
}

struct GalaSnapshot: Equatable {
    var running = false
    var packets = 0
    var payloadBytes = 0
    var wireBytes = 0
    var filesCompleted = 0
    var sequence = 0
    var mask = 0
    var fileType = 0
    var typeMask = 0
    var file = ""
    var fileLabel = ""
    var fileSize = 0
    var elapsed = 0.0
    var sendErrors = 0
    var retrying = false
    var lastError = ""
    var localIP = ""
    var sourcePort = 0
    var destination = "225.0.0.0:9999"
    var interfaceName = ""

    mutating func apply(_ dict: [String: Any]) {
        if dict["running"] != nil { running = dict.bool("running", running) }
        if dict["packets"] != nil { packets = dict.int("packets", packets) }
        if dict["payload_bytes"] != nil { payloadBytes = dict.int("payload_bytes", payloadBytes) }
        if dict["wire_bytes"] != nil { wireBytes = dict.int("wire_bytes", wireBytes) }
        if dict["files_completed"] != nil { filesCompleted = dict.int("files_completed", filesCompleted) }
        if dict["sequence"] != nil { sequence = dict.int("sequence", sequence) }
        if dict["mask"] != nil { mask = dict.int("mask", mask) }
        if dict["file_type"] != nil { fileType = dict.int("file_type", fileType) }
        if dict["type_mask"] != nil { typeMask = dict.int("type_mask", typeMask) }
        if dict["file"] != nil { file = dict.str("file", file) }
        if dict["file_label"] != nil { fileLabel = dict.str("file_label", fileLabel) }
        if dict["file_size"] != nil { fileSize = dict.int("file_size", fileSize) }
        if dict["elapsed"] != nil { elapsed = dict.double("elapsed", elapsed) }
        if dict["send_errors"] != nil { sendErrors = dict.int("send_errors", sendErrors) }
        if dict["retrying"] != nil { retrying = dict.bool("retrying", retrying) }
        if dict["last_error"] != nil { lastError = dict.str("last_error", lastError) }
        if dict["local_ip"] != nil { localIP = dict.str("local_ip", localIP) }
        if dict["source_port"] != nil { sourcePort = dict.int("source_port", sourcePort) }
        if dict["destination"] != nil { destination = dict.str("destination", destination) }
        if dict["interface"] != nil { interfaceName = dict.str("interface", interfaceName) }
    }

    var payloadKB: Double { Double(payloadBytes) / 1024.0 }
    var wireKB: Double { Double(wireBytes) / 1024.0 }
    var dataRateKBPerSecond: Double {
        guard elapsed > 0.05 else { return 0 }
        return payloadKB / elapsed
    }
    var packetRatePerSecond: Double {
        guard elapsed > 0.05 else { return 0 }
        return Double(packets) / elapsed
    }
}

struct FirmwareModel: Equatable {
    let path: String
    let name: String
    let version: String
    let fileType: String
    let md5: String
    let size: Int
    let crc32: Int
    let totalChunks: Int
    let chunkSize: Int

    init?(dict: [String: Any]) {
        let path = dict.str("path")
        let name = dict.str("name")
        guard !path.isEmpty, !name.isEmpty else { return nil }
        self.path = path
        self.name = name
        self.version = dict.str("version", "1.0")
        self.fileType = dict.str("file_type", "Firmware")
        self.md5 = dict.str("md5")
        self.size = dict.int("size")
        self.crc32 = dict.int("crc32")
        self.totalChunks = dict.int("total_chunks")
        self.chunkSize = dict.int("chunk_size", 1024)
    }

    var formattedSize: String { FirmwareModel.formatBytes(size) }
    var crcHex: String { String(format: "0x%08x", UInt32(truncatingIfNeeded: crc32)) }

    static func formatBytes(_ bytes: Int) -> String {
        if bytes < 1024 { return "\(bytes) B" }
        let kb = Double(bytes) / 1024.0
        if kb < 1024 { return String(format: "%.2f KB", kb) }
        let mb = kb / 1024.0
        if mb < 1024 { return String(format: "%.2f MB", mb) }
        let gb = mb / 1024.0
        return String(format: "%.2f GB", gb)
    }
}

struct DeviceModel: Identifiable, Hashable {
    let mac: String
    let sn: String
    let status: String
    let statusLabel: String
    let onuStatus: Int
    let receivedBlocks: Int

    var id: String { mac }

    init?(dict: [String: Any]) {
        let mac = dict.str("mac")
        guard !mac.isEmpty else { return nil }
        self.mac = mac
        self.sn = dict.str("sn")
        self.status = dict.str("status", "not_upgraded")
        self.statusLabel = dict.str("status_label", self.status)
        self.onuStatus = dict.int("onu_status", -1)
        self.receivedBlocks = dict.int("received_blocks")
    }

    var displaySN: String { sn.isEmpty ? "Unknown" : sn }
    var isSuccess: Bool { status == "upgrade_success" || status == "restore_factory_success" }
    var isFailure: Bool {
        ["status_transmitting_failed", "upgrade_failed", "restore_factory_failed", "check_failed"].contains(status)
    }
    var isTimeout: Bool { status == "upgrade_timeout" }
    var isActive: Bool {
        ["status_transmitting", "status_transmitting_done", "upgrading", "restoring_factory"].contains(status)
    }
}

struct LegacyState: Equatable {
    var bound = false
    var sending = false
    var discovering = false
    var ready = false
    var allSuccess = false
    var error: String? = nil
    var interface: InterfaceModel? = nil
    var restore = false
    var upgrade = true

    mutating func apply(_ dict: [String: Any]) {
        if dict["bound"] != nil { bound = dict.bool("bound", bound) }
        if dict["sending"] != nil { sending = dict.bool("sending", sending) }
        if dict["discovering"] != nil { discovering = dict.bool("discovering", discovering) }
        if dict["ready"] != nil { ready = dict.bool("ready", ready) }
        if dict["all_success"] != nil { allSuccess = dict.bool("all_success", allSuccess) }
        if let rawError = dict["error"] as? String, !rawError.isEmpty {
            error = rawError
        } else if dict["error"] != nil {
            error = nil
        }
        if let ifaceDict = dict["interface"] as? [String: Any],
           let iface = InterfaceModel(dict: ifaceDict) {
            interface = iface
        } else if dict["bound"] != nil {
            interface = nil
        }
        if let mode = dict["mode"] as? [String: Any] {
            restore = mode.bool("restore", restore)
            upgrade = mode.bool("upgrade", upgrade)
        }
    }
}

struct LogEntry: Identifiable {
    let id = UUID()
    let date: Date
    let level: String
    let message: String
    let scope: String
}
