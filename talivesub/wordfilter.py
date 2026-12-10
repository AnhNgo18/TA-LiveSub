"""Lọc từ ngữ vi phạm khi livestream (TikTok LIVE…): che trên màn hình, không đọc thành tiếng.

Nhóm từ theo Nguyên tắc cộng đồng TikTok: quấy rối & bắt nạt (lăng mạ, chê ngoại hình), ngôn từ thù ghét
(miệt thị chủng tộc, tôn giáo, giới tính, xu hướng tính dục, khuyết tật), nội dung tình dục, đe doạ / cổ vũ
tự hại, và chửi thề thô tục. Bạo lực trong cốt truyện game ("giết chúng", "bắn đi") KHÔNG bị lọc vì TikTok cho
phép nội dung game hư cấu — chỉ lọc lời đe doạ nhắm vào người ("tao giết mày") và cổ vũ tự tử.

Hai lớp: (1) khi bật, translator dặn model nói giảm (xem translator.SAFE_RULES); (2) lớp này che phần còn lọt.
"""
import re
import unicodedata

MASK = "***"

# Mỗi mục là một biểu thức chính quy (không phân biệt hoa/thường), khớp trọn từ.
_VI = {
    "chửi thề": [
        r"địt", r"đụ", r"đéo", r"đ[ée]ch", r"lồn", r"l[oồ]z", r"cặc", r"buồi", r"đĩ", r"điếm",
        r"đ[mờ]m+", r"đcm", r"đkm", r"vcl", r"vkl", r"vl", r"clm", r"cmn", r"cmm", r"đmm",
        r"mẹ\s+kiếp", r"mẹ\s+mày", r"bố\s+mày", r"con\s+mẹ\s+(?:mày|nó)", r"vãi\s+(?:lồn|cả\s+lồn|đái|chưởng)",
        r"chó\s+chết", r"chó\s+má", r"khốn\s+nạn", r"khốn\s+kiếp", r"súc\s+vật", r"đồ\s+chó", r"thằng\s+chó",
        r"con\s+chó\s+cái", r"đồ\s+khốn", r"tiên\s+sư", r"bố\s+khỉ", r"cứt", r"đồ\s+rác\s+rưởi",
    ],
    "lăng mạ / bắt nạt": [
        r"óc\s+chó", r"óc\s+lợn", r"não\s+(?:lợn|cá\s+vàng|tôm)", r"đồ\s+(?:ngu|đần|ngốc|điên|hèn|vô\s+dụng|phế\s+vật)",
        r"thằng\s+(?:ngu|đần|điên|hề|ngốc|khùng)", r"con\s+(?:ngu|đần|điên|khùng)", r"ngu\s+(?:như\s+bò|như\s+lợn|vãi)",
        r"(?:béo|mập)\s+như\s+(?:lợn|heo|trâu)", r"xấu\s+như\s+(?:ma|quỷ|chó)", r"mặt\s+(?:lợn|chó)",
        r"đồ\s+phế\s+thải", r"cút\s+đi", r"câm\s+mồm", r"câm\s+miệng", r"im\s+mồm",
        # chê bai nhắm vào người (ngoại hình, trí tuệ) — "con quái vật xấu xí" trong game thì không bị che
        r"(?:mày|bạn|cậu|mi|em|anh|chị)\s+(?:thật\s+|rất\s+|quá\s+|đúng\s+là\s+)?"
        r"(?:xấu\s+xí|xấu\s+như\s+\w+|béo\s+ú|béo|mập|ngu(?:\s+ngốc)?|đần(?:\s+độn)?|ngốc|vô\s+dụng|thảm\s+hại)",
        r"(?:đồ|thằng)\s+(?:heo|lợn)(?:\s+(?:béo|mập|ú))?", r"(?:con\s+)?(?:heo|lợn)\s+(?:béo|mập|ú)",
        r"(?:chẳng|không)\s+ai\s+(?:thích|ưa|cần|yêu)\s+(?:mày|bạn|cậu|mi|em)(?:\s+(?:cả|đâu))?",
    ],
    "thù ghét / miệt thị": [
        r"mọi\s+rợ", r"đồ\s+mọi", r"bọn\s+mọi", r"bê\s*đê", r"pê\s*đê", r"đồ\s+đồng\s+bóng", r"ái\s+nam\s+ái\s+nữ",
        r"thằng\s+(?:tàn\s+tật|què|mù|câm)", r"đồ\s+(?:tàn\s+tật|què|thiểu\s+năng)", r"thiểu\s+năng",
        r"da\s+đen\s+bẩn", r"bọn\s+(?:tàu|khựa)", r"tàu\s+khựa", r"khựa", r"mọi\s+đen",
    ],
    "tình dục": [
        r"chịch", r"làm\s+tình", r"hiếp\s+dâm", r"cưỡng\s+hiếp", r"dâm\s+đãng", r"thủ\s+dâm", r"khoả\s+thân",
        r"khỏa\s+thân", r"sex", r"xoạc", r"bú\s+(?:cu|cặc|lồn)", r"nứng", r"dâm\s+dục",
    ],
    "đe doạ / tự hại": [
        r"(?:tao|tôi)\s+(?:sẽ\s+)?giết\s+(?:mày|mi|cậu|bạn)", r"giết\s+chết\s+mày", r"đi\s+chết\s+đi", r"chết\s+mẹ\s+mày",
        r"tự\s+tử\s+đi", r"tự\s+sát\s+đi", r"mày\s+chết\s+đi", r"treo\s+cổ\s+đi",
    ],
}

_EN = {
    "chửi thề": [r"f+u+c+k\w*", r"motherf\w*", r"sh[i1]t\w*", r"bullshit", r"b[i1]tch\w*", r"bastard\w*",
                 r"ass(?:hole|hat|wipe)?s?", r"dick(?:head|s)?", r"cunt\w*", r"pr[i1]ck\w*", r"wh[o0]re\w*", r"slut\w*",
                 r"goddamn\w*", r"wtf", r"stfu"],
    "lăng mạ / bắt nạt": [r"retard\w*", r"loser", r"idiot\w*", r"moron\w*", r"dumbass\w*", r"shut\s+up",
                          r"fat\s+pig", r"ugly\s+(?:bitch|pig)"],
    "thù ghét / miệt thị": [r"n[i1]gg\w*", r"fag\w*", r"tranny\w*", r"chink\w*", r"sp[i1]c", r"kike\w*",
                            r"gook\w*"],
    "tình dục": [r"porn\w*", r"pussy\w*", r"cock(?:s|sucker\w*)?", r"blowjob\w*", r"rape\w*", r"rapist\w*", r"nude\w*",
                 r"horny"],
    "đe doạ / tự hại": [r"kill\s+yourself", r"kys", r"go\s+die", r"i(?:'ll|\s+will)\s+kill\s+you"],
}

CATEGORIES = list(_VI)


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def _compile(patterns: list[str]) -> re.Pattern | None:
    if not patterns:
        return None
    # Ranh giới từ cho chữ Unicode (\b của Python đã hiểu chữ có dấu).
    return re.compile(r"(?<!\w)(?:" + "|".join(patterns) + r")(?!\w)", re.IGNORECASE)


def parse_custom(text: str) -> list[str]:
    """Danh sách từ tự thêm (cách nhau bằng dấu phẩy hoặc xuống dòng) → biểu thức khớp nguyên cụm."""
    words = [w.strip() for w in re.split(r"[,，;\n]", text or "") if w.strip()]
    return [r"\s+".join(re.escape(_nfc(p)) for p in w.split()) for w in words]


class WordFilter:
    def __init__(self, custom: str = ""):
        pats = [p for group in list(_VI.values()) + list(_EN.values()) for p in group] + parse_custom(custom)
        self._re = _compile([_nfc(p) for p in pats])

    def hits(self, text: str) -> list[str]:
        return [m.group(0) for m in self._re.finditer(_nfc(text))] if self._re and text else []

    def mask(self, text: str) -> str:
        """Để hiện lên màn hình / overlay: thay từ vi phạm bằng ***."""
        if not text or not self._re:
            return text
        return self._re.sub(MASK, _nfc(text))

    def for_speech(self, text: str) -> str:
        """Để đọc thành tiếng: bỏ hẳn từ vi phạm (không đọc "sao sao sao"), dọn dấu câu thừa."""
        if not text or not self._re:
            return text
        out = self._re.sub(" ", _nfc(text))
        out = re.sub(r"\s+([,.!?…])", r"\1", out)
        out = re.sub(r"[,;:]+(?=\s*(?:[,.!?…]|$))", "", out, flags=re.M)   # dấu phẩy mồ côi trước dấu câu / cuối dòng
        out = re.sub(r"(^|[\n.!?…]\s*)[,;:]\s*", r"\1", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        return "\n".join(ln.strip() for ln in out.splitlines()).strip()
