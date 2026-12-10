"""Máy chủ giọng đọc Piper cho LiveSub (nhiều giọng, nạp mỗi giọng một lần).

Giao thức (stdin/stdout, số nguyên uint32 little-endian):
  - Khởi động xong: ghi 1 (sẵn sàng).
  - Mỗi dòng stdin: JSON {"text", "model", "speaker_id", "speed" | "length_scale"}
    → ghi sample rate, rồi các khối [độ dài N][N byte PCM int16 mono], kết thúc bằng 0.

"speed" (bản Windows): Piper đọc ở nhịp tự nhiên rồi tăng tốc ĐỀU cả câu bằng WSOLA (giữ cao độ).
Trước đây tăng tốc bằng length_scale: Piper ép các âm ngắn tới mức gần mất → nghe "nuốt chữ, ngọng",
mà câu lại không nhanh lên được bao nhiêu (đặt ×2 chỉ nhanh ×1,2; đo bằng Whisper nghe lại).
"length_scale" vẫn nhận như cũ (bản Mac).
"""
import json
import struct
import sys

import os

import numpy as np

from piper import PiperVoice, SynthesisConfig
from piper.phonemize_espeak import ESPEAK_DATA_DIR

out = sys.stdout.buffer
voices = {}

# espeak-ng không đọc được dữ liệu nằm ở đường dẫn quá dài (thư mục dữ liệu nằm sâu)
# → trỏ qua một lối tắt ngắn trong /tmp.
espeak_dir = str(ESPEAK_DATA_DIR)
if len(espeak_dir.encode()) > 100:
    link = f"/tmp/talivesub-espeak-{os.getuid()}"
    try:
        if os.path.realpath(link) != os.path.realpath(espeak_dir):
            if os.path.lexists(link):
                os.remove(link)
            os.symlink(espeak_dir, link)
        espeak_dir = link
    except OSError as e:
        print(f"piper: không tạo được lối tắt espeak: {e}", file=sys.stderr, flush=True)


def u32(n):
    out.write(struct.pack("<I", n))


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
        path = req["model"]
        if path not in voices:
            voices[path] = PiperVoice.load(path, espeak_data_dir=espeak_dir)
        voice = voices[path]
        speed = float(req.get("speed") or 1.0)
        cfg = SynthesisConfig(
            speaker_id=req.get("speaker_id"),
            length_scale=float(req.get("length_scale", 1.0)),
        )
        u32(voice.config.sample_rate)
        header_sent = True
        stretch = StreamingWSOLA(speed, voice.config.sample_rate) if abs(speed - 1) > 0.01 else None
        for chunk in voice.synthesize(req["text"], syn_config=cfg):
            if stretch:
                _write(stretch.push(chunk.audio_float_array))
                continue
            data = chunk.audio_int16_bytes
            if data:
                u32(len(data))
                out.write(data)
                out.flush()
        if stretch:
            _write(stretch.flush())
    except Exception as e:  # một câu lỗi không làm sập máy chủ
        print(f"piper error: {e}", file=sys.stderr, flush=True)
        # Lỗi giữa câu (đã gửi sample rate + vài khối âm thanh) thì chỉ kết thúc bằng 0. Trước đây gửi lại
        # sample rate ở đây → app hiểu nhầm là độ dài khối, chờ mãi → mất tiếng tới khi tắt app.
        if not header_sent:
            u32(22050)
    u32(0)
    out.flush()
