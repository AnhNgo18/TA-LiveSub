#if canImport(LiveSubCore)
import LiveSubCore
#endif
import AppKit
import Combine
import SwiftUI

@main
struct LiveSubApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @StateObject private var controller = AppController()

    init() {
        // Kiểm tra kết nối máy ngoài không cần giao diện: LiveSub --remotecheck [IP]
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--remotecheck") {
            RemoteCheck.run(Array(args[(i + 1)...]))
        }
        if args.contains("--lmscan") {   // thử dò LM Studio trong mạng nhà
            let t = CFAbsoluteTimeGetCurrent()
            let found = LanLM.scan()
            print("Dò LM Studio xong sau \(Int((CFAbsoluteTimeGetCurrent() - t) * 1000)) ms")
            for f in found {
                let models = (try? LanLM.fetchModels(f.url)) ?? []
                print("  \(f.url) (máy này: \(f.isThisMac)): \(models.map { $0.id + ($0.loaded == true ? "*" : "") })")
            }
            exit(0)
        }
        if let i = args.firstIndex(of: "--enginecheck"), i + 1 < args.count {
            RemoteCheck.engineCheck(args[i + 1])
        }
    }

    var body: some Scene {
        WindowGroup("TA-LiveSub – Dịch realtime") {
            ContentView()
                .environmentObject(controller)
                .environmentObject(controller.settings)
                .environmentObject(controller.engine)
                .environmentObject(controller.capture)
                .environmentObject(controller.overlay)
                .environmentObject(controller.relay)
        }
        .defaultSize(width: 1180, height: 760)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ notification: Notification) {
        LlamaServer.shared.stop()
    }
}

/// Một máy chạy TA-LiveSub Server tìm thấy trong mạng nhà.
struct RemoteFound: Identifiable, Hashable {
    let ip: String
    let name: String
    var id: String { ip }
}

/// Nối cài đặt + chụp hình + bộ dịch lại với nhau.
@MainActor
final class AppController: ObservableObject {
    let settings = AppSettings()
    let engine = TranslatorEngine()
    let capture = CaptureManager()
    let overlay = OverlayController()
    let appleVoice = AppleSpeechBackend()
    @Published private(set) var piperVoice = NeuralBackend(kind: .piper)
    @Published private(set) var vieneuVoice = NeuralBackend(kind: .vieneu)
    let setup = SetupManager()
    @Published var showSetup = false
    @Published var showAbout = false
    private var currentEngine: SpeechEngineKind?
    /// Bộ lọc từ đang dùng: chỉ dựng lại khi bật/tắt hoặc danh sách từ tự thêm đổi.
    private var filterKey: String?
    private var lastROIMode: String?

    @Published var testResult = ""
    @Published var isTesting = false

    // MARK: Máy ngoài (TA-LiveSub Server)
    static let appVersion = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? ""
    let remoteSession = RemoteSession(app: "TA-LiveSub", version: AppController.appVersion)
    private(set) lazy var remoteSpeaker = RemoteSpeaker(session: remoteSession, local: engine.speaker)
    private(set) lazy var remoteOCR = RemoteOCR(session: remoteSession)
    @Published private(set) var remoteState: RemoteSession.State = .off
    @Published private(set) var remoteFound: [RemoteFound] = []
    @Published private(set) var remoteScanning = false
    @Published private(set) var remoteScanMessage = ""
    private var remoteHostApplied: String?

    private var settingsSink: AnyCancellable?
    /// Gửi phụ đề qua mạng LAN sang máy Windows chơi game.
    let relay = SubtitleRelay()
    private var relaySinks: Set<AnyCancellable> = []

    init() {
        capture.onVideoFrame = { [weak engine] pb in engine?.handleVideoFrame(pb) }
        capture.onAudio = { [weak engine] sb in engine?.handleAudio(sb) }
        // Vùng quét tự động vừa dời tới chỗ mới → lưu lại, khung vàng trong khung xem trước tự cập nhật theo.
        engine.onAutoROI = { [weak self] r in
            guard let self, self.settings.roiIsAuto else { return }
            self.settings.roiAuto = r
        }
        remoteSession.onState = { [weak self] st in
            DispatchQueue.main.async { self?.remoteStateChanged(st) }
        }
        applySpeech()
        settingsSink = settings.objectWillChange.sink { [weak self] _ in
            DispatchQueue.main.async { self?.applySpeech(); self?.applyRelay() }
        }
        setup.onChanged = { [weak self] in self?.reloadVoices() }
        // Phụ đề đang chạy dần → gửi sang máy khác (relay tự gộp, tối đa ~12 lần/giây).
        engine.$currentTranslation
            .combineLatest(engine.$currentOriginal)
            .dropFirst()
            .sink { [weak self] tr, orig in
                guard let self, self.settings.relayEnabled, !tr.isEmpty else { return }
                self.relay.sendSubtitle(original: orig, translation: tr, final: false)
            }
            .store(in: &relaySinks)
        // Câu dịch xong.
        engine.$history
            .compactMap(\.last)
            .removeDuplicates { $0.id == $1.id }
            .sink { [weak self] line in
                guard let self, self.settings.relayEnabled else { return }
                self.relay.sendSubtitle(original: line.original, translation: line.translated, final: true)
            }
            .store(in: &relaySinks)
        applyRelay()
        // Lần đầu mở trên máy chưa có model nào: tự mở trang Cài đặt model.
        if setup.noneInstalled && !UserDefaults.standard.bool(forKey: "setupPrompted") {
            UserDefaults.standard.set(true, forKey: "setupPrompted")
            showSetup = true
        }
    }

    private func remoteStateChanged(_ st: RemoteSession.State) {
        remoteState = st
        objectWillChange.send()   // thông tin server (bộ dịch, giọng, phản hồi) có thể vừa đổi
        if st == .connected {
            applySpeech()          // danh sách giọng của server vừa về
            if remoteOCR.enabled { remoteOCR.warm() }
        }
    }

    /// Dòng trạng thái máy ngoài: (chữ, tốt/xấu/đang chờ).
    var remoteStatus: (text: String, tone: Int) {
        let host = settings.remoteHost.trimmingCharacters(in: .whitespaces)
        if host.isEmpty { return ("Nhập địa chỉ máy chạy TA-LiveSub Server, hoặc bấm Tìm máy.", 0) }
        switch remoteState {
        case .connected:
            let s = remoteSession
            let ping = s.pingMs.map { String(format: " · phản hồi %.0f ms", $0) } ?? ""
            var t = "● Đã kết nối \(s.serverHostName.isEmpty ? host : s.serverHostName) (\(host)) · TA-LiveSub Server \(s.serverVersion)\(ping)"
            if !s.translatorName.isEmpty { t += "\nDịch: \(s.translatorName)" }
            return (t, 1)
        case .connecting: return ("Đang kết nối \(host)…", 0)
        case .disconnected:
            let err = remoteSession.lastError
            return ("● Không kết nối được máy ngoài\(err.isEmpty ? "" : ": " + err). Đang thử nối lại…", -1)
        case .off: return ("Đang kết nối \(host)…", 0)
        }
    }

    /// Nút "Tìm máy": dò TA-LiveSub Server trong mạng nhà (vài giây).
    func scanRemote() {
        guard !remoteScanning else { return }
        remoteScanning = true
        remoteScanMessage = ""
        Task.detached {
            let found = RemoteDiscovery.scan()
            await MainActor.run { self.remoteScanDone(found) }
        }
    }

    private func remoteScanDone(_ found: [(ip: String, info: [String: Any])]) {
        remoteScanning = false
        remoteFound = found.map { RemoteFound(ip: $0.ip, name: $0.ip == "127.0.0.1" ? "Máy này" : ($0.info["host"] as? String ?? $0.ip)) }
        if found.isEmpty {
            remoteScanMessage = "Không thấy máy nào chạy TA-LiveSub Server. Kiểm tra máy đó đã mở server và cùng mạng nhà, "
                + "hoặc gõ thẳng IP máy đó vào ô Địa chỉ."
        } else if !remoteFound.contains(where: { $0.ip == settings.remoteHost }) {
            // Ưu tiên máy khác trong mạng (máy này chạy server thì xếp sau)
            settings.remoteHost = (remoteFound.first { $0.ip != "127.0.0.1" } ?? remoteFound[0]).ip
        }
    }

    // MARK: LM Studio trong mạng nhà
    @Published private(set) var lmFound: [LanLM.Found] = []
    @Published private(set) var lmModels: [LanLM.Model] = []
    @Published private(set) var lmScanning = false
    @Published private(set) var lmMessage = ""

    /// Nút "Tìm máy" của LM Studio: dò cổng 1234 trong mạng nhà, tự chọn máy đầu tiên nếu đang để mặc định.
    func scanLM() {
        guard !lmScanning else { return }
        lmScanning = true
        lmMessage = "Đang dò LM Studio trong mạng nhà (vài giây)…"
        Task.detached {
            let found = LanLM.scan()
            await MainActor.run {
                self.lmScanning = false
                self.lmFound = found
                if found.isEmpty {
                    self.lmMessage = "Không thấy máy nào có LM Studio. " + LanLM.setupHint
                    return
                }
                self.lmMessage = ""
                let cur = LanLM.normalize(self.settings.localBaseURL) ?? ""
                if let f = found.first(where: { $0.url == cur }) {
                    self.pickLM(f.url)
                } else if cur == LanLM.defaultURL || cur.isEmpty || !found.contains(where: { $0.url == cur }) {
                    self.pickLM(found[0].url)
                }
            }
        }
    }

    /// Chọn máy LM Studio: lưu địa chỉ, tải danh sách model, tự chọn model đang nạp nếu model cũ không có ở máy đó.
    func pickLM(_ url: String) {
        guard let url = LanLM.normalize(url) else { return }
        if settings.localBaseURL != url { settings.localBaseURL = url }
        lmMessage = "Đang hỏi danh sách model…"
        Task.detached {
            do {
                let models = try LanLM.fetchModels(url)
                await MainActor.run {
                    self.lmModels = models
                    let host = LanLM.hostOf(url)
                    let whereText = LanLM.isThisMac(host) ? "máy này" : "máy \(host)"
                    self.lmMessage = models.isEmpty ? "LM Studio ở \(whereText) chưa có model nào." : "LM Studio ở \(whereText): \(models.count) model."
                    if !models.contains(where: { $0.id == self.settings.localModel }),
                       let m = models.first(where: { $0.loaded == true }) ?? models.first {
                        self.settings.localModel = m.id
                    }
                }
            } catch {
                await MainActor.run {
                    self.lmModels = []
                    self.lmMessage = LanLM.explain(error, url: url)
                }
            }
        }
    }

    /// Bộ dịch của máy này, dùng tạm khi mất kết nối máy ngoài.
    func makeLocalTranslatorPrepared() async throws -> Translator {
        let t = try settings.makeTranslator()
        try await prepareBuiltin()
        return t
    }

    /// Bật/tắt gửi phụ đề qua LAN và gửi kiểu chữ + vị trí khung vàng hiện tại.
    func applyRelay() {
        if settings.relayEnabled {
            if !relay.isRunning { relay.start() }
            relay.sendStyle(fontSize: settings.overlayFontSize, opacity: settings.overlayOpacity,
                            showOriginal: settings.showOriginal, roi: settings.activeROI)
        } else if relay.isRunning {
            relay.stop()
        }
    }

    /// Nút "Gửi thử": để căn vị trí khung phụ đề trên máy Windows mà không cần chạy game.
    func sendTestSubtitle() {
        relay.sendSubtitle(original: "Price: Soap, get the missiles. Gaz, with me.",
                           translation: "Price: Soap, lấy tên lửa đi. Gaz, đi cùng tôi.", final: true)
    }

    /// Nạp lại giọng neural sau khi cài thêm hoặc đổi thư mục dữ liệu.
    func reloadVoices() {
        engine.speaker.stop()
        let data = DataLocation.current()
        piperVoice = NeuralBackend(kind: .piper, data: data)
        vieneuVoice = NeuralBackend(kind: .vieneu, data: data)
        LlamaServer.shared.stop()
        currentEngine = nil
        applySpeech()
    }

    var builtinModelInstalled: Bool { LlamaServer.isInstalled(in: setup.root) }

    /// Bật model dịch tích hợp nếu đang chọn nó.
    private func prepareBuiltin() async throws {
        guard settings.backend == .local, settings.localProvider == .builtin else { return }
        engine.setStatus("Đang nạp model dịch tích hợp (lần đầu có thể mất ~30–40 giây)…")
        try await LlamaServer.shared.ensureRunning()
    }

    /// Đồng bộ cài đặt giọng đọc vào bộ dịch (áp dụng ngay, kể cả khi đang chạy).
    func applySpeech() {
        let sp = engine.speaker
        engine.speakTranslations = settings.speakEnabled
        engine.splitSpeakerNames = settings.splitSpeakerNames
        engine.readSpeakerNames = settings.readSpeakerNames
        engine.characterNames = settings.characterNameList
        let key = settings.liveFilter ? "on|" + settings.liveFilterWords : "off"
        if key != filterKey {
            engine.wordFilter = settings.liveFilter ? WordFilter(custom: settings.liveFilterWords) : nil
            filterKey = key
        }
        if settings.roiMode != lastROIMode {
            engine.setAutoROI(settings.roiIsAuto)
            engine.updateROI(settings.activeROI)
            lastROIMode = settings.roiMode
        }
        sp.baseSpeed = Float(settings.speakSpeed)
        sp.volume = Float(settings.speakVolume)
        sp.policy = settings.speakBacklog
        appleVoice.voiceIdentifier = settings.speakVoiceID.isEmpty ? nil : settings.speakVoiceID
        piperVoice.voice = piperVoice.voices.first { $0.id == settings.piperVoiceID } ?? piperVoice.voices.first
        vieneuVoice.voice = vieneuVoice.voices.first { $0.id == settings.vieneuVoiceID } ?? vieneuVoice.voices.first
        // Bộ giọng chưa cài thì tự dùng giọng Apple.
        var kind = settings.speakEngine
        if kind == .piper && !piperVoice.isAvailable { kind = .apple }
        if kind == .vieneu && !vieneuVoice.isAvailable { kind = .apple }
        if kind != currentEngine {
            sp.stop()
            switch kind {
            case .apple: sp.backend = appleVoice
            case .piper: sp.backend = piperVoice
            case .vieneu: sp.backend = vieneuVoice
            }
            if settings.speakEnabled {
                if kind == .piper { piperVoice.warmUp() }
                if kind == .vieneu { vieneuVoice.warmUp() }
            }
            currentEngine = kind
        }
        if !settings.speakEnabled { sp.stop() }
        applyRemote()
    }

    /// Đồng bộ chế độ máy ngoài: địa chỉ, giọng của server, lọc từ, quét chữ.
    private func applyRemote() {
        let host = settings.useRemote ? settings.remoteHost.trimmingCharacters(in: .whitespaces) : ""
        if host != remoteHostApplied {
            remoteHostApplied = host
            remoteSession.use(host)
            if host.isEmpty { remoteState = .off }
        }
        let rs = remoteSpeaker
        engine.remote = settings.useRemote ? rs : nil
        rs.policy = settings.speakBacklog
        rs.baseSpeed = Float(settings.speakSpeed)
        rs.volume = Float(settings.speakVolume)
        rs.engine = settings.speakEngine.rawValue
        let ids = remoteSession.voices(rs.engine).map(\.id)
        let want = settings.speakEngine == .piper ? settings.piperVoiceID : settings.vieneuVoiceID
        rs.voice = ids.contains(want) ? want : ids.first
        rs.filterCustom = settings.liveFilter ? settings.liveFilterWords : nil
        remoteOCR.enabled = settings.useRemote && settings.ocrWhere == "remote"
        engine.remoteOCR = settings.useRemote ? remoteOCR : nil
        if remoteOCR.enabled { remoteOCR.warm() }
        if !settings.speakEnabled { rs.stop() }
    }

    func previewVoice() {
        applySpeech()
        let text = "Xin chào! Đây là giọng đọc bản dịch của LiveSub."
        if settings.useRemote { remoteSpeaker.speak(text) } else { engine.speaker.speak(text) }
    }

    @MainActor
    func start() async {
        // "Đọc sub" không dịch: khỏi bật model dịch (nhanh hơn, đỡ tốn RAM).
        let readOnly = settings.mode == .ocr && settings.subtitleAction == .read
        let translator: Translator?
        var remoteProblem: String?
        engine.fallbackTranslator = nil
        do {
            if settings.useRemote {
                // Máy ngoài: server dịch + đọc. Mất kết nối thì tạm dịch trên máy này (nếu dùng được).
                translator = nil
                applySpeech()
                if !readOnly {
                    engine.fallbackTranslator = { [weak self] in
                        guard let self else { throw TranslatorError.server("App đã đóng") }
                        return try await self.makeLocalTranslatorPrepared()
                    }
                }
                engine.setStatus("Đang kết nối máy ngoài…")
                let session = remoteSession
                remoteProblem = await Task.detached { () -> String? in
                    do { try session.connectNow(timeout: 4); return nil } catch { return error.localizedDescription }
                }.value
            } else if readOnly {
                translator = nil
            } else {
                translator = try settings.makeTranslator()
                try await prepareBuiltin()
            }
        } catch {
            engine.setStatus("Lỗi: \(error.localizedDescription)")
            return
        }
        if settings.mode == .audio {
            guard await SpeechTranscriber.requestAuthorization() else {
                engine.setStatus("Chưa cấp quyền Nhận dạng giọng nói (Cài đặt hệ thống > Quyền riêng tư)")
                return
            }
        }
        engine.start(mode: settings.mode, language: settings.language, translator: translator,
                     ocrInterval: settings.ocrInterval, stableFrames: settings.stableFrames,
                     roi: settings.activeROI, contextLines: settings.contextLines, action: settings.subtitleAction,
                     autoROI: settings.roiIsAuto)
        if let remoteProblem {
            engine.setStatus("Không kết nối được máy ngoài (\(remoteProblem)). App tự thử nối lại; "
                             + "trong lúc chờ sẽ dịch trên máy này nếu đã cài model.")
        }
        do {
            try await capture.start(sourceID: settings.videoSourceID, audioID: settings.audioSourceID,
                                    captureAudio: settings.mode == .audio)
        } catch {
            engine.stop()
            let ns = error as NSError
            engine.setStatus("Lỗi: \(error.localizedDescription) [\(ns.domain) \(ns.code)]")
            NSLog("LiveSub capture error: %@", String(describing: error))
        }
    }

    @MainActor
    func stop() async {
        engine.stop()
        await capture.stop()
    }

    @MainActor
    func testConnection() async {
        isTesting = true
        defer { isTesting = false }
        do {
            let t = try settings.makeTranslator()
            testResult = "Đang thử…"
            try await prepareBuiltin()
            testResult = await TranslatorEngine.test(t, language: settings.language)
        } catch {
            testResult = "Lỗi: \(error.localizedDescription)"
        }
    }
}
