"""
Lồng tiếng Việt (chỉ để XEM CÁ NHÂN trên web) – PLT Save v1.6.0
Máy chủ chỉ làm phần "nghe + dịch": tách âm thanh, gửi Gemini, nhận lời thoại tiếng Việt kèm mốc thời gian.
Giọng đọc chạy trên trình duyệt người dùng (Web Speech API), không tạo file âm thanh, không cho tải bản lồng tiếng.
"""
import base64
import json
import os
import subprocess

import requests

from lib import core

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
MAX_SECONDS = 300          # lồng tiếng tối đa 5 phút đầu
MAX_VIDEO_SECONDS = 1800   # video dài hơn 30 phút thì từ chối

PROMPT = (
    "Bạn là biên dịch viên lồng tiếng. Hãy nghe phần lời nói trong đoạn âm thanh/video này "
    f"(chỉ {MAX_SECONDS // 60} phút đầu).\n"
    "Yêu cầu:\n"
    "1. Chép lời người nói, chia thành từng câu ngắn, mỗi câu tối đa khoảng 10 giây.\n"
    "2. Dịch từng câu sang tiếng Việt tự nhiên, ngắn gọn, đủ ngắn để đọc kịp trong khoảng thời gian của câu đó.\n"
    "3. start và end là số giây (số thập phân) tính từ đầu đoạn, càng chính xác càng tốt.\n"
    "4. Bỏ qua nhạc nền, tiếng động. Nếu lời nói đã là tiếng Việt thì giữ nguyên.\n"
    "5. language là mã ngôn ngữ gốc (vd: en, zh, ko, ja). Không có lời nói thì trả segments rỗng."
)

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "language": {"type": "STRING"},
        "segments": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "start": {"type": "NUMBER"},
                    "end": {"type": "NUMBER"},
                    "src": {"type": "STRING"},
                    "vi": {"type": "STRING"},
                },
                "required": ["start", "end", "vi"],
            },
        },
    },
    "required": ["segments"],
}


class DubError(Exception):
    pass


def extract_audio(url, platform, hdr=None):
    """Tách âm thanh (mono 16kHz, AAC 32kbps) 5 phút đầu – chỉ vài MB."""
    cmd = [core.ffmpeg_exe(), "-loglevel", "error"] + core.ff_input(url, platform, hdr) + [
           "-t", str(MAX_SECONDS), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "aac", "-b:a", "32k",
           "-f", "adts", "pipe:1"]
    r = subprocess.run(cmd, capture_output=True, timeout=100)
    if r.returncode != 0 or len(r.stdout) < 2000:
        raise DubError("Không tách được âm thanh của video, vui lòng thử lại.")
    return r.stdout


def call_gemini(parts, key=None):
    key = key or GEMINI_API_KEY
    if not key:
        raise DubError("Tính năng lồng tiếng chưa được bật trên máy chủ.")
    body = {"contents": [{"parts": parts + [{"text": PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": SCHEMA,
                                 "temperature": 0.2}}
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                      headers={"x-goog-api-key": key}, json=body, timeout=110)
    if r.status_code == 429:
        raise DubError("Hết lượt lồng tiếng miễn phí lúc này. Thử lại sau, hoặc nhập API key Gemini của bạn ở mục 🔑 bên dưới.")
    if r.status_code in (400, 401, 403) and key != GEMINI_API_KEY:
        raise DubError("API key Gemini của bạn không hợp lệ hoặc chưa bật Gemini API.")
    if r.status_code >= 400:
        raise DubError(f"Dịch vụ dịch đang lỗi ({r.status_code}), vui lòng thử lại sau.")
    try:
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except Exception:
        raise DubError("Không đọc được kết quả dịch, vui lòng thử lại.")


def clean(segments):
    out = []
    for s in segments or []:
        try:
            a, b = float(s.get("start", 0)), float(s.get("end", 0))
        except (TypeError, ValueError):
            continue
        vi = (s.get("vi") or "").strip()
        if not vi or a < 0 or a > MAX_SECONDS + 5:
            continue
        if b <= a:
            b = a + max(1.5, len(vi) / 14)
        out.append({"start": round(a, 2), "end": round(b, 2), "vi": vi[:400], "src": (s.get("src") or "")[:400]})
    out.sort(key=lambda x: x["start"])
    return out


def pick_audio_url(formats):
    """Trả (link, header) của nguồn âm thanh nhẹ nhất."""
    for kind in ("audio", "av"):
        c = [f for f in formats if f["kind"] == kind and f.get("url")]
        if c:
            f = c[-1] if kind == "av" else c[0]  # av: chọn bản nhẹ nhất
            return f["url"], f.get("hdr") or {}
    m = [f for f in formats if f["kind"] == "merge"]
    return (m[-1]["audio_url"], m[-1].get("hdr") or {}) if m else (None, None)


def dub(link, key=None):
    code, info = core.get_info(link, with_size=False)
    if not info.get("ok"):
        raise DubError(info.get("error") or "Không lấy được video.")
    dur = info.get("duration") or 0
    if dur and dur > MAX_VIDEO_SECONDS:
        raise DubError("Video quá dài (trên 30 phút), chưa hỗ trợ lồng tiếng.")
    result = None
    if info["platform"] == "youtube":
        try:  # Gemini đọc thẳng link YouTube, tránh việc YouTube chặn máy chủ
            result = call_gemini([{"fileData": {"fileUri": info["link"]},
                                   "videoMetadata": {"endOffset": f"{MAX_SECONDS}s"}}], key)
        except DubError:
            result = None
    if result is None:
        url, hdr = pick_audio_url(info["formats"])
        if not url:
            raise DubError("Không tìm thấy âm thanh của video.")
        audio = extract_audio(url, info["platform"], hdr)
        result = call_gemini([{"inlineData": {"mimeType": "audio/aac",
                                              "data": base64.b64encode(audio).decode()}}], key)
    segs = clean(result.get("segments"))
    return info, {"ok": True, "language": result.get("language") or "", "segments": segs,
                  "limited": bool(dur and dur > MAX_SECONDS), "max_seconds": MAX_SECONDS}
