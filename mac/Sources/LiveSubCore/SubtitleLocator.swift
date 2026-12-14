import CoreGraphics
import Foundation

/// Vùng quét tự động: khung vàng tự dời tới chỗ game hiện phụ đề.
///
/// Cứ vài giây dò chữ (chỉ lấy khung từng dòng, không cần nội dung) ở nửa dưới màn hình, giữ các dòng giống phụ đề:
/// nằm giữa màn hình theo chiều ngang, đủ dài, cao vừa cỡ chữ phụ đề. Chữ HUD (bản đồ nhỏ, đồng hồ, tiền…)
/// nằm lệch ra mép nên bị loại. Vùng quét = bao quanh các dòng phụ đề thấy trong ~5 phút gần nhất, đủ chỗ cho 2 dòng.
/// (Port từ bản Windows 2.0: autoroi.py.) Toạ độ chuẩn hoá 0…1, gốc trên trái.
public final class SubtitleLocator {
    /// Chỉ tìm phụ đề ở phần màn hình dưới mốc này.
    public static let searchTop: Double = 0.45
    static let period: Double = 1.5          // chưa tìm thấy: dò mỗi 1,5 s
    static let periodFound: Double = 4.0     // đã tìm thấy: dò thưa hơn cho nhẹ máy
    static let memory: Double = 300          // nhớ vị trí phụ đề đã thấy trong 5 phút
    static let minHits = 2                   // phải thấy ở ≥ 2 lần dò khác nhau mới dời
    public static let defaultROI = CGRect(x: 0.15, y: 0.78, width: 0.70, height: 0.20)

    private var hits: [(time: Double, box: CGRect)] = []
    public private(set) var roi: CGRect?
    private var last: Double = 0

    public init() {}

    public func reset() {
        hits = []
        roi = nil
        last = 0
    }

    /// Đến lúc dò lại chưa.
    public func due(now: Double = CFAbsoluteTimeGetCurrent()) -> Bool {
        now - last >= (roi == nil ? Self.period : Self.periodFound)
    }

    /// Lọc các khung dòng chữ (chuẩn hoá theo cả khung hình) → những dòng trông giống phụ đề.
    /// `frameWidth`/`frameHeight`: kích thước khung hình (pixel), để xét tỉ lệ dài/cao thật.
    public static func subtitleBoxes(_ boxes: [CGRect], frameWidth: Double, frameHeight: Double) -> [CGRect] {
        boxes.filter { b in
            let w = Double(b.width), h = Double(b.height)
            guard (0.012...0.08).contains(h) else { return false }                       // cỡ chữ phụ đề
            guard w >= 0.05, w * frameWidth >= 3 * h * frameHeight else { return false } // dòng dài, không phải biểu tượng
            let cx = Double(b.midX)
            return abs(cx - 0.5) <= 0.12 || (Double(b.minX) < 0.45 && Double(b.maxX) > 0.55)   // căn giữa màn hình
        }
    }

    /// Kết quả của MỘT lần dò. Trả vùng quét mới nếu cần dời, ngược lại nil.
    public func feed(_ boxes: [CGRect], now: Double = CFAbsoluteTimeGetCurrent()) -> CGRect? {
        last = now
        hits.removeAll { now - $0.time > Self.memory }
        hits += boxes.map { (now, $0) }
        if hits.count > 300 { hits.removeFirst(hits.count - 300) }
        let distinct = Set(hits.map { ($0.time * 100).rounded() })
        guard distinct.count >= Self.minHits else { return nil }
        let fitted = Self.fit(hits.map(\.box))
        if let cur = roi {
            let delta = max(abs(fitted.minX - cur.minX), abs(fitted.minY - cur.minY),
                            abs(fitted.width - cur.width), abs(fitted.height - cur.height))
            guard delta > 0.012 else { return nil }
        }
        roi = fitted
        return fitted
    }

    static func fit(_ boxes: [CGRect]) -> CGRect {
        let lh = percentile(boxes.map { Double($0.height) }, 50)
        let bottom = min(1, percentile(boxes.map { Double($0.maxY) }, 95) + 0.6 * lh)
        var top = percentile(boxes.map { Double($0.minY) }, 5) - 0.6 * lh
        top = max(0, min(top, bottom - 3.2 * lh))                 // luôn đủ chỗ cho phụ đề 2 dòng
        var half = max(0.5 - percentile(boxes.map { Double($0.minX) }, 5),
                       percentile(boxes.map { Double($0.maxX) }, 95) - 0.5) + 0.05
        half = min(max(half, 0.30), 0.46)                         // chừa chỗ cho câu dài hơn những câu đã thấy
        func r4(_ v: Double) -> Double { (v * 10000).rounded() / 10000 }
        return CGRect(x: r4(0.5 - half), y: r4(top), width: r4(2 * half), height: r4(bottom - top))
    }

    /// Bách phân vị kiểu numpy (nội suy tuyến tính).
    static func percentile(_ values: [Double], _ p: Double) -> Double {
        let v = values.sorted()
        guard !v.isEmpty else { return 0 }
        let idx = p / 100 * Double(v.count - 1)
        let lo = Int(idx.rounded(.down)), hi = min(lo + 1, v.count - 1)
        return v[lo] + (v[hi] - v[lo]) * (idx - Double(lo))
    }
}
