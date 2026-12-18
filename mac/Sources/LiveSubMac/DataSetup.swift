#if canImport(LiveSubCore)
import LiveSubCore
#endif
import AppKit
import Foundation

// MARK: - Thư mục dữ liệu

/// Nơi lưu model, giọng đọc, Python… (người dùng chọn trong trang Cài đặt).
enum DataLocation {
    static let key = "dataDirectory"
    private static var fm: FileManager { .default }

    static func looksLikeData(_ u: URL) -> Bool {
        fm.fileExists(atPath: u.appendingPathComponent("tts").path)
            || fm.fileExists(atPath: u.appendingPathComponent("models").path)
    }

    /// Tìm theo thứ tự: biến LIVESUB_DATA → thư mục đã chọn → cạnh app (…/LiveSub/data)
    /// → ~/Desktop/CLOUDE THƯ MỤC LÀM VIỆC/LiveSub/data → đề xuất ~/TA-LiveSub Data.
    static func current() -> URL {
        if let env = ProcessInfo.processInfo.environment["LIVESUB_DATA"] { return URL(fileURLWithPath: env) }
        if let saved = UserDefaults.standard.string(forKey: key) {
            var isDir: ObjCBool = false
            if fm.fileExists(atPath: saved, isDirectory: &isDir), isDir.boolValue { return URL(fileURLWithPath: saved) }
        }
        let besideApp = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("data")
        let desktop = fm.homeDirectoryForCurrentUser
            .appendingPathComponent("Desktop/CLOUDE THƯ MỤC LÀM VIỆC/LiveSub/data")
        for u in [besideApp, desktop] where looksLikeData(u) {
            set(u)
            return u
        }
        return fm.homeDirectoryForCurrentUser.appendingPathComponent("TA-LiveSub Data")
    }

    static func set(_ u: URL) { UserDefaults.standard.set(u.path, forKey: key) }

    static func freeBytes(at u: URL) -> Int64 {
        var probe = u
        while !fm.fileExists(atPath: probe.path), probe.pathComponents.count > 1 { probe.deleteLastPathComponent() }
        let v = try? probe.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        return v?.volumeAvailableCapacityForImportantUsage ?? 0
    }
}

func formatBytes(_ b: Int64) -> String {
    ByteCountFormatter.string(fromByteCount: b, countStyle: .file)
}

// MARK: - Nguồn tải (cố định phiên bản để lần nào cài cũng giống nhau)

enum Downloads {
    static let python = "https://github.com/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%2B20261124-aarch64-apple-darwin-install_only.tar.gz"
    static let llamaTag = "b12819"
    static let llama = "https://github.com/ggml-org/llama.cpp/releases/download/\(llamaTag)/llama-\(llamaTag)-bin-macos-arm64.tar.gz"
    static let gemmaFile = "gemma-3-4B-it-QAT-Q4_0.gguf"
    static let gemma = "https://huggingface.co/lmstudio-community/gemma-3-4B-it-qat-GGUF/resolve/main/\(gemmaFile)"
    static let piperPackage = "piper-tts==1.8.0"
    static let vieneuPackage = "vieneu==3.8.5"
    /// VieNeu chỉ đòi tokenizers>=0.20, không chặn bản trên. tokenizers 1.0.0 (16/12/2026) bỏ Tokenizer.encode nên
    /// VieNeu cài mới bị lỗi "'tokenizers.Tokenizer' object has no attribute 'encode'": khoá về 0.x (đã thử 0.23.3).
    static let vieneuPins = ["tokenizers>=0.20,<1.0"]

    /// Môi trường VieNeu cài sau 16/12/2026 có tokenizers 1.x (bị lỗi): coi như chưa cài để người dùng bấm cài lại.
    static func vieneuBroken(in d: URL) -> Bool {
        let lib = d.appendingPathComponent("tts/vieneu-venv/lib")
        let fm = FileManager.default
        for py in (try? fm.contentsOfDirectory(atPath: lib.path)) ?? [] {
            let sp = lib.appendingPathComponent(py).appendingPathComponent("site-packages")
            if ((try? fm.contentsOfDirectory(atPath: sp.path)) ?? []).contains(where: { $0.hasPrefix("tokenizers-1.") }) {
                return true
            }
        }
        return false
    }

    /// Giọng Piper: (tên file trong models/piper, URL không kèm đuôi, dung lượng .onnx)
    static let piperVoices: [(file: String, url: String, bytes: Int64)] = {
        let hf = "https://huggingface.co"
        // Chỉ giữ giọng có giấy phép rõ ràng (app đăng công khai). Từ 3.0 bỏ Trầm Vang, Điềm Đạm, Alto Trầm
        // (vnhellboy/vietnamese-piper-voices: không ghi giấy phép), giống bản Windows.
        return [
            ("vi_VN-vais1000-medium", "\(hf)/rhasspy/piper-voices/resolve/main/vi/vi_VN/vais1000/medium/vi_VN-vais1000-medium", 63_221_984),
            ("vi_VN-csa-v3-medium", "\(hf)/CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39/resolve/main/vi_VN-csa-voice-piper-v3-medium", 77_100_991),
        ]
    }()
}

// MARK: - Bộ chạy model dịch tích hợp (llama.cpp)

/// Chạy llama-server ở nền khi chọn "Tích hợp sẵn"; tắt khi thoát app.
final class LlamaServer {
    static let shared = LlamaServer()
    static let port = 8089
    private var process: Process?

    static func binary(in data: URL) -> URL { data.appendingPathComponent("runtime/llama/llama-server") }

    /// Model gemma 3 4B: bản tải bằng trang Cài đặt, hoặc bản LM Studio đã có sẵn.
    static func model(in data: URL) -> URL? {
        let candidates = [
            data.appendingPathComponent("models/llm/\(Downloads.gemmaFile)"),
            data.appendingPathComponent("models/lmstudio/lmstudio-community/gemma-3-4B-it-qat-GGUF/\(Downloads.gemmaFile)"),
        ]
        return candidates.first { FileManager.default.fileExists(atPath: $0.path) }
    }

    static func isInstalled(in data: URL) -> Bool {
        FileManager.default.fileExists(atPath: binary(in: data).path) && model(in: data) != nil
    }

    private func healthy() async -> Bool {
        var req = URLRequest(url: URL(string: "http://127.0.0.1:\(Self.port)/health")!)
        req.timeoutInterval = 2
        guard let (_, resp) = try? await URLSession.shared.data(for: req) else { return false }
        return (resp as? HTTPURLResponse)?.statusCode == 200
    }

    /// Bật máy chủ nếu chưa chạy và chờ nạp model xong (lần đầu ~10–30 giây).
    func ensureRunning() async throws {
        if await healthy() { return }
        let data = DataLocation.current()
        let bin = Self.binary(in: data)
        guard FileManager.default.fileExists(atPath: bin.path), let model = Self.model(in: data) else {
            throw TranslatorError.server("Chưa cài model dịch tích hợp. Bấm \"Cài đặt model…\" ở đầu cột cài đặt.")
        }
        if process?.isRunning != true {
            let p = Process()
            p.executableURL = bin
            p.currentDirectoryURL = bin.deletingLastPathComponent()
            p.arguments = ["-m", model.path, "--host", "127.0.0.1", "--port", "\(Self.port)",
                           "-ngl", "99", "-c", "4096", "--alias", "local"]
            let log = data.appendingPathComponent("runtime/llama-server.log")
            FileManager.default.createFile(atPath: log.path, contents: nil)
            let h = try? FileHandle(forWritingTo: log)
            p.standardOutput = h ?? FileHandle.nullDevice
            p.standardError = h ?? FileHandle.nullDevice
            try p.run()
            process = p
        }
        for _ in 0..<240 {
            if await healthy() { return }
            if process?.isRunning != true { break }
            try await Task.sleep(nanoseconds: 500_000_000)
        }
        stop()
        throw TranslatorError.server("Không bật được model dịch tích hợp (xem runtime/llama-server.log).")
    }

    func stop() {
        process?.terminate()
        process = nil
    }
}

// MARK: - Các mục cài đặt

enum SetupItem: String, CaseIterable, Identifiable {
    case piper, vieneu, llm
    var id: String { rawValue }

    var title: String {
        switch self {
        case .piper: return "Giọng Neural nhanh (Piper)"
        case .vieneu: return "Giọng Neural cao cấp (VieNeu)"
        case .llm: return "Model dịch offline (gemma 3 4B)"
        }
    }

    var detail: String {
        switch self {
        case .piper: return "6 giọng nam/nữ, đọc gần như tức thì."
        case .vieneu: return "25 giọng tự nhiên nhất, chất lượng 48 kHz."
        case .llm: return "Dịch không cần mạng và không cần LM Studio, ~1–1,5 giây/câu."
        }
    }

    /// Dung lượng ước tính khi cài từ đầu (gồm cả Python).
    var bytes: Int64 {
        switch self {
        case .piper: return 510_000_000
        case .vieneu: return 1_500_000_000
        case .llm: return 2_450_000_000
        }
    }

    func isInstalled(in d: URL) -> Bool {
        let fm = FileManager.default
        func has(_ p: String) -> Bool { fm.fileExists(atPath: d.appendingPathComponent(p).path) }
        switch self {
        case .piper:
            return has("tts/venv/bin/python") && has("tts/piper_server.py")
                && Downloads.piperVoices.allSatisfy { has("models/piper/\($0.file).onnx") && has("models/piper/\($0.file).onnx.json") }
        case .vieneu:
            return has("tts/vieneu-venv/bin/python") && has("tts/vieneu_server.py")
                && has("models/hf/hub/models--pnnbao-ump--VieNeu-TTS-v3-Turbo") && !Downloads.vieneuBroken(in: d)
        case .llm:
            return LlamaServer.isInstalled(in: d)
        }
    }
}

struct SetupError: LocalizedError {
    let message: String
    init(_ m: String) { message = m }
    var errorDescription: String? { message }
}

// MARK: - Bộ cài đặt

@MainActor
final class SetupManager: ObservableObject {
    enum State: Equatable {
        case notInstalled, installed
        case working(String, Double?)
        case failed(String)
    }

    @Published private(set) var root: URL
    @Published private(set) var states: [SetupItem: State] = [:]
    @Published var selected: Set<SetupItem> = []
    @Published private(set) var busy = false
    @Published private(set) var lastLine = ""

    /// Gọi sau khi cài xong / đổi thư mục (để app nạp lại giọng đọc).
    var onChanged: (() -> Void)?

    private var task: Task<Void, Never>?
    private var current: Process?
    private let fm = FileManager.default

    init() {
        root = DataLocation.current()
        refresh()
    }

    var allInstalled: Bool { SetupItem.allCases.allSatisfy { states[$0] == .installed } }
    var noneInstalled: Bool { SetupItem.allCases.allSatisfy { states[$0] != .installed } }
    var freeBytes: Int64 { DataLocation.freeBytes(at: root) }
    var neededBytes: Int64 {
        selected.filter { states[$0] != .installed }.reduce(0) { total, item in
            // Đã có sẵn file gemma (ví dụ từ LM Studio) thì chỉ cần tải bộ chạy ~17 MB.
            total + (item == .llm && LlamaServer.model(in: root) != nil ? 40_000_000 : item.bytes)
        }
    }

    func refresh() {
        for item in SetupItem.allCases {
            states[item] = item.isInstalled(in: root) ? .installed : .notInstalled
        }
        selected = Set(SetupItem.allCases.filter { states[$0] != .installed })
    }

    func chooseFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.prompt = "Chọn"
        panel.message = "Chọn nơi lưu model và giọng đọc (cần tối đa khoảng 5 GB)."
        panel.directoryURL = root.deletingLastPathComponent()
        guard panel.runModal() == .OK, let picked = panel.url else { return }
        // Thư mục trống hoặc đã là thư mục dữ liệu → dùng luôn; còn lại tạo thư mục con riêng cho gọn.
        let empty = ((try? fm.contentsOfDirectory(atPath: picked.path)) ?? []).filter { !$0.hasPrefix(".") }.isEmpty
        let target = (empty || DataLocation.looksLikeData(picked)) ? picked : picked.appendingPathComponent("TA-LiveSub Data")
        try? fm.createDirectory(at: target, withIntermediateDirectories: true)
        DataLocation.set(target)
        root = target
        refresh()
        onChanged?()
    }

    func install() {
        guard !busy else { return }
        let items = SetupItem.allCases.filter { selected.contains($0) && states[$0] != .installed }
        guard !items.isEmpty else { return }
        busy = true
        DataLocation.set(root)
        task = Task {
            for item in items {
                if Task.isCancelled { break }
                do {
                    try fm.createDirectory(at: root, withIntermediateDirectories: true)
                    switch item {
                    case .piper: try await installPiper()
                    case .vieneu: try await installVieneu()
                    case .llm: try await installLLM()
                    }
                    states[item] = item.isInstalled(in: root) ? .installed : .failed("Cài xong nhưng thiếu file, bấm cài lại.")
                } catch {
                    states[item] = Task.isCancelled ? .notInstalled : .failed(error.localizedDescription)
                }
            }
            busy = false
            current = nil
            onChanged?()
        }
    }

    func cancel() {
        task?.cancel()
        current?.terminate()
    }

    // MARK: Từng mục

    private func path(_ p: String) -> URL { root.appendingPathComponent(p) }
    private func exists(_ p: String) -> Bool { fm.fileExists(atPath: path(p).path) }

    private func installPiper() async throws {
        let item = SetupItem.piper
        try await ensurePython(item)
        try await makeVenv("venv", package: Downloads.piperPackage, item: item)
        try copyScript("piper_server")
        let voices = Downloads.piperVoices
        for (i, v) in voices.enumerated() {
            let label = "Tải giọng \(i + 1)/\(voices.count)"
            try await download(v.url + ".onnx.json", to: path("models/piper/\(v.file).onnx.json"), approx: 8_000, item: item, label: label)
            try await download(v.url + ".onnx", to: path("models/piper/\(v.file).onnx"), approx: v.bytes, item: item, label: label)
        }
    }

    private func installVieneu() async throws {
        let item = SetupItem.vieneu
        try await ensurePython(item)
        try await makeVenv("vieneu-venv", package: Downloads.vieneuPackage, extra: Downloads.vieneuPins, item: item)
        try copyScript("vieneu_server")
        // Tạo model một lần để thư viện tự tải về models/hf, rồi đọc thử một câu.
        let hf = path("models/hf")
        try fm.createDirectory(at: hf, withIntermediateDirectories: true)
        let code = """
        from vieneu import Vieneu
        tts = Vieneu(mode="v3turbo", precision="fp32")
        tts.infer("Xin chào.", voice=tts.get_preset_voice(None), show_progress=False)
        print("ok")
        """
        try await withFolderProgress(hf, approx: 600_000_000, item: item, label: "Tải model giọng VieNeu") {
            try await self.run(self.path("tts/vieneu-venv/bin/python").path, ["-c", code],
                               env: ["HF_HOME": hf.path, "HF_HUB_DISABLE_TELEMETRY": "1"])
        }
    }

    private func installLLM() async throws {
        let item = SetupItem.llm
        if !fm.fileExists(atPath: LlamaServer.binary(in: root).path) {
            let tgz = path("runtime/llama.tar.gz")
            try await download(Downloads.llama, to: tgz, approx: 17_000_000, item: item, label: "Tải bộ chạy llama.cpp")
            states[item] = .working("Giải nén bộ chạy…", nil)
            try await run("/usr/bin/tar", ["xzf", tgz.path, "-C", path("runtime").path])
            try? fm.removeItem(at: path("runtime/llama"))
            try fm.moveItem(at: path("runtime/llama-\(Downloads.llamaTag)"), to: path("runtime/llama"))
            try? fm.removeItem(at: tgz)
        }
        if LlamaServer.model(in: root) == nil {
            try await download(Downloads.gemma, to: path("models/llm/\(Downloads.gemmaFile)"),
                               approx: 2_363_511_904, item: item, label: "Tải model gemma 3 4B")
        }
    }

    private func ensurePython(_ item: SetupItem) async throws {
        if exists("runtime/python/bin/python3") { return }
        let tgz = path("runtime/python.tar.gz")
        try await download(Downloads.python, to: tgz, approx: 25_000_000, item: item, label: "Tải Python")
        states[item] = .working("Giải nén Python…", nil)
        try await run("/usr/bin/tar", ["xzf", tgz.path, "-C", path("runtime").path])
        try? fm.removeItem(at: tgz)
    }

    private func makeVenv(_ name: String, package: String, extra: [String] = [], item: SetupItem) async throws {
        let venv = path("tts/\(name)")
        if !fm.fileExists(atPath: venv.appendingPathComponent("bin/python").path) {
            states[item] = .working("Tạo môi trường Python…", nil)
            try fm.createDirectory(at: path("tts"), withIntermediateDirectories: true)
            try await run(path("runtime/python/bin/python3").path, ["-m", "venv", venv.path])
        }
        states[item] = .working("Cài thư viện \(package) (có thể mất vài phút)…", nil)
        try await run(venv.appendingPathComponent("bin/python").path,
                      ["-m", "pip", "install", "--disable-pip-version-check", "--no-input", package] + extra)
    }

    private func copyScript(_ name: String) throws {
        guard let src = Bundle.main.url(forResource: name, withExtension: "py", subdirectory: "tts") else {
            throw SetupError("Thiếu file \(name).py trong app, hãy tải lại bản cài.")
        }
        let dst = path("tts/\(name).py")
        if src.standardizedFileURL == dst.standardizedFileURL { return }
        try? fm.removeItem(at: dst)
        try fm.copyItem(at: src, to: dst)
    }

    // MARK: Công cụ

    /// Tải bằng curl (có sẵn trên mọi máy Mac), tải tiếp được nếu bị ngắt giữa chừng.
    private func download(_ url: String, to dest: URL, approx: Int64, item: SetupItem, label: String) async throws {
        if fm.fileExists(atPath: dest.path) { return }
        try fm.createDirectory(at: dest.deletingLastPathComponent(), withIntermediateDirectories: true)
        let part = dest.appendingPathExtension("part")
        let poll = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                let size = (try? FileManager.default.attributesOfItem(atPath: part.path)[.size] as? NSNumber)?.int64Value ?? 0
                self?.states[item] = .working("\(label): \(formatBytes(size)) / \(formatBytes(approx))",
                                              min(Double(size) / Double(max(approx, 1)), 0.99))
                try? await Task.sleep(nanoseconds: 500_000_000)
            }
        }
        defer { poll.cancel() }
        try await run("/usr/bin/curl", ["-L", "--fail", "-sS", "--retry", "3", "--retry-delay", "2",
                                        "--connect-timeout", "20", "-C", "-", "-o", part.path, url])
        try fm.moveItem(at: part, to: dest)
    }

    private func withFolderProgress(_ dir: URL, approx: Int64, item: SetupItem, label: String,
                                    _ work: () async throws -> Void) async throws {
        let start = Self.folderSize(dir)
        let poll = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                let size = max(Self.folderSize(dir) - start, 0)
                self?.states[item] = .working("\(label): \(formatBytes(size)) / ~\(formatBytes(approx))",
                                              min(Double(size) / Double(approx), 0.99))
                try? await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
        defer { poll.cancel() }
        try await work()
    }

    nonisolated static func folderSize(_ dir: URL) -> Int64 {
        guard let e = FileManager.default.enumerator(at: dir, includingPropertiesForKeys: [.fileSizeKey]) else { return 0 }
        var total: Int64 = 0
        for case let u as URL in e {
            total += Int64((try? u.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
        }
        return total
    }

    private func run(_ exe: String, _ args: [String], env extra: [String: String] = [:]) async throws {
        try Task.checkCancellation()
        let p = Process()
        p.executableURL = URL(fileURLWithPath: exe)
        p.arguments = args
        var env = ProcessInfo.processInfo.environment
        for (k, v) in extra { env[k] = v }
        env["PYTHONNOUSERSITE"] = "1"   // không lẫn thư viện Python có sẵn trên máy
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { h in
            let d = h.availableData
            guard !d.isEmpty, let s = String(data: d, encoding: .utf8) else { return }
            let line = s.split(whereSeparator: \.isNewline).last.map(String.init) ?? ""
            guard !line.trimmingCharacters(in: .whitespaces).isEmpty else { return }
            Task { @MainActor [weak self] in self?.lastLine = String(line.prefix(200)) }
        }
        current = p
        let status: Int32 = try await withCheckedThrowingContinuation { c in
            p.terminationHandler = { c.resume(returning: $0.terminationStatus) }
            do { try p.run() } catch {
                p.terminationHandler = nil
                c.resume(throwing: error)
            }
        }
        pipe.fileHandleForReading.readabilityHandler = nil
        current = nil
        try Task.checkCancellation()
        if status != 0 {
            let tool = URL(fileURLWithPath: exe).lastPathComponent
            let hint = tool == "curl" ? "Kiểm tra kết nối mạng rồi bấm cài lại (sẽ tải tiếp phần còn thiếu)." : lastLine
            throw SetupError("Lỗi khi chạy \(tool) (mã \(status)). \(hint)")
        }
    }
}
