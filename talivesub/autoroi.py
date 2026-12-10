"""Tự dò vùng phụ đề (vùng quét màu vàng tự di chuyển tới chỗ game hiện phụ đề).

Cách làm: cứ ~1,5 giây chạy bước DÒ CHỮ (không đọc chữ, rất nhẹ) của RapidOCR trên nửa dưới màn hình,
giữ các dòng chữ giống phụ đề: nằm giữa màn hình theo chiều ngang, đủ rộng, cao vừa cỡ chữ phụ đề.
Chữ HUD (bản đồ nhỏ góc trái, đồng hồ góc phải, tiền…) nằm lệch ra mép nên bị loại.
Vùng quét = bao quanh các dòng phụ đề thấy trong ~5 phút gần nhất, chừa chỗ cho phụ đề 2–3 dòng.
"""
import time

import numpy as np

SEARCH_TOP = 0.45          # chỉ tìm phụ đề ở phần màn hình dưới mốc này (0 = mép trên)
PERIOD_S = 1.5             # bao lâu dò một lần khi chưa tìm thấy phụ đề
PERIOD_FOUND_S = 4.0       # đã tìm thấy: dò thưa hơn cho nhẹ máy (vẫn theo kịp nếu game đổi chỗ phụ đề)
MEMORY_S = 300             # nhớ vị trí phụ đề đã thấy trong chừng này giây (vùng quét không nhảy liên tục)
MIN_HITS = 2               # cần thấy phụ đề ở ≥ 2 lần dò khác nhau mới dời vùng quét
DEFAULT_ROI = [0.15, 0.78, 0.70, 0.20]   # khi chưa thấy phụ đề nào: dải giữa-dưới màn hình


def subtitle_boxes(boxes, frame_w: int, frame_h: int, y_offset: int):
    """Lọc các khung chữ (toạ độ pixel trong ảnh đã cắt từ y_offset) → [(x0, y0, x1, y1)] chuẩn hoá 0..1
    trông giống một dòng phụ đề."""
    out = []
    for b in boxes if boxes is not None else []:
        b = np.asarray(b, dtype=np.float32)
        x0, x1 = b[:, 0].min() / frame_w, b[:, 0].max() / frame_w
        y0, y1 = (b[:, 1].min() + y_offset) / frame_h, (b[:, 1].max() + y_offset) / frame_h
        w, h = x1 - x0, y1 - y0
        if not (0.012 <= h <= 0.08):            # cỡ chữ phụ đề: ~13–86 px ở màn 1080p
            continue
        if w < 0.05 or w * frame_w < 3 * h * frame_h:   # dòng chữ phải dài, không phải biểu tượng lẻ
            continue
        cx = (x0 + x1) / 2
        if abs(cx - 0.5) > 0.12 and not (x0 < 0.45 and x1 > 0.55):   # phụ đề căn giữa màn hình
            continue
        out.append((x0, y0, x1, y1))
    return out


class SubtitleLocator:
    def __init__(self):
        self.hits: list[tuple[float, tuple]] = []   # (lúc thấy, khung)
        self.roi: list[float] | None = None
        self._last = 0.0

    def reset(self):
        self.hits.clear()
        self.roi = None
        self._last = 0.0

    def seed(self, boxes, now: float | None = None):
        """Người dùng vừa bấm phím tắt "đặt vùng quét theo phụ đề đang hiện": quên chỗ cũ, lấy luôn chỗ này."""
        now = time.monotonic() if now is None else now
        self.hits = [(now - 0.01, b) for b in boxes] + [(now, b) for b in boxes]
        self.roi = self._fit(boxes)
        self._last = now
        return self.roi

    def due(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        return now - self._last >= (PERIOD_FOUND_S if self.roi else PERIOD_S)

    def feed(self, boxes, now: float | None = None):
        """boxes: khung phụ đề chuẩn hoá của MỘT lần dò. Trả vùng quét mới nếu cần dời, ngược lại None."""
        now = time.monotonic() if now is None else now
        self._last = now
        self.hits = [(t, b) for t, b in self.hits if now - t <= MEMORY_S]
        self.hits += [(now, b) for b in boxes]
        del self.hits[:-300]
        if len({round(t, 2) for t, _ in self.hits}) < MIN_HITS:
            return None
        roi = self._fit([b for _, b in self.hits])
        if self.roi is None or max(abs(a - b) for a, b in zip(roi, self.roi)) > 0.012:
            self.roi = roi
            return roi
        return None

    @staticmethod
    def _fit(boxes):
        a = np.array(boxes, dtype=np.float32)
        lh = float(np.median(a[:, 3] - a[:, 1]))
        bottom = min(1.0, float(np.percentile(a[:, 3], 95)) + 0.6 * lh)
        top = float(np.percentile(a[:, 1], 5)) - 0.6 * lh
        top = max(0.0, min(top, bottom - 3.2 * lh))     # luôn đủ chỗ cho phụ đề 2 dòng
        half = max(0.5 - float(np.percentile(a[:, 0], 5)), float(np.percentile(a[:, 2], 95)) - 0.5) + 0.05
        half = min(max(half, 0.30), 0.46)               # chừa chỗ cho câu dài hơn những câu đã thấy
        return [round(0.5 - half, 4), round(top, 4), round(2 * half, 4), round(bottom - top, 4)]
