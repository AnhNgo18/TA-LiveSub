import Combine
import CoreGraphics
import CoreMedia
import CoreVideo
import Foundation

/// Bộ điều phối: nhận khung hình / âm thanh -> OCR / nhận giọng nói -> dịch -> phụ đề.
/// Không phụ thuộc giao diện, dùng lại được cho iOS.
public final class TranslatorEngine: ObservableObject {
    @Published public private(set) var currentOriginal = ""
    @Published public private(set) var currentTranslation = ""
    @Published public private(set) var history: [SubtitleLine] = []
    @Published public private(set) var statusText = "Sẵn sàng"
    @Published public private(set) var ocrMs = 0
    /// Số ký tự OCR đọc được ở lần quét gần nhất (0 = vùng chọn không có chữ).
    @Published public private(set) var ocrChars = 0
    @Published public private(set) var translateMs = 0
    @Published public private(set) var isRunning = false
    @Published public private(set) var isTranslating = false

    private let ocr = OCREngine()
    private let stabilizer = TextStabilizer()
    private let cache = TranslationCache()
    private let speech = SpeechTranscriber()
    /// Đọc to bản dịch.
    public let speaker = Speaker(backend: AppleSpeechBackend())
    public var speakTranslations = false
    /// Tách "Tên: lời thoại" (tên giữ nguyên, không đưa đi dịch). Tắt: dịch nguyên dòng như cũ.
    public var splitSpeakerNames = true
    /// Đọc cả tên người nói ("Valeria: …"). Mặc định chỉ đọc lời thoại.
    public var readSpeakerNames = false
    /// Tên nhân vật người dùng nhập để model giữ nguyên.
    public var characterNames: [String] = []
    /// Tên tự nhận được từ phụ đề dạng "Tên: …" (gần nhất ở cuối).
    private var knownNames: [String] = []
    /// Livestream an toàn: che *** từ vi phạm trên màn hình và không đọc chúng (nil = tắt).
    public var wordFilter: WordFilter?
    /// Câu model báo "không phải phụ đề" → lúc bị đánh dấu. Chỉ nhớ `skipMemorySeconds`: model nhỏ thỉnh thoảng
    /// báo nhầm một câu thật ("What?", "Let's go."), nhớ mãi thì chơi càng lâu càng nhiều câu bị bỏ vĩnh viễn.
    private var skipped: [String: CFAbsoluteTime] = [:]
    public static let skipMemorySeconds: Double = 60
    /// Câu trước cũ hơn chừng này giây thì không gửi kèm làm ngữ cảnh (sau quãng dài không có phụ đề mà vẫn
    /// gửi câu cũ, model nhỏ dễ "kể tiếp chuyện" thay vì dịch).
    public static let contextMaxAge: Double = 45
    /// Lịch sử nguyên văn (chưa che từ) để làm ngữ cảnh dịch; `history` là bản đã che để hiển thị.
    private var rawHistory: [SubtitleLine] = []
    private let ocrQueue = DispatchQueue(label: "livesub.ocr", qos: .userInitiated)

    // MARK: Máy ngoài (TA-LiveSub Server, từ 3.0)
    /// Bật chế độ máy ngoài: dịch + đọc trên server. nil = dịch trên máy này như 0.2.
    public var remote: RemoteSpeaker?
    /// Tạo bộ dịch của máy này khi mất kết nối máy ngoài (nil = không có model trên máy này).
    public var fallbackTranslator: (() async throws -> Translator)?
    private var fallback: Translator?
    private var loadingFallback = false
    /// Máy ngoài chưa trả chữ dịch sau chừng này giây (vd. LM Studio đang nạp model) → bỏ câu.
    public static let remoteTextTimeout: Double = 45
    /// Quét chữ nhờ máy ngoài (chỉ khi Dịch game; Đọc sub / Tự động luôn quét bằng Vision vì cần đọc dấu tiếng Việt).
    public var remoteOCR: RemoteOCR? {
        get { lock.lock(); defer { lock.unlock() }; return frameRemoteOCR }
        set { lock.lock(); frameRemoteOCR = newValue; lock.unlock() }
    }
    private var frameRemoteOCR: RemoteOCR?
    /// Lần quét gần nhất chạy trên máy ngoài (hiện ở thanh trạng thái).
    @Published public private(set) var ocrRemote = false

    /// Vùng quét tự động (xem SubtitleLocator): dò chỗ phụ đề trên luồng riêng, không làm chậm việc đọc chữ.
    /// Gọi về main thread mỗi khi vùng quét vừa dời tới chỗ mới.
    public var onAutoROI: ((CGRect) -> Void)?
    private let locator = SubtitleLocator()
    private let locateQueue = DispatchQueue(label: "livesub.locate", qos: .utility)
    private var frameAutoROI = false
    private var locating = false

    // Trạng thái đọc từ luồng chụp hình, bảo vệ bằng lock.
    private let lock = NSLock()
    private var frameRunning = false
    private var frameMode: TranslateMode = .ocr
    private var frameROI = CGRect(x: 0, y: 0, width: 1, height: 1)
    private var frameLanguage: SourceLanguage = .english
    private var frameAction: SubtitleAction = .translate
    private var frameInterval: Double = 0.4
    private var lastOCR: CFAbsoluteTime = 0
    private var ocrBusy = false

    // Chỉ dùng trên main thread.
    private var translator: Translator?
    private var action: SubtitleAction = .translate
    private var language: SourceLanguage = .english
    private var contextLines = 3
    private var pending: [String] = []
    private var translatingNow = false

    public init() {
        speech.onPartial = { [weak self] text in
            DispatchQueue.main.async { self?.showOriginal(text) }
        }
        speech.onSentence = { [weak self] text in
            DispatchQueue.main.async { self?.enqueue(text) }
        }
        speech.onError = { [weak self] msg in
            DispatchQueue.main.async { self?.statusText = "Nhận giọng nói: \(msg)" }
        }
    }

    // MARK: - Điều khiển (gọi trên main thread)

    /// - Parameter translator: nil được khi chỉ "Đọc sub" (không cần bật model dịch).
    public func start(mode: TranslateMode, language: SourceLanguage, translator: Translator?,
                      ocrInterval: Double, stableFrames: Int, roi: CGRect, contextLines: Int,
                      action: SubtitleAction = .translate, autoROI: Bool = false) {
        self.translator = translator
        self.action = mode == .audio ? .translate : action
        self.language = language
        self.contextLines = contextLines
        pending.removeAll()
        translatingNow = false
        isTranslating = false
        fallback = nil
        stabilizer.requiredStableFrames = max(1, stableFrames)
        ocrQueue.sync { stabilizer.reset() }
        locateQueue.sync { locator.reset() }

        lock.lock()
        frameRunning = true
        frameMode = mode
        frameROI = roi
        frameAutoROI = autoROI
        frameLanguage = language
        frameAction = self.action
        frameInterval = ocrInterval
        lastOCR = 0
        ocrBusy = false
        lock.unlock()

        if mode == .audio { speech.start(language: language) }
        isRunning = true
        statusText = mode == .audio ? "Đang nghe…" : (self.action == .read ? "Đang đọc sub…" : "Đang quét chữ…")
    }

    public func stop() {
        lock.lock()
        frameRunning = false
        lock.unlock()
        speech.stop()
        speaker.stop()
        remote?.stop()
        pending.removeAll()
        isRunning = false
        statusText = "Đã dừng"
    }

    public func updateROI(_ roi: CGRect) {
        lock.lock()
        frameROI = roi
        lock.unlock()
    }

    /// Bật/tắt vùng quét tự động khi đang chạy (kéo khung vàng bằng tay là chuyển sang thủ công).
    public func setAutoROI(_ on: Bool) {
        lock.lock()
        let changed = frameAutoROI != on
        frameAutoROI = on
        lock.unlock()
        if changed && on { locateQueue.async { self.locator.reset() } }
    }

    public func updateInterval(_ interval: Double) {
        lock.lock()
        frameInterval = interval
        lock.unlock()
    }

    public func setStatus(_ text: String) { statusText = text }

    public func clearHistory() {
        history.removeAll()
        rawHistory.removeAll()
        currentOriginal = ""
        currentTranslation = ""
    }

    // MARK: - Đầu vào (gọi từ bất kỳ luồng nào)

    public func handleVideoFrame(_ pixelBuffer: CVPixelBuffer) {
        let now = CFAbsoluteTimeGetCurrent()
        lock.lock()
        guard frameRunning, frameMode == .ocr, !ocrBusy, now - lastOCR >= frameInterval else {
            lock.unlock()
            return
        }
        ocrBusy = true
        lastOCR = now
        let roi = frameROI
        let lang = frameLanguage
        let action = frameAction
        let center = frameAutoROI
        let locate = frameAutoROI && !locating
        if locate { locating = true }
        let remoteOCR = frameRemoteOCR?.enabled == true ? frameRemoteOCR : nil
        lock.unlock()
        if locate { maybeLocate(pixelBuffer) }

        ocrQueue.async { [weak self] in
            guard let self else { return }
            let t0 = CFAbsoluteTimeGetCurrent()
            // Đọc sub: quét tiếng Việt. Tự động: tiếng Anh quét chung với tiếng Việt được;
            // Nhật/Trung/Hàn quét chung thì Vision làm mất dấu tiếng Việt → thấy toàn chữ Latin thì quét lại bằng tiếng Việt.
            let vietnamese = ["vi-VT", "en-US"]
            var text: String
            var viaRemote = false
            switch action {
            case .translate:
                if let r = remoteOCR?.recognize(pixelBuffer, roi: roi, language: lang, centerOnly: center) {
                    text = r
                    viaRemote = true
                } else {
                    text = (try? self.ocr.recognize(pixelBuffer, roi: roi, language: lang, centerOnly: center)) ?? ""
                }
            case .read:
                text = (try? self.ocr.recognize(pixelBuffer, roi: roi, language: lang, languages: vietnamese, centerOnly: center)) ?? ""
            case .auto where !lang.isCJK:
                text = (try? self.ocr.recognize(pixelBuffer, roi: roi, language: lang, languages: ["en-US", "vi-VT"], centerOnly: center)) ?? ""
            case .auto:
                text = (try? self.ocr.recognize(pixelBuffer, roi: roi, language: lang, centerOnly: center)) ?? ""
                let hasCJK = text.unicodeScalars.contains { (0x3040...0x30FF).contains($0.value) || (0x3400...0x9FFF).contains($0.value) || (0xAC00...0xD7AF).contains($0.value) }
                if !hasCJK, text.contains(where: \.isLetter) {
                    text = (try? self.ocr.recognize(pixelBuffer, roi: roi, language: lang, languages: vietnamese, centerOnly: center)) ?? text
                }
            }
            let ms = Int((CFAbsoluteTimeGetCurrent() - t0) * 1000)
            let ready = self.stabilizer.feed(text)
            self.lock.lock()
            self.ocrBusy = false
            self.lock.unlock()
            DispatchQueue.main.async {
                self.ocrMs = ms
                self.ocrRemote = viaRemote
                self.ocrChars = text.count
                if let ready { self.enqueue(ready) }
            }
        }
    }

    private func maybeLocate(_ pixelBuffer: CVPixelBuffer) {
        locateQueue.async { [weak self] in
            guard let self else { return }
            defer {
                self.lock.lock()
                self.locating = false
                self.lock.unlock()
            }
            guard self.locator.due() else { return }
            let remote = self.remoteOCR
            let found = (remote?.enabled == true ? remote?.detectLines(pixelBuffer, searchTop: SubtitleLocator.searchTop) : nil)
                ?? self.ocr.detectLines(pixelBuffer, searchTop: SubtitleLocator.searchTop)
            let subs = SubtitleLocator.subtitleBoxes(found.boxes, frameWidth: found.width, frameHeight: found.height)
            guard let new = self.locator.feed(subs) else { return }
            self.lock.lock()
            let still = self.frameAutoROI && self.frameRunning
            if still { self.frameROI = new }
            self.lock.unlock()
            if still { DispatchQueue.main.async { self.onAutoROI?(new) } }
        }
    }

    public func handleAudio(_ sampleBuffer: CMSampleBuffer) {
        lock.lock()
        let ok = frameRunning && frameMode == .audio
        lock.unlock()
        // Đang đọc bản dịch thì bỏ qua âm thanh vào, tránh nhận lại chính giọng đọc.
        let speaking = remote?.isSpeaking ?? speaker.isSpeaking
        if ok && !(speakTranslations && speaking) { speech.append(sampleBuffer) }
    }

    // MARK: - Dịch (main thread)

    /// Dịch thử một câu, dùng cho nút "Thử kết nối".
    public static func test(_ translator: Translator, language: SourceLanguage) async -> String {
        let sample: String
        switch language {
        case .english: sample = "Hello! Are you ready for the next mission?"
        case .japanese: sample = "こんにちは！次の任務の準備はできた？"
        case .chineseSimplified: sample = "你好！准备好下一个任务了吗？"
        case .chineseTraditional: sample = "你好！準備好下一個任務了嗎？"
        case .korean: sample = "안녕! 다음 임무 준비됐어?"
        }
        let t0 = CFAbsoluteTimeGetCurrent()
        do {
            let out = try await translator.translate(TranslationRequest(text: sample, source: language)) { _ in }
            let ms = Int((CFAbsoluteTimeGetCurrent() - t0) * 1000)
            return "OK (\(ms) ms): \(out)"
        } catch {
            return "Lỗi: \(error.localizedDescription)"
        }
    }

    private func enqueue(_ text: String) {
        guard isRunning else { return }
        // Rác OCR (khi không có phụ đề: số HUD, ký tự lẻ…) → bỏ, không dịch, không đọc.
        guard SubtitleQuality.isMeaningful(text) else { return }
        // Game đã có Vietsub: đọc thẳng, không dịch.
        if action == .read || (action == .auto && VietnameseDetector.isVietnamese(text)) {
            readDirectly(text)
            return
        }
        let lines = DialogueParser.lines(text, language: language, split: splitSpeakerNames)
        let body = DialogueParser.dialogueText(lines)
        let now = CFAbsoluteTimeGetCurrent()
        skipped = skipped.filter { now - $0.value < Self.skipMemorySeconds }
        if skipped[TextNormalizer.normalize(body)] != nil { return }   // model vừa báo không phải phụ đề (HUD, menu…)
        if let cached = cache.get(body), !cached.isEmpty {
            let shown = DialogueParser.compose(lines, translation: cached)
            showOriginal(text)
            showTranslation(shown)
            appendHistory(SubtitleLine(original: text, translated: shown, latencyMs: 0))
            if speakTranslations { say(readSpeakerNames ? shown : cached) }
            return
        }
        pending.append(text)
        // Giữ realtime: nếu dồn quá nhiều câu thì bỏ câu cũ.
        while pending.count > 2 { pending.removeFirst() }
        pump()
    }

    /// Chế độ "Đọc sub": hiện và đọc phụ đề tiếng Việt như đang có trên màn hình (vẫn tách tên người nói).
    private func readDirectly(_ text: String) {
        let lines = DialogueParser.lines(text, language: .english, split: splitSpeakerNames)
        let dialogue = lines.map(\.text).joined(separator: " ")
        let shown = DialogueParser.compose(lines, translation: DialogueParser.dialogueText(lines))
        guard !dialogue.isEmpty else { return }
        showOriginal("")
        showTranslation(shown)
        translateMs = 0
        appendHistory(SubtitleLine(original: text, translated: shown, latencyMs: 0))
        if speakTranslations {
            say(readSpeakerNames ? shown.replacingOccurrences(of: "\n", with: ". ") : dialogue)
        }
        statusText = action == .auto ? "Phụ đề tiếng Việt: đọc luôn, không dịch" : "Đọc sub"
    }

    /// Dùng khi kiểm tra (`LiveSub --enginecheck`): đưa thẳng một câu vào như vừa quét được.
    public func feedTextForTesting(_ text: String) { enqueue(text) }

    private func pump() {
        guard !translatingNow, !pending.isEmpty, translator != nil || remote != nil else { return }
        let text = pending.removeFirst()
        translatingNow = true
        isTranslating = true
        showOriginal(text)
        // Chỉ gửi kèm các câu vừa xong gần đây (≤ 45 s).
        let cutoff = Date().addingTimeInterval(-Self.contextMaxAge)
        let context = contextLines > 0
            ? rawHistory.suffix(contextLines).filter { $0.date >= cutoff }.map { ($0.original, $0.translated) }
            : []
        // Tách tên người nói: chỉ gửi lời thoại đi dịch, tên giữ nguyên và không bị đọc lên.
        let lines = DialogueParser.lines(text, language: language, split: splitSpeakerNames)
        for name in lines.compactMap(\.speaker) {
            knownNames.removeAll { $0 == name }
            knownNames.append(name)
        }
        if knownNames.count > 20 { knownNames.removeFirst(knownNames.count - 20) }
        var names = characterNames
        for n in knownNames.reversed() where !names.contains(n) { names.append(n) }
        names = Array(names.prefix(30))
        if let translator {
            translateLocal(translator, text: text, lines: lines, names: names, context: context)
            return
        }
        guard let remote else { finishOne(); return }
        // Máy ngoài: dịch + đọc trên server. Mất kết nối → tạm dịch câu này trên máy này.
        if remote.session.connected,
           translateRemote(remote, text: text, lines: lines, names: names, context: context) {
            return
        }
        translateWithFallback(text: text, lines: lines, names: names, context: context)
    }

    /// Dịch câu này bằng bộ dịch của máy này khi mất kết nối máy ngoài (nạp một lần, giữ tới lần Bắt đầu sau).
    private func translateWithFallback(text: String, lines: [DialogueLine], names: [String], context: [(String, String)]) {
        if let fallback {
            translateLocal(fallback, text: text, lines: lines, names: names, context: context)
            return
        }
        guard let make = fallbackTranslator, !loadingFallback else {
            statusText = "Mất kết nối máy ngoài, đang thử nối lại…"
            finishOne()
            return
        }
        loadingFallback = true
        statusText = "Mất kết nối máy ngoài → tạm dịch trên máy này (đang nạp model)…"
        Task { [weak self] in
            do {
                let t = try await make()
                await MainActor.run {
                    guard let self else { return }
                    self.loadingFallback = false
                    self.fallback = t
                    guard self.isRunning else { self.finishOne(); return }
                    self.translateLocal(t, text: text, lines: lines, names: names, context: context)
                }
            } catch {
                await MainActor.run {
                    guard let self else { return }
                    self.loadingFallback = false
                    self.fallbackTranslator = nil
                    self.statusText = "Mất kết nối máy ngoài, máy này chưa dịch được (\(error.localizedDescription)). Đang thử nối lại…"
                    self.finishOne()
                }
            }
        }
    }

    /// Kết quả một câu gửi máy ngoài (mọi hàm gọi lại chuyển về main thread).
    private final class RemoteTextReply: RemoteJobHandlers {
        var onPartial: ((String) -> Void)?
        var onFinal: ((String) -> Void)?
        var onSkip: (() -> Void)?
        var onError: ((String) -> Void)?
        var onDone: (() -> Void)?
        override func partial(_ t: String) { DispatchQueue.main.async { self.onPartial?(t) } }
        override func final(_ r: String, info: [String: Any]) { DispatchQueue.main.async { self.onFinal?(r) } }
        override func skip(_ reason: String) { DispatchQueue.main.async { self.onSkip?() } }
        override func error(_ m: String) { DispatchQueue.main.async { self.onError?(m) } }
        override func done() { DispatchQueue.main.async { self.onDone?() } }
    }

    /// Gửi câu sang máy ngoài: server dịch, lọc, tạo giọng và gửi tiếng về hàng phát.
    /// Trả false nếu không gửi được (để dịch tạm câu này trên máy này).
    private func translateRemote(_ remote: RemoteSpeaker, text: String, lines: [DialogueLine], names: [String],
                                 context: [(String, String)]) -> Bool {
        let dialogue = DialogueParser.dialogueText(lines)
        let job = RemoteJobs.pipeline(text: text, language: language, splitNames: splitSpeakerNames, names: names,
                                      context: context, safe: wordFilter != nil,
                                      speak: speakTranslations && isRunning, readNames: readSpeakerNames)
        let reply = RemoteTextReply()
        let t0 = CFAbsoluteTimeGetCurrent()
        var settled = false      // đã có chữ dịch / bỏ qua / lỗi → câu này xong phần chữ
        var jid: UInt32 = 0
        var spoken = false
        let finish = { [weak self] in
            guard let self, !settled else { return }
            settled = true
            self.finishOne()
        }
        reply.onPartial = { [weak self] p in
            guard let self, !settled else { return }
            self.showTranslation(DialogueParser.compose(lines, translation: p))
        }
        reply.onFinal = { [weak self] result in
            guard let self, !settled else { return }
            let ms = Int((CFAbsoluteTimeGetCurrent() - t0) * 1000)
            let shown = DialogueParser.compose(lines, translation: result)
            self.cache.set(dialogue, result)
            self.showTranslation(shown)
            self.translateMs = ms
            self.appendHistory(SubtitleLine(original: text, translated: shown, latencyMs: ms))
            if self.speakTranslations && self.isRunning && !spoken {
                self.say(self.readSpeakerNames ? shown : result)   // giọng Apple: đọc trên máy này
            }
            self.statusText = "Dịch xong trong \(ms) ms (máy ngoài)"
            finish()
        }
        reply.onSkip = { [weak self] in
            guard let self, !settled else { return }
            self.skipped[TextNormalizer.normalize(dialogue)] = CFAbsoluteTimeGetCurrent()
            self.showTranslation("")
            self.statusText = "Bỏ qua chữ không phải phụ đề: \(dialogue.prefix(40))"
            finish()
        }
        let failed = { [weak self] (message: String?) in
            guard let self, !settled else { return }
            if !remote.session.connected {
                settled = true   // mất kết nối giữa chừng → dịch lại câu này trên máy này
                self.translateWithFallback(text: text, lines: lines, names: names, context: context)
                return
            }
            self.statusText = message ?? "Máy ngoài không trả kết quả"
            finish()
        }
        reply.onError = { [weak self] m in
            if settled { self?.statusText = "Máy ngoài: \(m)" }   // lỗi phần đọc sau khi đã có chữ dịch
            else { failed(m) }
        }
        reply.onDone = { failed(nil) }
        do {
            (jid, spoken) = try remote.submitPipeline(job, text: reply)
        } catch {
            return false
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.remoteTextTimeout) { [weak self] in
            guard let self, !settled else { return }
            remote.session.cancel(jid)
            self.statusText = "Máy ngoài chưa dịch xong câu này (có thể đang nạp model), bỏ qua"
            finish()
        }
        return true
    }

    private func translateLocal(_ translator: Translator, text: String, lines: [DialogueLine], names: [String],
                                context: [(String, String)]) {
        let dialogue = DialogueParser.dialogueText(lines)
        // Tên đã biết → mã tạm N1, N2… để model không dịch nhầm tên; dịch xong đổi lại.
        let (masked, nameMap) = DialogueParser.mask(dialogue, names: names)
        let safe = wordFilter != nil
        let request = TranslationRequest(text: masked, source: language, context: context, safe: safe)
        // Hiếm khi model bỏ mất mã tên → dịch lại một lần với câu gốc + danh sách tên.
        let fallback = TranslationRequest(text: dialogue, source: language, context: context,
                                          names: nameMap.map(\.name), safe: safe)
        let t0 = CFAbsoluteTimeGetCurrent()

        Task { [weak self] in
            do {
                let raw = try await translator.translate(request) { partial in
                    // "<skip>" đang chạy dần thì không hiện lên.
                    if partial.trimmingCharacters(in: .whitespaces).hasPrefix("<") { return }
                    let shown = DialogueParser.compose(lines, translation: DialogueParser.unmask(partial, nameMap))
                    DispatchQueue.main.async { self?.showTranslation(shown) }
                }
                var result = DialogueParser.unmask(raw, nameMap)
                if nameMap.contains(where: { !raw.contains($0.token) }),
                   let retry = try? await translator.translate(fallback, onPartial: { _ in }) {
                    result = retry
                }
                let ms = Int((CFAbsoluteTimeGetCurrent() - t0) * 1000)
                let final = result
                await MainActor.run {
                    guard let self else { return }
                    if SubtitleQuality.isSkip(final) || SubtitleQuality.looksHallucinated(source: dialogue, result: final) {
                        // Model báo không phải phụ đề, hoặc tự bịa ra câu dài bất thường → không hiện, không đọc, không lưu.
                        self.skipped[TextNormalizer.normalize(dialogue)] = CFAbsoluteTimeGetCurrent()
                        self.showTranslation("")
                        self.statusText = "Bỏ qua chữ không phải phụ đề: \(dialogue.prefix(40))"
                        self.finishOne()
                        return
                    }
                    let shown = DialogueParser.compose(lines, translation: final)
                    self.cache.set(dialogue, final)
                    self.showTranslation(shown)
                    self.translateMs = ms
                    self.appendHistory(SubtitleLine(original: text, translated: shown, latencyMs: ms))
                    if self.speakTranslations { self.say(self.readSpeakerNames ? shown : final) }
                    self.statusText = "Dịch xong trong \(ms) ms"
                    self.finishOne()
                }
            } catch {
                await MainActor.run {
                    guard let self else { return }
                    self.statusText = "Lỗi dịch: \(error.localizedDescription)"
                    self.finishOne()
                }
            }
        }
    }

    private func finishOne() {
        translatingNow = false
        isTranslating = !pending.isEmpty
        pump()
    }

    private func appendHistory(_ line: SubtitleLine) {
        if let last = rawHistory.last, last.original == line.original { return }
        rawHistory.append(line)
        if rawHistory.count > 300 { rawHistory.removeFirst(rawHistory.count - 300) }
        let shown = wordFilter.map {
            SubtitleLine(original: $0.mask(line.original), translated: $0.mask(line.translated),
                         latencyMs: line.latencyMs, date: line.date)
        } ?? line
        history.append(shown)
        if history.count > 300 { history.removeFirst(history.count - 300) }
    }

    // MARK: - Hiển thị / đọc (đi qua bộ lọc từ vi phạm khi bật)

    private func showOriginal(_ text: String) {
        currentOriginal = wordFilter?.mask(text) ?? text
    }

    private func showTranslation(_ text: String) {
        currentTranslation = wordFilter?.mask(text) ?? text
    }

    private func say(_ text: String) {
        let spoken = wordFilter?.forSpeech(text) ?? text
        guard SubtitleQuality.isMeaningful(spoken) else { return }
        if let remote { remote.speak(spoken) } else { speaker.speak(spoken) }
    }
}
