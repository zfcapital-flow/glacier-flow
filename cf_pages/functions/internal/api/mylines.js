// 個人畫線（2026-11-06 使用者：畫的線跟著帳號存在雲端，換電腦、清瀏覽器都還在；匯出／匯入拿掉）。
//
//   GET  /internal/api/mylines                    → {lines: {代號: [線…]}, at}
//   POST /internal/api/mylines {sid, lines}       → 存這一檔（lines 空陣列＝刪掉這一檔的線），回 {ok, at}
//   POST /internal/api/mylines {all: {代號: [線…]}} → 一次存很多檔（第一次把瀏覽器裡原本的線搬上來用），回 {ok, at, n}
//
// 能走到這裡的都已通過 _middleware.js 的 Access 驗證，ctx.data.email 是驗過簽章的 Email，每個人只讀寫得到自己的線。
// 資料在 D1「glacier-lines」（綁定名 DB）：mylines 現在的線、mylines_hist 每次存都留一筆（畫錯、誤刪救得回來）。
// 共用線（lines.js，指定人員畫的那份）不動；本機版 realtime.py /mylines 寫的是同一張表（記在使用者本人的 Email 下）。
const MAX = 100000;      // 一檔的線最多這麼多字（一條線約 150 字）

const J = (o, status = 200) => new Response(JSON.stringify(o), {
  status, headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'},
});
const okSid = s => typeof s === 'string' && /^[0-9A-Za-z]{2,8}$/.test(s);

function taipei() {
  return new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 16).replace('T', ' ');
}

async function ensure(db) {
  await db.batch([
    db.prepare('CREATE TABLE IF NOT EXISTS mylines(email TEXT, sid TEXT, data TEXT, at TEXT, PRIMARY KEY(email, sid))'),
    db.prepare('CREATE TABLE IF NOT EXISTS mylines_hist(n INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT, sid TEXT, data TEXT, at TEXT)'),
  ]);
}

export async function onRequestGet(ctx) {
  const email = ctx.data.email;
  if (!email) return J({err: '沒有登入'}, 403);
  await ensure(ctx.env.DB);
  const r = await ctx.env.DB.prepare('SELECT sid,data,at FROM mylines WHERE email=?').bind(email).all();
  const lines = {};
  let at = null;
  (r.results || []).forEach(x => {
    try { lines[x.sid] = JSON.parse(x.data); } catch (e) {}
    if (!at || x.at > at) at = x.at;
  });
  return J({lines, at});
}

export async function onRequestPost(ctx) {
  const db = ctx.env.DB, email = ctx.data.email, url = new URL(ctx.request.url);
  if (!email) return J({err: '沒有登入'}, 403);
  const origin = ctx.request.headers.get('Origin');
  if (origin && new URL(origin).host !== url.host) return J({err: '來源不符'}, 403);
  let body;
  try { body = await ctx.request.json(); } catch (e) { return J({err: '格式不對'}, 400); }
  const todo = body && body.all && typeof body.all === 'object' ? body.all : (body && okSid(body.sid) ? {[body.sid]: body.lines} : null);
  if (!todo) return J({err: '格式不對'}, 400);
  const sids = Object.keys(todo);
  if (!sids.length || sids.length > 3000) return J({err: '格式不對'}, 400);
  for (const s of sids) {
    if (!okSid(s) || !Array.isArray(todo[s])) return J({err: '格式不對'}, 400);
    if (JSON.stringify(todo[s]).length > MAX) return J({err: s + ' 的線太多'}, 400);
  }
  await ensure(db);
  const at = taipei(), st = [];
  sids.forEach(s => {
    const d = JSON.stringify(todo[s]);
    st.push(todo[s].length
      ? db.prepare('INSERT INTO mylines(email,sid,data,at) VALUES(?,?,?,?) ON CONFLICT(email,sid) DO UPDATE SET data=excluded.data,at=excluded.at').bind(email, s, d, at)
      : db.prepare('DELETE FROM mylines WHERE email=? AND sid=?').bind(email, s));
    st.push(db.prepare('INSERT INTO mylines_hist(email,sid,data,at) VALUES(?,?,?,?)').bind(email, s, d, at));
  });
  for (let i = 0; i < st.length; i += 90) await db.batch(st.slice(i, i + 90));   // D1 一次 batch 不要太大
  return J({ok: true, at, n: sids.length});
}
