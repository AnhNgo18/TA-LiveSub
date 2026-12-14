# TA-LiveSub cho Mac — các thay đổi ở bản 0.2.0

Bản 0.2.0 (build 2) đưa các tính năng của bản Windows 2.0 sang Mac. Việc nâng cấp làm theo `NANG-CAP-MAC-0.2.0.md`.
Những thứ vẫn giữ nguyên:
- Bundle id `local.livesub.translator`, tên file chạy `LiveSub`, và các khoá UserDefaults cũ.
- Giao thức stdin/stdout của bộ đọc Neural.
- Giao thức gửi phụ đề qua LAN.

Bộ cài cũ vẫn còn ở `dist/TA-LiveSub-0.1.0.dmg`, có thêm một bản sao ở `dist/ban-cu/`. Muốn quay lại bản cũ thì cài lại dmg 0.1.0, cài đặt người dùng vẫn được giữ nguyên.

## A. Giọng đọc không còn im hẳn
- **`data/tts/piper_server.py` và `vieneu_server.py`**: trước đây, nếu lỗi xảy ra sau khi đã gửi tần số mẫu, server gửi tần số lần thứ hai, làm lệch luồng dữ liệu. Giờ server chỉ gửi tần số dự phòng khi chưa gửi lần nào.
- **`NeuralBackend.swift`**:
  - Có bộ canh giờ: server im quá 30 giây thì bị tắt, và câu sau tự khởi động server mới.
  - Kiểm tra dữ liệu nhận về: tần số phải nằm trong 4000–192000, mỗi khúc không quá 64 MB và phải đủ byte. Sai thì khởi động lại server.
  - Mỗi lần khởi động, script trong app (`Resources/tts/*.py`) được chép đè lên `data/tts/*.py` nếu nội dung khác nhau. Nhờ vậy máy cài bằng dmg cũng nhận bản sửa.

## B. Piper đọc nhanh thật
- Piper không đổi `length_scale` nữa. Tốc độ được chỉnh bằng TimePitch khi phát, giống VieNeu.
- Khi đọc dồn câu, tốc độ tăng tối đa ×1,4 (`Speaker.maxCatchUpSpeed`). Tốc độ người dùng tự chọn vẫn được giữ.

## C. Xét chữ đứng yên theo từng dòng
- `TextStabilizer` trong `OCR.swift` được viết lại, port từ `textutil.py`:
  - Mỗi dòng tự đếm số lần quét.
  - Dòng vắng 1 lần quét vẫn giữ số đếm.
  - Dòng đã sẵn sàng chờ tối đa 2 lần quét để đọc chung với dòng kia.
  - Dòng phải đứng yên ít nhất 0,25 giây.
- Kết quả: phụ đề 2 dòng mà một dòng lúc đọc được lúc không vẫn được đọc một lần, đủ cả hai dòng, đúng thứ tự.

## D. Chống "đọc sảng"
- `Quality.swift` có các hàm:
  - `isMeaningful`: bỏ rác OCR như "x3", "Il1", "| |".
  - `isSkip`: nhận ra khi model trả `<skip>`.
  - `looksHallucinated`: nhận ra bản dịch dài bất thường hoặc lẫn chữ Trung/Nhật/Hàn.
- `Translator.swift`:
  - Prompt dặn model trả `<skip>` khi chữ không phải lời thoại.
  - Xoá ký tự Thái, Ả Rập, Hindi… bị chèn lạc.
  - Timeout 20 giây.
- `Engine.swift`:
  - Câu bị bỏ qua được nhớ 60 giây, không gửi đi dịch lại.
  - Ngữ cảnh chỉ lấy các câu trong 45 giây gần nhất.
  - Bản dịch dở bắt đầu bằng "<" thì không hiện.

## E. Livestream an toàn
- `WordFilter.swift` dùng danh sách từ VI/EN chép nguyên từ `wordfilter.py`:
  - Hiện trên màn hình, khung nổi và máy Windows: từ vi phạm thành `***`.
  - Khi đọc: từ vi phạm bị bỏ hẳn và dấu câu thừa được dọn.
- Khi bật, prompt có thêm `safeRules`: model chỉ thay đúng từ vi phạm, giữ giọng điệu nhân vật.
- Bạo lực trong cốt truyện game không bị che. Chỉ che lời đe doạ nhắm vào người, ví dụ "tao giết mày".
- Giao diện: mục "Livestream an toàn" gồm công tắc "Lọc từ vi phạm" và ô "Chặn thêm".

## F. Vùng quét tự động
- `SubtitleLocator.swift`, port từ `autoroi.py`:
  - Dò dòng chữ ở phần màn hình từ 45% trở xuống.
  - Giữ dòng giống phụ đề: căn giữa, đủ dài, cao vừa cỡ chữ.
  - Bao quanh các dòng thấy trong 5 phút gần nhất, luôn đủ chỗ cho 2 dòng.
- `OCREngine.detectLines`: Vision chế độ `.fast`, ảnh thu nhỏ ≤ 1024 px. Lỗi thì thử lại bằng `.accurate`.
- Ở chế độ tự động, `recognize(centerOnly:)` bỏ các dòng nằm lệch hẳn sang một bên (chữ HUD).
- `Engine`: việc dò chạy trên luồng riêng `livesub.locate`, mỗi 1,5 giây khi chưa thấy phụ đề và mỗi 4 giây khi đã thấy. Mỗi lần vùng dời, `onAutoROI` được gọi để lưu vào `roiAuto`.
- Giao diện:
  - Mục "Vùng quét: Tự động | Thủ công".
  - Kéo khung vàng hoặc giữ Space sẽ tự chuyển sang Thủ công, bắt đầu từ vùng đang dùng.
  - Khi ở Tự động, nhãn khung xem trước là "Vùng quét chữ · tự dò theo phụ đề".
- Gửi qua LAN và lúc bắt đầu chạy đều dùng vùng đang dùng thật (`activeROI`).

## G. Quét nhanh hơn
- Thanh "Quét mỗi" bắt đầu từ 0,1 giây.
- Dưới "Chữ đứng yên" có thêm dòng chú thích cách chỉnh.

## H. Logo mới
- Logo tai nghe thay cho logo cũ (`Resources/AppIcon.png` và `.icns`).
- `tools/make_icon.sh` giờ tạo `.icns` từ file PNG bằng sips + iconutil. `tools/make_icon.swift` không còn được dùng.

## Cài đặt mới (UserDefaults)
| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `liveFilter` | false | Bật lọc từ vi phạm |
| `liveFilterWords` | "" | Từ tự chặn thêm, cách nhau dấu phẩy |
| `roiMode` | "auto" | "auto" hoặc "manual" |
| `roiAuto` | [0.15, 0.78, 0.70, 0.20] | Vùng quét tự dò gần nhất (x, y, rộng, cao) |

Khoá `roi` cũ vẫn là vùng quét thủ công.

## Đã thử
- **A**:
  - Server lỗi giữa chừng: câu tiếp theo vẫn được đọc.
  - Server treo: sau 30 giây server bị tắt, câu sau đọc bình thường.
  - Script 0.1.0 cũ trong `data/`: app tự chép đè bản mới vào (log có dòng "đã cập nhật").
- **B**: cùng một câu, Piper đọc ×1,0 mất 5,95 giây, ×1,25 mất 4,81 giây (ngắn hơn khoảng 19%).
- **C**: 5 tình huống cho kết quả giống hệt bản Python của Windows.
  - Riêng tình huống chữ hiện kiểu gõ từng từ, cả hai bản đều đọc 2 lần thay vì 1 lần như tài liệu nâng cấp ghi.
  - Cách xử lý: tăng "Chữ đứng yên" lên 2–3 lần, như dòng chú thích mới hướng dẫn.
- **D/E**: 79 phép so sánh với bản Python cho kết quả giống hệt.
- **F**:
  - Bộ dò vùng: 391 lần dò ngẫu nhiên, 128 lần dời vùng, đều giống bản Python.
  - Trên một khung hình 1920×1080 dựng sẵn (phụ đề 2 dòng cộng chữ HUD ở hai góc): giữ đúng 2 dòng phụ đề, bỏ HUD, vùng quét dời tới đúng chỗ.
- Build thành công, dmg 0.2.0 tạo xong, cài vào Applications, chữ ký hợp lệ, giao diện mới hiện đúng.

## Chưa thử
- Vùng quét tự động và toàn bộ luồng dịch + đọc trên game thật qua capture card.
