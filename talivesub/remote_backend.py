"""Chế độ "Máy ngoài": giữ kết nối tới TA-LiveSub Server và phát âm thanh server gửi về.

- RemoteSession: một kết nối luôn mở; mất kết nối thì tự nối lại vài giây một lần; đo thời gian phản hồi.
- RemoteStream (server 1.3): luồng thẳng — app chỉ gửi khung hình, server quét → dịch → đọc rồi gửi chữ + tiếng về.
- RemoteSpeaker: thay Speaker khi dùng máy ngoài. Mỗi câu là một "suất phát" theo đúng thứ tự gửi đi. Server
  tạo giọng câu sau trong lúc câu trước đang phát → câu sau đã có sẵn tiếng khi tới lượt (hết khoảng lặng).
  Giọng Windows (chỉ có trên máy này) và lúc mất kết nối thì đọc bằng Speaker của máy này.
"""
import threading
import time
from collections import deque

from . import remote
from .models import VERSION
from .tts import MAX_CATCHUP_SPEED

DEFAULT_RATES = {"piper": 1.0, "vieneu": 0.75}   # server cũ không báo tốc độ: đoán thận trọng (gom nhiều hơn)
PREBUFFER_S = 0.6      # giây âm thanh tối thiểu gom sẵn trước khi phát một câu
MAX_PREBUFFER_S = 3.5  # gom nhiều nhất chừng này giây (câu rất dài trên máy chậm: chịu khựng nhẹ còn hơn chờ lâu)
CHARS_PER_S = 15.0     # giọng tiếng Việt đọc ~15–17 ký tự/giây ở tốc độ ×1 (đo VieNeu): để ước độ dài câu
RECONNECT_S = 3.0      # mất kết nối: thử nối lại mỗi chừng này giây
INFO_EVERY_S = 10.0    # hỏi lại thông tin server (bộ dịch đang dùng, giọng) mỗi chừng này giây
STALL_S = 50.0         # server im lặng quá chừng này giây giữa một câu → bỏ câu đó (giống chống treo của 2.5)


class RemoteSession:
    """Kết nối tới TA-LiveSub Server. on_state(state, info) được gọi từ luồng nền:
    state = "connecting" | "connected" | "disconnected"; info = welcome của server hoặc lý do lỗi."""

    def __init__(self, on_state=None):
        self.host = ""
        self.client: remote.RemoteClient | None = None
        self.welcome: dict = {}
        self.ping_ms: float | None = None
        self.error = ""
        self.on_state = on_state or (lambda state, info: None)
        self._want = False
        self._lock = threading.Lock()
        self._connecting = threading.Lock()   # luồng tự nối lại và nút Bắt đầu không mở hai kết nối cùng lúc
        self._wake = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    @property
    def connected(self) -> bool:
        c = self.client
        return bool(c and c.connected)

    def use(self, host: str | None):
        """Bật chế độ máy ngoài với địa chỉ host (None/"" = tắt, ngắt kết nối)."""
        host = (host or "").strip()
        with self._lock:
            changed = host != self.host
            self.host, self._want = host, bool(host)
            if changed or not host:
                self._drop()
        self._wake.set()

    def connect_now(self, timeout: float = 4) -> dict:
        """Nối ngay (chặn luồng gọi). Lỗi → RemoteError có lời giải thích."""
        with self._connecting:
            return self._connect(timeout)

    def _connect(self, timeout: float) -> dict:
        with self._lock:
            if self.connected:
                return self.welcome
            host = self.host
        if not host:
            raise remote.RemoteError("Chưa nhập địa chỉ máy ngoài")
        self.on_state("connecting", {})
        c = remote.RemoteClient(host, app="TA-LiveSub", version=VERSION)
        try:
            w = c.connect(timeout)
        except remote.RemoteError as e:
            self.error = str(e)
            self.on_state("disconnected", {"reason": self.error})
            raise
        c.on_disconnect = lambda reason, c=c: self._lost(c, reason)
        with self._lock:
            if self.host != host:   # người dùng vừa đổi địa chỉ trong lúc đang nối
                c.close()
                raise remote.RemoteError("Đã đổi địa chỉ máy ngoài")
            self._drop()
            self.client, self.welcome, self.error = c, w, ""
        self.ping_ms = c.ping()
        self.on_state("connected", w)
        return w

    def _drop(self):
        c, self.client = self.client, None
        if c:
            c.close()

    def _lost(self, c, reason):
        with self._lock:
            if self.client is not c:
                return
            self.client = None
        self.error = "Mất kết nối máy ngoài"
        self.on_state("disconnected", {"reason": self.error})
        self._wake.set()

    def _loop(self):
        last_info = 0.0
        while True:
            self._wake.wait(RECONNECT_S)
            self._wake.clear()
            if not self._want:
                continue
            if not self.connected:
                try:
                    self.connect_now(3)
                    last_info = time.monotonic()
                except remote.RemoteError:
                    pass
                continue
            c = self.client
            ms = c.ping(3) if c else None
            if ms is None and c is not None and self.connected:
                c.close()   # không trả lời ping → coi như mất, vòng sau nối lại
                self._lost(c, "không phản hồi")
                continue
            self.ping_ms = ms
            if time.monotonic() - last_info >= INFO_EVERY_S:
                last_info = time.monotonic()
                info = remote.probe(self.host, timeout=2)   # thông tin mới nhất (bộ dịch vừa đổi, đang nạp model…)
                if info:
                    self.welcome = info
            self.on_state("connected", self.welcome)

    def submit(self, job: dict, handlers: remote.JobHandlers) -> int:
        c = self.client
        if not c:
            raise remote.RemoteError("Chưa kết nối máy ngoài")
        return c.submit(job, handlers)

    def cancel(self, jid: int):
        c = self.client
        if c:
            c.cancel(jid)

    def close(self):
        self.use(None)


class _Slot:
    """Một câu chờ phát: âm thanh server gửi về dồn vào đây, luồng phát lấy ra theo thứ tự."""

    def __init__(self, engine: str = "", speed: float = 1.0, chars: int = 0):
        self.jid: int | None = None
        self.engine, self.speed = engine, speed
        self.chars = chars         # số ký tự câu sẽ đọc (để ước câu dài bao nhiêu giây); 0 = chưa biết
        self.extra_chars = 0       # tên người nói được đọc kèm
        self.sr = 0
        self.chunks: deque = deque()
        self.buffered = 0          # số mẫu đang chờ phát
        self.total = 0             # tổng số mẫu đã nhận
        self.first_t = self.last_t = 0.0
        self.first_n = 0
        self.ended = False         # server đã gửi hết (hoặc lỗi / bỏ qua / không có tiếng)
        self.cancelled = False
        self.last_io = time.monotonic()
        self.cv = threading.Condition()

    def push(self, pcm: bytes):
        n = len(pcm) // 2
        with self.cv:
            now = time.monotonic()
            if not self.first_t:
                self.first_t, self.first_n = now, n
            self.last_t = now
            self.chunks.append(pcm)
            self.buffered += n
            self.total += n
            self.last_io = now
            self.cv.notify_all()

    def rate(self) -> float | None:
        """Server tạo được bao nhiêu giây tiếng mỗi giây (≥ 1: nhanh hơn tốc độ đọc). None: chưa đủ số liệu."""
        span = self.last_t - self.first_t
        if not self.sr or span < 0.5 or self.total - self.first_n < self.sr * 0.5:
            return None
        return (self.total - self.first_n) / self.sr / span

    def end(self):
        with self.cv:
            self.ended = True
            self.cv.notify_all()


class _SlotHandlers(remote.JobHandlers):
    def __init__(self, slot: _Slot, text_handlers: remote.JobHandlers | None = None):
        self.slot, self.t = slot, text_handlers

    def partial(self, text):
        self.slot.last_io = time.monotonic()
        if self.t:
            self.t.partial(text)

    def final(self, result, info):
        self.slot.last_io = time.monotonic()
        self.slot.chars = len(result or "") + self.slot.extra_chars
        if self.t:
            self.t.final(result, info)

    def skip(self, reason):
        if self.t:
            self.t.skip(reason)

    def audio_start(self, sample_rate):
        self.slot.sr = sample_rate
        self.slot.last_io = time.monotonic()

    def audio(self, pcm):
        self.slot.push(pcm)

    def audio_end(self, info):
        self.slot.end()

    def error(self, message):
        if self.t:
            self.t.error(message)
        self.slot.end()

    def done(self):
        if self.t:
            self.t.done()
        self.slot.end()


class RemoteSpeaker:
    """Giống Speaker (speak / stop / is_speaking / policy / base_speed / volume) nhưng giọng tạo trên máy ngoài."""

    def __init__(self, session: RemoteSession, local_speaker):
        self.session = session
        self.local = local_speaker          # Speaker của máy này: giọng Windows, hoặc khi mất kết nối
        self.policy = "speedUp"
        self.base_speed = 1.0
        self.volume = 1.0
        self.max_backlog = 3
        self.engine = "vieneu"              # "piper" | "vieneu" (trên server) | "windows" (máy này)
        self.voice: str | None = None
        self.filter_custom: str | None = None   # None = không lọc từ; chuỗi = lọc, kèm từ tự thêm
        self._rates: dict[str, float] = {}   # tốc độ tạo tiếng đo trên máy này gần nhất (giây tiếng / giây)
        self._slots: deque[_Slot] = deque()
        self._cv = threading.Condition()
        self._playing: _Slot | None = None
        threading.Thread(target=self._loop, daemon=True).start()

    @property
    def remote_voice(self) -> bool:
        return self.engine in ("piper", "vieneu") and self.session.connected

    @property
    def is_speaking(self) -> bool:
        with self._cv:
            busy = self._playing is not None or any(not s.cancelled for s in self._slots)
        return busy or self.local.is_speaking

    # ---------- xếp câu
    def _next_speed(self) -> float:
        """Thoại dồn dập: nhanh dần theo số câu đang chờ (giống Speaker của máy này)."""
        with self._cv:
            backlog = sum(1 for s in self._slots if not s.cancelled) + (1 if self._playing else 0)
        if self.policy != "speedUp" or backlog == 0:
            return self.base_speed
        catch_up = min(1 + 0.2 * backlog, 1.6)
        return max(self.base_speed, min(self.base_speed * catch_up, MAX_CATCHUP_SPEED))

    def _new_slot(self, speed: float, chars: int = 0) -> _Slot:
        slot = _Slot(self.engine, speed, chars)
        with self._cv:
            if self.policy == "interrupt":
                self._cancel_all_locked()
            elif self.policy == "speedUp":
                waiting = [s for s in self._slots if not s.cancelled]
                for s in waiting[:max(0, len(waiting) - self.max_backlog + 1)]:
                    self._cancel_locked(s)   # dồn quá nhiều: bỏ câu cũ nhất chưa phát
            self._slots.append(slot)
            self._cv.notify_all()
        return slot

    def _rate_guess(self, engine: str) -> float:
        """Tốc độ tạo tiếng dự đoán cho câu sắp phát: số đo của các câu trước; chưa có thì số server tự đo
        (server 1.3); bản server cũ thì đoán thận trọng như 3.0."""
        if engine in self._rates:
            return self._rates[engine]
        r = ((self.session.welcome.get("engines") or {}).get(engine) or {}).get("rate")
        if r:
            return float(r)
        return DEFAULT_RATES.get(engine, 1.0)

    def stream_slot(self, sid: int, speed: float, chars: int, text_handlers, extra_chars: int = 0):
        """Luồng thẳng: server vừa báo câu mới sẽ được đọc → giữ chỗ trong hàng phát (đúng thứ tự câu)."""
        slot = self._new_slot(speed, chars)
        slot.jid = sid
        slot.extra_chars = extra_chars
        return _SlotHandlers(slot, text_handlers)

    def submit_pipeline(self, job: dict, text_handlers: remote.JobHandlers) -> tuple[int, bool]:
        """Gửi việc "dịch rồi đọc": chữ dịch về text_handlers, tiếng vào hàng phát theo đúng thứ tự.
        Trả (mã việc, server có đọc không). Giọng Windows: server chỉ dịch, máy này tự đọc."""
        speak = bool(job.get("speak")) and self.remote_voice
        job = dict(job, speak=speak, kind="pipeline" if speak else "translate",
                   engine=self.engine, voice=self.voice, speed=self._next_speed() if speak else 1.0,
                   filter=None if self.filter_custom is None else {"custom": self.filter_custom})
        if not speak:
            return self.session.submit(job, text_handlers), False
        slot = self._new_slot(job["speed"])
        if job.get("read_names"):
            slot.extra_chars = sum(len(sp or "") + 2 for sp, _ in job.get("lines") or [])
        try:
            slot.jid = self.session.submit(job, _SlotHandlers(slot, text_handlers))
        except remote.RemoteError:
            slot.end()
            raise
        return slot.jid, True

    def speak(self, text: str):
        """Đọc một câu đã có chữ (Đọc sub, câu đã dịch trước đó, Nghe thử): chỉ nhờ máy ngoài đọc."""
        text = (text or "").strip()
        if not text:
            return
        if not self.remote_voice:
            self.local.speak(text)
            return
        job = remote.speak_job(text, filter_custom=self.filter_custom, engine=self.engine, voice=self.voice,
                               speed=self._next_speed())
        slot = self._new_slot(job["speed"], len(text))
        try:
            slot.jid = self.session.submit(job, _SlotHandlers(slot))
        except remote.RemoteError:
            slot.end()
            self.local.speak(text)

    def stop(self):
        with self._cv:
            self._cancel_all_locked()
        self.local.stop()

    def _cancel_locked(self, s: _Slot):
        if s.cancelled:
            return
        s.cancelled = True
        if s.jid is not None and not s.ended:
            self.session.cancel(s.jid)
        s.end()

    def _cancel_all_locked(self):
        for s in list(self._slots):
            self._cancel_locked(s)
        if self._playing:
            self._cancel_locked(self._playing)
        self._slots.clear()

    # ---------- phát
    def _loop(self):
        while True:
            with self._cv:
                while not self._slots:
                    self._cv.wait()
                slot = self._slots.popleft()
                if slot.cancelled:
                    continue
                self._playing = slot
            try:
                self._play(slot)
            except Exception:   # noqa: BLE001 — lỗi thiết bị phát: bỏ câu này, câu sau vẫn phát
                pass
            finally:
                with self._cv:
                    self._playing = None
                r = slot.rate()
                if r and slot.ended and not slot.cancelled and slot.total >= slot.sr:
                    old = self._rates.get(slot.engine, r)
                    self._rates[slot.engine] = 0.5 * old + 0.5 * r

    def _prebuffer(self, slot: _Slot) -> int:
        """Số mẫu cần gom trước khi phát câu này để loa không cạn giữa câu.

        Server tạo tiếng chậm hơn tốc độ đọc (r < 1, vd. VieNeu 2 luồng song song ≈ 0,7) thì câu dài D giây cần
        gom trước D·(1 − r) giây; nhanh hơn tốc độ đọc thì chỉ cần PREBUFFER_S. D ước từ số ký tự câu."""
        sr = slot.sr or 24000
        r = slot.rate() or self._rate_guess(slot.engine)
        if r >= 1 or not slot.chars:
            return int(PREBUFFER_S * sr)
        d = slot.chars / (CHARS_PER_S * max(0.5, slot.speed))
        need = d * (1 - r) * 1.15 + 0.2
        return int(min(MAX_PREBUFFER_S, max(PREBUFFER_S, need)) * sr)

    def _play(self, slot: _Slot):
        import numpy as np
        import sounddevice as sd
        stream = None
        try:
            while True:
                with slot.cv:
                    # Chờ gom đủ tiếng (hoặc câu đã xong) rồi mới mở loa, để loa không bị cạn giữa câu. Câu đã được
                    # tạo sẵn trong lúc câu trước đang đọc thì thường đã đủ → phát ngay, không có khoảng lặng.
                    while not slot.cancelled and not slot.ended and \
                            slot.buffered < (1 if stream is not None else max(1, self._prebuffer(slot))):
                        slot.cv.wait(0.5)
                        if time.monotonic() - slot.last_io > STALL_S:
                            slot.cancelled = True   # server im quá lâu: bỏ câu này, báo server thôi làm
                            if slot.jid is not None:
                                self.session.cancel(slot.jid)
                    if slot.cancelled:
                        return
                    if not slot.chunks:
                        if slot.ended:
                            return
                        continue
                    data = b"".join(slot.chunks)
                    slot.chunks.clear()
                    slot.buffered = 0
                if not slot.sr:
                    continue
                pcm = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768 * self.volume
                if stream is None:
                    # Mỗi câu mở luồng phát theo thiết bị mặc định lúc đó (đổi loa ↔ tai nghe tự theo), như 2.5.
                    stream = sd.OutputStream(samplerate=slot.sr, channels=1, dtype="float32", latency="high")
                    stream.start()
                step = max(1, slot.sr // 10)   # ghi từng 0,1 giây: bấm Dừng / ngắt câu cũ là im ngay
                for i in range(0, pcm.size, step):
                    if slot.cancelled:
                        return
                    stream.write(pcm[i:i + step].reshape(-1, 1))
        finally:
            if stream is not None:
                try:
                    if slot.cancelled:
                        stream.abort()
                    else:
                        stream.stop()   # chờ phát hết phần đệm
                    stream.close()
                except Exception:   # noqa: BLE001
                    pass


# ====================================================================== quét chữ trên máy ngoài
OCR_TIMEOUT_S = 2.0    # máy ngoài chưa trả chữ sau chừng này giây → quét lần này trên máy này
OCR_RETRY_S = 5.0      # vừa lỗi / chậm: quét trên máy này chừng này giây rồi mới thử lại máy ngoài


class _OCRReply(remote.JobHandlers):
    def __init__(self):
        self.ev = threading.Event()
        self.info: dict | None = None

    def final(self, result, info):
        self.info = info
        self.ev.set()

    def error(self, message):
        self.ev.set()

    def done(self):
        self.ev.set()


def server_config(session: RemoteSession, timeout: float = 15.0, **changes) -> dict | None:
    """Đổi cài đặt của TA-LiveSub Server từ máy này (server 1.3, việc "config"). Trả trả lời của server hoặc None."""
    if "config" not in (session.welcome.get("features") or []):
        return None
    reply = _OCRReply()
    try:
        session.submit({"kind": "config", **changes}, reply)
    except remote.RemoteError:
        return None
    if not reply.ev.wait(timeout):
        return None
    return reply.info


class _VietnameseProxy:
    """Giống OCREngine.vietnamese (engine hỏi available() và last_text_words)."""

    def __init__(self, owner: "RemoteOCR"):
        self._o = owner

    def available(self) -> bool:
        return self._o.local.vietnamese.available() or self._o.vi_remote

    @property
    def last_text_words(self) -> int:
        return self._o.vi_words


class RemoteOCR:
    """Giống OCREngine (recognize / recognize_vietnamese / detect_subtitles) nhưng nhờ máy ngoài quét khi bật.

    Máy này chỉ chụp hình và cắt vùng phụ đề (việc nhẹ), gửi ảnh PNG sang server; server chạy đúng code + model OCR
    của app nên chữ đọc ra giống hệt. Tắt, mất kết nối, server chưa có bộ quét, lỗi hay chậm → quét trên máy này."""

    def __init__(self, local, session: RemoteSession):
        self.local = local
        self.session = session
        self.enabled = False
        self.vietnamese = _VietnameseProxy(self)
        self.vi_words = 0
        self.vi_remote = False
        self.last_remote = False          # lần quét gần nhất chạy trên máy ngoài?
        self._ready_for = None            # kết nối mà server đã nạp xong bộ quét
        self._warming = False
        self._retry_at = 0.0

    @property
    def model_dir(self):
        return self.local.model_dir

    @model_dir.setter
    def model_dir(self, value):
        self.local.model_dir = value

    def server_info(self) -> dict:
        return self.session.welcome.get("ocr") or {}

    def warm(self):
        """Nhờ server nạp sẵn bộ quét (lần đầu server đo card / CPU mất vài giây; trong lúc đó quét trên máy này)."""
        if not self.enabled or not self.session.connected or self._warming or not self.server_info().get("available"):
            return
        self._warming = True
        client = self.session.client

        def run():
            reply = _OCRReply()
            try:
                self.session.submit({"kind": "ocr", "op": "warm"}, reply)
                if reply.ev.wait(90) and reply.info is not None:
                    self.vi_remote = bool(reply.info.get("vi"))
                    self._ready_for = client
            except remote.RemoteError:
                pass
            finally:
                self._warming = False
        threading.Thread(target=run, daemon=True).start()

    def _usable(self) -> bool:
        if not self.enabled or not self.session.connected or not self.server_info().get("available"):
            return False
        if self._ready_for is not self.session.client:
            self.warm()
            return False
        return time.monotonic() >= self._retry_at

    def _call(self, op: str, img, **extra) -> dict | None:
        import base64
        import cv2
        ok, png = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if not ok:
            return None
        job = {"kind": "ocr", "op": op, "png": base64.b64encode(png.tobytes()).decode("ascii"), **extra}
        reply = _OCRReply()
        try:
            jid = self.session.submit(job, reply)
        except remote.RemoteError:
            return None
        if not reply.ev.wait(OCR_TIMEOUT_S) or reply.info is None:
            if not reply.ev.is_set():
                self.session.cancel(jid)
            self._retry_at = time.monotonic() + OCR_RETRY_S
            return None
        return reply.info

    def stream_ready(self) -> bool:
        """Luồng thẳng gửi ẢNH cho server quét được chưa (đã bật, server đã nạp xong bộ quét, không vừa lỗi)."""
        return self._usable()

    def backoff(self):
        """Server trả lời chậm: quét trên máy này một lúc rồi mới thử lại."""
        self._retry_at = time.monotonic() + OCR_RETRY_S

    def set_device(self, device: str, timeout: float = 8.0) -> dict | None:
        """Chọn server quét chữ bằng card đồ hoạ ("gpu") hay CPU ("cpu"). Trả thông tin bộ quét mới (hoặc None)."""
        if "config" not in (self.session.welcome.get("features") or []):
            return None
        reply = _OCRReply()
        try:
            self.session.submit({"kind": "config", "ocr_device": device}, reply)
        except remote.RemoteError:
            return None
        if not reply.ev.wait(timeout) or not reply.info:
            return None
        info = reply.info.get("ocr")
        if info:
            self.session.welcome["ocr"] = info
            self._ready_for = None   # server nạp lại bộ quét: đợi nạp xong mới gửi ảnh
        return info

    def recognize(self, frame, roi, lang: str, centered: bool = False) -> str:
        if self._usable():
            crop = self.local.prep_recognize(frame, roi)
            if crop is None:
                return ""
            r = self._call("rec", crop, lang=lang, centered=centered)
            if r is not None:
                self.last_remote = True
                return r.get("result", "")
        self.last_remote = False
        return self.local.recognize(frame, roi, lang, centered)

    def detect_subtitles(self, frame):
        if self._usable():
            import numpy as np
            from .autoroi import subtitle_boxes
            crop, step, y0 = self.local.prep_detect(frame)
            r = self._call("det", crop)
            if r is not None:
                boxes = r.get("boxes") or []
                if not boxes:
                    return []
                h, w = frame.shape[:2]
                return subtitle_boxes(np.asarray(boxes, dtype=float) * step, w, h, y0)
        return self.local.detect_subtitles(frame)

    def recognize_vietnamese(self, frame, roi, centered: bool = False) -> str:
        if self.vi_remote and self._usable():
            import numpy as np
            crop = self.local._crop(frame, roi)
            if crop is None:
                return ""
            r = self._call("vi", np.ascontiguousarray(crop), centered=centered)
            if r is not None:
                self.vi_words = int(r.get("words") or 0)
                self.last_remote = True
                return r.get("result", "")
        text = self.local.recognize_vietnamese(frame, roi, centered)
        self.vi_words = self.local.vietnamese.last_text_words
        self.last_remote = False
        return text


# ====================================================================== luồng thẳng (server 1.3)
FRAME_TIMEOUT_S = 3.0   # server chưa trả lời một khung hình sau chừng này giây → bỏ khung đó


class _StreamJob(remote.JobHandlers):
    """Tin server gửi theo mã việc của MỘT luồng (luồng cũ đã đóng báo xong không làm hỏng luồng mới)."""

    def __init__(self, owner: "RemoteStream", client):
        self.owner, self.client, self.jid = owner, client, None

    def sentence(self, info):
        cb = self.owner.on_sentence
        if cb is not None:
            cb(info, self.client)

    def error(self, message):
        self.done()

    def done(self):
        if self.owner.jid is not None and self.owner.jid == self.jid and self.owner._client is self.client:
            self.owner.jid = None


class RemoteStream:
    """Một luồng thẳng tới TA-LiveSub Server: mở khi bắt đầu quét, đóng khi Dừng / mất kết nối.

    on_sentence(info, client) chạy trên luồng đọc của kết nối mỗi khi server có câu mới; nó phải đăng ký hàm gọi
    lại cho info["sid"] (client.register) trước khi trả về, để không lỡ chữ dịch / âm thanh của câu đó."""

    def __init__(self, session: RemoteSession):
        self.session = session
        self.on_sentence = None
        self.jid: int | None = None
        self._client = None
        self._sent: dict | None = None
        self._lock = threading.Lock()

    def supported(self) -> bool:
        return "stream" in (self.session.welcome.get("features") or [])

    @property
    def active(self) -> bool:
        c = self.session.client
        return self.jid is not None and c is not None and c is self._client and c.connected

    def ensure(self, settings: dict) -> bool:
        """Mở luồng nếu chưa có (hoặc vừa nối lại). False: server cũ / chưa kết nối → dùng cách cũ."""
        with self._lock:
            if self.active:
                return True
            c = self.session.client
            if c is None or not c.connected or not self.supported():
                return False
            self._client, self._sent = c, dict(settings)
            h = _StreamJob(self, c)
            try:
                self.jid = h.jid = c.submit(remote.stream_job(settings), h)
            except remote.RemoteError:
                self.jid = None
                return False
            return True

    def send(self, settings: dict, *, timeout: float = FRAME_TIMEOUT_S, **frame) -> dict | None:
        """Gửi một khung hình, chờ server quét xong (để không dồn khung). None: chậm / lỗi / mất kết nối."""
        c, jid = self._client, self.jid
        if c is None or jid is None:
            return None
        changed = settings != self._sent
        if changed:
            self._sent = dict(settings)
        reply = _OCRReply()
        try:
            fid = c.submit(remote.frame_job(jid, settings=settings if changed else None, **frame), reply)
        except remote.RemoteError:
            return None
        if not reply.ev.wait(timeout) or reply.info is None:
            if not reply.ev.is_set():
                c.cancel(fid)   # server thôi quét khung này (không dồn khung cũ)
            if changed:
                self._sent = None   # gửi lại cài đặt ở khung sau
            return None
        return reply.info

    def close(self):
        with self._lock:
            c, jid = self._client, self.jid
            self.jid, self._client = None, None
        if c is not None and jid is not None:
            c.cancel(jid)

