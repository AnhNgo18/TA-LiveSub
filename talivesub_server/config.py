"""Cấu hình TA-LiveSub Server: %APPDATA%\\TA-LiveSub Server\\server.json (thư mục dữ liệu, bộ dịch, giọng đọc…)."""
import json
import os
from pathlib import Path

from .core import DEFAULT_CONFIG

APP_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "TA-LiveSub Server"
CONFIG_FILE = APP_DIR / "server.json"


def default_data_dir() -> str:
    return str(Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TA-LiveSub Server" / "data")


def load() -> dict:
    cfg = dict(DEFAULT_CONFIG, data_dir=default_data_dir(), tray_on_close=True)
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text("utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg: dict) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(CONFIG_FILE)
