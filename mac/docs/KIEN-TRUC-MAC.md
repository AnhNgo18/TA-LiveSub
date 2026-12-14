# TA-LiveSub cho macOS: kiến trúc bản 0.1.0 (để nâng cấp lên 0.2)

> **Gửi Claude trên máy Windows.** Tài liệu này mô tả bản Mac đang chạy ổn định, viết từ mã nguồn thật
> (commit `e061c01`, ngày 2026-11-29). Mã nguồn đầy đủ nằm trong gói `TA-LiveSub-Mac-src-0.1.0.zip`, đi kèm tài liệu này.
> Mục tiêu: đưa bản Mac lên **0.2**, có các tính năng của **bản Windows V2** mà người dùng đã làm cùng bạn.
>
> Người dùng nói tiếng Việt và không phải lập trình viên: hãy trả lời họ bằng tiếng Việt, ngắn gọn.

---

## 0. Đọc phần này trước: cách làm việc

1. **Trên Windows không build được bản Mac.** Mã dùng Vision, AVFoundation, ScreenCaptureKit, CoreAudio, AppKit, SwiftUI,
   những thư viện chỉ có trên macOS. Bạn chỉ viết hoặc sửa file Swift. Khi người dùng mang về Mac, Claude bên Mac sẽ build,
   sửa lỗi biên dịch và thử app. Vì vậy:
   - Viết Swift cẩn thận, chỉ dùng API có trên **macOS 14**. Không dùng API chỉ có từ macOS 15 trở lên trừ khi bọc trong `if #available`.
   - Không thêm thư viện ngoài (Swift Package). Dự án build bằng `swiftc` trực tiếp, **không có Xcode** và không tải package.
   - Mỗi file sửa hoặc thêm: ghi lại trong `docs/THAY-DOI-0.2.md` (file nào, sửa gì, vì sao) để bên Mac đối chiếu.
2. **Giữ nguyên những thứ đang chạy tốt**, trừ khi tính năng mới bắt buộc phải đổi:
   - giao thức stdin/stdout của máy chủ giọng đọc (mục 7.2) và giao thức LAN relay (mục 7.3), vì app Windows Overlay đang dùng;
   - khoá UserDefaults đã có (mục 6), để người dùng không mất cài đặt cũ;
   - bundle id `local.livesub.translator` và tên file chạy `LiveSub`, để macOS nhớ các quyền đã cấp.
3. **Đổi phiên bản:** `Resources/Info.plist` → `CFBundleShortVersionString` = `0.2.0`, `CFBundleVersion` = `2`.
4. **Chữ trên giao diện và chú thích trong mã viết bằng tiếng Việt**, giống phần còn lại của dự án.
5. Ưu tiên **tái dùng logic chung** trong `Sources/LiveSubCore` (không phụ thuộc giao diện). Phần chỉ có trên Mac đặt ở `Sources/LiveSubMac`.

---

## 1. App làm gì

Dịch phụ đề game và video theo thời gian thực sang **tiếng Việt** rồi đọc to. Máy: MacBook Air M1, 16 GB, macOS 14 trở lên.
Hình đến từ capture card hoặc OBS (PC Windows chơi game), camera, iPhone, hoặc chính màn hình Mac.

| Chế độ | Luồng xử lý |
|---|---|
| **OCR màn hình** + **Dịch game** | Khung hình → cắt vùng khung vàng (ROI) → Apple Vision OCR → bộ lọc chữ đứng yên → tách tên người nói → dịch (streaming) → hiện và đọc |
| **OCR màn hình** + **Đọc sub** | Game đã có Vietsub: OCR tiếng Việt (`vi-VT`) → đọc thẳng, **không bật model dịch** (~0,2 s) |
| **OCR màn hình** + **Tự động** | Chữ là tiếng Việt thì đọc luôn, tiếng nước ngoài thì dịch |
| **Âm thanh** | Âm thanh → Apple Speech (nhận dạng trên máy) → tách câu khi ngừng nói → dịch → đọc |

Ngoài ra:
- **khung phụ đề nổi** trên Mac (NSPanel luôn nằm trên cùng);
- **gửi phụ đề qua mạng LAN** sang app *TA-LiveSub Overlay* trên Windows;
- trang **Cài đặt model** tự tải mọi thứ cần thiết.

---

## 2. Build và đóng gói

| Lệnh | Kết quả |
|---|---|
| `./build_app.sh` | `build/TA-LiveSub.app`. Biên dịch **một lần** mọi file `Sources/LiveSubCore/*.swift` + `Sources/LiveSubMac/*.swift` thành **một module** `LiveSub` (`swiftc -O -parse-as-library`, target `arm64-apple-macosx14.0`), chép `Info.plist`, `AppIcon.icns`, `data/tts/*.py` → `Contents/Resources/tts/`, ký ad-hoc với designated requirement cố định |
| `tools/make_dmg.sh` | `dist/TA-LiveSub-<phiên bản>.dmg` (app + lối tắt Applications + "Đọc trước khi cài.txt") |
| `tools/make_icon.sh` (+ `make_icon.swift`) | Vẽ logo 1024 px → `Resources/AppIcon.icns` |

Lưu ý quan trọng:
- Vì Core và Mac **biên dịch chung một module**, các file Mac có `#if canImport(LiveSubCore) import LiveSubCore #endif`
  (chỉ để `Package.swift` / SwiftPM vẫn dùng được). Kiểu nào Mac cần dùng thì trong Core phải để `public`.
- `build_app.sh` có mẹo **VFS overlay** để né lỗi `redefinition of module 'SwiftBridging'` của Command Line Tools trên máy này. Đừng bỏ.
- **Thêm file Swift mới: chỉ cần đặt vào đúng thư mục**, script build tự gom bằng `*.swift`.
- Thêm file Python giọng đọc mới: thêm vào `data/tts/`, sửa dòng `cp` trong `build_app.sh`, và cho `SetupManager.copyScript` chép nó.

---

## 3. Cây thư mục

```
LiveSub/
├─ Package.swift                 # SwiftPM (tham khảo; build thật dùng build_app.sh)
├─ build_app.sh, tools/          # build, dmg, icon
├─ Resources/Info.plist, AppIcon.icns
├─ Sources/
│  ├─ LiveSubCore/               # logic chung, không phụ thuộc giao diện (dùng lại được cho iOS)
│  │  ├─ Models.swift            # enum: chế độ, ngôn ngữ, SubtitleAction, provider, VietnameseDetector, SubtitleLine
│  │  ├─ Settings.swift          # AppSettings (UserDefaults) + Keychain + makeTranslator()
│  │  ├─ Engine.swift            # TranslatorEngine: bộ điều phối trung tâm
│  │  ├─ OCR.swift               # TextNormalizer, OCREngine (Vision), TextStabilizer (chống đọc lặp)
│  │  ├─ Dialogue.swift          # DialogueParser: tách "Tên: lời thoại", che tên bằng N1/N2
│  │  ├─ Translator.swift        # PromptBuilder, OpenAICompatibleTranslator, AnthropicTranslator, TranslationCache
│  │  ├─ Speech.swift            # SpeechTranscriber (Apple Speech, tách câu)
│  │  └─ Speaker.swift           # SpeechBackend, Speaker (hàng đợi đọc), AppleSpeechBackend
│  └─ LiveSubMac/                # chỉ macOS
│     ├─ App.swift               # @main, AppDelegate, AppController (nối mọi thứ)
│     ├─ ContentView.swift       # toàn bộ giao diện chính + khung xem trước + khung vàng ROI
│     ├─ CaptureManager.swift    # AVCaptureSession (card/camera) + ScreenCaptureKit (màn hình/cửa sổ)
│     ├─ Overlay.swift           # khung phụ đề nổi (NSPanel)
│     ├─ NeuralBackend.swift     # giọng Piper/VieNeu: chạy Python nền, phát âm thanh qua AVAudioEngine
│     ├─ DataSetup.swift         # DataLocation, Downloads, LlamaServer, SetupManager (trang Cài đặt model)
│     ├─ SetupView.swift         # giao diện trang Cài đặt model
│     └─ SubtitleRelay.swift     # gửi phụ đề qua LAN (TCP 47800 + UDP 47801)
├─ data/                         # thư mục dữ liệu của máy người dùng (KHÔNG có trong gói mã nguồn)
│  └─ tts/piper_server.py, vieneu_server.py   # script máy chủ giọng đọc (có trong gói)
├─ windows/, windows-overlay/    # bản Windows (Python) và app Overlay
└─ docs/
```

---

## 4. Các thành phần

### 4.1 `TranslatorEngine` (Engine.swift): trung tâm
`ObservableObject`. Giao diện đọc các thuộc tính `@Published`:
`currentOriginal`, `currentTranslation`, `history: [SubtitleLine]` (tối đa 300), `statusText`, `ocrMs`, `ocrChars`, `translateMs`, `isRunning`, `isTranslating`.

Sở hữu: `OCREngine`, `TextStabilizer`, `TranslationCache` (500), `SpeechTranscriber`, `speaker: Speaker`.
Cấu hình do `AppController.applySpeech()` đặt: `speakTranslations`, `splitSpeakerNames`, `readSpeakerNames`, `characterNames`.

Điều khiển (main thread):
`start(mode:language:translator:ocrInterval:stableFrames:roi:contextLines:action:)` (`translator` có thể là `nil` khi chỉ Đọc sub),
`stop()`, `updateROI`, `updateInterval`, `setStatus`, `clearHistory`.

Đầu vào (gọi từ bất kỳ luồng nào):
- `handleVideoFrame(CVPixelBuffer)`: chỉ quét khi đủ `frameInterval` và không có OCR đang chạy (cờ `ocrBusy`), chạy trên `ocrQueue`.
  Chọn ngôn ngữ OCR theo `SubtitleAction`. Riêng `.auto` với nguồn Nhật/Trung/Hàn: quét bằng ngôn ngữ gốc, không thấy chữ CJK thì quét lại bằng `vi-VT`.
  Kết quả đi qua `stabilizer.feed()` → `enqueue()` trên main.
- `handleAudio(CMSampleBuffer)`: đẩy vào `SpeechTranscriber`; **bỏ qua khi đang đọc bản dịch**, để không tự nghe lại giọng của mình.

Luồng dịch (main thread):
- `enqueue(text)`:
  - `.read`, hoặc `.auto` + `VietnameseDetector.isVietnamese` → `readDirectly`;
  - trúng cache → hiện và đọc luôn;
  - còn lại → hàng đợi `pending` (tối đa 2, bỏ câu cũ) → `pump()`.
- `pump()`: lần lượt từng việc sau.
  1. `DialogueParser.lines` tách tên. Tên tự nhận được giữ trong `knownNames` (tối đa 20), gộp với tên người dùng nhập.
  2. `mask` các tên thành `N1`, `N2`…
  3. Dịch streaming (`onPartial` cập nhật `currentTranslation`).
  4. `unmask`. Nếu model làm rơi mã tên thì dịch lại một lần bằng câu gốc + danh sách tên.
  5. `compose` để hiển thị, lưu cache và history, gọi `speaker.speak`.

  Mặc định chỉ đọc lời thoại, không đọc tên người nói.

### 4.2 OCR (OCR.swift)
- `OCREngine.recognize(pixelBuffer, roi, language, languages?)`: dùng `VNRecognizeTextRequest`, `.accurate`, có sửa lỗi ngôn ngữ.
  - Cắt ROI (toạ độ chuẩn hoá 0…1, **gốc trên trái**; CIImage có gốc dưới trái nên phải đổi trục).
  - Thu nhỏ để cạnh dài ≤ 1024 px (Vision tự xoay nhầm với ảnh lớn).
  - `settingAlphaOne`: ảnh từ ScreenCaptureKit có kênh alpha, không xử lý thì Vision đọc như ảnh trống.
  - Bỏ dòng có độ tin cậy ≤ 0,3, sắp xếp trên xuống dưới rồi trái sang phải, **nối các dòng bằng `\n`**.
- `TextStabilizer` (bộ lọc mới nhất, chống đọc lặp):
  - Chữ phải giống nhau (> 0,92) trong `requiredStableFrames` lần quét liên tiếp thì mới được gửi đi.
  - Nhớ từng **dòng** đã đọc theo khoá so sánh: chữ thường, bỏ dấu thanh, đổi `đ` → `d`, chỉ giữ chữ và số.
  - Mỗi lần còn nhìn thấy một dòng đã đọc thì gia hạn trí nhớ cho dòng đó. Dòng biến mất quá `memorySeconds = 8` mới bị quên.
  - Một dòng coi là đã đọc nếu: giống ≥ 75%, hoặc chỉ sai 1 chữ (với khoá ≥ 3 ký tự), hoặc là phần con của dòng đã đọc,
    hoặc ghép từ các dòng đã đọc (phần dư ≤ 20%).
  - Chỉ trả về **các dòng mới**, nên phụ đề cuộn chỉ đọc dòng mới.
  - Trí nhớ tối đa 60 dòng. `feed(text, now:)` nhận thời gian truyền vào để kiểm thử được.
- `TextNormalizer.normalize`, `similarity` (Levenshtein).

### 4.3 Tách tên người nói (Dialogue.swift), chạy bằng regex, không gọi model
- Mẫu nhận tên:
  - Latin `Tên: …` (tối đa 3 từ, **từ nào cũng viết hoa chữ đầu**);
  - `[Tên] …`;
  - CJK `名前：…`, `名前「…」`.
- Danh sách loại trừ `notNames` (Objective, Note, Tip, 目標…).
- `lines(text, language, split:)`: `split = false` thì nối cả khung thành một dòng.
- `compose` ghép lại thành "Tên: bản dịch". Nhiều người nói thì mỗi người một dòng, nếu model trả đúng số dòng.
- `dialogueText`: phần gửi đi dịch, mỗi người nói một dòng.
- `mask` / `unmask`: che và trả lại tên. Chỉ che tên đứng riêng thành từ, nên "the price is…" vẫn được dịch.

### 4.4 Dịch (Translator.swift)
- `protocol Translator { func translate(_:onPartial:) async throws -> String }`, chạy streaming SSE.
- `PromptBuilder.system`:
  - dịch tự nhiên sang tiếng Việt;
  - sửa lỗi OCR nhỏ;
  - **không dịch tên riêng**;
  - nhiều dòng thì giữ đúng số dòng;
  - `N1`, `N2` là tên, giữ nguyên;
  - chỉ xuất bản dịch.
- `PromptBuilder.user`: vài dòng ngữ cảnh trước đó (`contextLines`, mặc định 3), danh sách tên, rồi câu cần dịch.
- `trimRepetition`: cụm 1–4 từ lặp ≥ 5 lần ở cuối thì cắt và dừng stream. `maxSeconds = 25` cho mỗi câu.
- `OpenAICompatibleTranslator`: `POST {base}/chat/completions`, `stream: true`. Dùng cho model tích hợp, LM Studio, Ollama, OpenAI, Gemini, DeepSeek, Groq, tuỳ chỉnh.
  Khi `disableReasoning` (mọi model local) thì thêm:
  `reasoning_effort: "none"`, `max_tokens = min(512, max(96, số ký tự × 3))`, `temperature 0.3`, `repeat_penalty 1.15`, `frequency_penalty 0.3`.
- `AnthropicTranslator`: gọi HTTP `POST /v1/messages`, header `anthropic-version: 2026-10-21`, `output_config.effort = "low"`, `max_tokens 1024`.
  Với Opus 5.x, Sonnet 5.5, Fable 5 thì thêm beta `server-side-fallback-2026-07-01` + `fallbacks: "default"`. Xử lý `stop_reason == "refusal"`.
- `TranslationCache`: tối đa 500 câu, khoá là chữ đã chuẩn hoá.

### 4.5 Nhận giọng nói (Speech.swift)
`SpeechTranscriber` dùng `SFSpeechAudioBufferRecognitionRequest`:
- nhận dạng trên máy nếu được (`requiresOnDeviceRecognition`), có thêm dấu câu;
- chốt câu khi ngừng nói > 0,9 s hoặc câu dài > 12 s, rồi mở phiên mới;
- lỗi 1110 / 216 (không nghe thấy gì) thì im lặng khởi động lại;
- chuyển `CMSampleBuffer` → `AVAudioPCMBuffer`.

**Bản Mac không dùng whisper.cpp**; bản Windows dùng whisper.

### 4.6 Đọc to (Speaker.swift + NeuralBackend.swift)
- `protocol SpeechBackend { speak(text, speed, volume, completion); stop() }`.
- `Speaker`: hàng đợi đọc, **không cắt ngang câu đang đọc**. Ba chính sách `BacklogPolicy`:
  - `speedUp`: mặc định. Mỗi câu đang chờ làm tốc độ +20%, tối đa ×1,6; giữ tối đa 3 câu chờ.
  - `queue`: đọc lần lượt, giữ tốc độ.
  - `interrupt`: ngắt câu cũ, đọc câu mới ngay.

  `isSpeaking` có khoá, đọc được từ luồng âm thanh.
- `AppleSpeechBackend`: dùng `AVSpeechSynthesizer`, giọng tiếng Việt chất lượng tốt nhất (Linh).
- `NeuralBackend(kind: .piper | .vieneu, data:)`:
  - Chạy `data/tts/<venv>/bin/python <script>` ở nền và giữ model trong RAM. Môi trường: `HF_HOME = data/models/hf`, `HF_HUB_OFFLINE = 1`.
  - Gửi một dòng JSON, nhận âm thanh dạng PCM int16 từng khối và **phát ngay khi khối đầu tới** qua `AVAudioEngine`
    (`AVAudioPlayerNode` → `AVAudioUnitTimePitch` → mixer).
  - Tốc độ: Piper dùng `length_scale = 1/speed`; VieNeu đổi tốc độ lúc phát bằng `TimePitch.rate` (giữ nguyên cao độ).
  - **Đổi loa ↔ tai nghe:** nghe `AVAudioEngineConfigurationChange` + listener CoreAudio `kAudioHardwarePropertyDefaultOutputDevice`
    → `outputDeviceChanged()`: dừng engine, `setDeviceID` sang thiết bị mới, báo xong câu đang đọc dở để hàng đợi không kẹt.
  - Watchdog: báo xong câu sau (thời lượng + 3 s) phòng khi hệ thống không gọi callback.
- `VoiceCatalog`:
  - Piper có 9 giọng. Trầm Vang, Điềm Đạm, Alto Trầm là 3 file riêng. Quang Huy, Ngọc Lan, Minh Anh, Thu Hà, Yến Nhi là 5 `speaker_id` của `csa-v3`. Mai là `vais1000`.
  - VieNeu v3 Turbo có 25 giọng preset, gửi theo tên.
- Giọng chưa cài thì `applySpeech()` tự chuyển sang giọng Apple.

### 4.7 Chụp hình và âm thanh (CaptureManager.swift)
- Danh sách nguồn có tiền tố: `cam:<uniqueID>` (capture card, camera, iPhone Continuity), `display:<id>`, `window:<windowID>`.
  Tự làm mới khi cắm hoặc rút thiết bị.
- Camera / card: `AVCaptureSession` 1080p BGRA, `alwaysDiscardsLateVideoFrames`. Âm thanh lấy từ thiết bị trùng tên với card hoặc mic đã chọn.
- Màn hình / cửa sổ: `SCStream` 10 fps, tối đa 3840×2160, loại trừ cửa sổ của chính app. Âm thanh hệ thống qua `capturesAudio` (48 kHz mono).
- Màn hình đứng yên thì ScreenCaptureKit không gửi khung mới. App giữ **bản sao** khung cuối (tối đa 4 lần/s) và một timer 0,25 s đưa lại khung đó cho OCR.
- Ảnh xem trước 960 px, cập nhật khoảng 8 lần/s (`preview: CGImage`, `frameSize`).

### 4.8 Model dịch tích hợp (DataSetup.swift → `LlamaServer`)
- `llama-server` (llama.cpp, tag `b12819`, bản macOS arm64), file `data/runtime/llama/llama-server`.
- Tham số: `-m <gemma> --host 127.0.0.1 --port 8089 -ngl 99 -c 4096 --alias local`. Log ghi vào `data/runtime/llama-server.log`.
- `ensureRunning()`: hỏi `/health` mỗi 0,5 s, tối đa 120 s. Lần nạp đầu mất khoảng 30–60 s.
- Tắt khi thoát app (`applicationWillTerminate`).
- Model `gemma-3-4B-it-QAT-Q4_0.gguf`, tìm ở `models/llm/`, hoặc dùng lại bản LM Studio đã có.
- Thời gian dịch khoảng 1–1,5 s mỗi câu trên M1.

### 4.9 Trang Cài đặt model (`SetupManager` + SetupView.swift)
- Ba mục `SetupItem`:
  - `piper`: khoảng 650 MB;
  - `vieneu`: khoảng 1,5 GB;
  - `llm`: khoảng 2,45 GB.
- Người dùng chọn thư mục. Thư mục chọn không trống thì tạo thư mục con `TA-LiveSub Data`.
- Tự tải và cài, không cần thao tác tay:
  - Python standalone (astral-sh `20261124`, cpython 3.12.16, aarch64) vào `data/runtime/python`;
  - venv `tts/venv` với `piper-tts==1.8.0`, venv `tts/vieneu-venv` với `vieneu==3.8.5`;
  - chép script giọng đọc;
  - tải 5 file giọng Piper (`.onnx` + `.onnx.json`);
  - tải trước model VieNeu vào `models/hf`;
  - tải llama.cpp và gemma.
- Tải bằng `curl -L -C -` (tải tiếp được khi bị ngắt). Hiện tiến độ theo dung lượng thư mục. Có nút huỷ (`terminate` tiến trình).
- `DataLocation.current()` tìm thư mục dữ liệu theo thứ tự:
  1. biến môi trường `LIVESUB_DATA`;
  2. UserDefaults `dataDirectory`;
  3. thư mục `data` cạnh app;
  4. `~/Desktop/CLOUDE THƯ MỤC LÀM VIỆC/LiveSub/data`;
  5. `~/TA-LiveSub Data`.
- Lần đầu mở mà chưa có model nào thì tự mở trang Cài đặt.

### 4.10 Gửi phụ đề qua LAN (SubtitleRelay.swift)
Xem giao thức ở mục 7.3.
- `start()` / `stop()`, `sendSubtitle(original, translation, final)`, `sendStyle(fontSize, opacity, showOriginal, roi)`, `clear()`.
- Bản dịch đang chạy dần được gộp, tối đa khoảng 12 lần/s (80 ms).
- `@Published` có `isRunning`, `clients`, `lastError`, `code`. `localAddresses()` cho biết IP để hiện lên giao diện.
- `AppController` theo dõi `engine.$currentTranslation` (gửi bản chạy dần) và `engine.$history.last` (gửi câu đã xong) bằng Combine.

### 4.11 Giao diện (ContentView.swift, SetupView.swift, Overlay.swift)
`HSplitView` gồm hai cột.

**Cột trái `SettingsPanel`** (Form chia Section):
- nút "Cài đặt model…" và đường dẫn dữ liệu;
- **Nguồn**: Hình (nhóm Thiết bị / Toàn màn hình / Cửa sổ, nút ↻), Âm thanh;
- **Chế độ dịch**: OCR hoặc Âm thanh; segmented "Phụ đề" (Dịch game / Đọc sub / Tự động); ngôn ngữ gốc (ẩn khi Đọc sub); thanh trượt nhịp quét 0,2–1,5 s;
- **Bộ dịch**: Model local (Tích hợp sẵn / LM Studio / Ollama) hoặc API; công tắc "Tách tên người nói"; ô "Tên giữ nguyên"; nút "Thử kết nối";
- **Đọc bản dịch**: bật/tắt, "Đọc cả tên người nói", bộ giọng (Apple / Neural nhanh / Neural cao cấp), giọng chia nhóm Nam/Nữ, tốc độ 0,8–1,5, âm lượng, cách xử lý "Thoại dồn dập", nút "Nghe thử";
- **Phụ đề trên máy Windows (mạng LAN)**: công tắc, mã ghép nối, IP, trạng thái, nút "Gửi phụ đề thử";
- **Khung phụ đề nổi**: hiện câu gốc, cỡ chữ 16–60, độ mờ nền;
- nút **Bắt đầu / Dừng** (⌘↩) và nút hiện khung nổi.

**Cột phải `MainPanel`**:
- `PreviewRegionView`: ảnh xem trước + **khung vàng ROI**. Kéo trong khung để di chuyển, kéo 4 góc để đổi cỡ, kéo ở ngoài để vẽ khung mới. **Giữ Space** thì khung chạy theo con trỏ (`SpaceKeyMonitor`).
- `StatusBar`: thời gian OCR / dịch, số ký tự đọc được.
- `CurrentSubtitle`, `HistoryList` (có nút Xoá).

`OverlayController`: NSPanel trong suốt, `.floating`, có trên mọi Space, kéo thả và đổi cỡ được. Hiện câu gốc (nếu bật) và bản dịch (tối đa 4 dòng, tự thu nhỏ chữ).

### 4.12 Nối dây (App.swift → `AppController`, `@MainActor`)
- Sở hữu `settings`, `engine`, `capture`, `overlay`, `appleVoice`, `piperVoice`, `vieneuVoice`, `setup`, `relay`.
- `capture.onVideoFrame` → `engine.handleVideoFrame`; `capture.onAudio` → `engine.handleAudio`.
- `settings.objectWillChange` → `applySpeech()` + `applyRelay()`: mọi thay đổi có hiệu lực ngay, kể cả khi đang chạy.
- `start()`:
  1. Đọc sub thì `translator = nil`, không bật llama.
  2. Ngược lại `makeTranslator()`, rồi `prepareBuiltin()` nếu đang chọn Tích hợp sẵn.
  3. Chế độ âm thanh thì xin quyền Speech.
  4. `engine.start(…)`, rồi `capture.start(…)`.
- `reloadVoices()` chạy sau khi cài xong hoặc đổi thư mục dữ liệu.

---

## 5. Mô hình luồng (threading)
| Luồng | Việc |
|---|---|
| main | giao diện, `TranslatorEngine` (phần dịch, hàng đợi), `Speaker`, `AppController`, phát âm thanh |
| `livesub.video` | khung hình từ camera/SCStream, timer quét lại khung cuối |
| `livesub.ocr` | Vision OCR + `TextStabilizer` (chỉ chạy trên hàng đợi này) |
| `livesub.audio` / `livesub.speech` | âm thanh vào, Apple Speech |
| `livesub.voice.<kind>` | đọc/ghi pipe với tiến trình Python giọng đọc |
| `livesub.relay` | NWListener TCP, socket UDP dò tìm |
| Swift `Task` | gọi API dịch (streaming), cài đặt model |

Trạng thái `frame*` trong Engine được bảo vệ bằng `NSLock`.

---

## 6. Cài đặt (UserDefaults; API key nằm trong Keychain, service `"LiveSub"`, account = mã nhà cung cấp)
| Khoá | Mặc định | Ghi chú |
|---|---|---|
| `mode` | `ocr` | `ocr` / `audio` |
| `language` | `en` | `en`, `ja`, `zh-Hans`, `zh-Hant`, `ko` |
| `subtitleAction` | `translate` | `translate` / `read` / `auto` |
| `backend` | `api` | `local` / `api` |
| `localProvider`, `localBaseURL`, `localModel` | `builtin`, `http://127.0.0.1:8089/v1`, `local` | |
| `apiProvider`, `apiBaseURL`, `apiModel` | `anthropic`, `https://api.anthropic.com`, `claude-opus-5-5` | |
| `ocrInterval` | 0.4 | giây |
| `stableFrames` | 2 | |
| `contextLines` | 3 | |
| `roi` | [0.05, 0.65, 0.9, 0.3] | x, y, w, h chuẩn hoá, gốc trên trái |
| `overlayFontSize`, `overlayOpacity`, `showOriginal` | 28, 0.6, true | |
| `relayEnabled`, `relayCode` | false, 4 số ngẫu nhiên | |
| `speakEnabled`, `speakEngine` | true, `piper` | `apple` / `piper` / `vieneu` |
| `speakSpeed`, `speakVolume`, `speakBacklog` | 1.0, 1, `speedUp` | |
| `speakVoiceID`, `piperVoiceID`, `vieneuVoiceID` | "", `tramvang`, `Thiện Minh` | |
| `splitSpeakerNames`, `readSpeakerNames`, `characterNames` | true, false, "" | |
| `videoSourceID`, `audioSourceID` | "" | |
| `dataDirectory`, `setupPrompted` | | |

---

## 7. Giao diện với bên ngoài

### 7.1 Thư mục dữ liệu
```
<data>/
├─ runtime/python/            # Python standalone
├─ runtime/llama/llama-server # + thư viện llama.cpp
├─ runtime/llama-server.log
├─ tts/venv/                  # piper-tts
├─ tts/vieneu-venv/           # vieneu
├─ tts/piper_server.py, vieneu_server.py
├─ models/piper/*.onnx(.json)
├─ models/hf/hub/models--pnnbao-ump--VieNeu-TTS-v3-Turbo …
└─ models/llm/gemma-3-4B-it-QAT-Q4_0.gguf
```

### 7.2 Máy chủ giọng đọc: stdin/stdout, số nguyên `uint32` little-endian
- Khởi động xong, máy chủ ghi `1`.
- Mỗi yêu cầu là một dòng JSON trên stdin:
  - Piper: `{"text", "model", "speaker_id"?, "length_scale"?}`;
  - VieNeu: `{"text", "voice", "speed"?}`. Bản Mac không gửi `speed`, mà tự đổi tốc độ khi phát.
- Máy chủ trả lời theo thứ tự: `sample_rate`, rồi lặp `[N][N byte PCM int16 mono]`, cuối cùng là `0`.
- Lỗi ở một câu không làm sập máy chủ.
- Piper: nếu đường dẫn tới dữ liệu espeak dài quá 100 byte thì tạo symlink `/tmp/talivesub-espeak-<uid>`.
- VieNeu chạy `fp32`, vì bản int8 bị méo tiếng trên Apple Silicon.

### 7.3 LAN relay (app Windows Overlay đang dùng, **giữ nguyên tương thích**)
- **TCP 47800**, mỗi dòng một JSON (NDJSON).
  - Máy nhận gửi `{"type":"hello","code":"<4 số>","name":"PC"}`.
  - Mac trả `{"type":"welcome","name":…}` hoặc `{"type":"denied","reason":…}`.
  - Sau đó Mac gửi:
    - `{"type":"sub","original","translation","final"}`;
    - `{"type":"style","fontSize","opacity","showOriginal","roi":[x,y,w,h]}`;
    - `{"type":"clear"}`.
  - Máy nhận gửi `ping` mỗi 3 s, Mac trả `pong`.
- **UDP 47801**: máy nhận broadcast `TA-LIVESUB?`, Mac trả `{"type":"here","app":"TA-LiveSub","name","port"}`.
- Nhờ có `NSLocalNetworkUsageDescription` trong Info.plist nên macOS mới cho dùng mạng nội bộ.

### 7.4 Quyền của macOS (Info.plist)
Camera, Micro, Nhận dạng giọng nói, Mạng nội bộ, Continuity Camera, `NSAllowsLocalNetworking`.
Quyền **Ghi màn hình** chỉ xin khi chọn nguồn là màn hình hoặc cửa sổ. Cấp xong phải tắt hẳn app rồi mở lại.

---

## 8. Biến môi trường để kiểm tra lỗi
| Biến | Tác dụng |
|---|---|
| `LIVESUB_DATA=/path` | ép dùng thư mục dữ liệu này |
| `LIVESUB_DEBUG=/path.log` | ghi log (`debugLog`): giọng đọc, đổi thiết bị phát |
| `LIVESUB_DUMP=/path.png` | lưu khung hình đang chụp |
| `LIVESUB_OCRDUMP=/path` | lưu ảnh đã cắt đưa vào OCR + thông tin ROI |

---

## 9. Bảng đối chiếu Mac ↔ Windows (để mang tính năng V2 sang)
| Việc | macOS (bản này) | Windows |
|---|---|---|
| Giao diện | SwiftUI (`ContentView.swift`) | PySide6 (`ui_main.py`, `ui_widgets.py`, `theme.py`) |
| Chụp hình | AVCaptureSession + ScreenCaptureKit | mss + PrintWindow (`capture.py`) |
| OCR nước ngoài | Apple Vision | RapidOCR (`ocr.py`) |
| OCR tiếng Việt | Apple Vision `vi-VT` | Windows.Media.Ocr (winrt) |
| Nghe lời thoại | Apple Speech (`Speech.swift`) | WASAPI loopback + whisper.cpp (`audio_in.py`) |
| Model dịch tích hợp | llama.cpp Metal, cổng 8089 | llama.cpp Vulkan, cổng 8089 (`servers.py`) |
| Giọng hệ thống | AVSpeechSynthesizer | SAPI (`tts.py`) |
| Giọng neural | `NeuralBackend.swift` + cùng script Python | `tts.py` + cùng script Python |
| Bộ lọc chống lặp | `TextStabilizer` (OCR.swift) | `TextStabilizer` (`textutil.py`), cùng thuật toán |
| Tách tên | `DialogueParser` (Dialogue.swift) | `dialogue.py` |
| Prompt và tham số dịch | `Translator.swift` | `translator.py` (cùng prompt) |
| Bộ điều phối | `TranslatorEngine` (Engine.swift) | `engine.py` |
| Cài đặt | UserDefaults + Keychain | JSON trong `%APPDATA%\TA-LiveSub` + keyring |
| Trang cài model | `SetupManager` (DataSetup.swift) | `setup_manager.py`, `ui_setup.py` |
| Phụ đề nổi | NSPanel (Overlay.swift) | `OverlayWindow` (click xuyên) |
| LAN relay | Mac gửi (`SubtitleRelay.swift`) | Overlay nhận (`windows-overlay/overlay_app.py`) |

Khi chuyển một tính năng V2 từ Python sang Swift:
- logic thuần (văn bản, quy tắc, prompt) đặt vào `LiveSubCore`, viết `public` và **không** import AppKit/SwiftUI;
- phần dùng hệ thống (chụp hình, âm thanh, cửa sổ) đặt vào `LiveSubMac`;
- cài đặt mới thêm thuộc tính `@Published` trong `AppSettings` với khoá UserDefaults **mới** và giá trị mặc định an toàn, rồi nối vào `applySpeech()` / `applyRelay()` hoặc `engine.start` trong `AppController`.

---

## 10. Đã kiểm chứng trên Mac (đừng làm hỏng)
- Cài mọi model từ thư mục trống bằng trang Cài đặt.
- Dịch bằng model tích hợp khoảng 1,2 s mỗi câu.
- Đổi loa ↔ tai nghe không mất tiếng.
- Tách tên người nói: không đọc tên, giữ tên được gọi trong câu, tốc độ dịch không đổi.
- Không còn kẹt dịch vì lặp từ.
- Đọc sub khoảng 0,2 s.
- Chống đọc lặp khi chữ đứng yên lâu (bộ lọc mới tốn khoảng 0,16 ms mỗi lần quét).
- LAN relay: dò tìm, kiểm tra mã ghép nối, gửi phụ đề thử.

---

## 11. Kết quả bàn giao mong muốn từ phía Windows
1. Các file Swift đã sửa hoặc thêm, giữ đúng cây thư mục trên, đóng thành zip hoặc chép nguyên thư mục `Sources/`.
2. `docs/THAY-DOI-0.2.md`: danh sách tính năng V2 đã mang sang, file nào sửa gì, cài đặt mới (khoá và mặc định), các điểm cần bên Mac kiểm tra kỹ.
3. Không đổi giao thức 7.2 và 7.3 khi chưa có lý do. Nếu buộc phải đổi, ghi rõ để cập nhật cả app Overlay.
4. Không đưa mã lên GitHub hay dịch vụ ngoài. Không đưa vào thông tin cá nhân của người dùng.
