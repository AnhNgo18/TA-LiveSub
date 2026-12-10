"""Cửa sổ "Giấy phép & ghi công": giấy phép MIT của app + THIRD_PARTY_NOTICES.md (thư viện, model, giọng đọc)."""
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from . import resources
from .models import VERSION

SOURCE_ROOT = Path(__file__).resolve().parent.parent


def licenses_dir() -> Path:
    """Thư mục giấy phép: trong app đã cài là _internal\\licenses (build.bat gom vào), chạy từ mã nguồn là licenses\\."""
    if getattr(sys, "frozen", False):
        return resources.base() / "licenses"
    return SOURCE_ROOT / "licenses"


def notices_file() -> Path:
    d = licenses_dir()
    return d / "THIRD_PARTY_NOTICES.md" if (d / "THIRD_PARTY_NOTICES.md").exists() else SOURCE_ROOT / "THIRD_PARTY_NOTICES.md"


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Giấy phép & ghi công")
        self.resize(760, 640)

        title = QLabel(f"TA-LiveSub {VERSION}")
        title.setObjectName("largeTitle")
        sub = QLabel("Mã nguồn mở theo giấy phép MIT · Copyright (c) 2026 TA-LiveSub.\n"
                     "Model và giọng đọc được tải từ trang gốc và theo giấy phép riêng, ghi công đầy đủ bên dưới.")
        sub.setObjectName("caption")
        sub.setWordWrap(True)

        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        try:
            self.text.setMarkdown(notices_file().read_text("utf-8"))
        except OSError:
            self.text.setPlainText("Không tìm thấy file THIRD_PARTY_NOTICES.md.")

        open_btn = QPushButton("Mở thư mục giấy phép")
        open_btn.setObjectName("plain")
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.clicked.connect(self._open_folder)
        open_btn.setEnabled(licenses_dir().exists())
        close_btn = QPushButton("Đóng")
        close_btn.setObjectName("tinted")
        close_btn.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addWidget(open_btn)
        bottom.addStretch(1)
        bottom.addWidget(close_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addWidget(self.text, 1)
        lay.addLayout(bottom)

    @staticmethod
    def _open_folder():
        d = licenses_dir()
        if d.exists() and sys.platform == "win32":
            os.startfile(d)   # noqa: S606
