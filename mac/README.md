# TA-LiveSub: dịch game và video realtime trên Mac

App lấy hình (và tiếng) từ **capture card**, camera hoặc iPhone (Continuity Camera), hoặc từ chính **màn hình Mac**, rồi:

- **OCR màn hình**: dùng Apple Vision quét vùng chữ bạn chọn, sau đó dịch.
- **Âm thanh**: dùng Apple Speech nhận lời thoại, tách câu khi người nói ngừng, sau đó dịch.

Bộ dịch có hai lựa chọn: **model local** (Ollama, LM Studio) hoặc **API** (Claude, OpenAI, Gemini, DeepSeek, Groq hay bất kỳ dịch vụ nào chuẩn OpenAI). Bản dịch hiện trong app và trong một **khung phụ đề nổi** luôn nằm trên cùng.

**Mới ở 3.0.0: Máy ngoài.** Có máy thứ hai trong nhà chạy **TA-LiveSub Server** (bản Windows) thì máy đó dịch và tạo
giọng đọc, Mac chỉ quét chữ, hiện phụ đề và phát tiếng (xem mục 2b).

## 1. Build

Chỉ cần Command Line Tools, máy bạn đã có sẵn.

```bash
./build_app.sh
open build/TA-LiveSub.app
```

Lần đầu chạy, macOS sẽ hỏi quyền **Camera**, **Micro**, **Nhận dạng giọng nói** và **Ghi màn hình** (chỉ hỏi khi bạn chọn nguồn là màn hình Mac). Sau khi cấp quyền Ghi màn hình, bạn phải tắt app rồi mở lại.

> Nếu macOS chặn mở app: chuột phải vào TA-LiveSub.app, chọn **Mở**. App được ký ad-hoc nên không có chứng chỉ Apple.

## 2. Cách dùng

1. **Nguồn > Hình**: danh sách chia thành 3 nhóm:
   - **Thiết bị**: capture card, camera, iPhone.
   - **Toàn màn hình**: cả màn hình Mac.
   - **Cửa sổ** 🪟: chỉ một cửa sổ, giống "Window Capture" của OBS. Cửa sổ bị che vẫn chụp được, rất hợp với YouTube trong Chrome hoặc game chạy cửa sổ.

   Bấm ↻ sau khi cắm card hoặc mở cửa sổ mới. Nhóm Cửa sổ chỉ hiện khi LiveSub đã có quyền Ghi màn hình.
2. **Chế độ**: chọn OCR màn hình hoặc Âm thanh, rồi chọn ngôn ngữ gốc.
3. **Bộ dịch**: chọn Model local hoặc API, rồi bấm **Thử kết nối**.
4. Bấm **Bắt đầu** (⌘↩). Ở chế độ OCR, chỉnh **khung vàng** trên khung xem trước:
   - **Kéo bên trong khung** để di chuyển.
   - **Kéo 4 ô vuông ở góc** để đổi kích thước.
   - **Kéo ở ngoài khung** để vẽ khung mới.
   - **Giữ phím Space** trong lúc chuột nằm trên khung xem trước: khung chạy theo con trỏ, thả Space là khung đặt xuống.

   Vùng càng sát khung thoại hoặc phụ đề thì quét càng nhanh và càng ít sai.
5. **Đọc bản dịch:** bật **Đọc to bản dịch**, rồi chọn **Bộ giọng** và **Giọng** (danh sách chia nhóm Nam / Nữ):

   | Bộ giọng | Số giọng | Tốc độ | Ghi chú |
   |---|---|---|---|
   | **Neural nhanh** (Piper) | 6 (1 nam, 5 nữ): Quang Huy, Mai, Ngọc Lan, Minh Anh, Thu Hà, Yến Nhi | ~0.2 giây/câu | Mặc định là giọng Quang Huy |
   | **Neural cao cấp** (VieNeu-TTS v3 Turbo) | 25 (14 nam, 11 nữ), đủ ba miền Bắc, Trung, Nam, nhiều phong cách | Bắt đầu đọc sau ~0.3–0.5 giây | Tự nhiên nhất, 48 kHz. Lần đầu bật mất ~5 giây để nạp model |
   | **Apple** (Linh) | Giọng có sẵn của macOS | Tức thì | |

   Mục **Thoại dồn dập** quyết định cách xử lý khi nhân vật nói nhanh hơn tốc độ đọc:
   - **Đọc hết câu, tự nhanh dần** (mặc định): không cắt câu đang đọc. Mỗi câu đang chờ làm tăng tốc độ thêm 20%, tối đa x1.6. Nếu có hơn 3 câu chờ thì bỏ câu cũ nhất.
   - **Giữ tốc độ:** đọc đủ mọi câu, nhưng có thể bị trễ so với hình.
   - **Ngắt câu cũ:** cách cũ.

   Ở chế độ Âm thanh, app tạm ngừng nghe trong lúc đang đọc để không tự dịch lại giọng đọc của chính nó.
5. Bấm **Phụ đề nổi** để mở khung phụ đề, kéo nó đặt cạnh màn hình game.

Một số mẹo:
- **Quét mỗi 0.3–0.5s** là đủ nhanh. Mục **Chữ đứng yên 2 lần** giúp tool không dịch khi game đang hiện chữ dở dang kiểu đánh máy.
- Câu đã dịch được lưu cache, gặp lại thì hiện ngay mà không tốn tiền API.

## 2b. Máy ngoài (TA-LiveSub Server)

1. Trên máy thứ hai (Windows) cài **TA-LiveSub Server** 1.2 trở lên, cài model dịch và giọng đọc ngay trong cửa sổ server.
2. Trong TA-LiveSub trên Mac, mục đầu tiên **Dịch và đọc trên → Máy ngoài**. Bấm **Tìm máy** (app dò cả mạng nhà
   trong vài giây) hoặc gõ IP máy đó vào ô **Địa chỉ**. Dòng trạng thái xanh "Đã kết nối…" là xong.
3. Bộ dịch chọn trên server. Giọng chọn trong app theo danh sách server gửi về; tiếng phát ra loa của Mac.
   Giọng Apple vẫn đọc trên Mac.
4. **Quét chữ (OCR):** mặc định **Máy này** (Apple Vision trên chip của Mac, nhanh và nhẹ). Chọn **Máy ngoài** thì Mac
   chỉ cắt vùng phụ đề gửi đi; lỗi hoặc chậm quá 2 giây thì tự quét trên Mac. Đọc sub và Tự động luôn quét trên Mac.
5. Mất kết nối giữa chừng: app tự dịch tạm trên Mac bằng bộ dịch đã chọn ở chế độ Máy này (nếu dùng được) và tự nối lại
   mỗi 3 giây. Lần đầu dùng, macOS hỏi quyền **Mạng cục bộ**: bấm Cho phép.

## 3. Bộ dịch

### API (nhanh nhất trên M1)
| Nhà cung cấp | Ghi chú |
|---|---|
| Anthropic (Claude) | Mặc định `claude-opus-5-5` (chất lượng cao nhất). Muốn rẻ và nhanh hơn nhiều thì chọn **Gợi ý > `claude-haiku-5-5`**. Tool gửi `effort: low` để giảm độ trễ |
| Gemini / OpenAI / DeepSeek / Groq | Dùng chuẩn OpenAI. Tên model gợi ý sẵn có thể đã cũ, sửa được trong ô Model |

API key được lưu trong **Keychain** của macOS, không lưu ra file.

### Model local

**Cách A: chạy ngay trên Mac M1 16GB**
- Cài Ollama (ollama.com) hoặc dùng **LM Studio** (máy bạn đã có). LM Studio ở máy khác trong nhà (bật *Serve on
  Local Network*): chọn **Phần mềm: LM Studio** rồi bấm **Tìm máy**, app tự dò và lấy danh sách model.
- Tải model: `ollama pull gemma3:4b`. Với LM Studio thì tải một model khoảng 3–4B, rồi bật Server ở tab Developer.
- Chip M1 thường có băng thông bộ nhớ thấp, nên model 4B mất khoảng 1–2 giây mỗi câu. Model 7B sẽ chậm hơn.

**Cách B: chạy trên PC Windows (RTX 3050)**, Mac gọi sang qua mạng LAN
- Trên Windows: cài Ollama, đặt biến môi trường `OLLAMA_HOST=0.0.0.0`, rồi `ollama pull gemma3:4b`.
- Trong LiveSub, mục Địa chỉ: `http://<IP-máy-Windows>:11434/v1`
- Lưu ý: nếu game nặng chiếm nhiều VRAM thì nên dùng model 4B hoặc chuyển sang API.

## 4. Nối capture card

```
PC Windows ──HDMI──► Capture card (có HDMI passthrough) ──HDMI──► Màn hình chơi game
                             └──USB──► MacBook (LiveSub)
```
- Card hiện trong danh sách dưới tên kiểu `📷 USB Video` hoặc tên hãng.
- Chế độ Âm thanh: ở mục **Âm thanh**, chọn thiết bị âm thanh của capture card.
- Nội dung có DRM (Netflix…) có thể ra màn hình đen. Game và YouTube thì bình thường.

## 5. Cấu trúc code (để sau này làm bản iPhone)

```
Sources/
  LiveSubCore/   ← dùng chung macOS + iOS (không phụ thuộc giao diện)
    Models.swift      ngôn ngữ, nhà cung cấp, kiểu dữ liệu
    OCR.swift         Apple Vision OCR + bộ lọc chữ đứng yên
    Speech.swift      Apple Speech, tách câu theo khoảng lặng
    Translator.swift  Claude (Messages API) + OpenAI-compatible, streaming, cache
    Settings.swift    cài đặt + Keychain
    Engine.swift      điều phối: khung hình/âm thanh → OCR/STT → dịch
    Remote.swift      giao thức TA-LiveSub Server (TCP 8765), dò máy trong mạng nhà
    RemoteSession.swift  kết nối luôn mở, hàng phát tiếng máy ngoài, quét chữ trên máy ngoài
    LanLM.swift       tự dò LM Studio trong mạng nhà
  LiveSubMac/    ← riêng macOS
    CaptureManager.swift  AVFoundation (capture card, camera) + ScreenCaptureKit
    ContentView.swift     giao diện SwiftUI
    Overlay.swift         khung phụ đề nổi
    App.swift
```

**Làm bản iPhone:** Vision, Speech và URLSession đều có sẵn trên iOS, nên `LiveSubCore` dùng lại nguyên vẹn. Chỉ cần viết thêm:
- Một `CaptureManager` cho iOS: dùng `AVCaptureSession` với camera sau, phần lớn code giống bản Mac (bỏ ScreenCaptureKit).
- Giao diện: camera toàn màn hình, chạm kéo để chọn vùng, phụ đề hiện đè lên hình.
- Yêu cầu: cài **Xcode** bản đầy đủ từ App Store. Một Apple ID miễn phí đủ để cài app lên iPhone của bạn (chứng chỉ có hạn 7 ngày). Muốn dùng lâu dài thì cần tài khoản Apple Developer.

## 6. Lưu ý kỹ thuật

- `build_app.sh` tự che file `module.modulemap` cũ còn sót trong Command Line Tools (lỗi `redefinition of module 'SwiftBridging'`) bằng VFS overlay, không sửa file hệ thống. Cách sửa gốc là cài lại Command Line Tools.
- Do lỗi trên, `swift build` (SwiftPM) hiện không chạy được trên máy này. `Package.swift` vẫn được giữ lại cho Xcode hoặc bản iOS sau này.

## Đóng gói file cài đặt (.dmg)

```bash
./tools/make_dmg.sh
```

File tạo ra: `dist/TA-LiveSub-<phiên bản>.dmg`. Mở file, kéo TA-LiveSub vào Applications. Bản cài trong Applications vẫn dùng thư mục `data` ở đây (model, giọng Neural).
Đổi số phiên bản trong `Resources/Info.plist` (CFBundleShortVersionString) trước khi đóng gói bản mới.

## Cài đặt model & giọng đọc (trang trong app)

Bấm **Cài đặt model…** ở đầu cột cài đặt (máy mới chưa có gì thì trang này tự mở):

1. **Chọn thư mục** lưu dữ liệu (mặc định `~/TA-LiveSub Data`). Chọn thư mục đang có file khác thì app tạo thư mục con `TA-LiveSub Data` cho gọn.
2. Tích chọn: Giọng Neural nhanh (Piper, ~510 MB), Giọng Neural cao cấp (VieNeu, ~1,5 GB), Model dịch offline (gemma 3 4B + llama.cpp, ~2,45 GB).
3. Bấm **Tải và cài đặt**. App tự tải Python riêng, thư viện, giọng và model. Mạng rớt thì bấm lại, app tải tiếp phần còn thiếu.

Model dịch offline dùng mục **Bộ dịch → Model local → Phần mềm: Tích hợp sẵn**, không cần LM Studio. Nếu thư mục dữ liệu đã có file gemma 3 4B của LM Studio thì app chỉ tải bộ chạy (~17 MB).

Trong thư mục dữ liệu: `runtime/` (Python, llama.cpp), `tts/` (môi trường giọng đọc), `models/` (giọng, model dịch). Đừng di chuyển thư mục sau khi cài; muốn đổi chỗ thì chọn thư mục mới và cài lại.
