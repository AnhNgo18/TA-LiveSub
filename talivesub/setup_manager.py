"""Trang "Cài đặt model": tự tải Python riêng, giọng Piper/VieNeu, model dịch (llama.cpp), bộ nghe Whisper.

Phiên bản được cố định để lần nào cài cũng giống nhau. Tải tiếp được nếu mạng rớt (file .part).
"""
import os
import shutil
import ssl
import subprocess
import sys
import tarfile
import threading
import urllib.request
import zipfile
from pathlib import Path

from . import resources
from .servers import GEMMA_FILE, NO_WINDOW, gemma_model, llama_binary, whisper_binary, whisper_model

IS_WINDOWS = sys.platform == "win32"
HF = "https://huggingface.co"
GH = "https://github.com"

if IS_WINDOWS:
    PYTHON_URL = f"{GH}/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%2B20261124-x86_64-pc-windows-msvc-install_only.tar.gz"
else:   # để chạy thử trên Mac khi phát triển
    PYTHON_URL = f"{GH}/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%2B20261124-aarch64-apple-darwin-install_only.tar.gz"
LLAMA_TAG = "b12819"
LLAMA_URL = f"{GH}/ggml-org/llama.cpp/releases/download/{LLAMA_TAG}/llama-{LLAMA_TAG}-bin-win-vulkan-x64.zip"
WHISPER_TAG = "b5907"
WHISPER_CUDA_URL = f"{GH}/ggml-org/whisper.cpp/releases/download/{WHISPER_TAG}/whisper-bin-win-cuda-12.4.0-x64.zip"
WHISPER_CPU_URL = f"{GH}/ggml-org/whisper.cpp/releases/download/{WHISPER_TAG}/whisper-blas-bin-x64.zip"
WHISPER_TURBO = ("ggml-large-v3-turbo-q5_0.bin", 574_041_195)
WHISPER_SMALL = ("ggml-small-q5_1.bin", 190_085_487)
GEMMA_URL = f"{HF}/lmstudio-community/gemma-3-4B-it-qat-GGUF/resolve/main/{GEMMA_FILE}"
GEMMA_BYTES = 2_363_511_904
PIPER_PACKAGE = "piper-tts==1.8.0"
VIENEU_PACKAGE = "vieneu==3.8.5"
# VieNeu chỉ đòi tokenizers>=0.20, không chặn bản trên. tokenizers 1.0.0 (16/12/2026) bỏ Tokenizer.encode nên
# VieNeu cài mới bị lỗi "'tokenizers.Tokenizer' object has no attribute 'encode'": khoá về 0.x (đã thử với 0.23.3).
VIENEU_PINS = ["tokenizers>=0.20,<1.0"]


def _vieneu_venv_ok(venv: Path) -> bool:
    """False nếu môi trường VieNeu đang có tokenizers 1.x (cài sau 16/12/2026): coi như chưa cài để người dùng bấm
    cài lại, lần cài lại sẽ hạ tokenizers về 0.x."""
    return not any(venv.glob("**/site-packages/tokenizers-1.*.dist-info"))


# Chỉ dùng giọng có giấy phép rõ ràng, cho phép dùng thương mại (xem THIRD_PARTY_NOTICES.md).
PIPER_VOICES = [
    ("vi_VN-vais1000-medium", f"{HF}/rhasspy/piper-voices/resolve/main/vi/vi_VN/vais1000/medium/vi_VN-vais1000-medium", 63_221_984),
    ("vi_VN-csa-v3-medium", f"{HF}/CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39/resolve/main/vi_VN-csa-voice-piper-v3-medium", 77_100_991),
]


_SSL_CTX = None

SSL_HELP = ("Lỗi chứng chỉ bảo mật (SSL) khi tải. Thường do: ngày giờ máy bị sai (bật \"Set time automatically\"), "
            "phần mềm diệt virus đang quét HTTPS, VPN/proxy, hoặc mạng chặn. Sửa rồi bấm cài lại, app tải tiếp phần còn thiếu.")


def ssl_context() -> ssl.SSLContext:
    """Chứng chỉ của Windows + bộ chứng chỉ gốc đi kèm app (certifi).

    Máy Windows lâu không cập nhật có thể thiếu chứng chỉ gốc của GitHub/HuggingFace → urllib báo
    CERTIFICATE_VERIFY_FAILED dù trình duyệt vẫn vào được. Thêm certifi để vẫn tải được; vẫn giữ kho của
    Windows để máy có phần mềm diệt virus/công ty chèn chứng chỉ riêng vẫn chạy như cũ.
    """
    global _SSL_CTX
    if _SSL_CTX is None:
        ctx = ssl.create_default_context()
        try:
            import certifi
            ctx.load_verify_locations(cafile=certifi.where())
        except Exception:   # noqa: BLE001
            pass
        _SSL_CTX = ctx
    return _SSL_CTX


def _is_ssl_error(e: BaseException) -> bool:
    return isinstance(e, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(e) or "SSL" in type(e).__name__


def has_nvidia() -> bool:
    if not IS_WINDOWS:
        return False
    return Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe").exists()


ITEMS = {
    "piper": ("Giọng Neural nhanh (Piper)", "6 giọng nam/nữ, đọc gần như tức thì.", 510_000_000),
    "vieneu": ("Giọng Neural cao cấp (VieNeu)", "25 giọng tự nhiên nhất, chất lượng 48 kHz.", 1_600_000_000),
    "vieneu_gpu": ("VieNeu chạy trên card NVIDIA (tuỳ chọn)",
                   "Thêm PyTorch CUDA để VieNeu chạy trên card, nhẹ CPU. Hợp với máy CHỈ để dịch (nhận hình từ "
                   "capture card). Máy vừa chơi game vừa dịch nên giữ CPU: bản card chiếm thêm ~1,5 GB VRAM của game.",
                   3_600_000_000),
    "llm": ("Model dịch offline (gemma 3 4B)", "Dịch không cần mạng, chạy trên card đồ hoạ, không cần LM Studio.", 2_420_000_000),
    "whisper": ("Nghe giọng nói (Whisper)", "Cần cho chế độ Âm thanh. Có card NVIDIA thì dùng bản GPU (nhanh, chính xác hơn).", 0),
}


# Giấy phép của từng mục (hiện trong trang cài đặt; chi tiết ở THIRD_PARTY_NOTICES.md).
ITEM_LICENSES = {
    "piper": 'Piper TTS: GPL-3.0 · giọng Mai (vais1000) và 5 giọng CSA: MIT · '
             'dữ liệu VAIS-1000: <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>',
    "vieneu": 'VieNeu-TTS v3 Turbo + MOSS Audio Tokenizer: Apache-2.0 (giọng có sẵn được phép dùng thương mại)',
    "vieneu_gpu": 'PyTorch: BSD-3-Clause · thư viện CUDA: theo giấy phép của NVIDIA',
    "llm": 'Gemma 3 (Google): <a href="https://gemma.ai/resources/terms/">Gemma Terms of Use</a> và '
           '<a href="https://gemma.ai/resources/prohibited-use/">Prohibited Use Policy</a> · llama.cpp: MIT',
    "whisper": 'Whisper (OpenAI) + whisper.cpp: MIT',
}


OPTIONAL = {"vieneu_gpu"}   # mục tuỳ chọn: không bật sẵn trong trang cài đặt
TORCH_CUDA_INDEX = "https://download.pytorch.org/whl/cu128"   # torch 2.8.0 (vieneu[cuda]) bản CUDA 12.8
VIENEU_REPO = "models--pnnbao-ump--VieNeu-TTS-v3-Turbo"


def visible_items() -> list[str]:
    """Mục hiện trong trang cài đặt: VieNeu-card chỉ hiện khi máy có card NVIDIA."""
    return [k for k in ITEMS if k != "vieneu_gpu" or has_nvidia()]


def vieneu_gpu_ready(data: Path) -> bool:
    """Đủ để VieNeu chạy trên card: PyTorch trong vieneu-venv + bản model PyTorch đã tải."""
    venv = data / "tts" / "vieneu-venv"
    torch_ok = (venv / "Lib" / "site-packages" / "torch").exists() or any(venv.glob("lib/python3*/site-packages/torch"))
    hub = data / "models" / "hf" / "hub"
    model_ok = any((hub / VIENEU_REPO / "snapshots").glob("*/update")) and \
        (hub / "models--OpenMOSS-Team--MOSS-Audio-Tokenizer-Nano").exists()
    return has_nvidia() and torch_ok and model_ok


def item_bytes(key: str, data: Path) -> int:
    if key == "whisper":
        return 1_320_000_000 if has_nvidia() else 215_000_000
    if key == "llm" and gemma_model(data):
        return 40_000_000
    return ITEMS[key][2]


def venv_python(data: Path, name: str) -> Path:
    return data / "tts" / name / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def is_installed(key: str, data: Path) -> bool:
    if key == "piper":
        return (venv_python(data, "venv").exists() and (data / "tts" / "piper_server.py").exists()
                and all((data / "models" / "piper" / f"{f}.onnx").exists() and
                        (data / "models" / "piper" / f"{f}.onnx.json").exists() for f, _, _ in PIPER_VOICES))
    if key == "vieneu":
        return (venv_python(data, "vieneu-venv").exists() and (data / "tts" / "vieneu_server.py").exists()
                and (data / "models" / "hf" / "hub" / VIENEU_REPO).exists()
                and _vieneu_venv_ok(data / "tts" / "vieneu-venv"))
    if key == "vieneu_gpu":
        return is_installed("vieneu", data) and vieneu_gpu_ready(data)
    if key == "llm":
        return bool(llama_binary(data) and gemma_model(data))
    if key == "whisper":
        return bool(whisper_binary(data) and whisper_model(data))
    return False


class Cancelled(Exception):
    pass


class SetupManager:
    """on_state(key, text, fraction|None, status) với status ∈ {"idle","installed","working","failed"}."""

    def __init__(self, data: Path, on_state, on_log, on_done):
        self.data = data
        self.on_state, self.on_log, self.on_done = on_state, on_log, on_done
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        self.busy = False

    def install(self, keys: list[str]):
        if self.busy:
            return
        self.busy = True
        self._cancel.clear()
        threading.Thread(target=self._run, args=(keys,), daemon=True).start()

    def cancel(self):
        self._cancel.set()
        if self._proc:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def _run(self, keys):
        for key in keys:
            if self._cancel.is_set():
                break
            try:
                self.data.mkdir(parents=True, exist_ok=True)
                getattr(self, f"_install_{key}")()
                ok = is_installed(key, self.data)
                self.on_state(key, "Đã cài" if ok else "Cài xong nhưng thiếu file, bấm cài lại.", None,
                              "installed" if ok else "failed")
            except Cancelled:
                self.on_state(key, "Đã dừng", None, "idle")
            except Exception as e:   # noqa: BLE001
                self.on_state(key, str(e), None, "idle" if self._cancel.is_set() else "failed")
        self.busy = False
        self.on_done()

    # ------------------------------------------------------------ từng mục
    def _install_piper(self):
        self._python("piper")
        self._venv("venv", PIPER_PACKAGE, "piper")
        self._copy_script("piper_server.py")
        for i, (f, url, size) in enumerate(PIPER_VOICES, 1):
            label = f"Tải giọng {i}/{len(PIPER_VOICES)}"
            self._download(url + ".onnx.json", self.data / "models" / "piper" / f"{f}.onnx.json", 8_000, "piper", label)
            self._download(url + ".onnx", self.data / "models" / "piper" / f"{f}.onnx", size, "piper", label)

    def _install_vieneu(self):
        self._python("vieneu")
        # Bản ONNX/CPU (mặc định). Bản chạy trên card là mục riêng "vieneu_gpu" (tuỳ chọn, +3,5 GB).
        self._venv("vieneu-venv", VIENEU_PACKAGE, "vieneu", VIENEU_PINS)
        self._copy_script("vieneu_server.py")
        hf = self.data / "models" / "hf"
        hf.mkdir(parents=True, exist_ok=True)
        code = ("from vieneu import Vieneu\n"
                "tts = Vieneu(mode='v3turbo', precision='fp32', device='cpu')\n"
                "tts.infer('Xin chào.', voice=tts.get_preset_voice(None), show_progress=False)\n"
                "print('ok')\n")
        self.on_state("vieneu", "Tải model giọng VieNeu (~600 MB)…", None, "working")
        self._exec([str(venv_python(self.data, "vieneu-venv")), "-c", code],
                   env={"HF_HOME": str(hf), "HF_HUB_DISABLE_TELEMETRY": "1"})

    def _install_vieneu_gpu(self):
        """PyTorch CUDA + bản model PyTorch để VieNeu chạy trên card NVIDIA (máy chỉ để dịch)."""
        if not is_installed("vieneu", self.data):
            self._install_vieneu()
        self.on_state("vieneu_gpu", "Cài PyTorch CUDA (~3,4 GB, có thể mất 5–15 phút)…", None, "working")
        self._pip(venv_python(self.data, "vieneu-venv"),
                  [VIENEU_PACKAGE.replace("vieneu==", "vieneu[cuda]=="), *VIENEU_PINS, "--extra-index-url", TORCH_CUDA_INDEX])
        hf = self.data / "models" / "hf"
        code = ("import torch\n"
                "assert torch.cuda.is_available(), 'PyTorch không nhận card NVIDIA (cập nhật driver card rồi thử lại)'\n"
                "from vieneu import Vieneu\n"
                "tts = Vieneu(mode='v3turbo', precision='fp32', device='cuda')\n"
                "tts.infer('Xin chào.', voice=tts.get_preset_voice(None), show_progress=False)\n"
                "print('ok')\n")
        self.on_state("vieneu_gpu", "Tải bản model VieNeu cho card…", None, "working")
        self._exec([str(venv_python(self.data, "vieneu-venv")), "-c", code],
                   env={"HF_HOME": str(hf), "HF_HUB_DISABLE_TELEMETRY": "1"})

    def _install_llm(self):
        if not llama_binary(self.data):
            self._fetch_zip(LLAMA_URL, self.data / "runtime" / "llama", 40_000_000, "llm", "Tải bộ chạy llama.cpp")
        if not gemma_model(self.data):
            self._download(GEMMA_URL, self.data / "models" / "llm" / GEMMA_FILE, GEMMA_BYTES, "llm", "Tải model gemma 3 4B")

    def _install_whisper(self):
        gpu = has_nvidia()
        if not whisper_binary(self.data):
            url, size = (WHISPER_CUDA_URL, 735_000_000) if gpu else (WHISPER_CPU_URL, 21_000_000)
            self._fetch_zip(url, self.data / "runtime" / "whisper", size, "whisper",
                            "Tải Whisper bản GPU" if gpu else "Tải Whisper")
        if not whisper_model(self.data):
            name, size = WHISPER_TURBO if gpu else WHISPER_SMALL
            self._download(f"{HF}/ggerganov/whisper.cpp/resolve/main/{name}",
                           self.data / "models" / "whisper" / name, size, "whisper", "Tải model Whisper")

    # ------------------------------------------------------------ công cụ
    def _python(self, key):
        py = self.data / "runtime" / "python" / ("python.exe" if IS_WINDOWS else "bin/python3")
        if py.exists():
            return py
        tgz = self.data / "runtime" / "python.tar.gz"
        self._download(PYTHON_URL, tgz, 47_000_000 if IS_WINDOWS else 25_000_000, key, "Tải Python")
        self.on_state(key, "Giải nén Python…", None, "working")
        with tarfile.open(tgz) as t:
            t.extractall(self.data / "runtime", filter="data")
        tgz.unlink(missing_ok=True)
        return py

    def _venv(self, name, package, key, extra=()):
        py = self._python(key)
        venv = self.data / "tts" / name
        if not venv_python(self.data, name).exists():
            self.on_state(key, "Tạo môi trường Python…", None, "working")
            (self.data / "tts").mkdir(parents=True, exist_ok=True)
            self._exec([str(py), "-m", "venv", str(venv)])
        self.on_state(key, f"Cài thư viện {package} (có thể mất vài phút)…", None, "working")
        self._pip(venv_python(self.data, name), [package, *extra])

    def _pip(self, python: Path, args: list[str]):
        """pip install; lỗi (thường là chứng chỉ SSL trên máy thiếu chứng chỉ gốc) thì thử lại bằng bộ chứng chỉ
        đi kèm pip thay vì kho của Windows."""
        base = [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-input"]
        try:
            self._exec(base + args)
        except Cancelled:
            raise
        except RuntimeError:
            try:
                self._exec(base + ["--use-deprecated=legacy-certs"] + args)
            except RuntimeError as e:
                if "SSL" in str(e) or "CERTIFICATE" in str(e).upper():
                    raise RuntimeError(SSL_HELP) from None
                raise

    def _copy_script(self, name):
        src = resources.path("tts", name)
        dst = self.data / "tts" / name
        if src.resolve() != dst.resolve():
            shutil.copyfile(src, dst)

    def _fetch_zip(self, url, dest: Path, size, key, label):
        z = dest.with_suffix(".zip")
        self._download(url, z, size, key, label)
        self.on_state(key, "Giải nén…", None, "working")
        if dest.exists():
            shutil.rmtree(dest)
        with zipfile.ZipFile(z) as f:
            f.extractall(dest)
        z.unlink(missing_ok=True)

    def _download(self, url, dest: Path, approx: int, key, label):
        if dest.exists():
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        for attempt in range(4):
            have = part.stat().st_size if part.exists() else 0
            req = urllib.request.Request(url, headers={"User-Agent": "TA-LiveSub",
                                                       **({"Range": f"bytes={have}-"} if have else {})})
            try:
                with urllib.request.urlopen(req, timeout=30, context=ssl_context()) as r:
                    if have and r.status != 206:   # máy chủ không hỗ trợ tải tiếp → tải lại từ đầu
                        have = 0
                    total = have + int(r.headers.get("Content-Length") or 0) or approx
                    with open(part, "ab" if have else "wb") as f:
                        done = have
                        while chunk := r.read(1 << 20):
                            if self._cancel.is_set():
                                raise Cancelled
                            f.write(chunk)
                            done += len(chunk)
                            self.on_state(key, f"{label}: {_fmt(done)} / {_fmt(total)}", min(done / total, 0.99), "working")
                part.replace(dest)
                return
            except Cancelled:
                raise
            except Exception as e:   # noqa: BLE001
                if attempt == 3:
                    if _is_ssl_error(e) or _is_ssl_error(getattr(e, "reason", e)):
                        raise RuntimeError(SSL_HELP) from None
                    raise RuntimeError(f"Tải thất bại ({e}). Kiểm tra mạng rồi bấm cài lại, app sẽ tải tiếp phần còn thiếu.")
                self.on_state(key, f"{label}: mạng chập chờn, thử lại…", None, "working")
                self._cancel.wait(3)

    def _exec(self, cmd, env=None):
        if self._cancel.is_set():
            raise Cancelled
        full_env = dict(os.environ, PYTHONNOUSERSITE="1", PYTHONIOENCODING="utf-8", **(env or {}))
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=full_env,
                                      creationflags=NO_WINDOW)
        last = ""
        for raw in self._proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if line:
                last = line[:200]
                self.on_log(last)
        code = self._proc.wait()
        self._proc = None
        if self._cancel.is_set():
            raise Cancelled
        if code != 0:
            raise RuntimeError(f"Lỗi khi chạy {Path(cmd[0]).name} (mã {code}). {last}")


def _fmt(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def free_bytes(path: Path) -> int:
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return 0
