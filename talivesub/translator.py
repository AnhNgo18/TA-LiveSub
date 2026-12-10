"""Gọi model dịch: chuẩn OpenAI /chat/completions (LM Studio, Ollama, llama.cpp, OpenAI, Gemini…)
và Anthropic Messages API. Đều streaming để phụ đề hiện dần."""
import ipaddress
import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .models import LANGUAGES


class TranslatorError(Exception):
    pass


SAFE_RULES = (
    # Chỉ thay đúng phần vi phạm. Bản cũ dặn "lịch sự / tôi-bạn" làm model chêm "ạ, nhé, nào" vào mọi câu
    # và làm mềm cả câu ra lệnh → nghe như trẻ mẫu giáo.
    " Content rule (public TikTok livestream): only replace words that break platform rules — swear words, "
    "slurs, sexual words, and insults about a person's looks, intelligence, race, religion, gender, sexuality "
    "or disability — with a neutral or mild word (\"khỉ thật\", \"chết tiệt\", \"tên kia\"). "
    "Everything else must sound exactly as it would without this rule: keep each character's tone, attitude "
    "and emotion — angry lines stay angry, orders stay short and blunt, casual talk stays casual. "
    "Do not make the speech more polite: never add ạ, dạ, vâng, thưa, nhé, nha, nào or other softeners "
    "that the original line does not have. Game violence in the story is fine."
)


def system_prompt(source: str, target: str = "Vietnamese", safe: bool = False) -> str:
    return (
        "You are a real-time subtitle translator for video games and videos. "
        f"Translate the {LANGUAGES[source][1]} text the user gives you into natural, conversational {target}. "
        "The text comes from OCR or speech recognition and may contain small recognition errors; silently fix obvious ones. "
        "Never translate character names or proper nouns: keep them exactly as written (Price stays Price, Soap stays Soap). "
        "If the text has several lines, translate each line on its own line, keeping the same number of lines. "
        "Codes like N1, N2 stand for character names: copy them unchanged. "
        f"If the text is not real dialogue or narration (random characters, HUD numbers, menu labels, garbled OCR), "
        f"output exactly {SKIP} and nothing else. Never invent lines and never continue the previous lines. "
        "Output ONLY the translation: no quotes, no notes, no explanations, no original text."
        + (SAFE_RULES if safe else "")
    )


SKIP = "<skip>"


def is_skip(result: str) -> bool:
    return SKIP in result.lower() or result.strip().lower() in ("skip", "<skip", "skip>")


def looks_hallucinated(source: str, result: str) -> bool:
    """Bản dịch dài bất thường so với câu gốc (model tự bịa thêm) hoặc lẫn chữ Trung/Nhật/Hàn khi dịch sang tiếng Việt."""
    src = "".join(source.split())
    out = "".join(result.split())
    if len(out) > 4 * len(src) + 40:
        return True
    cjk = sum("぀" <= c <= "ヿ" or "㐀" <= c <= "鿿" or "가" <= c <= "힯" for c in out)
    return cjk > 0 and cjk >= len(out) * 0.3


def user_prompt(text: str, context: list[tuple[str, str]], names=()) -> str:
    s = ""
    if context:
        s += "Previous lines (context only, do not translate again):\n"
        s += "".join(f"- {o} => {t}\n" for o, t in context)
        s += "\n"
    if names:
        s += f"Character names (keep exactly as written, never translate): {', '.join(names)}\n\n"
    return s + f"Translate this:\n{text}"


def clean(raw: str) -> str:
    """Bỏ phần <think>…</think> của model có chế độ suy nghĩ."""
    start = raw.find("<think>")
    if start >= 0:
        end = raw.find("</think>", start)
        if end < 0:
            return ""
        raw = raw[:start] + raw[end + len("</think>"):]
    # Model nhỏ thỉnh thoảng lỡ chèn ký tự chữ Thái/Ả Rập/Hindi… vào giữa câu tiếng Việt ("đâuวะ") → xoá.
    raw = _STRAY_SCRIPTS.sub("", raw)
    return raw.strip()


import re  # noqa: E402

_STRAY_SCRIPTS = re.compile(r"[֐-ࣿऀ-෿฀-໿ༀ-႟ក-៿]+")


MAX_SECONDS = 25   # quá thời gian này thì dừng câu, để không kẹt cả hàng đợi phụ đề


def trim_repetition(text: str) -> tuple[str, bool]:
    """Model nhỏ đôi khi lặp một từ/cụm từ vô tận ("tên tên tên…"). Nếu cuối chuỗi có cụm 1–4 từ
    lặp liền nhau từ 5 lần trở lên: cắt bỏ phần lặp, trả về (đã cắt, True)."""
    words = text.split()
    if len(words) < 10:
        return text, False
    for n in range(1, 5):
        unit = words[-n:]
        repeats, start = 1, len(words) - n
        while start - n >= 0 and words[start - n:start] == unit:
            repeats += 1
            start -= n
        if repeats >= 5:
            return " ".join(words[:start + n]).rstrip(" ,;:") + "…", True
    return text, False


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _is_lan(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host == "localhost" or host.endswith(".local") or (host and "." not in host and ":" not in host):
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def open_url(req: urllib.request.Request, timeout: float):
    """Máy trong mạng nhà / máy này (LM Studio, llama.cpp…) đi thẳng, không qua proxy của Windows."""
    return (_DIRECT.open if _is_lan(req.full_url) else urllib.request.urlopen)(req, timeout=timeout)


def _open_stream(url: str, headers: dict, body: dict, timeout: float = 20):   # server im quá 20 s → lỗi, không kẹt hàng đợi
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        return open_url(req, timeout)
    except urllib.error.HTTPError as e:
        detail = e.read(1500).decode("utf-8", "replace")
        raise TranslatorError(f"HTTP {e.code}: {detail[:300]}") from None
    except urllib.error.URLError as e:
        raise TranslatorError(f"Không kết nối được {url}: {e.reason}") from None


def _sse_events(resp):
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            continue


class OpenAICompatibleTranslator:
    def __init__(self, base_url: str, api_key: str | None, model: str, disable_reasoning: bool = False):
        self.base_url = base_url.strip().rstrip("/")
        self.api_key = api_key
        self.model = model.strip()
        self.disable_reasoning = disable_reasoning

    def translate(self, text, source, context=(), on_partial=None, names=()) -> str:
        if not self.base_url.startswith("http"):
            raise TranslatorError("Base URL không hợp lệ")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {
            "model": self.model,
            "stream": True,
            "messages": [
                {"role": "system", "content": system_prompt(source, safe=getattr(self, "safe", False))},
                {"role": "user", "content": user_prompt(text, list(context), names)},
            ],
        }
        if self.disable_reasoning:
            # Model local: tắt "suy nghĩ", phạt lặp từ và giới hạn độ dài để không bị lặp vô tận.
            body.update({"reasoning_effort": "none", "max_tokens": min(512, max(96, len(text) * 3)),
                         "temperature": 0.3, "repeat_penalty": 1.15, "frequency_penalty": 0.3})
        acc = ""
        started = time.monotonic()
        with _open_stream(self.base_url + "/chat/completions", headers, body) as resp:
            for obj in _sse_events(resp):
                if time.monotonic() - started > MAX_SECONDS:
                    break
                if "error" in obj:
                    err = obj["error"]
                    raise TranslatorError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
                choices = obj.get("choices") or []
                piece = (choices[0].get("delta") or {}).get("content") if choices else None
                if piece:
                    acc += piece
                    partial, looping = trim_repetition(clean(acc))
                    if partial and on_partial:
                        on_partial(partial)
                    if looping:   # model bắt đầu lặp: dừng ngay
                        acc = partial
                        break
        result = trim_repetition(clean(acc))[0]
        if not result:
            raise TranslatorError("Model không trả về nội dung")
        return result


class AnthropicTranslator:
    def __init__(self, api_key: str, model: str, base_url: str = ""):
        self.api_key = api_key
        self.model = model.strip()
        self.base_url = (base_url or "https://api.anthropic.com").rstrip("/")

    @property
    def uses_server_fallback(self) -> bool:
        return self.model.startswith(("claude-opus-5", "claude-sonnet-5-5", "claude-fable-5"))

    def translate(self, text, source, context=(), on_partial=None, names=()) -> str:
        if not self.api_key:
            raise TranslatorError("Chưa nhập API key")
        headers = {
            "content-type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2026-10-21",
        }
        body = {
            "model": self.model,
            "max_tokens": 1024,
            "stream": True,
            "system": system_prompt(source, safe=getattr(self, "safe", False)),
            "messages": [{"role": "user", "content": user_prompt(text, list(context), names)}],
            "output_config": {"effort": "low"},   # dịch phụ đề là việc đơn giản: nhanh và rẻ
        }
        if self.uses_server_fallback:
            headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
            body["fallbacks"] = "default"
        acc, refused = "", False
        started = time.monotonic()
        with _open_stream(self.base_url + "/v1/messages", headers, body) as resp:
            for obj in _sse_events(resp):
                if time.monotonic() - started > MAX_SECONDS:
                    break
                kind = obj.get("type")
                if kind == "content_block_delta":
                    delta = obj.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        acc += delta.get("text", "")
                        if on_partial:
                            on_partial(acc.strip())
                elif kind == "message_delta":
                    if (obj.get("delta") or {}).get("stop_reason") == "refusal":
                        refused = True
                elif kind == "error":
                    raise TranslatorError((obj.get("error") or {}).get("message", "unknown"))
        result = acc.strip()
        if not result:
            raise TranslatorError("Model từ chối dịch đoạn này" if refused else "Model không trả về nội dung")
        return result
