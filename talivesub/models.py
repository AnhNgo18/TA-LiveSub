"""Các lựa chọn cố định: chế độ dịch, ngôn ngữ, nhà cung cấp (giống bản Mac)."""
from dataclasses import dataclass, field
import time

APP_NAME = "TA-LiveSub"
VERSION = "3.1.1"

MODES = {"ocr": "OCR màn hình", "audio": "Âm thanh"}

# mã: (tên hiển thị, tên trong prompt, mã whisper)
LANGUAGES = {
    "en": ("Tiếng Anh", "English", "en"),
    "ja": ("Tiếng Nhật", "Japanese", "ja"),
    "zh-Hans": ("Tiếng Trung (giản thể)", "Simplified Chinese", "zh"),
    "zh-Hant": ("Tiếng Trung (phồn thể)", "Traditional Chinese", "zh"),
    "ko": ("Tiếng Hàn", "Korean", "ko"),
}

SAMPLE_LINES = {
    "en": "Hello! Are you ready for the next mission?",
    "ja": "こんにちは！次の任務の準備はできた？",
    "zh-Hans": "你好！准备好下一个任务了吗？",
    "zh-Hant": "你好！準備好下一個任務了嗎？",
    "ko": "안녕! 다음 임무 준비됐어?",
}

BACKENDS = {"local": "Model local", "api": "API"}

# Xử lý phụ đề quét được: (tên, giải thích)
SUBTITLE_ACTIONS = {
    "translate": ("Dịch game", "Quét phụ đề tiếng nước ngoài, dịch sang tiếng Việt rồi đọc."),
    "read": ("Đọc sub", "Game đã có Vietsub: đọc thẳng phụ đề, không dịch. Nhanh hơn nhiều và không sai nghĩa; "
                        "không cần bật model dịch. Dùng OCR tiếng Việt có sẵn của Windows."),
    "auto": ("Tự động", "Phụ đề là tiếng Việt thì đọc luôn, tiếng nước ngoài thì mới dịch."),
}

# Bộ dịch local: (tên, địa chỉ mặc định, model mặc định, gợi ý)
LOCAL_PROVIDERS = {
    "builtin": ("Tích hợp sẵn", "http://127.0.0.1:8089/v1", "local", []),
    "lmstudio": ("LM Studio", "http://localhost:1234/v1", "", ["gemma-3-4b-it-qat", "google/gemma-4-12b-qat"]),
    "ollama": ("Ollama", "http://localhost:11434/v1", "gemma3:4b", ["gemma3:4b", "qwen2.5:7b", "gemma3:12b"]),
}

API_PROVIDERS = {
    "anthropic": ("Anthropic (Claude)", "https://api.anthropic.com", "claude-opus-5-5",
                  ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]),
    "openai": ("OpenAI", "https://api.openai.com/v1", "gpt-5-mini", ["gpt-5-mini", "gpt-5-nano"]),
    "gemini": ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash",
               ["gemini-2.5-flash", "gemini-2.5-flash-lite"]),
    "deepseek": ("DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat", ["deepseek-chat"]),
    "groq": ("Groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile", ["llama-3.3-70b-versatile"]),
    "custom": ("Tuỳ chỉnh (OpenAI-compatible)", "", "", []),
}

SPEECH_ENGINES = {"windows": "Windows", "piper": "Neural nhanh", "vieneu": "Neural cao cấp"}

BACKLOG_POLICIES = {
    "speedUp": "Đọc hết câu, tự nhanh dần để theo kịp",
    "queue": "Đọc hết câu, giữ tốc độ (có thể trễ)",
    "interrupt": "Ngắt câu cũ, đọc câu mới ngay",
}


@dataclass
class SubtitleLine:
    original: str
    translated: str
    latency_ms: int
    date: float = field(default_factory=time.time)
