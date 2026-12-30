import Foundation

final class AppModel: ObservableObject {
    // Backend & shell state
    @Published var backendReady = false
    @Published var backendVersion = ""
    @Published var backendError: String?
    @Published var section: AppSection = .gala
    @Published var showAbout = false
    @Published var logs: [LogEntry] = []

    // Interfaces
    @Published var interfaces: [InterfaceModel] = []
    @Published var rawAccess = true
    @Published var rawAccessHelp = ""

    // Gala v1.3
    @Published var gala = GalaSnapshot()
    @Published var galaRunning = false
    @Published var galaNetworkID = ""
    @Published var galaNetworkAuto = true
    @Published var galaBootbase: SelectedFile?
    @Published var galaImagebin: SelectedFile?
    @Published var galaError: String?
    let galaInterval = 0.020
    var galaIntervalLabel: String { String(format: "%.0f ms interval", galaInterval * 1000) }

    // Legacy 0x88BE
    @Published var legacyState = LegacyState()
    @Published var legacyDevices: [DeviceModel] = []
    @Published var legacySelectedInterface = ""
    @Published var legacyUpgrade = true
    @Published var legacyReset = false
    @Published var legacyFirmware: FirmwareModel?
    @Published var legacyError: String?
    @Published var legacyProgress = ""
    @Published var legacySending = false
    @Published var legacyBinding = false

    private let backend = BackendClient()
    private var started = false
    private var legacyLastLoggedPercent = -1
    private var legacyAllSuccessAnnounced = false

    init() {
        backend.onEvent = { [weak self] event in
            self?.handleEvent(event)
        }
        backend.onTermination = { [weak self] message in
            self?.handleBackendTermination(message)
        }
    }

    // MARK: - Derived state

    var networkOptions: [NetworkOption] {
        interfaces.flatMap { iface in
            iface.addresses.map { ip in
                NetworkOption(
                    interfaceName: iface.name,
                    interfaceKind: iface.kindLabel,
                    mac: iface.mac,
                    ip: ip,
                    isWifi: iface.isWifi
                )
            }
        }
    }

    var selectedGalaNetwork: NetworkOption? {
        networkOptions.first { $0.id == galaNetworkID }
    }

    var selectedLegacyInterface: InterfaceModel? {
        interfaces.first { $0.name == legacySelectedInterface }
    }

    var canRefreshInterfaces: Bool {
        !galaRunning && !legacyState.sending && !legacyBinding
    }

    func logs(for scope: String) -> [LogEntry] {
        logs.filter { $0.scope == scope || $0.scope == "app" }
    }

    var legacyActiveCount: Int {
        legacyDevices.filter { $0.isActive || $0.isSuccess }.count
    }

    // MARK: - Lifecycle

    func start() {
        if started { return }
        started = true
        backendError = nil
        do {
            try backend.start()
        } catch {
            backendReady = false
            backendError = error.localizedDescription
            appendLog(level: "error", message: error.localizedDescription, scope: "app")
            return
        }
        backend.request("ping") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply):
                self.backendVersion = reply.str("version")
                self.backendReady = true
                self.backendError = nil
                self.refreshInterfaces()
            case .failure(let error):
                self.backendReady = false
                self.backendError = error.localizedDescription
            }
        }
    }

    func retryBackend() {
        guard !backendReady else { return }
        backendError = nil
        started = false
        start()
    }

    func shutdown() {
        backend.stop()
    }

    func handleBackendTermination(_ message: String) {
        backendReady = false
        galaRunning = false
        legacySending = false
        legacyState.sending = false
        backendError = message
        appendLog(level: "error", message: message, scope: "app")
    }

    // MARK: - Interfaces

    func refreshInterfaces(showLog: Bool = false) {
        guard backendReady else { return }
        backend.request("interfaces") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply):
                self.rawAccess = reply.bool("raw_access", true)
                self.rawAccessHelp = reply.str("raw_access_help")
                let list = reply.dictArray("interfaces").compactMap { InterfaceModel(dict: $0) }
                self.interfaces = list
                self.reconcileSelections()
                if showLog {
                    let scope = self.section == .gala ? "gala" : "legacy"
                    self.appendLog(
                        level: "info",
                        message: "Interface list refreshed (\(list.count) interface(s) found).",
                        scope: scope
                    )
                }
            case .failure(let error):
                self.appendLog(
                    level: "error",
                    message: "Could not refresh interfaces: \(error.localizedDescription)",
                    scope: "app"
                )
            }
        }
    }

    private func interfaceScore(_ iface: InterfaceModel) -> Int {
        var score = 0
        if iface.linkUp { score += 8 }
        if !iface.addresses.isEmpty { score += 4 }
        if !iface.isWifi { score += 2 }
        if !iface.mac.isEmpty { score += 1 }
        return score
    }

    func selectGalaNetwork(_ id: String) {
        guard id != galaNetworkID else { return }
        galaNetworkID = id
        galaNetworkAuto = false
    }

    func appDidBecomeActive() {
        guard backendReady, !galaRunning, !legacyState.sending, !legacyBinding else { return }
        refreshInterfaces()
    }

    private func preferredGalaOption(_ options: [NetworkOption]) -> NetworkOption? {
        options.sorted { lhs, rhs in
            let lhsUp = interfaces.first { $0.name == lhs.interfaceName }?.linkUp ?? true
            let rhsUp = interfaces.first { $0.name == rhs.interfaceName }?.linkUp ?? true
            if lhsUp != rhsUp { return lhsUp && !rhsUp }
            if lhs.isWifi != rhs.isWifi { return !lhs.isWifi }
            return lhs.title < rhs.title
        }.first
    }

    private func reconcileSelections() {
        let options = networkOptions
        let currentValid = options.contains(where: { $0.id == galaNetworkID })
        if !galaRunning && (galaNetworkAuto || !currentValid) {
            galaNetworkID = preferredGalaOption(options)?.id ?? ""
        }
        if legacyState.bound, let boundName = legacyState.interface?.name {
            legacySelectedInterface = boundName
        } else if !interfaces.contains(where: { $0.name == legacySelectedInterface }) {
            let preferred = interfaces.sorted { interfaceScore($0) > interfaceScore($1) }.first
            legacySelectedInterface = preferred?.name ?? ""
        }
    }

    // MARK: - Logging

    func appendLog(level: String, message: String, scope: String) {
        let entry = LogEntry(
            date: Date(),
            level: level.lowercased(),
            message: message,
            scope: scope
        )
        logs.append(entry)
        if logs.count > 600 {
            logs.removeFirst(logs.count - 500)
        }
    }

    func clearLogs(scope: String) {
        logs.removeAll { $0.scope == scope }
    }

    // MARK: - Gala operations

    func setGalaFile(kind: String, url: URL) {
        let values = try? url.resourceValues(forKeys: [.fileSizeKey])
        let size = values?.fileSize ?? 0
        let file = SelectedFile(path: url.path, name: url.lastPathComponent, size: size)
        if kind == "bootbase" {
            galaBootbase = file
        } else {
            galaImagebin = file
        }
        galaError = nil
        let label = kind == "bootbase" ? "BootBase" : "ImageBin"
        appendLog(
            level: "info",
            message: "Selected \(label) file: \(file.name) (\(file.sizeText))",
            scope: "gala"
        )
    }

    func clearGalaFile(kind: String) {
        if kind == "bootbase" {
            galaBootbase = nil
        } else {
            galaImagebin = nil
        }
    }

    func startGala() {
        galaError = nil
        guard !galaRunning else { return }
        guard let network = selectedGalaNetwork else {
            galaError = "Select a network interface with an IPv4 address."
            return
        }
        guard galaBootbase != nil || galaImagebin != nil else {
            galaError = "Select a BootBase and/or ImageBin file first."
            return
        }
        var args: [String: Any] = [
            "local_ip": network.ip,
            "interface": network.interfaceName,
            "interval": galaInterval
        ]
        if let file = galaBootbase { args["bootbase"] = file.path }
        if let file = galaImagebin { args["imagebin"] = file.path }
        backend.request("gala_start", args) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply):
                self.gala.apply(reply)
                self.galaRunning = reply.bool("running", true)
                self.galaError = nil
            case .failure(let error):
                self.galaError = error.localizedDescription
                self.galaRunning = false
                self.appendLog(
                    level: "error",
                    message: "Gala start failed: \(error.localizedDescription)",
                    scope: "gala"
                )
                // The cached interface/IP may be stale after a link flap.
                self.refreshInterfaces()
            }
        }
    }

    func stopGala() {
        guard galaRunning || backendReady else { return }
        backend.request("gala_stop") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply):
                self.gala.apply(reply)
                self.galaRunning = reply.bool("running", false)
            case .failure(let error):
                self.galaError = error.localizedDescription
                self.galaRunning = false
                self.appendLog(
                    level: "error",
                    message: "Gala stop failed: \(error.localizedDescription)",
                    scope: "gala"
                )
            }
        }
    }

    // MARK: - Legacy operations

    func bindLegacy() {
        legacyError = nil
        guard let iface = selectedLegacyInterface else {
            legacyError = "Select a network interface first."
            return
        }
        legacyBinding = true
        backend.request(
            "legacy_bind",
            [
                "interface": iface.name,
                "upgrade": legacyUpgrade,
                "reset": legacyReset
            ]
        ) { [weak self] result in
            guard let self else { return }
            self.legacyBinding = false
            switch result {
            case .success(let reply):
                self.applyLegacyState(reply)
                self.legacySelectedInterface = iface.name
                self.legacyDevices = []
                self.legacyProgress = ""
                self.legacyLastLoggedPercent = -1
                self.legacyAllSuccessAnnounced = false
            case .failure(let error):
                var reset = LegacyState()
                reset.restore = self.legacyReset
                reset.upgrade = self.legacyUpgrade
                self.legacyState = reset
                self.legacySending = false
                self.legacyDevices = []
                self.legacyProgress = ""
                self.legacyError = error.localizedDescription
                self.appendLog(
                    level: "error",
                    message: "Bind failed: \(error.localizedDescription)",
                    scope: "legacy"
                )
            }
        }
    }

    func unbindLegacy() {
        legacyError = nil
        backend.request("legacy_unbind") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply):
                self.applyLegacyState(reply)
                self.legacyDevices = []
                self.legacyProgress = ""
                self.legacyLastLoggedPercent = -1
                self.legacyAllSuccessAnnounced = false
            case .failure(let error):
                self.legacyError = error.localizedDescription
            }
        }
    }

    func startLegacy() {
        legacyError = nil
        guard legacyState.bound else {
            legacyError = "Bind a network interface first."
            return
        }
        guard legacyUpgrade || legacyReset else {
            legacyError = "Select Upgrade and/or Reset to Factory."
            return
        }
        if legacyUpgrade && legacyFirmware == nil {
            legacyError = "Select an upgrade package first."
            return
        }
        guard backendReady else {
            legacyError = "Backend is not ready."
            return
        }
        var args: [String: Any] = [
            "upgrade": legacyUpgrade,
            "reset": legacyReset
        ]
        if let firmware = legacyFirmware {
            args["firmware"] = firmware.path
        }
        legacyLastLoggedPercent = -1
        legacyAllSuccessAnnounced = false
        backend.request("legacy_start", args) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply):
                if let state = reply.dict("state") {
                    self.applyLegacyState(state)
                } else {
                    self.applyLegacyState(reply)
                }
                if let fwDict = reply.dict("firmware"), let firmware = FirmwareModel(dict: fwDict) {
                    self.legacyFirmware = firmware
                }
                self.legacySending = self.legacyState.sending
                if self.legacyProgress.isEmpty {
                    self.legacyProgress = self.legacyUpgrade
                        ? "Starting transmission..."
                        : "Sending reset packets..."
                }
            case .failure(let error):
                self.legacyError = error.localizedDescription
                self.legacySending = false
                self.legacyProgress = ""
                self.appendLog(
                    level: "error",
                    message: "Start failed: \(error.localizedDescription)",
                    scope: "legacy"
                )
            }
        }
    }

    func stopLegacy() {
        legacyError = nil
        backend.request("legacy_stop") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply):
                if let state = reply.dict("state") {
                    self.applyLegacyState(state)
                } else {
                    self.applyLegacyState(reply)
                }
                self.legacySending = self.legacyState.sending
                self.legacyProgress = ""
            case .failure(let error):
                self.legacyError = error.localizedDescription
                self.appendLog(
                    level: "error",
                    message: "Stop failed: \(error.localizedDescription)",
                    scope: "legacy"
                )
            }
        }
    }

    func setLegacyMode(upgrade: Bool, reset: Bool) {
        legacyUpgrade = upgrade
        legacyReset = reset
        legacyError = nil
        guard legacyState.bound, !legacyState.sending else { return }
        backend.request(
            "legacy_set_mode",
            ["upgrade": upgrade, "reset": reset]
        ) { [weak self] result in
            guard let self else { return }
            if case .success(let reply) = result {
                if let mode = reply.dict("mode") {
                    self.legacyUpgrade = mode.bool("upgrade", upgrade)
                    self.legacyReset = mode.bool("reset", reset)
                }
                if let devices = reply["devices"] as? [[String: Any]] {
                    self.legacyDevices = devices.compactMap { DeviceModel(dict: $0) }
                }
            }
        }
    }

    func inspectFirmware(url: URL) {
        legacyError = nil
        backend.request("firmware_inspect", ["path": url.path]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply):
                guard let dict = reply.dict("firmware"), let firmware = FirmwareModel(dict: dict) else {
                    self.legacyError = "Could not read package metadata."
                    return
                }
                self.legacyFirmware = firmware
                self.appendLog(
                    level: "info",
                    message: "Selected package: \(firmware.name) · \(firmware.formattedSize) · version \(firmware.version) · \(firmware.totalChunks) pieces",
                    scope: "legacy"
                )
                self.appendLog(
                    level: "info",
                    message: "Package details: type \(firmware.fileType) · CRC32 \(firmware.crcHex) · MD5 \(firmware.md5)",
                    scope: "legacy"
                )
            case .failure(let error):
                self.legacyError = error.localizedDescription
                self.appendLog(
                    level: "error",
                    message: "Error reading package: \(error.localizedDescription)",
                    scope: "legacy"
                )
            }
        }
    }

    // MARK: - Event handling

    private func handleEvent(_ event: [String: Any]) {
        let name = event.str("event")
        switch name {
        case "log":
            appendLog(
                level: event.str("level", "info"),
                message: event.str("message"),
                scope: event.str("scope", "app")
            )
        case "gala_state":
            gala.apply(event)
            galaRunning = event.bool("running", galaRunning)
            if galaRunning { galaError = nil }
        case "gala_progress":
            gala.apply(event)
            if event["running"] != nil {
                galaRunning = event.bool("running", galaRunning)
            }
        case "gala_error":
            galaError = event.str("message", "Unknown Gala error")
            galaRunning = false
        case "legacy_state":
            let wasReady = legacyState.ready
            applyLegacyState(event)
            if !wasReady && legacyState.ready {
                legacyError = nil
            }
        case "legacy_ready":
            applyLegacyState(event)
            legacyError = nil
        case "legacy_error":
            legacyError = event.str("message", "Legacy backend error")
            legacySending = false
            legacyProgress = ""
            legacyState.sending = false
        case "legacy_devices":
            legacyDevices = event.dictArray("devices").compactMap { DeviceModel(dict: $0) }
        case "legacy_progress":
            handleLegacyProgress(event)
        case "legacy_device":
            handleLegacyDevice(event)
        default:
            break
        }
    }

    private func applyLegacyState(_ dict: [String: Any]) {
        let wasSending = legacyState.sending
        let wasBound = legacyState.bound
        legacyState.apply(dict)
        legacySending = legacyState.sending
        if wasSending && !legacyState.sending {
            legacyProgress = ""
        }
        if let iface = legacyState.interface {
            legacySelectedInterface = iface.name
        }
        if legacyState.allSuccess && !legacyAllSuccessAnnounced {
            legacyAllSuccessAnnounced = true
            appendLog(
                level: "success",
                message: "All tracked devices report success. Stop when you are ready.",
                scope: "legacy"
            )
        }
        if !legacyState.allSuccess && wasBound != legacyState.bound {
            legacyAllSuccessAnnounced = false
        }
        if let error = legacyState.error, !error.isEmpty {
            legacyError = error
        }
    }

    private func handleLegacyProgress(_ event: [String: Any]) {
        let percentage = event.int("percentage")
        let chunk = event.int("chunk_num")
        let total = event.int("total_chunks")
        legacyProgress = "Sending pass \(percentage)% · chunk \(chunk)/\(total)"
        if chunk <= 1 {
            legacyLastLoggedPercent = -1
        }
        if percentage >= legacyLastLoggedPercent + 25 || (percentage == 100 && legacyLastLoggedPercent < 100) {
            legacyLastLoggedPercent = percentage
            appendLog(
                level: "info",
                message: "Sending pass progress: \(percentage)% (chunk \(chunk)/\(total))",
                scope: "legacy"
            )
        }
    }

    private func handleLegacyDevice(_ event: [String: Any]) {
        let devices = event.dictArray("devices").compactMap { DeviceModel(dict: $0) }
        if !devices.isEmpty {
            legacyDevices = devices
        } else if let dict = event.dict("device"), let device = DeviceModel(dict: dict) {
            upsertDevice(device)
        }
        guard let deviceDict = event.dict("device"), let device = DeviceModel(dict: deviceDict) else {
            return
        }
        let kind = event.str("kind")
        let sn = device.displaySN
        switch kind {
        case "discovered":
            appendLog(
                level: "success",
                message: "New device discovered: SN=\(sn) · MAC=\(device.mac) · status \(device.statusLabel)",
                scope: "legacy"
            )
        case "timeout":
            appendLog(
                level: "error",
                message: "Device timeout: SN=\(sn) · MAC=\(device.mac)",
                scope: "legacy"
            )
        case "changed":
            let previous = event.str("previous_label", "Unknown")
            let level: String
            if device.isSuccess {
                level = "success"
            } else if device.isFailure || device.isTimeout {
                level = "error"
            } else {
                level = "info"
            }
            appendLog(
                level: level,
                message: "\(device.mac) (\(sn)): \(previous) → \(device.statusLabel) · blocks \(device.receivedBlocks)",
                scope: "legacy"
            )
        default:
            break
        }
    }

    private func upsertDevice(_ device: DeviceModel) {
        if let index = legacyDevices.firstIndex(where: { $0.mac == device.mac }) {
            legacyDevices[index] = device
        } else {
            legacyDevices.append(device)
        }
    }
}
