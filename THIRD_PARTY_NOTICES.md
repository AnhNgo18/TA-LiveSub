# Giấy phép & ghi công (Third-party notices)

**TA-LiveSub** là mã nguồn mở theo giấy phép **MIT**, Copyright (c) 2026 TA-LiveSub (xem file `LICENSE`).
Giấy phép MIT chỉ áp dụng cho mã nguồn của TA-LiveSub. Thư viện, model và giọng đọc của bên thứ ba vẫn
theo giấy phép riêng của chúng, liệt kê dưới đây. Toàn văn các giấy phép nằm trong thư mục `licenses`
(trong thư mục cài app: `_internal\licenses`).

---

## 1. Model và giọng đọc (app tải từ trang gốc khi bạn bấm "Cài đặt model…")

Các model **không nằm trong file cài và không nằm trong kho mã này**. App chỉ tải thẳng từ trang gốc
(HuggingFace, GitHub, PyPI) về máy bạn. Khi tải và dùng, bạn đồng ý với giấy phép của từng model.

### Model dịch tích hợp — Gemma 3 4B (Google)
- File: `gemma-3-4B-it-QAT-Q4_0.gguf`, tải từ
  [lmstudio-community/gemma-3-4B-it-qat-GGUF](https://huggingface.co/lmstudio-community/gemma-3-4B-it-qat-GGUF)
  (bản lượng tử hoá của [google/gemma-3-4b-it](https://huggingface.co/google/gemma-3-4b-it)).
- Giấy phép: **Gemma Terms of Use** — <https://gemma.ai/resources/terms/>.
  Phải tuân theo **Gemma Prohibited Use Policy** — <https://gemma.ai/resources/prohibited-use/>.
- Gemma is provided under and subject to the Gemma Terms of Use found at gemma.ai/resources/terms.
- Google không giữ quyền gì với nội dung do Gemma tạo ra (bản dịch); người dùng tự chịu trách nhiệm về cách dùng nội dung đó.
- Chạy bằng [llama.cpp](https://github.com/ggml-org/llama.cpp) (bản `b12819`, Vulkan) — MIT.

### Giọng Neural nhanh — Piper
- Phần mềm: [piper-tts 1.8.0](https://github.com/OHF-Voice/piper1-gpl) — **GPL-3.0-or-later**; kèm
  [eSpeak NG](https://github.com/espeak-ng/espeak-ng) — GPL-3.0. App cài nó vào môi trường Python riêng
  trên máy bạn và chạy như một chương trình riêng; mã nguồn có tại các liên kết trên.
- Giọng **Mai** — [`vi_VN-vais1000-medium`](https://huggingface.co/rhasspy/piper-voices/tree/main/vi/vi_VN/vais1000/medium)
  từ [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) — MIT.
  - Dữ liệu huấn luyện: [VAIS-1000 Vietnamese speech synthesis corpus](https://ieee-dataport.org/documents/vais-1000-vietnamese-speech-synthesis-corpus) —
    [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  - Model gốc: Hi-Fi TTS reader 92 (Hi-Fi Multi-Speaker English TTS Dataset, NVIDIA —
    [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
- Giọng **Ngọc Lan, Minh Anh, Quang Huy, Thu Hà, Yến Nhi** — Piper v3 Multi-Speaker Vietnamese
  ([CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39](https://huggingface.co/CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39)) — MIT.
  Ghi công theo yêu cầu của tác giả: [Piper TTS](https://github.com/rhasspy/piper) của Michael Hansen,
  [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices),
  [OHF-Voice/piper1-gpl](https://github.com/OHF-Voice/piper1-gpl).

### Giọng Neural cao cấp — VieNeu-TTS v3 Turbo
- Model: [pnnbao-ump/VieNeu-TTS-v3-Turbo](https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Turbo) — **Apache-2.0**
  (gồm cả các giọng có sẵn). Theo tác giả, giọng có sẵn và âm thanh tạo ra được dùng cho mục đích thương mại;
  người cho giọng đã đồng ý cho dùng giọng trong AI.
- Bộ mã hoá âm thanh: [OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano](https://huggingface.co/OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano) — Apache-2.0.
- Thư viện: [vieneu 3.8.5](https://pypi.org/project/vieneu/) — Apache-2.0, cùng các thư viện phụ thuộc
  (mỗi thư viện kèm giấy phép riêng trong môi trường cài).
- Tuỳ chọn chạy trên card NVIDIA: [PyTorch](https://pytorch.org) (BSD-3-Clause) cùng thư viện CUDA của NVIDIA
  (theo giấy phép của NVIDIA).
- TA-LiveSub không có chức năng nhân bản giọng. Đừng dùng VieNeu để nhân bản giọng người khác khi chưa được phép.

### Nghe giọng nói — Whisper
- Model: [Whisper](https://github.com/openai/whisper) của OpenAI (`ggml-large-v3-turbo-q5_0.bin` hoặc
  `ggml-small-q5_1.bin`, tải từ [ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp)) — MIT.
- Chạy bằng [whisper.cpp](https://github.com/ggml-org/whisper.cpp) (bản `b5907`) — MIT. Bản dùng card NVIDIA
  kèm thư viện CUDA của NVIDIA (theo giấy phép của NVIDIA).

### Python riêng cho giọng đọc
- [CPython 3.12](https://www.python.org) (bản đóng gói của
  [python-build-standalone](https://github.com/astral-sh/python-build-standalone)) — Python Software Foundation License
  cùng giấy phép của các thư viện đi kèm.

### Dịch vụ bên ngoài
- App **không kèm** LM Studio, Ollama hay dịch vụ API nào. Khi bạn kết nối tới LM Studio, Ollama hoặc dùng API
  (Anthropic, OpenAI, Google Gemini, DeepSeek, Groq…), bạn tuân theo điều khoản của phần mềm/nhà cung cấp đó
  và giấy phép của model bạn chọn.
- Giọng đọc Windows (SAPI) là một phần của Windows trên máy bạn; app không phân phối giọng này.

---

## 2. Thư viện và dữ liệu đi kèm trong file cài

| Thành phần | Phiên bản | Giấy phép |
|---|---|---|
| [Python](https://www.python.org) (gồm OpenSSL, libffi, bzip2, xz, zlib…) | 3.12 | PSF-2.0 (OpenSSL: Apache-2.0) |
| [Qt for Python — PySide6, shiboken6](https://www.qt.io/qt-for-python) (gồm Qt 6) | 6.12.0 | **LGPL-3.0** |
| [NumPy](https://numpy.org) (gồm OpenBLAS) | 2.5.5 | BSD-3-Clause và các giấy phép đi kèm |
| [OpenCV](https://opencv.org) — opencv-python-headless (gồm FFmpeg) | 5.1.0.95 | Apache-2.0 (FFmpeg: LGPL-2.1) |
| [ONNX Runtime](https://onnxruntime.ai) | 1.32.0 | MIT |
| [ONNX Runtime DirectML](https://onnxruntime.ai) — chỉ trong TA-LiveSub Server (gồm [DirectML](https://github.com/microsoft/DirectML) `DirectML.dll` của Microsoft) | 1.24.4 | MIT (DirectML.dll: giấy phép phân phối lại của Microsoft) |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) | 3.10.0 | Apache-2.0 |
| Model OCR [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) PP-OCRv6 / PP-OCRv5 (Baidu, qua RapidOCR) | — | Apache-2.0 |
| [tesserocr](https://github.com/sirfz/tesserocr) (gồm [Tesseract](https://github.com/tesseract-ocr/tesseract), Leptonica, libpng, libjpeg-turbo, libtiff, libwebp, OpenJPEG, ICU, libiconv…) | 2.13.0 | MIT (Tesseract: Apache-2.0; Leptonica: BSD-2; libiconv: LGPL-2.1; còn lại theo từng giấy phép) |
| Dữ liệu OCR tiếng Việt `vie.traineddata` ([tessdata_best](https://github.com/tesseract-ocr/tessdata_best)) | — | Apache-2.0 |
| Bảng tần suất chữ tiếng Việt `vi_freq.txt` (từ [FrequencyWords](https://github.com/hermitdave/FrequencyWords) của Hermit Dave, dữ liệu OpenSubtitles 2018; đã chỉnh sửa) | — | CC BY-SA 4.0 |
| [Shapely](https://github.com/shapely/shapely) (gồm GEOS) | 2.2.0 | BSD-3-Clause (GEOS: LGPL-2.1) |
| [pyclipper](https://github.com/fonttools/pyclipper) | 1.4.0 | MIT |
| [Pillow](https://python-pillow.org) | 13.0.0 | MIT-CMU |
| [python-mss](https://github.com/BoboTiG/python-mss) | 10.2.0 | MIT |
| [SoundCard](https://github.com/bastibe/SoundCard) | 0.4.6 | BSD-3-Clause |
| [python-sounddevice](https://github.com/spatialaudio/python-sounddevice) (gồm [PortAudio](http://www.portaudio.com)) | 0.5.6 | MIT |
| [keyring](https://github.com/jaraco/keyring), jaraco.classes, jaraco.context, jaraco.functools, more-itertools | — | MIT |
| [pywin32](https://github.com/mhammond/pywin32) | 311 | PSF-2.0 |
| pywin32-ctypes | 0.2.3 | BSD-3-Clause |
| PyYAML | 6.0.4 | MIT |
| OmegaConf (gồm ANTLR4 runtime) | 2.4.0 | BSD-3-Clause |
| colorlog / colorama | 6.12.0 / 0.4.6 | MIT / BSD-3-Clause |
| tqdm | 4.70.1 | MPL-2.0 và MIT |
| requests / urllib3 / idna / charset-normalizer | 2.34.2 / 2.8.0 / 3.20 / 3.5.3 | Apache-2.0 / MIT / BSD-3-Clause / MIT |
| [certifi](https://github.com/certifi/python-certifi) | 2026.11.20 | MPL-2.0 |
| cffi / pycparser | 2.1.1 / 3.12 | MIT-0 / BSD-3-Clause |
| packaging / setuptools / typing_extensions | 26.4 / 84.2.1 / 4.16.0 | Apache-2.0 hoặc BSD-2-Clause / MIT / PSF-2.0 |
| Microsoft Visual C++ Runtime (`vcruntime140.dll`, `msvcp140.dll`) | — | Tệp được phép phân phối lại của Microsoft |
| Trình đóng gói [PyInstaller](https://pyinstaller.org) (bootloader) | 6.22.3 | GPL-2.0 với ngoại lệ cho bootloader (không ràng buộc app) |
| Bộ cài [Inno Setup](https://jrsoftware.org/isinfo.php) | 6.7.4 | Inno Setup License |

### Thư viện LGPL và nơi lấy mã nguồn

Các thư viện dưới đây theo giấy phép LGPL. App dùng **đúng bản gốc, không sửa đổi**, liên kết động: mỗi thư viện
là file DLL riêng trong thư mục `_internal` của app, nên bạn có thể thay bằng bản khác tương thích. Mã nguồn
**đúng phiên bản** đi kèm app:

| Thư viện | Phiên bản | Giấy phép | File trong app | Mã nguồn |
|---|---|---|---|---|
| Qt | 6.12.0 | LGPL-3.0 | `_internal\PySide6\Qt6*.dll` | <https://download.qt.io/official_releases/qt/6.12/6.12.0/single/> (`qt-everywhere-src-6.12.0`) |
| PySide6 / shiboken6 | 6.12.0 | LGPL-3.0 | `_internal\PySide6`, `_internal\shiboken6` | <https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/> (`pyside-setup-everywhere-src-6.12.0`) |
| FFmpeg (qua OpenCV, libavformat 63.1.102) | bản dựng `ffmpeg/5.x_20261026` | LGPL-2.1 | `_internal\cv2\opencv_videoio_ffmpeg510_64.dll` | <https://github.com/opencv/opencv_3rdparty/tree/ffmpeg/5.x_20261026_src> |
| GEOS (qua Shapely) | 3.14.1 | LGPL-2.1 | `_internal\Shapely.libs\geos*.dll` | <https://github.com/libgeos/geos/releases/tag/3.14.1> |
| GNU libiconv, libcharset (qua tesserocr) | 1.18 | LGPL-2.1 | `_internal\tesserocr.libs\iconv-*.dll`, `charset-*.dll` | <https://ftp.gnu.org/pub/gnu/libiconv/libiconv-1.18.tar.gz> |

Toàn văn LGPL-2.1, LGPL-3.0 và GPL-3.0 nằm trong `licenses\texts`; giấy phép gốc đi kèm từng gói nằm trong
`licenses\packages`. Nếu các liên kết trên không còn, liên hệ qua mục Issues của kho mã TA-LiveSub trên GitHub
để nhận bản mã nguồn tương ứng.

Toàn văn giấy phép của từng thư viện (kèm giấy phép của các thư viện C/C++ mà chúng gói sẵn) được chép tự động
từ chính gói cài vào thư mục `licenses\packages` mỗi lần build (xem `scripts/collect_licenses.py`).
