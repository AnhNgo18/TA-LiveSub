"""Máy chủ giọng đọc VieNeu-TTS v3 Turbo cho LiveSub (giọng neural cao cấp, 48 kHz).

Model lưu trong data/models/hf (biến môi trường HF_HOME do app đặt).
Giao thức giống piper_server.py:
  - Khởi động xong: ghi 1 (sẵn sàng).
  - Mỗi dòng stdin: JSON {"text", "voice", "speed" (tuỳ chọn)}
    → ghi sample rate, rồi các khối [N][PCM int16 mono] phát dần (streaming), kết thúc bằng 0.
"""
import json
import struct
import sys

import numpy as np
from vieneu import Vieneu

out = sys.stdout.buffer


def u32(n):
    out.write(struct.pack("<I", n))


# fp32: bản int8 cần CPU Intel có VNNI, trên Apple Silicon sẽ méo tiếng.
# Thiết bị do app chọn (Windows: mục "VieNeu chạy trên" CPU/Card). Mặc định CPU (ONNX): máy vừa chơi game vừa dịch
# nên để CPU — bản card chiếm thêm ~1,45 GB VRAM của game. "cuda" cho máy chỉ để dịch (nhận hình qua capture card);
# cần PyTorch CUDA trong venv, không có thì quay về CPU.
import os  # noqa: E402

device = os.environ.get("TALIVESUB_VIENEU_DEVICE", "cpu")
if device == "cuda":
    try:
        import torch
        if not torch.cuda.is_available():
            device = "cpu"
    except Exception:
        device = "cpu"
# Số luồng CPU cho ONNX: app để mặc định (0 = engine tự chọn, tối đa 8); TA-LiveSub Server đặt theo máy.
threads = int(os.environ.get("TALIVESUB_VIENEU_THREADS") or 0)
tts = Vieneu(mode="v3turbo", precision="fp32", device=device, threads=threads)
voice_cache = {}
tts.infer("Xin chào.", voice=tts.get_preset_voice(None), show_progress=False)  # làm nóng
u32(1)
out.flush()


class StreamingWSOLA:
    """Đổi tốc độ đọc (giữ nguyên cao độ) NGAY TRONG LÚC model đang tạo tiếng — không phải đợi xong cả câu.

    WSOLA (Waveform Similarity Overlap-Add): ghép các khung 40 ms của giọng gốc, mỗi khung được dịch tới
    vị trí khớp sóng nhất với khung trước nên chỗ nối liền mạch, không "bụp/khực". Kết quả không phụ thuộc
    cách cắt đoạn đầu vào: đưa từng mẩu hay cả câu một lần đều ra y hệt nhau.
    """

    def __init__(self, rate: float, sr: int):
        self.rate = rate
        self.n = int(0.04 * sr) // 8 * 8          # khung 40 ms
        self.hs = self.n // 2                      # bước ra (50% chồng lấp, cửa sổ Hann cộng lại = 1)
        self.ha = self.hs * rate                   # bước vào
        self.tol = int(0.012 * sr) // 4 * 4        # tìm vị trí khớp trong ±12 ms
        k = np.arange(self.n)
        self.win = (0.5 - 0.5 * np.cos(2 * np.pi * k / self.n)).astype(np.float32)
        self.buf = np.zeros(0, np.float32)
        self.off = 0                               # chỉ số tuyệt đối của buf[0]
        self.k = 0
        self.prev = 0
        self.tail = np.zeros(self.hs, np.float32)

    def _seg(self, a, b):
        return self.buf[a - self.off:b - self.off]

    def _best(self, nominal):
        natural = self.prev + self.hs              # đoạn nối tự nhiên của khung trước
        tpl = self._seg(natural, natural + self.n)
        lo = max(nominal - self.tol, 0)
        region = self._seg(lo, nominal + self.tol + self.n)
        d = 4                                      # tìm thô trên tín hiệu thưa (nhanh), rồi tinh chỉnh ±d
        c = np.correlate(region[::d], tpl[::d], "valid")
        best = lo + int(np.argmax(c)) * d
        cands = range(max(lo, best - d), min(lo + len(region) - self.n, best + d) + 1)
        return max(cands, key=lambda p: float(np.dot(self._seg(p, p + self.n), tpl)))

    def _run(self, final: bool):
        outs = []
        real_end = self.off + len(self.buf)        # hết tiếng thật (không tính phần đệm im lặng)
        end = real_end
        while True:
            nominal = int(round(self.k * self.ha))
            if final and nominal >= real_end:
                break
            need = nominal + self.tol + self.n if self.k else self.n
            if self.k:
                need = max(need, self.prev + self.hs + self.n)
            if need > end:
                if not final:
                    break
                self.buf = np.concatenate([self.buf, np.zeros(need - end, np.float32)])
                end = need
            pos = self._best(nominal) if self.k else 0
            frame = self._seg(pos, pos + self.n) * self.win
            outs.append(self.tail + frame[:self.hs])
            self.tail = frame[self.hs:].copy()
            self.prev, self.k = pos, self.k + 1
            keep = min(self.prev + self.hs, int(round(self.k * self.ha)) - self.tol)
            if keep > self.off:
                self.buf = self.buf[keep - self.off:]
                self.off = keep
        if final:
            outs.append(self.tail)
            self.tail = np.zeros(self.hs, np.float32)
        return np.concatenate(outs) if outs else np.zeros(0, np.float32)

    def push(self, x):
        self.buf = np.concatenate([self.buf, np.asarray(x, np.float32)])
        return self._run(False)

    def flush(self):
        return self._run(True)


def _write(audio):
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    if pcm:
        u32(len(pcm))
        out.write(pcm)
        out.flush()


for line in sys.stdin:
    header_sent = False
    try:
        req = json.loads(line)
        name = req.get("voice") or None
        if name not in voice_cache:
            voice_cache[name] = tts.get_preset_voice(name)
        speed = float(req.get("speed") or 1.0)   # bản Windows gửi tốc độ; bản Mac tự đổi tốc độ khi phát
        u32(tts.sample_rate)
        header_sent = True
        # Đổi tốc độ phát dần từng đoạn (WSOLA) thay vì đợi xong cả câu: trước đây đặt tốc độ khác ×1
        # làm tiếng chậm hơn phụ đề 1,5–4,5 giây.
        stretch = StreamingWSOLA(speed, tts.sample_rate) if abs(speed - 1) > 0.01 else None
        for chunk in tts.infer_stream(req["text"], voice=voice_cache[name]):
            audio = np.asarray(chunk, dtype=np.float32)
            _write(stretch.push(audio) if stretch else audio)
        if stretch:
            _write(stretch.flush())
    except Exception as e:
        print(f"vieneu error: {e}", file=sys.stderr, flush=True)
        # Lỗi giữa câu: chỉ kết thúc bằng 0 (gửi lại sample rate làm app hiểu nhầm là độ dài khối → kẹt).
        if not header_sent:
            u32(48000)
    u32(0)
    out.flush()
