"""Cửa sổ chính TA-LiveSub cho Windows: bố cục giống bản Mac, giao diện kiểu iOS 18."""
import threading
import time

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QPushButton, QScrollArea, QSlider, QSpinBox,
                               QSplitter, QVBoxLayout, QWidget)

from . import capture, lan_lm, remote, resources, servers, theme
from .audio_in import AudioListener, list_audio_sources
from .autoroi import SubtitleLocator
from .capture import CaptureThread, list_sources
from .hotkeys import GlobalHotkeys
from .engine import Callbacks, Engine
from .models import (API_PROVIDERS, BACKENDS, BACKLOG_POLICIES, LANGUAGES, LOCAL_PROVIDERS, MODES,
                     SPEECH_ENGINES, SUBTITLE_ACTIONS, VERSION, SubtitleLine)
from .ocr import OCREngine
from .remote_backend import RemoteOCR, RemoteSession, RemoteSpeaker, RemoteStream, server_config
from .settings import Settings
from .textutil import TextStabilizer
from .wordfilter import WordFilter
from .setup_manager import ITEMS, has_nvidia, is_installed, vieneu_gpu_ready
from .tts import NeuralVoiceServer, Speaker, WindowsVoice
from .ui_setup import SetupDialog
from .ui_widgets import (Card, HotkeyToast, OverlayWindow, PreviewWidget, RoiOverlay, SegmentedControl, ToggleSwitch, footnote,
                         frame_to_qimage, section)


class Bridge(QObject, Callbacks):
    """Chuyển thông báo từ luồng nền về luồng giao diện."""
    sig_original = Signal(str)
    sig_translation = Signal(str)
    sig_line = Signal(object)
    sig_status = Signal(str)
    sig_ocr = Signal(int, int)
    sig_frame = Signal(object)
    sig_started = Signal(bool, str)
    sig_test = Signal(str)
    sig_roi = Signal(list)
    sig_snap = Signal(object)     # khung phụ đề dò được khi bấm phím tắt (list) hoặc None
    sig_call = Signal(object)     # chạy một hàm trên luồng giao diện (kết quả từ luồng nền)

    def original(self, text): self.sig_original.emit(text)
    def roi_auto(self, roi): self.sig_roi.emit(list(roi))
    def translation(self, text): self.sig_translation.emit(text)
    def line_done(self, line): self.sig_line.emit(line)
    def status(self, text): self.sig_status.emit(text)
    def ocr_stats(self, ms, chars): self.sig_ocr.emit(ms, chars)


def _slider(lo, hi, value, on_change, scale=1.0, width=170):
    s = QSlider(Qt.Horizontal)
    s.setRange(int(lo * scale), int(hi * scale))
    s.setValue(int(round(value * scale)))
    s.setFixedWidth(width)
    s.valueChanged.connect(lambda v: on_change(v / scale))
    return s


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


def _combo(width=210):
    c = QComboBox()
    c.setFixedWidth(width)
    c.setCursor(Qt.PointingHandCursor)
    return c


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"TA-LiveSub {VERSION} – Dịch realtime")
        self.setWindowIcon(QIcon(str(resources.path("icon.png"))))
        self.resize(1240, 820)
        self.s = Settings.load()
        self.bridge = Bridge()
        self.speaker = Speaker()
        self.win_voice = WindowsVoice()
        self.piper = NeuralVoiceServer("piper", self.s.data)
        self.vieneu = NeuralVoiceServer("vieneu", self.s.data)
        # Máy ngoài (TA-LiveSub Server): kết nối luôn mở, tự nối lại; giọng đọc tạo bên đó, phát ra loa máy này.
        self.remote_session = RemoteSession(
            on_state=lambda st, info: self.bridge.sig_call.emit(lambda: self._remote_state(st, info)))
        self.remote_speaker = RemoteSpeaker(self.remote_session, self.speaker)
        # Quét chữ: trên máy này, hoặc nhờ máy ngoài quét (tự quay về máy này khi lỗi / mất kết nối).
        self.ocr = RemoteOCR(OCREngine(self.s.data / "models" / "ocr"), self.remote_session)
        self.engine = Engine(self.ocr, self.speaker, self.bridge)
        # Luồng thẳng (server 1.3): máy này gửi khung hình, máy ngoài quét → dịch → đọc rồi gửi chữ + tiếng về.
        self.remote_stream = RemoteStream(self.remote_session)
        self.remote_stream.on_sentence = self.engine.on_stream_sentence
        self.engine.stream = self.remote_stream
        self._ocr_device_busy = False
        self._remote_voices_key = None
        self._remote_scanning = False
        self.overlay = OverlayWindow()
        self.capture: CaptureThread | None = None
        self.listener: AudioListener | None = None
        self._current_backend = None
        self._running_ui = False
        self._save_timer = QTimer(self, singleShot=True, interval=500)
        self._save_timer.timeout.connect(self.s.save)

        self.bridge.sig_original.connect(self._on_original)
        self.bridge.sig_translation.connect(self._on_translation)
        self.bridge.sig_line.connect(self._on_line)
        self.bridge.sig_status.connect(self._set_status)
        self.bridge.sig_ocr.connect(lambda ms, n: self.ocr_label.setText(
            f"OCR {ms} ms · {n} ký tự" + (" · máy ngoài" if self.ocr.last_remote else "")))
        self.bridge.sig_frame.connect(lambda img: self.preview.set_frame(img))
        self.bridge.sig_started.connect(self._on_started)
        self.bridge.sig_test.connect(self._on_test_result)
        self.bridge.sig_roi.connect(self._on_roi_auto)
        self.bridge.sig_snap.connect(self._on_snap_result)
        self.bridge.sig_call.connect(lambda fn: fn())
        self._lan_scanning = False
        self._last_frame = None      # khung hình mới nhất (cho phím tắt đặt vùng quét)
        self.overlay.moved.connect(self._overlay_moved)

        self._build_ui()
        self._load_into_ui()
        self.apply_speech()
        self.refresh_sources()
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.toggle_run)
        # Phím tắt toàn cục: chỉnh vùng quét ngay trong game, không cần bấm vào app → game không bị tạm dừng.
        self.roi_overlay = RoiOverlay()
        self._roi_overlay_timer = QTimer(self, singleShot=True, interval=8000)
        self._roi_overlay_timer.timeout.connect(self._hide_roi_overlay)
        self.hotkeys = GlobalHotkeys()
        self.hotkey_toast = HotkeyToast()   # thông báo nhỏ trên game khi bấm Ctrl+Shift+F8
        self._run_by_hotkey = False
        self.hotkeys.pressed.connect(self._on_hotkey)
        if self.hotkeys.bad:
            self._set_status(f"Phím tắt {self.hotkeys.bad} đang bị app khác dùng")
        try:   # Windows đổi sáng ↔ tối: đổi theo ngay
            QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _: self._retheme())
        except Exception:
            pass
        if not self.s.setup_prompted and not any(is_installed(k, self.s.data) for k in ITEMS):
            self.s.setup_prompted = True
            self.save()
            QTimer.singleShot(400, self.open_setup)

    # ================================================================ giao diện
    def _build_ui(self):
        self.rows = {}        # tên → (thẻ, dòng) để ẩn/hiện
        self.segments: list[SegmentedControl] = []

        left = QWidget()
        left.setObjectName("page")
        col = QVBoxLayout(left)
        col.setContentsMargins(16, 14, 12, 16)
        col.setSpacing(0)

        # --- tiêu đề lớn
        icon = QLabel()
        icon.setPixmap(QPixmap(str(resources.path("icon.png"))).scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        title = QLabel("TA-LiveSub")
        title.setObjectName("largeTitle")
        sub = QLabel("Dịch phụ đề game & video realtime")
        sub.setObjectName("caption")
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

        # --- chạy trên máy này hay máy ngoài (TA-LiveSub Server)
        col.addWidget(section("Dịch và đọc trên"))
        cr = Card()
        self.compute_seg = SegmentedControl([("Máy này", "local"), ("Máy ngoài", "remote")])
        self.compute_seg.changed.connect(self._compute_changed)
        self.segments.append(self.compute_seg)
        cr.add_row(None, self.compute_seg)
        self.remote_status = QLabel()
        self.remote_status.setWordWrap(True)
        self.remote_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.rows["remote_status"] = (cr, cr.add_row(None, self.remote_status))
        self.remote_host = QLineEdit()
        self.remote_host.setPlaceholderText("Ví dụ 192.168.1.20")
        self.remote_host.setFixedWidth(160)
        self.remote_host.editingFinished.connect(self._remote_host_done)
        self.remote_scan_btn = QPushButton("Tìm máy")
        self.remote_scan_btn.setObjectName("plain")
        self.remote_scan_btn.setCursor(Qt.PointingHandCursor)
        self.remote_scan_btn.setToolTip("Tự dò máy chạy TA-LiveSub Server trong mạng nhà")
        self.remote_scan_btn.clicked.connect(self._remote_scan)
        self.rows["remote_host"] = (cr, cr.add_row("Địa chỉ", _hbox(self.remote_host, self.remote_scan_btn, spacing=6)))
        self.remote_found = _combo(260)
        self.remote_found.activated.connect(self._remote_pick_found)
        self.rows["remote_found"] = (cr, cr.add_row("Máy tìm thấy", self.remote_found))
        self.ocr_seg = SegmentedControl([("Máy này", "local"), ("Máy ngoài", "remote")])
        self.ocr_seg.changed.connect(lambda v: self._set("ocr_where", v, sync=True))
        self.segments.append(self.ocr_seg)
        self.rows["ocr_where"] = (cr, cr.add_row("Quét chữ (OCR)", self.ocr_seg))
        self.ocr_dev_seg = SegmentedControl([("CPU", "cpu"), ("Card đồ hoạ", "gpu")])
        self.ocr_dev_seg.changed.connect(self._ocr_device_changed)
        self.segments.append(self.ocr_dev_seg)
        self.rows["ocr_device"] = (cr, cr.add_row("Máy ngoài quét bằng", self.ocr_dev_seg))
        # Giọng VieNeu trên máy ngoài: chỉnh từ máy này (máy chạy server thường không có màn hình).
        self.rv_threads_seg = SegmentedControl([("8 nhân", 8), ("16 nhân", 16)])
        self.rv_threads_seg.changed.connect(lambda v: self._push_voice_cfg(cpu_threads=int(v)))
        self.segments.append(self.rv_threads_seg)
        self.rows["rv_threads"] = (cr, cr.add_row("CPU cho giọng đọc", self.rv_threads_seg))
        self.rv_workers_seg = SegmentedControl([("1", 1), ("2", 2)])
        self.rv_workers_seg.changed.connect(lambda v: self._push_voice_cfg(vieneu_workers=int(v)))
        self.segments.append(self.rv_workers_seg)
        self.rows["rv_workers"] = (cr, cr.add_row("Số giọng đọc cùng lúc", self.rv_workers_seg))
        self.rv_info = QLabel()
        self.rv_info.setWordWrap(True)
        self.rv_info.setObjectName("caption")
        self.rows["rv_info"] = (cr, cr.add_row(None, self.rv_info))
        self._voice_cfg_busy = False
        self.ocr_where_info = QLabel()
        self.ocr_where_info.setWordWrap(True)
        self.ocr_where_info.setObjectName("caption")
        self.rows["ocr_where_info"] = (cr, cr.add_row(None, self.ocr_where_info))
        col.addWidget(cr)
        self.compute_note = footnote("")
        col.addWidget(self.compute_note)

        # --- dữ liệu
        col.addWidget(section("Model & giọng đọc"))
        c0 = Card()
        setup_btn = QPushButton("Cài đặt model…")
        setup_btn.setObjectName("plain")
        setup_btn.setCursor(Qt.PointingHandCursor)
        setup_btn.clicked.connect(self.open_setup)
        c0.add_row("Model, giọng, Whisper", setup_btn)
        about_btn = QPushButton("Xem…")
        about_btn.setObjectName("plain")
        about_btn.setCursor(Qt.PointingHandCursor)
        about_btn.clicked.connect(self.open_about)
        c0.add_row("Giấy phép & ghi công", about_btn)
        col.addWidget(c0)
        self.data_label = footnote("")
        col.addWidget(self.data_label)

        # --- nguồn
        col.addWidget(section("Nguồn"))
        c1 = Card()
        self.source_combo = _combo(240)
        self.source_combo.currentIndexChanged.connect(self._source_changed)
        refresh = QPushButton("↻")
        refresh.setObjectName("plain")
        refresh.setFixedWidth(34)
        refresh.setToolTip("Quét lại màn hình và cửa sổ")
        refresh.clicked.connect(self.refresh_sources)
        c1.add_row("Hình", _hbox(self.source_combo, refresh, spacing=4))
        self.audio_combo = _combo(240)
        self.audio_combo.currentIndexChanged.connect(
            lambda: self._set("audio_source", self.audio_combo.currentData() or "loopback"))
        self.rows["audio"] = (c1, c1.add_row("Âm thanh", self.audio_combo))
        self.roi_seg = SegmentedControl([("Tự động", "auto"), ("Thủ công", "manual")])
        self.roi_seg.changed.connect(self._roi_mode_changed)
        self.segments.append(self.roi_seg)
        self.rows["roi_mode"] = (c1, c1.add_row("Vùng quét", self.roi_seg))
        self.roi_info = QLabel()
        self.roi_info.setWordWrap(True)
        self.roi_info.setObjectName("caption")
        self.rows["roi_info"] = (c1, c1.add_row(None, self.roi_info))
        col.addWidget(c1)

        # --- chế độ dịch
        col.addWidget(section("Chế độ dịch"))
        c2 = Card()
        self.mode_seg = SegmentedControl([(v, k) for k, v in MODES.items()])
        self.mode_seg.changed.connect(lambda v: self._set("mode", v, sync=True))
        self.segments.append(self.mode_seg)
        c2.add_row(None, self.mode_seg)
        self.action_seg = SegmentedControl([(v[0], k) for k, v in SUBTITLE_ACTIONS.items()])
        self.action_seg.changed.connect(lambda v: self._set("subtitle_action", v, sync=True))
        self.segments.append(self.action_seg)
        self.rows["action"] = (c2, c2.add_row(None, self.action_seg))
        self.action_info = QLabel()
        self.action_info.setWordWrap(True)
        self.action_info.setObjectName("caption")
        self.rows["action_info"] = (c2, c2.add_row(None, self.action_info))
        self.lang_combo = _combo()
        for k, v in LANGUAGES.items():
            self.lang_combo.addItem(v[0], k)
        self.lang_combo.currentIndexChanged.connect(lambda: self._set("language", self.lang_combo.currentData()))
        self.rows["lang"] = (c2, c2.add_row("Ngôn ngữ gốc", self.lang_combo))
        self.interval_label = QLabel()
        self.interval_label.setObjectName("value")
        self.interval_label.setFixedWidth(46)
        self.interval_slider = _slider(0.1, 1.5, self.s.ocr_interval, self._interval_changed, 20, 150)
        self.rows["interval"] = (c2, c2.add_row("Quét mỗi", _hbox(self.interval_slider, self.interval_label)))
        self.stable_spin = QSpinBox()
        self.stable_spin.setRange(1, 5)
        self.stable_spin.setSuffix(" lần")
        self.stable_spin.setFixedWidth(90)
        self.stable_spin.valueChanged.connect(self._stable_changed)
        self.rows["stable"] = (c2, c2.add_row("Chữ đứng yên", self.stable_spin))
        self.scan_info = QLabel()
        self.scan_info.setWordWrap(True)
        self.scan_info.setObjectName("caption")
        self.rows["scan_info"] = (c2, c2.add_row(None, self.scan_info))
        col.addWidget(c2)

        # --- bộ dịch
        col.addWidget(section("Bộ dịch"))
        c3 = Card()
        self.backend_seg = SegmentedControl([(v, k) for k, v in BACKENDS.items()])
        self.backend_seg.changed.connect(lambda v: self._set("backend", v, sync=True))
        self.segments.append(self.backend_seg)
        self.rows["backend"] = (c3, c3.add_row(None, self.backend_seg))
        self.remote_trans = QLabel()
        self.remote_trans.setWordWrap(True)
        self.rows["remote_trans"] = (c3, c3.add_row(None, self.remote_trans))
        self.local_seg = SegmentedControl([(v[0], k) for k, v in LOCAL_PROVIDERS.items()])
        self.local_seg.changed.connect(self._local_provider_changed)
        self.segments.append(self.local_seg)
        self.rows["local_provider"] = (c3, c3.add_row(None, self.local_seg))
        self.builtin_label = QLabel()
        self.builtin_label.setWordWrap(True)
        self.builtin_label.setObjectName("caption")
        self.builtin_btn = QPushButton("Cài đặt…")
        self.builtin_btn.setObjectName("plain")
        self.builtin_btn.clicked.connect(self.open_setup)
        self.rows["builtin"] = (c3, c3.add_row(None, _hbox(self.builtin_label, self.builtin_btn)))
        # LM Studio: tự dò máy chạy LM Studio trong mạng nhà (cổng 1234)
        self.lan_label = QLabel()
        self.lan_label.setWordWrap(True)
        self.lan_label.setObjectName("caption")
        self.lan_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.scan_btn = QPushButton("Tìm máy")
        self.scan_btn.setObjectName("plain")
        self.scan_btn.setCursor(Qt.PointingHandCursor)
        self.scan_btn.setToolTip("Tự dò LM Studio trên máy này và các máy khác trong mạng nhà (cổng 1234)")
        self.scan_btn.clicked.connect(self._lan_scan)
        self.rows["lan"] = (c3, c3.add_row(None, _hbox(self.lan_label, self.scan_btn)))
        self.lan_found = _combo(230)
        self.lan_found.activated.connect(self._lan_pick_found)
        self.rows["lan_found"] = (c3, c3.add_row("Máy tìm thấy", self.lan_found))
        self.local_url = QLineEdit()
        self.local_url.setFixedWidth(230)
        self.local_url.editingFinished.connect(self._local_url_done)
        self.rows["local_url"] = (c3, c3.add_row("Địa chỉ", self.local_url))
        self.local_model = _combo(230)
        self.local_model.setEditable(True)
        self.local_model.currentTextChanged.connect(lambda t: self._set("local_model", t))
        self.rows["local_model"] = (c3, c3.add_row("Model", self.local_model))
        self.api_combo = _combo(230)
        for k, v in API_PROVIDERS.items():
            self.api_combo.addItem(v[0], k)
        self.api_combo.currentIndexChanged.connect(self._api_provider_changed)
        self.rows["api_provider"] = (c3, c3.add_row("Nhà cung cấp", self.api_combo))
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText("Dán API key")
        self.api_key.setFixedWidth(230)
        self.api_key.editingFinished.connect(lambda: self.s.set_api_key(self.api_key.text().strip()))
        self.rows["api_key"] = (c3, c3.add_row("API key", self.api_key))
        self.api_model = _combo(230)
        self.api_model.setEditable(True)
        self.api_model.currentTextChanged.connect(lambda t: self._set("api_model", t))
        self.rows["api_model"] = (c3, c3.add_row("Model", self.api_model))
        self.api_url = QLineEdit()
        self.api_url.setPlaceholderText("Mặc định")
        self.api_url.setFixedWidth(230)
        self.api_url.editingFinished.connect(lambda: self._set("api_base_url", self.api_url.text()))
        self.rows["api_url"] = (c3, c3.add_row("Base URL", self.api_url))
        self.split_toggle = ToggleSwitch()
        self.split_toggle.toggled.connect(lambda v: self._set("split_speaker_names", v, sync=True))
        c3.add_row("Tách tên người nói", self.split_toggle)
        self.names_edit = QLineEdit()
        self.names_edit.setPlaceholderText("Price, Soap, Gaz…")
        self.names_edit.setFixedWidth(230)
        self.names_edit.editingFinished.connect(lambda: self._set("character_names", self.names_edit.text().strip(), speech=True))
        c3.add_row("Tên giữ nguyên", self.names_edit)
        self.test_btn = QPushButton("Thử kết nối")
        self.test_btn.setObjectName("plain")
        self.test_btn.setCursor(Qt.PointingHandCursor)
        self.test_btn.clicked.connect(self.test_connection)
        self.test_label = QLabel()
        self.test_label.setWordWrap(True)
        self.test_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        test_box = QWidget()
        tl = QVBoxLayout(test_box)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(4)
        tl.addWidget(self.test_btn, 0, Qt.AlignLeft)
        tl.addWidget(self.test_label)
        c3.add_row(None, test_box)
        col.addWidget(c3)
        self.names_note = footnote("")
        col.addWidget(self.names_note)

        # --- livestream an toàn (lọc từ vi phạm Nguyên tắc cộng đồng TikTok…)
        col.addWidget(section("Livestream an toàn"))
        c_live = Card()
        self.filter_toggle = ToggleSwitch()
        self.filter_toggle.toggled.connect(lambda v: self._set("live_filter", v, speech=True))
        c_live.add_row("Lọc từ vi phạm", self.filter_toggle)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Từ tự thêm, cách nhau dấu phẩy")
        self.filter_edit.setFixedWidth(230)
        self.filter_edit.editingFinished.connect(
            lambda: self._set("live_filter_words", self.filter_edit.text().strip(), speech=True))
        self.rows["filter_words"] = (c_live, c_live.add_row("Chặn thêm", self.filter_edit))
        col.addWidget(c_live)
        col.addWidget(footnote(
            "Khi bật: model dịch nói giảm từ tục, không dùng mày/tao; từ chửi thề, lăng mạ, chê ngoại hình, miệt thị "
            "(chủng tộc, tôn giáo, giới tính, LGBT, khuyết tật), tình dục, đe doạ / cổ vũ tự tử còn lọt sẽ bị che *** "
            "trên màn hình và không được đọc. Bạo lực trong cốt truyện game vẫn giữ nguyên. Theo Nguyên tắc cộng đồng "
            "TikTok (quấy rối & bắt nạt, ngôn từ thù ghét). Bộ lọc giảm rủi ro chứ không bảo đảm 100%."))

        # --- đọc bản dịch
        col.addWidget(section("Đọc bản dịch"))
        c4 = Card()
        self.speak_toggle = ToggleSwitch()
        self.speak_toggle.toggled.connect(lambda v: self._set("speak_enabled", v, sync=True))
        c4.add_row("Đọc to bản dịch", self.speak_toggle)
        self.names_toggle = ToggleSwitch()
        self.names_toggle.toggled.connect(lambda v: self._set("read_speaker_names", v, speech=True))
        self.rows["read_names"] = (c4, c4.add_row("Đọc cả tên người nói", self.names_toggle))
        self.engine_seg = SegmentedControl([(v, k) for k, v in SPEECH_ENGINES.items()])
        self.engine_seg.changed.connect(lambda v: self._set("speak_engine", v, sync=True))
        self.segments.append(self.engine_seg)
        self.rows["engine"] = (c4, c4.add_row(None, self.engine_seg))
        self.voice_combo = _combo(250)
        self.voice_combo.currentIndexChanged.connect(self._voice_changed)
        self.rows["voice"] = (c4, c4.add_row("Giọng", self.voice_combo))
        self.voice_info = QLabel()
        self.voice_info.setWordWrap(True)
        self.voice_info.setObjectName("caption")
        self.rows["voice_info"] = (c4, c4.add_row(None, self.voice_info))
        self.vieneu_dev_seg = SegmentedControl([("CPU", "cpu"), ("Card đồ hoạ (GPU)", "gpu")])
        self.vieneu_dev_seg.changed.connect(lambda v: self._set("vieneu_device", v, sync=True))
        self.segments.append(self.vieneu_dev_seg)
        self.rows["vieneu_dev"] = (c4, c4.add_row("VieNeu chạy trên", self.vieneu_dev_seg))
        self.vieneu_dev_info = QLabel()
        self.vieneu_dev_info.setWordWrap(True)
        self.vieneu_dev_info.setObjectName("caption")
        self.rows["vieneu_dev_info"] = (c4, c4.add_row(None, self.vieneu_dev_info))
        self.speed_label = QLabel()
        self.speed_label.setObjectName("value")
        self.speed_label.setFixedWidth(46)
        self.speed_slider = _slider(0.8, 1.5, self.s.speak_speed, self._speed_changed, 20, 150)
        self.rows["speed"] = (c4, c4.add_row("Tốc độ", _hbox(self.speed_slider, self.speed_label)))
        self.volume_slider = _slider(0, 1, self.s.speak_volume, lambda v: self._set("speak_volume", v, speech=True), 100, 204)
        self.rows["volume"] = (c4, c4.add_row("Âm lượng", self.volume_slider))
        self.backlog_combo = _combo(250)
        for k, v in BACKLOG_POLICIES.items():
            self.backlog_combo.addItem(v, k)
        self.backlog_combo.currentIndexChanged.connect(lambda: self._set("speak_backlog", self.backlog_combo.currentData(), speech=True))
        self.rows["backlog"] = (c4, c4.add_row("Thoại dồn dập", self.backlog_combo))
        preview_btn = QPushButton("Nghe thử")
        preview_btn.setObjectName("plain")
        preview_btn.setCursor(Qt.PointingHandCursor)
        preview_btn.clicked.connect(self.preview_voice)
        self.rows["preview"] = (c4, c4.add_row(None, _hbox(preview_btn, None)))
        col.addWidget(c4)
        self.audio_note = footnote("Ở chế độ Âm thanh, app tạm không nghe trong lúc đang đọc, "
                                   "để không tự dịch lại giọng đọc của chính nó.")
        col.addWidget(self.audio_note)

        # --- phụ đề nổi
        col.addWidget(section("Khung phụ đề nổi"))
        c5 = Card()
        self.show_orig = ToggleSwitch()
        self.show_orig.toggled.connect(lambda v: self._set("show_original", v, overlay=True))
        c5.add_row("Hiện câu gốc", self.show_orig)
        self.font_slider = _slider(16, 60, self.s.overlay_font_size,
                                   lambda v: self._set("overlay_font_size", int(v), overlay=True), 1, 204)
        c5.add_row("Cỡ chữ", self.font_slider)
        self.opacity_slider = _slider(0, 1, self.s.overlay_opacity,
                                      lambda v: self._set("overlay_opacity", v, overlay=True), 100, 204)
        c5.add_row("Độ mờ nền", self.opacity_slider)
        col.addWidget(c5)
        col.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(left)
        scroll.setMinimumWidth(440)

        self.start_btn = QPushButton("▶  Bắt đầu")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setToolTip("Ctrl+Enter · trong game: Ctrl+Shift+F8")
        self.start_btn.clicked.connect(self.toggle_run)
        self.overlay_btn = QPushButton("Phụ đề nổi")
        self.overlay_btn.setObjectName("tinted")
        self.overlay_btn.setCursor(Qt.PointingHandCursor)
        self.overlay_btn.clicked.connect(self.toggle_overlay)
        brow = QHBoxLayout()
        brow.setContentsMargins(16, 8, 12, 14)
        brow.setSpacing(10)
        brow.addWidget(self.start_btn, 1)
        brow.addWidget(self.overlay_btn)
        left_col = QWidget()
        left_col.setObjectName("page")
        lc = QVBoxLayout(left_col)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.setSpacing(0)
        lc.addWidget(scroll, 1)
        lc.addLayout(brow)

        # --- cột phải
        right = QWidget()
        right.setObjectName("page")
        rc = QVBoxLayout(right)
        rc.setContentsMargins(10, 16, 18, 16)
        rc.setSpacing(10)
        self.preview = PreviewWidget()
        self.preview.roiChanged.connect(self._roi_changed)
        self.status_dot = QLabel("●")
        self.status_label = QLabel("Sẵn sàng")
        self.ocr_label = QLabel("")
        self.ocr_label.setObjectName("caption")
        st = QHBoxLayout()
        st.setContentsMargins(4, 0, 4, 0)
        st.setSpacing(6)
        st.addWidget(self.status_dot)
        st.addWidget(self.status_label, 1)
        st.addWidget(self.ocr_label)
        now = Card()
        self.cur_orig = QLabel("—")
        self.cur_orig.setWordWrap(True)
        self.cur_orig.setObjectName("caption")
        self.cur_trans = QLabel("Bản dịch sẽ hiện ở đây")
        self.cur_trans.setWordWrap(True)
        self.cur_trans.setStyleSheet("font-size: 16pt; font-weight: 600;")
        nb = QWidget()
        nl = QVBoxLayout(nb)
        nl.setContentsMargins(0, 2, 0, 2)
        nl.setSpacing(4)
        nl.addWidget(self.cur_orig)
        nl.addWidget(self.cur_trans)
        now.add_row(None, nb)
        self.history = QListWidget()
        self.history.setWordWrap(True)
        self.history.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        clear = QPushButton("Xoá")
        clear.setObjectName("plain")
        clear.setCursor(Qt.PointingHandCursor)
        clear.clicked.connect(self._clear_history)
        hrow = QHBoxLayout()
        hrow.setContentsMargins(0, 0, 0, 0)
        hrow.addWidget(section("Lịch sử"), 1)
        hrow.addWidget(clear, 0, Qt.AlignBottom)
        rc.addWidget(self.preview, 5)
        rc.addLayout(st)
        rc.addWidget(now)
        rc.addLayout(hrow)
        rc.addWidget(self.history, 3)

        split = QSplitter()
        split.addWidget(left_col)
        split.addWidget(right)
        split.setSizes([460, 780])
        split.setChildrenCollapsible(False)
        self.setCentralWidget(split)
        self._paint_status(False)

    def _retheme(self):
        theme.apply(QApplication.instance())
        for seg in self.segments:
            seg.restyle()
        self._paint_status(self._running_ui)
        self.update()

    def _paint_status(self, running):
        p = theme.current()
        self.status_dot.setStyleSheet(f"color: {p.green if running else p.tertiary}; font-size: 10pt;")

    def _set_status(self, text):
        self.status_label.setText(text)

    def _load_into_ui(self):
        s = self.s

        def pick(combo, value):
            i = combo.findData(value)
            if i >= 0:
                combo.setCurrentIndex(i)
        for w in (self.lang_combo, self.api_combo, self.backlog_combo):
            w.blockSignals(True)
        self.compute_seg.set_value(s.compute)
        self.ocr_seg.set_value(s.ocr_where)
        self.ocr_dev_seg.set_value(s.remote_ocr_device)
        self.remote_host.setText(s.remote_host)
        self.mode_seg.set_value(s.mode)
        self.action_seg.set_value(s.subtitle_action)
        self.roi_seg.set_value(s.roi_mode)
        self.backend_seg.set_value(s.backend)
        self.local_seg.set_value(s.local_provider)
        self.engine_seg.set_value(s.speak_engine)
        self.vieneu_dev_seg.set_value(s.vieneu_device)
        pick(self.lang_combo, s.language)
        pick(self.api_combo, s.api_provider)
        pick(self.backlog_combo, s.speak_backlog)
        for w in (self.lang_combo, self.api_combo, self.backlog_combo):
            w.blockSignals(False)
        self.stable_spin.setValue(s.stable_frames)
        self.local_url.setText(s.local_base_url)
        self._fill_models(self.local_model, LOCAL_PROVIDERS[s.local_provider][3], s.local_model)
        # Đọc API key từ kho mật khẩu Windows mất ~0,8 s: để sau khi cửa sổ đã hiện, app mở nhanh hơn.
        QTimer.singleShot(400, lambda: self.api_key.setText(self.s.api_key()) if not self.api_key.text() else None)
        self._fill_models(self.api_model, API_PROVIDERS[s.api_provider][3], s.api_model)
        self.api_url.setText(s.api_base_url)
        self.speak_toggle.setChecked(s.speak_enabled)
        self.names_toggle.setChecked(s.read_speaker_names)
        self.split_toggle.setChecked(s.split_speaker_names)
        self.names_edit.setText(s.character_names)
        self.filter_toggle.setChecked(s.live_filter)
        self.filter_edit.setText(s.live_filter_words)
        self.show_orig.setChecked(s.show_original)
        self.preview.auto = s.roi_mode == "auto"
        self.preview.set_roi(s.roi_auto if self.preview.auto else s.roi, emit=False)
        self.engine.auto_roi = self.preview.auto
        self.audio_combo.blockSignals(True)
        for key, name in list_audio_sources():
            self.audio_combo.addItem(name, key)
        pick(self.audio_combo, s.audio_source)
        self.audio_combo.blockSignals(False)
        self._interval_changed(s.ocr_interval)
        self._speed_changed(s.speak_speed)
        self.overlay.apply_style(s.overlay_font_size, s.overlay_opacity, s.show_original)
        if len(s.overlay_geometry) == 4:
            self.overlay.setGeometry(*s.overlay_geometry)
        self.lan_label.setText("Bấm “Tìm máy” để tự dò LM Studio trên máy này và các máy khác trong mạng nhà.")
        self._sync()
        if s.compute == "remote":
            self.remote_session.use(s.remote_host)
            if not s.remote_host:
                QTimer.singleShot(600, self._remote_scan)
        if s.backend == "local" and s.local_provider == "lmstudio":
            QTimer.singleShot(600, self._lan_fetch_models)   # hiện danh sách model thật của LM Studio

    @staticmethod
    def _fill_models(combo, suggestions, current):
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(suggestions)
        combo.setCurrentText(current)
        combo.blockSignals(False)

    def _show(self, name, visible):
        card, row = self.rows[name]
        row.setVisible(visible)
        card.refresh_last()

    def _sync(self):
        """Ẩn/hiện các dòng theo lựa chọn hiện tại."""
        s = self.s
        self.data_label.setText(f"Lưu tại: {s.data_dir}")
        audio = s.mode == "audio"
        read_only = not audio and s.subtitle_action == "read"
        self._show("audio", audio)
        self._show("action", not audio)
        self._show("roi_mode", not audio)
        self._show("roi_info", not audio)
        self.roi_info.setText("Vùng vàng tự dời tới chỗ game hiện phụ đề (dò vài giây sau khi có câu thoại đầu tiên). "
                              "Tự kéo vùng vàng là chuyển sang Thủ công." if s.roi_mode == "auto" else
                              "Tự kéo vùng vàng trong khung xem trước cho trùng chỗ phụ đề của game.")
        self.roi_info.setText(self.roi_info.text() + "\nPhím tắt dùng ngay trong game (game không bị tạm dừng): "
                              "Ctrl+Shift+F8 Bắt đầu / Dừng · Ctrl+Shift+F9 đặt vùng quét theo phụ đề đang hiện · "
                              "Ctrl+Shift+F10 hiện khung vàng trên game để chỉnh bằng phím.")
        self._show("action_info", not audio)
        self._show("lang", not read_only)
        self.action_info.setText(SUBTITLE_ACTIONS[s.subtitle_action][1])
        self._show("interval", not audio)
        self._show("stable", not audio)
        self._show("scan_info", not audio)
        far = s.compute == "remote"
        self._show("remote_status", far)
        self._show("remote_host", far)
        self._show("remote_found", far and self.remote_found.count() > 0)
        self._show("ocr_where", far and not audio)
        self._show("ocr_where_info", far and not audio)
        # Chọn CPU / card chỉ có ở Dịch game: chữ tiếng Việt (Đọc sub) chỉ quét được bằng CPU (Tesseract).
        self._show("ocr_device", far and not audio and s.ocr_where == "remote" and not read_only)
        self.ocr.enabled = far and not audio and s.ocr_where == "remote"
        self.ocr.warm()   # bật quét chữ trên máy ngoài: nhờ server nạp sẵn (không làm gì nếu đang tắt / chưa nối)
        self.compute_note.setText(
            "Máy ngoài: máy khác trong mạng nhà chạy TA-LiveSub Server làm phần nặng (model dịch, giọng đọc). "
            "Máy này chụp hình, hiện phụ đề và phát tiếng (quét chữ ở máy này hay máy ngoài: chọn ở trên) → nhẹ hơn khi "
            "vừa chơi game vừa livestream. "
            "Mất kết nối giữa chừng: app tự dịch tạm trên máy này (nếu đã cài model) và tự nối lại." if far else
            "Máy này: dịch và đọc ngay trên máy này. Có máy khác chạy TA-LiveSub Server thì chọn Máy ngoài.")
        self._paint_remote()
        local = s.backend == "local"
        builtin = s.local_provider == "builtin"
        mine = not far
        self._show("backend", mine)
        self._show("remote_trans", far)
        self._show("local_provider", mine and local)
        self._show("builtin", mine and local and builtin)
        self._show("local_url", mine and local and not builtin)
        self._show("local_model", mine and local and not builtin)
        lmstudio = mine and local and s.local_provider == "lmstudio"
        self._show("lan", lmstudio)
        self._show("lan_found", lmstudio and self.lan_found.count() > 0)
        for k in ("api_provider", "api_key", "api_model", "api_url"):
            self._show(k, mine and not local)
        if is_installed("llm", s.data):
            self.builtin_label.setText("gemma 3 4B chạy ngay trong app, không cần LM Studio. Bấm Bắt đầu là app tự bật model.")
            self.builtin_label.setObjectName("caption")
            self.builtin_btn.hide()
        else:
            self.builtin_label.setText("Chưa cài model dịch tích hợp.")
            self.builtin_label.setObjectName("warn")
            self.builtin_btn.show()
        self.builtin_label.style().unpolish(self.builtin_label)
        self.builtin_label.style().polish(self.builtin_label)
        speak = s.speak_enabled
        for k in ("read_names", "engine", "voice", "voice_info", "speed", "volume", "backlog", "preview"):
            self._show(k, speak)
        self._show("read_names", speak and s.split_speaker_names)
        self.names_note.setText(
            'Tách tên: phụ đề dạng "Tên: lời thoại" giữ nguyên tên, chỉ dịch lời thoại, app tự nhớ tên. '
            'Tắt nếu game có dòng kiểu "Press E: Open" bị nhận nhầm là tên. ' if s.split_speaker_names else
            "Tách tên đang tắt: dịch nguyên cả dòng phụ đề. ")
        self.names_note.setText(self.names_note.text() +
                                "Tên giữ nguyên: tên nhân vật không được dịch, dùng cho game không ghi tên người nói "
                                "hoặc tên hay bị dịch nhầm (Price → Giá).")
        self.audio_note.setVisible(speak and audio)
        vieneu_on = speak and s.speak_engine == "vieneu" and self.vieneu.available and not far
        self._show("vieneu_dev", vieneu_on)
        self._show("vieneu_dev_info", vieneu_on)
        if vieneu_on:
            self.vieneu_dev_info.setText(self._vieneu_device_note())
        self._fill_voices()

    def _vieneu_device_note(self) -> str:
        if self.s.vieneu_device == "gpu":
            if not has_nvidia():
                return "⚠️ Máy này không có card NVIDIA → VieNeu vẫn chạy trên CPU."
            if not vieneu_gpu_ready(self.s.data):
                return ('⚠️ Chưa cài "VieNeu chạy trên card NVIDIA" → đang chạy tạm trên CPU. '
                        'Bấm "Cài đặt model…" và bật mục đó (~3,5 GB).')
            return ("Card đồ hoạ: nhẹ CPU, chiếm thêm ~1,5 GB VRAM. Hợp với máy CHỈ để dịch "
                    "(nhận hình từ máy chơi game qua capture card).")
        return ("CPU: giữ trọn VRAM cho game — hợp khi vừa chơi vừa dịch trên cùng máy. "
                "Máy chỉ để dịch (capture card) có card NVIDIA thì chọn Card đồ hoạ.")

    def _fill_voices(self):
        s = self.s
        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        eng = s.speak_engine
        if eng == "windows":
            self.voice_combo.addItem("Mặc định (tiếng Việt nếu có)", "")
            for n in WindowsVoice.voices():
                self.voice_combo.addItem(n, n)
            i = self.voice_combo.findData(s.windows_voice)
            self.voice_combo.setCurrentIndex(max(i, 0))
            self.voice_combo.setEnabled(True)
            self.voice_info.setText("Giọng có sẵn của Windows. Muốn có giọng tiếng Việt (Microsoft An): "
                                    "Cài đặt → Thời gian & ngôn ngữ → Ngôn ngữ → thêm Tiếng Việt.")
        elif s.compute == "remote":
            voices = self._remote_voices(eng)
            for male in (True, False):
                for v in voices:
                    if bool(v.get("male")) == male:
                        self.voice_combo.addItem(f"{v.get('name', v['id'])} — {v.get('detail', '')}", v["id"])
            want = s.piper_voice if eng == "piper" else s.vieneu_voice
            i = self.voice_combo.findData(want)
            self.voice_combo.setCurrentIndex(max(i, 0))
            self.voice_combo.setEnabled(bool(voices))
            if voices:
                self.voice_info.setText("Giọng tạo trên máy ngoài, phát ra loa máy này. Máy ngoài tạo sẵn giọng câu "
                                        "sau trong lúc câu trước đang đọc.")
            elif self.remote_session.connected:
                self.voice_info.setText("Máy ngoài chưa cài bộ giọng này: mở TA-LiveSub Server trên máy đó để cài.")
            else:
                self.voice_info.setText("Danh sách giọng sẽ hiện khi kết nối được máy ngoài.")
        else:
            backend = self.piper if eng == "piper" else self.vieneu
            if backend.available:
                self.voice_combo.setEnabled(True)
                for male in (True, False):
                    for v in backend.voices:
                        if v.male == male:
                            self.voice_combo.addItem(f"{v.name} — {v.detail}", v.id)
                want = s.piper_voice if eng == "piper" else s.vieneu_voice
                i = self.voice_combo.findData(want)
                self.voice_combo.setCurrentIndex(max(i, 0))
                self.voice_info.setText("Piper: rất nhanh (~0,2 giây/câu), chạy offline." if eng == "piper" else
                                        "VieNeu-TTS v3 Turbo: tự nhiên nhất, 48 kHz. Lần đầu bật cần vài giây để nạp model.")
            else:
                self.voice_combo.setEnabled(False)
                self.voice_info.setText('Chưa cài bộ giọng này, app đang dùng tạm giọng Windows. Bấm "Cài đặt model…".')
        self.voice_combo.blockSignals(False)

    # ================================================================ lưu cài đặt
    def save(self):
        self._save_timer.start()

    def _set(self, name, value, sync=False, speech=False, overlay=False):
        if getattr(self.s, name) == value:
            return
        setattr(self.s, name, value)
        self.save()
        if sync:
            self._sync()
        if sync or speech:
            self.apply_speech()
        if overlay:
            self.overlay.apply_style(self.s.overlay_font_size, self.s.overlay_opacity, self.s.show_original)

    def _interval_changed(self, v):
        v = round(v, 2)
        self.interval_label.setText(f"{v:.2f} s")
        self._set("ocr_interval", v)
        self.engine.update_interval(v)
        self._update_scan_info()

    def _stable_changed(self, v):
        self._set("stable_frames", v)
        self.engine.update_stable(v)
        self._update_scan_info()

    def _update_scan_info(self):
        if not hasattr(self, "scan_info"):
            return
        n, iv = self.s.stable_frames, self.s.ocr_interval
        wait = iv * (n - 1) if n < 2 else max(iv * (n - 1), TextStabilizer.MIN_STABLE_SECONDS)
        text = (f"Chờ phụ đề đứng yên ≈ {wait + iv / 2:.2f} s rồi mới dịch. Câu hiện lâu trên màn hình chỉ đọc 1 lần. ")
        if n < 2:
            text += "⚠️ 1 lần: nhanh nhất, nhưng game hiện chữ kiểu gõ từng từ sẽ bị đọc từng mẩu — khi đó đặt 2–3 lần."
        else:
            text += "Game hiện chữ kiểu gõ từng từ mà vẫn bị đọc từng mẩu: tăng số lần lên."
        self.scan_info.setText(text)

    def _speed_changed(self, v):
        v = round(v, 2)
        self.speed_label.setText(f"×{v:.2f}")
        self._set("speak_speed", v, speech=True)

    def _roi_changed(self, roi):
        """Người dùng tự kéo vùng vàng → luôn là chỉnh thủ công."""
        if self.s.roi_mode == "auto":
            self.s.roi_mode = "manual"
            self.roi_seg.set_value("manual")
            self.engine.auto_roi = self.preview.auto = False
            self._set_status("Đã chuyển vùng quét sang Thủ công")
            self._sync()
        self._set("roi", [round(x, 4) for x in roi])
        self.engine.update_roi(roi)

    def _roi_mode_changed(self, mode):
        self._set("roi_mode", mode, sync=True)
        auto = mode == "auto"
        self.engine.auto_roi = self.preview.auto = auto
        roi = self.s.roi_auto if auto else self.s.roi
        self.preview.set_roi(roi, emit=False)
        self.engine.update_roi(roi)

    # ================================================================ phím tắt trong game
    ADJUST_HINT = "Ctrl+Shift + mũi tên: dời · PgUp/PgDn: cao/thấp · Home/End: rộng/hẹp · F10: xong"

    def _roi_screen_rect(self, roi):
        """Vùng quét (0..1 theo nguồn hình) → QRect trên màn hình (toạ độ Qt), hoặc None."""
        kind, _, ident = (self.s.video_source or "").partition(":")
        try:
            if kind == "window":
                l, t, r, b = capture._window_rect(int(ident))
            elif kind == "display":
                import mss
                with mss.mss() as sct:
                    mons = sct.monitors
                m = mons[int(ident)] if ident.isdigit() and int(ident) < len(mons) else mons[1]
                l, t, r, b = m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"]
            else:
                return None
        except Exception:   # noqa: BLE001
            return None
        if r - l <= 0 or b - t <= 0:
            return None
        x, y, w, h = roi
        px, py, pw, ph = l + x * (r - l), t + y * (b - t), w * (r - l), h * (b - t)
        cx, cy = px + pw / 2, py + ph / 2
        for sc in QGuiApplication.screens():     # điểm ảnh thật → toạ độ Qt (màn hình phóng to 125%, 150%…)
            g, dpr = sc.geometry(), sc.devicePixelRatio()
            if g.x() <= cx < g.x() + g.width() * dpr and g.y() <= cy < g.y() + g.height() * dpr:
                return QRect(int(g.x() + (px - g.x()) / dpr), int(g.y() + (py - g.y()) / dpr),
                             int(pw / dpr), int(ph / dpr))
        return QRect(int(px), int(py), int(pw), int(ph))

    def _show_roi_overlay(self, message):
        rect = self._roi_screen_rect(self.preview.roi)
        if rect is None:
            self._set_status("Phím tắt vùng quét: chưa chọn nguồn hình (cửa sổ game hoặc màn hình)")
            return
        self.roi_overlay.show_box(rect, message)
        self.hotkeys.set_adjust(True)
        self._roi_overlay_timer.start()

    def _hide_roi_overlay(self):
        self._roi_overlay_timer.stop()
        self.roi_overlay.hide()
        self.hotkeys.set_adjust(False)

    def _on_hotkey(self, name):
        if name == "run":   # Bắt đầu / Dừng ngay trong game, không cần mở app
            if self.engine.running or self.start_btn.text().startswith("⏳"):
                self.stop()
                self.hotkey_toast.flash("■  TA-LiveSub: đã dừng")
            else:
                self._run_by_hotkey = True
                self.hotkey_toast.flash("⏳  TA-LiveSub: đang chuẩn bị…", 30)
                self.start()
            return
        if name == "toggle":
            if self.roi_overlay.isVisible():
                self._hide_roi_overlay()
            else:
                self._show_roi_overlay(self.ADJUST_HINT)
            return
        if name == "snap":
            frame = self._last_frame
            if frame is None:
                self._set_status("Phím tắt vùng quét: chưa có hình từ game, hãy chọn nguồn hình trong app")
                return
            self._show_roi_overlay("Đang tìm phụ đề…")

            def run():
                try:
                    boxes = self.ocr.detect_subtitles(frame)
                except Exception:   # noqa: BLE001
                    boxes = []
                self.bridge.sig_snap.emit(boxes or None)
            threading.Thread(target=run, daemon=True).start()
            return
        if not self.roi_overlay.isVisible():
            return
        x, y, w, h = self.preview.roi
        st = 0.01
        if name == "left":
            x -= st
        elif name == "right":
            x += st
        elif name == "up":
            y -= st
        elif name == "down":
            y += st
        elif name == "taller":
            y, h = y - st / 2, h + st
        elif name == "shorter":
            y, h = y + st / 2, h - st
        elif name == "wider":
            x, w = x - st, w + 2 * st
        elif name == "narrower":
            x, w = x + st, w - 2 * st
        self.preview.set_roi([x, y, w, h], emit=True)   # → _roi_changed: chuyển sang Thủ công và lưu lại
        self._show_roi_overlay(self.ADJUST_HINT)

    def _on_snap_result(self, boxes):
        if not boxes:
            self._show_roi_overlay("Chưa thấy phụ đề: bấm lại Ctrl+Shift+F9 lúc phụ đề đang hiện")
            return
        if self.s.roi_mode == "auto":
            roi = self.engine.locator.seed(boxes)
            self.engine.update_roi(roi)
            self._on_roi_auto(roi)
        else:
            self.preview.set_roi(SubtitleLocator._fit(boxes), emit=True)
        self._show_roi_overlay("✓ Đã đặt vùng quét theo phụ đề · " + self.ADJUST_HINT)

    def _on_roi_auto(self, roi):
        """Engine vừa dò ra chỗ phụ đề mới."""
        if self.s.roi_mode != "auto":
            return
        self.preview.set_roi(roi, emit=False)
        self._set("roi_auto", [round(x, 4) for x in roi])

    def _local_provider_changed(self, provider):
        self.s.set_local_provider(provider)
        self.local_url.setText(self.s.local_base_url)
        self._fill_models(self.local_model, LOCAL_PROVIDERS[self.s.local_provider][3], self.s.local_model)
        self.save()
        self._sync()
        if provider == "lmstudio":
            if self.s.local_base_url.rstrip("/") == lan_lm.DEFAULT_URL and not self.lan_found.count():
                self._lan_scan()          # chưa chọn máy nào: tự dò luôn
            else:
                self._lan_fetch_models()

    def _local_url_done(self):
        raw = self.local_url.text().strip()
        if self.s.local_provider != "lmstudio":
            self._set("local_base_url", raw)
            return
        url = lan_lm.normalize(raw)
        if not url:
            self.lan_label.setText("✗ Địa chỉ không hợp lệ. Ví dụ: 192.168.1.20 hoặc http://192.168.1.20:1234/v1")
            return
        self.local_url.setText(url)
        if url != self.s.local_base_url:
            self._set("local_base_url", url)
            self._lan_fetch_models()

    # ================================================================ máy ngoài (TA-LiveSub Server)
    def _compute_changed(self, v):
        if v == self.s.compute:
            return
        if self.engine.running or self.start_btn.text().startswith("⏳"):
            self.stop()   # đổi chỗ chạy giữa chừng: dừng, bấm Bắt đầu lại
        self.s.compute = v
        self.save()
        self.test_label.setText("")
        self.remote_session.use(self.s.remote_host if v == "remote" else None)
        if v == "local":
            self._current_backend = None   # về máy này: nạp sẵn giọng đọc của máy này
        self._sync()
        self.apply_speech()
        if v == "remote" and not self.s.remote_host:
            self._remote_scan()

    def _remote_host_done(self):
        host = self.remote_host.text().strip()
        for pre in ("http://", "https://", "tcp://"):
            if host.lower().startswith(pre):
                host = host[len(pre):]
        host = host.split("/")[0].split(":")[0].strip()
        self.remote_host.setText(host)
        if host == self.s.remote_host:
            return
        self._set("remote_host", host)
        if self.s.compute == "remote":
            self.remote_session.use(host)
        self._paint_remote()

    def _remote_scan(self):
        if self._remote_scanning:
            return
        self._remote_scanning = True
        self.remote_scan_btn.setEnabled(False)
        self.remote_scan_btn.setText("Đang tìm…")
        if not self.remote_session.connected:
            self.remote_status.setText("Đang dò máy chạy TA-LiveSub Server trong mạng nhà (vài giây)…")

        def work():
            try:
                found = remote.scan()
            except Exception:   # noqa: BLE001
                found = []
            self.bridge.sig_call.emit(lambda: self._remote_scan_done(found))
        threading.Thread(target=work, daemon=True).start()

    def _remote_scan_done(self, found):
        self._remote_scanning = False
        self.remote_scan_btn.setEnabled(True)
        self.remote_scan_btn.setText("Tìm máy")
        self.remote_found.clear()
        for ip, w in found:
            name = "Máy này" if ip == "127.0.0.1" else (w.get("host") or ip)
            self.remote_found.addItem(f"{name} ({ip})", ip)
        if found and self.s.remote_host not in [ip for ip, _ in found]:
            # Ưu tiên máy khác trong mạng (máy này chạy server thì xếp sau)
            i = next((k for k, (ip, _) in enumerate(found) if ip != "127.0.0.1"), 0)
            self.remote_found.setCurrentIndex(i)
            self._remote_pick_found(i)
        elif found:
            self.remote_found.setCurrentIndex(self.remote_found.findData(self.s.remote_host))
        self._sync()
        if not found and not self.remote_session.connected:
            self.remote_status.setObjectName("bad")
            self.remote_status.setText("Không thấy máy nào chạy TA-LiveSub Server. Kiểm tra máy đó đã mở server "
                                       "và cùng mạng nhà, hoặc gõ thẳng IP máy đó vào ô Địa chỉ.")
            self._repolish(self.remote_status)

    def _remote_pick_found(self, _i):
        ip = self.remote_found.currentData()
        if ip and ip != self.s.remote_host:
            self.remote_host.setText(ip)
            self._remote_host_done()

    def _remote_voices(self, engine: str) -> list:
        info = (self.remote_session.welcome.get("engines") or {}).get(engine) or {}
        return info.get("voices") or [] if info.get("available", True) else []

    def _ocr_device_changed(self, v):
        if v != self.s.remote_ocr_device:
            self.s.remote_ocr_device = v
            self.save()
        self._push_ocr_device()

    def _push_ocr_device(self):
        """Báo máy ngoài quét chữ bằng card hay CPU theo lựa chọn ở máy này (máy chạy server không có màn hình)."""
        o = self.remote_session.welcome.get("ocr") or {}
        want = self.s.remote_ocr_device
        if self._ocr_device_busy or not self.remote_session.connected or o.get("want") in (want, None):
            self._paint_ocr_where()
            return   # đã đúng, hoặc bản server cũ (không nhận đổi từ xa)
        self._ocr_device_busy = True

        def run():
            try:
                self.ocr.set_device(want)
            finally:
                self._ocr_device_busy = False
                self.bridge.sig_call.emit(self._paint_ocr_where)
        threading.Thread(target=run, daemon=True).start()

    def _paint_voice_cfg(self):
        """Hiện số nhân CPU / số giọng VieNeu cùng lúc đang dùng trên máy ngoài (đọc từ server, không ghi đè)."""
        if not hasattr(self, "rv_info"):
            return
        v = self.remote_session.welcome.get("voice_cfg") or {}
        show = self.s.compute == "remote" and self.remote_session.connected and bool(v.get("adjustable"))
        threads, workers = int(v.get("cpu_threads") or 8), int(v.get("workers") or 1)
        if show and not self._voice_cfg_busy:
            self.rv_threads_seg.set_value(16 if threads >= 16 else 8)
            self.rv_workers_seg.set_value(workers)
        self._show("rv_threads", show)
        self._show("rv_workers", show and threads >= 16)
        self._show("rv_info", show)
        if show:
            self.rv_info.setText(
                ("Đang đổi giọng đọc trên máy ngoài (khởi động lại vài giây)…\n" if self._voice_cfg_busy else "")
                + "Giọng VieNeu trên máy ngoài. 16 nhân: mỗi câu nhanh hơn một chút. 2 giọng cùng lúc (mỗi giọng 8 nhân): "
                "câu sau được tạo giọng trong lúc câu trước đang đọc, đỡ dồn khi thoại liên tục; tốn thêm khoảng 2 GB RAM "
                "trên máy ngoài. Đổi lúc đang đọc thì câu đang đọc có thể bị bỏ.")

    def _push_voice_cfg(self, **changes):
        if self._voice_cfg_busy or not self.remote_session.connected:
            return
        self._voice_cfg_busy = True
        self._paint_voice_cfg()

        def run():
            info = server_config(self.remote_session, **changes)
            if info and info.get("voice"):
                self.remote_session.welcome["voice_cfg"] = info["voice"]
                self.remote_speaker._rates.clear()   # tốc độ tạo tiếng đổi theo: đo lại
            elif info is None:
                self.bridge.status("Máy ngoài chưa đổi được cài đặt giọng đọc (bản server cũ hoặc mất kết nối)")
            self._voice_cfg_busy = False
            self.bridge.sig_call.emit(self._paint_voice_cfg)
        threading.Thread(target=run, daemon=True).start()

    def _remote_state(self, state, info):
        if self.s.compute != "remote":
            return
        self._paint_remote()
        if state == "connected":
            self._push_ocr_device()
        engines = self.remote_session.welcome.get("engines") or {}
        key = repr([(k, [v.get("id") for v in e.get("voices") or []]) for k, e in sorted(engines.items())])
        if key != self._remote_voices_key:   # danh sách giọng của máy ngoài vừa có / vừa đổi
            self._remote_voices_key = key
            self._fill_voices()
            self.apply_speech()

    def _paint_remote(self):
        if not hasattr(self, "remote_status"):
            return
        s, rs = self.s, self.remote_session
        w = rs.welcome or {}
        t = w.get("translator") or {}
        name = t.get("name") or "?"
        state = t.get("state") or ""
        if not s.remote_host:
            text, obj = "Nhập IP máy chạy TA-LiveSub Server, hoặc bấm Tìm máy.", "caption"
        elif rs.connected:
            ping = "" if rs.ping_ms is None else f" · phản hồi {rs.ping_ms:.0f} ms" if rs.ping_ms >= 1 else " · phản hồi <1 ms"
            voices = ", ".join(f"{e.get('name', k)} {'✓' if e.get('available') else '✗ chưa cài'}"
                               for k, e in (w.get("engines") or {}).items())
            text = (f"● Đã kết nối {w.get('host') or s.remote_host} ({s.remote_host}){ping}\n"
                    f"Dịch: {name}{' · ' + state if state else ''}\nGiọng: {voices or '—'}")
            obj = "ok"
        elif rs.error:
            text, obj = f"● {rs.error}. Đang thử nối lại…", "bad"
        else:
            text, obj = f"Đang kết nối {s.remote_host}…", "caption"
        self.remote_status.setText(text)
        if self.remote_status.objectName() != obj:
            self.remote_status.setObjectName(obj)
            self._repolish(self.remote_status)
        self._paint_ocr_where()
        self._paint_voice_cfg()
        if rs.connected:
            warn = not t.get("installed", True) or state.startswith("Lỗi")
            self.remote_trans.setText(f"Dịch trên máy ngoài: {name}" + (f" · {state}" if state else "") +
                                      ("" if warn else "\nĐổi bộ dịch trong cửa sổ TA-LiveSub Server trên máy đó."))
            obj = "warn" if warn else "caption"
        else:
            self.remote_trans.setText("Dịch trên máy ngoài (chưa kết nối).")
            obj = "warn"
        if self.remote_trans.objectName() != obj:
            self.remote_trans.setObjectName(obj)
            self._repolish(self.remote_trans)

    def _paint_ocr_where(self):
        s, o = self.s, self.ocr.server_info()
        if s.ocr_where != "remote":
            text = ("Máy này quét chữ (dùng CPU máy này, khoảng vài luồng mỗi lần quét). Chọn Máy ngoài để máy này "
                    "chỉ chụp hình và cắt vùng phụ đề gửi đi → nhẹ CPU hơn nhiều.")
        elif not self.remote_session.connected:
            text = "Chưa kết nối máy ngoài: tạm quét chữ trên máy này."
        elif not o.get("available"):
            text = "TA-LiveSub Server trên máy ngoài chưa có bộ quét chữ (cài bản server mới) → đang quét trên máy này."
        elif s.subtitle_action == "read" and s.mode != "audio":
            text = ("Đọc sub: máy ngoài quét chữ tiếng Việt bằng CPU (chữ Việt chỉ quét được bằng CPU). Quét trên máy "
                    "này thường nhanh hơn một chút; chọn Máy này nếu thấy đọc chậm.")
        elif o.get("state") == "Sẵn sàng":
            where = "card đồ hoạ" if o.get("device") == "gpu" else "CPU"
            ms = f", khoảng {o['ms']} ms mỗi lần" if o.get("ms") is not None else ""
            note = ""
            if self.s.remote_ocr_device == "gpu" and o.get("device") == "cpu" and o.get("want") == "gpu":
                note = " Máy ngoài không dùng được card đồ hoạ để quét chữ nên đang quét bằng CPU."
            elif o.get("want") is None:
                note = " (Bản server này chưa cho chọn CPU / card: cài TA-LiveSub Server 1.3.)"
            text = (f"Máy ngoài quét chữ bằng {where}{ms}.{note} Máy này chỉ chụp hình và cắt vùng phụ đề. Máy ngoài "
                    "trả lời chậm hay mất kết nối thì app tự quét trên máy này.")
        elif str(o.get("state", "")).startswith("Lỗi"):
            text = f"Máy ngoài quét chữ lỗi ({o['state']}) → đang quét trên máy này."
        else:
            text = "Máy ngoài nạp bộ quét chữ ở lần dùng đầu (vài giây); trong lúc đó quét trên máy này."
        self.ocr_where_info.setText(text)

    def _local_translator_factory(self):
        """Bộ dịch dự phòng của máy này khi mất kết nối máy ngoài; None nếu máy này chưa có."""
        s = self.s
        if s.backend == "local" and s.local_provider == "builtin":
            if not is_installed("llm", s.data):
                return None

            def make():
                t = s.make_translator()
                servers.start_llama(s.data)
                return t
            return make
        if s.backend == "local" and s.local_provider == "lmstudio":
            def make():
                t = s.make_translator()
                lan_lm.warm_up(s.local_base_url, s.local_model)
                return t
            return make
        return s.make_translator

    def _remote_test(self, language: str) -> str:
        """Thử dịch một câu mẫu trên máy ngoài (chạy trên luồng nền)."""
        from .models import SAMPLE_LINES
        try:
            self.remote_session.connect_now()
        except remote.RemoteError as e:
            return f"Lỗi: {e}"
        done = threading.Event()
        out = {}

        class H(remote.JobHandlers):
            def final(self, result, info):
                out["result"] = result
                done.set()

            def skip(self, reason):
                out["error"] = "máy ngoài bỏ qua câu mẫu"
                done.set()

            def error(self, message):
                out.setdefault("error", message)
                done.set()

            def done(self):
                done.set()

        t0 = time.perf_counter()
        job = remote.pipeline_job(SAMPLE_LINES[language], language, split_names=False, speak=False)
        try:
            jid = self.remote_session.submit(job, H())
        except remote.RemoteError as e:
            return f"Lỗi: {e}"
        if not done.wait(90):
            self.remote_session.cancel(jid)
            return "Lỗi: máy ngoài chưa trả lời sau 90 giây (có thể đang nạp model, thử lại sau)"
        if "result" in out:
            return f"OK ({int((time.perf_counter() - t0) * 1000)} ms, máy ngoài): {out['result']}"
        return f"Lỗi: {out.get('error') or 'máy ngoài không trả kết quả'}"

    # ================================================================ LM Studio trong mạng nhà
    def _lan_scan(self):
        if self._lan_scanning:
            return
        self._lan_scanning = True
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Đang tìm…")
        self.lan_label.setText("Đang dò LM Studio trên máy này và trong mạng nhà (vài giây)…")

        def work():
            try:
                found = lan_lm.scan()
            except Exception:   # noqa: BLE001
                found = []
            self.bridge.sig_call.emit(lambda: self._lan_scan_done(found))
        threading.Thread(target=work, daemon=True).start()

    def _lan_scan_done(self, found):
        self._lan_scanning = False
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("Tìm máy")
        self.lan_found.clear()
        for f in found:
            name = f"Máy này ({f.host})" if f.is_this_pc and f.host != "127.0.0.1" else \
                   "Máy này" if f.is_this_pc else f.host
            self.lan_found.addItem(f"{name} · {f.models} model", f.url)
        if self.s.local_provider != "lmstudio":
            self._sync()
            return
        if not found:
            self.lan_label.setText("Không thấy máy nào có LM Studio. " + lan_lm.SETUP_HINT +
                                   " Cũng có thể gõ thẳng IP máy kia vào ô Địa chỉ.")
            self._sync()
            return
        # Đang dùng một máy tìm thấy (do người dùng chọn trước đó) thì giữ, không thì chọn máy đầu tiên
        # (máy khác trong mạng xếp trước máy này).
        cur = self.s.local_base_url.rstrip("/")
        cur_host = lan_lm.host_of(cur)
        keep = -1
        if cur != lan_lm.DEFAULT_URL:
            for i, f in enumerate(found):
                if f.url == cur or (f.is_this_pc and cur_host in ("localhost", "127.0.0.1")):
                    keep = i
                    break
        i = keep if keep >= 0 else 0
        self.lan_found.setCurrentIndex(i)
        self._sync()
        self._lan_pick_found(i, found=len(found))

    def _lan_pick_found(self, _i, found=0):
        url = self.lan_found.currentData()
        if not url:
            return
        if url != self.s.local_base_url.rstrip("/") or found:
            self.local_url.setText(url)
            self._set("local_base_url", url)
        self._lan_fetch_models(found=found)

    def _lan_fetch_models(self, found=0):
        url = self.s.local_base_url
        if self.s.local_provider != "lmstudio" or not url:
            return
        host = lan_lm.host_of(url)
        self.lan_label.setText(f"Đang hỏi danh sách model ở {host}…")

        def work():
            try:
                models = lan_lm.fetch_models(url)
                err = ""
            except Exception as e:   # noqa: BLE001
                models, err = [], lan_lm.explain(e, url)
            self.bridge.sig_call.emit(lambda: self._lan_models_done(url, models, err, found))
        threading.Thread(target=work, daemon=True).start()

    def _lan_models_done(self, url, models, err, found=0):
        if self.s.local_provider != "lmstudio" or url != self.s.local_base_url:
            return   # người dùng đã đổi sang chỗ khác trong lúc chờ
        host = lan_lm.host_of(url)
        where = "máy này" if lan_lm.is_this_pc(host) else f"máy {host}"
        prefix = f"Tìm thấy {found} máy. " if found else ""
        if err:
            self.lan_label.setText(prefix + "✗ " + err)
            return
        if not models:
            self.lan_label.setText(prefix + f"✓ Đã kết nối {where} nhưng LM Studio chưa có model nào. "
                                            "Tải một model (ví dụ gemma-3-4b-it-qat) trong LM Studio rồi bấm Tìm máy.")
            return
        ids = [m.id for m in models]
        loaded = [m.id for m in models if m.loaded]
        cur = self.s.local_model.strip()
        pick = cur if cur in ids else (loaded[0] if loaded else ids[0])
        order = loaded + [i for i in ids if i not in loaded]
        self._fill_models(self.local_model, order, pick)
        self._set("local_model", pick)
        info = f"✓ Đang dùng LM Studio ở {where} · {len(ids)} model"
        if loaded:
            info += f" (đang nạp: {', '.join(loaded[:2])})"
        self.lan_label.setText(prefix + info + ".")

    def _api_provider_changed(self):
        self.s.set_api_provider(self.api_combo.currentData())
        self.api_key.setText(self.s.api_key())
        self.api_url.setText(self.s.api_base_url)
        self._fill_models(self.api_model, API_PROVIDERS[self.s.api_provider][3], self.s.api_model)
        self.save()
        self._sync()

    def _voice_changed(self):
        v = self.voice_combo.currentData()
        if v is None:
            return
        key = {"windows": "windows_voice", "piper": "piper_voice", "vieneu": "vieneu_voice"}[self.s.speak_engine]
        self._set(key, v, speech=True)

    def _overlay_moved(self, geo):
        self.s.overlay_geometry = geo
        self.save()

    # ================================================================ giọng đọc
    def apply_speech(self):
        s, sp = self.s, self.speaker
        self.engine.speak_translations = s.speak_enabled
        self.engine.split_speaker_names = s.split_speaker_names
        self.engine.read_speaker_names = s.read_speaker_names
        self.engine.character_names = s.character_name_list
        self.engine.word_filter = WordFilter(s.live_filter_words) if s.live_filter else None
        self._show("filter_words", s.live_filter)
        sp.base_speed, sp.volume, sp.policy = s.speak_speed, s.speak_volume, s.speak_backlog
        self.win_voice.voice_name = s.windows_voice
        self.piper.voice = next((v for v in self.piper.voices if v.id == s.piper_voice),
                                self.piper.voices[0] if self.piper.voices else None)
        self.vieneu.voice = next((v for v in self.vieneu.voices if v.id == s.vieneu_voice), self.vieneu.voices[0])
        far = s.compute == "remote"
        rs = self.remote_speaker
        rs.base_speed, rs.volume, rs.policy = s.speak_speed, s.speak_volume, s.speak_backlog
        rs.engine = s.speak_engine
        ids = [v["id"] for v in self._remote_voices(s.speak_engine)]
        want = s.piper_voice if s.speak_engine == "piper" else s.vieneu_voice
        rs.voice = want if want in ids else (ids[0] if ids else None)
        rs.filter_custom = s.live_filter_words if s.live_filter else None
        self.engine.remote = rs if far else None
        if self.engine.speaker is not (rs if far else sp):
            self.engine.speaker.stop()
            self.engine.speaker = rs if far else sp
        gpu_ok = s.vieneu_device == "gpu" and vieneu_gpu_ready(s.data)
        self.vieneu.set_device("gpu" if gpu_ok else "cpu")   # đổi thiết bị: máy chủ khởi động lại ở lần đọc sau
        if not far and gpu_ok and s.speak_enabled and s.speak_engine == "vieneu" and self.vieneu.proc is None:
            self.vieneu.warm_up()
        kind = s.speak_engine
        if kind == "piper" and not self.piper.available or kind == "vieneu" and not self.vieneu.available:
            kind = "windows"   # chưa cài bộ giọng neural → dùng tạm giọng Windows
        backend = {"windows": self.win_voice if self.win_voice.available else None,
                   "piper": self.piper, "vieneu": self.vieneu}[kind]
        if backend is not self._current_backend:
            sp.stop()
            sp.backend = backend
            self._current_backend = backend
            if s.speak_enabled and isinstance(backend, NeuralVoiceServer) and not far:
                backend.warm_up()   # máy ngoài: giọng nạp bên đó, máy này chỉ nạp khi mất kết nối
        if not s.speak_enabled:
            sp.stop()
            rs.stop()

    def preview_voice(self):
        self.apply_speech()
        self.engine.speaker.speak("Xin chào! Đây là giọng đọc bản dịch của TA-LiveSub.")

    def reload_data(self, data_dir: str):
        """Đổi thư mục dữ liệu hoặc vừa cài thêm: nạp lại giọng đọc và model."""
        self.s.data_dir = data_dir
        self.save()
        self.speaker.stop()
        for v in (self.piper, self.vieneu):
            v.close()
        self.piper = NeuralVoiceServer("piper", self.s.data)
        self.vieneu = NeuralVoiceServer("vieneu", self.s.data)
        self._current_backend = None
        self.ocr.model_dir = self.s.data / "models" / "ocr"
        servers.stop_all()
        self._sync()
        self.apply_speech()

    def open_about(self):
        from .ui_about import AboutDialog
        AboutDialog(self).exec()

    def open_setup(self):
        dlg = SetupDialog(self.s.data_dir, self)
        dlg.dataChanged.connect(self.reload_data)
        dlg.finished_install.connect(lambda: self.reload_data(str(dlg.data)))
        dlg.exec()

    # ================================================================ nguồn hình
    def refresh_sources(self):
        current = self.s.video_source
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        try:
            sources = list_sources()
        except Exception as e:   # noqa: BLE001
            sources = []
            self._set_status(f"Không liệt kê được nguồn hình: {e}")
        for src in sources:
            self.source_combo.addItem(src.name, src.id)
        i = self.source_combo.findData(current)
        if i < 0 and current.startswith("window:") and self.s.video_source_name:
            i = self.source_combo.findText(self.s.video_source_name)   # cửa sổ mở lại có mã mới: tìm theo tên
        self.source_combo.setCurrentIndex(max(i, 0))
        self.source_combo.blockSignals(False)
        self._source_changed()

    def _source_changed(self):
        sid = self.source_combo.currentData()
        if not sid:
            return
        self.s.video_source = sid
        self.s.video_source_name = self.source_combo.currentText()
        self.save()
        self._restart_capture()

    def _restart_capture(self):
        if self.capture:
            self.capture.stop()

        def on_frame(frame):
            self._last_frame = frame
            self.engine.handle_frame(frame)
            self.bridge.sig_frame.emit(frame_to_qimage(frame))
        self.capture = CaptureThread(self.s.video_source, on_frame, on_error=self.bridge.status)
        self.capture.start()

    # ================================================================ chạy / dừng
    def toggle_run(self):
        if self.engine.running or self.start_btn.text().startswith("⏳"):
            self.stop()
        else:
            self.start()

    def _style_start(self, kind, text, enabled=True):
        self.start_btn.setObjectName(kind)
        self.start_btn.setText(text)
        self.start_btn.setEnabled(enabled)
        self.start_btn.style().unpolish(self.start_btn)
        self.start_btn.style().polish(self.start_btn)

    def start(self):
        s = self.s
        self._style_start("primary", "⏳  Đang chuẩn bị…", enabled=False)

        action = "translate" if s.mode == "audio" else s.subtitle_action
        far = s.compute == "remote"
        self.engine.fallback_translator = None

        def work():
            try:
                translator = None
                if far:
                    self.bridge.status("Đang kết nối máy ngoài…")
                    try:
                        w = self.remote_session.connect_now()
                    except remote.RemoteError as e:
                        raise RuntimeError(f"Không kết nối được máy ngoài. {e}") from None
                    t = w.get("translator") or {}
                    if action != "read" and not t.get("installed", True):
                        raise RuntimeError("Máy ngoài chưa cài model dịch: mở TA-LiveSub Server trên máy đó để cài.")
                    if action != "read":
                        self.engine.fallback_translator = self._local_translator_factory()
                    self.ocr.warm()
                    self.bridge.sig_call.emit(self.apply_speech)   # giọng theo danh sách mới nhất của máy ngoài
                if action == "read":   # Đọc sub không dịch: khỏi bật model dịch
                    if not self.ocr.vietnamese.available():
                        from .ocr import VI_OCR_HELP
                        raise RuntimeError(VI_OCR_HELP)
                elif not far:
                    translator = s.make_translator()
                    if s.backend == "local" and s.local_provider == "builtin":
                        self.bridge.status("Đang nạp model dịch tích hợp (lần đầu có thể mất ~30–60 giây)…")
                        servers.start_llama(s.data)
                    elif s.backend == "local" and s.local_provider == "lmstudio":
                        self.bridge.status("Đang kết nối LM Studio (lần đầu máy kia nạp model có thể mất vài chục giây)…")
                        lan_lm.warm_up(s.local_base_url, s.local_model)
                if s.mode == "audio":
                    self.bridge.status("Đang nạp bộ nghe giọng nói…")
                    servers.start_whisper(s.data, LANGUAGES[s.language][2])
                auto_roi = s.mode != "audio" and s.roi_mode == "auto"
                self.engine.auto_roi = auto_roi
                self.engine.start(translator, s.language, s.roi_auto if auto_roi else s.roi, s.ocr_interval,
                                  s.stable_frames, s.context_lines, action=action)
                msg = "Đang nghe…" if s.mode == "audio" else ("Đang đọc sub…" if action == "read" else "Đang quét chữ…")
                self.bridge.sig_started.emit(True, msg + (" (máy ngoài)" if far else ""))
            except Exception as e:   # noqa: BLE001
                self.bridge.sig_started.emit(False, f"Lỗi: {e}")
        threading.Thread(target=work, daemon=True).start()

    def _on_started(self, ok, msg):
        if self._run_by_hotkey:
            self._run_by_hotkey = False
            self.hotkey_toast.flash(("▶  TA-LiveSub: " if ok else "TA-LiveSub ") + msg, 3 if ok else 6)
        self._set_status(msg)
        if not ok:
            self._style_start("primary", "▶  Bắt đầu")
            return
        self._running_ui = True
        self._paint_status(True)
        self._style_start("danger", "■  Dừng")
        if self.s.mode == "audio":
            self.listener = AudioListener(self.s.audio_source, LANGUAGES[self.s.language][2],
                                          on_sentence=self.engine.handle_sentence, on_status=self.bridge.status,
                                          is_muted=lambda: self.s.speak_enabled and self.engine.speaker.is_speaking)
            self.listener.start()

    def stop(self):
        self.engine.stop()
        if self.listener:
            self.listener.stop()
            self.listener = None
        self._running_ui = False
        self._paint_status(False)
        self._style_start("primary", "▶  Bắt đầu")
        self._set_status("Đã dừng")

    def test_connection(self):
        self.test_btn.setEnabled(False)
        self.test_label.setObjectName("caption")
        self.test_label.setText("Đang thử…")
        self._repolish(self.test_label)
        s = self.s
        if s.compute == "remote":
            threading.Thread(target=lambda: self.bridge.sig_test.emit(self._remote_test(s.language)), daemon=True).start()
            return

        def work():
            try:
                t = s.make_translator()
                if s.backend == "local" and s.local_provider == "builtin":
                    servers.start_llama(s.data)
                elif s.backend == "local" and s.local_provider == "lmstudio":
                    lan_lm.warm_up(s.local_base_url, s.local_model)
                self.bridge.sig_test.emit(Engine.test(t, s.language))
            except Exception as e:   # noqa: BLE001
                self.bridge.sig_test.emit(f"Lỗi: {e}")
        threading.Thread(target=work, daemon=True).start()

    def _on_test_result(self, text):
        self.test_btn.setEnabled(True)
        self.test_label.setText(text)
        self.test_label.setObjectName("ok" if text.startswith("OK") else "bad")
        self._repolish(self.test_label)

    @staticmethod
    def _repolish(w):
        w.style().unpolish(w)
        w.style().polish(w)

    # ================================================================ phụ đề
    def _on_original(self, text):
        self.cur_orig.setText(text)
        self.overlay.set_text(original=text)

    def _on_translation(self, text):
        self.cur_trans.setText(text)
        self.overlay.set_text(translation=text)

    def _on_line(self, line: SubtitleLine):
        item = QListWidgetItem(f"{line.translated}\n{line.original}   ·   {line.latency_ms} ms")
        self.history.addItem(item)
        if self.history.count() > 300:
            self.history.takeItem(0)
        self.history.scrollToBottom()

    def _clear_history(self):
        self.history.clear()
        self.engine.clear_history()

    def toggle_overlay(self):
        if self.overlay.isVisible():
            self.overlay.hide()
            self.overlay_btn.setText("Phụ đề nổi")
        else:
            self.overlay.apply_style(self.s.overlay_font_size, self.s.overlay_opacity, self.s.show_original)
            self.overlay.show()
            self.overlay_btn.setText("Ẩn phụ đề")

    def closeEvent(self, e):
        self.stop()
        self.remote_session.close()
        if self.capture:
            self.capture.stop()
        self.overlay.close()
        self.roi_overlay.close()
        self.hotkey_toast.close()
        self.hotkeys.stop()
        for v in (self.piper, self.vieneu):
            v.close()
        servers.stop_all()
        self.s.save()
        super().closeEvent(e)
