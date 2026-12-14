# TA-LiveSub cho Mac: các thay đổi ở bản 3.0.0

Bản 3.0.0 (build 3) đưa các tính năng của **TA-LiveSub 3.0 cho Windows** sang Mac (nâng từ 0.2.0, ngày 14/12/2026).
Số phiên bản nhảy thẳng lên 3.0.0 để trùng với bản Windows có cùng tính năng.

Giữ nguyên:
- Bundle id `local.livesub.translator`, tên file chạy `LiveSub`, các khoá UserDefaults cũ.
- Giao thức máy chủ giọng đọc (stdin/stdout) và giao thức gửi phụ đề qua LAN (app Overlay).
- Chế độ **Máy này** chạy y như 0.2.0.
- Không sửa bản Windows và TA-LiveSub Server: bản Mac nói cùng giao thức với server 1.2.

Bộ cài cũ vẫn còn ở `dist/TA-LiveSub-0.2.0.dmg` (và 0.1.0). Mã trước khi nâng cấp: tag `truoc-3.0` (và `v0.2.0`).

## A. Máy ngoài: "Dịch và đọc trên: Máy này | Máy ngoài"

| File | Việc |
|---|---|
| `LiveSubCore/Remote.swift` (mới) | Giao thức TCP cổng 8765 giống `talivesub/remote.py`: khung `[loại u8][mã việc u32][độ dài u32][JSON/PCM]`, socket POSIX + luồng đọc riêng, `RemoteClient` (submit / cancel / ping), `RemoteJobs.pipeline/speak` (tách tên, che tên N1/N2 như Engine), `RemoteDiscovery.probe/scan` (dò dải /24, ~2,4 giây). |
| `LiveSubCore/RemoteSession.swift` (mới) | `RemoteSession`: kết nối luôn mở, tự nối lại mỗi 3 s, ping mỗi 3 s, hỏi lại thông tin server mỗi 10 s. `RemoteSpeaker`: hàng phát tiếng theo đúng thứ tự gửi, gom sẵn 0,6–3,5 s tuỳ tốc độ server, 3 cách xử lý thoại dồn dập như `Speaker`, server im 50 s thì bỏ câu, đổi loa/tai nghe thì dựng lại đường phát. `RemoteOCR`: quét chữ nhờ server. |
| `LiveSubCore/Engine.swift` | `remote`, `fallbackTranslator`, `remoteOCR`. Nhánh máy ngoài: chữ dịch dần, cache, lịch sử, bỏ câu server báo không phải phụ đề, chờ tối đa 45 s. Mất kết nối → câu đó dịch bằng bộ dịch của máy này. Đọc sub / câu trúng cache → chỉ nhờ server đọc. Giọng Apple → server chỉ dịch, Mac tự đọc. |
| `LiveSubCore/Settings.swift` | Khoá mới (bảng dưới). |
| `LiveSubMac/App.swift` | `AppController` giữ `remoteSession`, `remoteSpeaker`, `remoteOCR`; `applyRemote()` chọn giọng theo danh sách server (giọng đã chọn không có trên server thì lấy giọng đầu), lọc từ, quét chữ; `start()` nối thử 4 s, lỗi thì báo rõ và vẫn chạy (dịch tạm trên máy này nếu dùng được). Nút Tìm máy, dòng trạng thái. |
| `LiveSubMac/ContentView.swift` | Mục "Dịch và đọc trên" đầu cột cài đặt; mục Bộ dịch chỉ còn "Dịch trên máy ngoài: …"; `RemoteVoicePicker`; thanh trạng thái ghi "(máy ngoài)" khi quét chữ trên server. |
| `LiveSubMac/RemoteCheck.swift` (mới) | Lệnh kiểm tra không giao diện: `LiveSub --remotecheck [IP]`, `LiveSub --enginecheck IP`. |

**Khác bản Windows:**
- Tốc độ đọc: server luôn tạo tiếng ở ×1, Mac đổi tốc độ lúc phát bằng TimePitch (như giọng neural trên máy này).
- Quét chữ: mặc định **Máy này** (Apple Vision chạy trên Neural Engine, nhanh và nhẹ). "Máy ngoài" là tuỳ chọn thêm;
  chỉ dùng khi Dịch game. Đọc sub / Tự động luôn quét bằng Vision vì bộ quét tiếng Việt của server (Tesseract) kém hơn.
- Ảnh gửi server: PNG 3 kênh, byte ghi theo thứ tự B,G,R vào chỗ R,G,B, vì server (OpenCV) đọc PNG thành BGR
  nhưng chờ mảng RGB giống app Windows gửi.
- Nghe giọng nói vẫn bằng Apple Speech trên Mac (Windows: Whisper trên máy chơi game).

## B. Tự dò LM Studio trong mạng nhà (bản Windows 2.5)
- `LiveSubCore/LanLM.swift` (mới): port `lan_lm.py`: dò cổng 1234 trong dải /24, đọc `/api/v0/models` (biết model đang nạp), rơi về `/v1/models`.
- Bộ dịch → Model local → LM Studio: ô địa chỉ + **Tìm máy**, chọn máy tìm thấy, gợi ý model theo máy đó. Chọn LM Studio
  mà địa chỉ còn mặc định thì app tự dò. Lệnh thử: `LiveSub --lmscan`.

## C. Bỏ 3 giọng Piper giấy phép không rõ
- Trầm Vang, Điềm Đạm, Alto Trầm (`vnhellboy/vietnamese-piper-voices`) bị bỏ khỏi `VoiceCatalog` và trang Cài đặt model.
- Giọng mặc định: Quang Huy (`csa2`). Ai đang chọn 3 giọng cũ thì tự chuyển sang Quang Huy. File giọng cũ đã tải vẫn còn trong thư mục dữ liệu.

## D. Logo, giấy phép
- Logo "TA" + 2 dòng phụ đề + chấm đỏ, chép từ bản Windows (`resources/icon.png`). Bỏ logo hình cái tai (giống logo app Auditus).
- `THIRD_PARTY_NOTICES.md` (mới, viết riêng cho Mac) + cửa sổ **Giấy phép & ghi công** (`LiveSubMac/AboutView.swift`).
  `build_app.sh` chép file này và `LICENSE` vào app.

## Cài đặt mới (UserDefaults)
| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `compute` | `local` | `local` = Máy này, `remote` = Máy ngoài |
| `remoteHost` | "" | Địa chỉ máy chạy TA-LiveSub Server |
| `ocrWhere` | `local` | Khi dùng máy ngoài: quét chữ trên Mac hay nhờ máy ngoài |

`piperVoiceID` mặc định đổi từ `tramvang` sang `csa2`.

## Đã thử (14/12/2026, MacBook ↔ Xeon chạy TA-LiveSub Server 1.2, Turbo tắt)
- Dò server: thấy Xeon sau 2,4 giây. Ping 4–7 ms (Wi-Fi).
- Dịch qua máy ngoài: 0,4–1 giây/câu, giữ tên (Soap, Gaz), hiện dần 10–17 lần mỗi câu.
- Dịch + đọc: VieNeu tiếng đầu ~1,5 s, Piper ~0,6 s. Chỉ đọc: VieNeu ~0,5 s, Piper ~0,15 s.
- Hàng phát 3 câu VieNeu nối tiếp: 7 giây cho ~6–7 giây tiếng (không khoảng lặng). Bấm Dừng giữa câu: im ngay.
- Engine (giả lập 5 câu): 0,86–0,98 s/câu, câu lặp lấy từ cache, giữ "Price:" / "Valeria:". Mất kết nối, chưa có model trên máy này: báo "Mất kết nối máy ngoài, đang thử nối lại…".
- Quét chữ trên máy ngoài: đọc đúng phụ đề dựng sẵn, ~184 ms/lần; dò dòng chữ trả đúng vị trí.
- Dò LM Studio: thấy LM Studio trên Xeon (4 model) sau 2,4 giây.

## Chưa thử (cần người dùng mở app trên MacBook)
- Giao diện mục mới, nghe tiếng thật, đổi loa ↔ tai nghe khi dùng máy ngoài, chạy với game / capture card thật.
