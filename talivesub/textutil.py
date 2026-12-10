"""Chuẩn hoá chữ, so độ giống nhau, và bộ lọc "chữ đứng yên" cho OCR."""
import threading


def normalize(s: str) -> str:
    return " ".join(s.lower().split())


def similarity(a: str, b: str) -> float:
    """Độ giống 0..1 theo khoảng cách Levenshtein."""
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return 1 - prev[-1] / max(len(a), len(b))


# ---------------------------------------------------------------- nhận biết tiếng Việt
_VI_MARKED = set("ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ")
_VI_UNIQUE = set("ăđơưảạẩẫậằắẳẵặẻẽẹềếểễệỉĩịỏọồốổỗộờớởỡợủũụừứửữựỳỷỹỵ")   # không có trong Pháp/Tây Ban Nha…
_LATIN_ACCENTED = set("àáâãäåèéêëìíîïòóôõöùúûüýÿăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ")


def is_vietnamese(text: str) -> bool:
    """Chữ tiếng Việt chuẩn (OCR đọc đúng dấu)."""
    import unicodedata
    s = unicodedata.normalize("NFC", text).lower()
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 4:
        return False
    viet = sum(c in _VI_MARKED for c in letters)
    strong = sum(c in _VI_UNIQUE for c in letters)
    return strong >= 1 and viet >= 2 and viet / len(letters) >= 0.08


def looks_vietnamese(text: str) -> bool:
    """Phụ đề có vẻ là tiếng Việt dù OCR đọc sai dấu ("láy tên lÜa") → nên quét lại bằng OCR tiếng Việt."""
    import unicodedata
    s = unicodedata.normalize("NFC", text).lower()
    letters = [c for c in s if c.isalpha() and c.isascii() or c in _LATIN_ACCENTED]
    if len(letters) < 4:
        return False
    accented = sum(c in _LATIN_ACCENTED for c in letters)
    return accented >= 2 and accented / len(letters) >= 0.06


_JUNK_ONLY = set("Il1|i!.,:;-_=+*/\\'\"`~^()[]{}<>")


def is_meaningful(text: str) -> bool:
    """Có giống câu chữ thật không (lọc rác OCR nhặt được khi không có phụ đề: "x3", "100/100", "Il1", "@@", "| |").
    Rác mà lọt qua model dịch sẽ bị "bịa" thành câu thoại rồi đọc to lên."""
    s = "".join(text.split())
    if not s:
        return False
    cjk = sum("぀" <= c <= "ヿ" or "㐀" <= c <= "鿿" or "가" <= c <= "힯" for c in s)
    if cjk >= 2:
        return True
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 2 or len(letters) < 0.5 * len(s):
        return False
    if all(c in _JUNK_ONLY for c in s):
        return False
    if len(set(c.lower() for c in letters)) == 1 and len(letters) <= 4:   # "ooo", "II", "WW"
        return False
    return True


# ---------------------------------------------------------------- lọc rác OCR tiếng Việt (chế độ Đọc sub)
import re as _re  # noqa: E402

_VI_SYLLABLE = _re.compile(r"^(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnpqrstvx])?[aeiouy]{1,3}(?:ng|nh|ch|[cmnpt])?$")
_EDGE_PUNCT = ".,!?;:…\"'“”‘’()[]-–—«»"
MIN_VI_EDGE_CONF = 15.0     # từ ở đầu/cuối dòng dưới mức này (Tesseract gần như đoán bừa) thì cắt
MIN_VI_LINE_CONF = 60.0     # trung bình độ tin cậy (0..100) của cả dòng sau khi cắt rác hai đầu


def _vi_base(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s.lower()).replace("đ", "d")
    return "".join(c for c in s if not unicodedata.combining(c))


def is_vi_token(word: str) -> bool:
    """Từ có hình dạng âm tiết tiếng Việt (hoặc là số) — "gv”", "«499%", "W.^", "——" thì không."""
    core = word.strip(_EDGE_PUNCT)
    if not core:
        return False
    if core.isdigit():
        return True
    return bool(_VI_SYLLABLE.match(_vi_base(core)))


def clean_vietnamese_lines(lines: list[list[tuple[str, float]]]) -> str:
    """Đọc sub: giữ phụ đề tiếng Việt thật, bỏ ký tự rác Tesseract nhặt từ cảnh nền.

    Không có model dịch đứng giữa như chế độ Dịch game, nên rác lọt qua là bị đọc to ("đọc luyên thuyên").
    Mỗi dòng: cắt các từ rác/không chắc ở hai đầu; bỏ cả dòng nếu phần còn lại ít âm tiết tiếng Việt hợp lệ,
    độ tin cậy thấp, hoặc quá ngắn mà không có dấu tiếng Việt.
    """
    out = []
    for words in lines:
        toks = []
        for w, c in words:
            core = w.strip(_EDGE_PUNCT)
            if not core:
                continue
            name = core.isalpha() and len(core) >= 3 and core[0].isupper() and core[1:].islower() and c >= 70
            valid = is_vi_token(w) or name                     # âm tiết tiếng Việt, số, hoặc tên riêng (Arthur)
            # mẩu 1–2 chữ cái ở mép dòng ("ẹ", "i h", "ái iu", "rA") hay là vụn của cảnh nền: phải đủ rõ mới giữ
            edge_ok = valid and c >= (50 if len(core) <= 2 else MIN_VI_EDGE_CONF)
            toks.append((w, c, valid, edge_ok, core))
        # cắt rác hai đầu dòng (ký hiệu, mảnh chữ của cảnh nền, chữ HUD như "HP 100/100", "x3 LIVE")
        while toks and not toks[0][3]:
            toks.pop(0)
        while toks and not toks[-1][3]:
            toks.pop()
        if not toks:
            continue
        valid_ratio = sum(t[2] for t in toks) / len(toks)
        conf = sum(t[1] for t in toks) / len(toks)
        text = " ".join(t[0] for t in toks)
        if valid_ratio < 0.75 or conf < MIN_VI_LINE_CONF:
            continue
        if len(toks) <= 3 and not any(c in _VI_MARKED for c in text.lower()):
            continue   # "MA", "Ca Lo": ngắn mà không có dấu tiếng Việt → nhiều khả năng là rác
        if len(toks) <= 2 and (min(t[1] for t in toks) < 80 or any(t[4].isupper() and len(t[4]) <= 3 for t in toks)):
            continue   # "LÍ", "LỊ I", "Là" mờ: dòng 1–2 từ phải rất rõ và không viết hoa toàn bộ
        words2 = sum(1 for t in toks if sum(c.isalpha() for c in t[4]) >= 2)
        if sum(c.isalpha() for c in text) < 4 or (len(toks) == 1 and min(toks[0][1], 100) < 88) or \
                (len(toks) >= 2 and words2 < 2):
            continue   # "cả", "đa", "và", "vận 4 Ä": mẩu chữ lẻ nhặt từ cảnh nền (đo trên GTA V thật)
        low = text.lower()
        if not any(c in _VI_UNIQUE for c in low) and sum(c in _VI_MARKED for c in low) < 2:
            continue   # câu tiếng Anh OCR tiếng Việt đọc lỗi ("not going to make ít."): bỏ ở đây, engine quét lại bằng OCR tiếng Anh
        out.append(text)
    return "\n".join(out)


def compare_key(s: str) -> str:
    """Khoá so sánh: chữ thường, bỏ dấu thanh (OCR hay đọc sai dấu), chỉ giữ chữ và số."""
    import unicodedata
    s = unicodedata.normalize("NFKD", s.lower()).replace("đ", "d")
    return "".join(c for c in s if c.isalnum() and not unicodedata.combining(c))


class TextStabilizer:
    """Chỉ cho chữ đi dịch khi đọc được giống nhau N lần liên tiếp (tránh dịch chữ đang chạy hiệu ứng)
    và chưa từng được đọc khi nó còn trên màn hình.

    Chống đọc lặp: nhớ từng dòng đã đọc kèm lần cuối còn thấy nó. Chữ đứng yên lâu mà OCR đọc chập chờn
    (thiếu dấu câu, sai một chữ, mất một dòng, gộp/tách dòng, nháy tắt chốc lát) vẫn bị coi là câu cũ.
    Chỉ khi câu đã biến mất quá `memory_seconds` rồi hiện lại thì mới đọc lại.
    """

    # Khi cần ≥ 2 lần giống nhau, chữ còn phải đứng yên tối thiểu chừng này giây: quét càng nhanh thì
    # 2 lần quét càng sát nhau, phụ đề kiểu "gõ chữ" (mỗi ~0,2 s thêm một từ) dễ bị coi là đứng yên
    # → đọc từng mẩu "We… We have… We have to…". Mốc thời gian giữ hành vi đúng ở mọi tốc độ quét.
    MIN_STABLE_SECONDS = 0.25

    def __init__(self, required: int = 2, memory_seconds: float = 8.0):
        self.required = required
        self.memory_seconds = memory_seconds
        self.reset()

    LINE_MATCH = 0.85      # hai lần đọc của cùng một dòng (khoá đã bỏ dấu) giống nhau chừng này là cùng dòng
    SIBLING_WAIT_SCANS = 2  # dòng đã sẵn sàng chờ thêm tối đa chừng này lần quét để đọc chung với dòng còn lại

    def reset(self):
        self._lines: list[list] = []           # dòng đang thấy: [khoá, số lần thấy liên tiếp, thấy từ lúc, lần quét cuối]
        self._scan = 0
        self._recent: list[list] = []          # [khoá, lần cuối thấy]

    def feed(self, text: str, now: float | None = None):
        """Xét "đứng yên" theo TỪNG DÒNG. Trước đây xét cả khối chữ: phụ đề dài 2 dòng mà OCR lúc đọc được
        cả 2 dòng, lúc rớt mất 1 dòng (cảnh nền sáng, chữ mờ) thì khối chữ đổi liên tục → không bao giờ
        "đứng yên" → cả câu dài bị bỏ qua không đọc. Giờ mỗi dòng tự đếm; rớt 1 lần quét vẫn giữ số đếm."""
        import time
        now = time.monotonic() if now is None else now
        self._scan += 1
        self._recent = [e for e in self._recent if now - e[1] <= self.memory_seconds]
        if len(normalize(text)) < 2:
            text = ""
        seen = [l.strip() for l in text.split("\n") if compare_key(l)]
        for pos, line in enumerate(seen):
            key = compare_key(line)
            e = self._match_line(key)
            if e is None:
                # [khoá, số lần thấy, thấy từ lúc, lần quét cuối, chữ, vị trí trên màn hình]
                self._lines.append([key, 1, now, self._scan, line, pos / max(1, len(seen) - 1)])
            else:
                e[0], e[1], e[3], e[4] = key, e[1] + 1, self._scan, line
                if len(seen) > 1:
                    e[5] = pos / (len(seen) - 1)
        # Dòng vắng quá 1 lần quét liền thì quên (phụ đề đã đổi); vắng đúng 1 lần (OCR rớt dòng) thì vẫn
        # tính là đang trên màn hình.
        self._lines = [e for e in self._lines if self._scan - e[3] <= 1]
        fresh = [e for e in self._lines if not self._refresh(e[0], now)]
        if not seen or not fresh:
            return None

        def ready(e):
            return e[1] >= self.required and (self.required < 2 or now - e[2] >= self.MIN_STABLE_SECONDS)
        ok = [e for e in fresh if ready(e)]
        if not ok:
            return None
        if len(ok) < len(fresh) and min(e[1] for e in ok) < self.required + self.SIBLING_WAIT_SCANS:
            return None   # dòng kia của cùng phụ đề sắp sẵn sàng: chờ chút để đọc liền một câu
        ok.sort(key=lambda e: e[5])             # đọc theo thứ tự trên → dưới
        self._recent += [[e[0], now] for e in ok]
        del self._recent[:-60]
        return "\n".join(e[4] for e in ok)

    def _match_line(self, key: str):
        best, best_sim = None, self.LINE_MATCH
        for e in self._lines:
            if e[3] == self._scan:
                continue   # đã ghép với dòng khác trong lần quét này
            sim = similarity(key, e[0])
            if sim >= best_sim:
                best, best_sim = e, sim
        return best

    def _refresh(self, key: str, now: float) -> bool:
        """Dòng có khớp câu đã đọc không (giống ≥ 75% hoặc chỉ sai 1 chữ, hoặc ghép/tách từ dòng đã đọc)."""
        matched, rest = [], key
        for e in self._recent:
            sim = similarity(key, e[0])
            edits = round((1 - sim) * max(len(key), len(e[0])))
            if sim >= 0.75 or (len(key) >= 3 and edits <= 1) or (len(key) >= 4 and key in e[0]):
                e[1] = now
                return True
            if len(e[0]) >= 4 and e[0] in rest:
                rest = rest.replace(e[0], "")
                matched.append(e)
        if not matched or len(rest) > max(2, len(key) // 5):
            return False
        for e in matched:
            e[1] = now
        return True


class TranslationCache:
    def __init__(self, capacity: int = 500):
        self._store: dict[str, str] = {}
        self._capacity = capacity
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            return self._store.get(normalize(key))

    def set(self, key: str, value: str):
        with self._lock:
            k = normalize(key)
            self._store.pop(k, None)
            self._store[k] = value
            while len(self._store) > self._capacity:
                self._store.pop(next(iter(self._store)))
