"""Lõi TA-LiveSub Server: nhận việc qua mạng → dịch (Gemma tích hợp hoặc LM Studio) → đọc ngay trên máy này
→ trả chữ dịch và âm thanh về app. Dịch và đọc chạy trên hai luồng riêng: trong lúc đọc câu trước thì đã dịch câu sau.

Việc (JSON) app gửi:
  kind "pipeline": dịch rồi đọc.  "translate": chỉ dịch.  "speak": chỉ đọc (Đọc sub, câu đã dịch rồi, Nghe thử).
  text       chữ gửi đi dịch (đã thay tên bằng N1, N2…) hoặc chữ cần đọc
  body       chữ gốc chưa thay tên (dịch lại khi model làm mất mã tên)
  name_map   [[mã, tên], …]      lines  [[tên người nói | null, lời thoại], …]
  lang, context [[gốc, dịch], …], safe (dặn model nói giảm từ tục), filter {"custom": "…"} | null (lọc khi đọc)
  speak (bool), read_names (đọc cả tên người nói), engine "piper"|"vieneu", voice, speed
  kind "ocr": quét chữ thay cho máy chơi game. op "rec" (đọc chữ, ảnh RGB đã cắt), "det" (chỉ dò khung dòng chữ),
  "vi" (phụ đề tiếng Việt bằng Tesseract, ảnh BGRA), "warm" (nạp sẵn); png = ảnh PNG mã hoá base64; lang, centered.
  Trả TEXT_FINAL {"result": chữ, "boxes": [...], "words": n, "ms": thời gian quét}.
  kind "chat" (cho app khác, từ server 1.2): app tự soạn lời dặn (dịch theo lô 10 câu, giới hạn số chữ cho vừa khe
  lồng tiếng) → server chỉ chạy model dịch đang dùng. system, user, max_tokens, max_seconds.
  Trả TEXT_FINAL {"result": chữ model trả về (chưa lọc), "ms"}; chạy trên hàng riêng (2 việc cùng lúc) để không
  chặn hàng dịch từng câu của TA-LiveSub.
  kind "stream" (server 1.3, luồng thẳng): app chỉ gửi khung hình ("frame"), server tự quét → chờ chữ đứng yên → dịch
  → đọc (xem stream.py). kind "config" (1.3): app đổi cài đặt của server từ xa (ocr_device "gpu" | "cpu" | "auto"),
  vì máy chạy server thường không có màn hình. Từ 1.3 còn có cpu_threads (8 | 16: số nhân CPU cho VieNeu) và
  vieneu_workers (1 | 2: số giọng VieNeu chạy cùng lúc, 2 cần 16 nhân).
"""
import base64
import json
import os
import queue
import socket
import struct
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from talivesub import dialogue, lan_lm, remote
from talivesub.models import SAMPLE_LINES
from talivesub.servers import LLAMA, gemma_model, start_llama
from talivesub.textutil import is_meaningful
from talivesub.translator import (OpenAICompatibleTranslator, TranslatorError, _open_stream, _sse_events, clean,
                                  is_skip, looks_hallucinated, trim_repetition)
from talivesub.wordfilter import WordFilter

from . import NAME, VERSION
from .voices import ENGINE_NAMES, Cancelled, VoiceProcess

DEFAULT_CONFIG = {
    "port": remote.PORT,
    "translator": "builtin",                       # "builtin" (Gemma 3 4B tích hợp) | "lmstudio"
    "lm_url": "http://localhost:1234/v1",
    "lm_model": "",
    # Đo trên Xeon + GTX 1070 (13/12/2026): VieNeu bằng CPU nhanh hơn tốc độ đọc (×0,95), bằng card thì chậm hơn
    # (×1,1 → khoảng lặng giữa các câu). CPU còn để trống bộ nhớ card cho model dịch.
    "vieneu_device": "cpu",
    # Tổng số luồng CPU cho giọng VieNeu (8 hoặc 16). Một máy chủ VieNeu dùng quá 16 luồng không nhanh thêm.
    # Xeon E5-2699 v3 trên main X99 (13/12/2026): bật Turbo thì tắt ngang (Kernel-Power 41, nghi cụm cấp điện VRM)
    # từ 16 luồng + Gemma trên card; tắt Turbo thì chạy ổn cả khi ép 100% 36 luồng + Gemma.
    "cpu_threads": 8,
    # Số máy chủ VieNeu chạy song song (chỉ khi cpu_threads >= 16): câu sau được tạo giọng cùng lúc với câu trước.
    "vieneu_workers": 1,
    # Quét chữ (OCR) cho app: "auto" = thử cả card đồ hoạ (DirectML) lẫn CPU rồi chọn, ưu tiên card để CPU rảnh
    # cho giọng đọc; "gpu" / "cpu" = bắt buộc.
    "ocr_device": "auto",
}
OCR_CPU_THREADS = 4
OCR_GPU_SLOWER_OK = 1.5    # card chậm hơn CPU tới 1,5 lần vẫn chọn card: đỡ tải CPU (VRM của main Xeon yếu)

MAX_WORKERS = 2
CHAT_WORKERS = 2            # việc "chat": dịch 2 lô cùng lúc (llama-server có nhiều khe)
CHAT_MAX_TOKENS = 4096
CHAT_MAX_SECONDS = 120
LLAMA_CTX = 8192            # ngữ cảnh chung cho mọi khe: đủ cho 2 lô "chat" + câu của TA-LiveSub cùng lúc
FEATURES = ["pipeline", "translate", "speak", "ocr", "chat", "stream", "config"]
OCR_DEVICES = ("auto", "gpu", "cpu")
PARALLEL_MIN_THREADS = 16   # dưới mức này chia luồng ra chỉ làm từng câu chậm hơn tốc độ đọc


def load_config(data: Path) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        cfg.update(json.loads((data / "server.json").read_text("utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(data: Path, cfg: dict) -> None:
    (data / "server.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")


class NoModel(RuntimeError):
    """LM Studio chưa chạy model nào và người dùng chưa chọn model: chờ người dùng chọn, không phải lỗi."""


@dataclass
class Job:
    conn: "Connection"
    id: int
    spec: dict
    received: float = field(default_factory=time.perf_counter)
    cancelled: bool = False
    speech: str = ""
    # luồng thẳng: hàm gọi khi hàng dịch xong câu này (dịch xong / bỏ qua / lỗi / huỷ), cùng kết quả
    on_translated: object = None
    result: str | None = None
    skipped: bool = False


class Connection:
    def __init__(self, server: "Server", sock: socket.socket, addr):
        self.server, self.sock, self.addr = server, sock, addr
        self.lock = threading.Lock()
        self.alive = True
        self.app = ""
        self.jobs: dict[int, Job] = {}
        self.streams: dict[int, object] = {}   # mã việc "stream" → StreamSession
        self._next_sid = remote.SERVER_JOB_BASE

    def next_server_id(self) -> int:
        with self.lock:
            self._next_sid += 1
            return self._next_sid

    def send(self, kind: int, job: int, payload: bytes = b"") -> None:
        if not self.alive:
            return
        try:
            remote.send_frame(self.sock, self.lock, kind, job, payload)
        except OSError:
            self.alive = False

    def send_json(self, kind: int, job: int, obj) -> None:
        self.send(kind, job, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def finish(self, job: Job) -> None:
        self.jobs.pop(job.id, None)
        self.send(remote.DONE, job.id)


class Server:
    def __init__(self, data: Path, config: dict | None = None, host: str = "0.0.0.0", log=print, save=None):
        self.data = data
        self.cfg = config or load_config(data)
        # Lưu cấu hình khi app đổi cài đặt từ xa: cửa sổ server truyền hàm lưu của nó (%APPDATA%), chạy không giao
        # diện thì lưu cạnh thư mục dữ liệu.
        self._save_cfg = save or (lambda cfg: save_config(self.data, cfg))
        self.host = host
        self.log = log
        self.pools: dict[str, list[VoiceProcess]] = self._build_pools()
        self._speak_qs: dict[str, queue.Queue[Job]] = {k: queue.Queue() for k in self.pools}
        self._voice_gen = 0
        self.connections: list[Connection] = []
        self._translate_q: queue.Queue[Job] = queue.Queue()
        self._chat_q: queue.Queue[Job] = queue.Queue()
        self.active_lm_model = ""
        self._translator = None
        self._translator_lock = threading.Lock()
        self._listener: socket.socket | None = None
        self.translator_state = "Chưa nạp"
        self._tr_busy: tuple[str, float, int] | None = None   # (đang làm gì, lúc bắt đầu, dung lượng) khi LM Studio nạp/gỡ model
        self._ocr_q: queue.Queue[Job] = queue.Queue()
        self._ocr_engine = None
        self._ocr_lock = threading.Lock()
        self.ocr_state = "Chưa nạp"
        self.ocr_device = ""
        self.ocr_bench: dict[str, int] = {}
        self._ocr_times: list[float] = []
        self.voice_rates: dict[str, float] = {}   # giây tiếng tạo được mỗi giây (đo gần nhất) → app gom tiếng vừa đủ

    # ------------------------------------------------------------------ giọng đọc: mỗi loại giọng một nhóm máy chủ
    def _build_pools(self) -> dict[str, list[VoiceProcess]]:
        device = self.cfg.get("vieneu_device", "cpu")
        budget = self.cpu_threads()
        workers = max(1, min(MAX_WORKERS, int(self.cfg.get("vieneu_workers", 1) or 1)))
        if device != "cpu" or budget < PARALLEL_MIN_THREADS:
            workers = 1
        threads = budget // workers if device == "cpu" else 0
        return {"piper": [VoiceProcess("piper", self.data)],
                "vieneu": [VoiceProcess("vieneu", self.data, device, threads) for _ in range(workers)]}

    def cpu_threads(self) -> int:
        want = int(self.cfg.get("cpu_threads") or DEFAULT_CONFIG["cpu_threads"])
        return max(2, min(want, 16, os.cpu_count() or 8))

    @staticmethod
    def big_cpu() -> bool:
        """Máy nhiều nhân (≥ 24 luồng) mới có lựa chọn 16 nhân / 2 giọng đọc cùng lúc (như cửa sổ server)."""
        return (os.cpu_count() or 8) >= 24

    def voice_config(self) -> dict:
        cpu = self.cfg.get("vieneu_device", "cpu") == "cpu"
        return {"device": self.cfg.get("vieneu_device", "cpu"), "cpu_threads": self.cpu_threads(),
                "workers": len(self.pools.get("vieneu") or [1]), "adjustable": cpu and self.big_cpu()}

    def set_voice_config(self, cpu_threads=None, workers=None) -> dict:
        """App đổi số nhân CPU / số giọng VieNeu chạy cùng lúc (giống các ô trong cửa sổ server)."""
        if not self.voice_config()["adjustable"]:
            raise ValueError("máy ngoài không có lựa chọn này (VieNeu chạy bằng card, hoặc CPU ít nhân)")
        threads = int(cpu_threads if cpu_threads is not None else self.cfg.get("cpu_threads") or 8)
        workers = int(workers if workers is not None else self.cfg.get("vieneu_workers", 1) or 1)
        if threads not in (8, 16) or workers not in (1, 2):
            raise ValueError("giá trị không hợp lệ")
        if cpu_threads is None and workers == 2:
            threads = 16          # 2 giọng cùng lúc cần 16 nhân (mỗi giọng 8 nhân)
        if threads < PARALLEL_MIN_THREADS:
            workers = 1
        if threads != int(self.cfg.get("cpu_threads") or 8) or workers != int(self.cfg.get("vieneu_workers", 1) or 1):
            self.log(f"App đổi giọng đọc: CPU {threads} nhân, {workers} giọng VieNeu cùng lúc")
            self.cfg.update(cpu_threads=threads, vieneu_workers=workers)
            self._save_cfg(self.cfg)
            self.reconfigure_voices()
        return self.voice_config()

    def parallel_allowed(self) -> bool:
        return self.cfg.get("vieneu_device", "cpu") == "cpu" and self.cpu_threads() >= PARALLEL_MIN_THREADS

    @property
    def voices(self) -> dict[str, VoiceProcess]:
        return {k: v[0] for k, v in self.pools.items()}

    def _start_voice_workers(self):
        self._voice_gen += 1
        for kind, procs in self.pools.items():
            for vp in procs:
                threading.Thread(target=self._voice_worker, args=(kind, vp, self._voice_gen), daemon=True).start()

    def reconfigure_voices(self, **changes):
        """Đổi CPU/card hoặc số luồng đọc song song: dựng nhóm máy chủ giọng mới, tắt nhóm cũ."""
        self.cfg.update(changes)
        old = self.pools
        new = self._build_pools()
        new["piper"] = old.get("piper") or new["piper"]   # Piper không đổi theo các cài đặt này: giữ nguyên, khỏi khởi động lại
        self.pools = new
        self._start_voice_workers()
        for kind, procs in old.items():
            for vp in procs:
                if vp not in new.get(kind, []):
                    vp.close()
        self.warm_up(translator=False)

    def _voice_worker(self, kind: str, vp: VoiceProcess, gen: int):
        q = self._speak_qs[kind]
        while True:
            job = q.get()
            if gen != self._voice_gen:   # nhóm máy chủ cũ (vừa đổi cấu hình): trả việc cho nhóm mới
                q.put(job)
                return
            self._speak(job, vp)

    # ------------------------------------------------------------------ bộ dịch
    def translator_info(self) -> dict:
        if self.cfg["translator"] == "builtin":
            m = gemma_model(self.data)
            return {"kind": "builtin", "name": "Gemma 3 4B (tích hợp)", "model": m.stem if m else "",
                    "installed": m is not None, "state": self.translator_state}
        model = self.cfg.get("lm_model") or self.active_lm_model
        state, busy = self.translator_state, self._tr_busy
        if busy:
            text, t0, size = busy
            state = f"{text}{f' ({size / 1e9:.1f} GB)' if size else ''}… {int(time.monotonic() - t0)} giây"
        return {"kind": "lmstudio", "name": f"LM Studio · {model or 'chưa chọn model'}",
                "model": self.cfg.get("lm_model", ""), "url": self.cfg.get("lm_url", ""), "installed": True,
                "state": state, "busy": busy is not None}

    def translator(self):
        """Tạo bộ dịch theo cấu hình; Gemma tích hợp thì bật llama-server (lần đầu mất vài giây nạp model)."""
        with self._translator_lock:
            if self._translator is None:
                if self.cfg["translator"] == "builtin":
                    if gemma_model(self.data) is None:
                        raise RuntimeError("Chưa cài model dịch Gemma 3 4B")
                    self.translator_state = "Đang nạp model…"
                    start_llama(self.data, LLAMA_CTX)
                    self._translator = OpenAICompatibleTranslator(LLAMA.base + "/v1", None, "local",
                                                                  disable_reasoning=True)
                else:
                    url, model = self.cfg["lm_url"], self.cfg.get("lm_model", "")
                    if not model:
                        # "Tự chọn": chỉ dùng model LM Studio ĐANG chạy, không tự nạp model nào. Người dùng chọn
                        # model trong danh sách thì mới nạp.
                        try:
                            models = lan_lm.fetch_models(url)
                        except Exception as e:   # noqa: BLE001
                            raise RuntimeError(lan_lm.explain(e, url)) from None
                        model = next((m.id for m in models if m.loaded), "")
                        if not model:
                            raise NoModel("Chưa chọn model: chọn một model trong mục Bộ dịch")
                        name = model
                    else:
                        # Chỉ để một model chạy: gỡ model cũ rồi nạp model đã chọn (hai model cùng lúc tràn bộ nhớ card).
                        def step(text, size):
                            self._tr_busy = (text, time.monotonic(), size)
                            self.log(f"LM Studio: {text}")
                        try:
                            name = lan_lm.switch_model(url, model, LLAMA_CTX, step)
                        finally:
                            self._tr_busy = None
                    self.active_lm_model = model
                    self._translator = OpenAICompatibleTranslator(url, None, name, disable_reasoning=True)
                self.translator_state = "Sẵn sàng"
            return self._translator

    def reset_translator(self):
        """Đổi bộ dịch: tắt Gemma tích hợp để trả bộ nhớ card (không để hai bản Gemma cùng chiếm card)."""
        with self._translator_lock:
            self._translator = None
            self.translator_state = "Chưa nạp"
            LLAMA.stop()

    def warm_up(self, translator: bool = True, voices: bool = True):
        """Nạp sẵn model dịch và giọng đọc khi server bật, để câu đầu tiên không phải chờ."""
        def run():
            if translator:
                try:
                    t0 = time.perf_counter()
                    self.translator().translate(SAMPLE_LINES["en"], "en")
                    self.log(f"Bộ dịch sẵn sàng ({int((time.perf_counter() - t0) * 1000)} ms)")
                except NoModel as e:
                    self.translator_state = str(e)
                except Exception as e:   # noqa: BLE001
                    self.translator_state = f"Lỗi: {e}"
                    self.log(f"Bộ dịch lỗi: {e}")
            if not voices:
                return
            for k, procs in list(self.pools.items()):
                for i, v in enumerate(procs, 1):
                    if not v.available:
                        continue
                    try:
                        t0 = time.perf_counter()
                        v.warm_up()
                        tag = f" (luồng {i})" if len(procs) > 1 else ""
                        self.log(f"Giọng {ENGINE_NAMES[k]}{tag} sẵn sàng ({int((time.perf_counter() - t0) * 1000)} ms)")
                    except Exception as e:   # noqa: BLE001
                        if v in self.pools.get(k, []):   # bộ giọng cũ vừa bị thay (đổi cài đặt liên tục): không phải lỗi
                            self.log(f"Giọng {ENGINE_NAMES[k]} lỗi: {e}")
        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------------ quét chữ (OCR)
    @staticmethod
    def ocr_supported() -> bool:
        try:
            import onnxruntime  # noqa: F401
            import rapidocr  # noqa: F401
            return True
        except Exception:   # noqa: BLE001
            return False

    @staticmethod
    def _dml_available() -> bool:
        try:
            import onnxruntime as ort
            return "DmlExecutionProvider" in ort.get_available_providers()
        except Exception:   # noqa: BLE001
            return False

    def ocr_info(self) -> dict:
        ms = sorted(self._ocr_times)[len(self._ocr_times) // 2] if self._ocr_times else None
        vi = False
        if self._ocr_engine is not None:
            vi = self._ocr_engine.vietnamese.available()
        return {"available": self.ocr_supported(), "device": self.ocr_device, "state": self.ocr_state,
                "ms": None if ms is None else int(ms), "bench": self.ocr_bench, "vi": vi,
                "want": self.cfg.get("ocr_device", "auto"), "gpu_ok": self._dml_available()}

    @staticmethod
    def _bench_image():
        """Dải phụ đề mẫu (chữ trắng trên nền tối, cỡ phụ đề game 1080p) để đo tốc độ quét."""
        import cv2
        import numpy as np
        img = np.full((150, 1500, 3), 28, np.uint8)
        cv2.putText(img, "Price: We move at dawn. Keep your heads down.", (60, 95), cv2.FONT_HERSHEY_SIMPLEX,
                    1.6, (240, 240, 240), 3, cv2.LINE_AA)
        return img

    @staticmethod
    def _time_engine(engine, img, runs: int = 5) -> float:
        engine.recognize_rgb(img, "en")   # lần đầu: nạp model, card dựng sẵn bộ nhớ
        t0 = time.perf_counter()
        for _ in range(runs):
            engine.recognize_rgb(img, "en")
        return (time.perf_counter() - t0) / runs * 1000

    def ocr_engine(self):
        """Bộ quét chữ, nạp ở lần quét đầu tiên. "auto": đo card và CPU trên dải phụ đề mẫu rồi chọn."""
        with self._ocr_lock:
            if self._ocr_engine is not None:
                return self._ocr_engine
            if not self.ocr_supported():
                raise RuntimeError("Bản server này chưa có bộ quét chữ")
            from talivesub.ocr import OCREngine
            self.ocr_state = "Đang nạp…"
            model_dir = self.data / "models" / "ocr"
            want = self.cfg.get("ocr_device", "auto")
            img = self._bench_image()
            bench: dict[str, int] = {}
            gpu = cpu = None
            if want in ("auto", "gpu") and self._dml_available():
                try:
                    gpu = OCREngine(model_dir, use_dml=True, threads=2)
                    bench["gpu"] = int(self._time_engine(gpu, img))
                except Exception as e:   # noqa: BLE001
                    gpu = None
                    self.log(f"Quét chữ bằng card đồ hoạ lỗi, dùng CPU: {e}")
            if want == "cpu" or gpu is None or want == "auto":
                cpu = OCREngine(model_dir, threads=OCR_CPU_THREADS)
                bench["cpu"] = int(self._time_engine(cpu, img))
            if gpu is not None and (want == "gpu" or cpu is None or bench["gpu"] <= bench["cpu"] * OCR_GPU_SLOWER_OK):
                self._ocr_engine, self.ocr_device = gpu, "gpu"
            else:
                self._ocr_engine, self.ocr_device = cpu, "cpu"
            self.ocr_bench = bench
            self.ocr_state = "Sẵn sàng"
            name = "card đồ hoạ" if self.ocr_device == "gpu" else f"CPU ({OCR_CPU_THREADS} luồng)"
            detail = ", ".join(f"{'card' if k == 'gpu' else 'CPU'} {v} ms" for k, v in bench.items())
            self.log(f"Quét chữ sẵn sàng trên {name} (đo dải phụ đề mẫu: {detail})")
            return self._ocr_engine

    def note_ocr_ms(self, ms: float):
        self._ocr_times = (self._ocr_times + [ms])[-50:]

    def set_ocr_device(self, device: str) -> dict:
        """App chọn quét chữ bằng card đồ hoạ hay CPU (từ máy chơi game, vì máy chạy server không có màn hình)."""
        if device not in OCR_DEVICES:
            raise ValueError(f"không có lựa chọn {device}")
        if device != self.cfg.get("ocr_device", "auto"):
            self.cfg["ocr_device"] = device
            self._save_cfg(self.cfg)
            self.reset_ocr()
            self.log(f"App chọn quét chữ bằng {'card đồ hoạ' if device == 'gpu' else 'CPU' if device == 'cpu' else 'tự chọn'}")

            def warm():
                try:
                    self.ocr_engine()
                except Exception as e:   # noqa: BLE001
                    self.ocr_state = f"Lỗi: {e}"
            threading.Thread(target=warm, daemon=True).start()
        return self.ocr_info()

    def reset_ocr(self):
        with self._ocr_lock:
            self._ocr_engine = None
            self.ocr_device, self.ocr_bench, self.ocr_state = "", {}, "Chưa nạp"
            self._ocr_times.clear()

    def _ocr_loop(self):
        while True:
            job = self._ocr_q.get()
            conn = job.conn
            if job.cancelled or not conn.alive:
                conn.finish(job)
                continue
            try:
                if job.spec.get("kind") == "frame":
                    sess = conn.streams.get(job.spec.get("stream"))
                    if sess is None:
                        raise RuntimeError("luồng đã đóng")
                    conn.send_json(remote.TEXT_FINAL, job.id, sess.frame(job))
                else:
                    conn.send_json(remote.TEXT_FINAL, job.id, self._ocr(job.spec))
            except Exception as e:   # noqa: BLE001
                if self.ocr_state == "Đang nạp…":
                    self.ocr_state = f"Lỗi: {e}"
                conn.send(remote.ERROR, job.id, f"Lỗi quét chữ: {e}".encode("utf-8"))
                self.log(f"Lỗi quét chữ: {e}")
            conn.finish(job)

    def _ocr(self, s: dict) -> dict:
        import cv2
        import numpy as np
        engine = self.ocr_engine()
        op = s.get("op", "rec")
        if op == "warm":
            return {"result": "", "device": self.ocr_device, "vi": engine.vietnamese.available()}
        img = cv2.imdecode(np.frombuffer(base64.b64decode(s["png"]), np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None:
            raise ValueError("ảnh hỏng")
        t0 = time.perf_counter()
        out: dict = {"result": ""}
        if op == "det":
            boxes = engine.detect_boxes(np.ascontiguousarray(img))
            out["boxes"] = [] if boxes is None else np.asarray(boxes).tolist()
        elif op == "vi":
            out["result"] = engine.vietnamese.recognize(img, bool(s.get("centered")))
            out["words"] = engine.vietnamese.last_text_words
        else:
            out["result"] = engine.recognize_rgb(np.ascontiguousarray(img), s.get("lang", "en"), bool(s.get("centered")))
        ms = (time.perf_counter() - t0) * 1000
        out["ms"] = int(ms)
        if op == "rec":
            self.note_ocr_ms(ms)
        return out

    def status(self) -> dict:
        return {"connections": [(c.app, c.addr[0]) for c in list(self.connections)],
                "translator": self.translator_info(),
                "ocr": self.ocr_info(),
                "waiting": self._translate_q.qsize() + self._chat_q.qsize()
                + sum(q.qsize() for q in self._speak_qs.values())}

    # ------------------------------------------------------------------ mạng
    def welcome(self) -> dict:
        return {
            "server": NAME, "version": VERSION, "protocol": remote.PROTOCOL, "host": socket.gethostname(),
            "features": FEATURES,
            "translator": self.translator_info(),
            "ocr": self.ocr_info(),
            "voice_cfg": self.voice_config(),
            "engines": {k: {"name": ENGINE_NAMES[k], "available": v.available,
                            "device": v.device if k == "vieneu" else "cpu", "workers": len(self.pools[k]),
                            "rate": round(self.voice_rates[k], 3) if k in self.voice_rates else None,
                            "voices": [{"id": x.id, "name": x.name, "detail": x.detail, "male": x.male}
                                       for x in (v.voices if v.available else [])]}
                        for k, v in self.voices.items()},
        }

    def bind(self):
        """Mở cổng. Cổng đang bận (một server khác đang chạy) → OSError cho nơi gọi báo lỗi."""
        if self._listener is None:
            ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                ls.bind((self.host, int(self.cfg.get("port", remote.PORT))))
            except OSError:
                ls.close()
                raise
            ls.listen(8)
            self._listener = ls

    def serve_forever(self):
        self.bind()
        ls = self._listener
        threading.Thread(target=self._translate_loop, daemon=True).start()
        threading.Thread(target=self._ocr_loop, daemon=True).start()
        for _ in range(CHAT_WORKERS):
            threading.Thread(target=self._chat_loop, daemon=True).start()
        self._start_voice_workers()
        self.log(f"{NAME} {VERSION} đang chờ kết nối ở cổng {self.cfg.get('port', remote.PORT)}")
        while True:
            try:
                sock, addr = ls.accept()
            except OSError:
                return
            if not _is_private(addr[0]):
                sock.close()   # chỉ phục vụ máy trong mạng nhà
                continue
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            threading.Thread(target=self._handle, args=(Connection(self, sock, addr),), daemon=True).start()

    def stop(self):
        if self._listener:
            self._listener.close()
        for c in list(self.connections):
            c.alive = False
            try:
                c.sock.close()
            except OSError:
                pass
        self._voice_gen += 1   # các luồng đọc của server này dừng nhận việc
        for procs in self.pools.values():
            for vp in procs:
                vp.close()
        LLAMA.stop()

    def _handle(self, conn: Connection):
        try:
            kind, _, payload = remote.recv_frame(conn.sock)
            if kind != remote.HELLO:
                return
            hello = json.loads(payload)
            conn.app = hello.get("app", "")
            conn.send_json(remote.WELCOME, 0, self.welcome())
            if conn.app == "probe":
                return
            self.connections.append(conn)
            self.log(f"{conn.app or 'App'} {hello.get('version', '')} kết nối từ {conn.addr[0]}")
            while True:
                kind, jid, payload = remote.recv_frame(conn.sock)
                if kind == remote.PING:
                    conn.send(remote.PONG, jid)
                elif kind == remote.CANCEL:
                    job = conn.jobs.get(jid)
                    if job:
                        job.cancelled = True
                    sess = conn.streams.pop(jid, None)
                    if sess is not None:   # app dừng luồng thẳng: thôi mọi câu đang chờ của luồng đó
                        sess.close()
                        conn.finish(job) if job else None
                elif kind == remote.JOB:
                    job = Job(conn, jid, json.loads(payload))
                    conn.jobs[jid] = job
                    k = job.spec.get("kind")
                    if k == "stream":
                        from .stream import StreamSession
                        conn.streams[jid] = StreamSession(self, conn, job)
                        self.log(f"{conn.app or 'App'}: mở luồng thẳng ({job.spec.get('action', 'translate')})")
                    elif k == "frame" and "text" in job.spec:
                        self._text_frame(job)   # chữ app đã quét: không cần hàng quét chữ
                    elif k == "frame":
                        self._ocr_q.put(job)
                    elif k == "config":
                        self._config(job)
                    elif job.spec.get("kind") == "ocr":
                        self._ocr_q.put(job)
                    elif job.spec.get("kind") == "chat":
                        self._chat_q.put(job)
                    elif job.spec.get("kind") == "speak":
                        job.speech = job.spec.get("text", "")
                        self._queue_speech(job)
                    else:
                        self._translate_q.put(job)
        except (OSError, ConnectionError, ValueError, struct.error):
            pass
        finally:
            conn.alive = False
            for job in list(conn.jobs.values()):
                job.cancelled = True
            for sess in list(conn.streams.values()):
                sess.close()
            conn.streams.clear()
            if conn in self.connections:
                self.connections.remove(conn)
                self.log(f"{conn.app or 'App'} ở {conn.addr[0]} đã ngắt kết nối")
            try:
                conn.sock.close()
            except OSError:
                pass

    def _text_frame(self, job: Job):
        conn = job.conn
        sess = conn.streams.get(job.spec.get("stream"))
        try:
            if sess is None:
                raise RuntimeError("luồng đã đóng")
            conn.send_json(remote.TEXT_FINAL, job.id, sess.frame(job))
        except Exception as e:   # noqa: BLE001
            conn.send(remote.ERROR, job.id, f"Lỗi luồng thẳng: {e}".encode("utf-8"))
        conn.finish(job)

    def _config(self, job: Job):
        conn = job.conn
        try:
            out = {}
            if "ocr_device" in job.spec:
                out["ocr"] = self.set_ocr_device(str(job.spec["ocr_device"]))
            if "cpu_threads" in job.spec or "vieneu_workers" in job.spec:
                out["voice"] = self.set_voice_config(job.spec.get("cpu_threads"), job.spec.get("vieneu_workers"))
            conn.send_json(remote.TEXT_FINAL, job.id, {"result": "", **out})
        except Exception as e:   # noqa: BLE001
            conn.send(remote.ERROR, job.id, f"Lỗi đổi cài đặt: {e}".encode("utf-8"))
        conn.finish(job)

    # ------------------------------------------------------------------ dịch
    def _translate_loop(self):
        while True:
            job = self._translate_q.get()
            try:
                self._translate_one(job)
            finally:
                if job.on_translated is not None:
                    try:
                        job.on_translated(job)
                    except Exception as e:   # noqa: BLE001
                        self.log(f"Lỗi luồng thẳng: {e}")

    def _translate_one(self, job: Job):
        if job.cancelled or not job.conn.alive:
            job.conn.finish(job)
            return
        try:
            self._translate(job)
        except Cancelled:
            job.conn.finish(job)   # app đã huỷ câu này (ngắt câu cũ / bấm Dừng)
        except Exception as e:   # noqa: BLE001
            job.conn.send(remote.ERROR, job.id, f"Lỗi dịch: {e}".encode("utf-8"))
            job.conn.finish(job)
            self.log(f"Lỗi dịch: {e}")
            if self.cfg["translator"] == "builtin" and not LLAMA.healthy():
                self.reset_translator()   # Gemma tích hợp bị tắt / treo: lần sau bật lại

    def _translate(self, job: Job):
        s, conn = job.spec, job.conn
        name_map = [tuple(x) for x in s.get("name_map") or []]
        lang = s.get("lang", "en")
        context = [tuple(x) for x in s.get("context") or []]
        translator = self.translator()
        translator.safe = bool(s.get("safe"))

        def partial(p: str):
            if job.cancelled or not conn.alive:
                raise Cancelled()
            if not p.lstrip().startswith("<"):
                conn.send(remote.TEXT_PARTIAL, job.id, dialogue.unmask(p, name_map).encode("utf-8"))

        t0 = time.perf_counter()
        raw = translator.translate(s.get("text", ""), lang, context, on_partial=partial)
        result = dialogue.unmask(raw, name_map)
        if any(tok not in raw for tok, _ in name_map):
            # Hiếm khi model bỏ mất mã tên → dịch lại một lần với câu gốc + danh sách tên (như app).
            try:
                result = translator.translate(s.get("body") or result, lang, context, names=[n for _, n in name_map])
            except Exception:   # noqa: BLE001
                pass
        ms = int((time.perf_counter() - t0) * 1000)
        body = s.get("body") or s.get("text", "")
        if is_skip(result) or looks_hallucinated(body, result):
            job.skipped = True
            conn.send_json(remote.SKIP, job.id, {"reason": "not_subtitle", "ms": ms})
            conn.finish(job)
            return
        job.result = result
        conn.send_json(remote.TEXT_FINAL, job.id, {"result": result, "ms": ms})
        self.log(f"Dịch {ms} ms: {result[:60]}")
        if s.get("kind") != "pipeline" or not s.get("speak"):
            conn.finish(job)
            return
        lines = [dialogue.DialogueLine(sp, tx) for sp, tx in s.get("lines") or []]
        job.speech = dialogue.compose(lines, result) if (s.get("read_names") and lines) else result
        self._queue_speech(job)

    # ------------------------------------------------------------------ chat (app gửi sẵn lời dặn)
    def _chat_loop(self):
        while True:
            job = self._chat_q.get()
            if job.cancelled or not job.conn.alive:
                job.conn.finish(job)
                continue
            try:
                t0 = time.perf_counter()
                result = self._chat(job)
                ms = int((time.perf_counter() - t0) * 1000)
                job.conn.send_json(remote.TEXT_FINAL, job.id, {"result": result, "ms": ms})
                self.log(f"{job.conn.app or 'App'}: dịch lô {ms} ms")
            except Cancelled:
                pass
            except Exception as e:   # noqa: BLE001
                job.conn.send(remote.ERROR, job.id, f"Lỗi dịch: {e}".encode("utf-8"))
                self.log(f"Lỗi dịch (lô): {e}")
                if self.cfg["translator"] == "builtin" and not LLAMA.healthy():
                    self.reset_translator()
            job.conn.finish(job)

    def _chat(self, job: Job) -> str:
        """Gửi nguyên lời dặn của app tới model dịch đang dùng (Gemma tích hợp / LM Studio), trả chữ model viết."""
        s = job.spec
        t = self.translator()
        max_tokens = max(16, min(CHAT_MAX_TOKENS, int(s.get("max_tokens") or 1024)))
        max_seconds = max(5.0, min(CHAT_MAX_SECONDS, float(s.get("max_seconds") or 90)))
        body = {"model": t.model, "stream": True, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": s.get("system", "")},
                             {"role": "user", "content": s.get("user", "")}]}
        if t.disable_reasoning:
            body.update({"reasoning_effort": "none", "temperature": 0.3, "repeat_penalty": 1.15,
                         "frequency_penalty": 0.3})
        acc, started = "", time.monotonic()
        with _open_stream(t.base_url + "/chat/completions", {"Content-Type": "application/json"}, body,
                          timeout=60) as resp:
            for obj in _sse_events(resp):
                if job.cancelled or not job.conn.alive:
                    raise Cancelled()
                if time.monotonic() - started > max_seconds:
                    break
                if "error" in obj:
                    err = obj["error"]
                    raise TranslatorError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
                ch = obj.get("choices") or []
                piece = (ch[0].get("delta") or {}).get("content") if ch else None
                if piece:
                    acc += piece
                    if len(acc) > 200:
                        trimmed, looping = trim_repetition(clean(acc))
                        if looping:   # model bắt đầu lặp: dừng, trả phần trước đoạn lặp
                            return trimmed
        if not acc.strip():
            raise TranslatorError("Model không trả về nội dung")
        return acc

    # ------------------------------------------------------------------ đọc
    def _queue_speech(self, job: Job):
        f = job.spec.get("filter")
        text = job.speech
        if f is not None:
            text = self._word_filter(f.get("custom", "")).for_speech(text)
        if not text or not is_meaningful(text):
            job.conn.finish(job)
            return
        job.speech = text
        q = self._speak_qs.get(job.spec.get("engine") or "vieneu")
        if q is None:
            job.conn.send(remote.ERROR, job.id, "Máy ngoài không có loại giọng này".encode("utf-8"))
            job.conn.finish(job)
            return
        q.put(job)

    def _word_filter(self, custom: str) -> WordFilter:
        """Bộ lọc từ vi phạm, dựng lại chỉ khi danh sách từ tự thêm của app thay đổi."""
        if getattr(self, "_wf_key", None) != custom:
            self._wf, self._wf_key = WordFilter(custom), custom
        return self._wf

    def _speak(self, job: Job, engine: VoiceProcess):
            conn = job.conn
            if job.cancelled or not conn.alive:
                conn.finish(job)
                return
            try:
                if not engine.available:
                    raise RuntimeError("Máy ngoài chưa cài giọng đọc này")
                t0 = time.perf_counter()
                first = [0.0]
                sent = [0]

                rate_sr = [0]

                def on_start(sr):
                    rate_sr[0] = sr
                    conn.send(remote.AUDIO_START, job.id, struct.pack("<I", sr))

                def on_chunk(pcm):
                    if not first[0]:
                        first[0] = time.perf_counter() - t0
                    sent[0] += len(pcm)
                    conn.send(remote.AUDIO_CHUNK, job.id, pcm)

                engine.synth(job.speech, job.spec.get("voice"), float(job.spec.get("speed") or 1.0),
                             on_start, on_chunk, lambda: job.cancelled or not conn.alive)
                total = time.perf_counter() - t0
                gen = total - first[0]
                audio_s = sent[0] / 2 / rate_sr[0] if rate_sr[0] else 0
                if not job.cancelled and gen > 0.3 and audio_s > 1.0:
                    # tốc độ tạo tiếng (giây tiếng / giây) sau đoạn đầu: app dựa vào đây để gom tiếng vừa đủ
                    r = audio_s / max(total, 1e-3)
                    old = self.voice_rates.get(engine.kind)
                    self.voice_rates[engine.kind] = r if old is None else 0.6 * old + 0.4 * r
                conn.send_json(remote.AUDIO_END, job.id, {"first_ms": int(first[0] * 1000),
                                                         "total_ms": int(total * 1000), "bytes": sent[0]})
                self.log(f"Đọc: tiếng đầu {int(first[0] * 1000)} ms, xong {int(total * 1000)} ms")
            except Exception as e:   # noqa: BLE001
                conn.send(remote.ERROR, job.id, f"Lỗi giọng đọc: {e}".encode("utf-8"))
                self.log(f"Lỗi giọng đọc: {e}\n{traceback.format_exc(limit=2)}")
            conn.finish(job)


def _is_private(ip: str) -> bool:
    import ipaddress
    try:
        a = ipaddress.ip_address(ip)
        return a.is_private or a.is_loopback
    except ValueError:
        return False
