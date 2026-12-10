"""Vẽ logo TA-LiveSub (1024×1024) ra resources/icon.png.

Logo tự thiết kế, dựng hoàn toàn bằng hình khối: ô vuông bo góc nền tối, chữ "TA" ghép từ các nét thẳng bo tròn
(không dùng font), hai dòng phụ đề vàng/xám và chấm đỏ "LIVE". Không dùng biểu tượng hay hình ảnh của bên nào khác.

Chỉ cần chạy khi đổi logo:
    .venv-build\\Scripts\\python.exe scripts\\make_icon.py
build.bat tự đổi resources/icon.png thành build/icon.ico khi đóng gói.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QRadialGradient)

S = 1024
TILE = QRectF(100, 100, 824, 824)
RADIUS = 186
OUT = Path(__file__).resolve().parent.parent / "resources" / "icon.png"


def rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


def letters_ta(height: float, stroke: float) -> QPainterPath:
    """Chữ T và A dựng từ nét thẳng, đầu nét bo tròn."""
    h = height
    t_w, a_w, gap = h * 0.86, h * 1.02, h * 0.08
    raw = QPainterPath()
    raw.moveTo(0, 0); raw.lineTo(t_w, 0)                      # T: nét ngang
    raw.moveTo(t_w / 2, 0); raw.lineTo(t_w / 2, h)            # T: nét dọc
    ax = t_w + gap + stroke
    raw.moveTo(ax, h); raw.lineTo(ax + a_w / 2, 0); raw.lineTo(ax + a_w, h)   # A: hai chân
    raw.moveTo(ax + a_w * 0.18, h * 0.70); raw.lineTo(ax + a_w * 0.82, h * 0.70)  # A: nét ngang
    st = QPainterPathStroker()
    st.setWidth(stroke); st.setCapStyle(Qt.RoundCap); st.setJoinStyle(Qt.RoundJoin)
    return st.createStroke(raw).simplified()


def centered(path: QPainterPath, cx: float, cy: float) -> QPainterPath:
    b = path.boundingRect()
    return path.translated(cx - b.center().x(), cy - b.center().y())


def draw() -> QImage:
    img = QImage(S, S, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)

    body = rounded(TILE, RADIUS)
    for i in range(10, 0, -1):                                  # bóng mờ dưới ô
        p.fillPath(body.translated(0, 14 * i / 10), QColor(0, 0, 0, 6))
    bg = QLinearGradient(QPointF(512, 100), QPointF(512, 924))
    bg.setColorAt(0, QColor("#1E1E22")); bg.setColorAt(1, QColor("#0C0C0E"))
    p.fillPath(body, QBrush(bg))
    p.setPen(QPen(QColor(255, 255, 255, 22), 3)); p.setBrush(Qt.NoBrush)
    p.drawPath(rounded(TILE.adjusted(1.5, 1.5, -1.5, -1.5), RADIUS))   # viền sáng mảnh

    p.fillPath(centered(letters_ta(224, 68), 500, 432), QColor("white"))
    p.fillPath(rounded(QRectF(262, 640, 500, 62), 31), QColor("#FFC93C"))          # dòng phụ đề vàng
    p.fillPath(rounded(QRectF(342, 734, 340, 50), 25), QColor(255, 255, 255, 110))  # dòng phụ đề xám

    dot = QPointF(806, 212)                                     # chấm đỏ LIVE
    glow = QRadialGradient(dot, 80)
    glow.setColorAt(0, QColor(255, 59, 92, 120)); glow.setColorAt(1, QColor(255, 59, 92, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(glow)); p.drawEllipse(dot, 80, 80)
    p.setBrush(QColor("#FF3B5C")); p.drawEllipse(dot, 34, 34)
    p.end()
    return img


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    if not draw().save(str(out)):
        sys.exit(f"Không lưu được {out}")
    print(f"Đã vẽ logo: {out}")
