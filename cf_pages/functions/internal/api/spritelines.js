// 講師小精靈台詞線上修改（2026-12-29 使用者：小精靈頁面直接看到、直接改自己的台詞，不必回同事大廳）。
//
//   GET  /internal/api/spritelines                → {edit: ['allen','r'], lines: {allen: […], r: […]} 或 null, at}
//   POST /internal/api/spritelines {who, lines}   → 存這一位講師的整份台詞（沒有權限回 403），回 {ok, at}
//
// 誰能改：GitHub 變數 SPRITE_EDIT（Email，逗號分開；上架前由 write_config.py 填進下面的 YOUR_SPRITE_EDIT）。
//   一個 Email 寫成 a@x.com ＝兩位講師都能改；a@x.com:allen ＝只能改 allen；a@x.com:r ＝只能改 r。
//   變數沒設時，退回 DIV_SHOW 名單裡明確列出的 Email（目前只有使用者本人，可改兩位）。要開放給 Allen、R：設 SPRITE_EDIT 再重建上架。
// 能走到這裡的都已通過 _middleware.js 的 Access 驗證，ctx.data.email 是驗過簽章的 Email。
// 資料在 D1「glacier-lines」（綁定名 DB）：sprite_lines 現在的台詞、sprite_lines_hist 每次存都留一筆（改錯救得回來）。
// 這份台詞只由名單內的人寫入，不是「大家共用編輯」的功能；沒有 D1 時 API 回 503，網頁改存瀏覽器。
const SPRITE_EDIT = 'YOUR_SPRITE_EDIT';
const DIV_SHOW = 'YOUR_DIV_SHOW';
const WHO = ['allen', 'r'];
const MAXN = 60, MAXLEN = 100;
// 內容限制（AGENTS.md 規則 12 與專案要求）：不得含個股代號、買賣暗示、選股站用語
const BAD = /\d{4,6}|買進|賣出|買入|賣掉|買賣|加碼|減碼|停損|停利|目標價|推薦|進場|出場|必漲|看漲|看跌|選股站|強勢|新高|三線開花|量大強漲|新馬|舊馬|入選/;

const J = (o, status = 200) => new Response(JSON.stringify(o), {
  status, headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'},
});
const list = s => (s.startsWith('YOUR_') ? [] : s.split(',').map(x => x.trim().toLowerCase()).filter(Boolean));

function editable(email) {
  if (!email) return [];
  let L = list(SPRITE_EDIT).map(x => x.split(':'));
  if (!L.length) L = list(DIV_SHOW).filter(x => x !== '*').map(x => [x]);
  const out = [];
  L.forEach(p => {
    if (p[0] !== email) return;
    (p[1] && p[1] !== '*' ? [p[1]] : WHO).forEach(w => { if (WHO.indexOf(w) >= 0 && out.indexOf(w) < 0) out.push(w); });
  });
  return out;
}
function clean(lines) {
  if (!Array.isArray(lines) || lines.length > MAXN) return null;
  const out = [];
  for (const x of lines) {
    const t = String(x && typeof x === 'object' ? x.t : x || '').trim();
    if (!t) continue;
    if (t.length > MAXLEN || BAD.test(t) || /[<>]/.test(t)) return {bad: t.slice(0, 30)};
    const pg = x && typeof x === 'object' && /^[0-9A-Za-z_]{1,20}$/.test(x.page || '') ? x.page : '';
    out.push(pg ? {t, page: pg} : t);
  }
  return out;
}
function taipei() {
  return new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 16).replace('T', ' ');
}
async function ensure(db) {
  await db.batch([
    db.prepare('CREATE TABLE IF NOT EXISTS sprite_lines(who TEXT PRIMARY KEY, data TEXT, at TEXT, by TEXT)'),
    db.prepare('CREATE TABLE IF NOT EXISTS sprite_lines_hist(n INTEGER PRIMARY KEY AUTOINCREMENT, who TEXT, data TEXT, at TEXT, by TEXT)'),
  ]);
}

export async function onRequestGet(ctx) {
  const email = ctx.data.email, edit = editable(email);
  if (!edit.length) return J({err: '沒有權限'}, 403);
  if (!ctx.env.DB) return J({edit, lines: null, at: null});
  await ensure(ctx.env.DB);
  const r = await ctx.env.DB.prepare('SELECT who,data,at FROM sprite_lines').all();
  const lines = {};
  let at = null;
  (r.results || []).forEach(x => {
    try { lines[x.who] = JSON.parse(x.data); } catch (e) {}
    if (!at || x.at > at) at = x.at;
  });
  return J({edit, lines: Object.keys(lines).length ? lines : null, at});
}

export async function onRequestPost(ctx) {
  const email = ctx.data.email, url = new URL(ctx.request.url), edit = editable(email);
  const origin = ctx.request.headers.get('Origin');
  if (origin && new URL(origin).host !== url.host) return J({err: '來源不符'}, 403);
  let body;
  try { body = await ctx.request.json(); } catch (e) { return J({err: '格式不對'}, 400); }
  const who = body && body.who;
  if (WHO.indexOf(who) < 0) return J({err: '格式不對'}, 400);
  if (edit.indexOf(who) < 0) return J({err: '這位講師的台詞你沒有修改權限'}, 403);
  const c = clean(body.lines);
  if (!c) return J({err: '台詞太多（最多 ' + MAXN + ' 句）'}, 400);
  if (c.bad) return J({err: '這句不能存：「' + c.bad + '…」（不得含個股代號、買賣用語、選股站用語，或超過 ' + MAXLEN + ' 字）'}, 400);
  if (!ctx.env.DB) return J({err: '雲端還沒綁資料庫'}, 503);
  const db = ctx.env.DB, at = taipei(), data = JSON.stringify(c);
  await ensure(db);
  await db.batch([
    db.prepare('INSERT INTO sprite_lines(who,data,at,by) VALUES(?,?,?,?) ON CONFLICT(who) DO UPDATE SET data=excluded.data,at=excluded.at,by=excluded.by').bind(who, data, at, email),
    db.prepare('INSERT INTO sprite_lines_hist(who,data,at,by) VALUES(?,?,?,?)').bind(who, data, at, email),
  ]);
  return J({ok: true, at, n: c.length});
}
