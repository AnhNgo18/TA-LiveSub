import AVFoundation
import CoreAudio
import CoreVideo
import Foundation
import ImageIO

/// Chế độ "Máy ngoài" (port từ `talivesub/remote_backend.py` của bản Windows 3.0):
/// - `RemoteSession`: một kết nối luôn mở tới TA-LiveSub Server; mất kết nối thì tự nối lại mỗi 3 giây; đo phản hồi.
/// - `RemoteSpeaker`: hàng phát tiếng server gửi về, đúng thứ tự gửi đi. Server tạo giọng câu sau trong lúc câu trước
///   đang phát → tới lượt là có tiếng ngay (hết khoảng lặng). Giọng Apple và lúc mất kết nối thì đọc bằng `Speaker` của máy này.
/// - `RemoteOCR`: nhờ server quét chữ (tuỳ chọn); lỗi / chậm / mất kết nối → quét bằng Apple Vision trên máy này.
public final class RemoteSession {
    public enum State: Equatable { case off, connecting, connected, disconnected }

    public static let reconnectSeconds: Double = 3
    public static let infoEverySeconds: Double = 10

    public let app: String
    public let version: String
    /// Gọi từ luồng nền mỗi khi trạng thái / thông tin server đổi.
    public var onState: ((State) -> Void)?

    private let lock = NSLock()
    private let connecting = NSLock()   // luồng tự nối lại và nút Bắt đầu không mở hai kết nối cùng lúc
    private var _host = ""
    private var want = false
    private var client: RemoteClient?
    private var _welcome: [String: Any] = [:]
    private var _pingMs: Double?
    private var _lastError = ""
    private var _state: State = .off
    private let wake = NSCondition()
    private var woken = false

    public init(app: String, version: String) {
        self.app = app
        self.version = version
        let t = Thread { [weak self] in self?.loop() }
        t.name = "livesub.remote.session"
        t.start()
    }

    public var host: String { lock.lock(); defer { lock.unlock() }; return _host }
    public var welcome: [String: Any] { lock.lock(); defer { lock.unlock() }; return _welcome }
    public var pingMs: Double? { lock.lock(); defer { lock.unlock() }; return _pingMs }
    public var lastError: String { lock.lock(); defer { lock.unlock() }; return _lastError }
    public var state: State { lock.lock(); defer { lock.unlock() }; return _state }
    public var connected: Bool { lock.lock(); defer { lock.unlock() }; return client?.connected ?? false }

    // Thông tin server (từ welcome)
    public var serverVersion: String { welcome["version"] as? String ?? "" }
    public var serverHostName: String { welcome["host"] as? String ?? "" }
    public var features: [String] { welcome["features"] as? [String] ?? [] }
    public var translatorName: String { (welcome["translator"] as? [String: Any])?["name"] as? String ?? "" }
    public var translatorInfo: [String: Any] { welcome["translator"] as? [String: Any] ?? [:] }
    public var ocrInfo: [String: Any] { welcome["ocr"] as? [String: Any] ?? [:] }
    public func engineInfo(_ kind: String) -> [String: Any] {
        (welcome["engines"] as? [String: Any])?[kind] as? [String: Any] ?? [:]
    }
    /// Giọng server có cho loại giọng này: (id, tên, mô tả, nam?).
    public func voices(_ kind: String) -> [(id: String, name: String, detail: String, male: Bool)] {
        let e = engineInfo(kind)
        guard e["available"] as? Bool ?? true else { return [] }
        return (e["voices"] as? [[String: Any]] ?? []).compactMap { v in
            guard let id = v["id"] as? String else { return nil }
            return (id, v["name"] as? String ?? id, v["detail"] as? String ?? "", v["male"] as? Bool ?? false)
        }
    }

    /// Bật chế độ máy ngoài với địa chỉ `host` (nil / "" = tắt, ngắt kết nối).
    public func use(_ host: String?) {
        let h = (host ?? "").trimmingCharacters(in: .whitespaces)
        lock.lock()
        let changed = h != _host
        _host = h
        want = !h.isEmpty
        var dropped: RemoteClient?
        if changed || h.isEmpty { dropped = client; client = nil }
        if h.isEmpty { _state = .off }
        lock.unlock()
        dropped?.close()
        if h.isEmpty { onState?(.off) }
        poke()
    }

    /// Nối ngay (chặn luồng gọi). Lỗi → RemoteError có lời giải thích.
    @discardableResult
    public func connectNow(timeout: Double = 4) throws -> [String: Any] {
        connecting.lock(); defer { connecting.unlock() }
        lock.lock()
        if let c = client, c.connected { let w = _welcome; lock.unlock(); return w }
        let host = _host
        lock.unlock()
        guard !host.isEmpty else { throw RemoteError("Chưa nhập địa chỉ máy ngoài") }
        setState(.connecting)
        let c = RemoteClient(host: host, app: app, version: version)
        let w: [String: Any]
        do {
            w = try c.connect(timeout: timeout)
        } catch {
            lock.lock(); _lastError = error.localizedDescription; lock.unlock()
            setState(.disconnected)
            throw error
        }
        c.onDisconnect = { [weak self, weak c] _ in if let c { self?.lost(c) } }
        lock.lock()
        guard _host == host else {   // người dùng vừa đổi địa chỉ trong lúc đang nối
            lock.unlock()
            c.close()
            throw RemoteError("Đã đổi địa chỉ máy ngoài")
        }
        let old = client
        client = c
        _welcome = w
        _lastError = ""
        lock.unlock()
        old?.close()
        let ms = c.ping()
        lock.lock(); _pingMs = ms; lock.unlock()
        setState(.connected)
        return w
    }

    /// Chờ tới khi có kết nối (tối đa `timeout` giây). Trả true nếu đã kết nối.
    public func waitConnected(_ timeout: Double) -> Bool {
        let end = Date().addingTimeInterval(timeout)
        while Date() < end {
            if connected { return true }
            Thread.sleep(forTimeInterval: 0.1)
        }
        return connected
    }

    @discardableResult
    public func submit(_ job: [String: Any], handlers: RemoteJobHandlers) throws -> UInt32 {
        lock.lock(); let c = client; lock.unlock()
        guard let c else { throw RemoteError("Chưa kết nối máy ngoài") }
        return try c.submit(job, handlers: handlers)
    }

    public func cancel(_ jid: UInt32) {
        lock.lock(); let c = client; lock.unlock()
        c?.cancel(jid)
    }

    public func close() { use(nil) }

    private func setState(_ s: State) {
        lock.lock(); _state = s; lock.unlock()
        onState?(s)
    }

    private func lost(_ c: RemoteClient) {
        lock.lock()
        guard client === c else { lock.unlock(); return }
        client = nil
        _lastError = "Mất kết nối máy ngoài"
        lock.unlock()
        setState(.disconnected)
        poke()
    }

    private func poke() {
        wake.lock(); woken = true; wake.signal(); wake.unlock()
    }

    private func loop() {
        var lastInfo = CFAbsoluteTimeGetCurrent()
        while true {
            wake.lock()
            if !woken { _ = wake.wait(until: Date().addingTimeInterval(Self.reconnectSeconds)) }
            woken = false
            wake.unlock()
            lock.lock()
            let wanted = want, c = client, host = _host
            lock.unlock()
            guard wanted else { continue }
            guard let c, c.connected else {
                if (try? connectNow(timeout: 3)) != nil { lastInfo = CFAbsoluteTimeGetCurrent() }
                continue
            }
            guard let ms = c.ping(timeout: 3) else {
                c.close()   // không trả lời ping → coi như mất, vòng sau nối lại
                lost(c)
                continue
            }
            lock.lock(); _pingMs = ms; lock.unlock()
            if CFAbsoluteTimeGetCurrent() - lastInfo >= Self.infoEverySeconds {
                lastInfo = CFAbsoluteTimeGetCurrent()
                // Thông tin mới nhất (bộ dịch vừa đổi, giọng vừa cài…)
                if let info = RemoteDiscovery.probe(host, timeout: 2) {
                    lock.lock(); _welcome = info; lock.unlock()
                }
            }
            setState(.connected)
        }
    }
}

// MARK: - Hàng phát tiếng

/// Một câu chờ phát: âm thanh server gửi về dồn vào đây, luồng phát lấy ra theo thứ tự.
final class RemoteSlot {
    var jid: UInt32?
    let engine: String
    let speed: Float
    var chars: Int            // số ký tự câu sẽ đọc (để ước câu dài bao nhiêu giây); 0 = chưa biết
    var extraChars = 0        // tên người nói được đọc kèm
    var sr = 0
    var chunks: [Data] = []
    var buffered = 0          // số mẫu đang chờ phát
    var total = 0             // tổng số mẫu đã nhận
    var firstT = 0.0, lastT = 0.0
    var firstN = 0
    var ended = false         // server đã gửi hết (hoặc lỗi / bỏ qua / không có tiếng)
    var cancelled = false
    var lastIO = CFAbsoluteTimeGetCurrent()
    let cond = NSCondition()

    init(engine: String, speed: Float, chars: Int) {
        self.engine = engine
        self.speed = speed
        self.chars = chars
    }

    func push(_ pcm: Data) {
        let n = pcm.count / 2
        cond.lock()
        let now = CFAbsoluteTimeGetCurrent()
        if firstT == 0 { firstT = now; firstN = n }
        lastT = now
        chunks.append(pcm)
        buffered += n
        total += n
        lastIO = now
        cond.broadcast()
        cond.unlock()
    }

    /// Server tạo được bao nhiêu giây tiếng mỗi giây (≥ 1: nhanh hơn tốc độ đọc). nil: chưa đủ số liệu.
    func rate() -> Double? {
        let span = lastT - firstT
        guard sr > 0, span >= 0.5, Double(total - firstN) >= Double(sr) * 0.5 else { return nil }
        return Double(total - firstN) / Double(sr) / span
    }

    func touch() { cond.lock(); lastIO = CFAbsoluteTimeGetCurrent(); cond.unlock() }

    func end() {
        cond.lock(); ended = true; cond.broadcast(); cond.unlock()
    }
}

final class RemoteSlotHandlers: RemoteJobHandlers {
    let slot: RemoteSlot
    let text: RemoteJobHandlers?
    init(_ slot: RemoteSlot, text: RemoteJobHandlers? = nil) {
        self.slot = slot
        self.text = text
    }
    override func partial(_ t: String) { slot.touch(); text?.partial(t) }
    override func final(_ r: String, info: [String: Any]) {
        slot.cond.lock()
        slot.lastIO = CFAbsoluteTimeGetCurrent()
        slot.chars = r.count + slot.extraChars
        slot.cond.unlock()
        text?.final(r, info: info)
    }
    override func skip(_ reason: String) { text?.skip(reason) }
    override func audioStart(_ sr: Int) {
        slot.cond.lock(); slot.sr = sr; slot.lastIO = CFAbsoluteTimeGetCurrent(); slot.cond.unlock()
    }
    override func audio(_ pcm: Data) { slot.push(pcm) }
    override func audioEnd(_ info: [String: Any]) { slot.end() }
    override func error(_ m: String) { text?.error(m); slot.end() }
    override func done() { text?.done(); slot.end() }
}

/// Giống `Speaker` (speak / stop / isSpeaking / policy / baseSpeed / volume) nhưng giọng tạo trên máy ngoài.
/// Tốc độ đổi lúc phát bằng TimePitch (như giọng neural trên máy này), server luôn tạo tiếng ở ×1.
public final class RemoteSpeaker {
    public static let prebufferSeconds = 0.6      // giây tiếng tối thiểu gom sẵn trước khi phát một câu
    public static let maxPrebufferSeconds = 3.5
    public static let charsPerSecond = 15.0       // giọng tiếng Việt đọc ~15–17 ký tự/giây ở ×1
    public static let stallSeconds = 50.0         // server im lặng quá chừng này giữa một câu → bỏ câu đó

    public let session: RemoteSession
    /// Speaker của máy này: giọng Apple, hoặc khi mất kết nối.
    public let local: Speaker
    public var policy: BacklogPolicy = .speedUp
    public var baseSpeed: Float = 1
    public var volume: Float = 1
    public var maxBacklog = 3
    /// "piper" | "vieneu" (trên server) | "apple" (máy này).
    public var engine = "vieneu"
    public var voice: String?
    /// nil = không lọc từ; chuỗi = lọc từ vi phạm (kèm từ tự thêm) trước khi server đọc.
    public var filterCustom: String?

    private let cond = NSCondition()
    private var slots: [RemoteSlot] = []
    private var playing: RemoteSlot?
    private var rates: [String: Double] = ["piper": 1.0, "vieneu": 0.75]

    private let audio = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let pitch = AVAudioUnitTimePitch()
    private var format: AVAudioFormat?
    private let audioLock = NSLock()
    private var needsReset = false
    private var routeObserver: NSObjectProtocol?
    #if os(macOS)
    private var outputListener: AudioObjectPropertyListenerBlock?
    private static var defaultOutputAddress = AudioObjectPropertyAddress(
        mSelector: kAudioHardwarePropertyDefaultOutputDevice,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
    #endif

    public init(session: RemoteSession, local: Speaker) {
        self.session = session
        self.local = local
        audio.attach(player)
        audio.attach(pitch)
        // Đổi loa ↔ tai nghe: dựng lại đường phát ở câu sau (câu đang phát dở thì bị cắt, như giọng trên máy này).
        routeObserver = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: audio, queue: nil
        ) { [weak self] _ in self?.markReset() }
        #if os(macOS)
        let l: AudioObjectPropertyListenerBlock = { [weak self] _, _ in self?.markReset() }
        outputListener = l
        AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &Self.defaultOutputAddress,
                                            DispatchQueue.global(qos: .utility), l)
        #endif
        let t = Thread { [weak self] in self?.playLoop() }
        t.name = "livesub.remote.play"
        t.qualityOfService = .userInteractive
        t.start()
    }

    deinit {
        if let routeObserver { NotificationCenter.default.removeObserver(routeObserver) }
        #if os(macOS)
        if let outputListener {
            AudioObjectRemovePropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &Self.defaultOutputAddress,
                                                   DispatchQueue.global(qos: .utility), outputListener)
        }
        #endif
    }

    /// Giọng đang chọn chạy trên server và đang có kết nối.
    public var remoteVoice: Bool { (engine == "piper" || engine == "vieneu") && session.connected }

    public var isSpeaking: Bool {
        cond.lock()
        let busy = playing != nil || slots.contains { !$0.cancelled }
        cond.unlock()
        return busy || local.isSpeaking
    }

    // MARK: xếp câu

    /// Thoại dồn dập: nhanh dần theo số câu đang chờ (giống Speaker của máy này).
    private func nextSpeed() -> Float {
        cond.lock()
        let backlog = slots.filter { !$0.cancelled }.count + (playing != nil ? 1 : 0)
        cond.unlock()
        guard policy == .speedUp, backlog > 0 else { return baseSpeed }
        let catchUp = min(1 + 0.2 * Float(backlog), 1.6)
        return max(baseSpeed, min(baseSpeed * catchUp, Speaker.maxCatchUpSpeed))
    }

    private func newSlot(chars: Int) -> RemoteSlot {
        let slot = RemoteSlot(engine: engine, speed: nextSpeed(), chars: chars)
        cond.lock()
        switch policy {
        case .interrupt: cancelAllLocked()
        case .speedUp:
            let waiting = slots.filter { !$0.cancelled }
            for s in waiting.prefix(max(0, waiting.count - maxBacklog + 1)) { cancelLocked(s) }   // bỏ câu cũ nhất chưa phát
        case .queue: break
        }
        slots.append(slot)
        cond.broadcast()
        cond.unlock()
        return slot
    }

    /// Gửi việc "dịch rồi đọc": chữ dịch về `text`, tiếng vào hàng phát theo đúng thứ tự.
    /// Trả (mã việc, server có đọc không). Giọng Apple: server chỉ dịch, máy này tự đọc.
    public func submitPipeline(_ job: [String: Any], text: RemoteJobHandlers) throws -> (UInt32, Bool) {
        var job = job
        let speak = (job["speak"] as? Bool ?? false) && remoteVoice
        job["speak"] = speak
        job["kind"] = speak ? "pipeline" : "translate"
        job["engine"] = engine
        job["voice"] = voice.map { $0 as Any } ?? NSNull()
        job["speed"] = 1.0
        job["filter"] = filterCustom.map { ["custom": $0] as Any } ?? NSNull() as Any
        guard speak else { return (try session.submit(job, handlers: text), false) }
        let slot = newSlot(chars: 0)
        if job["read_names"] as? Bool == true, let lines = job["lines"] as? [[Any]] {
            slot.extraChars = lines.reduce(0) { $0 + (($1.first as? String)?.count ?? -2) + 2 }
        }
        do {
            slot.jid = try session.submit(job, handlers: RemoteSlotHandlers(slot, text: text))
        } catch {
            slot.end()
            throw error
        }
        return (slot.jid ?? 0, true)
    }

    /// Đọc một câu đã có chữ (Đọc sub, câu đã dịch trước đó, Nghe thử): chỉ nhờ máy ngoài đọc.
    public func speak(_ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        guard remoteVoice else { local.speak(t); return }
        let slot = newSlot(chars: t.count)
        let job = RemoteJobs.speak(text: t, filterCustom: filterCustom, engine: engine, voice: voice, speed: 1)
        do {
            slot.jid = try session.submit(job, handlers: RemoteSlotHandlers(slot))
        } catch {
            slot.end()
            local.speak(t)
        }
    }

    public func stop() {
        cond.lock()
        cancelAllLocked()
        cond.unlock()
        local.stop()
    }

    private func cancelLocked(_ s: RemoteSlot) {
        s.cond.lock()
        let was = s.cancelled, ended = s.ended
        s.cancelled = true
        s.cond.unlock()
        guard !was else { return }
        if let jid = s.jid, !ended { session.cancel(jid) }
        s.end()
    }

    private func cancelAllLocked() {
        for s in slots { cancelLocked(s) }
        if let p = playing { cancelLocked(p) }
        slots.removeAll()
    }

    // MARK: phát

    private func playLoop() {
        while true {
            cond.lock()
            while slots.isEmpty { cond.wait() }
            let slot = slots.removeFirst()
            if slot.cancelled { cond.unlock(); continue }
            playing = slot
            cond.unlock()
            play(slot)
            cond.lock()
            playing = nil
            cond.unlock()
            if let r = slot.rate(), slot.ended, !slot.cancelled, slot.total >= slot.sr {
                let old = rates[slot.engine] ?? r
                rates[slot.engine] = 0.5 * old + 0.5 * r
            }
        }
    }

    /// Số mẫu cần gom trước khi phát câu này để loa không cạn giữa câu (xem bản Windows).
    private func prebuffer(_ slot: RemoteSlot) -> Int {
        let sr = Double(slot.sr > 0 ? slot.sr : 24000)
        let r = slot.rate() ?? rates[slot.engine] ?? 1
        guard r < 1, slot.chars > 0 else { return Int(Self.prebufferSeconds * sr) }
        let d = Double(slot.chars) / (Self.charsPerSecond * max(0.5, Double(slot.speed)))
        let need = d * (1 - r) * 1.15 + 0.2
        return Int(min(Self.maxPrebufferSeconds, max(Self.prebufferSeconds, need)) * sr)
    }

    private func play(_ slot: RemoteSlot) {
        var started = false
        var scheduledFrames = 0
        var sr = 0
        var playStart = CFAbsoluteTimeGetCurrent()
        var lastDone = DispatchSemaphore(value: 0)
        while true {
            slot.cond.lock()
            // Chờ gom đủ tiếng (hoặc câu đã xong) rồi mới phát, để loa không bị cạn giữa câu.
            while !slot.cancelled && !slot.ended && slot.buffered < (started ? 1 : max(1, prebuffer(slot))) {
                _ = slot.cond.wait(until: Date().addingTimeInterval(0.5))
                if CFAbsoluteTimeGetCurrent() - slot.lastIO > Self.stallSeconds {
                    slot.cancelled = true   // server im quá lâu: bỏ câu này, báo server thôi làm
                    if let jid = slot.jid { session.cancel(jid) }
                }
            }
            let cancelled = slot.cancelled, ended = slot.ended
            let data = slot.chunks
            slot.chunks.removeAll()
            slot.buffered = 0
            sr = slot.sr
            slot.cond.unlock()
            if cancelled { stopPlayer(); return }
            if data.isEmpty {
                if ended { break }
                continue
            }
            guard sr > 0, let f = prepare(sampleRate: Double(sr)) else { continue }
            var pcm = Data()
            for d in data { pcm.append(d) }
            guard let buf = Self.buffer(pcm, format: f) else { continue }
            let sem = DispatchSemaphore(value: 0)
            lastDone = sem
            audioLock.lock()
            pitch.rate = slot.speed
            player.volume = volume
            player.scheduleBuffer(buf, completionCallbackType: .dataPlayedBack) { _ in sem.signal() }
            if !started { playStart = CFAbsoluteTimeGetCurrent() }
            if !player.isPlaying { player.play() }
            audioLock.unlock()
            scheduledFrames += Int(buf.frameLength)
            started = true
        }
        guard started, sr > 0 else { return }
        // Chờ phát hết khối cuối (bấm Dừng / ngắt câu cũ thì dừng ngay). Phòng hờ hệ thống không báo xong.
        let seconds = Double(scheduledFrames) / Double(sr) / Double(max(slot.speed, 0.5))
        let deadline = playStart + seconds + 2
        while lastDone.wait(timeout: .now() + 0.1) == .timedOut {
            slot.cond.lock(); let c = slot.cancelled; slot.cond.unlock()
            if c { stopPlayer(); return }
            if CFAbsoluteTimeGetCurrent() > deadline { stopPlayer(); return }
        }
    }

    private func markReset() {
        audioLock.lock(); needsReset = true; audioLock.unlock()
    }

    private func stopPlayer() {
        audioLock.lock()
        player.stop()
        audioLock.unlock()
    }

    private func prepare(sampleRate: Double) -> AVAudioFormat? {
        audioLock.lock(); defer { audioLock.unlock() }
        if needsReset {
            needsReset = false
            player.stop()
            audio.stop()
            format = nil
            #if os(macOS)
            var id = AudioDeviceID(0)
            var size = UInt32(MemoryLayout<AudioDeviceID>.size)
            if AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &Self.defaultOutputAddress, 0, nil,
                                          &size, &id) == noErr, id != 0 {
                try? audio.outputNode.auAudioUnit.setDeviceID(id)
            }
            #endif
        }
        if format?.sampleRate != sampleRate {
            player.stop()
            audio.stop()
            format = AVAudioFormat(standardFormatWithSampleRate: sampleRate, channels: 1)
            guard let f = format else { return nil }
            audio.disconnectNodeOutput(player)
            audio.disconnectNodeOutput(pitch)
            audio.connect(player, to: pitch, format: f)
            audio.connect(pitch, to: audio.mainMixerNode, format: f)
        }
        if !audio.isRunning { try? audio.start() }
        return format
    }

    private static func buffer(_ pcm: Data, format: AVAudioFormat) -> AVAudioPCMBuffer? {
        let frames = pcm.count / 2
        guard frames > 0, let buf = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames)) else { return nil }
        buf.frameLength = AVAudioFrameCount(frames)
        let dst = buf.floatChannelData![0]
        pcm.withUnsafeBytes { raw in
            let src = raw.bindMemory(to: Int16.self)
            for i in 0..<frames { dst[i] = Float(Int16(littleEndian: src[i])) / 32768 }
        }
        return buf
    }
}

// MARK: - Quét chữ trên máy ngoài

/// Nhờ server quét chữ: máy này chỉ cắt vùng phụ đề gửi ảnh PNG đi; server chạy RapidOCR (ưu tiên card đồ hoạ).
/// Tắt, mất kết nối, server chưa có bộ quét, lỗi hay chậm quá 2 giây → trả nil để quét bằng Apple Vision trên máy này.
/// Chữ tiếng Việt ("Đọc sub") luôn quét trên máy này: Apple Vision đọc dấu tốt hơn bộ quét của server.
public final class RemoteOCR {
    public static let timeout: Double = 2
    public static let retrySeconds: Double = 5

    public let session: RemoteSession
    public var enabled = false
    /// Lần quét gần nhất chạy trên máy ngoài?
    public private(set) var lastRemote = false
    private var readyHost = ""
    private var warming = false
    private var retryAt = 0.0
    private let lock = NSLock()

    public init(session: RemoteSession) { self.session = session }

    final class Reply: RemoteJobHandlers {
        let sem = DispatchSemaphore(value: 0)
        var info: [String: Any]?
        override func final(_ r: String, info: [String: Any]) { self.info = info; sem.signal() }
        override func error(_ m: String) { sem.signal() }
        override func done() { sem.signal() }
    }

    public var serverHasOCR: Bool { session.ocrInfo["available"] as? Bool ?? false }

    /// Nhờ server nạp sẵn bộ quét (lần đầu mất vài giây; trong lúc đó quét trên máy này).
    public func warm() {
        lock.lock()
        guard enabled, session.connected, !warming, serverHasOCR else { lock.unlock(); return }
        warming = true
        let host = session.host
        lock.unlock()
        DispatchQueue.global(qos: .utility).async { [self] in
            let r = Reply()
            if (try? session.submit(["kind": "ocr", "op": "warm"], handlers: r)) != nil,
               r.sem.wait(timeout: .now() + 90) == .success, r.info != nil {
                lock.lock(); readyHost = host; lock.unlock()
            }
            lock.lock(); warming = false; lock.unlock()
        }
    }

    private func usable() -> Bool {
        guard enabled, session.connected, serverHasOCR else { return false }
        lock.lock()
        let ready = readyHost == session.host, retry = retryAt
        lock.unlock()
        if !ready { warm(); return false }
        return CFAbsoluteTimeGetCurrent() >= retry
    }

    private func call(_ op: String, png: Data, extra: [String: Any] = [:]) -> [String: Any]? {
        var job: [String: Any] = ["kind": "ocr", "op": op, "png": png.base64EncodedString()]
        for (k, v) in extra { job[k] = v }
        let r = Reply()
        guard let jid = try? session.submit(job, handlers: r) else { return nil }
        if r.sem.wait(timeout: .now() + Self.timeout) == .timedOut || r.info == nil {
            session.cancel(jid)
            lock.lock(); retryAt = CFAbsoluteTimeGetCurrent() + Self.retrySeconds; lock.unlock()
            return nil
        }
        return r.info
    }

    /// Đọc chữ trong vùng quét. nil = không dùng được máy ngoài lần này (quét trên máy này).
    public func recognize(_ pb: CVPixelBuffer, roi: CGRect, language: SourceLanguage, centerOnly: Bool) -> String? {
        guard usable() else { lastRemote = false; return nil }
        let w = Double(CVPixelBufferGetWidth(pb)), h = Double(CVPixelBufferGetHeight(pb))
        let r = roi.standardized.intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        guard r.width > 0.01, r.height > 0.01 else { return "" }
        let rect = CGRect(x: r.minX * w, y: r.minY * h, width: r.width * w, height: r.height * h).integral
        let step = rect.width > 1600 ? 2 : 1          // màn 2K/4K: thu nhỏ cho nhanh, chữ phụ đề vẫn đủ to
        guard let png = Self.png(pb, rect: rect, step: step),
              let out = call("rec", png: png, extra: ["lang": language.rawValue, "centered": centerOnly]) else {
            lastRemote = false
            return nil
        }
        lastRemote = true
        return out["result"] as? String ?? ""
    }

    /// Dò vị trí dòng chữ ở phần dưới khung hình (vùng quét tự động). nil = quét trên máy này.
    public func detectLines(_ pb: CVPixelBuffer, searchTop: Double) -> (boxes: [CGRect], width: Double, height: Double)? {
        guard usable() else { return nil }
        let w = Double(CVPixelBufferGetWidth(pb)), h = Double(CVPixelBufferGetHeight(pb))
        let y0 = (h * searchTop).rounded(.down)
        let step = w > 1600 ? 2 : 1
        guard let png = Self.png(pb, rect: CGRect(x: 0, y: y0, width: w, height: h - y0), step: step),
              let out = call("det", png: png) else { return nil }
        let polys = out["boxes"] as? [[[Double]]] ?? []
        let boxes = polys.compactMap { pts -> CGRect? in
            let xs = pts.compactMap { $0.first }, ys = pts.compactMap { $0.count > 1 ? $0[1] : nil }
            guard let x0 = xs.min(), let x1 = xs.max(), let ya = ys.min(), let yb = ys.max() else { return nil }
            let s = Double(step)
            return CGRect(x: x0 * s / w, y: (y0 + ya * s) / h, width: (x1 - x0) * s / w, height: (yb - ya) * s / h)
        }
        return (boxes, w, h)
    }

    /// Cắt `rect` (pixel, gốc trên trái) từ khung hình BGRA, thu nhỏ theo `step`, ghi PNG 3 kênh.
    /// Server (OpenCV) đọc PNG theo thứ tự BGR nhưng chờ ảnh RGB như app Windows gửi → ghi byte B,G,R vào chỗ R,G,B.
    static func png(_ pb: CVPixelBuffer, rect: CGRect, step: Int) -> Data? {
        guard CVPixelBufferGetPixelFormatType(pb) == kCVPixelFormatType_32BGRA else { return nil }
        CVPixelBufferLockBaseAddress(pb, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pb, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(pb) else { return nil }
        let bpr = CVPixelBufferGetBytesPerRow(pb)
        let fw = CVPixelBufferGetWidth(pb), fh = CVPixelBufferGetHeight(pb)
        let x0 = max(0, Int(rect.minX)), y0 = max(0, Int(rect.minY))
        let x1 = min(fw, Int(rect.maxX)), y1 = min(fh, Int(rect.maxY))
        let ow = (x1 - x0 + step - 1) / step, oh = (y1 - y0 + step - 1) / step
        guard ow > 4, oh > 4 else { return nil }
        var rgb = Data(count: ow * oh * 3)
        rgb.withUnsafeMutableBytes { dstRaw in
            let dst = dstRaw.bindMemory(to: UInt8.self)
            let src = base.assumingMemoryBound(to: UInt8.self)
            var o = 0
            for oy in 0..<oh {
                let row = src + (y0 + oy * step) * bpr
                for ox in 0..<ow {
                    let p = row + (x0 + ox * step) * 4
                    dst[o] = p[0]; dst[o + 1] = p[1]; dst[o + 2] = p[2]   // B, G, R
                    o += 3
                }
            }
        }
        guard let provider = CGDataProvider(data: rgb as CFData),
              let img = CGImage(width: ow, height: oh, bitsPerComponent: 8, bitsPerPixel: 24, bytesPerRow: ow * 3,
                                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGBitmapInfo(rawValue: 0),
                                provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)
        else { return nil }
        let out = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(out as CFMutableData, "public.png" as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dest, img, nil)
        guard CGImageDestinationFinalize(dest) else { return nil }
        return out as Data
    }
}
