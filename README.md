# TA-LiveSub

Dịch phụ đề game và video **theo thời gian thực** sang tiếng Việt rồi đọc lên bằng giọng AI.
App đọc thẳng màn hình hoặc cửa sổ game trên chính máy: không cần OBS hay capture card.
Có bản **Windows** (thư mục gốc của kho), bản **Mac** chip Apple (thư mục [`mac/`](mac)) và **TA-LiveSub Server**
(chạy trên máy thứ hai trong nhà, dùng chung cho TA-LiveSub và các app khác).

## Tính năng

- **Quét phụ đề trên màn hình (OCR)**: tiếng Anh, Nhật, Trung, Hàn; tự dò vị trí phụ đề.
- **Đọc sub**: game đã có Vietsub thì đọc thẳng phụ đề tiếng Việt, không cần dịch.
- **Nghe âm thanh**: nghe tiếng phát ra loa rồi dịch (Whisper).
- **Dịch offline** bằng model tích hợp (Gemma 3 4B), hoặc **LM Studio / Ollama**, hoặc API (Claude, OpenAI, Gemini…).
- **Tự dò LM Studio trong mạng nhà**: có máy chủ AI riêng chạy LM Studio thì app tự tìm thấy, không cần gõ IP.
- **Giọng đọc tiếng Việt**: Piper (rất nhanh) và VieNeu (tự nhiên nhất, 48 kHz).
- **Phụ đề nổi** đè lên game, **lọc từ vi phạm** khi livestream.
- **Máy ngoài (mới ở 3.0)**: có máy thứ hai trong nhà thì cài **TA-LiveSub Server** lên đó để nó dịch và tạo giọng đọc.
  Máy chơi game chỉ quét chữ, hiện phụ đề và phát tiếng, nên nhẹ hơn. Máy ngoài tạo sẵn giọng câu sau trong lúc câu
  trước đang đọc, nên giữa các câu không còn khoảng lặng.
- **Bản vá 3.1.1 / Mac 3.0.1 / Server 1.3.2 (18/12/2026)**: sửa lỗi cài giọng VieNeu báo `'tokenizers.Tokenizer' object has no attribute 'encode'` (thư viện tokenizers 1.0.0 ra ngày 16/12/2026 không tương thích với VieNeu; app nay khoá về bản cũ). Server 1.3.2 còn sửa phần LM Studio: chỉ nạp model khi bạn chọn, đổi model thì tự gỡ model cũ.
- **Mới ở 3.1**: máy chơi game chỉ gửi ảnh vùng phụ đề, máy ngoài tự quét chữ → dịch → đọc rồi gửi tiếng về
  (độ trễ thấp hơn). Chỉnh máy ngoài ngay trong app: quét chữ bằng CPU hay card đồ hoạ, số nhân CPU và số giọng
  đọc cùng lúc (máy chạy server không cần màn hình). Phím tắt **Ctrl+Shift+F8** để Bắt đầu / Dừng ngay trong game.

## Tải và cài

### Bản Windows

1. Vào mục **[Releases](../../releases)** của trang này, tải file **`TA-LiveSub-Setup-3.1.1.exe`**.
2. Chạy file cài. App cài cho riêng tài khoản đang dùng, không cần quyền Admin. Nếu Windows SmartScreen cảnh báo,
   bấm **More info → Run anyway** (app chưa mua chứng chỉ ký số). Mã nguồn đầy đủ nằm ngay trong kho này.
3. Lần đầu mở, trang **Cài đặt model** tự hiện:
   - **Chọn thư mục…** để lưu model. Nên chọn ổ còn trống nhiều, ví dụ `D:\TA-LiveSub Data`.
   - Bật mục cần dùng rồi bấm **Tải và cài đặt**. App tải model thẳng từ trang gốc (HuggingFace, GitHub).

   | Mục | Dung lượng | Dùng để |
   |---|---|---|
   | Giọng Neural nhanh (Piper) | ~510 MB | Đọc bản dịch, gần như tức thì |
   | Giọng Neural cao cấp (VieNeu) | ~1,6 GB | Đọc bản dịch tự nhiên nhất |
   | Model dịch offline (Gemma 3 4B) | ~2,4 GB | Dịch không cần mạng, chạy trên card đồ hoạ (Vulkan) |
   | Nghe giọng nói (Whisper) | ~1,3 GB (card NVIDIA) / ~215 MB (không có) | Chế độ Âm thanh |

### Bản Mac

1. Tải **`TA-LiveSub-3.0.1.dmg`** ở mục Releases, mở ra, kéo **TA-LiveSub** vào **Applications**.
2. Mở app lần đầu, macOS sẽ chặn (app chưa đăng ký với Apple): vào **System Settings → Privacy & Security**, kéo
   xuống, bấm **Open Anyway** rồi nhập mật khẩu máy. Từ lần sau mở bình thường.
3. App hỏi quyền **Ghi màn hình** và **Mạng cục bộ** thì bấm **Cho phép**. Bản Mac quét chữ bằng bộ OCR có sẵn của
   macOS (Apple Vision), dịch bằng model trên máy, LM Studio hoặc máy ngoài, đọc bằng Piper / VieNeu / giọng Apple.

Yêu cầu: Mac chip Apple (M1 trở lên), macOS 14 trở lên.

### TA-LiveSub Server (máy ngoài)

Tải **`TA-LiveSub-Server-Setup-1.3.2.exe`** và cài trên máy Windows thứ hai trong nhà (xem mục "Dùng máy ngoài" bên
dưới). Tường lửa Windows hỏi thì cho phép mạng **Private** (cổng 8765), để máy kia tìm thấy server.

## Cách dùng

1. **Nguồn**: chọn màn hình hoặc **cửa sổ game** (chụp được cả khi cửa sổ bị che). Game chạy *Fullscreen* độc quyền
   đôi khi cho hình đen: chuyển game sang **Borderless / Windowed fullscreen**.
2. Kéo **khung vàng** vào chỗ phụ đề (hoặc để chế độ tự dò). Kéo góc để đổi cỡ.
3. **Bộ dịch → Model local → Tích hợp sẵn** (hoặc LM Studio / API), bấm **Bắt đầu** (Ctrl+Enter, hoặc Ctrl+Shift+F8 khi đang trong game).
   Bấm **Phụ đề nổi** để hiện bản dịch đè lên game.

**Dùng LM Studio ở máy khác trong nhà:** trên máy chạy LM Studio, vào tab *Developer* → bật **Start Server** và
**Serve on Local Network** (cổng 1234). Trong TA-LiveSub chọn **Bộ dịch → Model local → LM Studio**: app tự dò và chọn máy,
hoặc bấm **Tìm máy** để dò lại.

**Dùng máy ngoài (TA-LiveSub Server):** trên máy thứ hai, cài **`TA-LiveSub-Server-Setup-1.3.2.exe`** rồi cài model
dịch và giọng đọc ngay trong cửa sổ server. Trong TA-LiveSub, chọn **Dịch và đọc trên → Máy ngoài**: app tự dò máy
chạy server trong mạng nhà (hoặc gõ IP máy đó). Bộ dịch chọn trên server; giọng đọc chọn trong app, tiếng phát ra loa
máy đang chơi game. Muốn máy chơi game nhẹ hơn nữa thì chọn thêm **Quét chữ (OCR) → Máy ngoài**: máy chơi game
chỉ chụp hình và cắt vùng phụ đề gửi đi, máy ngoài quét chữ (ưu tiên bằng card đồ hoạ). Mất kết nối giữa chừng thì app tự dịch tạm trên máy này (nếu đã cài model) và tự nối lại.

**Chế độ Âm thanh** nghe thẳng tiếng phát ra loa hoặc tai nghe của máy. Trong lúc app đang đọc bản dịch, nó tạm không
nghe để không tự dịch lại giọng đọc của mình.

**Giọng Windows**: muốn có giọng tiếng Việt có sẵn (Microsoft An), vào *Cài đặt → Thời gian & ngôn ngữ → Ngôn ngữ*
rồi thêm **Tiếng Việt**.

## Dữ liệu nằm ở đâu

- **App**: `%LOCALAPPDATA%\Programs\TA-LiveSub`. Gỡ trong *Cài đặt → Ứng dụng*.
- **Cài đặt**: `%APPDATA%\TA-LiveSub\settings.json`. API key lưu trong *Windows Credential Manager*, không nằm trong file.
- **Model, giọng đọc**: thư mục bạn chọn ở trang Cài đặt model. Gỡ app **không** xoá thư mục này.

## Tự tạo file cài từ mã nguồn

1. Tải mã nguồn (nút **Code → Download ZIP**, hoặc `git clone`).
2. Bấm đúp **`build.bat`**. Lần đầu cần mạng, mất khoảng 5–15 phút. Script tự tải Python riêng, thư viện,
   PyInstaller và Inno Setup vào thư mục `tools`, không cài gì vào hệ thống.
3. Xong, thư mục `Output` có **`TA-LiveSub-Setup-3.1.1.exe`**. File cài server: bấm đúp **`build-server.bat`**
   (chạy sau `build.bat`) → **`TA-LiveSub-Server-Setup-1.3.2.exe`**.

Chạy thử từ mã nguồn (không đóng gói): `python -m talivesub` trong thư mục này, sau khi `pip install -r requirements.txt`.

**Bản Mac** (thư mục `mac/`, cần Xcode Command Line Tools): `cd mac && ./build_app.sh` → `build/TA-LiveSub.app`;
đóng gói: `tools/make_dmg.sh` → `dist/TA-LiveSub-<phiên bản>.dmg`.

## Cấu trúc mã nguồn

| File | Việc |
|---|---|
| `talivesub/capture.py` | Chụp màn hình (mss) và cửa sổ (PrintWindow) |
| `talivesub/ocr.py`, `tess.py` | Quét chữ bằng RapidOCR (onnxruntime) và Tesseract (tiếng Việt) |
| `talivesub/audio_in.py` | Thu tiếng máy tính (WASAPI loopback), cắt câu, gửi Whisper |
| `talivesub/translator.py` | Dịch: OpenAI-compatible và Anthropic, streaming |
| `talivesub/lan_lm.py` | Tự dò LM Studio trong mạng nhà |
| `talivesub/tts.py` | Đọc bản dịch: Windows SAPI, Piper, VieNeu |
| `talivesub/servers.py` | Chạy llama.cpp và whisper.cpp ở nền |
| `talivesub/remote.py`, `remote_backend.py` | Chế độ Máy ngoài: nói chuyện với TA-LiveSub Server, phát tiếng theo thứ tự |
| `talivesub_server/` | TA-LiveSub Server (dịch + giọng đọc cho máy khác trong mạng nhà) |
| `talivesub/setup_manager.py` | Trang Cài đặt model: tải và cài từng mục |
| `talivesub/ui_*.py` | Giao diện (PySide6) |
| `resources/tts/*.py` | Script giọng đọc (Piper, VieNeu), dùng chung với bản Mac |
| `scripts/collect_licenses.py` | Gom giấy phép các thư viện vào app lúc build |
| `scripts/make_icon.py` | Vẽ logo app (`resources/icon.png`) bằng hình khối, không dùng font hay hình có sẵn |
| `mac/` | Bản Mac (Swift): `Sources/LiveSubCore` (lõi: OCR, dịch, giọng, máy ngoài), `Sources/LiveSubMac` (giao diện) |
| `installer.iss`, `installer-license.txt` | File cài (Inno Setup) và trang giấy phép người cài phải đồng ý |

## Giấy phép và ghi công

- Mã nguồn TA-LiveSub (Windows, Server và Mac): **[MIT](LICENSE)**. Ghi công riêng của bản Mac: [`mac/THIRD_PARTY_NOTICES.md`](mac/THIRD_PARTY_NOTICES.md). Logo do dự án tự thiết kế (vẽ bằng `scripts/make_icon.py`), cùng giấy phép MIT.
- Thư viện, model và giọng đọc của bên thứ ba giữ giấy phép riêng, ghi công đầy đủ trong
  **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**. Trong app: **Model & giọng đọc → Giấy phép & ghi công**.
- Lúc cài, file cài hiện trang giấy phép (MIT + thư viện, model đi kèm) để người dùng đồng ý trước khi cài.
- Model **không** nằm trong kho này hay trong file cài: app tải từ trang gốc khi bạn bấm Cài đặt model. Khi dùng, bạn
  tuân theo giấy phép của từng model, ví dụ model dịch Gemma 3 theo
  [Gemma Terms of Use](https://gemma.ai/resources/terms/) và [Prohibited Use Policy](https://gemma.ai/resources/prohibited-use/).
- Nội dung game, phim bạn dịch thuộc bản quyền của chủ sở hữu. Khi đăng video hay livestream, hãy tuân theo chính sách
  của nhà phát hành game và nền tảng.
