# PLT Tải Video – Web v1.9.0 (build 20261224-2130)

Tính năng: chọn chất lượng có hiện dung lượng → chọn nơi lưu: **Tải về máy** hoặc **Gửi qua Telegram** (bot, ≤50MB).
Góc **Extension** chỉ hiện trên máy tính, file nằm ở `download/plt-taivideo-ext.zip`.

## 1. Tạo bot Telegram (5 phút, miễn phí)
1. Mở Telegram, tìm **@BotFather** → gõ `/newbot`.
2. Đặt tên: `PLT Tải Video`, username ví dụ: `PLT_TaiVideo_bot` (phải kết thúc bằng `bot`).
3. BotFather gửi **token** dạng `123456:ABC...` → lưu lại, **không chia sẻ cho ai**.
4. (Tuỳ chọn) `/setuserpic` để gắn logo PLT, `/setdescription` để ghi giới thiệu.

## 2. Sửa thông tin công ty
Mở `index.html`, tìm khối `CONFIG`: hotline, Zalo, địa chỉ, email.

## 3. Đưa lên GitHub + Vercel
1. Tạo repo `plt-taivideo` trên GitHub → upload toàn bộ file (giữ nguyên thư mục `api`, `lib`, `download`).
2. Vercel → **Add New → Project** → chọn repo → Framework: **Other**.
3. Trước khi bấm Deploy, mở **Environment Variables**, thêm:

| Tên | Giá trị |
|---|---|
| `TG_BOT_TOKEN` | token từ BotFather |
| `TG_BOT_USERNAME` | username bot, không có @ (vd `PLT_TaiVideo_bot`) |
| `LINK_SECRET` | chuỗi ngẫu nhiên dài, tự gõ ~30 ký tự |
| `TG_WEBHOOK_SECRET` | chuỗi ngẫu nhiên khác, chỉ dùng chữ, số, gạch dưới |
| `SITE_URL` | `https://save.phatloctech.vn` |
| `SHOP_URL` | `https://phatloctech.vn` |

4. Bấm **Deploy**.

> Lưu ý: đổi `LINK_SECRET` sau này thì mọi người phải kết nối Telegram lại.

## 4. Nối bot với web (làm 1 lần)
Mở trình duyệt, dán link sau (thay chỗ <...>), nhấn Enter:

```
https://api.telegram.org/bot<TG_BOT_TOKEN>/setWebhook?url=https://save.phatloctech.vn/api/tgbot&secret_token=<TG_WEBHOOK_SECRET>&allowed_updates=["message"]
```
Thấy `"ok":true` là xong. Mở bot, gõ `/start` để thử.

## 5. Gắn tên miền `save.phatloctech.vn`
Vercel → Settings → Domains → thêm `save.phatloctech.vn`. Vào trang quản lý DNS ở **Nhân Hòa** thêm bản ghi **CNAME**: tên `save`, giá trị đúng như Vercel hiện (thường là `cname.vercel-dns.com`).

## Cách người dùng gửi Telegram
1. Chọn chất lượng → bấm **Gửi qua Telegram**.
2. Lần đầu: mở bot → Start → bot gửi **mã kết nối** → copy, dán vào web → web tự gửi video.
3. Lần sau: bấm là gửi luôn.
4. Hoặc dán thẳng link video vào chat với bot.

## Bảo trì
- Lỗi lấy video hàng loạt: Vercel → Deployments → **Redeploy** để cập nhật yt-dlp mới nhất.
- Cập nhật extension: thay file `download/plt-taivideo-ext.zip`.

## Cấu trúc
- `index.html` – giao diện
- `api/info.py` – lấy danh sách chất lượng + đo dung lượng
- `api/tg.py` – web yêu cầu gửi video vào Telegram
- `api/tgbot.py` – webhook của bot (Start, nhận link)
- `lib/core.py` – lõi xử lý chung
- `download/` – extension cho máy tính

## Tải nhanh bằng nút Chia sẻ (v1.4.0)
- **Android**: mở web bằng Chrome → bấm **Cài ứng dụng PLT Save** (hoặc ⋮ → Thêm vào màn hình chính). Sau đó trên Facebook bấm **Chia sẻ → PLT Save**, web tự mở và lấy video.
- **iPhone**: tạo Phím tắt (hướng dẫn ngay trên web, mục "Tải nhanh bằng nút Chia sẻ"), mở link `https://save.phatloctech.vn/?url=<link đã mã hoá>`.
- Web tự đọc tham số `url`, `text`, `title` trên đường dẫn, lấy link video và bấm tải tự động.
- File liên quan: `manifest.webmanifest`, `sw.js`.

## Nhật ký & phân tích xu hướng (v1.5.0)
- Google Sheet **"PLT Save – Nhật ký & Xu hướng"** trên Drive của đại ca: tab *Tổng quan* (chỉ số, top kênh, top video, theo ngày, theo giờ, theo tỉnh), tab *Nhật ký*, tab *Hướng dẫn*.
- Web ghi 1 dòng cho mỗi lượt: Lấy link, Tải về, Gửi Telegram, Bot Telegram. Không lưu IP.
- Nối Sheet với web: dán `tools/apps-script-nhat-ky.gs` vào Apps Script của Sheet → Triển khai thành Ứng dụng web (Thực thi: Tôi, Quyền truy cập: Bất kỳ ai).
- Thêm 2 biến trên Vercel rồi Redeploy:

| Tên | Giá trị |
|---|---|
| `LOG_WEBHOOK_URL` | URL ứng dụng web Apps Script (`https://script.google.com/macros/s/.../exec`) |
| `LOG_SECRET` | trùng với `SECRET` trong file Apps Script |

- Không có `LOG_WEBHOOK_URL` thì web chạy bình thường, chỉ không ghi nhật ký.

## Lồng tiếng Việt – chỉ để xem cá nhân (v1.6.0)
- Trên thẻ kết quả có công tắc **🎙 Lồng tiếng Việt**. Bật: máy chủ tách âm thanh 5 phút đầu, Gemini nghe + dịch kèm mốc thời gian; trình duyệt đọc to bằng giọng tiếng Việt có sẵn trong máy (Web Speech API), hiện phụ đề song ngữ, hạ tiếng gốc.
- Không tạo file âm thanh, không có nút tải/gửi bản lồng tiếng.
- Giới hạn: 5 lượt/ngày/trình duyệt (bật lại video đã dịch không tốn lượt), video tối đa 30 phút (dịch 5 phút đầu).
- Biến môi trường trên Vercel:

| Tên | Giá trị |
|---|---|
| `GEMINI_API_KEY` | API key lấy miễn phí tại Google AI Studio (aistudio.google.com → Get API key) |
| `GEMINI_MODEL` | (tuỳ chọn) tên model, mặc định `gemini-flash-latest` |

- Không có `GEMINI_API_KEY` thì nút vẫn hiện nhưng báo "chưa được bật trên máy chủ".
- Nhật ký ghi thêm sự kiện **Lồng tiếng** vào Google Sheet.

## Tải MP3 + nút tải nổi (web v1.7.0, extension v1.2.0)
- Danh sách chất lượng có thêm **MP3 128k**: máy chủ chuyển âm thanh gốc sang MP3 rồi truyền thẳng về máy (cũng gửi được qua Telegram).
- Web nhận tham số `pick=best|720|mp3` (từ nút tải nổi của extension): tự chọn chất lượng và tự bấm Tải về.
- Extension v1.2.0: nút **⬇ PLT Save** ở góc video trên Facebook, YouTube, TikTok, Douyin; bật/tắt trong popup.

## v1.8.0 – thêm nền tảng, cắt đoạn, phụ đề, nâng cấp lồng tiếng
- **Nền tảng mới**: TikTok (không logo), Instagram (bài công khai), Bilibili, X (Twitter), Vimeo.
- **Giả lập trình duyệt** (thư viện `curl_cffi` trong requirements.txt): yt-dlp bắt tay mã hoá giống Chrome thật, ít bị chặn hơn (không áp dụng cho YouTube).
- Mỗi định dạng mang theo header/cookie mà nền tảng yêu cầu (Referer, Cookie…) – chỉ dùng trên máy chủ, **không gửi ra trình duyệt**.
- **✂️ Cắt đoạn**: chọn Từ/Đến (phút:giây) khi tải về hoặc gửi Telegram; cắt không mã hoá lại nên lệch tối đa vài giây theo khung hình gần nhất; tên file thêm `_cat-0m30s-1m15s`.
- **📝 Phụ đề (.srt)**: phụ đề có sẵn trên nền tảng (của người đăng + tự động gốc/Việt/Anh).
- **Lồng tiếng**: cửa sổ nổi kèm phụ đề (Chrome/Edge máy tính), 3 kiểu phụ đề + cỡ chữ + kéo vị trí, tải phụ đề tiếng Việt `.srt`, ô nhập API key Gemini riêng (bỏ giới hạn 5 lượt/ngày; key chỉ gửi kèm lượt dịch, máy chủ không lưu).

## Kiểm tra cấu hình & nhật ký: /api/health
- `https://save.phatloctech.vn/api/health` – báo biến nào trên Vercel đã có/chưa có (không hiện giá trị bí mật).
- `https://save.phatloctech.vn/api/health?ping=<LOG_SECRET>` – gửi thử 1 dòng "Kiểm tra" vào Sheet và nói rõ lỗi: chưa có biến, chưa Redeploy, sai mã bí mật, Apps Script chưa mở "Bất kỳ ai", sai URL, thiếu doPost…
- Lỗi ghi nhật ký cũng được in vào Vercel → Logs với chữ `PLT_LOG_FAIL`.

## v1.9.0 – file tải về mở được trên mọi điện thoại
- Lỗi cũ: Facebook hay trả bản nén **AV1** (nhiều điện thoại không giải mã được) và web ghép theo kiểu MP4 **phân mảnh** (app Ảnh iPhone / một số máy Android từ chối).
- Nay: cùng độ phân giải luôn ưu tiên **H.264**; nếu chỉ có AV1/VP9 thì máy chủ **chuyển sang H.264** (nhãn 🔄, video ≤ 10 phút).
- Bản ghép / cắt đoạn được tạo thành **MP4 chuẩn (faststart)** trong /tmp rồi mới gửi, có Content-Length (thấy thanh tiến độ). File > 450MB mới truyền thẳng kiểu cũ.
- Telegram dùng cùng cách làm.
