"""Đọc to bản dịch: giọng Windows (SAPI), Piper (neural nhanh), VieNeu (neural cao cấp).

Hàng đợi giống bản Mac: không cắt ngang câu đang đọc; thoại dồn dập thì đọc nhanh dần.
Mỗi câu mở luồng phát theo thiết bị mặc định lúc đó → đổi loa ↔ tai nghe tự theo.
"""
import json
import os
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .servers import NO_WINDOW

IS_WINDOWS = sys.platform == "win32"
PREBUFFER_S = 0.5   # giây âm thanh gom sẵn trước khi bắt đầu phát giọng neural
SERVER_TIMEOUT_S = 30   # máy chủ giọng không gửi gì quá chừng này giây giữa một câu → coi như treo, khởi động lại
MAX_CATCHUP_SPEED = 1.4   # "tự nhanh dần" khi thoại dồn dập không vượt quá tốc độ này (×1,5 Whisper đã nghe sai vài chữ)


@dataclass
class NeuralVoice:
    id: str
    name: str
    detail: str
    male: bool
    request: dict = field(default_factory=dict)


def piper_voices(data: Path) -> list[NeuralVoice]:
    m = lambda f: str(data / "models" / "piper" / f)   # noqa: E731
    voices = [
        NeuralVoice("csa2", "Quang Huy", "Nam · Bắc · nhẹ nhàng", True, {"model": m("vi_VN-csa-v3-medium.onnx"), "speaker_id": 2}),
        NeuralVoice("vais1000", "Mai", "Nữ · Bắc · rõ ràng", False, {"model": m("vi_VN-vais1000-medium.onnx")}),
        NeuralVoice("csa0", "Ngọc Lan", "Nữ · Bắc · tự nhiên", False, {"model": m("vi_VN-csa-v3-medium.onnx"), "speaker_id": 0}),
        NeuralVoice("csa1", "Minh Anh", "Nữ · Bắc · trang trọng", False, {"model": m("vi_VN-csa-v3-medium.onnx"), "speaker_id": 1}),
        NeuralVoice("csa3", "Thu Hà", "Nữ · Bắc · thân thiện", False, {"model": m("vi_VN-csa-v3-medium.onnx"), "speaker_id": 3}),
        NeuralVoice("csa4", "Yến Nhi", "Nữ · Nam · tươi vui", False, {"model": m("vi_VN-csa-v3-medium.onnx"), "speaker_id": 4}),
    ]
    return [v for v in voices if Path(v.request["model"]).exists()]


_VIENEU = [
    ("Adam bựa", True, "Bắc · tự nhiên"), ("Thiện Minh", True, "Bắc · kể chuyện"),
    ("Hải Đăng", True, "Bắc · tự nhiên"), ("Thiền Tâm Đức", True, "Bắc · kể chuyện"),
    ("Quang Sơn", True, "Trung · tự nhiên"), ("Minh Đức", True, "Bắc · tin tức"),
    ("Phạm Tuyên", True, "Bắc · tự nhiên"), ("Thái Sơn", True, "Nam · kể chuyện"),
    ("Xuân Vĩnh", True, "Bắc · tự nhiên"), ("Thanh Bình", True, "Bắc · kể chuyện"),
    ("Minh Triết", True, "Nam · tin tức"), ("Đức Trí", True, "Nam · đọc truyện"),
    ("Adam", True, "Nam · tự nhiên"), ("Quốc Tuấn", True, "Bắc · tự nhiên"),
    ("Trúc Ly", False, "Bắc · tự nhiên"), ("Mai Anh", False, "Bắc · tin tức"),
    ("Thùy Dung", False, "Nam · tin tức"), ("Ngọc Huyền", False, "Bắc · tự nhiên"),
    ("Ngọc Trân", False, "Trung · tự nhiên"), ("Ngọc Linh", False, "Bắc · kể chuyện"),
    ("Đoan Trang", False, "Bắc · tự nhiên"), ("Thục Đoan", False, "Nam · kể chuyện"),
    ("Mỹ Duyên", False, "Nam · đọc truyện"), ("Quỳnh Anh", False, "Bắc · đọc truyện"),
    ("Kim Thanh", False, "Nam · đọc truyện"),
]
VIENEU_VOICES = [NeuralVoice(n, n, f"{'Nam' if m else 'Nữ'} · {d}", m, {"voice": n}) for n, m, d in _VIENEU]


# ------------------------------------------------------------------ bộ máy đọc

class WindowsVoice:
    """Giọng có sẵn của Windows (SAPI). Tiếng Việt: "Microsoft An" (cài gói ngôn ngữ Tiếng Việt)."""
    available = IS_WINDOWS

    def __init__(self):
        self.voice_name = ""
        self._cancel = threading.Event()

    @staticmethod
    def voices() -> list[str]:
        if not IS_WINDOWS:
            return []
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            v = win32com.client.Dispatch("SAPI.SpVoice")
            return [t.GetDescription() for t in v.GetVoices()]
        except Exception:
            return []

    def speak(self, text: str, speed: float, volume: float) -> None:
        """Chặn đến khi đọc xong (chạy trên luồng của Speaker)."""
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        self._cancel.clear()
        v = win32com.client.Dispatch("SAPI.SpVoice")   # tạo mới mỗi câu → theo thiết bị phát hiện tại
        tokens = list(v.GetVoices())
        pick = next((t for t in tokens if self.voice_name and t.GetDescription() == self.voice_name), None)
        pick = pick or next((t for t in tokens if "vietnam" in t.GetDescription().lower()
                             or " an " in f" {t.GetDescription().lower()} "), None)
        if pick is not None:
            v.Voice = pick
        v.Rate = int(max(-10, min(10, round((speed - 1) * 10))))
        v.Volume = int(volume * 100)
        v.Speak(text, 1)   # SVSFlagsAsync
        while not v.WaitUntilDone(100):
            if self._cancel.is_set():
                v.Speak("", 3)   # SVSFPurgeBeforeSpeak: dừng ngay
                return

    def stop(self):
        self._cancel.set()


class NeuralVoiceServer:
    """Chạy script Python giọng đọc (piper_server.py / vieneu_server.py) ở nền, giao thức giống bản Mac."""

    def __init__(self, kind: str, data: Path):
        self.kind = kind
        self.data = data
        venv = "venv" if kind == "piper" else "vieneu-venv"
        py = data / "tts" / venv / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
        self.python = py
        self.script = data / "tts" / f"{kind}_server.py"
        self.voices = piper_voices(data) if kind == "piper" else VIENEU_VOICES
        self.voice: NeuralVoice | None = self.voices[0] if self.voices else None
        self.proc: subprocess.Popen | None = None
        self._io = threading.Lock()
        self._cancel = threading.Event()
        self.device = "cpu"   # VieNeu: "cpu" | "gpu" (do người dùng chọn)
        self._last_io = 0.0

    def set_device(self, device: str):
        """Đổi CPU/Card cho VieNeu: tắt máy chủ đang chạy, lần đọc sau tự khởi động lại trên thiết bị mới."""
        if self.kind != "vieneu" or device == self.device:
            return
        self.device = device
        self.stop()
        self.close()

    @property
    def available(self) -> bool:
        if not (self.python.exists() and self.script.exists() and self.voices):
            return False
        if self.kind == "vieneu":
            return (self.data / "models" / "hf" / "hub").exists()
        return True

    def _ensure(self):
        if self.proc and self.proc.poll() is None:
            return
        self._refresh_script()
        env = dict(os.environ, HF_HOME=str(self.data / "models" / "hf"), HF_HUB_OFFLINE="1",
                   HF_HUB_DISABLE_TELEMETRY="1", PYTHONNOUSERSITE="1", PYTHONIOENCODING="utf-8",
                   TALIVESUB_VIENEU_DEVICE="cuda" if self.device == "gpu" else "cpu")
        self.proc = subprocess.Popen([str(self.python), str(self.script)], cwd=str(self.data),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     env=env, creationflags=NO_WINDOW)
        if self._u32() != 1:
            self.proc = None
            raise RuntimeError(f"Không khởi động được giọng {self.kind}")

    def _refresh_script(self):
        """Script máy chủ giọng đọc chỉ được chép lúc cài model: cập nhật bản mới đi kèm app nếu khác."""
        try:
            from . import resources
            src = resources.path("tts", self.script.name)
            if src.exists() and src.resolve() != self.script.resolve() and \
                    (not self.script.exists() or src.read_bytes() != self.script.read_bytes()):
                self.script.write_bytes(src.read_bytes())
        except OSError:
            pass

    def _read(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            part = self.proc.stdout.read(n - len(buf))
            if not part:
                raise EOFError
            buf += part
            self._last_io = time.monotonic()
        return buf

    def _u32(self) -> int:
        return struct.unpack("<I", self._read(4))[0]

    def warm_up(self):
        """Nạp model sẵn ở nền để câu đầu tiên không phải chờ."""
        def run():
            with self._io:
                try:
                    self._ensure()
                except Exception:
                    self.proc = None
        threading.Thread(target=run, daemon=True).start()

    def speak(self, text: str, speed: float, volume: float) -> None:
        import numpy as np   # nạp khi cần: TA-LiveSub Server dùng danh sách giọng ở đây mà không cần numpy
        import sounddevice as sd
        self._cancel.clear()
        req = {"text": text, **(self.voice.request if self.voice else {})}
        if abs(speed - 1) > 0.01:
            # Piper + VieNeu: đọc ở nhịp tự nhiên rồi máy chủ tăng/giảm tốc đều cả câu (WSOLA, giữ cao độ).
            # Piper trước đây dùng length_scale: ép âm tới mức "nuốt chữ" mà không nhanh thật (×2 chỉ ×1,2).
            req["speed"] = speed
        with self._io:
            # Chạy lâu dễ gặp một lần trục trặc (loa/tai nghe đổi, OBS giữ thiết bị, câu lạ làm giọng lỗi).
            # Trước đây lỗi đó làm lệch giao thức với máy chủ giọng → app chờ mãi, từ đó không đọc câu nào nữa.
            # Giờ: lỗi phát loa thì bỏ tiếng câu đó nhưng vẫn đọc hết dữ liệu; lỗi khác hoặc máy chủ im quá
            # SERVER_TIMEOUT_S giây thì tắt máy chủ, câu sau tự khởi động lại sạch sẽ.
            done = threading.Event()
            stream = None
            try:
                self._ensure()
                proc = self.proc
                self._last_io = time.monotonic()
                threading.Thread(target=self._watchdog, args=(proc, done), daemon=True).start()
                proc.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
                proc.stdin.flush()
                sr = self._u32()
                if not 4000 <= sr <= 192000:
                    raise EOFError   # lệch giao thức
                play_ok = True
                # Gom đủ PREBUFFER_S giây rồi mới phát, đệm thiết bị loại "high": nếu đoạn sau tới trễ
                # (CPU bận), loa không bị cạn giữa chừng → hết tiếng "bụp/khực".
                pending: list[np.ndarray] = []
                pending_n = 0
                while (n := self._u32()) > 0:
                    if n > 64_000_000:
                        raise EOFError   # lệch giao thức
                    pcm = np.frombuffer(self._read(n), dtype="<i2").astype(np.float32) / 32768 * volume
                    if self._cancel.is_set() or not play_ok:
                        continue   # đọc hết phần còn lại cho đúng giao thức, nhưng không phát
                    pending.append(pcm)
                    pending_n += pcm.size
                    if stream is None and pending_n < PREBUFFER_S * sr:
                        continue
                    try:
                        if stream is None:
                            stream = sd.OutputStream(samplerate=sr, channels=1, dtype="float32", latency="high")
                            stream.start()
                        stream.write(np.concatenate(pending).reshape(-1, 1))
                        self._last_io = time.monotonic()   # phát xong một đoạn dài không tính là treo
                    except Exception:   # noqa: BLE001 — lỗi thiết bị phát: bỏ tiếng câu này thôi
                        play_ok = False
                    pending, pending_n = [], 0
                if pending and play_ok and not self._cancel.is_set():   # câu ngắn hơn PREBUFFER_S
                    try:
                        if stream is None:
                            stream = sd.OutputStream(samplerate=sr, channels=1, dtype="float32", latency="high")
                            stream.start()
                        stream.write(np.concatenate(pending).reshape(-1, 1))
                        self._last_io = time.monotonic()   # phát xong một đoạn dài không tính là treo
                    except Exception:   # noqa: BLE001
                        pass
            except Exception:   # noqa: BLE001 — EOF, ống hỏng, lệch giao thức, máy chủ bị watchdog tắt…
                self.close()
            finally:
                done.set()
                if stream is not None:
                    try:
                        if self._cancel.is_set():
                            stream.abort()
                        else:
                            stream.stop()   # chờ phát hết phần đệm
                        stream.close()
                    except Exception:   # noqa: BLE001
                        pass

    def _watchdog(self, proc, done: threading.Event):
        """Máy chủ giọng im lặng quá lâu giữa chừng (treo/kẹt) → tắt nó để app không chờ mãi."""
        while not done.wait(1.0):
            if time.monotonic() - self._last_io > SERVER_TIMEOUT_S:
                try:
                    proc.kill()   # làm _read() nhận EOF → speak() thoát, câu sau khởi động lại
                except Exception:   # noqa: BLE001
                    pass
                return

    def stop(self):
        self._cancel.set()

    def close(self):
        if self.proc:
            try:
                self.proc.terminate()
            except Exception:
                pass
        self.proc = None


class Speaker:
    """Hàng đợi đọc chạy trên một luồng riêng."""

    def __init__(self):
        self.backend = None
        self.policy = "speedUp"
        self.base_speed = 1.0
        self.volume = 1.0
        self.max_backlog = 3
        self._queue: list[str] = []
        self._cv = threading.Condition()
        self._speaking = False
        threading.Thread(target=self._loop, daemon=True).start()

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def speak(self, text: str):
        text = text.strip()
        if not text:
            return
        with self._cv:
            if self.policy == "interrupt":
                self._queue = [text]
                if self._speaking and self.backend:
                    self.backend.stop()
            else:
                self._queue.append(text)
                if self.policy == "speedUp" and len(self._queue) > self.max_backlog:
                    del self._queue[:-self.max_backlog]
            self._cv.notify()

    def stop(self):
        with self._cv:
            self._queue.clear()
        if self.backend:
            self.backend.stop()

    def _loop(self):
        while True:
            with self._cv:
                while not self._queue:
                    self._cv.wait()
                text = self._queue.pop(0)
                backlog = len(self._queue)
                backend = self.backend
            if backend is None:
                continue
            catch_up = min(1 + 0.2 * backlog, 1.6) if self.policy == "speedUp" else 1.0
            # Thoại dồn dập: nhanh dần nhưng không quá MAX_CATCHUP_SPEED — nhanh thật hơn mức này thì giọng
            # nào cũng khó nghe (Whisper nghe sai ~9% ở ×2, vài chữ ở ×1,5). Người dùng tự đặt cao hơn thì giữ mức của họ.
            speed = max(self.base_speed, min(self.base_speed * catch_up, MAX_CATCHUP_SPEED))
            self._speaking = True
            try:
                backend.speak(text, speed, self.volume)
            except Exception:
                pass
            finally:
                with self._cv:
                    self._speaking = bool(self._queue)
