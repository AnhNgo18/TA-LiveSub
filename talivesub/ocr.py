"""Quét chữ bằng RapidOCR (PaddleOCR chạy trên onnxruntime, không cần mạng).

Model PP-OCRv6 đi kèm thư viện đọc được tiếng Anh, Nhật, Trung giản thể và phồn thể.
Tiếng Hàn dùng model PP-OCRv5 riêng (13 MB), tự tải lần đầu vào thư mục dữ liệu.
Tiếng Việt (chế độ Đọc sub) dùng Tesseract gói sẵn trong app (xem tess.py): RapidOCR thiếu chữ có dấu,
còn Windows không có gói OCR tiếng Việt.
"""
import os
import threading
from pathlib import Path

import numpy as np

from .tess import TesseractOCR

CJK = {"ja", "zh-Hans", "zh-Hant", "ko"}
OCR_THREADS = max(2, min(4, (os.cpu_count() or 4) // 3))


class OCRUnavailable(Exception):
    pass


VI_OCR_HELP = ("Thiếu bộ đọc chữ tiếng Việt (thư mục \"tesseract\" cạnh TA-LiveSub.exe). "
               "Hãy cài lại TA-LiveSub bằng file Setup.")


class VietnameseOCR:
    """OCR tiếng Việt có dấu, chạy offline, không cần cài gì thêm trên máy."""

    def __init__(self):
        self._tess = TesseractOCR("vie")

    def available(self) -> bool:
        return self._tess.available()

    def recognize(self, bgra: np.ndarray, centered: bool = False) -> str:
        if not self.available():
            raise OCRUnavailable(VI_OCR_HELP)
        return self._tess.recognize(bgra, centered)

    @property
    def last_text_words(self) -> int:
        """Số từ đọc rõ ở lần quét trước, kể cả từ không phải tiếng Việt."""
        return self._tess.last_text_words


class OCREngine:
    def __init__(self, model_dir: Path | None = None, use_dml: bool = False, threads: int = OCR_THREADS):
        self.model_dir = model_dir
        self.use_dml = use_dml        # TA-LiveSub Server: quét trên card đồ hoạ (onnxruntime-directml)
        self.threads = threads
        self._engines: dict[str, object] = {}
        self._lock = threading.Lock()
        self.vietnamese = VietnameseOCR()

    def _engine(self, lang: str):
        key = "ko" if lang == "ko" else "default"
        if key not in self._engines:
            from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
            params = {"Global.log_level": "error", "Global.use_cls": False,   # phụ đề không bị xoay
                      # Mặc định RapidOCR phóng cạnh NGẮN lên 736 px: dải phụ đề 1536×162 thành ~7000×736,
                      # bước dò chữ mất ~0,85 s và chiếm ~9 nhân CPU mỗi lần quét → CPU luôn 90–100%,
                      # giọng đọc bị giật. Giới hạn cạnh DÀI 960 px: ~0,1 s, đọc đúng như cũ (đã thử en/ja/zh, 22 px, 4K).
                      "Det.limit_side_len": 960, "Det.limit_type": "max",
                      # Chừa CPU cho giọng đọc + model dịch.
                      "EngineConfig.onnxruntime.intra_op_num_threads": self.threads,
                      "EngineConfig.onnxruntime.inter_op_num_threads": 1}
            if self.use_dml:
                params["EngineConfig.onnxruntime.use_dml"] = True
            if key == "ko":
                params.update({"Rec.lang_type": LangRec.KOREAN, "Rec.ocr_version": OCRVersion.PPOCRV5,
                               "Rec.model_type": ModelType.MOBILE})
                if self.model_dir:
                    self.model_dir.mkdir(parents=True, exist_ok=True)
                    params["Global.model_root_dir"] = str(self.model_dir)
            self._engines[key] = RapidOCR(params=params)
        return self._engines[key]

    @staticmethod
    def _crop(frame: np.ndarray, roi):
        h, w = frame.shape[:2]
        x, y, rw, rh = roi
        x0, y0 = int(max(0, x) * w), int(max(0, y) * h)
        x1, y1 = int(min(1, x + rw) * w), int(min(1, y + rh) * h)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return None
        return frame[y0:y1, x0:x1]

    def recognize_vietnamese(self, frame: np.ndarray, roi, centered: bool = False) -> str:
        """Phụ đề tiếng Việt (Đọc sub) bằng Tesseract gói sẵn."""
        crop = self._crop(frame, roi)
        return "" if crop is None else self.vietnamese.recognize(crop.copy(), centered)

    def detect_subtitles(self, frame: np.ndarray):
        """Chỉ DÒ vị trí dòng chữ (không đọc) ở nửa dưới khung hình → khung phụ đề chuẩn hoá (xem autoroi)."""
        from .autoroi import subtitle_boxes
        crop, step, y0 = self.prep_detect(frame)
        boxes = self.detect_boxes(crop)
        if boxes is None:
            return []
        h, w = frame.shape[:2]
        return subtitle_boxes(np.asarray(boxes) * step, w, h, y0)

    @staticmethod
    def prep_detect(frame: np.ndarray):
        """Phần dưới khung hình (RGB, đã thu nhỏ) để dò chữ → (ảnh, hệ số thu nhỏ, dòng bắt đầu)."""
        from .autoroi import SEARCH_TOP
        h, w = frame.shape[:2]
        y0 = int(h * SEARCH_TOP)
        step = 2 if w > 1600 else 1                   # 1080p trở lên: thu nhỏ một nửa, chữ phụ đề vẫn đủ to
        return np.ascontiguousarray(frame[y0::step, ::step, 2::-1]), step, y0

    def detect_boxes(self, crop: np.ndarray):
        """Dò khung dòng chữ trên ảnh RGB (không đọc chữ)."""
        with self._lock:
            out = self._engine("default")(crop, use_det=True, use_cls=False, use_rec=False)
        return getattr(out, "boxes", None)

    def prep_recognize(self, frame: np.ndarray, roi):
        """Vùng quét → ảnh RGB sẵn sàng để đọc chữ (None nếu vùng quá nhỏ)."""
        crop = self._crop(frame, roi)
        if crop is None:
            return None
        crop = crop[:, :, 2::-1]                     # BGRA → RGB
        if crop.shape[1] > 1600:                     # màn 2K/4K: thu nhỏ cho nhanh, chữ phụ đề vẫn đủ to
            crop = crop[::2, ::2]
        return np.ascontiguousarray(crop)

    def recognize(self, frame: np.ndarray, roi, lang: str, centered: bool = False) -> str:
        """frame: BGRA (cao, rộng, 4); roi: (x, y, w, h) 0..1 tính từ góc trên-trái.
        centered=True (vùng quét tự động): bỏ mảnh chữ lệch hẳn sang một bên (menu/nút bấm lọt vào mép vùng)."""
        crop = self.prep_recognize(frame, roi)
        return "" if crop is None else self.recognize_rgb(crop, lang, centered)

    def recognize_rgb(self, crop: np.ndarray, lang: str, centered: bool = False) -> str:
        """Đọc chữ trên ảnh RGB đã cắt sẵn (TA-LiveSub Server nhận ảnh này từ app)."""
        with self._lock:
            # Ghi rõ cả 3 bước: RapidOCR NHỚ lựa chọn của lần gọi trước — sau lần chỉ dò vị trí (detect_subtitles,
            # use_rec=False) mà không ghi rõ thì các lần đọc sau trả về rỗng.
            result = self._engine(lang)(crop, use_det=True, use_cls=False, use_rec=True)
        boxes, texts = getattr(result, "boxes", None), getattr(result, "txts", None)
        if not texts:
            return ""
        if centered and boxes is not None:
            from .tess import CENTER_TOLERANCE
            w = crop.shape[1]
            keep = [i for i, b in enumerate(boxes) if abs(float(np.asarray(b)[:, 0].mean()) / w - 0.5) <= CENTER_TOLERANCE + 0.1
                    or (float(np.asarray(b)[:, 0].min()) < 0.4 * w and float(np.asarray(b)[:, 0].max()) > 0.6 * w)]
            boxes, texts = [boxes[i] for i in keep], [texts[i] for i in keep]
            if not texts:
                return ""
        return join_lines(boxes, texts, lang in CJK)   # mỗi dòng phụ đề một dòng (để tách được "Tên:")


def join_lines(boxes, texts, cjk: bool) -> str:
    """Xếp các mảnh chữ theo dòng (trên → dưới, trái → phải) rồi ghép lại."""
    items = []
    for box, text in zip(boxes, texts):
        b = np.asarray(box)
        items.append((b[:, 1].mean(), b[:, 0].min(), b[:, 1].max() - b[:, 1].min(), text.strip()))
    items.sort(key=lambda t: (t[0], t[1]))
    lines: list[list] = []
    for cy, cx, hgt, text in items:
        if lines and abs(lines[-1][0] - cy) < max(hgt, 1) * 0.6:
            lines[-1][1].append((cx, text))
        else:
            lines.append([cy, [(cx, text)]])
    sep = "" if cjk else " "
    out = [sep.join(t for _, t in sorted(parts)) for _, parts in lines]
    return "\n".join(t for t in out if t)
