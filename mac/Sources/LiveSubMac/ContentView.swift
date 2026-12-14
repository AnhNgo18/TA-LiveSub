#if canImport(LiveSubCore)
import LiveSubCore
#endif
import SwiftUI

struct ContentView: View {
    @EnvironmentObject var controller: AppController
    @EnvironmentObject var capture: CaptureManager
    @EnvironmentObject var settings: AppSettings

    var body: some View {
        HSplitView {
            SettingsPanel()
                .frame(minWidth: 330, idealWidth: 360, maxWidth: 440)
            MainPanel()
                .frame(minWidth: 560)
        }
        .frame(minWidth: 960, minHeight: 640)
        .sheet(isPresented: $controller.showSetup) {
            SetupView(setup: controller.setup)
        }
        .sheet(isPresented: $controller.showAbout) { AboutView() }
        .onAppear {
            capture.refreshSources()
            if settings.videoSourceID.isEmpty
                || (!settings.videoSourceID.hasPrefix("window:") && !capture.videoSources.contains(where: { $0.id == settings.videoSourceID })) {
                settings.videoSourceID = capture.videoSources.first?.id ?? ""
            }
        }
        .onChange(of: capture.videoSources) { _, sources in
            // ID cửa sổ đổi sau mỗi lần mở lại app/game: tìm lại theo tên cửa sổ.
            let id = settings.videoSourceID
            guard id.hasPrefix("window:"), !sources.contains(where: { $0.id == id }),
                  sources.contains(where: { $0.kind == .window }),
                  let name = UserDefaults.standard.string(forKey: "lastSourceName"),
                  let match = sources.first(where: { $0.name == name }) else { return }
            settings.videoSourceID = match.id
        }
    }
}

// MARK: - Cột cài đặt

struct SettingsPanel: View {
    @EnvironmentObject var controller: AppController
    @EnvironmentObject var settings: AppSettings
    @EnvironmentObject var engine: TranslatorEngine
    @EnvironmentObject var capture: CaptureManager
    @EnvironmentObject var overlay: OverlayController
    @EnvironmentObject var relay: SubtitleRelay

    var body: some View {
        VStack(spacing: 0) {
            Form {
                RemoteSection()

                Section {
                    LabeledContent("Model & giọng đọc") {
                        Button("Cài đặt model…") { controller.showSetup = true }
                    }
                    LabeledContent("Giấy phép & ghi công") {
                        Button("Xem…") { controller.showAbout = true }
                    }
                    Text(controller.setup.root.path)
                        .font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                }

                Section("Nguồn") {
                    HStack {
                        Picker("Hình", selection: $settings.videoSourceID) {
                            Section("Thiết bị (capture card, camera, iPhone)") {
                                ForEach(capture.videoSources.filter { $0.kind == .camera }) { Text($0.name).tag($0.id) }
                            }
                            Section("Toàn màn hình") {
                                ForEach(capture.videoSources.filter { $0.kind == .display }) { Text($0.name).tag($0.id) }
                            }
                            Section("Cửa sổ") {
                                ForEach(capture.videoSources.filter { $0.kind == .window }) { Text($0.name).tag($0.id) }
                            }
                            // Giữ lựa chọn cửa sổ cũ khi danh sách chưa quét xong.
                            if !settings.videoSourceID.isEmpty && !capture.videoSources.contains(where: { $0.id == settings.videoSourceID }) {
                                Text(UserDefaults.standard.string(forKey: "lastSourceName") ?? "(nguồn cũ)").tag(settings.videoSourceID)
                            }
                        }
                        .onChange(of: settings.videoSourceID) { _, id in
                            if let src = capture.videoSources.first(where: { $0.id == id }) {
                                UserDefaults.standard.set(src.name, forKey: "lastSourceName")
                            }
                        }
                        Button { capture.refreshSources() } label: { Image(systemName: "arrow.clockwise") }
                            .help("Quét lại thiết bị (capture card, iPhone…)")
                    }
                    if capture.windowsNeedPermission {
                        Text("Muốn chọn từng cửa sổ (như OBS): cấp quyền Ghi màn hình cho LiveSub, mở lại app rồi bấm ↻.")
                            .font(.caption).foregroundStyle(.orange)
                    }
                    if settings.mode == .audio {
                        Picker("Âm thanh", selection: $settings.audioSourceID) {
                            ForEach(capture.audioSources) { Text($0.name).tag($0.id) }
                        }
                    } else {
                        Picker("Vùng quét", selection: $settings.roiMode) {
                            Text("Tự động").tag("auto")
                            Text("Thủ công").tag("manual")
                        }
                        .pickerStyle(.segmented)
                        Text(settings.roiIsAuto
                             ? "Vùng vàng tự dời tới chỗ game hiện phụ đề (dò vài giây sau khi có câu thoại đầu tiên). Tự kéo vùng vàng là chuyển sang Thủ công."
                             : "Tự kéo vùng vàng trong khung xem trước cho trùng chỗ phụ đề của game.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }

                Section("Chế độ dịch") {
                    Picker("Chế độ", selection: $settings.mode) {
                        ForEach(TranslateMode.allCases) { Text($0.title).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .disabled(engine.isRunning)
                    if settings.mode == .ocr {
                        Picker("Phụ đề", selection: $settings.subtitleAction) {
                            ForEach(SubtitleAction.allCases) { Text($0.title).tag($0) }
                        }
                        .pickerStyle(.segmented)
                        .disabled(engine.isRunning)
                        Text(settings.subtitleAction.detail).font(.caption).foregroundStyle(.secondary)
                    }
                    if settings.mode == .audio || settings.subtitleAction != .read {
                        Picker("Ngôn ngữ gốc", selection: $settings.language) {
                            ForEach(SourceLanguage.allCases) { Text($0.displayName).tag($0) }
                        }
                        .disabled(engine.isRunning)
                    }
                    if settings.mode == .ocr {
                        LabeledContent("Quét mỗi") {
                            HStack {
                                Slider(value: $settings.ocrInterval, in: 0.1...1.5, step: 0.1)
                                    .onChange(of: settings.ocrInterval) { _, v in engine.updateInterval(v) }
                                Text(String(format: "%.1fs", settings.ocrInterval)).monospacedDigit().frame(width: 36)
                            }
                        }
                        Stepper("Chữ đứng yên \(settings.stableFrames) lần mới dịch", value: $settings.stableFrames, in: 1...5)
                            .disabled(engine.isRunning)
                        Text("Game hiện cả câu một lúc (như GTA): để 1 lần cho nhạy nhất. Game hiện chữ kiểu gõ từng từ mà bị đọc từng mẩu: tăng lên 2–3 lần.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }

                Section("Livestream an toàn") {
                    Toggle("Lọc từ vi phạm", isOn: $settings.liveFilter)
                    if settings.liveFilter {
                        TextField("Chặn thêm", text: $settings.liveFilterWords, prompt: Text("Từ tự thêm, cách nhau dấu phẩy"))
                    }
                    Text("Khi bật: model dịch thay từ tục bằng từ nhẹ hơn nhưng giữ giọng điệu nhân vật. Từ chửi thề, lăng mạ, chê ngoại hình, miệt thị (chủng tộc, tôn giáo, giới tính, LGBT, khuyết tật), tình dục, đe doạ / cổ vũ tự tử còn lọt sẽ bị che *** trên màn hình và không được đọc. Bạo lực trong cốt truyện game vẫn giữ nguyên. Bộ lọc giảm rủi ro chứ không bảo đảm 100%.")
                        .font(.caption).foregroundStyle(.secondary)
                }

                Section("Bộ dịch") {
                    if settings.useRemote {
                        LabeledContent("Dịch trên máy ngoài") {
                            Text(controller.remoteSession.translatorName.isEmpty ? "—" : controller.remoteSession.translatorName)
                                .foregroundStyle(.secondary)
                        }
                        Text("Bộ dịch chọn trong cửa sổ TA-LiveSub Server trên máy ngoài. Mất kết nối thì app tạm dịch bằng bộ dịch đã chọn ở chế độ Máy này (nếu dùng được).")
                            .font(.caption).foregroundStyle(.secondary)
                    } else {
                    Picker("Chạy bằng", selection: $settings.backend) {
                        ForEach(BackendKind.allCases) { Text($0.title).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .disabled(engine.isRunning)

                    if settings.backend == .local {
                        Picker("Phần mềm", selection: $settings.localProvider) {
                            ForEach(LocalProvider.allCases) { Text($0.title).tag($0) }
                        }
                        if settings.localProvider == .builtin {
                            if controller.builtinModelInstalled {
                                Text("gemma 3 4B chạy ngay trong app, không cần LM Studio. Bấm Bắt đầu là app tự bật model.")
                                    .font(.caption).foregroundStyle(.secondary)
                            } else {
                                HStack {
                                    Text("Chưa cài model dịch tích hợp.").font(.caption).foregroundStyle(.orange)
                                    Button("Cài đặt…") { controller.showSetup = true }.controlSize(.small)
                                }
                            }
                        } else if settings.localProvider == .lmstudio {
                            LMStudioRows()
                        } else {
                            TextField("Địa chỉ", text: $settings.localBaseURL)
                            ModelField(model: $settings.localModel, suggestions: settings.localProvider.suggestedModels)
                            Text("Có thể trỏ sang PC Windows (card 3050) trong mạng LAN, ví dụ http://192.168.1.10:11434/v1")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    } else {
                        Picker("Nhà cung cấp", selection: $settings.apiProvider) {
                            ForEach(APIProvider.allCases) { Text($0.title).tag($0) }
                        }
                        SecureField("API key", text: $settings.apiKey)
                        ModelField(model: $settings.apiModel, suggestions: settings.apiProvider.suggestedModels)
                        if settings.apiProvider == .custom || !settings.apiBaseURL.isEmpty {
                            TextField("Base URL", text: $settings.apiBaseURL)
                        }
                    }
                    }
                    Toggle("Tách tên người nói", isOn: $settings.splitSpeakerNames)
                    Text(settings.splitSpeakerNames
                         ? "Phụ đề dạng \"Tên: lời thoại\": tên giữ nguyên, chỉ dịch lời thoại, app tự nhớ tên. Tắt nếu game có dòng kiểu \"Press E: Open\" bị nhận nhầm là tên."
                         : "Đang tắt: dịch nguyên cả dòng phụ đề (kể cả phần trước dấu hai chấm).")
                        .font(.caption).foregroundStyle(.secondary)
                    TextField("Tên giữ nguyên", text: $settings.characterNames, prompt: Text("Price, Soap, Gaz…"))
                    Text("Tên nhân vật không được dịch (cách nhau bằng dấu phẩy). Dùng cho game không ghi tên người nói, hoặc tên hay bị dịch nhầm như Price → Giá.")
                        .font(.caption).foregroundStyle(.secondary)
                    if !settings.useRemote {
                        HStack {
                            Button("Thử kết nối") { Task { await controller.testConnection() } }
                                .disabled(controller.isTesting)
                            if controller.isTesting { ProgressView().controlSize(.small) }
                        }
                        if !controller.testResult.isEmpty {
                            Text(controller.testResult).font(.caption).textSelection(.enabled)
                                .foregroundStyle(controller.testResult.hasPrefix("OK") ? .green : .red)
                        }
                    }
                }

                Section("Đọc bản dịch (giọng nói)") {
                    Toggle("Đọc to bản dịch", isOn: $settings.speakEnabled)
                    if settings.speakEnabled {
                        if settings.splitSpeakerNames {
                            Toggle("Đọc cả tên người nói", isOn: $settings.readSpeakerNames)
                                .help("Tắt: phụ đề \"Valeria: …\" chỉ đọc lời thoại. Tên nhân vật được gọi trong câu vẫn đọc bình thường.")
                        }
                        Picker("Bộ giọng", selection: $settings.speakEngine) {
                            ForEach(SpeechEngineKind.allCases) { Text($0.title).tag($0) }
                        }
                        .pickerStyle(.segmented)
                        if settings.speakEngine == .apple {
                            Picker("Giọng", selection: $settings.speakVoiceID) {
                                Text("Mặc định (tiếng Việt)").tag("")
                                ForEach(Speaker.vietnameseVoices(), id: \.identifier) { v in
                                    Text(v.name).tag(v.identifier)
                                }
                            }
                        } else if settings.useRemote {
                            RemoteVoicePicker()
                        } else {
                            let backend = settings.speakEngine == .piper ? controller.piperVoice : controller.vieneuVoice
                            if backend.isAvailable {
                                Picker("Giọng", selection: settings.speakEngine == .piper ? $settings.piperVoiceID : $settings.vieneuVoiceID) {
                                    Section("Giọng nam") {
                                        ForEach(backend.voices.filter(\.isMale)) { v in Text("\(v.name) — \(v.detail)").tag(v.id) }
                                    }
                                    Section("Giọng nữ") {
                                        ForEach(backend.voices.filter { !$0.isMale }) { v in Text("\(v.name) — \(v.detail)").tag(v.id) }
                                    }
                                }
                                Text(settings.speakEngine == .piper
                                     ? "Piper: rất nhanh (~0.2 giây/câu), chạy offline."
                                     : "VieNeu-TTS v3 Turbo: tự nhiên nhất, 48 kHz, bắt đầu đọc sau ~0.3–0.5 giây. Lần đầu bật cần ~5 giây để nạp model.")
                                    .font(.caption).foregroundStyle(.secondary)
                            } else {
                                HStack {
                                    Text("Chưa cài bộ giọng này, app đang dùng tạm giọng Apple.")
                                        .font(.caption).foregroundStyle(.orange)
                                    Button("Cài đặt…") { controller.showSetup = true }.controlSize(.small)
                                }
                            }
                        }
                        LabeledContent("Tốc độ") {
                            HStack {
                                Slider(value: $settings.speakSpeed, in: 0.8...1.5, step: 0.05)
                                Text(String(format: "x%.2f", settings.speakSpeed)).monospacedDigit().frame(width: 44)
                            }
                        }
                        LabeledContent("Âm lượng") {
                            Slider(value: $settings.speakVolume, in: 0...1)
                        }
                        Picker("Thoại dồn dập", selection: $settings.speakBacklog) {
                            ForEach(BacklogPolicy.allCases) { Text($0.title).tag($0) }
                        }
                        Button("Nghe thử") { controller.previewVoice() }
                        if settings.mode == .audio {
                            Text("Ở chế độ Âm thanh, app tạm không nghe trong lúc đang đọc, để không tự dịch lại giọng đọc của chính nó.")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }

                Section("Phụ đề trên máy Windows (mạng LAN)") {
                    Toggle("Gửi phụ đề sang máy khác", isOn: $settings.relayEnabled)
                    if settings.relayEnabled {
                        LabeledContent("Mã ghép nối") {
                            Text(relay.code).font(.title3.monospacedDigit().weight(.semibold)).textSelection(.enabled)
                        }
                        LabeledContent("Địa chỉ máy Mac") {
                            Text(SubtitleRelay.localAddresses().joined(separator: ", ")).textSelection(.enabled)
                        }
                        if relay.clients.isEmpty {
                            Text("Đang chờ máy Windows… Mở app TA-LiveSub Overlay trên máy chơi game, chọn máy Mac này và nhập mã ghép nối.")
                                .font(.caption).foregroundStyle(.secondary)
                        } else {
                            Label("Đã kết nối: \(relay.clients.joined(separator: ", "))", systemImage: "checkmark.circle.fill")
                                .foregroundStyle(.green)
                        }
                        if !relay.lastError.isEmpty {
                            Text(relay.lastError).font(.caption).foregroundStyle(.red)
                        }
                        Button("Gửi phụ đề thử") { controller.sendTestSubtitle() }
                            .disabled(relay.clients.isEmpty)
                        Text("Phụ đề trên máy Windows tự đặt đè đúng chỗ khung vàng; cỡ chữ, độ mờ nền và câu gốc lấy theo mục Khung phụ đề nổi bên dưới.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }

                Section("Khung phụ đề nổi") {
                    Toggle("Hiện câu gốc", isOn: $settings.showOriginal)
                    LabeledContent("Cỡ chữ") {
                        Slider(value: $settings.overlayFontSize, in: 16...60, step: 1)
                    }
                    LabeledContent("Độ mờ nền") {
                        Slider(value: $settings.overlayOpacity, in: 0...1)
                    }
                }
            }
            .formStyle(.grouped)

            Divider()
            HStack(spacing: 10) {
                Button {
                    Task { engine.isRunning ? await controller.stop() : await controller.start() }
                } label: {
                    Label(engine.isRunning ? "Dừng" : "Bắt đầu", systemImage: engine.isRunning ? "stop.fill" : "play.fill")
                        .frame(maxWidth: .infinity)
                }
                .controlSize(.large)
                .buttonStyle(.borderedProminent)
                .tint(engine.isRunning ? .red : .accentColor)
                .keyboardShortcut(.return, modifiers: .command)

                Button {
                    overlay.toggle(engine: engine, settings: settings)
                } label: {
                    Label(overlay.isVisible ? "Ẩn phụ đề" : "Phụ đề nổi", systemImage: "captions.bubble")
                }
                .controlSize(.large)
            }
            .padding(12)
        }
    }
}

struct ModelField: View {
    @Binding var model: String
    let suggestions: [String]

    var body: some View {
        HStack {
            TextField("Model", text: $model)
            if !suggestions.isEmpty {
                Menu {
                    ForEach(suggestions, id: \.self) { s in Button(s) { model = s } }
                } label: { Text("Gợi ý") }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
            }
        }
    }
}

// MARK: - Cột chính

struct MainPanel: View {
    @EnvironmentObject var engine: TranslatorEngine
    @EnvironmentObject var settings: AppSettings

    var body: some View {
        VStack(spacing: 10) {
            PreviewRegionView()
            StatusBar()
            CurrentSubtitle()
            HistoryList()
        }
        .padding(12)
    }
}

/// Ghi log kiểm tra khi chạy với biến môi trường LIVESUB_DEBUG=/đường/dẫn.log
func debugLog(_ msg: String) {
    guard let path = ProcessInfo.processInfo.environment["LIVESUB_DEBUG"] else { return }
    let line = "\(Date().timeIntervalSince1970) \(msg)\n"
    if let h = FileHandle(forWritingAtPath: path) { h.seekToEndOfFile(); h.write(Data(line.utf8)); h.closeFile() }
    else { try? line.write(toFile: path, atomically: true, encoding: .utf8) }
}

/// Theo dõi phím Space khi chuột đang ở trên khung xem trước,
/// và đọc vị trí con trỏ trực tiếp (không phụ thuộc sự kiện hover).
final class SpaceKeyMonitor: ObservableObject {
    @Published var isDown = false
    /// Vị trí con trỏ trong khung xem trước (toạ độ SwiftUI), cập nhật 60 lần/giây khi giữ Space.
    @Published var pointer: CGPoint?
    /// Khung xem trước trong toạ độ cửa sổ (gốc trên trái).
    var previewFrame: CGRect = .zero
    weak var window: NSWindow?
    private var monitor: Any?
    private var timer: Timer?

    init() {
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.keyDown, .keyUp]) { [weak self] event in
            guard let self, event.keyCode == 49 else { return event }   // 49 = Space
            if event.window != nil { self.window = event.window }
            let inside = self.pointerInPreview() != nil
            // Chuột trên khung xem trước → Space dùng để di chuyển khung vàng; chỗ khác → Space bình thường.
            guard inside || self.isDown else { return event }
            let down = event.type == .keyDown
            if self.isDown != down {
                self.isDown = down
                down ? self.startFollowing() : self.stopFollowing()
            }
            return nil
        }
    }

    deinit {
        if let monitor { NSEvent.removeMonitor(monitor) }
        timer?.invalidate()
    }

    func pointerInPreview() -> CGPoint? {
        guard let win = window ?? NSApp.keyWindow, let content = win.contentView else { return nil }
        let inWindow = win.convertPoint(fromScreen: NSEvent.mouseLocation)
        let p = CGPoint(x: inWindow.x, y: content.bounds.height - inWindow.y)   // về gốc trên trái
        guard previewFrame.contains(p) else { return nil }
        return CGPoint(x: p.x - previewFrame.minX, y: p.y - previewFrame.minY)
    }

    private func startFollowing() {
        pointer = pointerInPreview()
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60, repeats: true) { [weak self] _ in
            guard let self, let p = self.pointerInPreview(), p != self.pointer else { return }
            self.pointer = p
        }
    }

    private func stopFollowing() {
        timer?.invalidate()
        timer = nil
    }
}

struct PreviewRegionView: View {
    @EnvironmentObject var capture: CaptureManager
    @EnvironmentObject var settings: AppSettings
    @EnvironmentObject var engine: TranslatorEngine
    @StateObject private var space = SpaceKeyMonitor()
    @State private var liveRect: CGRect?
    @State private var dragMode: DragMode?
    @State private var previewSize: CGSize = .zero

    private enum DragMode { case create, move(CGRect), resize(Corner, CGRect) }
    private enum Corner { case topLeft, topRight, bottomLeft, bottomRight }

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 10).fill(Color.black.opacity(0.85))
            if let img = capture.preview {
                Image(decorative: img, scale: 1)
                    .resizable()
                    .aspectRatio(contentMode: .fit)
                    .overlay(regionOverlay)
            } else {
                VStack(spacing: 6) {
                    Image(systemName: "video.slash").font(.largeTitle)
                    Text("Chọn nguồn hình rồi bấm Bắt đầu").font(.callout)
                }
                .foregroundStyle(.secondary)
            }
        }
        .frame(minHeight: 260, maxHeight: .infinity)
        .layoutPriority(1)
        .onChange(of: space.isDown) { _, down in
            if !down, let r = liveRect { commit(r) }
        }
        .onChange(of: space.pointer) { _, p in
            // Giữ Space: tâm khung vàng chạy theo con trỏ.
            if space.isDown, settings.mode == .ocr, let p, previewSize.width > 0 { follow(p, in: previewSize) }
        }
    }

    /// Tự kéo / giữ Space để dời khung vàng → chuyển sang vùng quét thủ công, bắt đầu từ vùng đang dùng.
    private func takeManual() {
        guard settings.roiIsAuto else { return }
        engine.setAutoROI(false)
        settings.roi = settings.roiAuto
        settings.roiMode = "manual"
    }

    private func commit(_ r: CGRect) {
        if r.width > 0.02, r.height > 0.02 {
            settings.roi = r
            engine.updateROI(r)
        }
        liveRect = nil
    }

    private func updateFrame(_ geo: GeometryProxy) {
        space.previewFrame = geo.frame(in: .global)
        previewSize = geo.size
    }

    /// Đặt tâm khung vàng vào con trỏ (giữ nguyên kích thước).
    private func follow(_ p: CGPoint, in size: CGSize) {
        takeManual()
        let cur = liveRect ?? settings.roi
        let c = CGPoint(x: p.x / size.width, y: p.y / size.height)
        let moved = clamp(CGRect(x: c.x - cur.width / 2, y: c.y - cur.height / 2, width: cur.width, height: cur.height))
        liveRect = moved
        engine.updateROI(moved)
    }

    private func clamp(_ r: CGRect) -> CGRect {
        var r = r.standardized
        r.size.width = min(max(r.width, 0), 1)
        r.size.height = min(max(r.height, 0), 1)
        r.origin.x = min(max(r.minX, 0), 1 - r.width)
        r.origin.y = min(max(r.minY, 0), 1 - r.height)
        return r
    }

    private var regionOverlay: some View {
        GeometryReader { geo in
            let size = geo.size
            let r = liveRect ?? settings.activeROI
            let rect = CGRect(x: r.minX * size.width, y: r.minY * size.height,
                              width: r.width * size.width, height: r.height * size.height)
            ZStack(alignment: .topLeading) {
                if settings.mode == .ocr {
                    Path { p in
                        p.addRect(CGRect(origin: .zero, size: size))
                        p.addRect(rect)
                    }
                    .fill(Color.black.opacity(0.45), style: FillStyle(eoFill: true))
                    Rectangle()
                        .stroke(space.isDown ? Color.orange : Color.yellow, lineWidth: 2)
                        .frame(width: rect.width, height: rect.height)
                        .offset(x: rect.minX, y: rect.minY)
                    ForEach(0..<4, id: \.self) { i in
                        let pt = [CGPoint(x: rect.minX, y: rect.minY), CGPoint(x: rect.maxX, y: rect.minY),
                                  CGPoint(x: rect.minX, y: rect.maxY), CGPoint(x: rect.maxX, y: rect.maxY)][i]
                        Rectangle().fill(Color.yellow)
                            .frame(width: 9, height: 9)
                            .offset(x: pt.x - 4.5, y: pt.y - 4.5)
                    }
                    Text(space.isDown
                         ? "Đang giữ Space: khung chạy theo chuột, thả Space để đặt"
                         : settings.roiIsAuto ? "Vùng quét chữ · tự dò theo phụ đề"
                         : "Kéo trong khung: di chuyển · Kéo góc: đổi cỡ · Kéo ngoài khung: vẽ mới · Giữ Space: khung theo chuột")
                        .font(.caption).padding(4)
                        .background(.black.opacity(0.65)).foregroundStyle(.yellow)
                        .padding(6)
                        .allowsHitTesting(false)
                }
            }
            .frame(width: size.width, height: size.height, alignment: .topLeading)
            .contentShape(Rectangle())
            .onAppear { updateFrame(geo) }
            .onChange(of: geo.frame(in: .global)) { _, _ in updateFrame(geo) }
            .gesture(
                DragGesture(minimumDistance: 2)
                    .onChanged { v in
                        guard settings.mode == .ocr else { return }
                        let w = size.width, h = size.height
                        let start = CGPoint(x: v.startLocation.x / w, y: v.startLocation.y / h)
                        let now = CGPoint(x: min(max(v.location.x / w, 0), 1), y: min(max(v.location.y / h, 0), 1))
                        let dx = (v.location.x - v.startLocation.x) / w
                        let dy = (v.location.y - v.startLocation.y) / h
                        if dragMode == nil {
                            takeManual()
                            let base = settings.roi
                            // Góc gần điểm bấm (trong 14 pt) → đổi cỡ; bấm trong khung → di chuyển; ngoài → vẽ mới.
                            let corners: [(Corner, CGPoint)] = [
                                (.topLeft, CGPoint(x: base.minX, y: base.minY)), (.topRight, CGPoint(x: base.maxX, y: base.minY)),
                                (.bottomLeft, CGPoint(x: base.minX, y: base.maxY)), (.bottomRight, CGPoint(x: base.maxX, y: base.maxY)),
                            ]
                            if let hit = corners.first(where: { abs(($0.1.x - start.x) * w) < 14 && abs(($0.1.y - start.y) * h) < 14 }) {
                                dragMode = .resize(hit.0, base)
                            } else if base.contains(start) {
                                dragMode = .move(base)
                            } else {
                                dragMode = .create
                            }
                        }
                        switch dragMode {
                        case .move(let base):
                            liveRect = clamp(base.offsetBy(dx: dx, dy: dy))
                        case .resize(let corner, let base):
                            var minX = base.minX, minY = base.minY, maxX = base.maxX, maxY = base.maxY
                            switch corner {
                            case .topLeft: minX = now.x; minY = now.y
                            case .topRight: maxX = now.x; minY = now.y
                            case .bottomLeft: minX = now.x; maxY = now.y
                            case .bottomRight: maxX = now.x; maxY = now.y
                            }
                            liveRect = CGRect(x: min(minX, maxX), y: min(minY, maxY), width: abs(maxX - minX), height: abs(maxY - minY))
                        case .create, .none:
                            let a = CGPoint(x: min(max(start.x, 0), 1), y: min(max(start.y, 0), 1))
                            liveRect = CGRect(x: min(a.x, now.x), y: min(a.y, now.y), width: abs(a.x - now.x), height: abs(a.y - now.y))
                        }
                    }
                    .onEnded { _ in
                        if let r = liveRect { commit(r) }
                        dragMode = nil
                    }
            )
        }
    }
}

struct StatusBar: View {
    @EnvironmentObject var engine: TranslatorEngine
    @EnvironmentObject var capture: CaptureManager
    @EnvironmentObject var settings: AppSettings

    var body: some View {
        HStack(spacing: 14) {
            Circle().fill(engine.isRunning ? Color.green : Color.gray).frame(width: 9, height: 9)
            Text(engine.statusText).lineLimit(1).truncationMode(.tail)
            Spacer()
            if settings.mode == .ocr {
                Text("OCR \(engine.ocrMs) ms\(engine.ocrRemote ? " (máy ngoài)" : "") · \(engine.ocrChars) ký tự").monospacedDigit()
            }
            Text("Dịch \(engine.translateMs) ms").monospacedDigit()
            if capture.frameSize != .zero {
                Text("\(Int(capture.frameSize.width))×\(Int(capture.frameSize.height))").monospacedDigit()
            }
        }
        .font(.caption)
        .foregroundStyle(.secondary)
    }
}

struct CurrentSubtitle: View {
    @EnvironmentObject var engine: TranslatorEngine

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(engine.currentOriginal.isEmpty ? "—" : engine.currentOriginal)
                .font(.callout).foregroundStyle(.secondary).lineLimit(3)
            HStack(alignment: .top) {
                Text(engine.currentTranslation.isEmpty ? "Bản dịch sẽ hiện ở đây" : engine.currentTranslation)
                    .font(.title2.weight(.semibold)).lineLimit(4)
                Spacer()
                if engine.isTranslating { ProgressView().controlSize(.small) }
            }
        }
        .textSelection(.enabled)
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .controlBackgroundColor)))
    }
}

struct HistoryList: View {
    @EnvironmentObject var engine: TranslatorEngine

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("Lịch sử").font(.headline)
                Spacer()
                Button("Xoá") { engine.clearHistory() }.buttonStyle(.borderless)
            }
            ScrollViewReader { proxy in
                List(engine.history) { line in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(line.original).font(.caption).foregroundStyle(.secondary)
                        HStack {
                            Text(line.translated)
                            Spacer()
                            Text(line.latencyMs == 0 ? "cache" : "\(line.latencyMs) ms")
                                .font(.caption2).foregroundStyle(.tertiary).monospacedDigit()
                        }
                    }
                    .textSelection(.enabled)
                    .id(line.id)
                }
                .onChange(of: engine.history.count) { _, _ in
                    if let last = engine.history.last { proxy.scrollTo(last.id, anchor: .bottom) }
                }
            }
        }
        .frame(minHeight: 140, idealHeight: 200)
    }
}

// MARK: - Máy ngoài (TA-LiveSub Server)

/// Mục "Dịch và đọc trên: Máy này | Máy ngoài" ở đầu cột cài đặt.
struct RemoteSection: View {
    @EnvironmentObject var controller: AppController
    @EnvironmentObject var settings: AppSettings
    @EnvironmentObject var engine: TranslatorEngine
    @State private var hostDraft = ""
    @FocusState private var hostFocused: Bool

    var body: some View {
        Section("Dịch và đọc trên") {
            Picker("Dịch và đọc trên", selection: $settings.compute) {
                Text("Máy này").tag("local")
                Text("Máy ngoài").tag("remote")
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .disabled(engine.isRunning)
            if settings.useRemote {
                let st = controller.remoteStatus
                Text(st.text)
                    .font(.caption)
                    .foregroundStyle(st.tone > 0 ? Color.green : st.tone < 0 ? Color.red : Color.secondary)
                    .textSelection(.enabled)
                HStack {
                    TextField("Địa chỉ", text: $hostDraft, prompt: Text("Ví dụ 192.168.1.20"))
                        .focused($hostFocused)
                        .onSubmit(commitHost)
                    Button(controller.remoteScanning ? "Đang tìm…" : "Tìm máy") { controller.scanRemote() }
                        .disabled(controller.remoteScanning)
                        .help("Tự dò máy chạy TA-LiveSub Server trong mạng nhà")
                }
                if !controller.remoteFound.isEmpty {
                    Picker("Máy tìm thấy", selection: $settings.remoteHost) {
                        ForEach(controller.remoteFound) { Text("\($0.name) (\($0.ip))").tag($0.ip) }
                        if !controller.remoteFound.contains(where: { $0.ip == settings.remoteHost }) {
                            Text(settings.remoteHost.isEmpty ? "—" : settings.remoteHost).tag(settings.remoteHost)
                        }
                    }
                }
                if !controller.remoteScanMessage.isEmpty {
                    Text(controller.remoteScanMessage).font(.caption).foregroundStyle(.orange)
                }
                if settings.mode == .ocr {
                    Picker("Quét chữ (OCR)", selection: $settings.ocrWhere) {
                        Text("Máy này").tag("local")
                        Text("Máy ngoài").tag("remote")
                    }
                    .pickerStyle(.segmented)
                    Text(ocrCaption).font(.caption).foregroundStyle(.secondary)
                }
                Text("Bộ dịch chọn trên server; giọng đọc chọn trong app, tiếng phát ra loa của Mac. Mất kết nối giữa chừng thì app tự dịch tạm trên máy này (nếu đã cài model) và tự nối lại.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Text("Máy ngoài: máy khác trong nhà chạy TA-LiveSub Server sẽ dịch và tạo giọng đọc; Mac chỉ quét chữ, hiện phụ đề và phát tiếng nên nhẹ hơn, giữa các câu không còn khoảng lặng.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .onAppear { hostDraft = settings.remoteHost }
        .onChange(of: settings.remoteHost) { _, h in if !hostFocused { hostDraft = h } }
        .onChange(of: hostFocused) { _, f in if !f { commitHost() } }
    }

    private var ocrCaption: String {
        var t = settings.ocrWhere == "remote"
            ? "Mac chỉ cắt vùng phụ đề gửi đi, máy ngoài quét chữ. Lỗi, chậm quá 2 giây hoặc mất kết nối thì tự quét trên Mac."
            : "Quét bằng Apple Vision trên chip của Mac: nhanh, nhẹ (nên dùng)."
        if settings.ocrWhere == "remote" {
            if settings.subtitleAction != .translate {
                t += " Đọc sub và Tự động vẫn quét trên Mac để giữ đúng dấu tiếng Việt."
            }
            if controller.remoteState == .connected && !controller.remoteOCR.serverHasOCR {
                t += " Máy ngoài chưa có bộ quét chữ: đang quét trên Mac."
            }
        }
        return t
    }

    /// Chỉ lấy địa chỉ máy (bỏ http://, cổng, đường dẫn) rồi kết nối.
    private func commitHost() {
        var h = hostDraft.trimmingCharacters(in: .whitespaces)
        if let r = h.range(of: "://") { h = String(h[r.upperBound...]) }
        h = String(h.split(separator: "/").first ?? "")
        h = String(h.split(separator: ":").first ?? "")
        hostDraft = h
        if h != settings.remoteHost { settings.remoteHost = h }
    }
}

/// Chọn giọng theo danh sách máy ngoài gửi về (giọng tạo trên server, phát ra loa của Mac).
struct RemoteVoicePicker: View {
    @EnvironmentObject var controller: AppController
    @EnvironmentObject var settings: AppSettings

    var body: some View {
        let kind = settings.speakEngine.rawValue
        let voices = controller.remoteSession.voices(kind)
        if voices.isEmpty {
            Text(controller.remoteState == .connected
                 ? "Máy ngoài chưa cài bộ giọng này. Cài trong cửa sổ TA-LiveSub Server, hoặc chọn bộ giọng khác."
                 : "Chưa kết nối máy ngoài: tạm đọc bằng giọng trên Mac.")
                .font(.caption).foregroundStyle(.orange)
        } else {
            Picker("Giọng", selection: Binding(
                get: { controller.remoteSpeaker.voice ?? "" },
                set: { v in if settings.speakEngine == .piper { settings.piperVoiceID = v } else { settings.vieneuVoiceID = v } }
            )) {
                Section("Giọng nam") {
                    ForEach(voices.filter(\.male), id: \.id) { v in Text(v.detail.isEmpty ? v.name : "\(v.name) — \(v.detail)").tag(v.id) }
                }
                Section("Giọng nữ") {
                    ForEach(voices.filter { !$0.male }, id: \.id) { v in Text(v.detail.isEmpty ? v.name : "\(v.name) — \(v.detail)").tag(v.id) }
                }
            }
            Text("Giọng tạo trên máy ngoài. Máy ngoài tạo sẵn giọng câu sau trong lúc câu trước đang đọc.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }
}

/// LM Studio: tự dò máy trong mạng nhà (máy này hoặc máy khác), chọn model theo danh sách máy đó gửi về.
struct LMStudioRows: View {
    @EnvironmentObject var controller: AppController
    @EnvironmentObject var settings: AppSettings

    var body: some View {
        HStack {
            TextField("Địa chỉ", text: $settings.localBaseURL)
                .onSubmit { controller.pickLM(settings.localBaseURL) }
            Button(controller.lmScanning ? "Đang tìm…" : "Tìm máy") { controller.scanLM() }
                .disabled(controller.lmScanning)
                .help("Tự dò máy chạy LM Studio trong mạng nhà")
        }
        if !controller.lmFound.isEmpty {
            Picker("Máy tìm thấy", selection: Binding(
                get: { LanLM.normalize(settings.localBaseURL) ?? "" },
                set: { controller.pickLM($0) })) {
                ForEach(controller.lmFound) { f in
                    Text("\(f.isThisMac ? "Máy này" : f.host) · \(f.models) model").tag(f.url)
                }
                if !controller.lmFound.contains(where: { $0.url == LanLM.normalize(settings.localBaseURL) }) {
                    Text(settings.localBaseURL).tag(LanLM.normalize(settings.localBaseURL) ?? "")
                }
            }
        }
        ModelField(model: $settings.localModel,
                   suggestions: controller.lmModels.isEmpty ? settings.localProvider.suggestedModels
                                                            : controller.lmModels.map { $0.loaded == true ? $0.id + " (đang nạp)" : $0.id })
            .onChange(of: settings.localModel) { _, m in
                if m.hasSuffix(" (đang nạp)") { settings.localModel = String(m.dropLast(" (đang nạp)".count)) }
            }
        Text(controller.lmMessage.isEmpty
             ? "Có LM Studio ở máy khác trong nhà (bật Serve on Local Network)? Bấm Tìm máy để app tự dò."
             : controller.lmMessage)
            .font(.caption).foregroundStyle(.secondary)
            .onAppear {
                if controller.lmFound.isEmpty && !controller.lmScanning
                    && LanLM.normalize(settings.localBaseURL) == LanLM.defaultURL {
                    controller.scanLM()
                }
            }
    }
}
