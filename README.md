# TA-LiveSub cho Windows

Dịch phụ đề game và video **theo thời gian thực** sang tiếng Việt rồi đọc lên bằng giọng AI.
App đọc thẳng màn hình hoặc cửa sổ game trên chính máy Windows: không cần OBS hay capture card.

## Tính năng

- **Quét phụ đề trên màn hình (OCR)**: tiếng Anh, Nhật, Trung, Hàn; tự dò vị trí phụ đề.
- **Đọc sub**: game đã có Vietsub thì đọc thẳng phụ đề tiếng Việt, không cần dịch.
- **Nghe âm thanh**: nghe tiếng phát ra loa rồi dịch (Whisper).
- **Dịch offline** bằng model tích hợp (Gemma 3 4B), hoặc **LM Studio / Ollama**, hoặc API (Claude, OpenAI, Gemini…).
- **Tự dò LM Studio trong mạng nhà**: có máy chủ AI riêng chạy LM Studio thì app tự tìm thấy, không cần gõ IP.
- **Giọng đọc tiếng Việt**: Piper (rất nhanh) và VieNeu (tự nhiên nhất, 48 kHz).
- **Phụ đề nổi** đè lên game, **lọc từ vi phạm** khi livestream.

## Tải và cài

1. Vào mục **[Releases](../../releases)** của trang này, tải file **`TA-LiveSub-Setup-2.5.exe`**.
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

## Cách dùng

1. **Nguồn**: chọn màn hình hoặc **cửa sổ game** (chụp được cả khi cửa sổ bị che). Game chạy *Fullscreen* độc quyền
   đôi khi cho hình đen: chuyển game sang **Borderless / Windowed fullscreen**.
2. Kéo **khung vàng** vào chỗ phụ đề (hoặc để chế độ tự dò). Kéo góc để đổi cỡ.
3. **Bộ dịch → Model local → Tích hợp sẵn** (hoặc LM Studio / API), bấm **Bắt đầu** (Ctrl+Enter).
   Bấm **Phụ đề nổi** để hiện bản dịch đè lên game.

**Dùng LM Studio ở máy khác trong nhà:** trên máy chạy LM Studio, vào tab *Developer* → bật **Start Server** và
**Serve on Local Network** (cổng 1234). Trong TA-LiveSub chọn **Bộ dịch → Model local → LM Studio**: app tự dò và chọn máy,
hoặc bấm **Tìm máy** để dò lại.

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
3. Xong, thư mục `Output` có **`TA-LiveSub-Setup-2.5.exe`**.

Chạy thử từ mã nguồn (không đóng gói): `python -m talivesub` trong thư mục này, sau khi `pip install -r requirements.txt`.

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
| `talivesub/setup_manager.py` | Trang Cài đặt model: tải và cài từng mục |
| `talivesub/ui_*.py` | Giao diện (PySide6) |
| `resources/tts/*.py` | Script giọng đọc (Piper, VieNeu), dùng chung với bản Mac |
| `scripts/collect_licenses.py` | Gom giấy phép các thư viện vào app lúc build |
| `scripts/make_icon.py` | Vẽ logo app (`resources/icon.png`) bằng hình khối, không dùng font hay hình có sẵn |
| `installer.iss`, `installer-license.txt` | File cài (Inno Setup) và trang giấy phép người cài phải đồng ý |

## Giấy phép và ghi công

- Mã nguồn TA-LiveSub: **[MIT](LICENSE)**. Logo do dự án tự thiết kế (vẽ bằng `scripts/make_icon.py`), cùng giấy phép MIT.
- Thư viện, model và giọng đọc của bên thứ ba giữ giấy phép riêng, ghi công đầy đủ trong
  **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**. Trong app: **Model & giọng đọc → Giấy phép & ghi công**.
- Lúc cài, file cài hiện trang giấy phép (MIT + thư viện, model đi kèm) để người dùng đồng ý trước khi cài.
- Model **không** nằm trong kho này hay trong file cài: app tải từ trang gốc khi bạn bấm Cài đặt model. Khi dùng, bạn
  tuân theo giấy phép của từng model, ví dụ model dịch Gemma 3 theo
  [Gemma Terms of Use](https://gemma.ai/resources/terms/) và [Prohibited Use Policy](https://gemma.ai/resources/prohibited-use/).
- Nội dung game, phim bạn dịch thuộc bản quyền của chủ sở hữu. Khi đăng video hay livestream, hãy tuân theo chính sách
  của nhà phát hành game và nền tảng.
