/**
 * PLT Save – nhận nhật ký từ save.phatloctech.vn và ghi vào tab "Nhật ký".
 * Dán vào: Google Sheet "PLT Save – Nhật ký & Xu hướng" > Tiện ích mở rộng > Apps Script.
 * Triển khai: Triển khai > Tùy chọn triển khai mới > Ứng dụng web
 *   - Thực thi với tư cách: Tôi   - Người có quyền truy cập: Bất kỳ ai
 * Dán URL ứng dụng web vào biến LOG_WEBHOOK_URL trên Vercel.
 */
const SECRET = 'c4ee66806bfcfa28afe15074904b3184';           // trùng với biến LOG_SECRET trên Vercel
const SHEET_NAME = 'Nhật ký';
const COLS = ['ts', 'event', 'platform', 'link', 'title', 'channel', 'duration', 'quality',
              'size_mb', 'source', 'device', 'country', 'region', 'status', 'note'];

function doPost(e) {
  try {
    const d = JSON.parse(e.postData.contents);
    if (d.secret !== SECRET) return out_({ ok: false, error: 'sai mã bí mật' });
    const rows = (d.rows || []).slice(0, 50).map(r => COLS.map(k => {
      if (k === 'ts') return new Date(Number(r.ts) || Date.now());
      let v = r[k] === undefined || r[k] === null ? '' : r[k];
      if (typeof v === 'string') {
        v = v.slice(0, 500);
        if (/^[=+\-@]/.test(v)) v = "'" + v;   // chặn chèn công thức từ tiêu đề video
      }
      return v;
    }));
    if (!rows.length) return out_({ ok: true, rows: 0 });
    const lock = LockService.getScriptLock();
    lock.waitLock(10000);
    try {
      const sh = SpreadsheetApp.getActive().getSheetByName(SHEET_NAME);
      sh.getRange(sh.getLastRow() + 1, 1, rows.length, COLS.length).setValues(rows);
    } finally {
      lock.releaseLock();
    }
    return out_({ ok: true, rows: rows.length });
  } catch (err) {
    return out_({ ok: false, error: String(err) });
  }
}

function doGet() {
  return out_({ ok: true, app: 'PLT Save log' });
}

function out_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}
