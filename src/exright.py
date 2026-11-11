"""除權除息資料（2026-11-11 使用者：技術面要用還原權息股價，才能跟原本選股站對齊）。

原本選股站的台股股價來自 Yahoo（yfinance），Yahoo 給的是「還原權息」後的開高低收；我們的 data/_ohlc 是證交所／櫃買的原始價格。
這支抓每一次除權息的「除權息前收盤價」與「除權息參考價」，還原比例＝參考價 ÷ 前收盤價，
selfbuilt._tech() 把除權息日之前的價格乘上這個比例（之後每多一次除權息就再乘一次），跟 Yahoo 的還原方式相同。

  上市：https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=YYYYMMDD&endDate=YYYYMMDD&response=json
  上櫃：https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate=YYYY/MM/DD&endDate=YYYY/MM/DD&response=json

存 data/_exright/YYYY-MM.json：{代號: [[除權息日 YYYY-MM-DD, 前收盤價, 參考價], …]}。
過去的月份抓過就不再抓；這個月和上個月每次都重抓（公告會補）。只用標準函式庫（借 twse.get 的 SSL 設定）。

  python src/exright.py            # 補齊近 16 個月
  python src/exright.py --months 24
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "data" / "_exright"
MONTHS = 16          # 技術面用最近 300 個交易日（約 14 個月），多抓一點


def log(s: str) -> None:
    print(s, flush=True)


def _num(s) -> float | None:
    try:
        v = float(str(s).replace(",", "").strip())
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def _roc(s: str) -> str | None:
    """'115年07月01日' 或 '115/07/01' → '2026-07-01'"""
    t = str(s).replace("年", "/").replace("月", "/").replace("日", "").strip()
    p = t.split("/")
    if len(p) != 3:
        return None
    try:
        return f"{int(p[0]) + 1911:04d}-{int(p[1]):02d}-{int(p[2]):02d}"
    except ValueError:
        return None


def month_end(y: int, m: int) -> int:
    return (date(y + (m == 12), m % 12 + 1, 1) - date(y, m, 1)).days


def fetch_month(y: int, m: int) -> dict | None:
    """一個月的上市＋上櫃除權息；兩邊都抓不到回 None（下次再試）。"""
    out: dict[str, list] = {}
    e = month_end(y, m)
    ok = 0
    j = twse.get(f"https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate={y}{m:02d}01&endDate={y}{m:02d}{e:02d}&response=json")
    if j is not None:
        ok += 1
        for r in j.get("data") or []:
            d, sid, pc, ref = _roc(r[0]), str(r[1]).strip(), _num(r[3]), _num(r[4])
            if d and sid and pc and ref:
                out.setdefault(sid, []).append([d, pc, ref])
    j = twse.get(f"https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate={y}/{m:02d}/01&endDate={y}/{m:02d}/{e:02d}&response=json")
    if j is not None:
        ok += 1
        for tb in j.get("tables") or []:
            for r in tb.get("data") or []:
                d, sid, pc, ref = _roc(r[0]), str(r[1]).strip(), _num(r[3]), _num(r[4])
                if d and sid and pc and ref:
                    out.setdefault(sid, []).append([d, pc, ref])
    return out if ok == 2 else None


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    n = int(argv[argv.index("--months") + 1]) if "--months" in argv else MONTHS
    OUT.mkdir(parents=True, exist_ok=True)
    t = date.today()
    ms = []
    y, m = t.year, t.month
    for _ in range(n):
        ms.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    got = 0
    for i, (y, m) in enumerate(ms):
        f = OUT / f"{y}-{m:02d}.json"
        if f.exists() and i >= 2:                     # 這個月、上個月每次重抓，更早的抓過就跳過
            continue
        r = fetch_month(y, m)
        if r is None:
            log(f"  除權息 {y}-{m:02d}：抓不到，下次再試")
            continue
        f.write_text(json.dumps(r, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        got += 1
        log(f"  除權息 {y}-{m:02d}：{sum(len(v) for v in r.values())} 筆")
    log(f"  除權息：更新 {got} 個月")
    return 0


def load() -> dict:
    """{代號: [[日期, 前收, 參考價], …]}（舊到新）"""
    ev: dict[str, list] = {}
    for f in sorted(OUT.glob("20??-??.json")):
        try:
            for sid, rows in json.loads(f.read_text(encoding="utf-8")).items():
                ev.setdefault(sid, []).extend(rows)
        except (OSError, ValueError):
            pass
    for v in ev.values():
        v.sort()
    return ev


if __name__ == "__main__":
    sys.exit(main())
