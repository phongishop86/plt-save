"""
Lõi xử lý chung - PLT Tải Video v1.1.0
- Lấy link tải (Facebook, YouTube qua yt-dlp; Douyin tự xử lý)
- Đo dung lượng từng chất lượng
- Tải file tạm và gửi qua bot Telegram
- Mã kết nối Telegram (ký HMAC, không cần cơ sở dữ liệu)
"""
import base64
import hashlib
import hmac
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import requests
import yt_dlp

MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
DESKTOP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")

TG_LIMIT = 50 * 1024 * 1024          # bot Telegram gửi tối đa 50MB
TG_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
TG_BOT_USERNAME = os.environ.get("TG_BOT_USERNAME", "PLT_TaiVideo_bot")
LINK_SECRET = os.environ.get("LINK_SECRET", "doi-chuoi-bi-mat-nay")
SITE_URL = os.environ.get("SITE_URL", "https://save.phatloctech.vn").rstrip("/")
SHOP_URL = os.environ.get("SHOP_URL", "https://phatloctech.vn")

PROMO = (f"📥 Tải bởi PLT Tải Video – {SITE_URL.replace('https://', '')}\n"
         f"🛒 Linh phụ kiện máy tính, dịch vụ tin học: {SHOP_URL.replace('https://', '')}")


def detect_platform(url: str) -> str:
    u = url.lower()
    if "douyin.com" in u or "iesdouyin.com" in u:
        return "douyin"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    if "facebook.com" in u or "fb.watch" in u or "fb.com" in u:
        return "facebook"
    if "tiktok.com" in u:
        return "tiktok"
    if "instagram.com" in u:
        return "instagram"
    if "bilibili.com" in u or "b23.tv" in u:
        return "bilibili"
    if "twitter.com" in u or "://x.com" in u or ".x.com/" in u:
        return "twitter"
    if "vimeo.com" in u:
        return "vimeo"
    return "other"


# Giả lập trình duyệt thật (dấu vân tay TLS) khi có curl_cffi – giúp ít bị chặn
try:
    import curl_cffi  # noqa: F401
    from yt_dlp.networking.impersonate import ImpersonateTarget
    IMPERSONATE = ImpersonateTarget.from_str("chrome")
except Exception:  # thư viện chưa cài: chạy như cũ
    IMPERSONATE = None


def http_headers(platform, hdr=None):
    """Header khi tải file từ máy chủ video (một số nền tảng bắt buộc Referer/Cookie)."""
    h = {"User-Agent": ua_for(platform)}
    for k, v in (hdr or {}).items():
        if k in ("User-Agent", "Referer", "Origin", "Cookie") and v:
            h[k] = v
    return h


def ff_input(url, platform, hdr=None, clip=None):
    """Tham số đầu vào ffmpeg: header + (tuỳ chọn) cắt đoạn [bắt đầu, độ dài] trước -i."""
    h = http_headers(platform, hdr)
    args = ["-user_agent", h.pop("User-Agent")]
    if h:
        args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in h.items())]
    if clip:
        args += ["-ss", str(clip[0]), "-t", str(clip[1])]
    return args + ["-i", url]


def ua_for(platform):
    return MOBILE_UA if platform == "douyin" else DESKTOP_UA


# ---------------- DOUYIN ----------------
def _http_get(url, ua=MOBILE_UA):
    r = requests.get(url, headers={"User-Agent": ua, "Accept-Language": "zh-CN,zh;q=0.9"},
                     timeout=15, allow_redirects=True)
    return r.url, r.text


# ---------------- FACEBOOK: BỘ ĐỌC DỰ PHÒNG ----------------
# Khi yt-dlp không ra bản video nào (Facebook đổi cấu trúc), tự đọc trang như trình duyệt thật:
#  B1. Mở link (share/r, share/v, fb.watch...) -> theo chuyển hướng để lấy mã video.
#  B2. Lấy HTML ở nhiều "giao diện" (www desktop, m. mobile, mbasic) với dấu vân tay Chrome.
#  B3. Tìm link MP4 có tiếng (browser_native_hd/sd, playable_url...) gần mã video.
#  B4. Không có thì lấy bộ DASH (hình riêng + tiếng riêng) để máy chủ ghép.
FB_PROG_RE = re.compile(r'"(browser_native_hd_url|browser_native_sd_url|playable_url_quality_hd|playable_url|hd_src|sd_src|hd_src_no_ratelimit|sd_src_no_ratelimit)"\s*:\s*"((?:[^"\\]|\\.)+)"')
FB_DASH_RE = re.compile(r'\{[^{}]*?"base_url"\s*:\s*"((?:[^"\\]|\\.)+)"[^{}]*?\}')


def _unjson(x):
    try:
        return json.loads('"' + x + '"')
    except Exception:
        return None


def _fb_get(url, ua):
    hdr = {"User-Agent": ua, "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none", "Sec-Fetch-Dest": "document"}
    try:
        from curl_cffi import requests as creq
        r = creq.get(url, headers=hdr, impersonate="chrome", timeout=15, allow_redirects=True)
    except Exception:
        r = requests.get(url, headers=hdr, timeout=15, allow_redirects=True)
    return str(r.url), r.text or ""


def _fb_video_id(u):
    for pat in (r"/reel/(\d+)", r"/videos/(?:[^/?]+/)?(\d+)", r"[?&]v=(\d+)", r"video_id=(\d+)", r"/watch/?\?v=(\d+)", r"story_fbid=(\d+)"):
        m = re.search(pat, u)
        if m:
            return m.group(1)
    return ""


def fb_scrape(url):
    final, html = _fb_get(url, DESKTOP_UA)
    vid = _fb_video_id(final) or _fb_video_id(url)
    pages = [html]
    if vid:
        for u, ua in ((f"https://www.facebook.com/reel/{vid}", DESKTOP_UA),
                      (f"https://m.facebook.com/watch/?v={vid}", MOBILE_UA),
                      (f"https://mbasic.facebook.com/watch/?v={vid}", MOBILE_UA)):
            if any("fbcdn" in p and FB_PROG_RE.search(p) for p in pages):
                break
            try:
                pages.append(_fb_get(u, ua)[1])
            except Exception:
                pass
    title = ""
    hd = sd = ""
    dash_v, dash_a = [], []
    for txt in pages:
        if not title:
            m = re.search(r'<meta property="og:title" content="([^"]{1,300})"', txt) or re.search(r"<title>([^<]{1,300})</title>", txt)
            title = html_unescape(m.group(1)) if m else ""
        anchor = txt.find(vid) if vid else -1
        cands = []
        for m in FB_PROG_RE.finditer(txt):
            u = _unjson(m.group(2))
            if not u or "fbcdn" not in u:
                continue
            dist = abs(m.start() - anchor) if anchor >= 0 else m.start()
            cands.append((dist, "hd" in m.group(1), u))
        cands.sort(key=lambda c: c[0])
        for _, is_hd, u in cands:
            if is_hd and not hd:
                hd = u
            if not is_hd and not sd:
                sd = u
        for m in FB_DASH_RE.finditer(txt):
            blk, u = m.group(0), _unjson(m.group(1))
            if not u or "fbcdn" not in u:
                continue
            mh = re.search(r'"height"\s*:\s*(\d+)', blk)
            mime = re.search(r'"mime_type"\s*:\s*"([^"]+)"', blk)
            mime = mime.group(1) if mime else ""
            if mime.startswith("audio"):
                dash_a.append(u)
            elif mime.startswith("video") and mh:
                cod = re.search(r'"codecs"\s*:\s*"([^"]+)"', blk)
                dash_v.append({"url": u, "height": int(mh.group(1)), "vc": codec_family(cod.group(1) if cod else "")})
        if hd or sd:
            break
    return {"title": title, "hd": hd, "sd": sd, "dash_v": dash_v, "dash_a": dash_a[:1], "vid": vid}


def html_unescape(t):
    import html as _h
    return _h.unescape(t)


def fb_fallback_formats(url):
    """Danh sách định dạng từ bộ đọc dự phòng (cùng khuôn với ytdlp_info)."""
    r = fb_scrape(url)
    hdr = {"Referer": "https://www.facebook.com/"}
    fm = []
    for key, name in (("hd", "HD"), ("sd", "SD")):
        if r[key]:
            fm.append({"kind": "av", "label": f"Video {name}", "url": r[key], "ext": "mp4", "hdr": hdr,
                       "height": None, "width": None, "vc": "h264", "filesize": None})
    if r["dash_a"] and r["dash_v"]:
        a = r["dash_a"][0]
        vids = sorted(r["dash_v"], key=lambda x: (-x["height"], CODEC_RANK.get(x["vc"], 0)))
        has_h264 = any(v["vc"] in ("h264", "hevc") for v in vids)
        seen = set()
        for v in vids:
            tc = v["vc"] in ("av1", "vp9")
            if v["height"] in seen or (tc and has_h264):
                continue
            seen.add(v["height"])
            hh = min(v["height"], 720) if tc else v["height"]
            fm.append({"kind": "merge", "label": f"Video {hh}p", "ext": "mp4", "height": hh, "width": None, "url": "",
                       "video_url": v["url"], "audio_url": a, "hdr": hdr, "filesize": None, "vc": v["vc"], "tc": tc,
                       "v_size": None, "a_size": None})
        fm.append({"kind": "audio", "label": "Âm thanh M4A", "url": a, "ext": "m4a", "hdr": hdr, "height": None, "filesize": None})
    vids = slim_videos([f for f in fm if f["kind"] in ("av", "merge")])
    return r["title"], vids + [f for f in fm if f["kind"] == "audio"]


def douyin_info(url: str):
    final_url, _ = _http_get(url)
    m = (re.search(r"/video/(\d+)", final_url) or re.search(r"modal_id=(\d+)", final_url)
         or re.search(r"/video/(\d+)", url) or re.search(r"modal_id=(\d+)", url))
    if not m:
        raise ValueError("Không tìm thấy mã video Douyin trong link.")
    vid = m.group(1)
    _, html = _http_get(f"https://www.iesdouyin.com/share/video/{vid}/")
    m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", html, re.S)
    if not m:
        raise ValueError("Douyin đổi cấu trúc trang hoặc video bị ẩn.")
    data = json.loads(m.group(1))
    item = None
    for val in data.get("loaderData", {}).values():
        if isinstance(val, dict) and val.get("videoInfoRes"):
            lst = val["videoInfoRes"].get("item_list") or []
            if lst:
                item = lst[0]
                break
    if not item:
        raise ValueError("Video Douyin không tồn tại hoặc đã bị xóa.")
    video = item.get("video", {})
    play = (video.get("play_addr", {}).get("url_list") or [None])[0]
    if not play:
        raise ValueError("Không lấy được link phát của video Douyin.")
    play_nowm = play.replace("playwm", "play")
    h, w = video.get("height"), video.get("width")
    q = f"{h}p" if h else ""
    formats = [{"label": f"Video {q} không logo".replace("  ", " "), "url": play_nowm, "ext": "mp4",
                "kind": "av", "height": h, "width": w, "filesize": None}]
    if play_nowm != play:
        formats.append({"label": f"Video {q} có logo".replace("  ", " "), "url": play, "ext": "mp4",
                        "kind": "av", "height": h, "width": w, "filesize": None})
    music = (item.get("music", {}).get("play_url", {}).get("url_list") or [None])[0]
    if music:
        formats.append({"label": "Nhạc nền MP3", "url": music, "ext": "mp3",
                        "kind": "audio", "height": None, "filesize": None})
    return {"title": item.get("desc") or f"douyin_{vid}",
            "channel": (item.get("author") or {}).get("nickname") or "",
            "thumbnail": (video.get("cover", {}).get("url_list") or [None])[0],
            "duration": round((video.get("duration") or 0) / 1000) or None,
            "formats": formats}


# ---------------- FACEBOOK / YOUTUBE ----------------
TRANSCODE_MAX = 240   # chỉ chuyển AV1/VP9 -> H.264 cho video ≤ 4 phút (máy chủ Vercel miễn phí khá yếu)
CODEC_RANK = {"h264": 0, "hevc": 1, "vp9": 2, "av1": 3}


def codec_family(vc):
    """Nhóm mã hoá hình. None/không rõ: coi như H.264 (bản HD/SD có tiếng của Facebook)."""
    v = (vc or "").lower()
    if v.startswith(("av01", "av1")):
        return "av1"
    if v.startswith(("vp09", "vp9", "vp8")):
        return "vp9"
    if v.startswith(("hev", "hvc", "h265", "bytevc1")):
        return "hevc"
    return "h264"


def slim_videos(vids, keep=3):
    """Gọn danh sách: bản cao nhất (có thể 1080p/2K/4K) + 1 bản ~720p + 1 bản nhẹ ~480p trở xuống.
    Cùng độ phân giải: ưu tiên bản có sẵn tiếng (tải thẳng, nhanh hơn bản ghép)."""
    vids = sorted(vids, key=lambda x: (-(x.get("height") or 0), x["kind"] != "av"))
    uniq, seen = [], set()
    for v in vids:
        k = v.get("height") or v["label"]
        if k not in seen:
            seen.add(k)
            uniq.append(v)
    if len(uniq) <= keep:
        return uniq
    pick = [uniq[0]]
    for cap in (720, 480):
        c = next((v for v in uniq if v not in pick and (v.get("height") or 0) <= cap), None)
        if c:
            pick.append(c)
    for v in uniq:                       # còn thiếu thì lấy thêm theo thứ tự cao → thấp
        if len(pick) >= keep:
            break
        if v not in pick:
            pick.append(v)
    return sorted(pick, key=lambda x: -(x.get("height") or 0))


def ytdlp_info(url: str):
    platform = detect_platform(url)
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
            "socket_timeout": 15, "http_headers": {"User-Agent": DESKTOP_UA}, "cachedir": False}
    if IMPERSONATE is not None and platform != "youtube":
        opts["impersonate"] = IMPERSONATE
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info.get("_type") == "playlist" and info.get("entries"):
            info = next(e for e in info["entries"] if e)
        hdrs = {}
        for f in info.get("formats") or []:
            if not f.get("url"):
                continue
            h = {k: v for k, v in (f.get("http_headers") or {}).items() if k in ("Referer", "Origin", "User-Agent")}
            try:
                ck = ydl.cookiejar.get_cookie_header(f["url"])
            except Exception:
                ck = ""
            if ck:
                h["Cookie"] = ck
            hdrs[f["url"]] = h

    av, vonly, aonly = [], [], []
    for f in info.get("formats") or []:
        furl, proto = f.get("url"), f.get("protocol") or ""
        if not furl or not proto.startswith("http"):
            continue
        vc, ac = f.get("vcodec"), f.get("acodec")
        # yt-dlp: "none" = KHÔNG có; None = không rõ (bản HD/SD Facebook có tiếng thuộc loại này)
        has_v = vc != "none" and not (vc is None and f.get("video_ext") == "none")
        has_a = ac != "none" and not (ac is None and f.get("audio_ext") == "none")
        fid0 = str(f.get("format_id") or "")
        # Facebook DASH: mã kết thúc bằng "v" là hình KHÔNG tiếng (yt-dlp đôi khi không ghi codec)
        if platform == "facebook" and ac is None and re.fullmatch(r"\d+v", fid0):
            has_a = False
        h, ext = f.get("height"), f.get("ext") or "mp4"
        item = {"url": furl, "hdr": hdrs.get(furl) or {}, "ext": ext, "height": h, "width": f.get("width"), "q": f.get("quality") or 0,
                "vc": codec_family(vc) if has_v else "",
                "filesize": f.get("filesize") or f.get("filesize_approx"), "fid": f.get("format_id") or ""}
        if has_v and has_a:
            name = f"Video {h}p" if h else f"Video {item['fid'].upper()}".strip()
            av.append({**item, "kind": "av", "label": name})
        elif has_v:
            vonly.append({**item, "kind": "video"})
        elif has_a:
            abr = f.get("abr")
            aonly.append({**item, "kind": "audio", "abr": abr or 0,
                          "label": f"Âm thanh {ext.upper()}" + (f" {int(abr)}k" if abr else "")})

    def dedupe(lst, key):
        seen, res = set(), []
        for x in lst:
            k = key(x)
            if k not in seen:
                seen.add(k)
                res.append(x)
        return res

    rank = lambda x: CODEC_RANK.get(x.get("vc"), 0)
    av.sort(key=lambda x: (-(x["height"] or 0), rank(x), -x["q"], -(x["filesize"] or 0)))
    av = dedupe(av, lambda x: x["label"])
    # âm thanh tốt nhất, ưu tiên m4a (ghép vào mp4 được)
    aonly.sort(key=lambda x: (x["ext"] != "m4a", -x["abr"], -(x["filesize"] or 0)))
    best_audio = aonly[0] if aonly else None

    # Bản GHÉP hình + tiếng (máy chủ ghép, gửi qua Telegram): chỉ cho độ phân giải cao hơn bản có sẵn tiếng
    merged = []
    if best_audio:
        top_av = max([x["height"] or 0 for x in av] or [0])
        # cùng độ phân giải: ưu tiên H.264 (mở được trên mọi điện thoại), rồi HEVC, VP9, AV1
        vonly.sort(key=lambda x: (x["ext"] not in ("mp4", "webm"), -(x["height"] or 0), rank(x), -(x["filesize"] or 0)))
        dur = info.get("duration") or 0
        has_h264 = any(x.get("vc") in ("h264", "hevc") for x in av + vonly)
        for v in dedupe(vonly, lambda x: x["height"]):
            tc = v["vc"] in ("av1", "vp9")  # điện thoại thường không mở được -> máy chủ chuyển sang H.264
            # Có sẵn bản H.264 (dù thấp hơn) thì bỏ bản AV1/VP9: tải nhanh, không phải chờ chuyển đổi
            if tc and (has_h264 or not dur or dur > TRANSCODE_MAX):
                continue
            # không rõ độ phân giải: vẫn nhận nếu chưa có bản sẵn tiếng nào
            if ((v["height"] or 0) > top_av or (not v["height"] and not av)) and best_audio["ext"] in ("m4a", "mp4"):
                size = (v["filesize"] + best_audio["filesize"]) if v["filesize"] and best_audio["filesize"] else None
                hh = min(v["height"] or 720, 720) if tc else v["height"]   # bản chuyển H.264 ra tối đa 720p
                merged.append({"kind": "merge", "label": f"Video {hh}p" if hh else "Video HD", "ext": "mp4",
                               "height": hh, "width": v.get("width"), "url": "", "video_url": v["url"],
                               "hdr": v.get("hdr") or {},
                               "audio_url": best_audio["url"], "filesize": size, "vc": v["vc"], "tc": tc,
                               "v_size": v["filesize"], "a_size": best_audio["filesize"]})

    formats = slim_videos(av + merged) + ([best_audio] if best_audio else [])
    for f in formats:
        for k in ("q", "fid", "abr"):
            f.pop(k, None)
    if not formats and info.get("url"):
        formats = [{"label": "Video", "url": info["url"], "ext": info.get("ext", "mp4"), "hdr": hdrs.get(info["url"]) or {},
                    "kind": "av", "height": info.get("height"), "filesize": None}]
    raw = [[f.get("format_id"), f.get("protocol"), f.get("ext"), f.get("vcodec"), f.get("acodec"), f.get("height")]
           for f in (info.get("formats") or [])][:40]
    return {"_raw": raw, "title": info.get("title"), "thumbnail": info.get("thumbnail"),
            "channel": info.get("uploader") or info.get("channel") or info.get("creator") or "",
            "duration": info.get("duration"), "formats": formats, "subs": pick_subs(info, hdrs)}


def pick_subs(info, hdrs=None):
    """Phụ đề có sẵn trên nền tảng: phụ đề do người đăng tải + phụ đề tự động (gốc, tiếng Việt, tiếng Anh)."""
    def best(tracks):
        for want in ("vtt", "srt", "ttml", "srv3"):
            for t in tracks:
                if t.get("ext") == want and t.get("url"):
                    return t
        return next((t for t in tracks if t.get("url")), None)

    out, seen = [], set()
    for lang, tracks in (info.get("subtitles") or {}).items():
        if lang == "live_chat" or len(out) >= 4:
            continue
        t = best(tracks or [])
        if t:
            out.append({"lang": lang, "name": t.get("name") or lang, "auto": False, "url": t["url"], "ext": t.get("ext")})
            seen.add(lang)
    auto = info.get("automatic_captions") or {}
    orig = next((k for k in auto if k.endswith("-orig")), None) or info.get("language")
    for lang, label in ((orig, "gốc"), ("vi", "tiếng Việt"), ("en", "tiếng Anh")):
        if not lang or lang not in auto or lang in seen or lang.replace("-orig", "") in seen:
            continue
        t = best(auto[lang])
        if t:
            out.append({"lang": lang.replace("-orig", ""), "name": f"Tự động – {label}", "auto": True,
                        "url": t["url"], "ext": t.get("ext")})
            seen.add(lang)
    for x in out:
        x["hdr"] = (hdrs or {}).get(x["url"]) or {}
    return out[:6]


# ---------------- ĐO DUNG LƯỢNG ----------------
def probe_size(url, platform, extra=None):
    hdr = http_headers(platform, extra)
    try:
        r = requests.head(url, headers=hdr, timeout=6, allow_redirects=True)
        n = int(r.headers.get("Content-Length") or 0)
        if r.ok and n > 1024:
            return n
    except Exception:
        pass
    try:
        r = requests.get(url, headers={**hdr, "Range": "bytes=0-0"}, timeout=6, stream=True, allow_redirects=True)
        cr = r.headers.get("Content-Range", "")
        r.close()
        m = re.search(r"/(\d+)$", cr)
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return None


def fill_sizes(formats, platform):
    jobs = []  # (format, khoá dung lượng, url)
    for f in formats:
        if f.get("filesize"):
            continue
        if f["kind"] == "mp3":
            continue
        if f["kind"] == "merge":
            if not f.get("v_size"):
                jobs.append((f, "v_size", f["video_url"]))
            if not f.get("a_size"):
                jobs.append((f, "a_size", f["audio_url"]))
        else:
            jobs.append((f, "filesize", f["url"]))
    if jobs:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for (f, key, _), n in zip(jobs, ex.map(lambda j: probe_size(j[2], platform, j[0].get("hdr")), jobs)):
                f[key] = n
    for f in formats:
        if f["kind"] == "merge" and not f.get("filesize") and f.get("v_size") and f.get("a_size"):
            f["filesize"] = f["v_size"] + f["a_size"]
        f["filesize"] = int(f["filesize"]) if f.get("filesize") else None


# ---------------- XỬ LÝ CHÍNH ----------------
def add_mp3(data):
    """Thêm lựa chọn MP3 128k (máy chủ chuyển từ âm thanh gốc)."""
    fm = data["formats"]
    s = next((f for f in fm if f["kind"] == "audio" and f.get("url") and f["ext"] != "mp3"), None) \
        or next((f for f in reversed(fm) if f["kind"] == "av" and f.get("url")), None)
    if s:
        src, hdr = s["url"], s.get("hdr") or {}
    else:
        m = next((f for f in fm if f["kind"] == "merge"), None)
        if not m:
            return
        src, hdr = m["audio_url"], m.get("hdr") or {}
    dur = data.get("duration") or 0
    fm.append({"kind": "mp3", "label": "MP3 128k", "ext": "mp3", "url": "", "src_url": src, "hdr": hdr, "height": None,
               "filesize": int(dur * 16000) if dur else None, "estimated": True})


def extract_link(text: str):
    text = (text or "").strip()
    m = re.search(r"https?://\S+", text)
    return m.group(0) if m else None


def facebook_info(url):
    """yt-dlp trước; không ra bản video có tiếng thì dùng bộ đọc dự phòng."""
    err, data = None, None
    try:
        data = ytdlp_info(url)
    except Exception as e:  # noqa
        err = e
    if data and any(f["kind"] in ("av", "merge") for f in data["formats"]):
        return data
    try:
        title, fm = fb_fallback_formats(url)
    except Exception:
        title, fm = "", []
    if any(f["kind"] in ("av", "merge") for f in fm):
        base = data or {"title": title, "thumbnail": None, "channel": "", "duration": None, "subs": []}
        base["formats"] = fm
        base["title"] = base.get("title") or title or "Video Facebook"
        base["via"] = "fallback"
        return base
    if data:
        return data
    raise err or ValueError("Không lấy được video Facebook.")


def get_info(raw: str, with_size=True):
    """Trả (mã http, dữ liệu)."""
    url = extract_link(raw)
    if not url:
        return 400, {"ok": False, "error": "Vui lòng dán link video hợp lệ."}
    platform = detect_platform(url)
    if platform == "other":
        return 400, {"ok": False, "error": "Hiện hỗ trợ Facebook, YouTube, TikTok, Douyin, Instagram, Bilibili, X (Twitter), Vimeo."}
    try:
        if platform == "douyin":
            data = douyin_info(url)
        elif platform == "facebook":
            data = facebook_info(url)
        else:
            data = ytdlp_info(url)
        if not data["formats"]:
            return 422, {"ok": False, "error": "Không tìm thấy định dạng tải được."}
        add_mp3(data)
        if with_size:
            fill_sizes(data["formats"], platform)
        for f in data["formats"]:
            f["tg_ok"] = bool(f.get("filesize")) and f["filesize"] <= TG_LIMIT
            f["dl"] = make_dl(f, data.get("title") or "video", platform, url, data.get("channel", ""))
        data.setdefault("subs", [])
        for sb in data["subs"]:
            sb["dl"] = make_sub_dl(sb, data.get("title") or "video", platform, url)
        return 200, {"ok": True, "platform": platform, "link": url, "tg_limit": TG_LIMIT, **data}
    except Exception as e:  # noqa
        return 422, {"ok": False, "platform": platform, "error": friendly_error(e)}


def friendly_error(e: Exception) -> str:
    low = str(e).lower()
    if "sign in to confirm" in low or "not a bot" in low:
        return "YouTube đang chặn máy chủ tạm thời. Vui lòng thử lại sau ít phút."
    if "instagram" in low and ("login" in low or "rate" in low):
        return "Instagram yêu cầu đăng nhập với video này. Hiện chỉ tải được bài công khai không cần đăng nhập."
    if "private" in low or "login" in low or "log in" in low or "cookies" in low:
        return "Video riêng tư hoặc cần đăng nhập. Chỉ tải được video công khai."
    if "unsupported url" in low:
        return "Link không hợp lệ hoặc chưa hỗ trợ."
    if "timed out" in low or "timeout" in low:
        return "Nền tảng phản hồi chậm, vui lòng thử lại."
    if isinstance(e, ValueError):
        return str(e)
    return "Không lấy được video. Kiểm tra link có công khai không rồi thử lại."


# ---------------- MÃ KẾT NỐI TELEGRAM ----------------
def make_token(chat_id: int) -> str:
    cid = str(chat_id)
    sig = hmac.new(LINK_SECRET.encode(), cid.encode(), hashlib.sha256).hexdigest()[:20]
    return base64.urlsafe_b64encode(cid.encode()).decode().rstrip("=") + "." + sig


def read_token(token: str):
    try:
        b, sig = token.split(".", 1)
        cid = base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode()
        good = hmac.new(LINK_SECRET.encode(), cid.encode(), hashlib.sha256).hexdigest()[:20]
        return int(cid) if hmac.compare_digest(good, sig) else None
    except Exception:
        return None


# ---------------- LINK TẢI BẢN GHÉP (ký HMAC, hết hạn sau 2 giờ) ----------------
def _b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def file_name(title, ext):
    """Tên file tải về: plt-save_<tên video>.<đuôi> – để người dùng nhớ tới trang."""
    return f"plt-save_{safe_name(title)}.{ext}"


def make_dl(fmt, title, platform, link="", channel=""):
    """Link tải qua máy chủ: bản ghép (hình + tiếng) hoặc tải thẳng 1 file, đều đặt tên plt-save_..."""
    if fmt["kind"] == "merge":
        payload = {"v": fmt["video_url"], "a": fmt["audio_url"]}
    elif fmt["kind"] == "mp3":
        payload = {"v": fmt["src_url"], "m": "mp3"}
    else:
        payload = {"v": fmt["url"]}
    if fmt.get("hdr"):
        payload["h"] = fmt["hdr"]
    if fmt.get("tc"):
        payload["tc"] = 1
    if fmt.get("filesize"):
        payload["sz"] = int(fmt["filesize"])
    payload.update({"p": platform, "n": file_name(title, fmt["ext"]), "x": int(time.time()) + 7200,
                    "t": (title or "")[:150], "o": (channel or "")[:80], "q": fmt.get("label", ""), "l": link})
    d = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(LINK_SECRET.encode(), d.encode(), hashlib.sha256).hexdigest()[:32]
    return f"/api/dl?d={d}&s={sig}"


def make_sub_dl(sub, title, platform, link=""):
    payload = {"v": sub["url"], "m": "srt", "p": platform, "h": sub.get("hdr") or {},
               "n": f"plt-save_{safe_name(title)}_{safe_name(sub['lang'])}.srt", "x": int(time.time()) + 7200,
               "t": (title or "")[:150], "q": "Phụ đề " + sub.get("name", sub["lang"]), "l": link}
    d = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(LINK_SECRET.encode(), d.encode(), hashlib.sha256).hexdigest()[:32]
    return f"/api/dl?d={d}&s={sig}"


def read_dl(d, sig):
    if not d or not sig:
        return None
    good = hmac.new(LINK_SECRET.encode(), d.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(good, sig):
        return None
    try:
        p = json.loads(_b64d(d))
    except Exception:
        return None
    if p.get("x", 0) < time.time():
        return None
    if not str(p.get("v", "")).startswith(("http://", "https://")):
        return None
    return p


FRAG = ["-movflags", "frag_keyframe+empty_moov+default_base_moof"]


def mp3_cmd(src, platform, out="pipe:1", hdr=None, clip=None):
    """Chuyển âm thanh sang MP3 128k (dùng bộ mã hoá MP3 có sẵn trong ffmpeg)."""
    return [ffmpeg_exe(), "-loglevel", "error", "-y"] + ff_input(src, platform, hdr, clip) + \
        ["-vn", "-ac", "2", "-b:a", "128k", "-f", "mp3", out]


# Chuyển nhanh nhất có thể: ultrafast, cạnh ngắn tối đa 720 (giữ tỉ lệ), dùng hết CPU
H264 = ["-vf", "scale='if(gt(iw,ih),-2,min(720,iw))':'if(gt(iw,ih),min(720,ih),-2)'",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", "-pix_fmt", "yuv420p", "-threads", "0"]


def vcodec_args(tc):
    """tc=True: chuyển hình sang H.264 (mở được trên mọi điện thoại); không thì giữ nguyên, rất nhanh."""
    return H264 + ["-c:a", "copy"] if tc else ["-c", "copy"]


def stream_merge_cmd(video_url, audio_url, platform, hdr=None, clip=None, out="pipe:1", tc=False):
    """Ghép hình + tiếng từ link. out=file -> MP4 chuẩn (faststart) mở được trên điện thoại; pipe:1 -> MP4 phân mảnh."""
    tail = FRAG if out == "pipe:1" else ["-movflags", "+faststart"]
    return [ffmpeg_exe(), "-loglevel", "error", "-y"] + ff_input(video_url, platform, hdr, clip) + \
        ff_input(audio_url, platform, hdr, clip) + ["-map", "0:v:0", "-map", "1:a:0"] + vcodec_args(tc) + \
        tail + ["-f", "mp4", out]


def single_cmd(url, platform, ext, hdr=None, clip=None, out="pipe:1", tc=False):
    """Tải 1 file (có thể cắt đoạn), không mã hoá lại."""
    if ext == "mp3":
        fmt = ["-f", "mp3"]
    elif ext == "webm":
        fmt = ["-f", "webm"]
    else:
        fmt = (FRAG if out == "pipe:1" else ["-movflags", "+faststart"]) + ["-f", "mp4"]
    return [ffmpeg_exe(), "-loglevel", "error", "-y"] + ff_input(url, platform, hdr, clip) + \
        ["-map", "0"] + vcodec_args(tc and ext == "mp4") + fmt + [out]


def srt_cmd(url, platform, hdr=None):
    """Chuyển phụ đề (VTT/TTML…) sang SRT."""
    return [ffmpeg_exe(), "-loglevel", "error"] + ff_input(url, platform, hdr) + ["-f", "srt", "pipe:1"]


def parse_clip(start, end, duration=None):
    """Đọc khoảng cắt (giây). Trả (bắt đầu, độ dài) hoặc None nếu không cắt / không hợp lệ."""
    try:
        a, b = float(start or 0), float(end or 0)
    except (TypeError, ValueError):
        return None
    if a < 0 or b <= a or b - a > 3600:
        return None
    if duration and a >= duration:
        return None
    if a == 0 and duration and b >= duration:
        return None  # cắt cả video = không cắt
    return (round(a, 2), round(b - a, 2))


def clip_tag(clip):
    if not clip:
        return ""
    f = lambda x: f"{int(x // 60)}m{int(x % 60):02d}s"
    return f"_cat-{f(clip[0])}-{f(clip[0] + clip[1])}"


# ---------------- NHẬT KÝ (Google Sheet qua Apps Script) ----------------
LOG_WEBHOOK_URL = os.environ.get("LOG_WEBHOOK_URL", "")
LOG_SECRET = os.environ.get("LOG_SECRET", "")


def client_info(headers):
    """Thiết bị + vị trí gần đúng (Vercel cung cấp). KHÔNG lưu IP."""
    ua = (headers.get("User-Agent") or "").lower()
    if "telegrambot" in ua or not ua:
        device = ""
    elif "iphone" in ua or "ipad" in ua:
        device = "iPhone/iPad"
    elif "android" in ua:
        device = "Android"
    else:
        device = "Máy tính"
    region = urllib.parse.unquote(headers.get("X-Vercel-IP-City") or "")
    return {"device": device, "country": headers.get("X-Vercel-IP-Country") or "",
            "region": region or (headers.get("X-Vercel-IP-Country-Region") or "")}


def log_event(headers=None, **row):
    """Gửi 1 dòng nhật ký; lỗi hay chậm cũng không ảnh hưởng người dùng.
    Trả kết quả để trang kiểm tra (/api/health) dùng; lỗi được in ra Runtime Logs của Vercel."""
    if not LOG_WEBHOOK_URL:
        return {"sent": False, "reason": "chưa có LOG_WEBHOOK_URL"}
    try:
        if headers is not None:
            for k, v in client_info(headers).items():
                row.setdefault(k, v)
        row["ts"] = int(time.time() * 1000)
        r = requests.post(LOG_WEBHOOK_URL, json={"secret": LOG_SECRET, "rows": [row]}, timeout=8)
        body = r.text[:400]
        ok = r.status_code == 200 and '"ok":true' in body.replace(" ", "")
        if not ok:
            print("PLT_LOG_FAIL", r.status_code, body[:200].replace("\n", " "), flush=True)
        return {"sent": ok, "status": r.status_code, "body": body}
    except Exception as e:  # noqa
        print("PLT_LOG_FAIL", repr(e)[:200], flush=True)
        return {"sent": False, "reason": repr(e)[:200]}


# ---------------- TELEGRAM ----------------
def tg(method, **kw):
    if not TG_TOKEN:
        raise RuntimeError("Chưa cấu hình TG_BOT_TOKEN trên Vercel.")
    r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/{method}", timeout=55, **kw)
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(j.get("description", "Telegram báo lỗi"))
    return j["result"]


def download_tmp(url, platform, ext, hdr=None):
    """Tải file về /tmp, dừng nếu quá 50MB. Trả đường dẫn."""
    fd, path = tempfile.mkstemp(suffix="." + ext, dir="/tmp")
    total = 0
    with requests.get(url, headers=http_headers(platform, hdr), stream=True, timeout=20) as r, \
            os.fdopen(fd, "wb") as f:
        r.raise_for_status()
        for chunk in r.iter_content(1024 * 256):
            total += len(chunk)
            if total > TG_LIMIT:
                f.close()
                os.remove(path)
                raise ValueError("Video lớn hơn 50MB, bot Telegram không gửi được. Vui lòng chọn chất lượng thấp hơn hoặc tải về máy.")
            f.write(chunk)
    return path


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", s or "video")
    return re.sub(r"\s+", " ", s).strip()[:60] or "video"


def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def merge_av(video_path, audio_path):
    """Ghép hình + tiếng, không mã hoá lại (rất nhanh)."""
    out = video_path.rsplit(".", 1)[0] + "_merged.mp4"
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-i", video_path, "-i", audio_path,
           "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, timeout=40)
    if r.returncode != 0 or not os.path.exists(out):
        raise ValueError("Ghép hình và tiếng thất bại, vui lòng chọn chất lượng khác.")
    if os.path.getsize(out) > TG_LIMIT:
        os.remove(out)
        raise ValueError("Video sau khi ghép lớn hơn 50MB, vui lòng chọn chất lượng thấp hơn.")
    return out


def run_to_file(cmd, path, err):
    r = subprocess.run(cmd, capture_output=True, timeout=250)
    if r.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) < 1000:
        raise ValueError(err)
    if os.path.getsize(path) > TG_LIMIT:
        raise ValueError("File lớn hơn 50MB, bot Telegram không gửi được. Vui lòng chọn chất lượng thấp hơn hoặc cắt ngắn lại.")
    return path


def build_file(fmt, platform, clip, paths):
    """Tạo file để gửi Telegram (có thể cắt đoạn). Ghi các file tạm vào paths để dọn sau."""
    hdr = fmt.get("hdr") or {}
    fd, out = tempfile.mkstemp(suffix="." + fmt["ext"], dir="/tmp")
    os.close(fd)
    paths.append(out)
    if fmt["kind"] == "mp3":
        return run_to_file(mp3_cmd(fmt["src_url"], platform, out, hdr, clip), out, "Chuyển MP3 thất bại, vui lòng thử lại.")
    if fmt["kind"] == "merge":
        return run_to_file(stream_merge_cmd(fmt["video_url"], fmt["audio_url"], platform, hdr, clip, out,
                                            tc=bool(fmt.get("tc"))), out,
                           "Ghép/cắt video thất bại, vui lòng thử lại.")
    if clip:
        return run_to_file(single_cmd(fmt["url"], platform, fmt["ext"], hdr, clip, out), out,
                           "Cắt đoạn thất bại, vui lòng thử lại.")
    path = download_tmp(fmt["url"], platform, fmt["ext"], hdr); paths.append(path)
    return path


def send_to_chat(chat_id, info, fmt, platform, clip=None):
    title = info.get("title") or "Video"
    paths = []
    try:
        path = build_file(fmt, platform, clip, paths)
        label = fmt["label"] + (f" · cắt {clip[0]:g}s–{clip[0] + clip[1]:g}s" if clip else "")
        caption = f"🎬 {title[:300]}\n🎞 {label}\n\n{PROMO}"
        name = file_name(title, fmt["ext"])
        fname = name.rsplit(".", 1)[0] + clip_tag(clip) + "." + fmt["ext"]
        with open(path, "rb") as fh:
            if fmt["kind"] in ("audio", "mp3"):
                tg("sendAudio", data={"chat_id": chat_id, "caption": caption, "title": title[:60]},
                   files={"audio": (fname, fh)})
            elif fmt["ext"] == "mp4":
                tg("sendVideo", data={"chat_id": chat_id, "caption": caption, "supports_streaming": "true"},
                   files={"video": (fname, fh)})
            else:
                tg("sendDocument", data={"chat_id": chat_id, "caption": caption},
                   files={"document": (fname, fh)})
    finally:
        for p in paths:
            try:
                os.remove(p)
            except OSError:
                pass


def pick_format(formats, label=None):
    """Chọn theo nhãn người dùng chọn, hoặc bản CÓ TIẾNG tốt nhất ≤50MB (sẵn tiếng trước, rồi bản ghép)."""
    if label:
        for f in formats:
            if f["label"] == label:
                return f
    for kind in ("av", "merge"):
        c = [f for f in formats if f["kind"] == kind and f.get("filesize") and f["filesize"] <= TG_LIMIT]
        if c:
            return c[0]
    c = [f for f in formats if f["kind"] == "av"]
    return c[-1] if c else None
