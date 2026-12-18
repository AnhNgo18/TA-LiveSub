#!/bin/bash
# Đóng gói TA-LiveSub thành file cài đặt dist/TA-LiveSub-<phiên bản>.dmg
# (kéo app vào thư mục Applications như phần mềm bình thường).
set -euo pipefail
cd "$(dirname "$0")/.."

./build_app.sh
APP=build/TA-LiveSub.app
VERSION=$(/usr/libexec/PlistBuddy -c "Print CFBundleShortVersionString" "$APP/Contents/Info.plist")
NAME="TA-LiveSub"
OUT="dist/$NAME-$VERSION.dmg"

STAGE=build/dmg
rm -rf "$STAGE"; mkdir -p "$STAGE" dist
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/Đọc trước khi cài.txt" <<'TXT'
CÀI ĐẶT TA-LiveSub
==================
1. Kéo TA-LiveSub vào thư mục Applications.
2. Lần đầu mở: chuột phải vào TA-LiveSub trong Applications, chọn "Mở", rồi bấm "Mở"
   (app chưa đăng ký chứng chỉ Apple nên macOS sẽ hỏi lại một lần).
   Nếu macOS vẫn chặn: Cài đặt hệ thống → Quyền riêng tư & Bảo mật → "Vẫn mở".
3. Cấp quyền khi app hỏi: Camera, Micro, Nhận dạng giọng nói, Ghi màn hình.

CẦN THÊM GÌ ĐỂ DÙNG ĐẦY ĐỦ
- Giọng Apple (Linh) và dịch qua API: dùng được ngay.
- Dịch bằng model local: cài LM Studio hoặc Ollama và tải model.
- Model dịch có sẵn và giọng Neural (Piper, VieNeu): mở app, bấm "Cài đặt model…" ở đầu cột
  bên trái, chọn mục cần cài rồi bấm Cài. Chưa cài giọng Neural thì app tự dùng giọng Apple.

CÓ GÌ MỚI Ở BẢN 3.0.1
- Sửa lỗi cài giọng VieNeu báo "'tokenizers.Tokenizer' object has no attribute 'encode'". Ngày 16/12/2026
  thư viện tokenizers ra bản 1.0.0 không tương thích với VieNeu; app nay khoá về bản cũ chạy ổn định.
  Ai đã gặp lỗi: cài bản này rồi mở "Cài đặt model…", bấm cài lại giọng VieNeu.

CÓ GÌ MỚI Ở BẢN 3.0.0 (cùng tính năng với TA-LiveSub 3.0 cho Windows)
- "Dịch và đọc trên: Máy này | Máy ngoài": có máy thứ hai trong nhà chạy TA-LiveSub Server thì để máy đó
  dịch và tạo giọng đọc. Mac chỉ quét chữ, hiện phụ đề và phát tiếng; giữa các câu không còn khoảng lặng.
  Mất kết nối thì app tự dịch tạm trên Mac (nếu đã cài model) và tự nối lại.
- Tuỳ chọn "Quét chữ (OCR): Máy này | Máy ngoài" (mặc định quét bằng Apple Vision trên Mac).
- Bộ dịch LM Studio: nút "Tìm máy" tự dò LM Studio trong mạng nhà.
- Cửa sổ "Giấy phép & ghi công". Logo mới "TA".
- Bỏ 3 giọng Piper không rõ giấy phép (Trầm Vang, Điềm Đạm, Alto Trầm); ai đang dùng tự chuyển sang Quang Huy.

MUỐN QUAY LẠI BẢN CŨ 0.2.0
Thoát TA-LiveSub, mở lại file TA-LiveSub-0.2.0.dmg và kéo app vào Applications, chọn "Thay thế".
Cài đặt của bạn vẫn được giữ nguyên.

Yêu cầu: macOS 14 trở lên, máy Apple Silicon (M1 trở lên).
TXT

rm -f "$OUT"
hdiutil create -volname "$NAME" -srcfolder "$STAGE" -fs HFS+ -format UDZO -imagekey zlib-level=9 -ov "$OUT" >/dev/null
echo "✓ $PWD/$OUT ($(du -h "$OUT" | cut -f1))"
