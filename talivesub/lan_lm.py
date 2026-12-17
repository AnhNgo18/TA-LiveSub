"""Tự dò LM Studio trên máy này và các máy khác trong mạng nhà.

Máy chạy LM Studio: tab Developer → Start Server + bật "Serve on Local Network" (cổng mặc định 1234).
Mọi hàm đều chặn: gọi từ luồng nền.
"""
import ipaddress
import json
import socket
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlsplit

from .translator import TranslatorError, open_url

PORT = 1234
DEFAULT_URL = f"http://localhost:{PORT}/v1"
SETUP_HINT = ("Trên máy chạy LM Studio: tab Developer → bật Start Server và \"Serve on Local Network\" "
              f"(cổng {PORT}); hai máy cùng một mạng. Windows hỏi tường lửa thì bấm Allow.")


class LanError(TranslatorError):
    def __init__(self, msg, http=None, net=None):
        super().__init__(msg)
        self.http, self.net = http, net


@dataclass
class RemoteModel:
    id: str
    loaded: bool | None = None   # None = máy chủ không cho biết


@dataclass
class Found:
    base: str            # http://192.168.1.20:1234 (chưa có /v1)
    models: int
    is_this_pc: bool

    @property
    def host(self) -> str:
        return urlsplit(self.base).hostname or self.base

    @property
    def url(self) -> str:
        return self.base + "/v1"


def normalize(raw: str) -> str | None:
    """ "192.168.1.20" / "192.168.1.20:1234" / "http://may-kia:1234/v1" → "http://192.168.1.20:1234/v1"."""
    s = (raw or "").strip()
    if not s:
        return None
    if "://" not in s:
        s = "http://" + s
    try:
        u = urlsplit(s)
        host, port = u.hostname, u.port
    except ValueError:
        return None
    if not host or u.scheme not in ("http", "https"):
        return None
    if ":" in host:
        host = f"[{host}]"
    return f"{u.scheme}://{host}:{port or PORT}/v1"


def base_of(url: str) -> str:
    """ "http://x:1234/v1" → "http://x:1234"."""
    u = url.strip().rstrip("/")
    return u[:-3] if u.endswith("/v1") else u


def host_of(url: str) -> str:
    return urlsplit(url).hostname or url


def is_this_pc(host: str) -> bool:
    return host in ("localhost", "127.0.0.1", "::1") or host in local_ipv4()


def get_json(url: str, timeout: float = 4):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with open_url(req, timeout) as r:
            return json.loads(r.read(4_000_000).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise LanError(f"HTTP {e.code}", http=e.code) from None
    except urllib.error.URLError as e:
        r = e.reason
        net = ("timeout" if isinstance(r, (socket.timeout, TimeoutError)) else
               "refused" if isinstance(r, ConnectionRefusedError) else
               "dns" if isinstance(r, socket.gaierror) else "other")
        raise LanError(str(r), net=net) from None
    except (socket.timeout, TimeoutError):
        raise LanError("timeout", net="timeout") from None
    except (OSError, ValueError) as e:
        raise LanError(str(e), net="other") from None


def fetch_models(url: str, timeout: float = 4) -> list[RemoteModel]:
    """Danh sách model của máy chủ. Ưu tiên API riêng của LM Studio (/api/v0/models: biết model nào đang nạp)."""
    base = base_of(url)
    try:
        data = get_json(base + "/api/v0/models", timeout).get("data")
        if isinstance(data, list):
            return [RemoteModel(m["id"], (m.get("state") == "loaded") if "state" in m else None)
                    for m in data if isinstance(m, dict) and m.get("id") and m.get("type") != "embeddings"]
    except LanError as e:
        if e.http in (401, 403) or e.net in ("timeout", "refused", "dns"):
            raise
    except (AttributeError, KeyError, TypeError):
        pass
    try:
        data = get_json(base + "/v1/models", timeout).get("data")
    except AttributeError:
        data = None
    if not isinstance(data, list):
        raise LanError("Máy kia trả lời nhưng không phải LM Studio / máy chủ OpenAI-compatible")
    return [RemoteModel(m["id"]) for m in data
            if isinstance(m, dict) and m.get("id") and "embed" not in m["id"].lower()]


def explain(error: Exception, url: str) -> str:
    host = host_of(url)
    if isinstance(error, LanError):
        if error.http in (401, 403):
            return "LM Studio ở máy kia đang bật yêu cầu API token: tắt nó (Developer → Server Settings)."
        if error.net in ("timeout", "refused"):
            return f"Không kết nối được {host}. {SETUP_HINT}"
        if error.net == "dns":
            return f"Không tìm thấy máy {host}. Kiểm tra lại địa chỉ IP."
    return f"Lỗi kết nối {host}: {error}"


def local_ipv4() -> list[str]:
    """IPv4 mạng nội bộ của máy này (Wi-Fi / LAN), bỏ loopback."""
    ips = set()
    try:   # địa chỉ của đường ra mạng chính (UDP connect không gửi gói nào)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    out = []
    for ip in ips:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_private and not a.is_loopback and not a.is_link_local:
            out.append(ip)
    return sorted(out)


def _ip_key(ip: str) -> int:
    try:
        return int(ipaddress.ip_address(ip))
    except ValueError:
        return 0


def scan() -> list[Found]:
    """Hỏi cổng 1234 của mọi máy cùng dải /24 với máy này (+ chính máy này). Mất vài giây.
    Máy khác xếp trước, máy này xếp sau cùng."""
    mine = local_ipv4()
    targets = {"127.0.0.1"}
    for ip in mine:
        prefix = ".".join(ip.split(".")[:3])
        targets.update(f"{prefix}.{i}" for i in range(1, 255))

    def probe(ip):
        base = f"http://{ip}:{PORT}"
        try:
            get_json(base + "/v1/models", 0.8)   # hỏi nhanh; chỉ máy trả lời mới hỏi kỹ
            models = fetch_models(base, 3)
        except Exception:   # noqa: BLE001
            return None
        return Found(base, len(models), ip in mine or ip == "127.0.0.1")

    with ThreadPoolExecutor(max_workers=96) as ex:
        found = [f for f in ex.map(probe, sorted(targets)) if f]
    # Máy này trả lời cả 127.0.0.1 lẫn IP LAN: giữ một.
    if any(f.is_this_pc and f.host != "127.0.0.1" for f in found):
        found = [f for f in found if f.host != "127.0.0.1"]
    return sorted(found, key=lambda f: (f.is_this_pc, _ip_key(f.host)))


def warm_up(url: str, model: str, timeout: float = 120):
    """Gọi model một lần để LM Studio nạp sẵn (lần đầu nạp mất vài chục giây, quá giới hạn chờ 20 s
    của lúc dịch). Model sai tên / máy không bật → báo lỗi dễ hiểu."""
    base = base_of(url)
    body = {"model": model.strip(), "stream": False, "max_tokens": 4, "temperature": 0,
            "messages": [{"role": "user", "content": "Reply with OK."}]}
    req = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with open_url(req, timeout) as r:
            r.read()
    except urllib.error.HTTPError as e:
        detail = e.read(1500).decode("utf-8", "replace")
        try:
            msg = json.loads(detail).get("error")
            detail = (msg.get("message") if isinstance(msg, dict) else msg) or detail
        except (ValueError, AttributeError):
            pass
        if e.code in (401, 403):
            raise TranslatorError(explain(LanError("", http=e.code), url)) from None
        raise TranslatorError(f"LM Studio ở {host_of(url)} báo lỗi với model \"{model}\": {str(detail)[:300]}") from None
    except urllib.error.URLError as e:
        r = e.reason
        net = "timeout" if isinstance(r, (socket.timeout, TimeoutError)) else "refused"
        raise TranslatorError(explain(LanError(str(r), net=net), url)) from None
    except (socket.timeout, TimeoutError):
        raise TranslatorError(f"LM Studio ở {host_of(url)} nạp model quá lâu (hơn {int(timeout)} s).") from None


# ---------------------------------------------------------------- nạp / gỡ model (API riêng của LM Studio 0.4+)
@dataclass
class Loaded:
    key: str            # tên model, vd "google/gemma-4-e4b"
    instance: str       # mã bản đang nạp (thường trùng key) — dùng làm "model" khi gọi /v1/chat/completions


def _post_json(url: str, body: dict, timeout: float):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with open_url(req, timeout) as r:
            return json.loads(r.read(1_000_000).decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read(1500).decode("utf-8", "replace")
        try:
            err = json.loads(detail).get("error")
            detail = (err.get("message") if isinstance(err, dict) else err) or detail
        except (ValueError, AttributeError):
            pass
        raise LanError(str(detail)[:300], http=e.code) from None
    except urllib.error.URLError as e:
        r = e.reason
        raise LanError(str(r), net="timeout" if isinstance(r, (socket.timeout, TimeoutError)) else "refused") from None
    except (socket.timeout, TimeoutError):
        raise LanError("timeout", net="timeout") from None


def lm_catalog(url: str, timeout: float = 6):
    """(model đang nạp, {tên model: dung lượng byte}) theo /api/v1/models. None = LM Studio cũ, không có API này."""
    try:
        data = get_json(base_of(url) + "/api/v1/models", timeout)
    except LanError as e:
        if e.http in (404, 405):
            return None
        raise
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return None
    loaded, sizes = [], {}
    for m in data["models"]:
        if not isinstance(m, dict) or m.get("type") != "llm" or not m.get("key"):
            continue
        sizes[m["key"]] = int(m.get("size_bytes") or 0)
        for inst in m.get("loaded_instances") or []:
            if isinstance(inst, dict) and inst.get("id"):
                loaded.append(Loaded(m["key"], inst["id"]))
    return loaded, sizes


def unload(url: str, instance: str, timeout: float = 60):
    _post_json(base_of(url) + "/api/v1/models/unload", {"instance_id": instance}, timeout)


def load(url: str, model: str, context_length: int | None = None, timeout: float = 900) -> str:
    """Nạp model, chờ tới khi xong; trả mã bản vừa nạp."""
    body = {"model": model}
    if context_length:
        body["context_length"] = context_length
    out = _post_json(base_of(url) + "/api/v1/models/load", body, timeout)
    return (out or {}).get("instance_id") or model


def switch_model(url: str, model: str, context_length: int | None = None, step=lambda text, size: None) -> str:
    """Cho LM Studio chạy đúng một model: gỡ các model khác đang nạp (trả bộ nhớ card), rồi nạp model này
    nếu chưa nạp. Trả tên dùng khi gọi dịch. LM Studio cũ (không có API nạp/gỡ): gọi thử để LM Studio tự nạp."""
    try:
        cat = lm_catalog(url)
    except LanError as e:
        raise TranslatorError(explain(e, url)) from None
    if cat is None:
        step(f"Đang nạp {model}", 0)
        warm_up(url, model, timeout=600)
        return model
    loaded, sizes = cat
    keep = next((m for m in loaded if m.key == model), None)
    try:
        for m in loaded:
            if m is not keep:
                step(f"Đang gỡ {m.key}", 0)
                unload(url, m.instance)
        if keep:
            return keep.instance
        step(f"Đang nạp {model}", sizes.get(model, 0))
        return load(url, model, context_length)
    except LanError as e:
        if e.net or e.http in (401, 403):
            raise TranslatorError(explain(e, url)) from None
        raise TranslatorError(f"LM Studio ở {host_of(url)} báo lỗi với model \"{model}\": {e}") from None
