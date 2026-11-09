// 法說會簡報站內預覽（2026-11-06 使用者：點了不要跳新視窗，像藏鋒 AI 報告一樣跳預覽框）。
//
//   GET /internal/api/slide?f=<代號><YYYYMMDD>M001.pdf  → 觀測站那份 PDF（從我們的網址給，才放得進預覽框）
//
// 觀測站的檔案設了 frame-ancestors（只准 *.twse.com.tw 嵌入），直接放進 iframe 會被瀏覽器擋，所以由這裡轉一手。
// 只轉 mopsov 法說會中文簡報的 PDF（檔名格式寫死），不能拿來抓別的網址；能走到這裡的都已通過 _middleware.js 的 Access 驗證。
// 轉不到（觀測站擋、檔案不在）回 502，預覽框右上角有「在觀測站開啟」當退路。本機版是 realtime.py /slide，同一套。
const OK = /^[0-9A-Z]{4,6}20\d{6}M001\.pdf$/;

export async function onRequestGet(ctx) {
  const f = new URL(ctx.request.url).searchParams.get('f') || '';
  if (!OK.test(f)) return new Response('檔名不對', {status: 400});
  let r;
  try {
    r = await fetch('https://mopsov.twse.com.tw/nas/STR/' + f, {
      headers: {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36'},
      cf: {cacheTtl: 86400, cacheEverything: true},
    });
  } catch (e) {
    return new Response('連不到觀測站', {status: 502});
  }
  const ct = r.headers.get('content-type') || '';
  if (!r.ok || ct.indexOf('pdf') < 0) return new Response('觀測站沒有給檔案（' + r.status + '）', {status: 502});
  return new Response(r.body, {headers: {
    'Content-Type': 'application/pdf',
    'Content-Disposition': 'inline; filename="' + f + '"',
    'Cache-Control': 'private, max-age=86400',
  }});
}
