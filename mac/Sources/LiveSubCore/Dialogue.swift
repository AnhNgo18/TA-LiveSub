import Foundation

/// Một đoạn thoại: tên người nói (nếu phụ đề có ghi) + lời thoại.
public struct DialogueLine: Equatable {
    public var speaker: String?
    public var text: String
}

/// Tách tên người nói ở đầu dòng phụ đề ("Price: …", "[Soap] …", "プライス：…", "名前「…」") ra khỏi lời thoại.
/// Chạy bằng quy tắc trên máy, không gọi model → không làm chậm việc dịch.
/// Tên được gọi trong lời thoại ("Soap, get the missiles") vẫn nằm trong lời thoại, không bị bỏ.
public enum DialogueParser {
    /// Tên Latin: tối đa 3 từ, từ nào cũng viết hoa chữ đầu, rồi dấu hai chấm. "Captain Price: …", "LASWELL: …".
    /// ("I told you: …" không phải tên vì có từ viết thường.)
    private static let latin = try! NSRegularExpression(
        pattern: #"^\s*([\p{Lu}][\p{L}\p{M}0-9'’.\-]*(?:\s+[\p{Lu}][\p{L}\p{M}0-9'’.\-]*){0,2})\s*[:：]\s+(\S.*)$"#)
    /// Tên trong ngoặc vuông: "[Price] …".
    private static let bracket = try! NSRegularExpression(pattern: #"^\s*\[([^\]\n]{1,24})\]\s*[:：]?\s*(\S.*)$"#)
    /// Tên Nhật/Trung/Hàn trước dấu hai chấm: "プライス：…", "普莱斯：…", "프라이스: …".
    private static let cjkColon = try! NSRegularExpression(
        pattern: #"^\s*([^\s:：「」『』（）()，,。.！!？?]{1,10})\s*[:：]\s*(\S.*)$"#)
    /// Kiểu Nhật: 名前「台詞」.
    private static let cjkQuote = try! NSRegularExpression(pattern: #"^\s*([^\s「」『』]{1,10})\s*[「『](.+?)[」』]?\s*$"#)

    /// Nhãn trông giống tên nhưng thực ra là chú thích của game.
    private static let notNames: Set<String> = [
        "objective", "note", "tip", "hint", "mission", "warning", "tutorial", "new objective", "location", "time",
        "目標", "目标", "任务", "ヒント", "목표",
    ]

    /// split = false (đã tắt "Tách tên người nói"): giữ nguyên cả dòng phụ đề, chỉ nối các dòng bị xuống dòng.
    public static func lines(_ text: String, language: SourceLanguage, split: Bool) -> [DialogueLine] {
        if split { return parse(text, language: language) }
        let joined = text.components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            .joined(separator: language.isCJK ? "" : " ")
        return joined.isEmpty ? [] : [DialogueLine(speaker: nil, text: joined)]
    }

    public static func parse(_ text: String, language: SourceLanguage) -> [DialogueLine] {
        let joiner = language.isCJK ? "" : " "
        var out: [DialogueLine] = []
        for raw in text.components(separatedBy: .newlines) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.isEmpty { continue }
            if let (name, rest) = label(line, language: language) {
                out.append(DialogueLine(speaker: name, text: rest))
            } else if let last = out.indices.last {
                out[last].text += joiner + line          // dòng phụ đề bị xuống dòng: nối vào câu trước
            } else {
                out.append(DialogueLine(speaker: nil, text: line))
            }
        }
        return out
    }

    private static func label(_ line: String, language: SourceLanguage) -> (String, String)? {
        let patterns = language.isCJK ? [bracket, cjkColon, cjkQuote, latin] : [bracket, latin]
        let ns = line as NSString
        for re in patterns {
            guard let m = re.firstMatch(in: line, range: NSRange(location: 0, length: ns.length)) else { continue }
            let name = ns.substring(with: m.range(at: 1)).trimmingCharacters(in: .whitespaces)
            let rest = ns.substring(with: m.range(at: 2)).trimmingCharacters(in: .whitespaces)
            if notNames.contains(name.lowercased()) || rest.isEmpty { return nil }
            return (name, rest)
        }
        return nil
    }

    /// Ghép bản dịch với tên người nói để hiển thị: "Valeria: …".
    /// Nhiều người nói trong một khung: mỗi người một dòng (nếu model trả đúng số dòng).
    public static func compose(_ lines: [DialogueLine], translation: String) -> String {
        let named = lines.contains { $0.speaker != nil }
        guard named else { return translation }
        if lines.count == 1 {
            return "\(lines[0].speaker!): \(translation)"
        }
        let parts = translation.components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        if parts.count == lines.count {
            return zip(lines, parts).map { l, t in l.speaker.map { "\($0): \(t)" } ?? t }.joined(separator: "\n")
        }
        return lines.first?.speaker.map { "\($0): \(translation)" } ?? translation
    }

    /// Phần gửi đi dịch: chỉ lời thoại, mỗi người nói một dòng.
    public static func dialogueText(_ lines: [DialogueLine]) -> String {
        lines.map(\.text).joined(separator: "\n")
    }

    /// Thay tên nhân vật đã biết bằng mã tạm N1, N2… trước khi dịch, để model nhỏ không "dịch" tên
    /// (vd. "Price" thành "Giá"). Đổi lại bằng `unmask` sau khi dịch. Chỉ thay đúng tên viết hoa,
    /// "the price is too high" vẫn được dịch bình thường.
    public static func mask(_ text: String, names: [String]) -> (String, [(token: String, name: String)]) {
        let placeholder = try! NSRegularExpression(pattern: #"\bN\d+\b"#)
        if placeholder.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil { return (text, []) }
        var out = text
        var map: [(String, String)] = []
        for name in names.sorted(by: { $0.count > $1.count }) where !name.isEmpty {
            let latin = name.range(of: #"[A-Za-z]"#, options: .regularExpression) != nil
            let esc = NSRegularExpression.escapedPattern(for: name)
            let pattern = latin ? #"(?<![\p{L}\p{N}])"# + esc + #"(?![\p{L}\p{N}])"# : esc
            guard let re = try? NSRegularExpression(pattern: pattern) else { continue }
            let range = NSRange(out.startIndex..., in: out)
            guard re.firstMatch(in: out, range: range) != nil else { continue }
            let token = "N\(map.count + 1)"
            out = re.stringByReplacingMatches(in: out, range: range, withTemplate: token)
            map.append((token, name))
        }
        return (out, map)
    }

    public static func unmask(_ text: String, _ map: [(token: String, name: String)]) -> String {
        var out = text
        for (token, name) in map.sorted(by: { $0.token.count > $1.token.count }) {   // N10 trước N1
            out = out.replacingOccurrences(of: token, with: name)
        }
        return out
    }
}
