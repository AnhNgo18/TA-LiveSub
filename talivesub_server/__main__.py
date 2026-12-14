"""TA-LiveSub Server.

    python -m talivesub_server                      → mở cửa sổ (bình thường)
    python -m talivesub_server --minimized          → chạy ẩn dưới khay (khi tự bật cùng Windows)
    python -m talivesub_server --data <thư mục>     → chạy không giao diện (thử nghiệm, đo tốc độ)
"""
import argparse
import sys
import time
from pathlib import Path


def headless(argv):
    from . import winutil
    from .core import Server, load_config

    ap = argparse.ArgumentParser(prog="talivesub_server")
    ap.add_argument("--data", required=True, help="thư mục dữ liệu (models/, runtime/, tts/)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int)
    ap.add_argument("--translator", choices=["builtin", "lmstudio"])
    ap.add_argument("--lm-url")
    ap.add_argument("--lm-model")
    ap.add_argument("--vieneu-device", choices=["gpu", "cpu"])
    ap.add_argument("--vieneu-workers", type=int, choices=[1, 2])
    a = ap.parse_args(argv)
    data = Path(a.data)
    cfg = load_config(data)
    for key, val in (("port", a.port), ("translator", a.translator), ("lm_url", a.lm_url),
                     ("lm_model", a.lm_model), ("vieneu_device", a.vieneu_device),
                     ("vieneu_workers", a.vieneu_workers)):
        if val is not None:
            cfg[key] = val

    for stream in (sys.stdout, sys.stderr):   # nhật ký có dấu tiếng Việt: không lỗi khi ghi ra file / cửa sổ lệnh cũ
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    def log(msg):
        print(time.strftime("%H:%M:%S"), msg, flush=True)

    winutil.kill_children_on_exit()
    winutil.keep_awake()
    server = Server(data, cfg, a.host, log)
    server.warm_up()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if any(x == "--data" or x.startswith("--data=") for x in argv):
        return headless(argv)
    from .app import main as gui
    return gui(argv)


if __name__ == "__main__":
    sys.exit(main())
