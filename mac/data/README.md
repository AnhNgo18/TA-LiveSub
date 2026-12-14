# Dữ liệu của LiveSub nằm ở đâu

| Thứ | Vị trí | Dung lượng |
|---|---|---|
| Mã nguồn + app đã build | `LiveSub/` (thư mục này) | ~1 MB |
| App chạy được | `LiveSub/build/TA-LiveSub.app` | ~1 MB |
| Cài đặt của app (ngôn ngữ, vùng quét…) | `~/Library/Preferences/local.livesub.translator.plist` (macOS bắt buộc để ở đây) | vài KB |
| API key | Keychain của macOS, mục "LiveSub" (không lưu ra file để an toàn) | — |
| Giọng đọc Piper (Neural nhanh) | `data/tts/venv` (~183 MB) + `data/models/piper/` (9 giọng, ~330 MB) | ~0.5 GB |
| Giọng đọc VieNeu (Neural cao cấp) | `data/tts/vieneu-venv` (~790 MB) + `data/models/hf/` (model, ~580 MB) | ~1.4 GB |
| **Model local (nặng nhất, 2–8 GB mỗi model)** | Nên để ở `LiveSub/data/models/`, cách cài bên dưới | lớn |

LiveSub không ghi lịch sử, video hay âm thanh ra ổ cứng. Mọi thứ chỉ nằm trong RAM khi app chạy.

## Cho model local lưu vào `data/models`

**LM Studio:** mở LM Studio, vào tab **My Models**, bấm vào đường dẫn thư mục model, rồi đổi sang:
```
~/Desktop/CLOUDE THƯ MỤC LÀM VIỆC/LiveSub/data/models/lmstudio
```

**Ollama** (nếu cài sau này): chạy lệnh sau trong Terminal, rồi khởi động lại Ollama:
```bash
launchctl setenv OLLAMA_MODELS "$HOME/Desktop/CLOUDE THƯ MỤC LÀM VIỆC/LiveSub/data/models/ollama"
```

## Dọn dẹp khi ổ cứng đầy
- Xem dung lượng: `du -sh ~/Desktop/"CLOUDE THƯ MỤC LÀM VIỆC"/LiveSub/data/models/*`
- Xoá model không dùng ngay trong LM Studio (My Models) hoặc bằng `ollama rm <tên-model>`.
- Gỡ app hoàn toàn: xoá thư mục `LiveSub`, xoá file plist ở trên, rồi xoá mục "LiveSub" trong ứng dụng Truy cập chuỗi khóa.
