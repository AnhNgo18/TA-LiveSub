"""Thành phần giao diện kiểu iOS: công tắc gạt, nút phân đoạn, thẻ nhóm; khung xem trước có vùng vàng;
khung phụ đề nổi."""
from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer,
                            Property, Signal)
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                               QLabel, QPushButton, QSizeGrip, QSizePolicy, QVBoxLayout, QWidget)

from . import theme


# ======================================================================= iOS controls

class ToggleSwitch(QAbstractButton):
    """Công tắc gạt kiểu iOS (xanh lá khi bật), có hiệu ứng trượt."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self):
        return QSize(51, 31)

    def _get(self):
        return self._pos

    def _set(self, v):
        self._pos = v
        self.update()

    knob = Property(float, _get, _set)

    def _animate(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setChecked(self, on):   # đặt từ code: không cần hiệu ứng
        super().setChecked(on)
        self._anim.stop()
        self._pos = 1.0 if on else 0.0
        self.update()

    def paintEvent(self, _):
        p = theme.current()
        g = QPainter(self)
        g.setRenderHint(QPainter.Antialiasing)
        w, h = 51, 31
        g.translate((self.width() - w) / 2, (self.height() - h) / 2)
        off, on = QColor(p.switch_off), QColor(p.green)
        t = self._pos
        track = QColor(int(off.red() + (on.red() - off.red()) * t), int(off.green() + (on.green() - off.green()) * t),
                       int(off.blue() + (on.blue() - off.blue()) * t))
        if not self.isEnabled():
            track.setAlpha(110)
        g.setPen(Qt.NoPen)
        g.setBrush(track)
        g.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        x = 2 + t * (w - h)
        g.setBrush(QColor(0, 0, 0, 30))
        g.drawEllipse(QRectF(x, 3, h - 4, h - 4))
        g.setBrush(QColor("white"))
        g.drawEllipse(QRectF(x, 2, h - 4, h - 4))


class SegmentedControl(QWidget):
    """Nút phân đoạn kiểu iOS. items: [(nhãn, giá trị)]."""
    changed = Signal(object)

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.setObjectName("segmented")
        self._values = [v for _, v in items]
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        for i, (label, _) in enumerate(items):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("segment")
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self._group.addButton(b, i)
            lay.addWidget(b)
        self._group.idClicked.connect(lambda i: self.changed.emit(self._values[i]))
        self.restyle()

    def restyle(self):
        p = theme.current()
        self.setStyleSheet(f"""
            QWidget#segmented {{ background: {p.segment_bg}; border-radius: 9px; }}
            QPushButton#segment {{ background: transparent; color: {p.text}; border: none; border-radius: 7px;
                                   padding: 5px 8px; font-weight: 500; }}
            QPushButton#segment:checked {{ background: {p.segment_on}; font-weight: 600;
                                           border: 1px solid rgba(0,0,0,0.06); }}
        """)
        self.setAttribute(Qt.WA_StyledBackground, True)

    def set_value(self, value):
        if value in self._values:
            self._group.button(self._values.index(value)).setChecked(True)

    def value(self):
        i = self._group.checkedId()
        return self._values[i] if i >= 0 else None


class Card(QFrame):
    """Thẻ nhóm kiểu "inset grouped" của iOS: các dòng cách nhau bằng đường kẻ mảnh."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.rows: list[QFrame] = []

    def add_row(self, label: str | None, widget: QWidget | None = None, stacked=False) -> QFrame:
        """Một dòng: nhãn bên trái, điều khiển bên phải (stacked=True: điều khiển xuống dòng dưới)."""
        row = QFrame()
        row.setObjectName("row")
        box = QVBoxLayout(row) if stacked else QHBoxLayout(row)
        box.setContentsMargins(16, 9, 16, 9)
        box.setSpacing(6 if stacked else 12)
        if label:
            lbl = QLabel(label)
            lbl.setObjectName("rowLabel")
            box.addWidget(lbl, 0 if not stacked else 0)
        if widget is not None:
            if not stacked and label:
                box.addStretch(1)
            box.addWidget(widget, 1 if (stacked or not label) else 0)
        self.lay.addWidget(row)
        self.rows.append(row)
        self.refresh_last()
        return row

    def refresh_last(self):
        visible = [r for r in self.rows if not r.isHidden()]
        for r in self.rows:
            r.setProperty("last", r is (visible[-1] if visible else None))
            r.style().unpolish(r)
            r.style().polish(r)


def section(title: str) -> QLabel:
    lbl = QLabel(title.upper())
    lbl.setObjectName("sectionTitle")
    return lbl


def footnote(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("footnote")
    lbl.setWordWrap(True)
    return lbl


def soft_shadow(w: QWidget, blur=24, alpha=40, dy=4):
    eff = QGraphicsDropShadowEffect(w)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(QColor(0, 0, 0, alpha))
    w.setGraphicsEffect(eff)


# ======================================================================= xem trước + vùng vàng

def frame_to_qimage(frame: "np.ndarray") -> QImage:
    """BGRA numpy → QImage (thu nhỏ cho xem trước đỡ tốn CPU)."""
    import numpy as np   # nạp khi cần (TA-LiveSub Server dùng các nút ở đây mà không cần numpy)
    if frame.shape[1] > 1600:
        frame = frame[::2, ::2]
    frame = np.ascontiguousarray(frame)
    h, w = frame.shape[:2]
    return QImage(frame.data, w, h, w * 4, QImage.Format_ARGB32).copy()


class PreviewWidget(QWidget):
    """Hình nguồn + vùng vàng (toạ độ 0..1). Kéo trong vùng để di chuyển, kéo góc để đổi cỡ,
    kéo ra ngoài để vẽ vùng mới, giữ Space để vùng đi theo chuột."""
    roiChanged = Signal(list)
    HANDLE = 12
    RADIUS = 14

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 270)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.image: QImage | None = None
        self.roi = [0.1, 0.72, 0.8, 0.22]
        self.auto = False          # vùng quét đang tự dò theo phụ đề
        self.placeholder = "Chọn nguồn hình ở cột bên trái"
        self._drag = None
        self._follow = QTimer(self)
        self._follow.setInterval(16)
        self._follow.timeout.connect(self._follow_cursor)

    def _image_rect(self) -> QRectF:
        if not self.image:
            return QRectF(self.rect())
        iw, ih = self.image.width(), self.image.height()
        scale = min(self.width() / iw, self.height() / ih)
        w, h = iw * scale, ih * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _roi_rect(self) -> QRectF:
        r = self._image_rect()
        x, y, w, h = self.roi
        return QRectF(r.x() + x * r.width(), r.y() + y * r.height(), w * r.width(), h * r.height())

    def _to_norm(self, p: QPointF):
        r = self._image_rect()
        return (p.x() - r.x()) / max(r.width(), 1), (p.y() - r.y()) / max(r.height(), 1)

    def set_roi(self, roi, emit=True):
        x, y, w, h = roi
        w, h = max(0.03, min(w, 1)), max(0.03, min(h, 1))
        x, y = max(0, min(x, 1 - w)), max(0, min(y, 1 - h))
        self.roi = [x, y, w, h]
        self.update()
        if emit:
            self.roiChanged.emit(self.roi)

    def set_frame(self, img: QImage):
        self.image = img
        self.update()

    def paintEvent(self, _):
        pal = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), self.RADIUS, self.RADIUS)
        p.setClipPath(clip)
        p.fillRect(self.rect(), QColor("#1C1C1E"))
        if self.image:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(self._image_rect(), self.image)
        else:
            p.setPen(QColor(150, 150, 155))
            f = p.font()
            f.setPointSizeF(11)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, self.placeholder)
        yellow = QColor(pal.yellow)
        rr = self._roi_rect()
        fill = QColor(yellow)
        fill.setAlpha(38)
        p.setBrush(fill)
        p.setPen(QPen(yellow, 2))
        p.drawRoundedRect(rr, 6, 6)
        p.setPen(QPen(QColor("white"), 1.5))
        p.setBrush(yellow)
        for c in (rr.topLeft(), rr.topRight(), rr.bottomLeft(), rr.bottomRight()):
            p.drawEllipse(c, 6, 6)
        # nhãn nhỏ dạng viên thuốc phía trên vùng vàng
        tag = ("Vùng quét chữ · tự dò theo phụ đề" if self.auto else "Vùng quét chữ · giữ Space để kéo theo chuột")
        f = p.font()
        f.setPointSizeF(8.5)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(tag) + 18
        ty = rr.top() - 26 if rr.top() > 30 else rr.top() + 6
        pill = QRectF(rr.left(), ty, tw, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(pill, 10, 10)
        p.setPen(yellow)
        p.drawText(pill, Qt.AlignCenter, tag)

    def _corner_at(self, pos: QPointF):
        rr = self._roi_rect()
        for name, c in (("tl", rr.topLeft()), ("tr", rr.topRight()), ("bl", rr.bottomLeft()), ("br", rr.bottomRight())):
            if abs(pos.x() - c.x()) <= self.HANDLE and abs(pos.y() - c.y()) <= self.HANDLE:
                return name
        return None

    def mousePressEvent(self, e):
        pos = e.position()
        corner = self._corner_at(pos)
        kind = "resize" if corner else ("move" if self._roi_rect().contains(pos) else "new")
        self._drag = (kind, pos, list(self.roi), corner)
        self.setFocus()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if not self._drag:
            corner = self._corner_at(pos)
            if corner in ("tl", "br"):
                self.setCursor(Qt.SizeFDiagCursor)
            elif corner in ("tr", "bl"):
                self.setCursor(Qt.SizeBDiagCursor)
            elif self._roi_rect().contains(pos):
                self.setCursor(Qt.SizeAllCursor)
            else:
                self.setCursor(Qt.CrossCursor)
            return
        kind, start, roi0, corner = self._drag
        sx, sy = self._to_norm(start)
        nx, ny = self._to_norm(pos)
        x, y, w, h = roi0
        if kind == "move":
            self.set_roi([x + nx - sx, y + ny - sy, w, h], emit=False)
        elif kind == "new":
            self.set_roi([max(0, min(sx, nx)), max(0, min(sy, ny)), abs(nx - sx), abs(ny - sy)], emit=False)
        else:
            x1, y1 = x + w, y + h
            if "l" in corner:
                x = min(nx, x1 - 0.03)
            if "r" in corner:
                x1 = max(nx, x + 0.03)
            if "t" in corner:
                y = min(ny, y1 - 0.03)
            if "b" in corner:
                y1 = max(ny, y + 0.03)
            self.set_roi([max(0, x), max(0, y), min(x1, 1) - max(0, x), min(y1, 1) - max(0, y)], emit=False)

    def mouseReleaseEvent(self, _):
        if self._drag:
            self._drag = None
            self.roiChanged.emit(self.roi)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._follow.start()
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._follow.stop()
            self.roiChanged.emit(self.roi)
            return
        super().keyReleaseEvent(e)

    def enterEvent(self, _):
        self.setFocus()   # chuột vào khung xem trước là nhận phím Space ngay

    def _follow_cursor(self):
        nx, ny = self._to_norm(QPointF(self.mapFromGlobal(QCursor.pos())))
        _, _, w, h = self.roi
        self.set_roi([nx - w / 2, ny - h / 2, w, h], emit=False)


# ======================================================================= phụ đề nổi

class OverlayWindow(QWidget):
    """Khung phụ đề nổi luôn trên cùng (kiểu "material" tối của iOS). Kéo để di chuyển, kéo góc để đổi cỡ."""
    moved = Signal(list)

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("TA-LiveSub")
        self.opacity = 0.55
        self.original = QLabel()
        self.translation = QLabel()
        for lbl in (self.original, self.translation):
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 12, 24, 6)
        lay.setSpacing(2)
        lay.addWidget(self.original)
        lay.addWidget(self.translation, 1)
        lay.addWidget(QSizeGrip(self), 0, Qt.AlignBottom | Qt.AlignRight)
        self._press: QPoint | None = None
        self.apply_style(30, 0.55, True)
        self.resize(900, 160)

    def apply_style(self, font_size: int, opacity: float, show_original: bool):
        self.opacity = opacity
        f = theme.app_font()
        f.setPointSize(font_size)
        f.setWeight(QFont.DemiBold)
        self.translation.setFont(f)
        self.translation.setStyleSheet("color: white; background: transparent;")
        g = theme.app_font()
        g.setPointSize(max(10, font_size // 2))
        self.original.setFont(g)
        self.original.setStyleSheet("color: rgba(235,235,245,0.62); background: transparent;")
        self.original.setVisible(show_original)
        self.update()

    def set_text(self, original: str | None = None, translation: str | None = None):
        if original is not None:
            self.original.setText(original)
        if translation is not None:
            self.translation.setText(translation)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(28, 28, 30, int(self.opacity * 255)))
        p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        p.drawRoundedRect(r, 20, 20)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._press is not None:
            self.move(e.globalPosition().toPoint() - self._press)

    def mouseReleaseEvent(self, _):
        self._press = None
        g = self.geometry()
        self.moved.emit([g.x(), g.y(), g.width(), g.height()])


# ======================================================================= khung vàng trên game (phím tắt)

class RoiOverlay(QWidget):
    """Khung vàng vẽ ĐÈ lên game để chỉnh vùng quét bằng phím tắt.

    Không nhận chuột/bàn phím và không bao giờ lấy quyền điều khiển (focus) của game → game không tự tạm dừng
    như khi bấm vào cửa sổ app.
    """
    PAD = 34   # chừa chỗ phía trên khung cho dòng chữ hướng dẫn

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.message = ""
        self._box = QRectF()

    def show_box(self, rect, message: str):
        """rect: QRect vùng quét trên màn hình (toạ độ Qt)."""
        from PySide6.QtGui import QFontMetrics
        self.message = message
        f = QFont(self.font())
        f.setPointSizeF(10)
        f.setWeight(QFont.DemiBold)
        text_w = QFontMetrics(f).horizontalAdvance(message) + 36
        x, y, w, h = rect.x() - 4, rect.y() - self.PAD, rect.width() + 8, rect.height() + self.PAD + 4
        self.setGeometry(x, y, max(w, text_w), h)
        self._box = QRectF(4, self.PAD, rect.width(), rect.height())
        if not self.isVisible():
            self.show()
            self._no_activate()
        self.update()

    def _no_activate(self):
        import sys
        if sys.platform != "win32":
            return
        import ctypes
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x20, 0x80
        u32 = ctypes.windll.user32
        hwnd = ctypes.c_void_p(int(self.winId()))
        u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        style = u32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        u32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        yellow = QColor("#FFD60A")
        fill = QColor(yellow)
        fill.setAlpha(36)
        p.setBrush(fill)
        p.setPen(QPen(yellow, 3))
        p.drawRoundedRect(self._box, 6, 6)
        if self.message:
            f = p.font()
            f.setPointSizeF(10)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            tw = min(p.fontMetrics().horizontalAdvance(self.message) + 28, self.width() - 8)
            pill = QRectF(4, 2, tw, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 190))
            p.drawRoundedRect(pill, 13, 13)
            p.setPen(yellow)
            p.drawText(pill, Qt.AlignCenter, self.message)


class HotkeyToast(RoiOverlay):
    """Thông báo nhỏ vài giây ở đầu màn hình khi bấm phím tắt trong game (vd. Ctrl+Shift+F8 Bắt đầu / Dừng).
    Giống khung vàng: không nhận chuột/bàn phím, không lấy quyền điều khiển của game."""

    def __init__(self):
        super().__init__()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def flash(self, message: str, seconds: float = 2.5):
        from PySide6.QtGui import QFontMetrics, QGuiApplication
        self.message = message
        f = QFont(self.font())
        f.setPointSizeF(12)
        f.setWeight(QFont.DemiBold)
        w = QFontMetrics(f).horizontalAdvance(message) + 48
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        g = screen.geometry()
        self.setGeometry(g.x() + (g.width() - w) // 2, g.y() + 40, w, 44)
        if not self.isVisible():
            self.show()
            self._no_activate()
        self.raise_()
        self.update()
        self._timer.start(int(seconds * 1000))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = p.font()
        f.setPointSizeF(12)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        r = QRectF(0, 0, self.width(), self.height())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 200))
        p.drawRoundedRect(r, 22, 22)
        p.setPen(QColor("#FFD60A"))
        p.drawText(r, Qt.AlignCenter, self.message)
