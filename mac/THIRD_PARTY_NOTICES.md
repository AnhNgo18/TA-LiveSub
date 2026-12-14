# Giấy phép & ghi công (Third-party notices): TA-LiveSub cho macOS

**TA-LiveSub** là mã nguồn mở theo giấy phép **MIT**, Copyright (c) 2026 TA-LiveSub (xem file `LICENSE`).
Giấy phép MIT chỉ áp dụng cho mã nguồn của TA-LiveSub.
Model, giọng đọc và phần mềm của bên thứ ba vẫn theo giấy phép riêng, liệt kê dưới đây.

App Mac viết bằng Swift, chỉ dùng thư viện có sẵn của macOS (SwiftUI, AppKit, Vision, Speech, AVFoundation,
ScreenCaptureKit, CoreAudio, Network). **File cài (dmg) không kèm thư viện hay model của bên thứ ba nào.**

---

## 1. Model và giọng đọc (app tải từ trang gốc khi bạn bấm "Cài đặt model…")

Các model **không nằm trong file cài và không nằm trong kho mã này**. App chỉ tải thẳng từ trang gốc
(HuggingFace, GitHub, PyPI) về máy bạn. Khi tải và dùng, bạn đồng ý với giấy phép của từng model.

### Model dịch tích hợp: Gemma 3 4B (Google)
- File: `gemma-3-4B-it-QAT-Q4_0.gguf`, tải từ
  [lmstudio-community/gemma-3-4B-it-qat-GGUF](https://huggingface.co/lmstudio-community/gemma-3-4B-it-qat-GGUF)
  (bản lượng tử hoá của [google/gemma-3-4b-it](https://huggingface.co/google/gemma-3-4b-it)).
- Giấy phép: **Gemma Terms of Use**: <https://gemma.ai/resources/terms/>.
  Phải tuân theo **Gemma Prohibited Use Policy**: <https://gemma.ai/resources/prohibited-use/>.
- Gemma is provided under and subject to the Gemma Terms of Use found at gemma.ai/resources/terms.
- Google không giữ quyền gì với nội dung do Gemma tạo ra (bản dịch); người dùng tự chịu trách nhiệm về cách dùng nội dung đó.
- Chạy bằng [llama.cpp](https://github.com/ggml-org/llama.cpp) (bản `b12819`, macOS arm64, Metal): MIT.

### Giọng Neural nhanh: Piper
- Phần mềm: [piper-tts 1.8.0](https://github.com/OHF-Voice/piper1-gpl): **GPL-3.0-or-later**; kèm
  [eSpeak NG](https://github.com/espeak-ng/espeak-ng): GPL-3.0. App cài nó vào môi trường Python riêng
  trên máy bạn và chạy như một chương trình riêng; mã nguồn có tại các liên kết trên.
- Giọng **Mai**: [`vi_VN-vais1000-medium`](https://huggingface.co/rhasspy/piper-voices/tree/main/vi/vi_VN/vais1000/medium)
  từ [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices): MIT.
  - Dữ liệu huấn luyện: [VAIS-1000 Vietnamese speech synthesis corpus](https://ieee-dataport.org/documents/vais-1000-vietnamese-speech-synthesis-corpus):
    [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  - Model gốc: Hi-Fi TTS reader 92 (Hi-Fi Multi-Speaker English TTS Dataset, NVIDIA:
    [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
- Giọng **Ngọc Lan, Minh Anh, Quang Huy, Thu Hà, Yến Nhi**: Piper v3 Multi-Speaker Vietnamese
  ([CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39](https://huggingface.co/CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39)): MIT.
  Ghi công theo yêu cầu của tác giả: [Piper TTS](https://github.com/rhasspy/piper) của Michael Hansen,
  [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices),
  [OHF-Voice/piper1-gpl](https://github.com/OHF-Voice/piper1-gpl).
- Từ bản 3.0.0 app không còn tải 3 giọng Trầm Vang, Điềm Đạm, Alto Trầm (kho `vnhellboy/vietnamese-piper-voices`
  không ghi giấy phép).

### Giọng Neural cao cấp: VieNeu-TTS v3 Turbo
- Model: [pnnbao-ump/VieNeu-TTS-v3-Turbo](https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Turbo): **Apache-2.0**
  (gồm cả các giọng có sẵn). Theo tác giả, giọng có sẵn và âm thanh tạo ra được dùng cho mục đích thương mại;
  người cho giọng đã đồng ý cho dùng giọng trong AI.
- Bộ mã hoá âm thanh: [OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano](https://huggingface.co/OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano): Apache-2.0.
- Thư viện: [vieneu 3.8.5](https://pypi.org/project/vieneu/): Apache-2.0, cùng các thư viện phụ thuộc
  (mỗi thư viện kèm giấy phép riêng trong môi trường cài).
- TA-LiveSub không có chức năng nhân bản giọng. Đừng dùng VieNeu để nhân bản giọng người khác khi chưa được phép.

### Python riêng cho giọng đọc
- [CPython 3.12](https://www.python.org) (bản đóng gói của
  [python-build-standalone](https://github.com/astral-sh/python-build-standalone)): Python Software Foundation License
  cùng giấy phép của các thư viện đi kèm.

---

## 2. Dịch vụ và máy khác

- **Máy ngoài (TA-LiveSub Server):** khi dùng chế độ Máy ngoài, model dịch, giọng đọc và bộ quét chữ chạy trên máy
  kia theo giấy phép ghi trong TA-LiveSub Server (kho mã TA-LiveSub bản Windows). App Mac chỉ gửi chữ / ảnh vùng
  phụ đề và nhận lại bản dịch, âm thanh trong mạng nhà.
- App **không kèm** LM Studio, Ollama hay dịch vụ API nào. Khi bạn kết nối tới LM Studio, Ollama hoặc dùng API
  (Anthropic, OpenAI, Google Gemini, DeepSeek, Groq…), bạn tuân theo điều khoản của phần mềm/nhà cung cấp đó
  và giấy phép của model bạn chọn.
- Giọng đọc Apple, Apple Vision (quét chữ) và Apple Speech (nhận giọng nói) là một phần của macOS trên máy bạn;
  app không phân phối các thành phần này.
