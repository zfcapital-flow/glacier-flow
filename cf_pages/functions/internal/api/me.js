// 依登入者隱藏分頁（2026-11-11 使用者：某個帳號只能看到選股專區 I，看不到選股專區 II）。
//
//   GET /internal/api/me → {hide: ['pick2']}（不用隱藏就是 {hide: []}）
//
// 名單不寫在程式裡：GitHub 變數 PICK2_HIDE（Email，多個用逗號分開），上架前由 .github/scripts/write_config.py 填進下面的 YOUR_PICK2_HIDE。
// 這只是把分頁藏起來（網頁照這裡的結果不顯示），不是權限控管；能走到這裡的都已通過 _middleware.js 的 Access 登入驗證。
const PICK2_HIDE = 'YOUR_PICK2_HIDE';

const J = (o) => new Response(JSON.stringify(o), {
  headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'},
});

export async function onRequestGet(ctx) {
  const email = (ctx.data.email || '').toLowerCase();
  const list = PICK2_HIDE.startsWith('YOUR_') ? [] : PICK2_HIDE.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  return J({hide: email && list.indexOf(email) >= 0 ? ['pick2'] : []});
}
