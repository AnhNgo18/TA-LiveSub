"""Nghe âm thanh: tiếng phát ra từ máy tính (WASAPI loopback, không cần OBS) hoặc micro,
cắt thành từng câu theo khoảng lặng rồi gửi cho Whisper."""
import io
import json
import sys
import threading
import time
import urllib.request
import uuid
import wave

import numpy as np

from .servers import WHISPER

RATE = 16000
IS_WINDOWS = sys.platform == "win32"


def list_audio_sources() -> list[tuple[str, str]]:
    out = [("loopback", "🔊 Âm thanh của máy tính (loa/tai nghe đang dùng)")]
    try:
        import soundcard as sc
        for m in sc.all_microphones():
            out.append((f"mic:{m.name}", f"🎤 {m.name}"))
    except Exception:
        pass
    return out


def _open_recorder(source: str):
    import soundcard as sc
    if source == "loopback":
        spk = sc.default_speaker()
        mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
        return mic, f"loopback:{spk.name}"
    name = source[4:]
    mic = next((m for m in sc.all_microphones() if m.name == name), None) or sc.default_microphone()
    return mic, f"mic:{mic.name}"


def _resample(x: np.ndarray, src: int) -> np.ndarray:
    if src == RATE or len(x) == 0:
        return x.astype(np.float32)
    n = int(len(x) * RATE / src)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


class Segmenter:
    """Gom âm thanh thành câu: bắt đầu khi có tiếng, kết thúc khi lặng > pause giây hoặc dài quá max_len."""

    def __init__(self, pause=0.6, max_len=10.0, min_len=0.5):
        self.pause, self.max_len, self.min_len = pause, max_len, min_len
        self.noise = 0.005
        self.buf: list[np.ndarray] = []
        self.silence = 0.0
        self.active = False

    def feed(self, chunk: np.ndarray):
        """chunk 16 kHz mono; trả về đoạn câu hoàn chỉnh hoặc None."""
        rms = float(np.sqrt(np.mean(chunk ** 2))) if len(chunk) else 0.0
        dur = len(chunk) / RATE
        threshold = max(0.012, self.noise * 3)
        speaking = rms > threshold
        if not speaking:
            self.noise = 0.95 * self.noise + 0.05 * rms   # theo dõi tiếng ồn nền
        if speaking:
            self.active = True
            self.silence = 0.0
        if self.active:
            self.buf.append(chunk)
            if not speaking:
                self.silence += dur
            total = sum(len(b) for b in self.buf) / RATE
            if self.silence >= self.pause or total >= self.max_len:
                seg = np.concatenate(self.buf)
                speech_len = total - self.silence
                self.buf, self.silence, self.active = [], 0.0, False
                if speech_len >= self.min_len:
                    return seg
        return None


def transcribe(samples: np.ndarray, language: str) -> str:
    """Gửi một câu (16 kHz mono float) cho whisper-server, trả về chữ."""
    wav = io.BytesIO()
    with wave.open(wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in (("response_format", "json"), ("temperature", "0"), ("language", language)):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
                 f"Content-Type: audio/wav\r\n\r\n".encode() + wav.getvalue() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(WHISPER.base + "/inference", data=b"".join(parts), method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = json.loads(r.read().decode("utf-8", "replace")).get("text", "")
    text = " ".join(text.split())
    # Whisper hay "bịa" câu khi chỉ có nhạc nền.
    junk = {"", "(music)", "[music]", "♪", "[音楽]", "(音楽)", "you", "thank you.", "thanks for watching!"}
    return "" if text.lower() in junk or set(text) <= set("♪♫ .…-") else text


class AudioListener(threading.Thread):
    """Thu âm liên tục → cắt câu → nhận dạng → on_sentence(text). Tự mở lại khi đổi loa/tai nghe."""

    def __init__(self, source: str, language: str, on_sentence, on_status, is_muted):
        super().__init__(daemon=True)
        self.source, self.language = source, language
        self.on_sentence, self.on_status, self.is_muted = on_sentence, on_status, is_muted
        self._stop = threading.Event()
        self._queue: list[np.ndarray] = []
        self._cv = threading.Condition()
        threading.Thread(target=self._asr_loop, daemon=True).start()

    def stop(self):
        self._stop.set()
        with self._cv:
            self._cv.notify_all()

    def run(self):
        while not self._stop.is_set():
            try:
                self._record()
            except Exception as e:   # noqa: BLE001
                self.on_status(f"Lỗi thu âm: {e}. Thử lại…")
                self._stop.wait(2)

    def _record(self):
        mic, ident = _open_recorder(self.source)
        seg = Segmenter()
        src_rate = 48000
        with mic.recorder(samplerate=src_rate, channels=1, blocksize=1024) as rec:
            last_check = time.time()
            while not self._stop.is_set():
                data = rec.record(numframes=int(src_rate * 0.1))
                mono = data.mean(axis=1) if data.ndim > 1 else data
                chunk = _resample(mono, src_rate)
                if self.is_muted():   # đang đọc bản dịch: bỏ qua để không nghe lại chính giọng đọc
                    seg = Segmenter()
                    continue
                if (out := seg.feed(chunk)) is not None:
                    with self._cv:
                        self._queue.append(out)
                        del self._queue[:-2]   # giữ realtime: dồn quá thì bỏ câu cũ
                        self._cv.notify()
                if self.source == "loopback" and time.time() - last_check > 1:
                    last_check = time.time()
                    _, now_ident = _open_recorder(self.source)
                    if now_ident != ident:   # vừa đổi loa ↔ tai nghe: mở lại theo thiết bị mới
                        return

    def _asr_loop(self):
        while not self._stop.is_set():
            with self._cv:
                while not self._queue and not self._stop.is_set():
                    self._cv.wait(0.5)
                if self._stop.is_set():
                    return
                seg = self._queue.pop(0)
            try:
                text = transcribe(seg, self.language)
                if text:
                    self.on_sentence(text)
            except Exception as e:   # noqa: BLE001
                self.on_status(f"Nhận giọng nói lỗi: {e}")
