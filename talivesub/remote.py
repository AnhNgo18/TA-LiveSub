"""Kết nối tới TA-LiveSub Server ("Máy ngoài"): máy khác trong mạng nhà chạy cả model dịch lẫn giọng đọc.

Một kết nối TCP luôn mở, chia thành các khung: [loại u8][mã việc u32][độ dài u32][dữ liệu].
App gửi chữ gốc → server dịch rồi đọc ngay trên máy đó → trả về chữ dịch dần, chữ dịch hoàn chỉnh,
rồi âm thanh từng đoạn (PCM int16 mono, cùng định dạng máy chủ giọng đọc của app).

Luồng thẳng (server 1.3, việc "stream"): app chỉ gửi khung hình (ảnh vùng phụ đề, hoặc chữ đã quét trên máy này);
server tự quét chữ → chờ chữ đứng yên → dịch → đọc, rồi báo SENTENCE (câu mới, mang mã việc do server cấp, từ
SERVER_JOB_BASE trở lên) và gửi chữ dịch + âm thanh của câu đó theo mã ấy. App cũ không gửi "stream" nên không nhận
các khung mới này.
Chỉ dùng thư viện chuẩn: server import file này để nói cùng một giao thức.
"""
import json
import socket
import struct
import threading
import time

PORT = 8765
PROTOCOL = 1
MAX_FRAME = 64_000_000

HEADER = struct.Struct("<BII")

# app → server
HELLO, JOB, CANCEL, PING = 1, 2, 3, 4
# server → app
WELCOME, PONG, TEXT_PARTIAL, TEXT_FINAL, SKIP, AUDIO_START, AUDIO_CHUNK, AUDIO_END, ERROR, DONE = range(20, 30)
SENTENCE = 30          # luồng thẳng: server vừa có một câu mới (JSON, gửi theo mã việc "stream")
SERVER_JOB_BASE = 0x80000000   # mã việc do server cấp cho từng câu của luồng thẳng (app tự đánh số từ 1)


class RemoteError(Exception):
    pass


def send_frame(sock: socket.socket, lock: threading.Lock, kind: int, job: int, payload: bytes = b"") -> None:
    with lock:
        sock.sendall(HEADER.pack(kind, job, len(payload)) + payload)


def send_json(sock, lock, kind: int, job: int, obj) -> None:
    send_frame(sock, lock, kind, job, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(min(n - len(buf), 1 << 20))
        if not part:
            raise ConnectionError("mất kết nối")
        buf += part
    return bytes(buf)


def recv_frame(sock: socket.socket) -> tuple[int, int, bytes]:
    kind, job, n = HEADER.unpack(recv_exact(sock, HEADER.size))
    if n > MAX_FRAME:
        raise ConnectionError("khung dữ liệu lỗi")
    return kind, job, recv_exact(sock, n) if n else b""


class JobHandlers:
    """Các hàm gọi lại cho một việc; chạy trên luồng đọc của kết nối (giao diện tự chuyển về luồng chính)."""
    def partial(self, text: str): ...
    def final(self, result: str, info: dict): ...
    def skip(self, reason: str): ...
    def audio_start(self, sample_rate: int): ...
    def audio(self, pcm: bytes): ...
    def audio_end(self, info: dict): ...
    def error(self, message: str): ...
    def done(self): ...
    def sentence(self, info: dict): ...   # luồng thẳng: câu mới (đăng ký hàm gọi lại cho info["sid"] bằng register)


class RemoteClient:
    def __init__(self, host: str, port: int = PORT, app: str = "TA-LiveSub", version: str = ""):
        self.host, self.port = host, port
        self.app, self.version = app, version
        self.welcome: dict = {}
        self.on_disconnect = None          # hàm(lý do) khi mất kết nối
        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._jobs: dict[int, JobHandlers] = {}
        self._jobs_lock = threading.Lock()
        self._next = 1
        self._pong = threading.Event()
        self._closed = False

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def connect(self, timeout: float = 4) -> dict:
        try:
            s = socket.create_connection((self.host, self.port), timeout=timeout)
        except OSError as e:
            raise RemoteError(f"Không kết nối được {self.host}:{self.port} ({e.strerror or e})") from None
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        try:
            send_json(s, self._send_lock, HELLO, 0, {"app": self.app, "version": self.version, "protocol": PROTOCOL})
            kind, _, payload = recv_frame(s)
        except (OSError, ConnectionError) as e:
            s.close()
            raise RemoteError(f"Máy {self.host} không trả lời đúng ({e})") from None
        if kind != WELCOME:
            s.close()
            raise RemoteError(f"Máy {self.host} không phải TA-LiveSub Server")
        self.welcome = json.loads(payload)
        s.settimeout(None)
        self._sock, self._closed = s, False
        threading.Thread(target=self._reader, args=(s,), daemon=True).start()
        return self.welcome

    def submit(self, job: dict, handlers: JobHandlers) -> int:
        if not self._sock:
            raise RemoteError("Chưa kết nối máy ngoài")
        with self._jobs_lock:
            jid = self._next
            self._next += 1
            self._jobs[jid] = handlers
        try:
            send_json(self._sock, self._send_lock, JOB, jid, job)
        except OSError as e:
            with self._jobs_lock:
                self._jobs.pop(jid, None)
            raise RemoteError(f"Mất kết nối máy ngoài ({e})") from None
        return jid

    def register(self, jid: int, handlers: JobHandlers) -> None:
        """Nhận tin của một việc do server cấp mã (câu của luồng thẳng). Gọi từ hàm sentence() để không lỡ tin nào."""
        with self._jobs_lock:
            self._jobs[jid] = handlers

    def cancel(self, jid: int) -> None:
        if self._sock:
            try:
                send_frame(self._sock, self._send_lock, CANCEL, jid)
            except OSError:
                pass

    def ping(self, timeout: float = 2) -> float | None:
        """Thời gian đi-về (ms) hoặc None nếu không trả lời."""
        if not self._sock:
            return None
        self._pong.clear()
        t0 = time.perf_counter()
        try:
            send_frame(self._sock, self._send_lock, PING, 0)
        except OSError:
            return None
        return (time.perf_counter() - t0) * 1000 if self._pong.wait(timeout) else None

    def close(self) -> None:
        self._closed = True
        s, self._sock = self._sock, None
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()

    def _reader(self, s: socket.socket):
        reason = ""
        try:
            while True:
                kind, jid, payload = recv_frame(s)
                if kind == PONG:
                    self._pong.set()
                    continue
                with self._jobs_lock:
                    h = self._jobs.get(jid)
                if h is None:
                    continue
                try:
                    self._dispatch(h, kind, payload)
                except Exception:   # noqa: BLE001 — lỗi ở hàm gọi lại không được làm đứt kết nối
                    pass
                if kind == DONE:
                    with self._jobs_lock:
                        self._jobs.pop(jid, None)
        except (OSError, ConnectionError, struct.error, ValueError) as e:
            reason = str(e) or "mất kết nối"
        if self._sock is s:
            self._sock = None
        with self._jobs_lock:
            pending, self._jobs = list(self._jobs.values()), {}
        for h in pending:
            try:
                h.error("Mất kết nối máy ngoài")
                h.done()
            except Exception:   # noqa: BLE001
                pass
        if not self._closed and self.on_disconnect:
            self.on_disconnect(reason)

    @staticmethod
    def _dispatch(h: JobHandlers, kind: int, payload: bytes):
        if kind == TEXT_PARTIAL:
            h.partial(payload.decode("utf-8", "replace"))
        elif kind == TEXT_FINAL:
            info = json.loads(payload)
            h.final(info.get("result", ""), info)
        elif kind == SKIP:
            h.skip(json.loads(payload).get("reason", ""))
        elif kind == AUDIO_START:
            h.audio_start(struct.unpack("<I", payload[:4])[0])
        elif kind == AUDIO_CHUNK:
            h.audio(payload)
        elif kind == AUDIO_END:
            h.audio_end(json.loads(payload) if payload else {})
        elif kind == ERROR:
            h.error(payload.decode("utf-8", "replace"))
        elif kind == DONE:
            h.done()
        elif kind == SENTENCE:
            h.sentence(json.loads(payload))


def pipeline_job(text: str, lang: str, *, split_names: bool = True, names=(), context=(), safe: bool = False,
                 filter_custom: str | None = None, speak: bool = True, read_names: bool = False,
                 engine: str = "vieneu", voice: str | None = None, speed: float = 1.0) -> dict:
    """Việc "dịch rồi đọc", chuẩn bị giống hệt engine.py: tách tên người nói, thay tên đã biết bằng N1, N2…"""
    from . import dialogue
    lines = dialogue.lines(text, lang, split_names)
    body = dialogue.dialogue_text(lines)
    masked, name_map = dialogue.mask(body, list(names)[:30])
    return {"kind": "pipeline" if speak else "translate", "text": masked, "body": body, "name_map": name_map,
            "lines": [[l.speaker, l.text] for l in lines], "lang": lang, "context": [list(c) for c in context],
            "safe": safe, "filter": None if filter_custom is None else {"custom": filter_custom},
            "speak": speak, "read_names": read_names, "engine": engine, "voice": voice, "speed": speed}


def speak_job(text: str, *, filter_custom: str | None = None, engine: str = "vieneu", voice: str | None = None,
              speed: float = 1.0) -> dict:
    return {"kind": "speak", "text": text, "filter": None if filter_custom is None else {"custom": filter_custom},
            "engine": engine, "voice": voice, "speed": speed}


def stream_job(settings: dict) -> dict:
    """Mở luồng thẳng. settings: action ("translate" | "read" | "auto"), lang, stable, context_lines, split_names,
    read_names, names, safe, filter, speak, engine, voice, speed. Đổi giữa chừng: gửi kèm khung hình sau."""
    return {"kind": "stream", **settings}


def frame_job(stream: int, *, text: str | None = None, png: bytes | None = None, fmt: str = "rgb",
              centered: bool = False, speed: float | None = None, settings: dict | None = None) -> dict:
    """Một khung hình của luồng thẳng: chữ đã quét trên máy này (text) hoặc ảnh vùng phụ đề (png, fmt "rgb" đã
    thu nhỏ để quét chữ Anh/Nhật/Trung/Hàn, "bgr" đủ nét để quét chữ Việt)."""
    import base64
    job: dict = {"kind": "frame", "stream": stream, "centered": centered}
    if text is not None:
        job["text"] = text
    else:
        job["png"], job["fmt"] = base64.b64encode(png or b"").decode("ascii"), fmt
    if speed is not None:
        job["speed"] = speed
    if settings:
        job["settings"] = settings
    return job


def probe(host: str, port: int = PORT, timeout: float = 0.6) -> dict | None:
    """Hỏi nhanh một máy có phải TA-LiveSub Server không (dùng khi dò mạng)."""
    c = RemoteClient(host, port, app="probe")
    try:
        return c.connect(timeout)
    except RemoteError:
        return None
    finally:
        c.close()


def scan(port: int = PORT) -> list[tuple[str, dict]]:
    """Dò TA-LiveSub Server trong mạng nhà (cùng dải /24 với máy này), giống "Tìm máy" của LM Studio."""
    from concurrent.futures import ThreadPoolExecutor
    from .lan_lm import local_ipv4
    ips: list[str] = []
    for own in local_ipv4():
        prefix = own.rsplit(".", 1)[0]
        ips += [f"{prefix}.{i}" for i in range(1, 255)]
    ips = list(dict.fromkeys(["127.0.0.1", *ips]))
    with ThreadPoolExecutor(64) as pool:
        found = [(ip, w) for ip, w in zip(ips, pool.map(lambda ip: probe(ip, port), ips)) if w]
    return found
