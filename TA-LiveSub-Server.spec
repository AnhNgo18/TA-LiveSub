# PyInstaller: đóng gói TA-LiveSub Server thành thư mục dist\TA-LiveSub-Server (TA-LiveSub-Server.exe + thư viện).
# Chạy qua build-server.bat (môi trường .venv-server có onnxruntime-directml). Model dịch, giọng đọc (Python riêng)
# nằm trong thư mục dữ liệu, tải qua "Cài đặt model…", không đóng gói vào đây. Bộ quét chữ (OCR) đi kèm như app:
# model PP-OCR nằm sẵn trong thư viện RapidOCR, Tesseract + vie.traineddata cho phụ đề tiếng Việt.
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

datas = [("resources", ".")]
datas += collect_data_files("certifi")       # chứng chỉ gốc: máy thiếu chứng chỉ vẫn tải model được
datas += collect_data_files("rapidocr")      # model OCR + file cấu hình đi kèm thư viện
datas += [("tools/tessdata/vie.traineddata", "tessdata")]
binaries = collect_dynamic_libs("onnxruntime")   # gồm DirectML.dll (quét chữ bằng card đồ hoạ)

a = Analysis(
    ["run_server.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=["certifi", "tesserocr"],
    excludes=["tkinter", "matplotlib", "mss", "soundcard", "sounddevice", "keyring", "win32com", "pythoncom", "pywintypes",
              "PySide6.QtWebEngineCore", "PySide6.Qt3DCore", "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.QtPdf", "PySide6.QtMultimedia"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TA-LiveSub-Server",
    icon="build\\icon.ico",
    console=False,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="TA-LiveSub-Server")
