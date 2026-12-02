"""GET /api/info?url=...  |  POST /api/info {"url": "...", "src": "web|share|pwa"}  -> danh sách chất lượng + dung lượng"""
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import core, web  # noqa: E402

SOURCES = {"web": "Web", "share": "Nút Chia sẻ", "pwa": "Ứng dụng (PWA)"}


def respond(h, url, src):
    code, data = core.get_info(url)
    web.send_json(h, code, data)
    # ghi nhật ký SAU khi đã trả kết quả cho người dùng
    core.log_event(h.headers, event="Lấy link", platform=data.get("platform", ""),
                   link=data.get("link") or (url or "")[:500], title=data.get("title", ""),
                   channel=data.get("channel", ""), duration=data.get("duration") or "",
                   source=SOURCES.get(src, "Web"),
                   status="OK" if data.get("ok") else "Lỗi", note="" if data.get("ok") else data.get("error", ""))


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = web.query(self)
        respond(self, q.get("url", ""), q.get("src", "web"))

    def do_POST(self):
        b = web.read_json(self)
        respond(self, b.get("url", ""), b.get("src", "web"))
