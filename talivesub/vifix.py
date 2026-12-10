"""Sửa dấu thanh tiếng Việt mà OCR hay đọc nhầm (chế độ Đọc sub).

Trên chữ cỡ phụ đề, dấu hỏi chỉ cao 3–4 điểm ảnh: Tesseract hay đọc "chỉ" thành "chí", "phải" thành "phái",
"để" thành "đế", "và" thành "vả"… → giọng đọc nghe như ngọng. Đã thử model Tesseract khác, phóng to hơn,
RapidOCR (tiếng Việt chỉ đúng 35–46%): không cách nào tốt hơn. Nên sửa SAU khi đọc, theo ngôn ngữ:

1. Cụm từ quen (COMPOUNDS) có ưu tiên cao nhất: giữ "cẩn thận", "ý chí"; sửa "có thế" → "có thể"…
2. Chữ không có trong tiếng Việt ("trới", "nính") → đổi sang dấu thanh phổ biến nhất của chữ đó.
3. Hai dấu hay bị nhầm (sắc/hỏi, huyền/hỏi…) → chỉ đổi khi chữ kia phổ biến hơn ít nhất RATIO lần
   trong phụ đề phim ("chỉ" gấp 12 lần "chí"); cặp ngang nhau như "thế"/"thể" thì giữ nguyên.

Đo trên 26 phụ đề GTA V thật (sa mạc, đường sáng): xem ghi chú trong lịch sử sửa đổi.
Tần suất từ: resources/vi_freq.txt — FrequencyWords (Hermit Dave), dữ liệu OpenSubtitles 2018, CC BY-SA 4.0.
"""
import re
import unicodedata

RATIO = 8            # chữ thay thế phải phổ biến hơn ít nhất chừng này lần
MIN_FREQ = 500       # …và không phải chữ hiếm
_TONES = {"̀": "huyền", "́": "sắc", "̃": "ngã", "̉": "hỏi", "̣": "nặng"}
# Chỉ những chiều OCR THẬT SỰ hay nhầm (đo trên GTA V): đọc ra dấu X mà thật ra là dấu Y → {Y: tỉ lệ cần}.
# Không xét chiều ngược lại ("thề"→"thể", "đảng"→"đáng" là sửa sai) và chữ không dấu ("ca"/"cả", "tư"/"từ").
CONFUSE = {"sắc": {"hỏi": RATIO}, "hỏi": {"huyền": RATIO}, "ngã": {"huyền": 22}}

# Cụm từ hai âm tiết hay gặp trong lời thoại, chứa chữ dễ bị đọc nhầm dấu (tự soạn).
_COMPOUND_TEXT = """
cẩn thận ý chí chí mạng chí khí chí hướng đồng chí tạp chí báo chí phe phái phái đoàn phái viên trường phái
hoàng đế đế chế đế quốc thượng đế tử tế tử vong tử thần sinh tử tự tử hoàng tử phần tử nguyên tử điện tử
cá nhân con cá cá cược cá độ cá mập đánh cá ăn cá câu cá bắt cá mua cá
có thể không thể cơ thể thể hiện thể thao cụ thể tập thể toàn thể thể loại thể chất thể lực có lẽ
chính phủ bao phủ che phủ phủ nhận
an ninh trời ơi ông trời bầu trời trời đất chân trời
chỉ huy chỉ thị chỉ đạo chỉ định chỉ số địa chỉ chỉ cần chỉ là chỉ có chỉ mới chỉ muốn chỉ để
trả lời trả tiền trả thù trả giá trả lại chi trả
sẵn sàng bàn giao giao dịch
cảnh sát cảnh báo cảnh giác hoàn cảnh phong cảnh cảnh vệ
sát thủ đối thủ thủ lĩnh thủ đô thủ tục ra tay cao thủ
nhiệm vụ nguy hiểm hiểu biết hiểu rõ tìm hiểu
bảo vệ bảo đảm đảm bảo bảo hiểm báo động báo cáo thông báo cảnh báo
kẻ thù kẻ địch kẻ trộm kể cả kể chuyện
để ý để lại để xem
phải không phải rồi phải làm phải đi
nhà tù tù nhân ngồi tù nhà tù
giờ đây bây giờ bao giờ giờ thì lúc nào
hỏi han câu hỏi
cửa hàng cửa sổ mở cửa ngân hàng
mấu chốt chủ chốt
ẩn nấp ẩn náu
đội trưởng đặc nhiệm
nhàn rỗi rảnh rỗi rỗi rãi trực thăng thăng chức ngã tư thứ tư tư nhân tư thế đầu tư
mật mã mã số mã hoá gian trá dối trá trá hình nhí nhảnh một mớ mớ hỗn
giở trò giở giọng băng đảng đảng phái bị hoãn hoãn lại lời thề xin thề
chở hàng chở khách xe chở chở người cứu hoả hoả hoạn
"""


def _build_compounds(text: str) -> set[str]:
    """Mỗi dòng gồm nhiều cụm 2 âm tiết viết liền nhau → tách thành từng cặp."""
    out = set()
    for line in text.strip().splitlines():
        w = line.split()
        for i in range(0, len(w) - 1, 2):
            out.add(f"{w[i]} {w[i + 1]}")
    return out


COMPOUNDS = _build_compounds(_COMPOUND_TEXT)

_FREQ: dict[str, int] | None = None            # "chi/hỏi" → số lần gặp (gộp mọi kiểu bỏ dấu: "hoả" = "hỏa")
_BY_BASE: dict[str, list[tuple[int, str, str]]] = {}   # "chi" → [(số lần, dấu thanh, cách viết hay gặp nhất)]
_COMPOUND_KEYS: set[str] = set()


def tone_of(syl: str) -> tuple[str, str]:
    """"chỉ" → ("chi", "hỏi") — phần chữ (giữ dấu mũ/móc, đ) và dấu thanh."""
    d = unicodedata.normalize("NFD", syl.lower())
    tone = next((_TONES[c] for c in d if c in _TONES), "ngang")
    return unicodedata.normalize("NFC", "".join(c for c in d if c not in _TONES)), tone


def _key(w: str) -> str:
    base, tone = tone_of(w)
    return f"{base}/{tone}"


def _load():
    global _FREQ
    if _FREQ is not None:
        return
    _FREQ = {}
    spell: dict[str, tuple[int, str]] = {}
    try:
        from . import resources
        for line in resources.path("vi_freq.txt").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                w = unicodedata.normalize("NFC", parts[0].lower())
                k, n = _key(w), int(parts[1])
                _FREQ[k] = _FREQ.get(k, 0) + n
                if n > spell.get(k, (0, ""))[0]:
                    spell[k] = (n, w)
    except OSError:
        return
    for k, f in _FREQ.items():
        base, tone = k.split("/")
        _BY_BASE.setdefault(base, []).append((f, tone, spell[k][1]))
    for v in _BY_BASE.values():
        v.sort(reverse=True)
    _COMPOUND_KEYS.update(" ".join(_key(x) for x in c.split()) for c in COMPOUNDS)


def _in_compound(k: str, lk: str, rk: str) -> bool:
    return (lk and f"{lk} {k}" in _COMPOUND_KEYS) or (rk and f"{k} {rk}" in _COMPOUND_KEYS)


def _pick(w: str, left: str, right: str) -> str:
    """w, left, right: chữ thường. Trả chữ nên dùng."""
    k = _key(w)
    lk, rk = (_key(left) if left else ""), (_key(right) if right else "")
    if _in_compound(k, lk, rk):
        return w                                         # đã là cụm từ đúng ("cẩn thận")
    base, tone = tone_of(w)
    variants = _BY_BASE.get(base, [])
    for _, t, sp in variants:                            # đổi dấu thì thành cụm từ quen ("có thế" → "có thể")
        if t != tone and _in_compound(f"{base}/{t}", lk, rk):
            return sp
    f0 = _FREQ.get(k, 0)
    if f0 == 0:                                          # không có trong tiếng Việt ("trới", "nính")
        return variants[0][2] if variants and variants[0][0] >= 50 else w
    best, bf = w, f0
    for f, t, sp in variants:
        need = CONFUSE.get(tone, {}).get(t)
        if need and f >= max(need * f0, MIN_FREQ) and f > bf:
            best, bf = sp, f
    return best


def fix_tones(text: str) -> str:
    _load()
    if not _FREQ:
        return text
    out_lines = []
    for line in text.split("\n"):
        toks = list(re.finditer(r"\w+", line))
        low = [unicodedata.normalize("NFC", m.group(0).lower()) for m in toks]
        new = list(low)
        for i, m in enumerate(toks):
            word = m.group(0)
            if word.isupper() and len(word) > 1 or any(ch.isdigit() for ch in word):
                continue                                 # "UD", "HP", số: giữ nguyên
            new[i] = _pick(low[i], new[i - 1] if i else "", low[i + 1] if i + 1 < len(low) else "")
        pieces, pos = [], 0
        for i, m in enumerate(toks):
            pieces.append(line[pos:m.start()])
            w = m.group(0)
            c = new[i] if new[i] != low[i] else w
            if c is not w and w[:1].isupper():
                c = c[:1].upper() + c[1:]
            pieces.append(c)
            pos = m.end()
        pieces.append(line[pos:])
        out_lines.append("".join(pieces))
    return "\n".join(out_lines)
