import CoreGraphics
import CoreImage
import ImageIO
import CoreVideo
import Foundation
import Vision

public enum TextNormalizer {
    public static func normalize(_ s: String) -> String {
        s.lowercased()
            .components(separatedBy: .whitespacesAndNewlines)
            .filter { !$0.isEmpty }
            .joined(separator: " ")
    }

    /// Độ giống nhau 0...1 dựa trên khoảng cách Levenshtein.
    public static func similarity(_ a: String, _ b: String) -> Double {
        if a == b { return 1 }
        let x = Array(a), y = Array(b)
        if x.isEmpty || y.isEmpty { return 0 }
        var prev = Array(0...y.count)
        var cur = [Int](repeating: 0, count: y.count + 1)
        for i in 1...x.count {
            cur[0] = i
            for j in 1...y.count {
                let cost = x[i - 1] == y[j - 1] ? 0 : 1
                cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            }
            swap(&prev, &cur)
        }
        let dist = prev[y.count]
        return 1 - Double(dist) / Double(max(x.count, y.count))
    }
}

/// OCR bằng Apple Vision (chạy trên Neural Engine, có cả trên iPhone).
public final class OCREngine {
    public init() {}

    /// - Parameter roi: vùng cần quét, toạ độ chuẩn hoá 0...1, gốc ở GÓC TRÊN TRÁI.
    /// - Parameter languages: mã ngôn ngữ cho Vision (mặc định theo ngôn ngữ gốc; "Đọc sub" thêm "vi-VT").
    /// - Parameter centerOnly: vùng quét tự động — bỏ dòng nằm lệch hẳn sang một bên (chữ HUD lọt vào vùng quét).
    public func recognize(_ pixelBuffer: CVPixelBuffer, roi: CGRect, language: SourceLanguage,
                          languages: [String]? = nil, centerOnly: Bool = false) throws -> String {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = languages ?? language.visionLanguages
        request.usesLanguageCorrection = true
        // Tự cắt vùng cần quét (CIImage có gốc ở góc dưới trái) và ép ảnh về đục hoàn toàn:
        // khung hình từ ScreenCaptureKit có kênh alpha khiến Vision đọc như ảnh trống.
        var image = CIImage(cvPixelBuffer: pixelBuffer)
        let w = image.extent.width, h = image.extent.height
        let r = roi.standardized.intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        if r.width > 0.01, r.height > 0.01 {
            let crop = CGRect(x: r.minX * w, y: (1 - r.maxY) * h, width: r.width * w, height: r.height * h).integral
            image = image.cropped(to: crop).transformed(by: CGAffineTransform(translationX: -crop.minX, y: -crop.minY))
        }
        // Vision tự xoay nhầm và đọc ngược chữ trên ảnh cắt độ phân giải cao:
        // thu nhỏ để cạnh dài nhất ≤ 1024 px (vừa đúng vừa nhanh hơn ~5 lần).
        let longest = max(image.extent.width, image.extent.height)
        if longest > 1024 {
            let k = 1024 / longest
            image = image.transformed(by: CGAffineTransform(scaleX: k, y: k))
        }
        image = image.settingAlphaOne(in: image.extent)
        if let dump = ProcessInfo.processInfo.environment["LIVESUB_OCRDUMP"] {
            let ctx = CIContext()
            if let cg = ctx.createCGImage(image, from: image.extent),
               let d = CGImageDestinationCreateWithURL(URL(fileURLWithPath: dump + ".png") as CFURL, "public.png" as CFString, 1, nil) {
                CGImageDestinationAddImage(d, cg, nil); CGImageDestinationFinalize(d)
            }
            let info = "roi=\(roi) full=\(w)x\(h) crop=\(image.extent) fmt=\(CVPixelBufferGetPixelFormatType(pixelBuffer))\n"
            try? info.write(toFile: dump + ".txt", atomically: true, encoding: .utf8)
        }
        let handler = VNImageRequestHandler(ciImage: image, orientation: .up, options: [:])
        try handler.perform([request])

        let observations = (request.results ?? [])
            .filter { ($0.topCandidates(1).first?.confidence ?? 0) > 0.3 }
            // Phụ đề luôn căn giữa: dòng có tâm lệch quá 0,3 bề rộng vùng quét (mà không vắt qua giữa) là chữ HUD.
            .filter { o in
                guard centerOnly else { return true }
                let b = o.boundingBox
                return abs(b.midX - 0.5) <= 0.3 || (b.minX < 0.4 && b.maxX > 0.6)
            }
            // Trên xuống dưới, trái sang phải.
            .sorted {
                if abs($0.boundingBox.midY - $1.boundingBox.midY) > 0.02 { return $0.boundingBox.midY > $1.boundingBox.midY }
                return $0.boundingBox.minX < $1.boundingBox.minX
            }
        let lines = observations.compactMap { $0.topCandidates(1).first?.string }
        // Giữ ngắt dòng: dòng nào bắt đầu bằng "Tên:" thì tách được tên người nói (DialogueParser).
        return lines.joined(separator: "\n")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Dò nhanh vị trí các dòng chữ ở phần dưới màn hình (không cần đọc nội dung), cho vùng quét tự động.
    /// Trả về khung từng dòng, chuẩn hoá theo cả khung hình (gốc trên trái), kèm kích thước khung hình (pixel).
    public func detectLines(_ pixelBuffer: CVPixelBuffer, searchTop: Double) -> (boxes: [CGRect], width: Double, height: Double) {
        var image = CIImage(cvPixelBuffer: pixelBuffer)
        let w = image.extent.width, h = image.extent.height
        guard w > 0, h > 0 else { return ([], 0, 0) }
        let part = 1 - searchTop
        image = image.cropped(to: CGRect(x: 0, y: 0, width: w, height: (part * h).rounded(.down)))
        let longest = max(image.extent.width, image.extent.height)
        if longest > 1024 {
            let k = 1024 / longest
            image = image.transformed(by: CGAffineTransform(scaleX: k, y: k))
        }
        image = image.settingAlphaOne(in: image.extent)
        func run(_ level: VNRequestTextRecognitionLevel) -> [VNRecognizedTextObservation]? {
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = level
            request.usesLanguageCorrection = false
            let handler = VNImageRequestHandler(ciImage: image, orientation: .up, options: [:])
            guard (try? handler.perform([request])) != nil else { return nil }
            return request.results
        }
        let found = run(.fast) ?? run(.accurate) ?? []
        // Khung của Vision chuẩn hoá theo ảnh đã cắt, gốc dưới trái → đổi về cả khung hình, gốc trên trái.
        let boxes = found.map { o -> CGRect in
            let b = o.boundingBox
            return CGRect(x: b.minX, y: searchTop + (1 - b.maxY) * part, width: b.width, height: b.height * part)
        }
        return (boxes, Double(w), Double(h))
    }
}

/// Chỉ cho chữ đi dịch khi nó đã đứng yên đủ số lần quét
/// (tránh dịch dở dang khi game hiện chữ kiểu đánh máy) và chưa từng được đọc khi nó còn trên màn hình.
///
/// Xét "đứng yên" theo TỪNG DÒNG (từ 0.2.0). Trước đây xét cả khối chữ: phụ đề 2 dòng mà OCR lúc đọc được
/// cả 2 dòng, lúc rớt 1 dòng (nền sáng, chữ mờ) thì khối chữ đổi liên tục → không bao giờ "đứng yên"
/// → cả câu dài bị bỏ qua. Giờ mỗi dòng tự đếm; vắng đúng 1 lần quét vẫn giữ số đếm.
///
/// Chống đọc lặp: nhớ từng dòng đã đọc kèm lần cuối còn thấy nó. Chữ đứng yên lâu mà OCR đọc chập chờn
/// (thiếu dấu câu, sai một chữ, mất một dòng, gộp/tách dòng, nháy tắt trong chốc lát) vẫn bị coi là câu cũ.
/// Chỉ khi câu đã biến mất quá `memorySeconds` rồi hiện lại thì mới đọc lại.
public final class TextStabilizer {
    public var requiredStableFrames: Int
    /// Câu đã đọc mà khuất khỏi màn hình lâu hơn ngần này giây thì được quên (hiện lại sẽ đọc lại).
    public var memorySeconds: Double = 8
    /// Khi cần ≥ 2 lần giống nhau, dòng còn phải đứng yên tối thiểu chừng này giây: quét càng nhanh thì 2 lần quét
    /// càng sát nhau, phụ đề kiểu gõ chữ dễ bị coi là đứng yên → đọc từng mẩu "We… We have…".
    public static let minStableSeconds: Double = 0.25
    /// Hai lần đọc của cùng một dòng (khoá đã bỏ dấu) giống nhau chừng này là cùng dòng.
    static let lineMatch: Double = 0.85
    /// Dòng đã sẵn sàng chờ thêm tối đa chừng này lần quét để đọc chung với dòng còn lại của phụ đề.
    static let siblingWaitScans = 2

    /// Dòng đang thấy trên màn hình.
    private final class Tracked {
        var key: String
        var count: Int        // số lần thấy
        let since: Double     // thấy từ lúc
        var lastScan: Int
        var text: String      // chữ gần nhất
        var pos: Double       // vị trí trên → dưới, 0…1
        init(key: String, count: Int, since: Double, lastScan: Int, text: String, pos: Double) {
            self.key = key; self.count = count; self.since = since; self.lastScan = lastScan; self.text = text; self.pos = pos
        }
    }
    private var lines: [Tracked] = []
    private var scan = 0
    private var recent: [(key: String, seen: Double)] = []

    public init(requiredStableFrames: Int = 2) { self.requiredStableFrames = requiredStableFrames }

    public func reset() {
        lines = []
        scan = 0
        recent = []
    }

    public func feed(_ text: String, now: Double = CFAbsoluteTimeGetCurrent()) -> String? {
        scan += 1
        recent.removeAll { now - $0.seen > memorySeconds }
        let source = TextNormalizer.normalize(text).count < 2 ? "" : text
        let seen = source.components(separatedBy: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !Self.key($0).isEmpty }
        for (i, line) in seen.enumerated() {
            let key = Self.key(line)
            let pos = Double(i) / Double(max(1, seen.count - 1))
            if let e = matchLine(key) {
                e.key = key; e.count += 1; e.lastScan = scan; e.text = line
                if seen.count > 1 { e.pos = pos }
            } else {
                lines.append(Tracked(key: key, count: 1, since: now, lastScan: scan, text: line, pos: pos))
            }
        }
        // Vắng quá 1 lần quét liền thì quên (phụ đề đã đổi); vắng đúng 1 lần (OCR rớt dòng) vẫn tính là còn trên màn hình.
        lines.removeAll { scan - $0.lastScan > 1 }
        let fresh = lines.filter { !refresh($0.key, now: now) }
        guard !seen.isEmpty, !fresh.isEmpty else { return nil }

        let required = requiredStableFrames
        let ok = fresh.filter {
            $0.count >= required && (required < 2 || now - $0.since >= Self.minStableSeconds)
        }
        guard !ok.isEmpty else { return nil }
        // Dòng kia của cùng phụ đề sắp sẵn sàng: chờ chút để đọc liền một câu.
        if ok.count < fresh.count, let least = ok.map(\.count).min(), least < required + Self.siblingWaitScans {
            return nil
        }
        let ordered = ok.sorted { $0.pos < $1.pos }   // đọc theo thứ tự trên → dưới
        for e in ordered { recent.append((e.key, now)) }
        if recent.count > 60 { recent.removeFirst(recent.count - 60) }
        return ordered.map(\.text).joined(separator: "\n")
    }

    private func matchLine(_ key: String) -> Tracked? {
        var best: Tracked?
        var bestSim = Self.lineMatch
        for e in lines where e.lastScan != scan {   // chưa ghép với dòng khác trong lần quét này
            let sim = TextNormalizer.similarity(key, e.key)
            if sim >= bestSim { best = e; bestSim = sim }
        }
        return best
    }

    /// Dòng `key` có khớp câu đã đọc không (giống ≥ 75% hoặc chỉ sai 1 chữ, hoặc chỉ là ghép/tách từ các dòng đã đọc).
    private func refresh(_ key: String, now: Double) -> Bool {
        var matched: [Int] = []
        var rest = key
        for (i, entry) in recent.enumerated() {
            let sim = TextNormalizer.similarity(key, entry.key)
            let edits = Int(((1 - sim) * Double(max(key.count, entry.key.count))).rounded())
            if sim >= 0.75
                || (key.count >= 3 && edits <= 1)          // từ ngắn bị OCR đọc sai 1 chữ: "Yes" → "Ves"
                || (key.count >= 4 && entry.key.contains(key)) {
                recent[i].seen = now
                return true
            }
            if entry.key.count >= 4, rest.contains(entry.key) {
                rest = rest.replacingOccurrences(of: entry.key, with: "")
                matched.append(i)
            }
        }
        // Dòng gộp từ nhiều dòng đã đọc: phần còn lại chỉ là vụn (≤ 20%).
        guard !matched.isEmpty, rest.count <= max(2, key.count / 5) else { return false }
        for i in matched { recent[i].seen = now }
        return true
    }

    /// Khoá so sánh: chữ thường, bỏ dấu thanh (OCR hay đọc sai dấu), chỉ giữ chữ và số.
    static func key(_ s: String) -> String {
        let folded = s.folding(options: [.diacriticInsensitive, .caseInsensitive, .widthInsensitive], locale: nil)
            .replacingOccurrences(of: "đ", with: "d")
        return String(folded.filter { $0.isLetter || $0.isNumber })
    }
}
