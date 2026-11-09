// 對外版（2026-11-09）：網站只有一個版本，所有人看到的都一樣（沒有 /internal/ 內部版）。
// 這支只管 /internal/api/*（K 線畫線的 API，存在 D1）：
//   · 要通過 Cloudflare Access 登入才能用；驗不過一律 404，畫線就只存在自己的瀏覽器。
//   · 身分一定要驗 Cloudflare Access 簽發的 JWT（Cf-Access-Jwt-Assertion 標頭或 CF_Authorization cookie）：
//     簽章用團隊的公鑰驗、aud 要是這個 Access 應用、iss 要是我們的團隊、沒過期。只看 Cf-Access-Authenticated-User-Email
//     這種標頭不夠——預覽網址（<hash>.YOUR_PAGES_PROJECT.pages.dev）不一定有 Access 擋，標頭可以被偽造。
//   · 網頁本身要不要登入才看得到，在 Cloudflare Access 後台設定（整個網域套 Access），不在這裡。
// 上架時 daily.deploy 寫的 _routes.json 只讓 /internal/* 進 functions，其他靜態檔不經過這裡。
const TEAM = 'https://YOUR_TEAM.cloudflareaccess.com';
const AUD = 'YOUR_ACCESS_APP_AUD';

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
  const path = new URL(ctx.request.url).pathname;
  if (!(path === '/internal' || path.startsWith('/internal/'))) return ctx.next();
  const email = await verifiedEmail(ctx.request);
  if (!email || !path.startsWith('/internal/api/')) return new Response('Not found', {status: 404, headers: {'Cache-Control': 'no-store'}});
  ctx.data.email = email;                                    // 共用畫線 functions/internal/api/lines.js 用這個判斷誰能改
  return ctx.next();
}
