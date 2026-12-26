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
// 2026-12-24 使用者：固定四組條件＋量價條件色帶只給指定帳號 → GitHub 變數 ZPB_SHOW（Email，逗號分開；沒設＝沒有人拿到，* 不算）。
// 條件內容只放在這裡、只回給名單裡的帳號，不寫進網頁
const ZPB_SHOW = 'YOUR_ZPB_SHOW';
const HI = ['beatMkt', {n: 20}], RR = ['retRange', {n: 20, lo: -90, hi: 500}], LOW = ['aboveLow', {w: 250, k: 130}];
const PRESET = {n: '固定條件', groups: [
  {n: '強勢', c: '#1C8C4E', items: [LOW, HI, RR, ['maStack', {a: 50, b: 150, c: 200}], ['maUp', {a: 200, n: 20}]]},
  {n: '新高', c: '#C29437', items: [['newHigh', {a: 5, w: 250}], LOW, HI, RR]},
  {n: '三花', c: '#7A55B0', items: [['breakRise', {w: 55, u: 0, a: 8, b: 21, c: 55}], HI, RR, ['maStack', {a: 8, b: 21, c: 55}]]},
  {n: '量漲', c: '#D06A1E', items: [['dayUp', {k: 3}], ['rangeLow', {n: 20, k: 25}], ['volX', {n: 20, k: 3}]]}]};

const J = (o) => new Response(JSON.stringify(o), {
  headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'},
});

export async function onRequestGet(ctx) {
  const email = (ctx.data.email || '').toLowerCase();
  const zpb = ZPB_SHOW.startsWith('YOUR_') ? [] : ZPB_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  // 2026-12-26 使用者：固定四組也開給 US_SHOW 美股名單（要明確列出 Email，* 不算）
  const usL = US_SHOW.startsWith('YOUR_') ? [] : US_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  const extra = email && (zpb.indexOf(email) >= 0 || usL.indexOf(email) >= 0) ? {preset: PRESET} : {};
  const list = PICK2_HIDE.startsWith('YOUR_') ? [] : PICK2_HIDE.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  const hide = email && list.indexOf(email) >= 0 ? ['pick2'] : [];
  const rot = ROT_SHOW.startsWith('YOUR_') ? [] : ROT_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  if (rot.length && !(email && rot.indexOf(email) >= 0)) hide.push('rot');
  const vid = VID_SHOW.startsWith('YOUR_') ? [] : VID_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  // 2026-12-09 使用者：錄影全面開放（含官網嵌入版）→ 不再藏 'vid'；VID_SHOW 變數留著不用
  const us = US_SHOW.startsWith('YOUR_') ? [] : US_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  if (!(email && (us.indexOf('*') >= 0 || us.indexOf(email) >= 0))) hide.push('us');

  // 2026-12-09 使用者：產業觀測（原產業觀測II）開放給所有人，不再列名單
  const dv = DIV_SHOW.startsWith('YOUR_') ? [] : DIV_SHOW.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  if (!(email && (dv.indexOf('*') >= 0 || dv.indexOf(email) >= 0))) hide.push('div');
  // 2026-12-09 使用者：產業週報先隱藏、只開放給自己 → 改用配股配息那份名單（DIV_SHOW，只有自己）
  if (!(email && (dv.indexOf('*') >= 0 || dv.indexOf(email) >= 0))) hide.push('w44');
  // 2026-12-12 使用者：網站上加一個只有自己看得到的「功能開放狀態」→ 跟配股配息同一份名單（DIV_SHOW），但要明確列出 Email 才算（* 不算）；
  // 只回各名單的帳號數，不回 Email
  if (!(email && dv.indexOf(email) >= 0)) { hide.push('feat'); return J({hide, ...extra}); }
  const n = (a) => (a.indexOf('*') >= 0 ? '*' : a.length);
  return J({hide, ...extra, lists: {us: n(us), div: n(dv), pick2: list.length}});
}
