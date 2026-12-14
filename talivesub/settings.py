"""Cài đặt người dùng: lưu JSON trong %APPDATA%\\TA-LiveSub, API key trong Windows Credential Manager."""
import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .models import API_PROVIDERS, LOCAL_PROVIDERS
from .translator import AnthropicTranslator, OpenAICompatibleTranslator, TranslatorError

IS_WINDOWS = sys.platform == "win32"


def config_dir() -> Path:
    base = os.environ.get("APPDATA") if IS_WINDOWS else None
    d = Path(base) / "TA-LiveSub" if base else Path.home() / ".talivesub"
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_data_dir() -> Path:
    if env := os.environ.get("LIVESUB_DATA"):
        return Path(env)
    return Path.home() / "TA-LiveSub Data"


@dataclass
class Settings:
    data_dir: str = ""
    compute: str = "local"             # local: dịch + đọc trên máy này | remote: nhờ TA-LiveSub Server (máy ngoài)
    remote_host: str = ""              # địa chỉ máy ngoài trong mạng nhà
    ocr_where: str = "local"           # khi dùng máy ngoài: quét chữ (OCR) trên máy này hay nhờ máy ngoài quét
    remote_ocr_device: str = "gpu"     # máy ngoài quét chữ (Dịch game) bằng card đồ hoạ (gpu) hay CPU (cpu)
    mode: str = "ocr"
    subtitle_action: str = "translate"   # translate | read | auto
    language: str = "en"
    backend: str = "local"
    local_provider: str = "builtin"
    local_base_url: str = LOCAL_PROVIDERS["builtin"][1]
    local_model: str = LOCAL_PROVIDERS["builtin"][2]
    local_saved: dict = field(default_factory=dict)   # nhớ địa chỉ + model của từng bộ dịch local (LM Studio…)
    api_provider: str = "anthropic"
    api_base_url: str = ""
    api_model: str = API_PROVIDERS["anthropic"][2]
    ocr_interval: float = 0.4
    stable_frames: int = 2
    context_lines: int = 3
    roi: list = field(default_factory=lambda: [0.1, 0.72, 0.8, 0.22])   # x, y, w, h (0..1, gốc trên-trái)
    roi_mode: str = "auto"             # auto: vùng quét tự dò theo phụ đề | manual: người dùng tự kéo
    roi_auto: list = field(default_factory=lambda: [0.15, 0.78, 0.70, 0.20])   # vùng tự dò lần gần nhất
    video_source: str = ""
    video_source_name: str = ""
    audio_source: str = "loopback"
    show_original: bool = True
    overlay_font_size: int = 30
    overlay_opacity: float = 0.55
    overlay_geometry: list = field(default_factory=list)
    speak_enabled: bool = False
    split_speaker_names: bool = True   # tách tên người nói ra khỏi lời thoại
    read_speaker_names: bool = False   # đọc cả tên người nói ("Valeria: …")
    character_names: str = ""          # tên giữ nguyên khi dịch, cách nhau bằng dấu phẩy
    speak_engine: str = "piper"
    speak_speed: float = 1.0
    speak_volume: float = 1.0
    speak_backlog: str = "speedUp"
    windows_voice: str = ""
    piper_voice: str = "csa2"           # Quang Huy
    vieneu_voice: str = "Thiện Minh"
    vieneu_device: str = "cpu"         # cpu | gpu — VieNeu chạy trên CPU (máy vừa chơi vừa dịch) hay card NVIDIA
    live_filter: bool = False          # lọc từ vi phạm khi livestream (TikTok…)
    live_filter_words: str = ""        # từ tự thêm, cách nhau dấu phẩy
    setup_prompted: bool = False

    # ---- lưu / nạp ----
    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        try:
            raw = json.loads((config_dir() / "settings.json").read_text("utf-8"))
            names = {f.name for f in fields(cls)}
            for k, v in raw.items():
                if k in names:
                    setattr(s, k, v)
        except (OSError, ValueError):
            pass
        if not s.data_dir:
            s.data_dir = str(default_data_dir())
        if os.environ.get("LIVESUB_DATA"):
            s.data_dir = os.environ["LIVESUB_DATA"]
        s.data_dir = str(Path(s.data_dir).expanduser().resolve())
        return s

    def save(self):
        path = config_dir() / "settings.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(path)

    @property
    def character_name_list(self) -> list[str]:
        import re
        return [n.strip() for n in re.split(r"[,，\n]", self.character_names) if n.strip()]

    @property
    def data(self) -> Path:
        return Path(self.data_dir)

    # ---- API key (không lưu chung file JSON) ----
    def api_key(self, provider: str | None = None) -> str:
        provider = provider or self.api_provider
        try:
            import keyring
            return keyring.get_password("TA-LiveSub", f"apiKey.{provider}") or ""
        except Exception:
            return ""

    def set_api_key(self, value: str, provider: str | None = None):
        provider = provider or self.api_provider
        try:
            import keyring
            if value:
                keyring.set_password("TA-LiveSub", f"apiKey.{provider}", value)
            else:
                try:
                    keyring.delete_password("TA-LiveSub", f"apiKey.{provider}")
                except Exception:
                    pass
        except Exception:
            pass

    def set_local_provider(self, provider: str):
        if provider != self.local_provider:
            if not isinstance(self.local_saved, dict):
                self.local_saved = {}
            self.local_saved[self.local_provider] = [self.local_base_url, self.local_model]
            self.local_provider = provider
            _, url, model, _ = LOCAL_PROVIDERS[provider]
            saved = self.local_saved.get(provider)
            if isinstance(saved, list) and len(saved) == 2 and all(isinstance(x, str) for x in saved) and saved[0]:
                url, model = saved
            self.local_base_url, self.local_model = url, model

    def set_api_provider(self, provider: str):
        if provider != self.api_provider:
            self.api_provider = provider
            self.api_base_url = ""
            self.api_model = API_PROVIDERS[provider][2]

    def make_translator(self):
        if self.backend == "local":
            if not self.local_model.strip():
                raise TranslatorError("Chưa nhập tên model local")
            return OpenAICompatibleTranslator(self.local_base_url, None, self.local_model, disable_reasoning=True)
        key = self.api_key()
        base = self.api_base_url.strip() or API_PROVIDERS[self.api_provider][1]
        if self.api_provider == "anthropic":
            return AnthropicTranslator(key, self.api_model, base)
        if not key and self.api_provider != "custom":
            raise TranslatorError("Chưa nhập API key")
        return OpenAICompatibleTranslator(base, key, self.api_model)
