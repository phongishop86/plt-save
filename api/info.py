"""GET /api/info?url=...  |  POST /api/info {"url": "...", "src": "web|share|pwa"}  -> danh sách chất lượng + dung lượng"""
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import core, web  # noqa: E402

SOURCES = {"web": "Web", "share": "Nút Chia sẻ", "pwa": "Ứng dụng (PWA)"}


HIDDEN = ("hdr", "src_url", "video_url", "audio_url", "v_size", "a_size")


def public(data, debug=False):
    """Bỏ header/cookie và link nội bộ trước khi gửi cho trình duyệt."""
    if not data.get("ok"):
        return data
    out = dict(data)
    if not debug:
        out.pop("_raw", None)
    fm = data["formats"]
    # Có MP3 thì ẩn bản "Âm thanh M4A/WEBM" cho gọn (vẫn giữ nội bộ để chuyển MP3, lồng tiếng)
    if any(f["kind"] == "mp3" for f in fm):
        fm = [f for f in fm if not (f["kind"] == "audio" and f.get("ext") != "mp3")]
    out["formats"] = [{k: v for k, v in f.items() if k not in HIDDEN} for f in fm]
    out["subs"] = [{k: v for k, v in sb.items() if k not in ("url", "hdr")} for sb in data.get("subs", [])]
    return out


def respond(h, url, src, debug=""):
    code, data = core.get_info(url)
    sec = os.environ.get("LOG_SECRET", "")
    web.send_json(h, code, public(data, bool(sec) and debug == sec))
    # ghi nhật ký SAU khi đã trả kết quả cho người dùng
    core.log_event(h.headers, event="Lấy link", platform=data.get("platform", ""),
                   link=data.get("link") or (url or "")[:500], title=data.get("title", ""),
                   channel=data.get("channel", ""), duration=data.get("duration") or "",
                   source=SOURCES.get(src, "Web"),
                   status="OK" if data.get("ok") else "Lỗi", note="" if data.get("ok") else data.get("error", ""))


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = web.query(self)
        respond(self, q.get("url", ""), q.get("src", "web"), q.get("debug", ""))

    def do_POST(self):
        b = web.read_json(self)
        respond(self, b.get("url", ""), b.get("src", "web"))
