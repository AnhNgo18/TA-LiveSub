"""Luồng thẳng (server 1.3): app gửi khung hình → server quét chữ → chờ chữ đứng yên → dịch → đọc → gửi về app.

Trước đây (server 1.2) app tự chờ chữ đứng yên, tự nhớ câu đã dịch, rồi gửi từng câu sang dịch: chữ quét trên
server phải quay về app rồi mới đi dịch. Giờ cả chuỗi chạy trên server, app chỉ chụp hình, hiện chữ và phát tiếng.
Cách làm giống hệt engine.py của app (chế độ Máy này) để chữ đọc ra, câu bị bỏ qua, ngữ cảnh gửi kèm… như nhau.

Mỗi câu được cấp một mã việc riêng (từ remote.SERVER_JOB_BASE) và đi qua đúng hàng dịch + hàng đọc của server như
việc "pipeline" cũ, nên dịch/đọc của TA-LiveDub và app cũ không bị ảnh hưởng.
"""
import threading
import time

from talivesub import dialogue, remote
from talivesub.ocr import CJK
from talivesub.textutil import (TextStabilizer, TranslationCache, is_meaningful, is_vietnamese, looks_vietnamese,
                                normalize)

CONTEXT_MAX_AGE_S = 45   # như engine.py
SKIP_MEMORY_S = 60
MAX_PENDING = 2          # giữ realtime: dồn quá thì bỏ câu cũ (như engine.py)

DEFAULTS = {"action": "translate", "lang": "en", "stable": 2, "context_lines": 3, "split_names": True,
            "read_names": False, "names": [], "safe": False, "filter": None, "speak": True, "engine": "vieneu",
            "voice": None, "speed": 1.0}


class StreamSession:
    def __init__(self, server, conn, job):
        self.server, self.conn, self.job = server, conn, job
        self.lock = threading.Lock()
        self.s = dict(DEFAULTS)
        self.stab = TextStabilizer()
        self.cache = TranslationCache()
        self.skipped: dict[str, float] = {}
        self.history: list[tuple[str, str, float]] = []   # (chữ gốc, chữ hiện, lúc xong) → ngữ cảnh
        self.known_names: list[str] = []
        self.pending: list[str] = []
        self.translating = False
        self.closed = False
        self.apply(job.spec)

    # ------------------------------------------------------------------ cài đặt
    def apply(self, spec: dict):
        with self.lock:
            for k in DEFAULTS:
                if k in spec:
                    self.s[k] = spec[k]
            self.stab.required = max(1, int(self.s.get("stable") or 1))

    def close(self):
        self.closed = True
        with self.lock:
            self.pending.clear()

    # ------------------------------------------------------------------ khung hình
    def frame(self, fjob) -> dict:
        """Quét một khung hình (luồng quét chữ của server) hoặc nhận chữ app đã quét. Trả lời cho khung đó."""
        s = fjob.spec
        if s.get("settings"):
            self.apply(s["settings"])
        if s.get("speed") is not None:
            self.s["speed"] = float(s["speed"])
        t0 = time.perf_counter()
        out: dict = {}
        if "text" in s:
            text = s.get("text") or ""
        else:
            text = self._scan(s)
            out["device"] = self.server.ocr_device
        out["ms"] = int((time.perf_counter() - t0) * 1000)
        out["chars"] = len(text)
        if self.closed:
            return out
        with self.lock:
            ready = self.stab.feed(text)
        if ready:
            self.enqueue(ready)
        return out

    def _scan(self, s: dict) -> str:
        """Giống Engine._scan của app, nhưng quét trên server (card đồ hoạ cho Anh/Nhật/Trung/Hàn, CPU cho tiếng Việt)."""
        import base64
        import cv2
        import numpy as np
        engine = self.server.ocr_engine()
        img = cv2.imdecode(np.frombuffer(base64.b64decode(s["png"]), np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None:
            raise ValueError("ảnh hỏng")
        centered = bool(s.get("centered"))
        action, lang = self.s["action"], self.s["lang"]
        t0 = time.perf_counter()
        try:
            if s.get("fmt") != "bgr":   # ảnh RGB đã thu nhỏ: chỉ quét chữ Anh/Nhật/Trung/Hàn (Dịch game)
                return engine.recognize_rgb(np.ascontiguousarray(img), lang, centered)

            def rec():
                rgb = img[:, :, 2::-1]
                if rgb.shape[1] > 1600:
                    rgb = rgb[::2, ::2]
                return engine.recognize_rgb(np.ascontiguousarray(rgb), lang, centered)

            vi = engine.vietnamese
            if action == "read":
                text = vi.recognize(img, centered)
                if text or vi.last_text_words < 3:
                    return text
                foreign = rec()   # bản Việt hoá sót câu tiếng Anh: đọc nguyên văn (như app)
                return foreign if is_meaningful(foreign) and not looks_vietnamese(foreign) else ""
            text = rec()
            if action == "auto" and text:
                has_cjk = any("぀" <= c <= "ヿ" or "㐀" <= c <= "鿿" or "가" <= c <= "힯"
                              for c in text)
                latin_only = lang in CJK and not has_cjk and any(c.isalpha() for c in text)
                if (looks_vietnamese(text) or latin_only) and vi.available():
                    return vi.recognize(img, centered) or text
            return text
        finally:
            self.server.note_ocr_ms((time.perf_counter() - t0) * 1000)

    # ------------------------------------------------------------------ câu
    def enqueue(self, text: str):
        """Giống Engine.enqueue của app."""
        if not is_meaningful(text) or self.closed:
            return
        action = self.s["action"]
        if action == "read" or (action == "auto" and is_vietnamese(text)):
            self._read_directly(text)
            return
        lang = self.s["lang"]
        lines = dialogue.lines(text, lang, self.s["split_names"])
        body = dialogue.dialogue_text(lines)
        with self.lock:
            now = time.monotonic()
            self.skipped = {k: t for k, t in self.skipped.items() if now - t < SKIP_MEMORY_S}
            if normalize(body) in self.skipped:
                return
            cached = self.cache.get(body) or None
            if cached is None:
                self.pending.append(text)
                del self.pending[:-MAX_PENDING]
        if cached:
            shown = dialogue.compose(lines, cached)
            self._remember(text, shown)
            speech = shown if self.s["read_names"] else cached
            self._direct(text, lines, cached, speech, "cached")
            return
        self._pump()

    def _read_directly(self, text: str):
        lines = dialogue.lines(text, "en", self.s["split_names"])
        spoken = " ".join(l.text for l in lines).strip()
        if not spoken:
            return
        body = dialogue.dialogue_text(lines)
        shown = dialogue.compose(lines, body)
        speech = shown.replace("\n", ". ") if self.s["read_names"] else spoken
        self._direct("", lines, body, speech, "read")

    def _new_job(self, spec: dict):
        from .core import Job
        conn = self.conn
        sid = conn.next_server_id()
        job = Job(conn, sid, spec)
        conn.jobs[sid] = job
        return job

    def _announce(self, job, original: str, lines, mode: str):
        self.conn.send_json(remote.SENTENCE, self.job.id, {
            "sid": job.id, "original": original, "lines": [[l.speaker, l.text] for l in lines], "mode": mode,
            "speak": bool(job.spec.get("speak")), "speed": job.spec.get("speed", 1.0),
            "chars": len(job.speech or job.spec.get("text") or "")})

    def _speech_spec(self) -> dict:
        s = self.s
        return {"filter": s["filter"], "engine": s["engine"] or "vieneu", "voice": s["voice"],
                "speed": float(s["speed"] or 1.0), "speak": bool(s["speak"])}

    def _direct(self, original: str, lines, result: str, speech: str, mode: str):
        """Câu không cần dịch (Đọc sub, hoặc câu đã dịch trước đó): báo app rồi đọc luôn."""
        job = self._new_job({"kind": "speak", **self._speech_spec()})
        job.speech = speech
        self._announce(job, original, lines, mode)
        self.conn.send_json(remote.TEXT_FINAL, job.id, {"result": result, "ms": 0, "mode": mode})
        if job.spec["speak"]:
            self.server._queue_speech(job)
        else:
            self.conn.finish(job)

    def _pump(self):
        with self.lock:
            if self.translating or not self.pending or self.closed:
                return
            text = self.pending.pop(0)
            self.translating = True
            s = dict(self.s)
            now = time.time()
            recent = [h for h in self.history[-int(s["context_lines"] or 0):] if now - h[2] <= CONTEXT_MAX_AGE_S] \
                if s["context_lines"] else []
            context = [(o, t) for o, t, _ in recent]
            lines = dialogue.lines(text, s["lang"], s["split_names"])
            for name in (l.speaker for l in lines if l.speaker):
                if name in self.known_names:
                    self.known_names.remove(name)
                self.known_names.append(name)
            del self.known_names[:-20]
            names = list(s["names"] or [])
            names += [n for n in reversed(self.known_names) if n not in names]
        spec = remote.pipeline_job(text, s["lang"], split_names=s["split_names"], names=names[:30], context=context,
                                   safe=bool(s["safe"]), speak=bool(s["speak"]), read_names=bool(s["read_names"]),
                                   engine=s["engine"] or "vieneu", voice=s["voice"], speed=float(s["speed"] or 1.0))
        spec["filter"] = s["filter"]
        job = self._new_job(spec)
        job.on_translated = lambda j, text=text, lines=lines: self._translated(j, text, lines)
        self._announce(job, text, lines, "translate")
        self.server._translate_q.put(job)

    def _translated(self, job, text: str, lines):
        """Hàng dịch của server vừa xong một câu của luồng này (dịch xong, bỏ qua, lỗi hoặc bị huỷ)."""
        body = dialogue.dialogue_text(lines)
        with self.lock:
            if job.skipped:
                self.skipped[normalize(body)] = time.monotonic()
            elif job.result is not None:
                self.cache.set(body, job.result)
            self.translating = False
        if job.result is not None and not job.skipped:
            self._remember(text, dialogue.compose(lines, job.result))
        self._pump()

    def _remember(self, original: str, shown: str):
        with self.lock:
            if self.history and self.history[-1][0] == original:
                return
            self.history.append((original, shown, time.time()))
            del self.history[:-50]
