"""Chạy các máy chủ model ở nền: llama.cpp (dịch) và whisper.cpp (nghe giọng nói)."""
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0   # CREATE_NO_WINDOW: không bật cửa sổ đen
EXE = ".exe" if IS_WINDOWS else ""

GEMMA_FILE = "gemma-3-4B-it-QAT-Q4_0.gguf"


def find_file(root: Path, name: str) -> Path | None:
    """Tìm file trong thư mục (bản giải nén có thể nằm trong thư mục con như Release/)."""
    if not root.exists():
        return None
    direct = root / name
    if direct.exists():
        return direct
    for p in root.rglob(name):
        return p
    return None


def llama_binary(data: Path) -> Path | None:
    return find_file(data / "runtime" / "llama", "llama-server" + EXE)


def gemma_model(data: Path) -> Path | None:
    for p in (data / "models" / "llm" / GEMMA_FILE,
              data / "models" / "lmstudio" / "lmstudio-community" / "gemma-3-4B-it-qat-GGUF" / GEMMA_FILE):
        if p.exists():
            return p
    return None


def whisper_binary(data: Path) -> Path | None:
    return find_file(data / "runtime" / "whisper", "whisper-server" + EXE)


def whisper_model(data: Path) -> Path | None:
    d = data / "models" / "whisper"
    for name in ("ggml-large-v3-turbo-q5_0.bin", "ggml-small-q5_1.bin"):
        if (d / name).exists():
            return d / name
    return None


class LocalServer:
    """Bật một chương trình máy chủ HTTP ở nền, chờ /health sẵn sàng, tắt khi thoát app."""

    def __init__(self, name: str, port: int):
        self.name = name
        self.port = port
        self.proc: subprocess.Popen | None = None
        self.args_key: tuple | None = None
        self._lock = threading.Lock()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def healthy(self) -> bool:
        try:
            with urllib.request.urlopen(self.base + "/health", timeout=2) as r:
                return r.status == 200
        except Exception:
            return False

    def ensure_running(self, exe: Path, args: list[str], log: Path, timeout: float = 180) -> None:
        with self._lock:
            key = (str(exe), tuple(args))
            if self.proc and self.proc.poll() is None and self.args_key == key and self.healthy():
                return
            if self.proc and (self.proc.poll() is not None or self.args_key != key):
                self.stop()
            if not self.proc:
                log.parent.mkdir(parents=True, exist_ok=True)
                fh = open(log, "wb")
                self.proc = subprocess.Popen(
                    [str(exe), *args, "--host", "127.0.0.1", "--port", str(self.port)],
                    cwd=str(exe.parent), stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    creationflags=NO_WINDOW)
                self.args_key = key
            deadline = time.time() + timeout
            while time.time() < deadline:
                if self.healthy():
                    return
                if self.proc.poll() is not None:
                    break
                time.sleep(0.5)
            self.stop()
            raise RuntimeError(f"Không bật được {self.name} (xem {log}).")

    def stop(self):
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None
        self.args_key = None


LLAMA = LocalServer("model dịch tích hợp", 8089)
WHISPER = LocalServer("bộ nghe giọng nói Whisper", 8090)


def start_llama(data: Path, ctx: int = 4096):
    """ctx: số token ngữ cảnh chung cho mọi khe (app: 4096; TA-LiveSub Server: 8192 để app khác gửi lô 10 câu qua việc "chat")."""
    exe, model = llama_binary(data), gemma_model(data)
    if not exe or not model:
        raise RuntimeError('Chưa cài model dịch tích hợp. Bấm "Cài đặt model…" ở đầu cột cài đặt.')
    LLAMA.ensure_running(exe, ["-m", str(model), "-ngl", "99", "-c", str(ctx), "--alias", "local"],
                         data / "runtime" / "llama-server.log")


def start_whisper(data: Path, language: str):
    exe, model = whisper_binary(data), whisper_model(data)
    if not exe or not model:
        raise RuntimeError('Chưa cài bộ nghe giọng nói. Bấm "Cài đặt model…" ở đầu cột cài đặt.')
    threads = str(max(2, min(8, (os.cpu_count() or 4) - 1)))
    WHISPER.ensure_running(exe, ["-m", str(model), "-l", language, "-t", threads, "-nt"],
                           data / "runtime" / "whisper-server.log")


def stop_all():
    LLAMA.stop()
    WHISPER.stop()
