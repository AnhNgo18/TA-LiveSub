r"""OCR tiếng Việt gói sẵn trong app: Tesseract 5 (LSTM, qua gói tesserocr) + vie.traineddata.

Windows không có OCR tiếng Việt (Windows.Media.Ocr chỉ có ~35 ngôn ngữ, không có vi), và model
PP-OCRv6 của RapidOCR thiếu phần lớn chữ có dấu (ể, ợ, ậ...). Gói tesserocr đã chứa sẵn thư viện
Tesseract; build.bat tải thêm tessdata\vie.traineddata và PyInstaller gói cả vào app → máy khác cài là dùng.
Engine tạo một lần rồi dùng lại; mỗi lần đọc một dòng phụ đề ~50 ms.
"""
import sys
import threading
from pathlib import Path

import numpy as np

CENTER_TOLERANCE = 0.2   # vùng quét tự động: tâm dòng chữ lệch khỏi giữa vùng quá chừng này (theo bề rộng) thì bỏ
MIN_WORD_CONF = 10.0      # bỏ từ Tesseract gần như chắc chắn đọc sai (thường là mảnh rác của cảnh nền)


def tessdata_dir() -> Path | None:
    """Thư mục chứa vie.traineddata: trong app đóng gói hoặc tools\\tessdata khi chạy từ mã nguồn."""
    cands = []
    if getattr(sys, "frozen", False):
        cands.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "tessdata")
    cands.append(Path(__file__).resolve().parent.parent / "tools" / "tessdata")
    for c in cands:
        if (c / "vie.traineddata").exists():
            return c
    return None


# Tesseract hay đọc "đ" thành "d" ở cỡ chữ phụ đề. Chỉ sửa những chữ KHÔNG có trong tiếng Việt
# (hoặc rất hiếm gặp trong lời thoại) nên không làm sai chữ đúng.
_D_FIX = {"dến": "đến", "dể": "để", "dã": "đã", "dợi": "đợi", "dánh": "đánh", "dộng": "động", "dang": "đang",
          "dược": "được", "dúng": "đúng", "dứng": "đứng", "dấy": "đấy", "dó": "đó",
          "dều": "đều", "dặc": "đặc", "dịnh": "định"}   # không sửa "dừng", "dời", "dường"…: là chữ thật


def fix_common_ocr(text: str) -> str:
    import re
    def fix(m):
        w = m.group(0)
        v = _D_FIX.get(w.lower())
        if not v:
            return w
        return v[0].upper() + v[1:] if w[0].isupper() else v
    return re.sub(r"\w+", fix, text)


class TesseractOCR:
    def __init__(self, lang: str = "vie"):
        self.lang = lang
        self._api = None
        self._checked = False
        self._lock = threading.Lock()
        self.error = ""
        self.last_line_centers: list[float] = []
        self.last_text_words = 0

    def available(self) -> bool:
        if not self._checked:
            self._checked = True
            try:
                self._load()
            except Exception as e:   # noqa: BLE001
                self.error = str(e)
                self._api = None
        return self._api is not None

    def _load(self):
        import tesserocr
        d = tessdata_dir()
        if d is None:
            raise FileNotFoundError("Thiếu tessdata\\vie.traineddata.")
        api = tesserocr.PyTessBaseAPI(path=str(d), lang=self.lang, psm=tesserocr.PSM.SINGLE_BLOCK)
        api.SetVariable("debug_file", "NUL")
        self._api = api

    @staticmethod
    def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
        out = mask.copy()
        for _ in range(r):
            m = out.copy()
            m[1:, :] |= out[:-1, :]
            m[:-1, :] |= out[1:, :]
            m[:, 1:] |= out[:, :-1]
            m[:, :-1] |= out[:, 1:]
            out = m
        return out

    @staticmethod
    def _line_height(text: np.ndarray) -> float:
        """Chiều cao dòng chữ cao nhất (theo các dải hàng có điểm chữ)."""
        rows = text.sum(axis=1) > max(2, text.shape[1] // 400)
        runs, n = [], 0
        for v in rows:
            if v:
                n += 1
            elif n:
                runs.append(n)
                n = 0
        if n:
            runs.append(n)
        runs = [r for r in runs if r >= 4]
        return float(max(runs)) if runs else 0.0

    @staticmethod
    def _white_text(b, g, r):
        """Mặt nạ chữ TRẮNG (đủ 3 kênh màu đều rất sáng). Nền sáng của game (cát, đường bê tông, tường vàng)
        tuy sáng nhưng ngả màu: kênh xanh dương thấp hơn hẳn → không lẫn với chữ. Trước đây chỉ xét độ
        sáng nên ở cảnh sa mạc (GTA V) cả nền bị coi là chữ → OCR ra toàn ký tự rác, không đọc câu nào.
        Trả None nếu phụ đề không phải chữ trắng (vd. chữ vàng) → dùng cách cũ."""
        mn = np.minimum(np.minimum(b, g), r)
        mx = np.maximum(np.maximum(b, g), r)
        top = float(np.percentile(mn, 99.8))
        if top < 225:
            return None
        white = (mn >= max(200.0, top - 30.0)) & (mx - mn <= 40)
        frac = white.mean()
        if white.sum() < 40 or frac > 0.3:
            return None
        return white

    @classmethod
    def prepare(cls, bgra: np.ndarray) -> np.ndarray:
        """Ảnh phụ đề (chữ sáng viền tối trên nền game) → ảnh xám chữ đen nền trắng cho Tesseract."""
        b = bgra[:, :, 0].astype(np.float32)
        g = bgra[:, :, 1].astype(np.float32)
        r = bgra[:, :, 2].astype(np.float32)
        gray = 0.114 * b + 0.587 * g + 0.299 * r
        text = cls._white_text(b, g, r)
        thr = 0.0
        if text is None:
            # Chữ phụ đề gần như luôn trắng/vàng nhạt: phần sáng nhất của vùng phụ đề.
            thr = max(170.0, float(np.percentile(gray, 99.5)) * 0.8)
            text = gray >= thr
        if thr and text.mean() > 0.5:          # phụ đề chữ tối trên nền sáng (hiếm): đảo lại
            text = gray < (255 - thr)
            out = np.where(cls._dilate(text, 1), gray, 255.0).astype(np.uint8)
        else:
            # Phụ đề game thường có viền/bóng đen: chỉ giữ phần sáng nằm sát viền tối,
            # bỏ các mảng sáng của cảnh nền (bầu trời, đèn, hiệu ứng...).
            near_dark = cls._dilate(gray <= 70, max(2, bgra.shape[0] // 60 + 2))
            if text.any() and (text & near_dark).sum() >= 0.6 * text.sum():
                text &= near_dark
            if not thr:
                # Chữ trắng: độ đậm theo "độ trắng" (kênh màu thấp nhất) → nét chữ đen mượt, viền + nền cát
                # sát chữ thành trắng. Đo trên phụ đề GTA V thật: sai 3,2% ký tự (đảo xám: 5,5%).
                mn = np.minimum(np.minimum(b, g), r)
                ink = np.clip(255.0 - (mn - 120.0) * (255.0 / 135.0), 0, 255)
                out = np.where(cls._dilate(text, 1), ink, 255.0).astype(np.uint8)
            else:
                # Giữ nét mượt: ảnh xám đảo màu (chữ trắng → đen, viền đen → trắng), xoá phần nền còn lại.
                out = np.where(cls._dilate(text, 1), 255.0 - gray, 255.0).astype(np.uint8)
        # Tesseract đọc dấu tiếng Việt chuẩn nhất khi mỗi dòng chữ cao ~60 px: phóng to mượt nếu chữ nhỏ.
        line_h = cls._line_height(text)
        if line_h:
            scale = min(3.0, 60.0 / line_h)
            if scale > 1.15:
                import cv2
                out = cv2.resize(out, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        return np.pad(out, 16, constant_values=255)

    def recognize(self, bgra: np.ndarray, centered: bool = False) -> str:
        """centered=True (vùng quét tự động, căn giữa phụ đề): bỏ dòng chữ lệch hẳn sang một bên —
        thường là thanh menu/nút bấm của game lọt vào mép vùng quét ("Chọn Q E · Social Club · Ẩn Menu")."""
        if not self.available():
            raise RuntimeError(self.error or "OCR tiếng Việt chưa sẵn sàng.")
        from .textutil import clean_vietnamese_lines
        words = self.recognize_words(bgra)
        if centered:
            words = [ws for ws, c in zip(words, self.last_line_centers) if abs(c - 0.5) <= CENTER_TOLERANCE]
        # Số từ đọc rõ (kể cả không phải tiếng Việt): Đọc sub dùng để biết khi nào màn hình có câu tiếng Anh.
        self.last_text_words = sum(1 for ws in words for w, c in ws if c >= 40 and sum(ch.isalpha() for ch in w) >= 2)
        from .vifix import fix_tones   # dấu hỏi/sắc… OCR đọc nhầm → sửa theo cụm từ + tần suất chữ
        return fix_tones(fix_common_ocr(clean_vietnamese_lines(words)))

    def recognize_words(self, bgra: np.ndarray) -> list[list[tuple[str, float]]]:
        """Từng dòng → [(từ, độ tin cậy 0..100)] như Tesseract đọc được (chưa lọc rác)."""
        if not self.available():
            raise RuntimeError(self.error or "OCR tiếng Việt chưa sẵn sàng.")
        from tesserocr import RIL, iterate_level
        img = np.ascontiguousarray(self.prepare(bgra))
        h, w = img.shape
        lines: list[list[tuple[str, float]]] = []
        spans: list[list[int]] = []       # mép trái/phải của từng dòng (để biết dòng có nằm giữa không)
        with self._lock:
            api = self._api
            api.SetImageBytes(img.tobytes(), w, h, 1, w)
            api.SetSourceResolution(300)
            api.Recognize()
            it = api.GetIterator()
            if it is None:
                return []
            for r in iterate_level(it, RIL.WORD):
                try:   # khung không có chữ: tesserocr ném "No text returned" thay vì trả chuỗi rỗng
                    word = (r.GetUTF8Text(RIL.WORD) or "").strip()
                except RuntimeError:
                    continue
                if not lines or r.IsAtBeginningOf(RIL.TEXTLINE):
                    lines.append([])
                    spans.append([w, 0])
                if word:
                    lines[-1].append((word, float(r.Confidence(RIL.WORD))))
                    box = r.BoundingBox(RIL.WORD)
                    if box:
                        spans[-1][0] = min(spans[-1][0], box[0])
                        spans[-1][1] = max(spans[-1][1], box[2])
        keep = [i for i, ws in enumerate(lines) if ws]
        self.last_line_centers = [(spans[i][0] + spans[i][1]) / 2 / w for i in keep]
        return [lines[i] for i in keep]
