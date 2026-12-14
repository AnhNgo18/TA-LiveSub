"""Bộ điều phối: khung hình / âm thanh → OCR / nhận giọng nói → dịch → phụ đề (+ đọc to).

Không phụ thuộc giao diện: báo trạng thái qua các hàm callback (giao diện tự chuyển về luồng chính).
"""
import threading
import time

from . import dialogue, remote
from .models import SAMPLE_LINES, SubtitleLine
from .ocr import CJK, OCRUnavailable
from .autoroi import SubtitleLocator
from .textutil import TextStabilizer, TranslationCache, is_meaningful, is_vietnamese, looks_vietnamese, normalize
from .translator import is_skip, looks_hallucinated

CONTEXT_MAX_AGE_S = 45   # câu trước cũ hơn chừng này giây thì không gửi kèm làm ngữ cảnh
# Câu model từng báo "không phải phụ đề" chỉ bị bỏ qua trong chừng này giây. Trước đây nhớ mãi:
# model nhỏ thỉnh thoảng báo nhầm một câu thật ("What?", "Let's go.") → chạy càng lâu càng nhiều câu
# bị bỏ qua vĩnh viễn, nhìn như app "không dịch".
SKIP_MEMORY_S = 60
REMOTE_TEXT_TIMEOUT_S = 45   # máy ngoài chưa trả chữ dịch sau chừng này giây (vd. LM Studio đang nạp model) → bỏ câu


class Callbacks:
    """Giao diện gán các hàm này; engine gọi từ luồng nền."""
    def original(self, text: str): ...
    def translation(self, text: str): ...
    def line_done(self, line: SubtitleLine): ...
    def status(self, text: str): ...
    def ocr_stats(self, ms: int, chars: int): ...
    def roi_auto(self, roi: list): ...      # vùng quét tự động vừa dời tới chỗ mới


class Engine:
    def __init__(self, ocr, speaker, cb: Callbacks):
        self.ocr = ocr
        self.speaker = speaker
        self.cb = cb
        self.speak_translations = False
        self.split_speaker_names = True     # tách "Tên: lời thoại"; tắt thì dịch nguyên dòng như cũ
        self.read_speaker_names = False     # đọc cả "Valeria: …"; mặc định chỉ đọc lời thoại
        self.character_names: list[str] = []
        self.word_filter = None              # WordFilter khi bật "Lọc từ vi phạm (livestream)"
        self._known_names: list[str] = []   # tên tự nhận từ phụ đề "Tên: …"
        self.stabilizer = TextStabilizer()
        self.cache = TranslationCache()
        self._skipped: dict[str, float] = {}   # chữ không phải phụ đề → lúc bị đánh dấu
        self.history: list[SubtitleLine] = []
        self.running = False
        self._lock = threading.Lock()
        self._translator = None
        self._language = "en"
        self._context_lines = 3
        self._roi = (0, 0, 1, 1)
        self._interval = 0.4
        self._last_ocr = 0.0
        self._ocr_busy = False
        self._pending: list[str] = []
        self._translating = False
        self._action = "translate"
        self._warned_vi = False
        self.auto_roi = False                # True: vùng quét tự dò theo phụ đề (xem autoroi.py)
        self.locator = SubtitleLocator()
        self._locating = False
        # "Máy ngoài" (TA-LiveSub Server): RemoteSpeaker khi bật, None = dịch trên máy này như 2.5.
        self.remote = None
        self.fallback_translator = None      # hàm tạo bộ dịch của máy này, dùng khi mất kết nối máy ngoài
        self._fallback = None
        # Luồng thẳng (server 1.3): khi có, phụ đề hình đi thẳng sang server (quét → dịch → đọc ở bên đó).
        self.stream = None                   # RemoteStream; chỉ dùng khi self.remote đang bật

    # ---------- điều khiển
    def start(self, translator, language, roi, interval, stable_frames, context_lines, action="translate"):
        """action: "translate" (dịch game), "read" (đọc sub có sẵn, translator có thể None), "auto"."""
        with self._lock:
            self._translator = translator
            self._action = action
            self._warned_vi = False
            self._language = language
            self._roi = tuple(roi)
            self._interval = interval
            self._context_lines = context_lines
            self._pending.clear()
            self._translating = False
            self._last_ocr = 0
            self._ocr_busy = False
            self.stabilizer.required = max(1, int(stable_frames))
            self.stabilizer.reset()
            self.locator.reset()
            self._fallback = None
            self.running = True

    def stop(self):
        with self._lock:
            self.running = False
            self._pending.clear()
        if self.stream is not None:
            self.stream.close()
        self.speaker.stop()

    def update_roi(self, roi):
        with self._lock:
            self._roi = tuple(roi)

    def update_interval(self, v: float):
        with self._lock:
            self._interval = v

    def update_stable(self, n: int):
        """Đổi số lần "chữ đứng yên" ngay khi đang chạy (không cần dừng/chạy lại)."""
        with self._lock:
            self.stabilizer.required = max(1, int(n))

    # ---------- đầu vào
    def handle_frame(self, frame):
        """Gọi từ luồng chụp hình; OCR chạy trên luồng riêng, bỏ khung nếu đang bận."""
        now = time.perf_counter()
        with self._lock:
            if not self.running or self._ocr_busy or now - self._last_ocr < self._interval:
                return
            self._ocr_busy = True
            self._last_ocr = now
            roi, lang = self._roi, self._language
        target = self._do_stream if self._use_stream() else self._do_ocr
        threading.Thread(target=target, args=(frame, roi, lang), daemon=True).start()
        self._maybe_locate(frame)

    def _maybe_locate(self, frame):
        """Vùng quét tự động: thỉnh thoảng dò lại chỗ phụ đề (luồng riêng, không làm chậm việc đọc chữ)."""
        with self._lock:
            if not (self.auto_roi and self.running) or self._locating or not self.locator.due():
                return
            self._locating = True

        def run():
            try:
                new = self.locator.feed(self.ocr.detect_subtitles(frame))
                if new and self.auto_roi:
                    self.update_roi(new)
                    self.cb.roi_auto(new)
            except Exception:   # noqa: BLE001 — dò lỗi thì giữ vùng quét cũ
                pass
            finally:
                with self._lock:
                    self._locating = False
        threading.Thread(target=run, daemon=True).start()

    def _do_ocr(self, frame, roi, lang):
        try:
            t0 = time.perf_counter()
            text = self._scan(frame, roi, lang)
            ms = int((time.perf_counter() - t0) * 1000)
            ready = self.stabilizer.feed(text)
            self.cb.ocr_stats(ms, len(text))
            if ready:
                self.enqueue(ready)
        except Exception as e:   # noqa: BLE001
            self.cb.status(f"OCR lỗi: {e}")
        finally:
            with self._lock:
                self._ocr_busy = False

    # ---------- luồng thẳng tới máy ngoài (server 1.3)
    def _use_stream(self) -> bool:
        rs, st = self.remote, self.stream
        return rs is not None and st is not None and rs.session.connected and st.supported()

    def _stream_settings(self) -> dict:
        rs = self.remote
        speak = bool(self.speak_translations and rs.remote_voice)
        return {"action": self._action, "lang": self._language, "stable": self.stabilizer.required,
                "context_lines": self._context_lines, "split_names": self.split_speaker_names,
                "read_names": self.read_speaker_names, "names": list(self.character_names)[:30],
                "safe": self.word_filter is not None,
                "filter": None if rs.filter_custom is None else {"custom": rs.filter_custom},
                "speak": speak, "engine": rs.engine if rs.engine in ("piper", "vieneu") else "vieneu",
                "voice": rs.voice}

    def _do_stream(self, frame, roi, lang):
        """Gửi khung hình sang server: ảnh vùng phụ đề (máy ngoài quét chữ) hoặc chữ máy này vừa quét.
        Server tự chờ chữ đứng yên, dịch, đọc rồi báo câu mới (xem _on_stream_sentence)."""
        try:
            settings = self._stream_settings()
            st = self.stream
            if not self.running or not st.ensure(settings):
                self._do_ocr_unlocked(frame, roi, lang)
                return
            t0 = time.perf_counter()
            remote_img = getattr(self.ocr, "enabled", False) and self.ocr.stream_ready()
            frame_kw: dict = {"centered": self.auto_roi}
            if remote_img:
                import cv2
                import numpy as np
                local = self.ocr.local
                if self._action == "translate":
                    crop, fmt = local.prep_recognize(frame, roi), "rgb"
                else:   # Đọc sub / Tự nhận: cần ảnh đủ nét để quét chữ Việt (Tesseract)
                    c = local._crop(frame, roi)
                    crop, fmt = (None if c is None else np.ascontiguousarray(c[:, :, :3])), "bgr"
                ok, png = (False, None) if crop is None else cv2.imencode(".png", crop, [cv2.IMWRITE_PNG_COMPRESSION, 1])
                if ok:
                    frame_kw.update(png=png.tobytes(), fmt=fmt)
                else:
                    frame_kw["text"] = ""
            else:
                frame_kw["text"] = self._scan(frame, roi, lang)
            speed = self.remote._next_speed() if settings["speak"] else None
            info = st.send(settings, speed=speed, **frame_kw)
            if info is None:
                if remote_img:
                    self.ocr.backoff()   # máy ngoài chậm: quét trên máy này một lúc
                return
            self.ocr.last_remote = bool(remote_img)
            self.cb.ocr_stats(int((time.perf_counter() - t0) * 1000), int(info.get("chars") or 0))
        except Exception as e:   # noqa: BLE001
            self.cb.status(f"OCR lỗi: {e}")
        finally:
            with self._lock:
                self._ocr_busy = False

    def _do_ocr_unlocked(self, frame, roi, lang):
        """Cách cũ cho khung này (server cũ / vừa mất kết nối); _do_stream tự nhả cờ bận."""
        t0 = time.perf_counter()
        text = self._scan(frame, roi, lang)
        ready = self.stabilizer.feed(text)
        self.cb.ocr_stats(int((time.perf_counter() - t0) * 1000), len(text))
        if ready:
            self.enqueue(ready)

    def on_stream_sentence(self, info: dict, client):
        """Server có câu mới (chạy trên luồng đọc của kết nối): hiện chữ gốc, giữ chỗ phát, nhận chữ dịch + tiếng."""
        sid = int(info["sid"])
        if not self.running or client is None:
            if client is not None:
                client.cancel(sid)
            return
        lines = [dialogue.DialogueLine(sp, tx) for sp, tx in info.get("lines") or []]
        mode = info.get("mode", "translate")
        self._out_original(info.get("original", ""))
        text_h = _StreamText(self, info, lines, mode)
        h = text_h
        if info.get("speak"):
            extra = sum(len(l.speaker or "") + 2 for l in lines) if mode != "read" and self.read_speaker_names else 0
            h = self.remote.stream_slot(sid, float(info.get("speed") or 1.0), int(info.get("chars") or 0), text_h, extra)
        client.register(sid, h)

    def _scan(self, frame, roi, lang) -> str:
        action = self._action
        if action == "read":
            # Đọc sub: chỉ đọc, không dịch, không nạp model dịch.
            text = self.ocr.recognize_vietnamese(frame, roi, self.auto_roi)
            if text or self.ocr.vietnamese.last_text_words < 3:
                return text
            # Có câu rõ nhưng không phải tiếng Việt (bản Việt hoá sót câu tiếng Anh, vd. GTA V "Attention, aircraft…"):
            # quét lại bằng OCR tiếng Anh (Tesseract tiếng Việt đọc tiếng Anh hay sai: "lIm worried") rồi đọc
            # nguyên văn. Lượt quét thêm này chỉ chạy khi màn hình có câu như vậy.
            foreign = self.ocr.recognize(frame, roi, lang, self.auto_roi)
            return foreign if is_meaningful(foreign) and not looks_vietnamese(foreign) else ""
        text = self.ocr.recognize(frame, roi, lang, self.auto_roi)
        if action == "auto" and text:
            has_cjk = any("\u3040" <= c <= "\u30ff" or "\u3400" <= c <= "\u9fff" or "\uac00" <= c <= "\ud7af" for c in text)
            latin_only = lang in CJK and not has_cjk and any(c.isalpha() for c in text)
            if looks_vietnamese(text) or latin_only:
                # Có vẻ là Vietsub: quét lại bằng OCR tiếng Việt (Tesseract) để đọc đúng dấu.
                try:
                    return self.ocr.recognize_vietnamese(frame, roi, self.auto_roi) or text
                except OCRUnavailable as e:
                    if not self._warned_vi:
                        self._warned_vi = True
                        self.cb.status(f"{e} Tạm thời vẫn dịch.")
        return text

    def handle_sentence(self, text: str):
        """Câu nghe được từ âm thanh."""
        self._out_original(text)
        self.enqueue(text)

    # ---------- dịch
    def enqueue(self, text: str):
        # Rác OCR (khi không có phụ đề: số HUD, ký tự lẻ…) → bỏ, không dịch, không đọc.
        if not is_meaningful(text):
            return
        # Game đã có Vietsub: đọc thẳng, không dịch.
        if self._action == "read" or (self._action == "auto" and is_vietnamese(text)):
            self._read_directly(text)
            return
        lines = dialogue.lines(text, self._language, self.split_speaker_names)
        with self._lock:
            if not self.running:
                return
            body = dialogue.dialogue_text(lines)
            now = time.monotonic()
            self._skipped = {k: t for k, t in self._skipped.items() if now - t < SKIP_MEMORY_S}
            if normalize(body) in self._skipped:
                return   # model vừa xác định đây không phải phụ đề (HUD, menu…)
            cached = self.cache.get(body) or None   # "" của bản cũ cũng coi như chưa dịch
            if cached is None:
                self._pending.append(text)
                del self._pending[:-2]   # giữ realtime: dồn quá thì bỏ câu cũ
        if cached:
            shown = dialogue.compose(lines, cached)
            self._out_original(text)
            self._out_translation(shown)
            self._add_history(SubtitleLine(text, shown, 0))
            if self.speak_translations:
                self._speak(shown if self.read_speaker_names else cached)
            return
        self._pump()

    def _read_directly(self, text: str):
        """Đọc sub: hiện và đọc phụ đề tiếng Việt như trên màn hình (vẫn tách tên người nói)."""
        if not self.running:
            return
        lines = dialogue.lines(text, "en", self.split_speaker_names)
        spoken = " ".join(l.text for l in lines).strip()
        if not spoken:
            return
        shown = dialogue.compose(lines, dialogue.dialogue_text(lines))
        self._out_original("")
        self._out_translation(shown)
        self._add_history(SubtitleLine(text, shown, 0))
        if self.speak_translations:
            self._speak(shown.replace("\n", ". ") if self.read_speaker_names else spoken)
        self.cb.status("Phụ đề tiếng Việt: đọc luôn, không dịch" if self._action == "auto" else "Đọc sub")

    def _pump(self):
        with self._lock:
            if self._translating or not self._pending or not (self._translator or self.remote) or not self.running:
                return
            text = self._pending.pop(0)
            self._translating = True
            translator, lang = self._translator, self._language
            # Chỉ gửi kèm các câu vừa xong gần đây: sau một quãng lâu không có phụ đề mà vẫn gửi câu cũ,
            # model nhỏ dễ "kể tiếp chuyện" (bịa câu) thay vì dịch.
            now = time.time()
            recent = [h for h in self.history[-self._context_lines:] if now - h.date <= CONTEXT_MAX_AGE_S]
            context = [(h.original, h.translated) for h in recent] if self._context_lines else []
        threading.Thread(target=self._translate, args=(translator, text, lang, context), daemon=True).start()

    def _translate(self, translator, text, lang, context):
        try:
            if translator is None and self.remote is not None:
                # Máy ngoài: dịch + đọc trên server. Mất kết nối → tạm dịch câu này trên máy này.
                if self.remote.session.connected and self._translate_remote(text, lang, context):
                    return
                translator = self._local_fallback()
                if translator is None:
                    return
            self._translate_local(translator, text, lang, context)
        finally:
            with self._lock:
                self._translating = False
            self._pump()

    def _translate_local(self, translator, text, lang, context):
        self._out_original(text)
        # Tách tên người nói: chỉ gửi lời thoại đi dịch, tên giữ nguyên và không bị đọc lên.
        lines = dialogue.lines(text, lang, self.split_speaker_names)
        for name in (l.speaker for l in lines if l.speaker):
            if name in self._known_names:
                self._known_names.remove(name)
            self._known_names.append(name)
        del self._known_names[:-20]
        names = list(self.character_names)
        names += [n for n in reversed(self._known_names) if n not in names]
        body = dialogue.dialogue_text(lines)
        # Tên đã biết → mã tạm N1, N2… để model không dịch nhầm tên; dịch xong đổi lại.
        masked, name_map = dialogue.mask(body, names[:30])
        t0 = time.perf_counter()
        translator.safe = self.word_filter is not None   # bật lọc: dặn model nói giảm từ tục / miệt thị
        try:
            raw = translator.translate(masked, lang, context, on_partial=lambda p: None if p.lstrip().startswith("<") else
                                       self._out_translation(dialogue.compose(lines, dialogue.unmask(p, name_map))))
            result = dialogue.unmask(raw, name_map)
            if any(tok not in raw for tok, _ in name_map):
                # Hiếm khi model bỏ mất mã tên → dịch lại một lần với câu gốc + danh sách tên.
                try:
                    result = translator.translate(body, lang, context, names=[n for _, n in name_map])
                except Exception:   # noqa: BLE001
                    pass
            ms = int((time.perf_counter() - t0) * 1000)
            if is_skip(result) or looks_hallucinated(body, result):
                # Model báo không phải phụ đề, hoặc tự bịa ra câu dài bất thường → không hiện, không đọc.
                with self._lock:
                    self._skipped[normalize(body)] = time.monotonic()
                self._out_translation("")
                self.cb.status(f"Bỏ qua chữ không phải phụ đề: {body[:40]}")
                return
            shown = dialogue.compose(lines, result)
            self.cache.set(body, result)
            self._out_translation(shown)
            self._add_history(SubtitleLine(text, shown, ms))
            if self.speak_translations and self.running:
                self._speak(shown if self.read_speaker_names else result)
            self.cb.status(f"Dịch xong trong {ms} ms")
        except Exception as e:   # noqa: BLE001
            self.cb.status(f"Lỗi dịch: {e}")

    # ---------- máy ngoài (TA-LiveSub Server)
    def _translate_remote(self, text, lang, context) -> bool:
        """Gửi câu sang máy ngoài: server dịch, lọc, tạo giọng và gửi tiếng về hàng phát.
        Trả False nếu không gửi được / mất kết nối (để dịch tạm câu này trên máy này)."""
        self._out_original(text)
        lines = dialogue.lines(text, lang, self.split_speaker_names)
        for name in (l.speaker for l in lines if l.speaker):
            if name in self._known_names:
                self._known_names.remove(name)
            self._known_names.append(name)
        del self._known_names[:-20]
        names = list(self.character_names)
        names += [n for n in reversed(self._known_names) if n not in names]
        body = dialogue.dialogue_text(lines)
        job = remote.pipeline_job(text, lang, split_names=self.split_speaker_names, names=names[:30],
                                  context=context, safe=self.word_filter is not None,
                                  speak=self.speak_translations and self.running, read_names=self.read_speaker_names)
        got = threading.Event()
        out: dict = {}
        eng = self

        class Text(remote.JobHandlers):
            def partial(self, p):
                if not got.is_set():
                    eng._out_translation(dialogue.compose(lines, p))

            def final(self, result, info):
                out["result"] = result
                got.set()

            def skip(self, reason):
                out["skip"] = True
                got.set()

            def error(self, message):
                if got.is_set():   # lỗi phần đọc sau khi đã có chữ dịch (vd. máy ngoài chưa cài giọng này)
                    eng.cb.status(f"Máy ngoài: {message}")
                out.setdefault("error", message)
                got.set()

            def done(self):
                got.set()

        t0 = time.perf_counter()
        try:
            jid, spoken = self.remote.submit_pipeline(job, Text())
        except remote.RemoteError:
            return False
        if not got.wait(REMOTE_TEXT_TIMEOUT_S):
            self.remote.session.cancel(jid)
            self.cb.status("Máy ngoài chưa dịch xong câu này (có thể đang nạp model), bỏ qua")
            return True
        if "result" not in out and "skip" not in out:
            if not self.remote.session.connected:
                return False   # mất kết nối giữa chừng → dịch lại câu này trên máy này
            self.cb.status(out.get("error") or "Máy ngoài không trả kết quả")
            return True
        ms = int((time.perf_counter() - t0) * 1000)
        if out.get("skip"):
            with self._lock:
                self._skipped[normalize(body)] = time.monotonic()
            self._out_translation("")
            self.cb.status(f"Bỏ qua chữ không phải phụ đề: {body[:40]}")
            return True
        result = out["result"]
        shown = dialogue.compose(lines, result)
        self.cache.set(body, result)
        self._out_translation(shown)
        self._add_history(SubtitleLine(text, shown, ms))
        if self.speak_translations and self.running and not spoken:
            self._speak(shown if self.read_speaker_names else result)   # giọng Windows: đọc trên máy này
        self.cb.status(f"Dịch xong trong {ms} ms (máy ngoài)")
        return True

    def _local_fallback(self):
        """Bộ dịch của máy này khi mất kết nối máy ngoài (nạp một lần, giữ đến lần Bắt đầu sau)."""
        if self._fallback is not None:
            return self._fallback
        if self.fallback_translator is None:
            self.cb.status("Mất kết nối máy ngoài, đang thử nối lại…")
            return None
        try:
            self.cb.status("Mất kết nối máy ngoài → tạm dịch trên máy này (đang nạp model)…")
            self._fallback = self.fallback_translator()
            return self._fallback
        except Exception as e:   # noqa: BLE001
            self.fallback_translator = None
            self.cb.status(f"Mất kết nối máy ngoài, máy này chưa dịch được ({e}). Đang thử nối lại…")
            return None

    # ---------- lọc từ vi phạm khi livestream (None = tắt)
    def _out_original(self, text: str):
        self.cb.original(self.word_filter.mask(text) if self.word_filter else text)

    def _out_translation(self, text: str):
        self.cb.translation(self.word_filter.mask(text) if self.word_filter else text)

    def _speak(self, text: str):
        if self.word_filter:
            text = self.word_filter.for_speech(text)
        if text and is_meaningful(text):
            self.speaker.speak(text)

    def _masked_line(self, line: SubtitleLine) -> SubtitleLine:
        if not self.word_filter:
            return line
        return SubtitleLine(self.word_filter.mask(line.original), self.word_filter.mask(line.translated),
                            line.latency_ms, line.date)

    def _add_history(self, line: SubtitleLine):
        with self._lock:
            if self.history and self.history[-1].original == line.original:
                return
            self.history.append(line)
            del self.history[:-300]
        self.cb.line_done(self._masked_line(line))

    def clear_history(self):
        with self._lock:
            self.history.clear()

    @staticmethod
    def test(translator, language: str) -> str:
        t0 = time.perf_counter()
        try:
            out = translator.translate(SAMPLE_LINES[language], language)
            return f"OK ({int((time.perf_counter() - t0) * 1000)} ms): {out}"
        except Exception as e:   # noqa: BLE001
            return f"Lỗi: {e}"


class _StreamText(remote.JobHandlers):
    """Chữ dịch của một câu luồng thẳng → giao diện, lịch sử; đọc trên máy này nếu server không đọc (giọng Windows)."""

    def __init__(self, eng: Engine, info: dict, lines, mode: str):
        self.eng, self.info, self.lines, self.mode = eng, info, lines, mode
        self.got = False

    def partial(self, p):
        if not self.got and self.eng.running:
            self.eng._out_translation(dialogue.compose(self.lines, p))

    def final(self, result, info):
        eng, lines = self.eng, self.lines
        self.got = True
        shown = dialogue.compose(lines, result)
        eng._out_translation(shown)
        original = self.info.get("original") or shown
        ms = int(info.get("ms") or 0)
        eng._add_history(SubtitleLine(original, shown, ms))
        if self.mode == "read":
            if eng.speak_translations and eng.running and not self.info.get("speak"):
                eng._speak(shown.replace("\n", ". ") if eng.read_speaker_names else " ".join(l.text for l in lines))
            eng.cb.status("Phụ đề tiếng Việt: đọc luôn, không dịch" if eng._action == "auto" else "Đọc sub")
            return
        if eng.speak_translations and eng.running and not self.info.get("speak"):
            eng._speak(shown if eng.read_speaker_names else result)   # giọng Windows: đọc trên máy này
        if self.mode == "translate":
            eng.cb.status(f"Dịch xong trong {ms} ms (máy ngoài)")

    def skip(self, reason):
        self.got = True
        self.eng._out_translation("")
        self.eng.cb.status(f"Bỏ qua chữ không phải phụ đề: {dialogue.dialogue_text(self.lines)[:40]}")

    def error(self, message):
        self.eng.cb.status(f"Máy ngoài: {message}")
