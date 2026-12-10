"""Tách tên người nói ở đầu dòng phụ đề ("Price: …", "[Soap] …", "プライス：…", "名前「…」") khỏi lời thoại.

Chạy bằng quy tắc trên máy, không gọi model → không làm chậm việc dịch.
Tên được gọi trong lời thoại ("Soap, get the missiles") vẫn nằm trong lời thoại, không bị bỏ.
(Giống Sources/LiveSubCore/Dialogue.swift của bản Mac.)
"""
import re
from dataclasses import dataclass

_NAME_CHARS = r"[^\W\d_]"   # chữ cái (mọi ngôn ngữ)
# Tên Latin: tối đa 3 từ, từ nào cũng viết hoa chữ đầu ("Captain Price"), rồi dấu hai chấm.
_LATIN = re.compile(r"^\s*([A-ZÀ-ÝĀ-Ž][\w'’.\-]*(?:\s+[A-ZÀ-ÝĀ-Ž][\w'’.\-]*){0,2})\s*[:：]\s+(\S.*)$")
_BRACKET = re.compile(r"^\s*\[([^\]\n]{1,24})\]\s*[:：]?\s*(\S.*)$")
_CJK_COLON = re.compile(r"^\s*([^\s:：「」『』（）()，,。.！!？?]{1,10})\s*[:：]\s*(\S.*)$")
_CJK_QUOTE = re.compile(r"^\s*([^\s「」『』]{1,10})\s*[「『](.+?)[」』]?\s*$")
_NOT_NAMES = {"objective", "note", "tip", "hint", "mission", "warning", "tutorial", "new objective", "location",
              "time", "目標", "目标", "任务", "ヒント", "목표"}
CJK = {"ja", "zh-Hans", "zh-Hant", "ko"}


@dataclass
class DialogueLine:
    speaker: str | None
    text: str


def _label(line: str, cjk: bool):
    for pat in ((_BRACKET, _CJK_COLON, _CJK_QUOTE, _LATIN) if cjk else (_BRACKET, _LATIN)):
        m = pat.match(line)
        if m:
            name, rest = m.group(1).strip(), m.group(2).strip()
            if name.lower() in _NOT_NAMES or not rest:
                return None
            return name, rest
    return None


def lines(text: str, language: str, split: bool) -> list[DialogueLine]:
    """split = False (đã tắt "Tách tên người nói"): giữ nguyên cả dòng, chỉ nối các dòng bị xuống dòng."""
    if split:
        return parse(text, language)
    joined = ("" if language in CJK else " ").join(l.strip() for l in text.splitlines() if l.strip())
    return [DialogueLine(None, joined)] if joined else []


def parse(text: str, language: str) -> list[DialogueLine]:
    cjk = language in CJK
    out: list[DialogueLine] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        lab = _label(line, cjk)
        if lab:
            out.append(DialogueLine(*lab))
        elif out:
            out[-1].text += ("" if cjk else " ") + line   # phụ đề bị xuống dòng: nối vào câu trước
        else:
            out.append(DialogueLine(None, line))
    return out


def dialogue_text(lines: list[DialogueLine]) -> str:
    """Phần gửi đi dịch: chỉ lời thoại, mỗi người nói một dòng."""
    return "\n".join(l.text for l in lines)


_PLACEHOLDER = re.compile(r"\bN\d+\b")


def mask(text: str, names) -> tuple[str, list[tuple[str, str]]]:
    """Thay tên nhân vật đã biết bằng mã tạm N1, N2… trước khi dịch, để model nhỏ không "dịch" tên
    (vd. "Price" thành "Giá"); đổi lại bằng unmask. Chỉ thay đúng tên viết hoa,
    "the price is too high" vẫn được dịch bình thường."""
    if _PLACEHOLDER.search(text):
        return text, []
    out, mapping = text, []
    for name in sorted({n for n in names if n}, key=len, reverse=True):
        latin = re.search(r"[A-Za-z]", name) is not None
        pat = re.compile((r"(?<![^\W_])" + re.escape(name) + r"(?![^\W_])") if latin else re.escape(name))
        if not pat.search(out):
            continue
        token = f"N{len(mapping) + 1}"
        out = pat.sub(token, out)
        mapping.append((token, name))
    return out, mapping


def unmask(text: str, mapping) -> str:
    for token, name in sorted(mapping, key=lambda x: -len(x[0])):   # N10 trước N1
        text = text.replace(token, name)
    return text


def compose(lines: list[DialogueLine], translation: str) -> str:
    """Ghép bản dịch với tên người nói để hiển thị: "Valeria: …"."""
    if not any(l.speaker for l in lines):
        return translation
    if len(lines) == 1:
        return f"{lines[0].speaker}: {translation}"
    parts = [p.strip() for p in translation.splitlines() if p.strip()]
    if len(parts) == len(lines):
        return "\n".join(f"{l.speaker}: {t}" if l.speaker else t for l, t in zip(lines, parts))
    first = lines[0].speaker
    return f"{first}: {translation}" if first else translation
