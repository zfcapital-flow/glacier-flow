# -*- coding: utf-8 -*-
"""法說會簡報清單（2026-11-02 使用者：個股頁「財報法說」要加最新一季法說會的原始簡報）。

來源：公開資訊觀測站「法人說明會一覽表」（mopsov ajax_t100sb02_1），一個月一次查全部公司（上市、上櫃各一次），
不用一家一家查。簡報檔放在 mopsov.twse.com.tw/nas/STR/<代號><YYYYMMDD>M001.<pdf|pptx>，網站直接連過去，不下載。
只要中文版（M001），英文版 E001 不收（使用者 2026-10-03 規則）。

快取 data/_conf/list_<sii|otc>_<YYYYMM>.json：已經過完的月份抓一次就不再抓；這個月和上個月每天重抓（陸續有公司上傳）。
近 7 個月就夠：季度法說最晚隔 3～4 個月，半年開一次的公司也找得到最新一場。第一次跑約 14 次請求，之後每天 4 次，每次隔 5 秒。
輸出 data/_conf/latest.json：{代號: [YYYYMMDD, 副檔名]}，每家最新一場。抓失敗沿用舊檔。

  python src/conf_slides.py
"""
from __future__ import annotations

import json
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "data" / "_conf"
OUT = DIR / "latest.json"
URL = "https://mopsov.twse.com.tw/mops/web/ajax_t100sb02_1"
MONTHS = 7
GAP = 5.0
# 檔名緊接著日期，代號長度不固定：代號用最短比對，日期限定 20 開頭的 8 碼
PAT = re.compile(r"(?<![0-9A-Za-z])([0-9]{4}[0-9A-Z]{0,2}?)(20\d{6})M001\.(pdf|pptx?)", re.I)

_CTX = ssl.create_default_context()
_CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT      # 政府網站憑證少 Subject Key Identifier，Python 3.14 嚴格檢查會擋


def log(m):
    try:
        print(m, flush=True)
    except UnicodeEncodeError:
        print(str(m).encode("cp950", "replace").decode("cp950"), flush=True)


def _fetch(typek: str, y: int, m: int) -> str:
    body = urllib.parse.urlencode({"encodeURIComponent": 1, "step": 1, "firstin": 1, "off": 1, "TYPEK": typek,
                                   "year": y - 1911, "month": f"{m:02d}", "co_id": ""}).encode()
    req = urllib.request.Request(URL, data=body, headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded",
                                                          "Referer": "https://mopsov.twse.com.tw/mops/web/t100sb02_1"})
    with urllib.request.urlopen(req, timeout=60, context=_CTX) as r:
        return r.read().decode("utf-8", "replace")


def _months(n: int) -> list:
    t = date.today()
    y, m, out = t.year, t.month, []
    for _ in range(n):
        out.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out


def main(argv: list | None = None) -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    ms = _months(MONTHS)
    fresh = set(ms[:2])                                   # 這個月、上個月每天重抓
    got, asked, fail = {}, 0, 0
    for typek in ("sii", "otc"):
        for y, m in ms:
            f = DIR / f"list_{typek}_{y}{m:02d}.json"
            rows = None
            if f.exists() and (y, m) not in fresh:
                rows = json.loads(f.read_text(encoding="utf-8"))
            else:
                if asked:
                    time.sleep(GAP)
                asked += 1
                try:
                    t = _fetch(typek, y, m)
                    if "M001" not in t and "查無" not in t and "無資料" not in t:
                        raise RuntimeError("回應不像清單")
                    rows = sorted({(c, d, e.lower()) for c, d, e in PAT.findall(t)})
                    f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
                except Exception as e:                        # noqa: BLE001
                    fail += 1
                    log(f"  [注意] 法說會清單 {typek} {y}/{m:02d} 抓不到（{type(e).__name__}），沿用上次")
                    rows = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
            for c, d, e in rows:
                cur = got.get(c)
                # 同一家取最新一場；同一天 pdf 優先（瀏覽器直接看得到，pptx 要下載）
                if not cur or d > cur[0] or (d == cur[0] and e == "pdf"):
                    got[c] = [d, e]
    if not got:
        log("  法說會簡報清單：一筆都沒有，沿用舊檔")
        return 1
    OUT.write_text(json.dumps(got, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"  法說會簡報清單：{len(got)} 家（近 {MONTHS} 個月，查了 {asked} 次{f'、失敗 {fail} 次' if fail else ''}）")
    return 0


def load() -> dict:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


if __name__ == "__main__":
    sys.exit(main())
