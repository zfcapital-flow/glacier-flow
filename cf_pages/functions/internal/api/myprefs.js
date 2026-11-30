// 個人設定跟著帳號同步（2026-11-30 使用者：自選清單、觀測項目、產業觀測勾選……換電腦、換手機都要是同一份）。
//
//   GET  /internal/api/myprefs                         → {prefs: {鍵: 字串值}, at}（雲端沒有任何設定時 prefs 是空物件）
//   POST /internal/api/myprefs {set: {鍵: 字串值}, del: [鍵…]} → 只改有送來的那幾個鍵，回 {ok, at}
//
// 鍵就是網頁存在瀏覽器裡的名稱（glacier_ 開頭），值原封不動存字串；一個鍵改一筆，兩台裝置同時改不同設定不會互相蓋掉。
// 能走到這裡的都已通過 _middleware.js 的 Access 驗證，ctx.data.email 是驗過簽章的 Email，每個人只讀寫得到自己的設定。
// 資料在 D1「glacier-lines」（綁定名 DB，跟個人畫線同一個）：myprefs 現在的值；自選清單另外每次存都留一筆在 myprefs_hist（刪錯救得回來）。
// 對外版沒有共用設定：每個人只有自己的一份。
const MAXV = 200000;     // 一個設定最多這麼多字（自選清單幾十張表單也遠低於這個數）
const MAXN = 300;        // 一次最多改這麼多個鍵

const J = (o, status = 200) => new Response(JSON.stringify(o), {
  status, headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'},
});
const okKey = k => typeof k === 'string' && /^glacier_[0-9A-Za-z_.:-]{1,80}$/.test(k);
const keepHist = k => /^glacier_fav/.test(k);

function taipei() {
  return new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 16).replace('T', ' ');
}

async function ensure(db) {
  await db.batch([
    db.prepare('CREATE TABLE IF NOT EXISTS myprefs(email TEXT, k TEXT, v TEXT, at TEXT, PRIMARY KEY(email, k))'),
    db.prepare('CREATE TABLE IF NOT EXISTS myprefs_hist(n INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT, k TEXT, v TEXT, at TEXT)'),
  ]);
}

export async function onRequestGet(ctx) {
  const email = ctx.data.email;
  if (!email) return J({err: '沒有登入'}, 403);
  await ensure(ctx.env.DB);
  const r = await ctx.env.DB.prepare('SELECT k,v,at FROM myprefs WHERE email=?').bind(email).all();
  const prefs = {};
  let at = null;
  (r.results || []).forEach(x => {
    prefs[x.k] = x.v;
    if (!at || x.at > at) at = x.at;
  });
  return J({prefs, at});
}

export async function onRequestPost(ctx) {
  const db = ctx.env.DB, email = ctx.data.email, url = new URL(ctx.request.url);
  if (!email) return J({err: '沒有登入'}, 403);
  const origin = ctx.request.headers.get('Origin');
  if (origin && new URL(origin).host !== url.host) return J({err: '來源不符'}, 403);
  let body;
  try { body = await ctx.request.json(); } catch (e) { return J({err: '格式不對'}, 400); }
  const set = body && body.set && typeof body.set === 'object' ? body.set : {};
  const del = body && Array.isArray(body.del) ? body.del : [];
  const ks = Object.keys(set);
  if (!ks.length && !del.length) return J({err: '格式不對'}, 400);
  if (ks.length + del.length > MAXN) return J({err: '一次改太多'}, 400);
  for (const k of ks) {
    if (!okKey(k) || typeof set[k] !== 'string') return J({err: '格式不對'}, 400);
    if (set[k].length > MAXV) return J({err: k + ' 太大'}, 400);
  }
  for (const k of del) if (!okKey(k)) return J({err: '格式不對'}, 400);
  await ensure(db);
  const at = taipei(), st = [];
  ks.forEach(k => {
    st.push(db.prepare('INSERT INTO myprefs(email,k,v,at) VALUES(?,?,?,?) ON CONFLICT(email,k) DO UPDATE SET v=excluded.v,at=excluded.at').bind(email, k, set[k], at));
    if (keepHist(k)) st.push(db.prepare('INSERT INTO myprefs_hist(email,k,v,at) VALUES(?,?,?,?)').bind(email, k, set[k], at));
  });
  del.forEach(k => {
    st.push(db.prepare('DELETE FROM myprefs WHERE email=? AND k=?').bind(email, k));
    if (keepHist(k)) st.push(db.prepare('INSERT INTO myprefs_hist(email,k,v,at) VALUES(?,?,?,?)').bind(email, k, null, at));
  });
  for (let i = 0; i < st.length; i += 90) await db.batch(st.slice(i, i + 90));   // D1 一次 batch 不要太大
  return J({ok: true, at});
}
