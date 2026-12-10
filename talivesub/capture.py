"""Chụp hình nguồn: cả màn hình (mss) hoặc một cửa sổ như OBS (PrintWindow, chụp được cả khi bị che).

Khung hình trả về: numpy uint8 (cao, rộng, 4) thứ tự BGRA.
"""
import ctypes
import os
import sys
import threading
import time
from dataclasses import dataclass

import mss
import numpy as np

IS_WINDOWS = sys.platform == "win32"


@dataclass
class VideoSource:
    id: str      # "display:1", "window:<hwnd>"
    name: str
    kind: str    # "display" | "window"


# ---------------------------------------------------------------- Windows API
if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    dwmapi = ctypes.windll.dwmapi
    kernel32 = ctypes.windll.kernel32

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    DWMWA_CLOAKED = 14
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    PW_RENDERFULLCONTENT = 0x00000002

    # Khai báo kiểu cho mọi hàm Win32 dùng ở đây: thiếu khai báo thì ctypes coi handle/con trỏ là int 32-bit
    # → trên Windows 64-bit địa chỉ bộ nhớ bị tràn số (OverflowError) hoặc handle bị cắt cụt.
    def _sig(fn, restype, *argtypes):
        fn.restype = restype
        fn.argtypes = argtypes

    _HDC, _HGDI = wintypes.HDC, wintypes.HGDIOBJ
    _sig(user32.GetWindowRect, wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    _sig(user32.GetWindowDC, _HDC, wintypes.HWND)
    _sig(user32.ReleaseDC, ctypes.c_int, wintypes.HWND, _HDC)
    _sig(user32.PrintWindow, wintypes.BOOL, wintypes.HWND, _HDC, wintypes.UINT)
    _sig(user32.IsWindow, wintypes.BOOL, wintypes.HWND)
    _sig(user32.IsWindowVisible, wintypes.BOOL, wintypes.HWND)
    _sig(user32.IsIconic, wintypes.BOOL, wintypes.HWND)
    _sig(user32.GetWindowLongW, wintypes.LONG, wintypes.HWND, ctypes.c_int)
    _sig(user32.GetWindowTextLengthW, ctypes.c_int, wintypes.HWND)
    _sig(user32.GetWindowTextW, ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _sig(user32.GetWindowThreadProcessId, wintypes.DWORD, wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _sig(user32.EnumWindows, wintypes.BOOL, EnumWindowsProc, wintypes.LPARAM)
    _sig(gdi32.CreateCompatibleDC, _HDC, _HDC)
    _sig(gdi32.CreateCompatibleBitmap, wintypes.HBITMAP, _HDC, ctypes.c_int, ctypes.c_int)
    _sig(gdi32.SelectObject, _HGDI, _HDC, _HGDI)
    _sig(gdi32.DeleteObject, wintypes.BOOL, _HGDI)
    _sig(gdi32.DeleteDC, wintypes.BOOL, _HDC)
    _sig(gdi32.GetDIBits, ctypes.c_int, _HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
         ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)
    _sig(dwmapi.DwmGetWindowAttribute, ctypes.c_long, wintypes.HWND, wintypes.DWORD, ctypes.c_void_p,
         wintypes.DWORD)
    _sig(kernel32.OpenProcess, wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _sig(kernel32.QueryFullProcessImageNameW, wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
         ctypes.POINTER(wintypes.DWORD))
    _sig(kernel32.CloseHandle, wintypes.BOOL, wintypes.HANDLE)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    def _window_title(hwnd) -> str:
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    def _process_name(hwnd) -> str:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(512)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
            return ""
        finally:
            kernel32.CloseHandle(h)

    def _is_cloaked(hwnd) -> bool:
        v = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
        return v.value != 0

    def _window_rect(hwnd):
        r = wintypes.RECT()
        if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
            user32.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    SKIP_PROCESSES = {"textinputhost.exe", "applicationframehost.exe", "shellexperiencehost.exe",
                      "searchhost.exe", "startmenuexperiencehost.exe", "systemsettings.exe"}

    def list_windows() -> list[VideoSource]:
        own_pid = os.getpid()
        out: list[VideoSource] = []

        def cb(hwnd, _):
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW or _is_cloaked(hwnd):
                return True
            title = _window_title(hwnd).strip()
            if not title or title == "Program Manager":
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own_pid:
                return True
            exe = _process_name(hwnd)
            if exe.lower() in SKIP_PROCESSES:
                return True
            l, t, r, b = _window_rect(hwnd)
            if r - l < 120 or b - t < 80:
                return True
            short = title if len(title) <= 50 else title[:50] + "…"
            app = exe.removesuffix(".exe") if exe else "?"
            out.append(VideoSource(f"window:{hwnd}", f"🪟 {app} — {short}", "window"))
            return True

        user32.EnumWindows(EnumWindowsProc(cb), 0)
        return out

    def window_exists(hwnd: int) -> bool:
        return bool(user32.IsWindow(hwnd))

    def grab_window(hwnd: int):
        """Chụp nội dung cửa sổ kể cả khi bị cửa sổ khác che (PrintWindow)."""
        full = wintypes.RECT()   # khung cửa sổ gồm cả viền vô hình (PrintWindow vẽ theo khung này)
        user32.GetWindowRect(hwnd, ctypes.byref(full))
        w, h = full.right - full.left, full.bottom - full.top
        if w <= 0 or h <= 0:
            return None
        hwnd_dc = user32.GetWindowDC(hwnd)
        mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
        bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
        old = gdi32.SelectObject(mem_dc, bmp)
        try:
            ok = user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
            bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = np.empty((h, w, 4), dtype=np.uint8)
            gdi32.GetDIBits(mem_dc, bmp, 0, h, buf.ctypes.data, ctypes.byref(bmi), 0)
        finally:
            gdi32.SelectObject(mem_dc, old)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(hwnd, hwnd_dc)
        if not ok or not buf[:, :, :3].any():
            return None   # một số game DirectX trả về ảnh đen → dùng cách chụp vùng màn hình
        buf[:, :, 3] = 255   # PrintWindow để kênh alpha = 0 → khung xem trước (ARGB32) sẽ trong suốt, không thấy hình
        # Cắt bỏ viền vô hình, chỉ giữ phần cửa sổ nhìn thấy.
        l, t, r, b = _window_rect(hwnd)
        x0, y0 = max(l - full.left, 0), max(t - full.top, 0)
        x1, y1 = min(x0 + (r - l), w), min(y0 + (b - t), h)
        return np.ascontiguousarray(buf[y0:y1, x0:x1])
else:
    def list_windows() -> list[VideoSource]:
        return []   # chụp cửa sổ chỉ có trên Windows (bản Mac đã có app riêng)

    def window_exists(hwnd: int) -> bool:
        return False

    def grab_window(hwnd: int):
        return None

    def _window_rect(hwnd):
        return 0, 0, 0, 0


def list_sources() -> list[VideoSource]:
    with mss.mss() as sct:
        mons = sct.monitors[1:]
    displays = [VideoSource(f"display:{i}", f"🖥 Màn hình {i} ({m['width']}×{m['height']})", "display")
                for i, m in enumerate(mons, 1)]
    return displays + list_windows()


class CaptureThread(threading.Thread):
    """Chụp liên tục nguồn đã chọn, gọi on_frame(frame) ~10 lần/giây."""

    def __init__(self, source_id: str, on_frame, on_error=None, fps: float = 10):
        super().__init__(daemon=True)
        self.source_id = source_id
        self.on_frame = on_frame
        self.on_error = on_error
        self.period = 1 / fps
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        try:
            with mss.mss() as sct:
                while not self._stop.is_set():
                    t0 = time.perf_counter()
                    frame = self._grab(sct)
                    if frame is not None:
                        self.on_frame(frame)
                    elif self.source_id.startswith("window:") and not window_exists(int(self.source_id[7:])):
                        if self.on_error:
                            self.on_error("Cửa sổ đã đóng. Chọn lại nguồn hình.")
                        return
                    self._stop.wait(max(0.0, self.period - (time.perf_counter() - t0)))
        except Exception as e:   # noqa: BLE001
            if self.on_error:
                self.on_error(f"Không chụp được hình: {e}")

    def _grab(self, sct):
        kind, _, ident = self.source_id.partition(":")
        if kind == "display":
            mons = sct.monitors
            idx = int(ident) if ident.isdigit() and int(ident) < len(mons) else 1
            return np.asarray(sct.grab(mons[idx]))
        if kind == "window":
            hwnd = int(ident)
            frame = grab_window(hwnd)
            if frame is not None:
                return frame
            l, t, r, b = _window_rect(hwnd)
            if r - l > 0 and b - t > 0:
                return np.asarray(sct.grab({"left": l, "top": t, "width": r - l, "height": b - t}))
        return None
