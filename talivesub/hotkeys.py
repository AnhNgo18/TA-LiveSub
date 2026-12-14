"""Phím tắt toàn cục (dùng ngay trong game, không cần mở cửa sổ app).

Bấm vào cửa sổ app thì game mất quyền điều khiển (focus) → nhiều game (GTA V) tự tạm dừng, nên khó chỉnh
vùng quét. Phím tắt đăng ký với Windows (RegisterHotKey) chạy khi game vẫn đang được điều khiển.

Phím chỉnh (mũi tên, PgUp/PgDn, Home/End kèm Ctrl+Shift) chỉ đăng ký khi khung vàng đang hiện trên game,
ẩn khung là trả lại phím → không cướp Ctrl+Shift+mũi tên (chọn chữ) của app khác.
"""
import ctypes
import sys
import threading
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
CS = MOD_CONTROL | MOD_SHIFT
VK = {"F8": 0x77, "F9": 0x78, "F10": 0x79, "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
      "PRIOR": 0x21, "NEXT": 0x22, "HOME": 0x24, "END": 0x23}

# tên → (phím, có lặp khi giữ phím không)
MAIN_KEYS = {"run": ("F8", False), "snap": ("F9", False), "toggle": ("F10", False)}
ADJUST_KEYS = {"left": ("LEFT", True), "right": ("RIGHT", True), "up": ("UP", True), "down": ("DOWN", True),
               "taller": ("PRIOR", True), "shorter": ("NEXT", True), "wider": ("HOME", True), "narrower": ("END", True)}
HELP = ("Ctrl+Shift+F8: Bắt đầu / Dừng · Ctrl+Shift+F9: đặt vùng quét theo phụ đề đang hiện · Ctrl+Shift+F10: hiện/ẩn khung vàng trên game "
        "(khi hiện: Ctrl+Shift+mũi tên dời khung, PgUp/PgDn cao/thấp, Home/End rộng/hẹp)")

WM_HOTKEY, WM_QUIT, WM_APP = 0x0312, 0x0012, 0x8000
_ADJUST_ON, _ADJUST_OFF = WM_APP + 1, WM_APP + 2


class GlobalHotkeys(QObject):
    pressed = Signal(str)          # tên phím tắt (phát từ luồng nền → Qt tự chuyển về luồng giao diện)

    def __init__(self):
        super().__init__()
        self._tid = 0
        self._ready = threading.Event()
        self._names: dict[int, str] = {}
        self.bad = ""                  # phím không đăng ký được (app khác đã chiếm)
        if sys.platform == "win32":
            threading.Thread(target=self._loop, daemon=True).start()
            self._ready.wait(2)

    def _register(self, keys: dict, base: int):
        u32 = ctypes.windll.user32
        bad = []
        for i, (name, (key, repeat)) in enumerate(keys.items()):
            hid = base + i
            mods = CS | (0 if repeat else MOD_NOREPEAT)
            if u32.RegisterHotKey(None, hid, mods, VK[key]):
                self._names[hid] = name
            else:
                bad.append(f"Ctrl+Shift+{key}")
        return bad

    def _unregister(self, keys: dict, base: int):
        for i in range(len(keys)):
            ctypes.windll.user32.UnregisterHotKey(None, base + i)
            self._names.pop(base + i, None)

    def _loop(self):
        u32 = ctypes.windll.user32
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)   # tạo hàng đợi tin nhắn cho luồng này
        self.bad = ", ".join(self._register(MAIN_KEYS, 1))
        self._ready.set()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in self._names:
                self.pressed.emit(self._names[msg.wParam])
            elif msg.message == _ADJUST_ON:
                self._register(ADJUST_KEYS, 100)
            elif msg.message == _ADJUST_OFF:
                self._unregister(ADJUST_KEYS, 100)
        self._unregister(ADJUST_KEYS, 100)
        self._unregister(MAIN_KEYS, 1)

    def _post(self, message):
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, message, 0, 0)

    def set_adjust(self, on: bool):
        """Bật/tắt các phím chỉnh khung (chỉ bật khi khung vàng đang hiện)."""
        self._post(_ADJUST_ON if on else _ADJUST_OFF)

    def stop(self):
        self._post(WM_QUIT)
