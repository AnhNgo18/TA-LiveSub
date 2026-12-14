#!/bin/bash
# Build TA-LiveSub.app (chỉ cần Command Line Tools, không cần Xcode).
set -euo pipefail
cd "$(dirname "$0")"

# Một số máy còn sót file module.modulemap cũ trong Command Line Tools gây lỗi
# "redefinition of module 'SwiftBridging'". Che file đó bằng VFS overlay (không sửa hệ thống).
mkdir -p build-support
: > build-support/empty.modulemap
STALE=/Library/Developer/CommandLineTools/usr/include/swift/module.modulemap
OVERLAY_FLAGS=()
if [ -f "$STALE" ] && [ -f /Library/Developer/CommandLineTools/usr/include/swift/bridging.modulemap ]; then
  cat > build-support/overlay.yaml <<YAML
{ "version": 0, "case-sensitive": "false", "roots": [
  { "type": "file", "name": "$STALE", "external-contents": "$PWD/build-support/empty.modulemap" } ] }
YAML
  OVERLAY_FLAGS=(-vfsoverlay build-support/overlay.yaml -Xcc -ivfsoverlay -Xcc build-support/overlay.yaml)
fi

APP=build/TA-LiveSub.app
rm -rf build/LiveSub.app  # tên cũ
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

echo "→ Đang biên dịch…"
swiftc -O -parse-as-library -module-name LiveSub \
  -target "$(uname -m)-apple-macosx14.0" \
  ${OVERLAY_FLAGS[@]+"${OVERLAY_FLAGS[@]}"} \
  Sources/LiveSubCore/*.swift Sources/LiveSubMac/*.swift \
  -o "$APP/Contents/MacOS/LiveSub"

cp Resources/Info.plist "$APP/Contents/Info.plist"
cp Resources/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"
# Cửa sổ "Giấy phép & ghi công" đọc hai file này trong app.
cp THIRD_PARTY_NOTICES.md "$APP/Contents/Resources/"
[ -f LICENSE ] && cp LICENSE "$APP/Contents/Resources/"
# Script giọng đọc: trang Cài đặt model chép chúng vào thư mục dữ liệu người dùng chọn.
mkdir -p "$APP/Contents/Resources/tts"
cp data/tts/piper_server.py data/tts/vieneu_server.py "$APP/Contents/Resources/tts/"
# Ký với "designated requirement" cố định theo bundle id, để macOS nhớ quyền
# (Camera, Ghi màn hình…) qua các lần build lại.
codesign --force --sign - --identifier local.livesub.translator \
  -r='designated => identifier "local.livesub.translator"' "$APP" >/dev/null
echo "✓ Xong: $PWD/$APP"
echo "  Mở bằng: open \"$PWD/$APP\""
