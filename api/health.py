"""
GET /api/health            -> kiểm tra cấu hình (chỉ báo có/không, KHÔNG lộ giá trị bí mật)
GET /api/health?ping=<LOG_SECRET> -> gửi thử 1 dòng nhật ký vào Google Sheet và chẩn đoán lỗi
"""
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import core, web  # noqa: E402

VERSION = "1.10.0 (build 20261224-2200)"


def diagnose(res):
    if res.get("sent"):
        return "✅ Đã ghi 1 dòng thử (sự kiện 'Kiểm tra') vào tab Nhật ký. Nhật ký đang hoạt động."
    if res.get("reason", "").startswith("chưa có"):
        return "❌ Vercel chưa có biến LOG_WEBHOOK_URL (hoặc chưa Redeploy sau khi thêm)."
    st, body = res.get("status"), (res.get("body") or "")
    low = body.lower()
    if "sai mã bí mật" in body or "secret" in low and '"ok":false' in low.replace(" ", ""):
        return "❌ Mã bí mật không khớp: LOG_SECRET trên Vercel phải giống hệt SECRET trong Apps Script."
    if st in (401, 403) or "accounts.google.com" in low or "signin" in low:
        return "❌ Apps Script chưa cho phép 'Bất kỳ ai' truy cập. Triển khai lại: Người có quyền truy cập = Bất kỳ ai."
    if st == 404:
        return "❌ Sai URL ứng dụng web (hoặc bản triển khai đã bị xoá). Copy lại URL dạng .../exec."
    if "dopost" in low or "script function not found" in low:
        return "❌ Apps Script chưa có hàm doPost: dán lại code, bấm Lưu, rồi Triển khai > Quản lý > sửa > Phiên bản mới."
    if "getrange" in low or "null" in low and "nhật ký" in body.lower():
        return "❌ Không tìm thấy tab 'Nhật ký' trong Sheet (đổi tên tab?). Apps Script phải gắn với đúng Sheet."
    return f"❌ Apps Script trả lỗi (mã {st}). Xem chi tiết ở trường 'body'."


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = web.query(self)
        url = core.LOG_WEBHOOK_URL
        out = {
            "version": VERSION,
            "env": {
                "TG_BOT_TOKEN": bool(core.TG_TOKEN),
                "LINK_SECRET (đã đổi khỏi mặc định)": core.LINK_SECRET != "doi-chuoi-bi-mat-nay",
                "LOG_WEBHOOK_URL": bool(url),
                "LOG_WEBHOOK_URL đúng dạng .../exec": url.startswith("https://script.google.com/macros/s/") and url.rstrip("/").endswith("/exec"),
                "LOG_SECRET": bool(core.LOG_SECRET),
                "GEMINI_API_KEY": bool(os.environ.get("GEMINI_API_KEY")),
                "SITE_URL": core.SITE_URL,
            },
            "giả lập trình duyệt (curl_cffi)": core.IMPERSONATE is not None,
        }
        ping = q.get("ping")
        if ping is not None:
            if not core.LOG_SECRET or ping != core.LOG_SECRET:
                out["ping"] = "Muốn gửi thử thì thêm ?ping=<LOG_SECRET> (đúng mã bí mật)."
            else:
                res = core.log_event(self.headers, event="Kiểm tra", platform="", title="Dòng thử từ /api/health",
                                     source="Kiểm tra", status="OK")
                out["ping"] = {"kết quả": diagnose(res), "status": res.get("status"),
                               "body": (res.get("body") or res.get("reason") or "")[:300]}
        web.send_json(self, 200, out)
