"""
POST /api/dub {"link": "<link video gốc>"} -> lời thoại tiếng Việt kèm mốc thời gian (để trình duyệt đọc to).
Chỉ phục vụ XEM CÁ NHÂN trên web: không tạo file âm thanh, không có bản tải về.
"""
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import core, web, dub  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        b = web.read_json(self)
        link = core.extract_link(b.get("link", ""))
        if not link:
            return web.send_json(self, 400, {"ok": False, "error": "Thiếu link video."})
        info = {}
        try:
            info, data = dub.dub(link)
            web.send_json(self, 200, data)
            status, note = "OK", f"{len(data['segments'])} câu, ngôn ngữ {data['language']}"
        except dub.DubError as e:
            web.send_json(self, 422, {"ok": False, "error": str(e)})
            status, note = "Lỗi", str(e)
        except Exception:
            web.send_json(self, 500, {"ok": False, "error": "Lồng tiếng thất bại, vui lòng thử lại."})
            status, note = "Lỗi", "lỗi máy chủ"
        core.log_event(self.headers, event="Lồng tiếng", platform=info.get("platform", core.detect_platform(link)),
                       link=link, title=info.get("title", ""), channel=info.get("channel", ""),
                       duration=info.get("duration") or "", source="Web", status=status, note=note)
