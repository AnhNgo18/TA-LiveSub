"""Chạy TA-LiveSub: python -m talivesub"""
import sys

_MUTEX = None   # giữ "khoá chỉ-một-app" suốt thời gian app chạy


def _already_running() -> bool:
    """Chỉ cho chạy MỘT app. App mở hơi lâu nên người dùng hay bấm nhiều lần → trước đây mở ra nhiều app.
    Lần bấm sau: đưa cửa sổ đang mở lên trước (nếu nó đã hiện) rồi thoát ngay, không nạp gì thêm."""
    global _MUTEX
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.CreateMutexW.restype = wintypes.HANDLE
    _MUTEX = k32.CreateMutexW(None, False, "Local\\TA-LiveSub-SingleInstance")
    if k32.GetLastError() != 183:       # ERROR_ALREADY_EXISTS
        return False
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        n = u32.GetWindowTextLengthW(hwnd)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value.startswith("TA-LiveSub") and "Dịch realtime" in buf.value:
                found.append(hwnd)
                return False
        return True
    u32.EnumWindows(proc(cb), 0)
    if found:                           # app đã hiện: đưa lên trước. Nếu app còn đang mở thì cứ để nó tự hiện.
        if u32.IsIconic(found[0]):
            u32.ShowWindow(found[0], 9)  # SW_RESTORE
        u32.SetForegroundWindow(found[0])
    return True


def main():
    if _already_running():
        sys.exit(0)
    if sys.platform == "win32":
        import ctypes
        # Để Windows hiện đúng icon của app trên thanh taskbar (không phải icon Python).
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TA.LiveSub")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QWidget

    app = QApplication(sys.argv)
    app.setApplicationName("TA-LiveSub")
    app.setStyle("Fusion")

    # Khung "Đang mở…" hiện ngay, trong lúc nạp thư viện OCR/giọng đọc (vài giây ở lần mở đầu).
    from . import resources
    from .models import VERSION
    splash = QWidget(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
    splash.setStyleSheet("background:#1C1C1E; color:white; font-size:14px; border-radius:12px;")
    lay = QHBoxLayout(splash)
    lay.setContentsMargins(22, 18, 26, 18)
    lay.setSpacing(14)
    icon = QLabel()
    icon.setPixmap(QPixmap(str(resources.path("icon.png"))).scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    lay.addWidget(icon)
    lay.addWidget(QLabel(f"Đang mở TA-LiveSub {VERSION}…"))
    splash.show()
    app.processEvents()

    from . import theme
    from .ui_main import MainWindow

    theme.apply(app)
    w = MainWindow()
    w.show()
    splash.close()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
