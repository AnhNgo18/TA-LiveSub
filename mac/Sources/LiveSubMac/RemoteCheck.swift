#if canImport(LiveSubCore)
import LiveSubCore
#endif
import CoreText
import CoreVideo
import Foundation

/// `LiveSub --remotecheck [IP]`: thử nói chuyện với TA-LiveSub Server không cần giao diện (để kiểm tra qua SSH).
/// Không có IP thì tự dò trong mạng nhà. In kết quả rồi thoát.
enum RemoteCheck {
    final class Collect: RemoteJobHandlers {
        let finished = DispatchSemaphore(value: 0)
        var partials = 0, sampleRate = 0, bytes = 0
        var result: String?, skipped: String?, failure: String?
        var firstAudio: Double?
        let t0 = CFAbsoluteTimeGetCurrent()
        override func partial(_ text: String) { partials += 1 }
        override func final(_ r: String, info: [String: Any]) { result = r }
        override func skip(_ reason: String) { skipped = reason }
        override func audioStart(_ sr: Int) { sampleRate = sr }
        override func audio(_ pcm: Data) {
            if firstAudio == nil { firstAudio = CFAbsoluteTimeGetCurrent() - t0 }
            bytes += pcm.count
        }
        override func error(_ m: String) { failure = m }
        override func done() { finished.signal() }
        var ms: Int { Int((CFAbsoluteTimeGetCurrent() - t0) * 1000) }
        var audioText: String {
            guard sampleRate > 0 else { return "không có tiếng" }
            let secs = Double(bytes / 2) / Double(sampleRate)
            return String(format: "%d Hz, %.1f s tiếng, tiếng đầu sau %d ms", sampleRate, secs,
                          Int((firstAudio ?? 0) * 1000))
        }
    }

    static func run(_ args: [String]) -> Never {
        setvbuf(stdout, nil, _IOLBF, 0)
        var host = args.first ?? ""
        if host.isEmpty {
            print("Đang dò TA-LiveSub Server trong mạng nhà… (IP máy này: \(RemoteDiscovery.localIPv4()))")
            let t = CFAbsoluteTimeGetCurrent()
            let found = RemoteDiscovery.scan()
            print("Dò xong sau \(Int((CFAbsoluteTimeGetCurrent() - t) * 1000)) ms: \(found.map { "\($0.ip) (\($0.info["host"] ?? "?"))" })")
            guard let f = found.first(where: { $0.ip != "127.0.0.1" }) ?? found.first else { print("Không thấy server"); exit(1) }
            host = f.ip
        }
        let c = RemoteClient(host: host, app: "TA-LiveSub", version: "remotecheck")
        do {
            let w = try c.connect()
            print("Đã kết nối \(host): \(w["server"] ?? "") \(w["version"] ?? "") · máy \(w["host"] ?? "")")
            print("  features: \(w["features"] ?? "")")
            print("  bộ dịch: \((w["translator"] as? [String: Any])?["name"] ?? "")")
            for (k, v) in (w["engines"] as? [String: Any]) ?? [:] {
                let e = v as? [String: Any] ?? [:]
                print("  giọng \(k): available=\(e["available"] ?? "") workers=\(e["workers"] ?? "") số giọng=\((e["voices"] as? [Any])?.count ?? 0)")
            }
        } catch {
            print("LỖI: \(error.localizedDescription)")
            exit(1)
        }
        print("Ping: \(c.ping().map { String(format: "%.1f ms", $0) } ?? "không trả lời")")

        func run(_ title: String, _ job: [String: Any], timeout: Double = 60) -> Collect {
            let h = Collect()
            do { try c.submit(job, handlers: h) } catch { print("\(title): LỖI gửi \(error.localizedDescription)"); return h }
            if h.finished.wait(timeout: .now() + timeout) == .timedOut { print("\(title): quá \(Int(timeout)) s") }
            var line = "\(title): \(h.ms) ms"
            if let r = h.result { line += " · \"\(r)\" (\(h.partials) lần hiện dần)" }
            if let s = h.skipped { line += " · bỏ qua (\(s))" }
            if let e = h.failure { line += " · lỗi: \(e)" }
            if job["kind"] as? String != "translate" { line += " · \(h.audioText)" }
            print(line)
            return h
        }

        _ = run("Dịch", RemoteJobs.pipeline(text: "Price: Soap, get the missiles. Gaz, with me.", language: .english,
                                            names: ["Soap", "Gaz"], speak: false))
        _ = run("Dịch rác", RemoteJobs.pipeline(text: "[Music]", language: .english, speak: false))
        _ = run("Dịch tiếng Nhật", RemoteJobs.pipeline(text: "次の任務の準備はできた？", language: .japanese, speak: false))
        for engine in ["vieneu", "piper"] {
            _ = run("Dịch + đọc (\(engine))", RemoteJobs.pipeline(text: "We need to leave before the storm hits the city.",
                                                                 language: .english, engine: engine))
            _ = run("Chỉ đọc (\(engine))", RemoteJobs.speak(text: "Xin chào, đây là giọng đọc từ máy ngoài.", engine: engine))
        }
        // Huỷ giữa chừng
        let h = Collect()
        if let jid = try? c.submit(RemoteJobs.speak(text: String(repeating: "Đây là một câu rất dài để thử huỷ. ", count: 8)), handlers: h) {
            Thread.sleep(forTimeInterval: 0.3)
            c.cancel(jid)
            let r = h.finished.wait(timeout: .now() + 20)
            print("Huỷ: \(r == .success ? "server dừng sau \(h.ms) ms" : "server không dừng") · \(h.audioText)")
        }
        c.close()
        sessionChecks(host)
        print("Xong.")
        exit(0)
    }

    /// Thử RemoteSession (kết nối luôn mở), RemoteSpeaker (hàng phát, âm lượng 0 để không phát ra loa) và RemoteOCR.
    static func sessionChecks(_ host: String) {
        let session = RemoteSession(app: "TA-LiveSub", version: "remotecheck")
        session.use(host)
        guard session.waitConnected(8) else { print("Session: không kết nối được (\(session.lastError))"); return }
        print("Session: đã kết nối, ping \(session.pingMs.map { String(format: "%.1f ms", $0) } ?? "?"), "
              + "giọng vieneu: \(session.voices("vieneu").count), piper: \(session.voices("piper").count), "
              + "OCR server: \(session.ocrInfo)")
        let sp = RemoteSpeaker(session: session, local: Speaker(backend: AppleSpeechBackend()))
        sp.volume = 0
        sp.engine = "vieneu"
        sp.voice = session.voices("vieneu").first?.id
        let t0 = CFAbsoluteTimeGetCurrent()
        for s in ["Câu thứ nhất, đọc thử từ máy ngoài.", "Câu thứ hai nối tiếp ngay sau.", "Câu thứ ba là câu cuối."] {
            sp.speak(s)
        }
        var started: Double?
        while CFAbsoluteTimeGetCurrent() - t0 < 40 {
            if started == nil, sp.isSpeaking { started = CFAbsoluteTimeGetCurrent() - t0 }
            Thread.sleep(forTimeInterval: 0.05)
            if !sp.isSpeaking, CFAbsoluteTimeGetCurrent() - t0 > 2 { break }
        }
        print(String(format: "Hàng phát 3 câu (VieNeu): phát xong sau %.1f s", CFAbsoluteTimeGetCurrent() - t0))
        // Ngắt: bấm Dừng giữa chừng phải im ngay
        sp.speak("Câu này sẽ bị dừng giữa chừng để thử nút Dừng của app.")
        Thread.sleep(forTimeInterval: 2.5)
        sp.stop()
        Thread.sleep(forTimeInterval: 0.3)
        print("Dừng giữa chừng: \(sp.isSpeaking ? "VẪN CÒN PHÁT" : "đã im")")

        // OCR: vẽ phụ đề lên khung hình 1920×1080 rồi nhờ server đọc
        let ocr = RemoteOCR(session: session)
        ocr.enabled = true
        guard let pb = testFrame("Where is the key to the old house?") else { print("OCR: không tạo được khung hình"); return }
        ocr.warm()
        var text: String?
        let w0 = CFAbsoluteTimeGetCurrent()
        while text == nil, CFAbsoluteTimeGetCurrent() - w0 < 60 {
            text = ocr.recognize(pb, roi: CGRect(x: 0.1, y: 0.75, width: 0.8, height: 0.2), language: .english, centerOnly: false)
            if text == nil { Thread.sleep(forTimeInterval: 0.5) }
        }
        let r0 = CFAbsoluteTimeGetCurrent()
        let again = ocr.recognize(pb, roi: CGRect(x: 0.1, y: 0.75, width: 0.8, height: 0.2), language: .english, centerOnly: true)
        print("OCR máy ngoài: \"\(text ?? "nil")\" · lần sau \(Int((CFAbsoluteTimeGetCurrent() - r0) * 1000)) ms: \"\(again ?? "nil")\"")
        if let d = ocr.detectLines(pb, searchTop: SubtitleLocator.searchTop) {
            print("Dò dòng chữ máy ngoài: \(d.boxes.map { String(format: "(%.2f,%.2f %.2f×%.2f)", $0.minX, $0.minY, $0.width, $0.height) })")
        }
        session.close()
    }

    /// `LiveSub --enginecheck IP`: chạy TranslatorEngine ở chế độ máy ngoài với vài câu phụ đề giả (âm lượng 0).
    static func engineCheck(_ host: String) -> Never {
        setvbuf(stdout, nil, _IOLBF, 0)
        func spin(_ s: Double) { RunLoop.main.run(until: Date().addingTimeInterval(s)) }
        let session = RemoteSession(app: "TA-LiveSub", version: "enginecheck")
        session.use(host)
        guard session.waitConnected(8) else { print("Không kết nối được"); exit(1) }
        let engine = TranslatorEngine()
        let sp = RemoteSpeaker(session: session, local: engine.speaker)
        sp.volume = 0
        sp.engine = "vieneu"
        sp.voice = session.voices("vieneu").first?.id
        engine.remote = sp
        engine.speakTranslations = true
        engine.fallbackTranslator = nil
        engine.start(mode: .ocr, language: .english, translator: nil, ocrInterval: 0.4, stableFrames: 2,
                     roi: CGRect(x: 0, y: 0, width: 1, height: 1), contextLines: 3)
        let lines = ["Price: Soap, get the missiles.", "Gaz, with me. We move on my mark.",
                     "SCORE 1200", "Valeria: You think you can just walk in here?", "Price: Soap, get the missiles."]
        let t0 = CFAbsoluteTimeGetCurrent()
        for l in lines {
            engine.feedTextForTesting(l)
            spin(0.8)
            print(String(format: "%.1fs  trạng thái: %@", CFAbsoluteTimeGetCurrent() - t0, engine.statusText))
        }
        while CFAbsoluteTimeGetCurrent() - t0 < 40 {
            spin(0.2)
            if !engine.isTranslating && !sp.isSpeaking { break }
        }
        print(String(format: "Xong sau %.1f s. Lịch sử:", CFAbsoluteTimeGetCurrent() - t0))
        for h in engine.history { print("  [\(h.latencyMs) ms] \(h.original.replacingOccurrences(of: "\n", with: " / ")) → \(h.translated.replacingOccurrences(of: "\n", with: " / "))") }
        // Mất kết nối giữa chừng: không có model trên máy này → báo rõ, không treo
        session.use("192.0.2.1")   // địa chỉ dành cho tài liệu: chắc chắn không có máy nào
        spin(0.5)
        engine.feedTextForTesting("This line is sent while the server is gone.")
        spin(2)
        print("Khi mất kết nối: \(engine.statusText)")
        engine.stop()
        exit(0)
    }

    /// Khung hình BGRA đen có một dòng chữ trắng ở dưới (giống phụ đề).
    static func testFrame(_ text: String) -> CVPixelBuffer? {
        var pb: CVPixelBuffer?
        CVPixelBufferCreate(nil, 1920, 1080, kCVPixelFormatType_32BGRA,
                            [kCVPixelBufferCGImageCompatibilityKey: true] as CFDictionary, &pb)
        guard let pb else { return nil }
        CVPixelBufferLockBaseAddress(pb, [])
        defer { CVPixelBufferUnlockBaseAddress(pb, []) }
        guard let ctx = CGContext(data: CVPixelBufferGetBaseAddress(pb), width: 1920, height: 1080, bitsPerComponent: 8,
                                  bytesPerRow: CVPixelBufferGetBytesPerRow(pb), space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
        else { return nil }
        ctx.setFillColor(CGColor(red: 0.1, green: 0.15, blue: 0.3, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: 1920, height: 1080))
        let font = CTFontCreateWithName("Helvetica-Bold" as CFString, 48, nil)
        let attr = NSAttributedString(string: text, attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): font,
            NSAttributedString.Key(kCTForegroundColorAttributeName as String): CGColor(red: 1, green: 1, blue: 1, alpha: 1)])
        let line = CTLineCreateWithAttributedString(attr)
        let width = CTLineGetTypographicBounds(line, nil, nil, nil)
        ctx.textPosition = CGPoint(x: (1920 - width) / 2, y: 120)   // gốc dưới trái → gần đáy khung hình
        CTLineDraw(line, ctx)
        return pb
    }
}
