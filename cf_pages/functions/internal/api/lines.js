// 共用畫線（2026-10-31 使用者：每個人畫的頸線不一樣，又只存在各自電腦 → 指定一位同事畫，大家拿同一份）。
//
//   GET  /internal/api/lines            → {lines: {代號: [線]}, by: {代號: [誰, 何時]}, edit: 這個人能不能改}
//   GET  /internal/api/lines?hist=代號  → 這一檔最近 20 次修改（還原用）
//   POST /internal/api/lines            → {sid, lines} 換掉一檔；{all: {代號: [線]}} 一次上傳多檔（匯入）
//
// 能走到這裡的都已通過 _middleware.js 的 Access 驗證（沒登入一律 404），ctx.data.email 是驗過簽章的 Email。
// 只有 EDITORS 能寫；要換畫線的人改這裡再部署。資料在 D1「glacier-lines」（綁定名 DB），每次修改都留一筆 hist。
const EDITORS = ['YOUR_EDITOR_2@example.com', 'YOUR_EDITOR_1@example.com'];
const TYPES = ['ln', 'hl', 'nu', 'nd', 'rs', 'sp'];   // 2026-11-03 起新畫的線一律 ln（不分類型）；舊的四種照收；hl＝水平線（2026-11-06）
const MAX_PER_STOCK = 40;

const J = (o, status = 200) => new Response(JSON.stringify(o), {
  status, headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'},
});
const isPt = p => Array.isArray(p) && /^\d{4}-\d{2}-\d{2}$/.test(p[0]) && Number.isFinite(p[1]) && (p[2] === undefined || Number.isFinite(p[2]));
const okSid = s => typeof s === 'string' && /^[0-9A-Za-z]{2,8}$/.test(s);

function clean(arr) {
  if (!Array.isArray(arr) || arr.length > MAX_PER_STOCK) return null;
  const out = [];
  for (const L of arr) {
    if (!L || TYPES.indexOf(L.t) < 0 || !isPt(L.a) || !isPt(L.b) || !isPt(L.ref) || !Number.isFinite(L.per) || !Number.isFinite(L.id)) return null;
    const o = {t: L.t, a: L.a, b: L.b, per: L.per, ref: L.ref, id: L.id};
    if (L.t === 'hl' && L.lk) o.lk = 1;   // 2026-11-06：水平線可以鎖定
    out.push(o);
  }
  return out;
}

function taipei() {
  return new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 16).replace('T', ' ');
}

async function saveMany(db, map, who) {
  const cur = {};
  ((await db.prepare('SELECT sid,data FROM lines').all()).results || []).forEach(r => { cur[r.sid] = r.data; });
  const at = taipei(), st = [];
  let n = 0;
  for (const sid of Object.keys(map)) {
    const data = JSON.stringify(map[sid]), prev = cur[sid] || '[]';
    if (data === prev) continue;
    n++;
    st.push(db.prepare('INSERT INTO hist(sid,data,prev,who,at) VALUES(?,?,?,?,?)').bind(sid, data, prev, who, at));
    st.push(map[sid].length
      ? db.prepare('INSERT INTO lines(sid,data,who,at) VALUES(?,?,?,?) ON CONFLICT(sid) DO UPDATE SET data=excluded.data,who=excluded.who,at=excluded.at').bind(sid, data, who, at)
      : db.prepare('DELETE FROM lines WHERE sid=?').bind(sid));
  }
  if (st.length) await db.batch(st);
  return n;
}

export async function onRequestGet(ctx) {
  const db = ctx.env.DB, url = new URL(ctx.request.url), h = url.searchParams.get('hist');
  if (h !== null) {
    if (!okSid(h)) return J({err: '代號不對'}, 400);
    const r = await db.prepare('SELECT data,prev,who,at FROM hist WHERE sid=? ORDER BY n DESC LIMIT 20').bind(h).all();
    return J({hist: r.results || []});
  }
  const r = await db.prepare('SELECT sid,data,who,at FROM lines').all(), lines = {}, by = {};
  (r.results || []).forEach(x => { lines[x.sid] = JSON.parse(x.data); by[x.sid] = [x.who, x.at]; });
  return J({lines, by, edit: EDITORS.indexOf(ctx.data.email) >= 0});
}

export async function onRequestPost(ctx) {
  const email = ctx.data.email, url = new URL(ctx.request.url);
  if (EDITORS.indexOf(email) < 0) return J({err: '沒有修改共用線的權限'}, 403);
  const origin = ctx.request.headers.get('Origin');
  if (origin && new URL(origin).host !== url.host) return J({err: '來源不符'}, 403);
  let body;
  try { body = await ctx.request.json(); } catch (e) { return J({err: '格式不對'}, 400); }
  const raw = body && body.all ? body.all : (body && okSid(body.sid) ? {[body.sid]: body.lines} : null);
  if (!raw || typeof raw !== 'object') return J({err: '格式不對'}, 400);
  const map = {};
  for (const sid of Object.keys(raw)) {
    const c = clean(raw[sid]);
    if (!okSid(sid) || !c) return J({err: sid + ' 的線格式不對'}, 400);
    map[sid] = c;
  }
  return J({ok: true, changed: await saveMany(ctx.env.DB, map, email)});
}
