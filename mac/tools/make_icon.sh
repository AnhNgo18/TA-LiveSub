#!/bin/bash
# Tạo Resources/AppIcon.icns từ Resources/AppIcon.png (logo 1024×1024; chỉ cần chạy khi đổi logo).
# Từ bản 3.0.0, logo là chữ "TA" + 2 dòng phụ đề + chấm đỏ, chép từ bản Windows (resources/icon.png, vẽ bằng
# scripts/make_icon.py bên đó). Không quay lại logo hình cái tai (quá giống logo app Auditus). tools/make_icon.swift vẽ
# logo đời đầu, không dùng nữa.
set -euo pipefail
cd "$(dirname "$0")/.."
SRC=Resources/AppIcon.png
TMP=build/icon; rm -rf "$TMP"; mkdir -p "$TMP/AppIcon.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s "$SRC" --out "$TMP/AppIcon.iconset/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z $d $d "$SRC" --out "$TMP/AppIcon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$TMP/AppIcon.iconset" -o Resources/AppIcon.icns
echo "✓ Resources/AppIcon.icns"
