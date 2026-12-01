// 對外版（2026-11-09）：網站只有一個版本，所有人看到的都一樣（沒有 /internal/ 內部版）。
// 這支只管 /internal/api/*（個人 K 線畫線、法說簡報預覽）：
//   · 要通過 Cloudflare Access 登入才能用；驗不過一律 404，畫線就只存在自己的瀏覽器。
//   · 身分一定要驗 Cloudflare Access 簽發的 JWT（Cf-Access-Jwt-Assertion 標頭或 CF_Authorization cookie）：
//     簽章用團隊的公鑰驗、aud 要是這個 Access 應用、iss 要是我們的團隊、沒過期。只看 Cf-Access-Authenticated-User-Email
//     這種標頭不夠——預覽網址（<hash>.YOUR_PAGES_PROJECT.pages.dev）不一定有 Access 擋，標頭可以被偽造。
//   · 網頁本身要不要登入才看得到，在 Cloudflare Access 後台設定（整個網域套 Access），不在這裡。
// 上架時 daily.deploy 寫的 _routes.json 只讓 /internal/* 進 functions，其他靜態檔不經過這裡。
const TEAM = 'https://YOUR_TEAM.cloudflareaccess.com';
const AUD = 'YOUR_ACCESS_APP_AUD';

// 嵌入官網用的網址（2026-11-16 使用者：對外版要嵌進官網會員頁，簡單版）：
//   另一個 Pages 專案 YOUR_EMBED_PROJECT.pages.dev，同一份內容、不掛 Cloudflare Access，會員資格由官網那一頁（Restrict Content Pro）擋。
//   這裡只做兩件事：① 只准官網嵌入（frame-ancestors）；② 不是從官網頁面、或本站自己的網頁發出的請求一律擋掉（直接打網址看不到）。
//   Referer 可以被偽造，擋的是一般人直接開網址；要更嚴改走官網簽發通行證（另一份規格）。
const EMBED = 'YOUR_EMBED_PROJECT';
const PARENTS = ['https://www.glaciercapital.com.tw', 'https://glaciercapital.com.tw'];
const ENTRY = 'https://www.glaciercapital.com.tw/glaciercapitalsystem/';

function isEmbedHost(host) {
  const h = EMBED + '.pages.dev';
  return EMBED.indexOf('YOUR_') !== 0 && (host === h || host.endsWith('.' + h));
}

function refOrigin(req) {
  const r = req.headers.get('Referer');
  if (!r) return null;
  try { return new URL(r).origin; } catch (e) { return null; }
}

function blocked() {
  const html = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>藏鋒資訊整合系統</title>' +
    '<body style="margin:0;font-family:Microsoft JhengHei,PingFang TC,system-ui,sans-serif;background:#F6F7F6;color:#16252E;display:grid;place-items:center;min-height:100vh">' +
    '<div style="text-align:center;padding:24px"><div style="font-size:22px;font-weight:700;color:#0F3B4C;margin-bottom:10px">請從藏鋒官網會員頁進入</div>' +
    '<a href="' + ENTRY + '" target="_top" style="color:#155766;font-size:16px">前往藏鋒官網</a></div></body>';
  return new Response(html, {status: 403, headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}});
}

async function embedGate(ctx, url) {
  const req = ctx.request, dest = req.headers.get('Sec-Fetch-Dest') || '', ro = refOrigin(req);
  const fromParent = PARENTS.indexOf(ro) >= 0, fromSelf = ro === url.origin;
  // 直接在網址列打開（最上層的網頁）一律擋；嵌在官網裡的網頁、以及網頁自己載的資料檔才放行
  const ok = dest === 'document' ? false : (fromParent || fromSelf);
  if (!ok) return blocked();
  const res = await ctx.next();
  const out = new Response(res.body, res);
  out.headers.set('Content-Security-Policy', 'frame-ancestors ' + PARENTS.join(' '));
  out.headers.delete('X-Frame-Options');
  return out;
}

let KEYS = null, KEYS_AT = 0;

function b64u(s) {
  s = s.replace(/-/g, '+').replace(/_/g, '/');
  while (s.length % 4) s += '=';
  const bin = atob(s), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function keys() {
  if (KEYS && Date.now() - KEYS_AT < 3600e3) return KEYS;
  const r = await fetch(TEAM + '/cdn-cgi/access/certs');
  if (!r.ok) throw new Error('certs ' + r.status);
  KEYS = (await r.json()).keys || [];
  KEYS_AT = Date.now();
  return KEYS;
}

function tokenOf(req) {
  const h = req.headers.get('Cf-Access-Jwt-Assertion');
  if (h) return h;
  const c = req.headers.get('Cookie') || '';
  const m = c.match(/(?:^|;\s*)CF_Authorization=([^;]+)/);
  return m ? m[1] : null;
}

async function verifiedEmail(req) {
  try {
    const tok = tokenOf(req);
    if (!tok) return null;
    const [h, p, sig] = tok.split('.');
    if (!h || !p || !sig) return null;
    const head = JSON.parse(new TextDecoder().decode(b64u(h)));
    const pay = JSON.parse(new TextDecoder().decode(b64u(p)));
    const now = Math.floor(Date.now() / 1000);
    const aud = Array.isArray(pay.aud) ? pay.aud : [pay.aud];
    if (pay.iss !== TEAM || aud.indexOf(AUD) < 0 || !(pay.exp > now) || (pay.nbf && pay.nbf > now + 60)) return null;
    const jwk = (await keys()).find(k => k.kid === head.kid);
    if (!jwk) return null;
    const key = await crypto.subtle.importKey('jwk', jwk, {name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256'}, false, ['verify']);
    const ok = await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, b64u(sig), new TextEncoder().encode(h + '.' + p));
    return ok && pay.email ? String(pay.email).toLowerCase() : null;
  } catch (e) {
    return null;
  }
}

export async function onRequest(ctx) {
  const url = new URL(ctx.request.url), path = url.pathname;
  if (isEmbedHost(url.hostname)) {
    const g = await embedGate(ctx, url);
    if (g.status === 403 || !(path === '/internal' || path.startsWith('/internal/'))) return g;
  }
  if (!(path === '/internal' || path.startsWith('/internal/'))) return ctx.next();
  const email = await verifiedEmail(ctx.request);
  // 2026-12-01 使用者：產業觀測開放給所有人。嵌入官網那個網址沒有 Access 身分，問分頁名單時直接放行（沒有身分＝不藏任何分頁）
  if (!email && path === '/internal/api/me' && isEmbedHost(url.hostname)) { ctx.data.email = ''; return ctx.next(); }
  if (!email || !path.startsWith('/internal/api/')) return new Response('Not found', {status: 404, headers: {'Cache-Control': 'no-store'}});
  ctx.data.email = email;                                    // 個人畫線 functions/internal/api/mylines.js 用這個分人存
  return ctx.next();
}
