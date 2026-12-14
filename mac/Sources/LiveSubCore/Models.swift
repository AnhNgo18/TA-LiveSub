import Foundation

public enum TranslateMode: String, CaseIterable, Identifiable {
    case ocr, audio
    public var id: String { rawValue }
    public var title: String {
        switch self {
        case .ocr: return "OCR màn hình"
        case .audio: return "Âm thanh"
        }
    }
}

public enum SourceLanguage: String, CaseIterable, Identifiable {
    case english = "en"
    case japanese = "ja"
    case chineseSimplified = "zh-Hans"
    case chineseTraditional = "zh-Hant"
    case korean = "ko"

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .english: return "Tiếng Anh"
        case .japanese: return "Tiếng Nhật"
        case .chineseSimplified: return "Tiếng Trung (giản thể)"
        case .chineseTraditional: return "Tiếng Trung (phồn thể)"
        case .korean: return "Tiếng Hàn"
        }
    }

    /// Tên tiếng Anh, dùng trong prompt gửi cho model.
    public var promptName: String {
        switch self {
        case .english: return "English"
        case .japanese: return "Japanese"
        case .chineseSimplified: return "Simplified Chinese"
        case .chineseTraditional: return "Traditional Chinese"
        case .korean: return "Korean"
        }
    }

    /// Mã ngôn ngữ cho Apple Vision OCR.
    public var visionLanguages: [String] {
        switch self {
        case .english: return ["en-US"]
        case .japanese: return ["ja-JP", "en-US"]
        case .chineseSimplified: return ["zh-Hans", "en-US"]
        case .chineseTraditional: return ["zh-Hant", "en-US"]
        case .korean: return ["ko-KR", "en-US"]
        }
    }

    /// Locale cho Apple Speech.
    public var speechLocale: String {
        switch self {
        case .english: return "en-US"
        case .japanese: return "ja-JP"
        case .chineseSimplified: return "zh-CN"
        case .chineseTraditional: return "zh-TW"
        case .korean: return "ko-KR"
        }
    }

    /// Ngôn ngữ viết liền không có dấu cách giữa các từ.
    public var isCJK: Bool { self != .english }
}

/// Xử lý phụ đề quét được: dịch, chỉ đọc (game đã có Vietsub), hoặc tự nhận biết.
public enum SubtitleAction: String, CaseIterable, Identifiable {
    case translate, read, auto
    public var id: String { rawValue }
    public var title: String {
        switch self {
        case .translate: return "Dịch game"
        case .read: return "Đọc sub"
        case .auto: return "Tự động"
        }
    }
    public var detail: String {
        switch self {
        case .translate: return "Quét phụ đề tiếng nước ngoài, dịch sang tiếng Việt rồi đọc."
        case .read: return "Game đã có Vietsub: đọc thẳng phụ đề, không dịch. Nhanh hơn nhiều và không sai nghĩa; không cần bật model dịch."
        case .auto: return "Phụ đề là tiếng Việt thì đọc luôn, tiếng nước ngoài thì mới dịch."
        }
    }
}

/// Nhận biết chữ tiếng Việt qua các chữ cái có dấu đặc trưng (không có trong Anh/Nhật/Trung/Hàn).
public enum VietnameseDetector {
    private static let marked = Set("ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ")
    /// Chữ chỉ tiếng Việt mới có (loại trừ é, à, ô… của tiếng Pháp, Tây Ban Nha).
    private static let unique = Set("ăđơưảạẩẫậằắẳẵặẻẽẹềếểễệỉĩịỏọồốổỗộờớởỡợủũụừứửữựỳỷỹỵ")

    public static func isVietnamese(_ text: String) -> Bool {
        let s = text.precomposedStringWithCanonicalMapping.lowercased()
        var letters = 0, viet = 0, strong = 0
        for ch in s where ch.isLetter {
            letters += 1
            if marked.contains(ch) { viet += 1 }
            if unique.contains(ch) { strong += 1 }
        }
        guard letters >= 4 else { return false }
        return strong >= 1 && viet >= 2 && Double(viet) / Double(letters) >= 0.08
    }
}

public enum BackendKind: String, CaseIterable, Identifiable {
    case local, api
    public var id: String { rawValue }
    public var title: String { self == .local ? "Model local" : "API" }
}

public enum LocalProvider: String, CaseIterable, Identifiable {
    /// builtin: llama.cpp chạy ngay trong app (cài từ trang Cài đặt model), không cần phần mềm ngoài.
    case builtin, lmstudio, ollama
    public var id: String { rawValue }
    public var title: String {
        switch self {
        case .builtin: return "Tích hợp sẵn"
        case .lmstudio: return "LM Studio"
        case .ollama: return "Ollama"
        }
    }
    public var defaultBaseURL: String {
        switch self {
        case .builtin: return "http://127.0.0.1:8089/v1"
        case .lmstudio: return "http://localhost:1234/v1"
        case .ollama: return "http://localhost:11434/v1"
        }
    }
    public var defaultModel: String {
        switch self {
        case .builtin: return "local"
        case .lmstudio: return ""
        case .ollama: return "gemma3:4b"
        }
    }
    public var suggestedModels: [String] {
        switch self {
        case .builtin: return []
        case .lmstudio: return ["gemma-3-4b-it-qat", "google/gemma-4-12b-qat"]
        case .ollama: return ["gemma3:4b", "qwen2.5:3b", "qwen2.5:7b", "gemma3:12b"]
        }
    }
}

public enum APIProvider: String, CaseIterable, Identifiable {
    case anthropic, openai, gemini, deepseek, groq, custom
    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .anthropic: return "Anthropic (Claude)"
        case .openai: return "OpenAI"
        case .gemini: return "Google Gemini"
        case .deepseek: return "DeepSeek"
        case .groq: return "Groq"
        case .custom: return "Tuỳ chỉnh (OpenAI-compatible)"
        }
    }

    public var isAnthropic: Bool { self == .anthropic }

    public var defaultBaseURL: String {
        switch self {
        case .anthropic: return "https://api.anthropic.com"
        case .openai: return "https://api.openai.com/v1"
        case .gemini: return "https://generativelanguage.googleapis.com/v1beta/openai"
        case .deepseek: return "https://api.deepseek.com/v1"
        case .groq: return "https://api.groq.com/openai/v1"
        case .custom: return ""
        }
    }

    public var defaultModel: String {
        switch self {
        case .anthropic: return "claude-opus-5-5"
        case .openai: return "gpt-5-mini"
        case .gemini: return "gemini-2.5-flash"
        case .deepseek: return "deepseek-chat"
        case .groq: return "llama-3.3-70b-versatile"
        case .custom: return ""
        }
    }

    public var suggestedModels: [String] {
        switch self {
        case .anthropic: return ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
        case .openai: return ["gpt-5-mini", "gpt-5-nano"]
        case .gemini: return ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
        case .deepseek: return ["deepseek-chat"]
        case .groq: return ["llama-3.3-70b-versatile"]
        case .custom: return []
        }
    }
}

public struct SubtitleLine: Identifiable, Equatable {
    public let id = UUID()
    public let original: String
    public let translated: String
    public let latencyMs: Int
    public let date: Date

    public init(original: String, translated: String, latencyMs: Int, date: Date = Date()) {
        self.original = original
        self.translated = translated
        self.latencyMs = latencyMs
        self.date = date
    }
}
