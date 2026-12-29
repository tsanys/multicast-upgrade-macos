import Foundation

final class BackendClient {
    enum BackendError: LocalizedError {
        case notFound
        case launchFailed(String)
        case notRunning
        case message(String)

        var errorDescription: String? {
            switch self {
            case .notFound:
                return "The bundled Python backend executable could not be found."
            case .launchFailed(let reason):
                return "Could not start the backend: \(reason)"
            case .notRunning:
                return "The backend is not running."
            case .message(let text):
                return text
            }
        }
    }

    typealias Completion = (Result<[String: Any], Error>) -> Void

    private struct LaunchSpec {
        let url: URL
        let arguments: [String]
        let environment: [String: String]
    }

    private let lock = NSLock()
    private var process: Process?
    private var stdinPipe: Pipe?
    private var stdoutPipe: Pipe?
    private var stderrPipe: Pipe?
    private var nextID = 1
    private var pending: [Int: Completion] = [:]
    private let writeQueue = DispatchQueue(label: "com.tsanys.multicast-upgrade.backend.write")
    private let parseQueue = DispatchQueue(label: "com.tsanys.multicast-upgrade.backend.parse")
    private var stdoutBuffer = Data()
    private var stderrTail = ""
    private var intentionalStop = false

    var onEvent: (([String: Any]) -> Void)?
    var onTermination: ((String) -> Void)?

    var isRunning: Bool {
        lock.lock()
        defer { lock.unlock() }
        return process?.isRunning ?? false
    }

    func start() throws {
        if isRunning { return }
        guard let launch = Self.resolveBackend() else {
            throw BackendError.notFound
        }
        let proc = Process()
        proc.executableURL = launch.url
        proc.arguments = launch.arguments
        var environment = ProcessInfo.processInfo.environment
        for (key, value) in launch.environment {
            environment[key] = value
        }
        environment["PYTHONUNBUFFERED"] = "1"
        proc.environment = environment
        proc.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser

        let inPipe = Pipe()
        let outPipe = Pipe()
        let errPipe = Pipe()
        proc.standardInput = inPipe
        proc.standardOutput = outPipe
        proc.standardError = errPipe

        lock.lock()
        process = proc
        stdinPipe = inPipe
        stdoutPipe = outPipe
        stderrPipe = errPipe
        stdoutBuffer = Data()
        stderrTail = ""
        pending.removeAll()
        intentionalStop = false
        nextID = 1
        lock.unlock()

        outPipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { return }
            self?.consumeStdout(data)
        }
        errPipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { return }
            self?.consumeStderr(data)
        }
        proc.terminationHandler = { [weak self] finished in
            self?.handleTermination(status: finished.terminationStatus)
        }
        do {
            try proc.run()
        } catch {
            clearReadHandlers()
            lock.lock()
            process = nil
            stdinPipe = nil
            stdoutPipe = nil
            stderrPipe = nil
            lock.unlock()
            throw BackendError.launchFailed(error.localizedDescription)
        }
    }

    func request(_ command: String, _ arguments: [String: Any] = [:], completion: Completion? = nil) {
        guard isRunning else {
            if let completion {
                DispatchQueue.main.async {
                    completion(.failure(BackendError.notRunning))
                }
            }
            return
        }
        lock.lock()
        let id = nextID
        nextID += 1
        if let completion {
            pending[id] = completion
        }
        let input = stdinPipe
        lock.unlock()

        var payload = arguments
        payload["id"] = id
        payload["cmd"] = command
        guard var data = try? JSONSerialization.data(withJSONObject: payload) else {
            failPending(id: id, error: BackendError.message("Could not encode request"))
            return
        }
        data.append(0x0A)
        writeQueue.async { [weak self] in
            guard let self else { return }
            guard let handle = input?.fileHandleForWriting else {
                self.failPending(id: id, error: BackendError.notRunning)
                return
            }
            do {
                try handle.write(contentsOf: data)
            } catch {
                self.failPending(
                    id: id,
                    error: BackendError.message("Could not write to backend: \(error.localizedDescription)")
                )
            }
        }
    }

    func stop() {
        lock.lock()
        intentionalStop = true
        let activeProcess = process
        let input = stdinPipe
        let id = nextID
        nextID += 1
        let callbacks = pending
        pending.removeAll()
        lock.unlock()

        if let handle = input?.fileHandleForWriting {
            let line = Data("{\"id\":\(id),\"cmd\":\"quit\"}\n".utf8)
            try? handle.write(contentsOf: line)
            try? handle.close()
        }
        if let activeProcess {
            let deadline = Date().addingTimeInterval(1.2)
            while activeProcess.isRunning && Date() < deadline {
                usleep(20_000)
            }
            if activeProcess.isRunning {
                activeProcess.terminate()
            }
        }
        clearReadHandlers()
        for (_, callback) in callbacks {
            DispatchQueue.main.async {
                callback(.failure(BackendError.message("Backend stopped")))
            }
        }
    }

    // MARK: - Private plumbing

    private func failPending(id: Int, error: Error) {
        lock.lock()
        let callback = pending.removeValue(forKey: id)
        lock.unlock()
        if let callback {
            DispatchQueue.main.async { callback(.failure(error)) }
        }
    }

    private func consumeStdout(_ data: Data) {
        parseQueue.async { [weak self] in
            guard let self else { return }
            self.stdoutBuffer.append(data)
            while let newline = self.stdoutBuffer.firstIndex(of: 0x0A) {
                let lineData = self.stdoutBuffer.subdata(in: self.stdoutBuffer.startIndex..<newline)
                self.stdoutBuffer.removeSubrange(self.stdoutBuffer.startIndex...newline)
                if lineData.isEmpty { continue }
                guard let object = try? JSONSerialization.jsonObject(with: lineData) as? [String: Any] else {
                    continue
                }
                self.handleMessage(object)
            }
        }
    }

    private func consumeStderr(_ data: Data) {
        guard let text = String(data: data, encoding: .utf8) else { return }
        lock.lock()
        stderrTail.append(text)
        if stderrTail.count > 4000 {
            stderrTail = String(stderrTail.suffix(4000))
        }
        lock.unlock()
    }

    private func handleMessage(_ object: [String: Any]) {
        if let event = object["event"] as? String {
            guard event.isEmpty == false else { return }
            DispatchQueue.main.async { [weak self] in
                self?.onEvent?(object)
            }
            return
        }
        let id = (object["id"] as? NSNumber)?.intValue
        var callback: Completion?
        if let id {
            lock.lock()
            callback = pending.removeValue(forKey: id)
            lock.unlock()
        }
        guard let callback else { return }
        if object.bool("ok") {
            DispatchQueue.main.async { callback(.success(object)) }
        } else {
            let error = BackendError.message(object.str("error", "Unknown backend error"))
            DispatchQueue.main.async { callback(.failure(error)) }
        }
    }

    private func handleTermination(status: Int32) {
        lock.lock()
        let wasIntentional = intentionalStop
        let tail = stderrTail.trimmingCharacters(in: .whitespacesAndNewlines)
        let callbacks = pending
        pending.removeAll()
        let outPipe = stdoutPipe
        let errPipe = stderrPipe
        process = nil
        stdinPipe = nil
        stdoutPipe = nil
        stderrPipe = nil
        lock.unlock()

        outPipe?.fileHandleForReading.readabilityHandler = nil
        errPipe?.fileHandleForReading.readabilityHandler = nil
        for (_, callback) in callbacks {
            DispatchQueue.main.async {
                callback(.failure(BackendError.message("Backend stopped")))
            }
        }
        DispatchQueue.main.async { [weak self] in
            guard let self, !wasIntentional else { return }
            let suffix = tail.isEmpty ? "" : ": \(String(tail.suffix(400)))"
            self.onTermination?("Backend exited with status \(status)\(suffix)")
        }
    }

    private func clearReadHandlers() {
        lock.lock()
        let outPipe = stdoutPipe
        let errPipe = stderrPipe
        lock.unlock()
        outPipe?.fileHandleForReading.readabilityHandler = nil
        errPipe?.fileHandleForReading.readabilityHandler = nil
    }

    private static func resolveBackend() -> LaunchSpec? {
        let fileManager = FileManager.default
        let environment = ProcessInfo.processInfo.environment

        if let override = environment["MU_BACKEND_BIN"], !override.isEmpty,
           fileManager.isExecutableFile(atPath: override) {
            return LaunchSpec(
                url: URL(fileURLWithPath: override),
                arguments: ["serve"],
                environment: [:]
            )
        }
        if let resources = Bundle.main.resourceURL {
            let bundled = resources.appendingPathComponent("backend/multicast-upgrade-backend")
            if fileManager.isExecutableFile(atPath: bundled.path) {
                return LaunchSpec(url: bundled, arguments: ["serve"], environment: [:])
            }
        }
        if let python = environment["MU_DEV_PYTHON"], !python.isEmpty,
           fileManager.isExecutableFile(atPath: python) {
            let root = environment["MU_DEV_ROOT"] ?? fileManager.currentDirectoryPath
            let sourcePath = URL(fileURLWithPath: root).appendingPathComponent("src").path
            return LaunchSpec(
                url: URL(fileURLWithPath: python),
                arguments: ["-m", "multicast_upgrade.cli", "serve"],
                environment: ["PYTHONPATH": sourcePath]
            )
        }
        // Source-checkout convenience: look next to the current executable.
        let executableDir = Bundle.main.executableURL?.deletingLastPathComponent()
        if let executableDir {
            var directory = executableDir
            for _ in 0..<5 {
                let python = directory.appendingPathComponent(".venv/bin/python")
                let source = directory.appendingPathComponent("src/multicast_upgrade")
                if fileManager.isExecutableFile(atPath: python.path),
                   fileManager.fileExists(atPath: source.path) {
                    return LaunchSpec(
                        url: python,
                        arguments: ["-m", "multicast_upgrade.cli", "serve"],
                        environment: ["PYTHONPATH": directory.appendingPathComponent("src").path]
                    )
                }
                directory = directory.deletingLastPathComponent()
            }
        }
        return nil
    }
}
