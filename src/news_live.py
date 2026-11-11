"""最新資訊即時化（2026-11-11 使用者：每小時更新到網站，但不要整站重新上架）。

news.yml 每小時抓完新聞後跑這支：把「最新資訊」頁要用的三份資料（重大新聞、政策專區、英文標題中譯）
整理成跟建置時一樣的格式，寫進 Cloudflare D1（網站本來就有的資料庫，綁定名 DB）的 live 表。
網頁打開最新資訊時去讀 /internal/api/live（functions/internal/api/live.js），比建置時新就換上去。

只用標準函式庫（news.yml 不裝套件）。需要的環境變數：
  CLOUDFLARE_API_TOKEN、CLOUDFLARE_ACCOUNT_ID（GitHub Secrets）、D1_DATABASE_ID（GitHub Variables）
沒有就略過（本機、或還沒設定時不報錯）。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


def _title_tr() -> dict:
    """同 selfbuilt._title_tr()：手動確認過的優先，自動翻譯補上。"""
    out = {}
    for f in (ROOT / "data" / "_tr" / "auto.json", Path(__file__).resolve().parent / "title_tr.json"):
        try:
            out.update(json.loads(f.read_text(encoding="utf-8")).get("t") or {})
        except (OSError, ValueError, AttributeError):
            pass
    return out


def payload() -> dict:
    import news_kw
    import policy
    now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    return {"at": now, "rows": news_kw.rows(), "policy": policy.rows(), "tr": _title_tr()}   # 格式同網頁 newsPoll() 讀的


def _d1(sql: str, params: list | None = None) -> dict:
    acct, db, tok = os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["D1_DATABASE_ID"], os.environ["CLOUDFLARE_API_TOKEN"]
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{acct}/d1/database/{db}/query",
        data=json.dumps({"sql": sql, "params": params or []}).encode("utf-8"),
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.loads(r.read().decode("utf-8"))
    if not out.get("success"):
        raise RuntimeError(json.dumps(out.get("errors"), ensure_ascii=False)[:300])
    return out


def main() -> int:
    need = ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "D1_DATABASE_ID")
    if not all(os.environ.get(k) for k in need):
        print("  沒有 Cloudflare 設定，略過即時新聞上傳")
        return 0
    p = payload()
    body = json.dumps(p, ensure_ascii=False, separators=(",", ":"))
    _d1("CREATE TABLE IF NOT EXISTS live(k TEXT PRIMARY KEY, v TEXT, t TEXT)")
    _d1("INSERT OR REPLACE INTO live(k, v, t) VALUES('news', ?, ?)", [body, p["at"]])
    print(f"  即時新聞已上傳：重大新聞 {len(p['rows'])} 則、政策專區 {len(p['policy'])} 則，{len(body.encode('utf-8')) // 1024} KB，{p['at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
