"""
GET /api/dl?d=...&s=...  -> tải về máy qua máy chủ, tên file plt-save_<tên video>.
- Bản ghép: ghép hình + tiếng rồi truyền thẳng (streaming)
- Bản có sẵn tiếng / âm thanh: truyền thẳng file gốc
Link được /api/info ký sẵn (HMAC), hết hạn sau 2 giờ, chỉ nhận máy chủ video của Facebook/YouTube/Douyin.
"""
import os
import subprocess
import sys
import tempfile
import unicodedata
import urllib.parse
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import core, web  # noqa: E402

EARLY = 8  # giây
CHUNK = 256 * 1024
FILE_MODE_MAX = 450 * 1024 * 1024  # /tmp của Vercel khoảng 512MB


def error_page(h, code, msg):
    body = (f"<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
            f"<div style='font-family:sans-serif;max-width:480px;margin:60px auto;padding:20px;text-align:center'>"
            f"<h3>⚠️ {msg}</h3><p><a href='/'>← Quay lại trang tải video</a></p></div>").encode()
    h.send_response(code)
    h.send_header("Content-Type", "text/html; charset=utf-8")
    h.send_header("Content-Length", str(len(body)))
    try:
        h._ready_cookie("err")  # trang web đọc cookie này để báo lỗi tại chỗ
    except Exception:
        pass
    h.end_headers()
    h.wfile.write(body)


class handler(BaseHTTPRequestHandler):
    def _ready_cookie(self, val):
        tk = "".join(ch for ch in (web.query(self).get("tk") or "") if ch.isalnum())[:20]
        if tk:
            self.send_header("Set-Cookie", f"plt_dl_{tk}={val}; Path=/; Max-Age=120; SameSite=Lax")

    def _headers(self, name, ctype, length=None):
        ascii_name = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
        ascii_name = ascii_name.encode("ascii", "ignore").decode().replace('"', "") or "plt-save.mp4"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name)}")
        if length:
            self.send_header("Content-Length", str(length))
        self._ready_cookie("ok")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self):
        q = web.query(self)
        p = core.read_dl(q.get("d"), q.get("s"))
        if not p:
            return error_page(self, 403, "Link tải đã hết hạn. Vui lòng dán lại link video và bấm Tải video.")
        name = p.get("n") or "plt-save.mp4"
        ext = name.rsplit(".", 1)[-1].lower()
        ctype = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "webm": "video/webm", "srt": "application/x-subrip"}.get(ext, "video/mp4")
        plat, hdr = p.get("p", ""), p.get("h") or {}
        clip = core.parse_clip(q.get("cs"), q.get("ce")) if p.get("m") != "srt" else None
        if clip:  # tên file ghi rõ đoạn đã cắt
            name = name.rsplit(".", 1)[0] + core.clip_tag(clip) + "." + ext
        if p.get("m") == "srt":
            sent = self._pipe(core.srt_cmd(p["v"], plat, hdr), name, ctype,
                              "Không tải được phụ đề (link có thể đã hết hạn). Vui lòng thử lại.")
            event = "Tải phụ đề"
        elif p.get("m") == "mp3":
            sent = self._pipe(core.mp3_cmd(p["v"], plat, hdr=hdr, clip=clip), name, "audio/mpeg",
                              "Không chuyển được MP3 (link gốc có thể đã hết hạn). Vui lòng thử lại.")
            event = "Tải về"
        elif p.get("a"):
            tc = bool(p.get("tc"))
            if (p.get("sz") or 0) > FILE_MODE_MAX and not tc:  # quá lớn so với /tmp: truyền thẳng như cũ
                sent = self._pipe(core.stream_merge_cmd(p["v"], p["a"], plat, hdr, clip), name, ctype,
                                  "Không ghép được video (link gốc có thể đã hết hạn). Vui lòng thử lại.")
            else:  # MP4 chuẩn (faststart), mở được trên điện thoại; AV1/VP9 -> H.264
                sent = self._file(lambda out: core.stream_merge_cmd(p["v"], p["a"], plat, hdr, clip, out, tc=tc),
                                  name, ctype, "Không ghép được video (link gốc có thể đã hết hạn). Vui lòng thử lại.")
            event = "Tải về"
        elif clip:
            if ext in ("mp4", "m4a"):
                sent = self._file(lambda out: core.single_cmd(p["v"], plat, ext, hdr, clip, out, tc=bool(p.get("tc"))),
                                  name, ctype, "Không cắt được video (link gốc có thể đã hết hạn). Vui lòng thử lại.")
            else:
                sent = self._pipe(core.single_cmd(p["v"], plat, ext, hdr, clip), name, ctype,
                                  "Không cắt được video (link gốc có thể đã hết hạn). Vui lòng thử lại.")
            event = "Tải về"
        else:
            sent = self._single(p, name, ctype)
            event = "Tải về"
        if sent is not None:
            q_label = p.get("q", "") + (f" · cắt {clip[0]:g}s–{clip[0] + clip[1]:g}s" if clip else "")
            core.log_event(self.headers, event=event, platform=plat, link=p.get("l", ""),
                           title=p.get("t", ""), channel=p.get("o", ""), quality=q_label,
                           size_mb=round(sent / 1048576, 1) if sent else "", source="Web",
                           status="OK" if sent > 0 else "Lỗi")

    def _single(self, p, name, ctype):
        """Tải thẳng 1 file (đã có sẵn tiếng) qua máy chủ để đặt tên plt-save_..."""
        try:
            r = core.requests.get(p["v"], headers=core.http_headers(p.get("p", ""), p.get("h")),
                                  stream=True, timeout=20)
            r.raise_for_status()
        except Exception:
            error_page(self, 502, "Không tải được video (link gốc có thể đã hết hạn). Vui lòng thử lại.")
            return 0
        sent = 0
        try:
            self._headers(name, ctype, r.headers.get("Content-Length"))
            for chunk in r.iter_content(CHUNK):
                if chunk:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    sent += len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            r.close()
        return sent

    def _file(self, build_cmd, name, ctype, err_msg):
        """Tạo file MP4 chuẩn trong /tmp rồi gửi (điện thoại mở/lưu được).
        Xong trong EARLY giây: gửi kèm Content-Length. Lâu hơn: gửi header sớm để trình duyệt/Vercel
        không cắt kết nối (lỗi ERR_CONNECTION_CLOSED), rồi gửi file khi xong."""
        fd, out = tempfile.mkstemp(suffix="." + (name.rsplit(".", 1)[-1] or "mp4"), dir="/tmp")
        os.close(fd)
        proc = subprocess.Popen(build_cmd(out), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        early = False
        try:
            try:
                proc.wait(timeout=EARLY)
            except subprocess.TimeoutExpired:
                early = True
                self._headers(name, ctype)          # trình duyệt bắt đầu hiện mục tải, chờ dữ liệu
                self.wfile.flush()
                try:
                    proc.wait(timeout=265 - EARLY)
                except subprocess.TimeoutExpired:
                    proc.kill()
            ok = proc.returncode == 0 and os.path.getsize(out) > 1000
            if not ok:
                if not early:
                    error_page(self, 502, err_msg)
                return 0
            sent = 0
            try:
                if not early:
                    self._headers(name, ctype, os.path.getsize(out))
                with open(out, "rb") as fh:
                    while True:
                        chunk = fh.read(CHUNK)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                        sent += len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return sent
        finally:
            if proc.poll() is None:
                proc.kill()
            try:
                os.remove(out)
            except OSError:
                pass

    def _pipe(self, cmd, name, ctype, err_msg):
        """Chạy ffmpeg và truyền thẳng kết quả về trình duyệt."""
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            first = proc.stdout.read(CHUNK)
            if not first:
                proc.kill()
                error_page(self, 502, err_msg)
                return 0
            self._headers(name, ctype)
            self.wfile.write(first)
            sent = len(first)
            while True:
                chunk = proc.stdout.read(CHUNK)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
                sent += len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # người dùng huỷ tải
        finally:
            if proc.poll() is None:
                proc.kill()
        return locals().get("sent", 0)
