"""Bộ điều phối: khung hình / âm thanh → OCR / nhận giọng nói → dịch → phụ đề (+ đọc to).

Không phụ thuộc giao diện: báo trạng thái qua các hàm callback (giao diện tự chuyển về luồng chính).
"""
import threading
import time

from . import dialogue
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
            self.running = True

    def stop(self):
        with self._lock:
            self.running = False
            self._pending.clear()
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
        threading.Thread(target=self._do_ocr, args=(frame, roi, lang), daemon=True).start()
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
            if self._translating or not self._pending or not self._translator or not self.running:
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
        finally:
            with self._lock:
                self._translating = False
            self._pump()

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
