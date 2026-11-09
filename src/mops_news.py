# -*- coding: utf-8 -*-
"""企業重大訊息（2026-10-30 使用者：個股頁「企業價值」要有最新 5 則，接公開資訊觀測站）。

來源：公開資訊觀測站「當日重大訊息」ajax_t05st02，一次回一整天「全部公司」的重訊（上市＋上櫃＋興櫃），
比逐檔查 t05st01 省很多次請求（1,400 檔 × 每檔一次 → 會被封）。一天約 300～500 則。

  data/_news/<YYYY-MM-DD>.json   [[代號, 日期 YYYY-MM-DD, 時間 HH:MM, 標題, 全文], ...]
  latest()                       {代號: [最新 5 則]}；建置時只把日期、時間、標題放進 BUNDLE.news
  data/_newsfull/<前兩碼>.json    {代號: [最新 5 則含全文]}，個股頁點標題才抓（全部約 18 MB，不放進首次載入）

  python src/mops_news.py            # 補最近 5 天（每日排程用）
  python src/mops_news.py --days 130 # 回補歷史（每天間隔 5 秒，不要開更快）
  python src/mops_news.py --days 130 --force   # 已有的日子也重抓

過去的日子內容不會變，檔案在就跳過；最近 3 天每次重抓（當天的重訊晚上還會增加）。
"""
from __future__ import annotations

import html
import json
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "data" / "_news"
FULL = ROOT / "data" / "_newsfull"
URL = "https://mopsov.twse.com.tw/mops/web/ajax_t05st02"
GAP = 5.0            # 兩次請求至少隔幾秒
KEEP = 5             # 每檔留幾則

_CTX = ssl.create_default_context()
_CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT      # 政府網站憑證少 Subject Key Identifier，Python 3.14 嚴格檢查會擋


def _fetch(d: date) -> str:
    body = urllib.parse.urlencode({"encodeURIComponent": 1, "step": 1, "step00": 0, "firstin": 1, "off": 1, "TYPEK": "all",
                                   "year": d.year - 1911, "month": d.month, "day": d.day}).encode()
    req = urllib.request.Request(URL, data=body, headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded",
                                                          "Referer": "https://mopsov.twse.com.tw/mops/web/t05st02"})
    with urllib.request.urlopen(req, timeout=40, context=_CTX) as r:
        return r.read().decode("utf-8", "replace")


def _parse(t: str) -> list:
    """每一則是一張隱藏表單：h01 代號、h02 日期、h03 時間、h04 標題、後面的欄位是說明。"""
    out = []
    for chunk in t.split("<form action='/mops/web/ajax_t05st02'")[1:]:      # 表單沒有逐一收尾（只有最後一個 </form>），要用開頭切
        # 欄位名是「h＋第幾則＋第幾欄」（h00、h10、h3201…），最後一碼才是欄位：0 公司 1 代號 2 日期 3 時間 4 標題，5 以後含說明
        f = {k[-1]: v for k, v in re.findall(r"name='h(\d+)' value='(.*?)'>", chunk, re.S)}
        sid, d, tm, title = f.get("1", "").strip(), f.get("2", ""), f.get("3", ""), f.get("4", "")
        if not sid or len(d) != 8:
            continue
        tm = tm.zfill(6)
        rest = [html.unescape(v).strip() for k, v in f.items() if k not in "01234" and len(v) > 20]
        detail = max(rest, key=len) if rest else ""
        # 標題可能被斷行：換行拿掉，英文之間的空白要留（10/6 寫成 20thQICCEOWeek）
        title = re.sub(r"[ \t\u3000]+", " ", re.sub(r"[\r\n]+", "", html.unescape(title))).strip()
        out.append([sid, f"{d[:4]}-{d[4:6]}-{d[6:]}", f"{tm[:2]}:{tm[2:4]}", title, detail])
    return out


def update(days: int = 5, refetch: int = 3) -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    today, n, last = date.today(), 0, 0.0
    for i in range(days):
        d = today - timedelta(days=i)
        if d.weekday() >= 5:             # 週末的重訊會算到星期一的頁面
            continue
        f = DIR / f"{d.isoformat()}.json"
        if f.exists() and i >= refetch:
            continue
        wait = GAP - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
        last = time.time()
        try:
            rows = _parse(_fetch(d))
        except Exception as e:           # noqa: BLE001  一天抓不到不影響其他天，下次再補
            print(f"  [注意] {d} 重訊抓不到：{e}", flush=True)
            continue
        f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        n += 1
        print(f"  {d}  {len(rows)} 則", flush=True)
    return n


def latest(keep: int = KEEP, days: int = 130) -> dict:
    """{代號: [[日期, 時間, 標題, 說明], ...]}，新到舊。同一則可能出現在相鄰兩天的頁面（17:30 後算隔天），要去重。"""
    by: dict = {}
    for f in sorted(DIR.glob("*.json"), reverse=True)[:days]:
        try:
            rows = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for sid, d, tm, title, detail in rows:
            by.setdefault(sid, {})[(d, tm, title)] = detail
    return {sid: [[k[0], k[1], k[2], v] for k, v in sorted(m.items(), key=lambda kv: kv[0][:2], reverse=True)[:keep]]
            for sid, m in by.items()}


def export_full(L: dict) -> int:
    """全文依代號前兩碼分檔，個股頁點標題才抓。"""
    by: dict = {}
    for sid, v in L.items():
        if len(sid) == 4 and sid.isalnum():
            by.setdefault(sid[:2], {})[sid] = v
    FULL.mkdir(parents=True, exist_ok=True)
    for k, v in by.items():
        (FULL / f"{k}.json").write_text(json.dumps(v, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(by)


def main(argv: list | None = None) -> int:
    a = sys.argv[1:] if argv is None else argv
    days = int(a[a.index("--days") + 1]) if "--days" in a else 5
    update(days, days if "--force" in a else 3)
    L = latest()
    export_full(L)
    print(f"  重訊：{len(L)} 檔有資料，最新 {max((x[0][0] for x in L.values()), default='—')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
