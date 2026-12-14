"""Đo tốc độ TA-LiveSub Server từ máy chính:  python scripts/remote_bench.py <địa chỉ server> [--engine vieneu|piper]

In ra: thời gian mạng (ping), thời gian dịch, thời gian tới tiếng đầu tiên, và khoảng lặng giữa các câu khi
thoại dồn dập (câu sau đã được tạo giọng sẵn trong lúc câu trước đang phát hay chưa). Lưu một file WAV để nghe thử.
"""
import argparse
import statistics
import sys
import threading
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from talivesub import remote  # noqa: E402

LINES = [
    "Hello! Are you ready for the next mission?",
    "We need to move, the enemy is right behind us.",
    "Price: Soap, get the missiles ready. We launch in two minutes.",
    "I don't trust him. Something about this deal feels wrong.",
    "Keep your head down and stay close to me.",
    "Valeria: You think you can stop me? You're already too late.",
    "The bridge is out. We'll have to find another way across.",
    "Thanks for the help back there. I owe you one.",
]


class Track(remote.JobHandlers):
    def __init__(self, t0: float):
        self.t0 = t0
        self.t_partial = self.t_final = self.t_audio = self.t_audio_end = None
        self.result = ""
        self.sr = 0
        self.pcm = bytearray()
        self.err = ""
        self.ev = threading.Event()

    def _now(self):
        return (time.perf_counter() - self.t0) * 1000

    def partial(self, text):
        if self.t_partial is None:
            self.t_partial = self._now()

    def final(self, result, info):
        self.t_final, self.result = self._now(), result

    def skip(self, reason):
        self.err = f"bỏ qua ({reason})"

    def audio_start(self, sr):
        self.sr = sr

    def audio(self, pcm):
        if self.t_audio is None:
            self.t_audio = self._now()
        self.pcm += pcm

    def audio_end(self, info):
        self.t_audio_end = self._now()

    def error(self, message):
        self.err = message

    def done(self):
        self.ev.set()

    @property
    def seconds(self) -> float:
        return len(self.pcm) / 2 / self.sr if self.sr else 0.0


def fmt(v):
    return "-" if v is None else f"{v:6.0f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("host")
    ap.add_argument("--port", type=int, default=remote.PORT)
    ap.add_argument("--engine", default="vieneu")
    ap.add_argument("--voice")
    ap.add_argument("--wav", default="")
    a = ap.parse_args()

    c = remote.RemoteClient(a.host, a.port, version="bench")
    w = c.connect()
    tr = w["translator"]
    eng = w["engines"].get(a.engine, {})
    print(f"Server: {w['server']} {w['version']} trên {w['host']} · bộ dịch: {tr['name']} ({tr['state']})")
    print(f"Giọng: {eng.get('name')} · chạy trên {eng.get('device')} · {len(eng.get('voices', []))} giọng")

    pings = [p for p in (c.ping() for _ in range(20)) if p is not None]
    print(f"\nMạng (đi-về): trung bình {statistics.mean(pings):.2f} ms, chậm nhất {max(pings):.2f} ms")

    def run(text, voice=a.voice):
        t = Track(time.perf_counter())
        c.submit(remote.pipeline_job(text, "en", names=["Price", "Soap", "Valeria"], engine=a.engine,
                                     voice=voice, filter_custom=""), t)
        return t

    print("\nLàm nóng…")
    run(LINES[0]).ev.wait(180)

    print("\nTừng câu một (ms tính từ lúc máy chính gửi chữ đi):")
    print(f"{'chữ đầu':>8} {'dịch xong':>9} {'tiếng đầu':>9} {'giọng xong':>10} {'dài (s)':>7}  câu dịch")
    rows = []
    for line in LINES:
        t = run(line)
        t.ev.wait(120)
        rows.append(t)
        print(f"{fmt(t.t_partial):>8} {fmt(t.t_final):>9} {fmt(t.t_audio):>9} {fmt(t.t_audio_end):>10} "
              f"{t.seconds:7.1f}  {t.err or t.result[:60]}")
    ok = [t for t in rows if t.t_audio is not None]
    if ok:
        print(f"→ Trung bình: dịch xong {statistics.mean(t.t_final for t in ok):.0f} ms, "
              f"tiếng đầu tiên {statistics.mean(t.t_audio for t in ok):.0f} ms sau khi gửi chữ")

    print("\nThoại dồn dập (gửi 5 câu cùng lúc, mô phỏng phát liên tục):")
    burst = [run(line) for line in LINES[1:6]]
    for t in burst:
        t.ev.wait(180)
    clock, gaps = None, []
    for i, t in enumerate(burst):
        if t.t_audio is None:
            continue
        start = t.t_audio if clock is None else max(clock, t.t_audio)
        if clock is not None:
            gaps.append(max(0.0, t.t_audio - clock))
        clock = start + t.seconds * 1000
    if gaps:
        print(f"→ Khoảng lặng giữa các câu: trung bình {statistics.mean(gaps):.0f} ms, lớn nhất {max(gaps):.0f} ms "
              f"(0 = câu sau đã có giọng sẵn khi câu trước đọc xong)")

    if a.wav and ok:
        t = ok[2]
        Path(a.wav).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(a.wav, "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(t.sr)
            f.writeframes(bytes(t.pcm))
        print(f"\nĐã lưu tiếng mẫu: {a.wav}")
    c.close()


if __name__ == "__main__":
    main()
