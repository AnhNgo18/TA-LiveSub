# PyInstaller: đóng gói TA-LiveSub thành thư mục dist\TA-LiveSub (TA-LiveSub.exe + thư viện).
# Chạy qua build.bat, không cần gọi tay.
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

datas = [("resources", ".")]
datas += collect_data_files("rapidocr")      # model OCR + file cấu hình đi kèm thư viện
datas += collect_data_files("soundcard")     # file khai báo WASAPI dùng cho thu âm
datas += [("tools/tessdata/vie.traineddata", "tessdata")]   # OCR tiếng Việt (build.bat tải về)
datas += collect_data_files("certifi")       # chứng chỉ gốc đi kèm: máy thiếu chứng chỉ vẫn tải model được
binaries = collect_dynamic_libs("onnxruntime")

a = Analysis(
    ["run.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=["win32com.client", "pythoncom", "keyring.backends.Windows", "tesserocr", "certifi"],
    excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore", "PySide6.QtQuick3D"],
    noarchive=False,
)
# PortAudio (sounddevice): chỉ giữ bản Windows 64-bit thường. Bỏ bản có ASIO (SDK riêng của Steinberg, app không
# dùng), bản 32-bit, ARM64 và macOS.
_PA_DROP = ("-asio.dll", "libportaudio32bit", "libportaudioarm64", "libportaudio.dylib")
a.binaries = [x for x in a.binaries if not any(k in x[0] for k in _PA_DROP)]
a.datas = [x for x in a.datas if not any(k in x[0] for k in _PA_DROP)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TA-LiveSub",
    icon="build\\icon.ico",
    console=False,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="TA-LiveSub")
