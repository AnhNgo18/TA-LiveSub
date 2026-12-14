"""Giọng đọc trên server: chạy cùng các script máy chủ giọng của app (resources/tts/*_server.py),
nhưng thay vì phát ra loa thì chuyển từng đoạn âm thanh cho app qua mạng."""
import json
import os
import struct
import subprocess
import threading
import time
from pathlib import Path

from talivesub import resources
from talivesub.servers import IS_WINDOWS, NO_WINDOW
from talivesub.tts import VIENEU_VOICES, NeuralVoice, piper_voices

SERVER_TIMEOUT_S = 30   # máy chủ giọng im quá chừng này giây giữa một câu → coi như treo, tắt đi
ENGINE_NAMES = {"piper": "Neural nhanh", "vieneu": "Neural cao cấp"}


class Cancelled(Exception):
    pass


class VoiceProcess:
    """Một máy chủ giọng đọc (Piper hoặc VieNeu) chạy nền; mỗi lúc đọc một câu."""

    def __init__(self, kind: str, data: Path, device: str = "cpu", threads: int = 0):
        self.kind = kind
        self.data = data
        self.device = device            # VieNeu: "gpu" | "cpu"
        self.threads = threads          # VieNeu trên CPU: số luồng (0 = engine tự chọn, tối đa 8)
        venv = "venv" if kind == "piper" else "vieneu-venv"
        self.python = data / "tts" / venv / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
        self.script = data / "tts" / f"{kind}_server.py"
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self._last_io = 0.0

    @property
    def voices(self) -> list[NeuralVoice]:
        return piper_voices(self.data) if self.kind == "piper" else VIENEU_VOICES

    @property
    def available(self) -> bool:
        if not (self.python.exists() and (self.script.exists() or resources.path("tts", self.script.name).exists())):
            return False
        if self.kind == "vieneu":
            return (self.data / "models" / "hf" / "hub").exists()
        return bool(self.voices)

    def voice(self, voice_id: str | None) -> NeuralVoice | None:
        vs = self.voices
        return next((v for v in vs if v.id == voice_id), vs[0] if vs else None)

    def _ensure(self):
        if self.proc and self.proc.poll() is None:
            return
        self._refresh_script()
        env = dict(os.environ, HF_HOME=str(self.data / "models" / "hf"), HF_HUB_OFFLINE="1",
                   HF_HUB_DISABLE_TELEMETRY="1", PYTHONNOUSERSITE="1", PYTHONIOENCODING="utf-8",
                   TALIVESUB_VIENEU_DEVICE="cuda" if self.device == "gpu" else "cpu",
                   TALIVESUB_VIENEU_THREADS=str(self.threads or ""))
        (self.data / "runtime").mkdir(parents=True, exist_ok=True)
        log = open(self.data / "runtime" / f"server-{self.kind}.log", "ab")
        self.proc = subprocess.Popen([str(self.python), str(self.script)], cwd=str(self.data),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                     env=env, creationflags=NO_WINDOW)
        if self._u32() != 1:
            self.close()
            raise RuntimeError(f"Không khởi động được giọng {ENGINE_NAMES.get(self.kind, self.kind)}")

    def _refresh_script(self):
        """Luôn dùng script giọng đọc đi kèm server (bản mới nhất)."""
        src = resources.path("tts", self.script.name)
        try:
            if src.exists() and (not self.script.exists() or src.read_bytes() != self.script.read_bytes()):
                self.script.parent.mkdir(parents=True, exist_ok=True)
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
        with self.lock:
            self._ensure()

    def synth(self, text: str, voice_id: str | None, speed: float, on_start, on_chunk, cancelled) -> None:
        """Tạo giọng cho một câu: on_start(sample_rate), rồi on_chunk(pcm) từng đoạn ngay khi model tạo xong.
        cancelled() = True giữa chừng: vẫn đọc hết dữ liệu cho đúng giao thức nhưng không gửi đi."""
        v = self.voice(voice_id)
        req = {"text": text, **(v.request if v else {})}
        if abs(speed - 1) > 0.01:
            req["speed"] = speed
        with self.lock:
            done = threading.Event()
            try:
                self._ensure()
                proc = self.proc
                self._last_io = time.monotonic()
                threading.Thread(target=self._watchdog, args=(proc, done), daemon=True).start()
                proc.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
                proc.stdin.flush()
                sr = self._u32()
                if not 4000 <= sr <= 192000:
                    raise EOFError
                on_start(sr)
                while (n := self._u32()) > 0:
                    if n > 64_000_000:
                        raise EOFError
                    pcm = self._read(n)
                    if not cancelled():
                        on_chunk(pcm)
            except (EOFError, OSError, ValueError) as e:
                self.close()   # máy chủ giọng hỏng / bị watchdog tắt: câu sau tự khởi động lại
                raise RuntimeError(f"Giọng {ENGINE_NAMES.get(self.kind, self.kind)} bị lỗi") from e
            finally:
                done.set()

    def _watchdog(self, proc, done: threading.Event):
        while not done.wait(1.0):
            if time.monotonic() - self._last_io > SERVER_TIMEOUT_S:
                try:
                    proc.kill()
                except OSError:
                    pass
                return

    def close(self):
        if self.proc:
            try:
                self.proc.terminate()
            except OSError:
                pass
        self.proc = None
