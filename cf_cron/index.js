// 準時觸發每日更新（2026-11-30 使用者：GitHub 自己的排程每天都晚 50～60 分鐘，對外版改成抓資料的主力後要盡量提早）。
// Cloudflare 的定時程式在 wrangler.toml 的 crons 時間（UTC）準時呼叫 GitHub 的 workflow_dispatch，
// 帶 source=cf → 那次執行的名稱會是「每日更新（準時）」；daily.yml 自己的排程晚到時看到它成功過就跳過。
// 需要的設定（由 .github/workflows/cron_worker.yml 部署時寫進去，不寫在程式裡）：
//   GH_REPO          倉庫（owner/name）
//   GH_DISPATCH_TOKEN  GitHub 細粒度權杖：只給這個倉庫的 Actions「讀寫」權限
export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(fire(env, event.cron));
  },
};

async function fire(env, cron) {
  if (!env.GH_REPO || !env.GH_DISPATCH_TOKEN) {
    console.log('沒有設定 GH_REPO 或 GH_DISPATCH_TOKEN，略過');
    return;
  }
  const url = `https://api.github.com/repos/${env.GH_REPO}/actions/workflows/daily.yml/dispatches`;
  for (let i = 0; i < 3; i++) {
    const r = await fetch(url, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'flow-cron',
      },
      body: JSON.stringify({ref: 'main', inputs: {source: 'cf'}}),
    });
    if (r.status === 204) {
      console.log(`已觸發每日更新（${cron}）`);
      return;
    }
    console.log(`觸發失敗（${cron}）：${r.status} ${(await r.text()).slice(0, 200)}`);
    if (r.status < 500) return;            // 權杖錯、權限不夠這類重試也沒用
    await new Promise(res => setTimeout(res, 20000));
  }
}
