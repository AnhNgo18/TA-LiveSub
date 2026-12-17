"""Cửa sổ TA-LiveSub Server: trạng thái, bộ dịch (Gemma tích hợp | LM Studio), giọng đọc, nhật ký.
Đóng cửa sổ thì server vẫn chạy dưới khay; "Thoát" trong khay mới tắt hẳn."""
import argparse
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSystemTrayIcon, QVBoxLayout,
                               QWidget)

from talivesub import lan_lm, remote, resources, theme
from talivesub.models import SAMPLE_LINES
from talivesub.servers import NO_WINDOW
from talivesub.ui_widgets import Card, SegmentedControl, ToggleSwitch, footnote, section

from . import NAME, VERSION, config, winutil
from .core import Server

INSTANCE_KEY = "TA-LiveSub-Server-Window"


def _hbox(*widgets, spacing=8):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for x in widgets:
        if x is None:
            lay.addStretch(1)
        else:
            lay.addWidget(x)
    return w


def _button(text, slot, name="plain"):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(slot)
    return b


def _caption(text=""):
    lbl = QLabel(text)
    lbl.setObjectName("caption")
    lbl.setWordWrap(True)
    return lbl


def _exe() -> str:
    """Lệnh tự bật cùng Windows: bản cài là TA-LiveSub-Server.exe; chạy từ mã nguồn thì dùng pythonw."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else sys.executable}" -m talivesub_server'


class Bridge(QObject):
    """Luồng nền → giao diện."""
    log = Signal(str)
    scan_done = Signal(object, str)
    models_done = Signal(object, str)
    test_done = Signal(str)
    gpu = Signal(str)
    server_failed = Signal(str)


class ServerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{NAME} {VERSION}")
        self.setWindowIcon(QIcon(str(resources.path("icon.png"))))
        self.cfg = config.load()
        self.server: Server | None = None
        self._quitting = False
        self._told_tray = False
        self._ips = lan_lm.local_ipv4()
        self.b = Bridge()
        self.b.log.connect(self._append_log)
        self.b.scan_done.connect(self._on_scan)
        self.b.models_done.connect(self._on_models)
        self.b.test_done.connect(lambda s: self.test_label.setText(s))
        self.b.gpu.connect(self._on_gpu)
        self.b.server_failed.connect(self._on_server_failed)
        self._build()
        self._build_tray()
        self._load_values()
        self.start_server()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(1500)
        self.gpu_timer = QTimer(self)
        self.gpu_timer.timeout.connect(self._poll_gpu)
        self.gpu_timer.start(4000)
        self._poll_gpu()
        self._refresh()
        if self.cfg.get("translator") == "lmstudio":
            self._load_models()
        self.resize(1040, 780)

    # ------------------------------------------------------------------ giao diện
    def _build(self):
        root = QWidget()
        root.setObjectName("page")
        outer = QHBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 18)
        outer.setSpacing(18)

        left = QWidget()
        left.setObjectName("page")
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(left)
        scroll.setFixedWidth(560)
        outer.addWidget(scroll)

        icon = QLabel()
        icon.setPixmap(QPixmap(str(resources.path("icon.png"))).scaled(44, 44, Qt.KeepAspectRatio,
                                                                         Qt.SmoothTransformation))
        title = QLabel(NAME)
        title.setStyleSheet("font-size: 17pt; font-weight: 700;")
        sub = _caption("Chạy model dịch và giọng đọc cho TA-LiveSub trong mạng nhà")
        tbox = QVBoxLayout()
        tbox.setSpacing(0)
        tbox.addWidget(title)
        tbox.addWidget(sub)
        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 0, 4)
        head.setSpacing(10)
        head.addWidget(icon)
        head.addLayout(tbox, 1)
        col.addLayout(head)

        # --- trạng thái
        col.addWidget(section("Trạng thái"))
        c = Card()
        def value_label(text=""):
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            return lbl
        self.addr_label = value_label()
        self.addr_label.setStyleSheet("font-weight: 600;")
        c.add_row("Địa chỉ cho app", self.addr_label)
        self.clients_label = value_label("Chưa có")
        c.add_row("App đang kết nối", self.clients_label)
        self.tr_state = value_label()
        c.add_row("Bộ dịch", self.tr_state)
        self.ocr_label = value_label()
        c.add_row("Quét chữ (OCR)", self.ocr_label)
        self.gpu_label = value_label("—")
        self.gpu_row = c.add_row("Card đồ hoạ", self.gpu_label)
        self.status_card = c
        col.addWidget(c)
        col.addWidget(footnote('Trong TA-LiveSub: mục đầu tiên chọn "Máy ngoài" → Tìm máy, hoặc nhập địa chỉ ở trên. '
                               'Chọn thêm "Quét chữ: Máy ngoài" thì máy này quét chữ thay cho máy chơi game. Quét bằng '
                               'card đồ hoạ hay CPU: chọn ngay trong TA-LiveSub (máy chơi game), không cần ra máy này.'))

        # --- bộ dịch
        col.addWidget(section("Bộ dịch"))
        c = Card()
        self.tr_seg = SegmentedControl([("Tích hợp sẵn", "builtin"), ("LM Studio", "lmstudio")])
        self.tr_seg.changed.connect(self._translator_changed)
        c.add_row(None, self.tr_seg)
        self.builtin_info = _caption()
        self.builtin_row = c.add_row(None, self.builtin_info)
        self.lm_host = QComboBox()
        self.lm_host.setEditable(True)
        self.lm_host.setFixedWidth(210)
        self.lm_host.lineEdit().setPlaceholderText("localhost hoặc 192.168.1.20")
        self.lm_host.lineEdit().editingFinished.connect(self._lm_host_edited)
        self.lm_host.activated.connect(self._lm_host_picked)
        self.scan_btn = _button("Tìm máy", self._scan)
        self.lm_host_row = c.add_row("Máy LM Studio", _hbox(self.lm_host, self.scan_btn, spacing=4))
        self.lm_model = QComboBox()
        self.lm_model.setFixedWidth(230)
        self.lm_model.activated.connect(self._lm_model_picked)
        refresh = _button("↻", self._load_models)
        refresh.setFixedWidth(34)
        refresh.setToolTip("Tải lại danh sách model")
        self.lm_model_row = c.add_row("Model", _hbox(self.lm_model, refresh, spacing=4))
        self.lm_state = _caption()
        self.lm_state_row = c.add_row(None, self.lm_state)
        self._lm_busy = False
        self.test_btn = _button("Thử dịch", self._test)
        self.test_label = _caption()
        self.test_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        c.add_row(None, _hbox(self.test_btn, self.test_label))
        self.tr_card = c
        col.addWidget(c)
        self.tr_note = footnote("")
        col.addWidget(self.tr_note)

        # --- giọng đọc
        col.addWidget(section("Giọng đọc"))
        c = Card()
        self.piper_label = QLabel()
        c.add_row("Neural nhanh (Piper)", self.piper_label)
        self.vieneu_label = QLabel()
        c.add_row("Neural cao cấp (VieNeu)", self.vieneu_label)
        self.device_seg = SegmentedControl([("CPU", "cpu"), ("Card đồ hoạ", "gpu")])
        self.device_seg.setFixedWidth(230)
        self.device_seg.changed.connect(self._device_changed)
        c.add_row("VieNeu chạy trên", self.device_seg)
        self.threads_seg = SegmentedControl([("8 luồng", 8), ("16 luồng", 16)])
        self.threads_seg.setFixedWidth(200)
        self.threads_seg.changed.connect(self._threads_changed)
        self.threads_row = c.add_row("CPU cho giọng đọc", self.threads_seg)
        self.workers_seg = SegmentedControl([("1", 1), ("2", 2)])
        self.workers_seg.setFixedWidth(120)
        self.workers_seg.changed.connect(self._workers_changed)
        self.workers_row = c.add_row("Luồng đọc song song", self.workers_seg)
        self.voice_card = c
        col.addWidget(c)
        self.voice_note = footnote("")
        col.addWidget(self.voice_note)

        # --- dữ liệu
        col.addWidget(section("Model & dữ liệu"))
        c = Card()
        self.data_label = QLabel()
        self.data_label.setWordWrap(True)
        self.data_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c.add_row(None, self.data_label)
        c.add_row(None, _hbox(_button("Cài đặt model…", self._open_setup), _button("Mở thư mục", self._open_data), None))
        col.addWidget(c)
        col.addWidget(footnote("Server cần model dịch Gemma 3 4B và giọng Neural nhanh / Neural cao cấp. "
                               "Không cần Whisper (nghe giọng nói vẫn chạy trên máy cài TA-LiveSub)."))

        # --- khởi động
        col.addWidget(section("Khởi động"))
        c = Card()
        self.auto_sw = ToggleSwitch()
        self.auto_sw.toggled.connect(self._autostart_changed)
        c.add_row("Tự bật cùng Windows", self.auto_sw)
        self.tray_sw = ToggleSwitch()
        self.tray_sw.toggled.connect(lambda on: self._set("tray_on_close", on))
        c.add_row("Đóng cửa sổ thì chạy ẩn dưới khay", self.tray_sw)
        col.addWidget(c)
        col.addWidget(footnote("Trong lúc chạy, server giữ máy không tự ngủ. Sau khi máy khởi động lại, server tự bật "
                               "khi Windows đăng nhập (máy cần tự đăng nhập nếu không có ai ngồi máy)."))
        col.addStretch(1)

        # --- nhật ký
        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(section("Nhật ký"))
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(500)
        p = theme.current()
        self.log_view.setStyleSheet(f"QPlainTextEdit {{ background: {p.card}; border: none; border-radius: 12px; "
                                    f"padding: 8px; font-family: Consolas, monospace; font-size: 9pt; }}")
        right.addWidget(self.log_view, 1)
        outer.addLayout(right, 1)
        self.setCentralWidget(root)

    def _build_tray(self):
        self.tray = QSystemTrayIcon(QIcon(str(resources.path("icon.png"))), self)
        self.tray.setToolTip(NAME)
        menu = QMenu()
        menu.addAction("Mở TA-LiveSub Server").triggered.connect(self.show_window)
        menu.addSeparator()
        menu.addAction("Thoát (tắt server)").triggered.connect(self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: self.show_window() if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        self.tray.show()
        self._tray_menu = menu

    def _load_values(self):
        self.tr_seg.set_value(self.cfg.get("translator", "builtin"))
        url = self.cfg.get("lm_url") or lan_lm.DEFAULT_URL
        self.lm_host.setEditText(self._host_text(url))
        self.device_seg.set_value(self.cfg.get("vieneu_device", "cpu"))
        self.workers_seg.set_value(int(self.cfg.get("vieneu_workers", 1) or 1))
        self.auto_sw.blockSignals(True)
        self.auto_sw.setChecked(winutil.autostart_enabled())
        self.auto_sw.blockSignals(False)
        self.tray_sw.blockSignals(True)
        self.tray_sw.setChecked(bool(self.cfg.get("tray_on_close", True)))
        self.tray_sw.blockSignals(False)
        self.data_label.setText(self.cfg["data_dir"])
        self._update_rows()

    def _update_rows(self):
        lm = self.cfg.get("translator") == "lmstudio"
        self.builtin_row.setVisible(not lm)
        self.lm_host_row.setVisible(lm)
        self.lm_model_row.setVisible(lm)
        self.lm_state_row.setVisible(lm)
        self.tr_card.refresh_last()
        self.tr_note.setText(
            f"{lan_lm.SETUP_HINT} Khi dùng LM Studio, Gemma tích hợp được tắt để trả bộ nhớ card." if lm else
            "Gemma 3 4B chạy ngay trong server và tự nạp khi server bật, không cần mở LM Studio. "
            "Đo trên GTX 1070: nhanh hơn LM Studio khoảng 0,2 giây mỗi câu.")
        cpu = self.cfg.get("vieneu_device", "cpu") == "cpu"
        big = (os.cpu_count() or 8) >= 24   # máy nhiều nhân mới có lựa chọn 16 luồng / 2 luồng đọc
        threads = 16 if big and int(self.cfg.get("cpu_threads") or 8) >= 16 else 8
        self.threads_seg.set_value(threads)
        self.threads_row.setVisible(cpu and big)
        parallel = cpu and threads >= 16
        self.workers_row.setVisible(parallel)
        self.voice_card.refresh_last()
        self.voice_note.setText(
            "VieNeu chạy bằng CPU thường nhanh hơn card đồ hoạ đời cũ và để trống bộ nhớ card cho model dịch. "
            + ("16 luồng: câu đọc nhanh hơn một chút nhưng máy nóng và ăn điện hơn. " if cpu and big else "")
            + ("2 luồng đọc (mỗi luồng 8 nhân): câu sau được tạo giọng cùng lúc với câu trước, thoại dồn dập ít bị "
               "ngắt quãng hơn." if parallel else ""))

    @staticmethod
    def _host_text(url: str) -> str:
        host = lan_lm.host_of(url)
        return host if url.rstrip("/").endswith(f":{lan_lm.PORT}/v1") else lan_lm.base_of(url).split("://")[-1]

    def _set(self, key, value):
        self.cfg[key] = value
        config.save(self.cfg)

    # ------------------------------------------------------------------ server
    def start_server(self):
        data = Path(self.cfg["data_dir"])
        try:
            data.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self._append_log(f"Không tạo được thư mục dữ liệu {data}: {e}")
        srv = Server(data, self.cfg, "0.0.0.0", log=self.b.log.emit, save=config.save)
        try:
            srv.bind()
        except OSError as e:
            self._on_server_failed(f"Không mở được cổng {self.cfg.get('port', remote.PORT)} ({e.strerror or e}). "
                                   "Có thể một TA-LiveSub Server khác đang chạy.")
            return
        self.server = srv
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        srv.warm_up()

    def restart_server(self):
        if self.server:
            self.server.stop()
            self.server = None
        self._append_log("Khởi động lại server…")
        self.start_server()

    def _on_server_failed(self, msg: str):
        self._append_log(msg)
        self.tr_state.setText(msg)

    def _refresh(self):
        shown = (self.cfg.get("cpu_threads"), self.cfg.get("vieneu_workers"))
        if getattr(self, "_voice_shown", shown) != shown:   # app máy chơi game vừa đổi từ xa: hiện đúng lựa chọn
            self.workers_seg.set_value(int(self.cfg.get("vieneu_workers", 1) or 1))
            self._update_rows()
        self._voice_shown = shown
        port = self.cfg.get("port", remote.PORT)
        self.addr_label.setText(", ".join(f"{ip} : {port}" for ip in self._ips) or f"cổng {port}")
        if not self.server:
            return
        st = self.server.status()
        clients = st["connections"]
        self.clients_label.setText(", ".join(f"{app or 'App'} ({ip})" for app, ip in clients) if clients else "Chưa có")
        o = st["ocr"]
        if not o["available"]:
            self.ocr_label.setText("Bản server này chưa có")
        elif o["state"] == "Sẵn sàng":
            where = "Card đồ hoạ" if o["device"] == "gpu" else "CPU"
            self.ocr_label.setText(f"{where} · {o['ms']} ms mỗi lần quét" if o["ms"] is not None else f"Sẵn sàng · {where}")
        elif o["state"] == "Chưa nạp":
            self.ocr_label.setText("Chưa dùng (tự nạp khi app nhờ quét)")
        else:
            self.ocr_label.setText(o["state"].split(". ")[0])
        tr = st["translator"]
        state = tr["state"].split(". ")[0]   # lỗi dài: chi tiết nằm ở mục Bộ dịch và Nhật ký
        self.tr_state.setText(f"{tr['name']} · {state}")
        if tr["kind"] == "lmstudio":
            self.lm_state.setText(tr["state"])
            busy = bool(tr.get("busy"))
            if self._lm_busy and not busy:
                self._load_models()   # vừa nạp / gỡ xong: cập nhật dấu "đang chạy" trong danh sách
            self._lm_busy = busy
        if tr["kind"] == "builtin":
            self.builtin_info.setText(
                f"Gemma 3 4B đã cài ({tr['model']})." if tr["installed"] else
                'Chưa cài model dịch tích hợp: bấm "Cài đặt model…" ở mục Model & dữ liệu.')
        w = self.server.welcome()["engines"]
        for key, lbl in (("piper", self.piper_label), ("vieneu", self.vieneu_label)):
            e = w.get(key, {})
            if e.get("available"):
                extra = f" · {e['workers']} luồng" if key == "vieneu" and e.get("workers", 1) > 1 else ""
                lbl.setText(f"Đã cài · {len(e['voices'])} giọng{extra}")
            else:
                lbl.setText("Chưa cài")

    def _poll_gpu(self):
        def run():
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                                      "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                                     creationflags=NO_WINDOW).stdout.strip().splitlines()
                used, total, util = (float(x) for x in out[0].split(","))
                self.b.gpu.emit(f"Bộ nhớ {used / 1024:.1f} / {total / 1024:.1f} GB · bận {util:.0f}%")
            except Exception:   # noqa: BLE001 — máy không có card NVIDIA
                self.b.gpu.emit("")
        threading.Thread(target=run, daemon=True).start()

    def _on_gpu(self, text: str):
        if not text:
            self.gpu_timer.stop()
            self.gpu_row.setVisible(False)
            self.status_card.refresh_last()
            return
        self.gpu_label.setText(text)

    def _append_log(self, msg: str):
        self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')}  {msg}")

    # ------------------------------------------------------------------ bộ dịch
    def _apply_translator(self):
        # Làm ở luồng nền: reset phải chờ lúc LM Studio đang nạp model dở (có khi cả phút), làm ngay trên
        # giao diện thì cửa sổ server bị treo tới khi nạp xong.
        srv = self.server
        if srv:
            def run():
                srv.reset_translator()
                srv.warm_up(voices=False)
            threading.Thread(target=run, daemon=True).start()

    def _translator_changed(self, value):
        if value == self.cfg.get("translator"):
            return
        self._set("translator", value)
        self._update_rows()
        self.test_label.setText("")
        self._apply_translator()
        if value == "lmstudio":
            self._load_models()

    def _current_lm_url(self) -> str | None:
        return lan_lm.normalize(self.lm_host.currentData() or self.lm_host.currentText())

    def _lm_host_edited(self):
        url = lan_lm.normalize(self.lm_host.currentText())
        if not url:
            self.test_label.setText("Địa chỉ không hợp lệ.")
            return
        if url != self.cfg.get("lm_url"):
            self._set("lm_url", url)
            self._set("lm_model", "")
            self._load_models()
            if self.cfg.get("translator") == "lmstudio":
                self._apply_translator()

    def _lm_host_picked(self, index: int):
        url = self.lm_host.itemData(index)
        if url and url != self.cfg.get("lm_url"):
            self._set("lm_url", url)
            self._set("lm_model", "")
            self.lm_host.setEditText(self._host_text(url))
            self._load_models()
            if self.cfg.get("translator") == "lmstudio":
                self._apply_translator()

    def _scan(self):
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Đang tìm…")

        def run():
            try:
                self.b.scan_done.emit(lan_lm.scan(), "")
            except Exception as e:   # noqa: BLE001
                self.b.scan_done.emit([], str(e))
        threading.Thread(target=run, daemon=True).start()

    def _on_scan(self, found, err):
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("Tìm máy")
        if err or not found:
            self.test_label.setText(err or f"Không thấy máy nào bật LM Studio. {lan_lm.SETUP_HINT}")
            return
        self.lm_host.clear()
        for f in found:
            tag = " · máy này" if f.is_this_pc else ""
            self.lm_host.addItem(f"{f.host} ({f.models} model){tag}", f.url)
        self.test_label.setText(f"Tìm thấy {len(found)} máy. Chọn máy trong danh sách.")
        self.lm_host.showPopup()

    def _load_models(self):
        url = self.cfg.get("lm_url") or lan_lm.DEFAULT_URL

        def run():
            try:
                self.b.models_done.emit(lan_lm.fetch_models(url), "")
            except Exception as e:   # noqa: BLE001
                self.b.models_done.emit([], lan_lm.explain(e, url))
        threading.Thread(target=run, daemon=True).start()

    def _on_models(self, models, err):
        self.lm_model.clear()
        self.lm_model.addItem("Tự chọn (model LM Studio đang chạy)", "")
        for m in models:
            self.lm_model.addItem(m.id + (" · đang chạy" if m.loaded else ""), m.id)
        want = self.cfg.get("lm_model", "")
        i = self.lm_model.findData(want)
        self.lm_model.setCurrentIndex(max(0, i))
        if err:
            self.test_label.setText(err)

    def _lm_model_picked(self, index: int):
        model = self.lm_model.itemData(index) or ""
        if model != self.cfg.get("lm_model", ""):
            self._set("lm_model", model)
            self._apply_translator()

    def _test(self):
        if not self.server:
            return
        self.test_label.setText("Đang dịch thử…")
        srv = self.server

        def run():
            t0 = time.perf_counter()
            try:
                out = srv.translator().translate(SAMPLE_LINES["en"], "en")
                self.b.test_done.emit(f"OK ({int((time.perf_counter() - t0) * 1000)} ms): {out}")
            except Exception as e:   # noqa: BLE001
                self.b.test_done.emit(f"Lỗi: {e}")
        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------------ giọng đọc, dữ liệu, khởi động
    def _device_changed(self, value):
        if value != self.cfg.get("vieneu_device"):
            self._set("vieneu_device", value)
            self._update_rows()
            if self.server:
                self.server.reconfigure_voices()

    def _threads_changed(self, value):
        if int(value) != int(self.cfg.get("cpu_threads") or 8):
            self._set("cpu_threads", int(value))
            self._update_rows()
            if self.server:
                self.server.reconfigure_voices()

    def _workers_changed(self, value):
        if int(value) != int(self.cfg.get("vieneu_workers", 1) or 1):
            self._set("vieneu_workers", int(value))
            if self.server:
                self.server.reconfigure_voices()

    def _open_setup(self):
        from talivesub.ui_setup import SetupDialog
        dlg = SetupDialog(self.cfg["data_dir"], self)
        dlg.dataChanged.connect(self._data_changed)
        dlg.finished_install.connect(self.restart_server)
        dlg.exec()

    def _data_changed(self, path: str):
        if path and path != self.cfg["data_dir"]:
            self._set("data_dir", path)
            self.data_label.setText(path)
            self.restart_server()

    def _open_data(self):
        p = Path(self.cfg["data_dir"])
        p.mkdir(parents=True, exist_ok=True)
        os.startfile(str(p))   # noqa: S606

    def _autostart_changed(self, on: bool):
        try:
            winutil.set_autostart(on, _exe())
        except OSError as e:
            self._append_log(f"Không đổi được tự bật cùng Windows: {e}")

    # ------------------------------------------------------------------ cửa sổ, khay
    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        if not self._quitting and self.cfg.get("tray_on_close", True) and QSystemTrayIcon.isSystemTrayAvailable():
            e.ignore()
            self.hide()
            if not self._told_tray:
                self._told_tray = True
                self.tray.showMessage(NAME, "Server vẫn chạy dưới khay. Bấm chuột phải vào biểu tượng → Thoát để tắt hẳn.",
                                      QSystemTrayIcon.Information, 4000)
            return
        self.quit()
        e.accept()

    def quit(self):
        self._quitting = True
        if self.server:
            self.server.stop()
            self.server = None
        self.tray.hide()
        QApplication.quit()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="TA-LiveSub Server")
    ap.add_argument("--minimized", action="store_true", help="bật ẩn dưới khay (dùng khi tự bật cùng Windows)")
    a, _ = ap.parse_known_args(argv)

    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TA.LiveSub.Server")
    app = QApplication(sys.argv)
    app.setApplicationName(NAME)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)

    # Chỉ một server: mở lần hai thì đưa cửa sổ đang chạy lên trước rồi thoát.
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(300)
        return 0

    winutil.kill_children_on_exit()
    winutil.keep_awake()
    theme.apply(app)
    w = ServerWindow()
    local = QLocalServer()
    QLocalServer.removeServer(INSTANCE_KEY)
    local.listen(INSTANCE_KEY)
    local.newConnection.connect(lambda: (local.nextPendingConnection(), w.show_window()))
    if not a.minimized:
        w.show()
    return app.exec()
