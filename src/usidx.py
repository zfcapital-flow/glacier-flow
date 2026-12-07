"""美股四大指數成分股（2026-12-07 使用者：美股先做「產業觀測＋企業基本頁」，範圍＝道瓊＋標普 500＋那斯達克 100＋費半）。

來源（都是公開資料，抓不到的那一個沿用上次的名單，不會整份清空）：
  道瓊 30        SPDR DIA 每日持股 xlsx（State Street）
  標普 500       維基百科 List of S&P 500 companies（第一張表，Symbol 欄）
  那斯達克 100   Nasdaq 官方指數權重 indexes.nasdaqomx.com（POST id=NDX）
  費半 30        同上（id=SOX）

寫出 data/_usx/members.json：
  {"upd": 抓取日, "dji": [...], "spx": [...], "ndx": [...], "sox": [...], "src": {指數: 那份名單的日期}}
代號一律寫成資料庫的格式（BRK.B → BRK.B；Nasdaq 的 BRK/B → BRK.B）。

  python src/usidx.py
"""
from __future__ import annotations

import io
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "_usx" / "members.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
DIA = "https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-dia.xlsx"
WIKI = "https://en.wikipedia.org/w/api.php?action=parse&page=List_of_S%26P_500_companies&prop=text&format=json&formatversion=2"
NQW = "https://indexes.nasdaqomx.com/Index/WeightingData"
TIC = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


def log(m):
    print(m, flush=True)


def _get(url, data=None, accept=None, timeout=60, ua=None) -> bytes:
    h = dict(ua or UA)
    h.setdefault("Accept-Language", "en-US,en;q=0.9")
    if accept:
        h["Accept"] = accept
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _fix(t: str) -> str:
    return (t or "").strip().upper().replace("/", ".").replace("-", ".")


def dji() -> list:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(_get(DIA)), read_only=True)
    out = []
    for r in wb.active.iter_rows(values_only=True):
        if r and len(r) > 1 and isinstance(r[1], str) and TIC.match(_fix(r[1])) and r[1] not in ("Ticker", "DIA"):
            out.append(_fix(r[1]))
    return out


def spx() -> list:
    t = json.loads(_get(WIKI, ua={"User-Agent": "GlacierFlow-data/1.0 (public index list)"}))["parse"]["text"]   # 維基百科不收假裝成瀏覽器的 UA
    tb = re.search(r'<table class="wikitable[^"]*"[^>]*>(.*?)</table>', t, re.S).group(1)
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S)[1:]:
        td = re.search(r"<td[^>]*>(.*?)</td>", row, re.S)
        if td:
            s = _fix(re.sub(r"<[^>]+>", "", td.group(1)))
            if TIC.match(s):
                out.append(s)
    return out


def nq(idx: str) -> list:
    # 指數權重要給交易日：從今天往回試幾天
    for k in range(0, 8):
        d = date.today() - timedelta(days=k)
        if d.weekday() >= 5:
            continue
        try:
            j = json.loads(_get(NQW, {"id": idx, "tradeDate": d.isoformat() + "T00:00:00.000", "timeOfDay": "SOD"}))
        except Exception:                                    # noqa: BLE001
            continue
        out = [_fix(x.get("Symbol")) for x in j.get("aaData") or []]
        out = [s for s in out if TIC.match(s)]
        if out:
            return out
    return []


# 每個指數大概幾檔：抓到的少太多就當作抓壞了，沿用上次的
EXPECT = {"dji": (30, dji), "spx": (500, spx), "ndx": (100, nq), "sox": (30, nq)}


def main(argv: list | None = None) -> int:
    old = {}
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:                                         # noqa: BLE001
        pass
    res = {"upd": date.today().isoformat(), "src": dict(old.get("src") or {})}
    for k, (n, fn) in EXPECT.items():
        try:
            got = fn(k.upper()) if fn is nq else fn()
        except Exception as e:                                # noqa: BLE001
            got = []
            log(f"  [注意] {k} 成分股抓取失敗（{type(e).__name__}）")
        if len(set(got)) >= n * 0.9:
            res[k] = sorted(set(got))
            res["src"][k] = res["upd"]
        else:
            res[k] = old.get(k) or []
            if got:
                log(f"  [注意] {k} 只抓到 {len(set(got))} 檔，沿用上次的名單")
    allm = set(res["dji"]) | set(res["spx"]) | set(res["ndx"]) | set(res["sox"])
    if not allm:
        log("  [注意] 四個指數的成分股都沒有，保留原檔")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    log(f"  美股成分股：道瓊 {len(res['dji'])}、標普 {len(res['spx'])}、那斯達克100 {len(res['ndx'])}、費半 {len(res['sox'])}，合計 {len(allm)} 檔")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
