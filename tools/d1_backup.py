"""每週備份（2026-11-11 使用者：週六或週日建立一個備份）：把 Cloudflare D1（個人畫線、最新資訊）每張表整份匯出成 JSON。

backup.yml 每週日跑：程式碼與 data/ 用 git 標籤（backup-YYYY-MM-DD）留一份快照；D1 用這支匯出，存成 GitHub Actions 的附件（保留 90 天）。
只用標準函式庫。需要 CLOUDFLARE_API_TOKEN、CLOUDFLARE_ACCOUNT_ID、D1_DATABASE_ID。

用法：python tools/d1_backup.py <輸出資料夾>
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path


def q(sql: str) -> list:
    acct, db, tok = os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["D1_DATABASE_ID"], os.environ["CLOUDFLARE_API_TOKEN"]
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{acct}/d1/database/{db}/query",
        data=json.dumps({"sql": sql}).encode("utf-8"),
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        out = json.loads(r.read().decode("utf-8"))
    if not out.get("success"):
        raise RuntimeError(json.dumps(out.get("errors"), ensure_ascii=False)[:300])
    return (out.get("result") or [{}])[0].get("results") or []


def main(argv: list) -> int:
    if not all(os.environ.get(k) for k in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "D1_DATABASE_ID")):
        print("沒有 Cloudflare 設定，略過 D1 備份")
        return 0
    out = Path(argv[0] if argv else "d1_backup")
    out.mkdir(parents=True, exist_ok=True)
    tables = [r["name"] for r in q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '_cf_%'")]
    for t in tables:
        rows = q(f'SELECT * FROM "{t}"')
        (out / f"{t}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        print(f"  {t}：{len(rows)} 筆")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
