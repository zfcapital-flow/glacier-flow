// 依登入者隱藏分頁（2026-11-11 使用者：某個帳號只能看到選股專區 I，看不到選股專區 II）。
//
//   GET /internal/api/me → {hide: ['pick2']}（不用隱藏就是 {hide: []}）
//
// 名單不寫在程式裡：GitHub 變數 PICK2_HIDE（Email，多個用逗號分開），上架前由 .github/scripts/write_config.py 填進下面的 YOUR_PICK2_HIDE。
// 這只是把分頁藏起來（網頁照這裡的結果不顯示），不是權限控管；能走到這裡的都已通過 _middleware.js 的 Access 登入驗證。
//
// 2026-11-30 使用者：產業輪動還在建置中，暫時只開放給指定帳號 → GitHub 變數 ROT_SHOW（可以看的 Email，逗號分開），
// 不在名單裡的回 hide 加上 'rot'（嵌入官網那個網址沒有登入身分，也一律藏）。要開放給所有人：刪掉變數 ROT_SHOW（或清空）再重建上架。
// 2026-12-01 使用者：所有人都開放（登入版、嵌入官網版都看得到）→ 已刪掉變數 ROT_SHOW。
const PICK2_HIDE = 'YOUR_PICK2_HIDE';
const ROT_SHOW = 'YOUR_ROT_SHOW';
// 2026-12-07 使用者：比較圖「錄成影片」先只給三個帳號 → GitHub 變數 VID_SHOW（Email，逗號分開）。
// 跟上面兩個相反，沒設或空的＝誰都看不到（新功能預設不開）；要開放給所有登入的人設成 *。嵌入官網沒有登入身分，一律藏。
const VID_SHOW = 'YOUR_VID_SHOW';
// 2026-12-07 使用者：選股專區II 的「美股」也先只給三個帳號 → GitHub 變數 US_SHOW（規則同 VID_SHOW：沒設＝誰都看不到，* ＝所有登入的人）
const US_SHOW = 'YOUR_US_SHOW';
// 2026-12-07 使用者：個股頁「配股配息」先只給自己 → GitHub 變數 DIV_SHOW（規則同 VID_SHOW：沒設＝誰都看不到，* ＝所有登入的人）
const DIV_SHOW = 'YOUR_DIV_SHOW';

const J = (o) => new Response(JSON.stringify(o), {
  headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'},
});

export async function onRequestGet(ctx) {
  const email = (ctx.data.email || '').toLowerCase();
  const list = PICK2_HIDE.startsWith('YOUR_') ? [] : PICK2_HIDE.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  const hide = email && list.indexOf(email) >= 0 ? ['pick2'] : [];
  const rot = ROT_SHOW.startsWith('YOUR_') ? [] : ROT_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  if (rot.length && !(email && rot.indexOf(email) >= 0)) hide.push('rot');
  const vid = VID_SHOW.startsWith('YOUR_') ? [] : VID_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  if (!(email && (vid.indexOf('*') >= 0 || vid.indexOf(email) >= 0))) hide.push('vid');
  const us = US_SHOW.startsWith('YOUR_') ? [] : US_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  if (!(email && (us.indexOf('*') >= 0 || us.indexOf(email) >= 0))) hide.push('us');
  // 2026-12-08 使用者：4/4 產業週報分頁跟美股同一份名單（US_SHOW 那三個帳號）
  if (!(email && (us.indexOf('*') >= 0 || us.indexOf(email) >= 0))) hide.push('w44');
  // 2026-12-09 使用者：產業資金觀測分頁也先只給這三個帳號
  if (!(email && (us.indexOf('*') >= 0 || us.indexOf(email) >= 0))) hide.push('rotf');
  // 2026-12-09 使用者：產業觀測II（產業觀測＋資金觀測二合一）也先只給這三個帳號
  if (!(email && (us.indexOf('*') >= 0 || us.indexOf(email) >= 0))) hide.push('rot2');
  const dv = DIV_SHOW.startsWith('YOUR_') ? [] : DIV_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  if (!(email && (dv.indexOf('*') >= 0 || dv.indexOf(email) >= 0))) hide.push('div');
  return J({hide});
}
