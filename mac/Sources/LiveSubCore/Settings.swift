import Combine
import CoreGraphics
import Foundation
import Security

public enum Keychain {
    static let service = "LiveSub"

    public static func set(_ value: String, account: String) {
        let base: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(base as CFDictionary)
        guard !value.isEmpty else { return }
        var add = base
        add[kSecValueData as String] = Data(value.utf8)
        SecItemAdd(add as CFDictionary, nil)
    }

    public static func get(account: String) -> String {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var out: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &out) == errSecSuccess,
              let data = out as? Data else { return "" }
        return String(decoding: data, as: UTF8.self)
    }
}

/// Toàn bộ cài đặt, tự lưu vào UserDefaults (API key lưu trong Keychain).
public final class AppSettings: ObservableObject {
    private let d = UserDefaults.standard

    /// Dịch và đọc trên: "local" = máy này (như 0.2) | "remote" = nhờ TA-LiveSub Server (máy ngoài, từ 3.0).
    @Published public var compute: String { didSet { d.set(compute, forKey: "compute") } }
    public var useRemote: Bool { compute == "remote" }
    /// Địa chỉ máy ngoài trong mạng nhà.
    @Published public var remoteHost: String { didSet { d.set(remoteHost, forKey: "remoteHost") } }
    /// Khi dùng máy ngoài: quét chữ trên máy này (Apple Vision) hay nhờ máy ngoài quét.
    @Published public var ocrWhere: String { didSet { d.set(ocrWhere, forKey: "ocrWhere") } }
    @Published public var mode: TranslateMode { didSet { d.set(mode.rawValue, forKey: "mode") } }
    @Published public var language: SourceLanguage { didSet { d.set(language.rawValue, forKey: "language") } }
    @Published public var backend: BackendKind { didSet { d.set(backend.rawValue, forKey: "backend") } }

    @Published public var localProvider: LocalProvider {
        didSet {
            d.set(localProvider.rawValue, forKey: "localProvider")
            if oldValue != localProvider {
                localBaseURL = localProvider.defaultBaseURL
                localModel = localProvider.defaultModel
            }
        }
    }
    @Published public var localBaseURL: String { didSet { d.set(localBaseURL, forKey: "localBaseURL") } }
    @Published public var localModel: String { didSet { d.set(localModel, forKey: "localModel") } }

    @Published public var apiProvider: APIProvider {
        didSet {
            d.set(apiProvider.rawValue, forKey: "apiProvider")
            if oldValue != apiProvider {
                apiBaseURL = apiProvider.defaultBaseURL
                apiModel = apiProvider.defaultModel
                apiKey = Keychain.get(account: apiProvider.rawValue)
            }
        }
    }
    @Published public var apiBaseURL: String { didSet { d.set(apiBaseURL, forKey: "apiBaseURL") } }
    @Published public var apiModel: String { didSet { d.set(apiModel, forKey: "apiModel") } }
    @Published public var apiKey: String { didSet { Keychain.set(apiKey, account: apiProvider.rawValue) } }

    /// Bao lâu quét OCR một lần (giây).
    @Published public var ocrInterval: Double { didSet { d.set(ocrInterval, forKey: "ocrInterval") } }
    /// Chữ phải giống nhau bao nhiêu lần quét liên tiếp mới dịch.
    @Published public var stableFrames: Int { didSet { d.set(stableFrames, forKey: "stableFrames") } }
    @Published public var contextLines: Int { didSet { d.set(contextLines, forKey: "contextLines") } }
    /// Vùng quét, chuẩn hoá 0...1, gốc trên trái.
    @Published public var roi: CGRect {
        didSet { d.set([roi.minX, roi.minY, roi.width, roi.height], forKey: "roi") }
    }
    /// Vùng quét: "auto" = tự dời tới chỗ game hiện phụ đề, "manual" = khung vàng tự kéo (`roi`).
    @Published public var roiMode: String { didSet { d.set(roiMode, forKey: "roiMode") } }
    /// Vùng quét tự dò được gần nhất (dùng khi `roiMode == "auto"`).
    @Published public var roiAuto: CGRect {
        didSet { d.set([roiAuto.minX, roiAuto.minY, roiAuto.width, roiAuto.height], forKey: "roiAuto") }
    }
    public var roiIsAuto: Bool { roiMode != "manual" }
    /// Vùng quét đang dùng thật sự.
    public var activeROI: CGRect { roiIsAuto ? roiAuto : roi }

    /// Livestream an toàn: model nói giảm từ tục + che *** từ vi phạm còn lọt, không đọc thành tiếng.
    @Published public var liveFilter: Bool { didSet { d.set(liveFilter, forKey: "liveFilter") } }
    /// Từ tự chặn thêm, cách nhau dấu phẩy.
    @Published public var liveFilterWords: String { didSet { d.set(liveFilterWords, forKey: "liveFilterWords") } }

    @Published public var overlayFontSize: Double { didSet { d.set(overlayFontSize, forKey: "overlayFontSize") } }
    @Published public var overlayOpacity: Double { didSet { d.set(overlayOpacity, forKey: "overlayOpacity") } }
    @Published public var showOriginal: Bool { didSet { d.set(showOriginal, forKey: "showOriginal") } }
    /// Dịch game / Đọc sub (game đã có Vietsub) / Tự động.
    @Published public var subtitleAction: SubtitleAction { didSet { d.set(subtitleAction.rawValue, forKey: "subtitleAction") } }
    /// Gửi phụ đề qua mạng LAN sang máy khác (app TA-LiveSub Overlay trên máy Windows chơi game).
    @Published public var relayEnabled: Bool { didSet { d.set(relayEnabled, forKey: "relayEnabled") } }

    /// Đọc to bản dịch bằng giọng tiếng Việt.
    @Published public var speakEnabled: Bool { didSet { d.set(speakEnabled, forKey: "speakEnabled") } }
    /// Tách tên người nói ra khỏi lời thoại ("Valeria: …"); tắt thì dịch nguyên dòng.
    @Published public var splitSpeakerNames: Bool { didSet { d.set(splitSpeakerNames, forKey: "splitSpeakerNames") } }
    /// Đọc cả tên người nói ("Valeria: …"); mặc định chỉ đọc lời thoại.
    @Published public var readSpeakerNames: Bool { didSet { d.set(readSpeakerNames, forKey: "readSpeakerNames") } }
    /// Tên nhân vật giữ nguyên khi dịch, cách nhau bằng dấu phẩy.
    @Published public var characterNames: String { didSet { d.set(characterNames, forKey: "characterNames") } }
    public var characterNameList: [String] {
        characterNames.split(whereSeparator: { $0 == "," || $0 == "，" || $0 == "\n" })
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }
    @Published public var speakEngine: SpeechEngineKind { didSet { d.set(speakEngine.rawValue, forKey: "speakEngine") } }
    /// Hệ số tốc độ đọc (1 = bình thường).
    @Published public var speakSpeed: Double { didSet { d.set(speakSpeed, forKey: "speakSpeed") } }
    @Published public var speakBacklog: BacklogPolicy { didSet { d.set(speakBacklog.rawValue, forKey: "speakBacklog") } }
    @Published public var speakVolume: Double { didSet { d.set(speakVolume, forKey: "speakVolume") } }
    @Published public var speakVoiceID: String { didSet { d.set(speakVoiceID, forKey: "speakVoiceID") } }
    /// Giọng đang chọn cho Piper / VieNeu.
    @Published public var piperVoiceID: String { didSet { d.set(piperVoiceID, forKey: "piperVoiceID") } }
    @Published public var vieneuVoiceID: String { didSet { d.set(vieneuVoiceID, forKey: "vieneuVoiceID") } }

    @Published public var videoSourceID: String { didSet { d.set(videoSourceID, forKey: "videoSourceID") } }
    @Published public var audioSourceID: String { didSet { d.set(audioSourceID, forKey: "audioSourceID") } }

    public init() {
        let d = UserDefaults.standard
        compute = d.string(forKey: "compute") ?? "local"
        remoteHost = d.string(forKey: "remoteHost") ?? ""
        ocrWhere = d.string(forKey: "ocrWhere") ?? "local"
        mode = TranslateMode(rawValue: d.string(forKey: "mode") ?? "") ?? .ocr
        language = SourceLanguage(rawValue: d.string(forKey: "language") ?? "") ?? .english
        backend = BackendKind(rawValue: d.string(forKey: "backend") ?? "") ?? .api
        let lp = LocalProvider(rawValue: d.string(forKey: "localProvider") ?? "") ?? .builtin
        localProvider = lp
        localBaseURL = d.string(forKey: "localBaseURL") ?? lp.defaultBaseURL
        localModel = d.string(forKey: "localModel") ?? lp.defaultModel
        let ap = APIProvider(rawValue: d.string(forKey: "apiProvider") ?? "") ?? .anthropic
        apiProvider = ap
        apiBaseURL = d.string(forKey: "apiBaseURL") ?? ap.defaultBaseURL
        apiModel = d.string(forKey: "apiModel") ?? ap.defaultModel
        apiKey = Keychain.get(account: ap.rawValue)
        ocrInterval = d.object(forKey: "ocrInterval") as? Double ?? 0.4
        stableFrames = d.object(forKey: "stableFrames") as? Int ?? 2
        contextLines = d.object(forKey: "contextLines") as? Int ?? 3
        if let a = d.array(forKey: "roi") as? [Double], a.count == 4 {
            roi = CGRect(x: a[0], y: a[1], width: a[2], height: a[3])
        } else {
            roi = CGRect(x: 0.05, y: 0.65, width: 0.9, height: 0.3)
        }
        roiMode = d.string(forKey: "roiMode") ?? "auto"
        if let a = d.array(forKey: "roiAuto") as? [Double], a.count == 4 {
            roiAuto = CGRect(x: a[0], y: a[1], width: a[2], height: a[3])
        } else {
            roiAuto = SubtitleLocator.defaultROI
        }
        liveFilter = d.object(forKey: "liveFilter") as? Bool ?? false
        liveFilterWords = d.string(forKey: "liveFilterWords") ?? ""
        overlayFontSize = d.object(forKey: "overlayFontSize") as? Double ?? 28
        overlayOpacity = d.object(forKey: "overlayOpacity") as? Double ?? 0.6
        relayEnabled = d.object(forKey: "relayEnabled") as? Bool ?? false
        subtitleAction = SubtitleAction(rawValue: d.string(forKey: "subtitleAction") ?? "") ?? .translate
        showOriginal = d.object(forKey: "showOriginal") as? Bool ?? true
        speakEnabled = d.object(forKey: "speakEnabled") as? Bool ?? true
        splitSpeakerNames = d.object(forKey: "splitSpeakerNames") as? Bool ?? true
        readSpeakerNames = d.object(forKey: "readSpeakerNames") as? Bool ?? false
        characterNames = d.string(forKey: "characterNames") ?? ""
        speakEngine = SpeechEngineKind(rawValue: d.string(forKey: "speakEngine") ?? "") ?? .piper
        speakSpeed = d.object(forKey: "speakSpeed") as? Double ?? 1.0
        speakBacklog = BacklogPolicy(rawValue: d.string(forKey: "speakBacklog") ?? "") ?? .speedUp
        speakVolume = d.object(forKey: "speakVolume") as? Double ?? 1
        speakVoiceID = d.string(forKey: "speakVoiceID") ?? ""
        // 3.0 bỏ 3 giọng Piper giấy phép không rõ (Trầm Vang, Điềm Đạm, Alto Trầm) → chuyển sang Quang Huy như bản Windows.
        let piper = d.string(forKey: "piperVoiceID") ?? "csa2"
        piperVoiceID = ["tramvang", "diemdam", "altotram"].contains(piper) ? "csa2" : piper
        vieneuVoiceID = d.string(forKey: "vieneuVoiceID") ?? "Thiện Minh"
        videoSourceID = d.string(forKey: "videoSourceID") ?? ""
        audioSourceID = d.string(forKey: "audioSourceID") ?? ""
    }

    public func makeTranslator() throws -> Translator {
        switch backend {
        case .local:
            guard !localModel.isEmpty else { throw TranslatorError.server("Chưa nhập tên model local") }
            return OpenAICompatibleTranslator(baseURL: localBaseURL, apiKey: nil, model: localModel, disableReasoning: true)
        case .api:
            guard !apiKey.isEmpty else { throw TranslatorError.missingKey }
            guard !apiModel.isEmpty else { throw TranslatorError.server("Chưa nhập tên model") }
            if apiProvider.isAnthropic {
                return AnthropicTranslator(apiKey: apiKey, model: apiModel, baseURL: apiBaseURL)
            }
            return OpenAICompatibleTranslator(baseURL: apiBaseURL, apiKey: apiKey, model: apiModel)
        }
    }
}
