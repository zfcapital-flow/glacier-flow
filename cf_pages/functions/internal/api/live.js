// 最新資訊即時化（2026-11-11 使用者：每小時更新到網站，但不要整站重新上架）。
//
//   GET /internal/api/live → {t: "YYYY-MM-DD HH:MM", infonews: [...], policy: [...], tr: {...}}
//
// news.yml 每小時抓完新聞後由 src/news_live.py 寫進 D1 的 live 表；網頁打開最新資訊時讀這裡，
// 比建置時的資料新就換上去。能走到這裡的都已通過 _middleware.js 的 Access 登入驗證。
const J = (body, status = 200) => new Response(body, {
  status, headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'},
});

export async function onRequestGet(ctx) {
  if (!ctx.data.email) return J('{"err":"沒有登入"}', 403);
  try {
    const r = await ctx.env.DB.prepare("SELECT v FROM live WHERE k='news'").first();
    return r && r.v ? J(r.v) : J('{}');
  } catch (e) {
    return J('{}');            // 表還沒建（第一次上傳前）就當沒有
  }
}
