"""Giao diện kiểu iOS 18: nền xám nhóm, thẻ trắng bo góc, màu hệ thống của Apple; tự theo chế độ sáng/tối."""
import sys
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication


@dataclass(frozen=True)
class Palette:
    dark: bool
    bg: str            # nền nhóm (systemGroupedBackground)
    card: str          # thẻ (secondarySystemGroupedBackground)
    fill: str          # ô nhập, nút xám (tertiarySystemFill)
    fill_strong: str
    sep: str           # đường kẻ mảnh
    text: str
    secondary: str
    tertiary: str
    accent: str        # systemBlue
    green: str
    red: str
    yellow: str
    orange: str
    switch_off: str
    segment_bg: str
    segment_on: str


LIGHT = Palette(False, "#F2F2F7", "#FFFFFF", "rgba(118,118,128,0.12)", "rgba(118,118,128,0.20)",
                "rgba(60,60,67,0.18)", "#000000", "rgba(60,60,67,0.60)", "rgba(60,60,67,0.30)",
                "#007AFF", "#34C759", "#FF3B30", "#FFCC00", "#FF9500", "#E9E9EA", "#EEEEEF", "#FFFFFF")
DARK = Palette(True, "#000000", "#1C1C1E", "rgba(118,118,128,0.24)", "rgba(118,118,128,0.36)",
               "rgba(84,84,88,0.65)", "#FFFFFF", "rgba(235,235,245,0.60)", "rgba(235,235,245,0.30)",
               "#0A84FF", "#30D158", "#FF453A", "#FFD60A", "#FF9F0A", "#39393D", "#1C1C1F", "#636366")


def current() -> Palette:
    try:
        dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        dark = False
    return DARK if dark else LIGHT


def app_font() -> QFont:
    f = QFont()
    if sys.platform == "win32":
        f.setFamilies(["Segoe UI Variable Text", "Segoe UI", "Arial"])
    else:
        f.setFamilies([".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue"])
    f.setPointSizeF(10)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def stylesheet(p: Palette, chevron: str = "") -> str:
    return f"""
* {{ color: {p.text}; outline: none; }}
QMainWindow, QDialog, QWidget#page {{ background: {p.bg}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QLabel {{ background: transparent; }}

QLabel#largeTitle {{ font-size: 21pt; font-weight: 700; }}
QLabel#sectionTitle {{ color: {p.secondary}; font-size: 8.5pt; padding: 14px 16px 6px 16px; }}
QLabel#footnote {{ color: {p.secondary}; font-size: 8.5pt; padding: 6px 16px 0 16px; }}
QLabel#caption {{ color: {p.secondary}; font-size: 8.5pt; }}
QLabel#rowLabel {{ font-size: 10pt; }}
QLabel#value {{ color: {p.secondary}; }}
QLabel#warn {{ color: {p.orange}; font-size: 8.5pt; }}
QLabel#ok {{ color: {p.green}; font-size: 9pt; }}
QLabel#bad {{ color: {p.red}; font-size: 9pt; }}

QFrame#card {{ background: {p.card}; border-radius: 12px; }}
QFrame#row {{ background: transparent; border: none; border-bottom: 1px solid {p.sep}; }}
QFrame#row[last="true"] {{ border-bottom: none; }}

QLineEdit, QSpinBox, QComboBox {{
    background: {p.fill}; border: none; border-radius: 8px; padding: 6px 10px; min-height: 18px;
    selection-background-color: {p.accent};
}}
QLineEdit:focus, QSpinBox:focus {{ background: {p.fill_strong}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {p.card}; border: 1px solid {p.sep}; border-radius: 10px; padding: 4px;
    selection-background-color: {p.accent}; selection-color: white;
}}
QSpinBox::up-button, QSpinBox::down-button {{ width: 16px; border: none; background: transparent; }}

QPushButton {{
    background: {p.fill}; color: {p.accent}; border: none; border-radius: 10px;
    padding: 7px 16px; font-weight: 600;
}}
QPushButton:hover {{ background: {p.fill_strong}; }}
QPushButton:disabled {{ color: {p.tertiary}; }}
QPushButton#plain {{ background: transparent; padding: 4px 6px; }}
QPushButton#plain:hover {{ background: {p.fill}; }}
QPushButton#primary {{
    background: {p.accent}; color: white; border-radius: 14px; padding: 12px 18px; font-size: 11pt;
}}
QPushButton#primary:hover {{ background: {p.accent}; }}
QPushButton#primary:disabled {{ background: {p.fill_strong}; color: {p.secondary}; }}
QPushButton#danger {{ background: {p.red}; color: white; border-radius: 14px; padding: 12px 18px; font-size: 11pt; }}
QPushButton#tinted {{ border-radius: 14px; padding: 12px 18px; font-size: 11pt; }}

QSlider {{ min-height: 26px; background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {p.fill_strong}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {p.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: white; width: 24px; height: 24px; margin: -10px 0; border-radius: 12px;
    border: 1px solid rgba(0,0,0,0.12);
}}

QProgressBar {{ background: {p.fill_strong}; border: none; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 3px; }}

QListWidget {{ background: {p.card}; border: none; border-radius: 12px; padding: 4px 0; }}
QListWidget::item {{ padding: 10px 14px; border-bottom: 1px solid {p.sep}; }}
QListWidget::item:selected {{ background: {p.fill}; color: {p.text}; }}

QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 1px; }}
QScrollBar::handle:vertical {{ background: {p.tertiary}; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QSplitter::handle {{ background: transparent; width: 6px; }}
QToolTip {{ background: {p.card}; color: {p.text}; border: 1px solid {p.sep}; border-radius: 6px; padding: 4px 8px; }}
"""


def apply(app) -> Palette:
    p = current()
    app.setFont(app_font())
    from . import resources
    app.setStyleSheet(stylesheet(p, resources.path("chevron.svg").as_posix()))
    return p
