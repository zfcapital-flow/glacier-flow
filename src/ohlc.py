# -*- coding: utf-8 -*-
"""每日開高低收（2026-10-24 本機試做：朱家泓「進場六問」要用到最高、最低價）。

data/_twse/<日>.json 只存收盤與量；開盤、最高、最低其實在同一個證交所／櫃買回應裡，只是沒存。
這支另外存一份，不動原本的快取：
  data/_ohlc/<YYYY-MM-DD>.json → {代號: [開, 高, 低, 收, 成交張數]}（只收 4 碼一般股票）

來源（跟 twse.py 同一組端點）：
  上市 MI_INDEX  欄位 [2]成交股數 [5]開盤 [6]最高 [7]最低 [8]收盤
  上櫃 otc       欄位 [2]收盤 [4]開盤 [5]最高 [6]最低 [7]成交股數
沒成交（開盤 "--"）的不收。

  python src/ohlc.py --backfill 100     # 回補最近 100 個交易日（已抓過的跳過）
  python src/ohlc.py --daily            # 只補最新一個交易日
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "_ohlc"
GAP = 3.0


def log(m):
    print(m, flush=True)


def _n(s):
    try:
        v = twse.num(s)
        return v if v and v > 0 else None
    except Exception:  # noqa: BLE001
        return None


MARKET = OUT / "market.json"     # {代號: "tse"|"otc"}（2026-11-02：大盤觀測要分上市／上櫃 MMTH；日檔沒存市場別）


def _save_market(tse: set, otc: set) -> None:
    """抓到的上市／上櫃名單併進 market.json（只增不減，轉上市的照最新那天改）。"""
    if not tse or not otc:
        return
    try:
        m = json.loads(MARKET.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        m = {}
    m.update({s: "tse" for s in tse})
    m.update({s: "otc" for s in otc})
    OUT.mkdir(parents=True, exist_ok=True)
    MARKET.write_text(json.dumps(m, separators=(",", ":")), encoding="utf-8")


def fetch(d: str) -> dict | None:
    """一天的上市＋上櫃開高低收。兩邊都抓不到回 None（非交易日或還沒出）。順便更新 market.json。"""
    out, tse, otc = {}, set(), set()
    j = twse.get(twse.MI.format(d=d.replace("-", "")))
    for t in (j or {}).get("tables", []):
        f = t.get("fields") or []
        if not f or "證券代號" not in str(f[0]):
            continue
        for r in t.get("data", []):
            sid = str(r[0]).strip()
            if len(r) < 9 or not (len(sid) == 4 and sid.isdigit()):
                continue
            tse.add(sid)
            o, h, l, c, v = _n(r[5]), _n(r[6]), _n(r[7]), _n(r[8]), _n(r[2])
            if None in (o, h, l, c):
                continue
            out[sid] = [o, h, l, c, round((v or 0) / 1000)]
    time.sleep(GAP)
    j2 = twse.get(twse.TPEX_OTC.format(d=d.replace("-", "/")))
    for t in (j2 or {}).get("tables", []):
        for r in t.get("data", []):
            sid = str(r[0]).strip()
            if len(r) < 8 or not (len(sid) == 4 and sid.isdigit()):
                continue
            otc.add(sid)
            o, h, l, c, v = _n(r[4]), _n(r[5]), _n(r[6]), _n(r[2]), _n(r[7])
            if None in (o, h, l, c):
                continue
            out[sid] = [o, h, l, c, round((v or 0) / 1000)]
    time.sleep(GAP)
    _save_market(tse, otc)
    return out or None


def get(d: str) -> dict | None:
    f = OUT / f"{d}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    rec = fetch(d)
    if rec and len(rec) >= 1000:                 # 上市＋上櫃約 1,900 檔；太少代表只抓到一邊，先不存
        OUT.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rec, separators=(",", ":")), encoding="utf-8")
    return rec


def days() -> list:
    return sorted(p.stem for p in (ROOT / "data" / "_twse").glob("*.json"))


def backfill(n: int = 100) -> None:
    ds = days()[-n:]
    todo = [d for d in ds if not (OUT / f"{d}.json").exists()]
    log(f"開高低收回補：最近 {len(ds)} 個交易日，要抓 {len(todo)} 天（約 {len(todo) * (2 * GAP + 2) / 60:.0f} 分鐘）")
    for k, d in enumerate(reversed(todo), 1):
        r = get(d)
        log(f"  {k}/{len(todo)}　{d}　{len(r) if r else 0} 檔")


def backfill_range(start: str, end: str) -> None:
    """快取（data/_twse）以前的日子：照日曆逐個平日試，非交易日抓不到會自動略過。"""
    from datetime import date, timedelta
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    todo = []
    while a <= b:
        if a.weekday() < 5 and not (OUT / f"{a.isoformat()}.json").exists():
            todo.append(a.isoformat())
        a += timedelta(days=1)
    log(f"開高低收回補 {start}～{end}：{len(todo)} 個平日")
    for k, d in enumerate(reversed(todo), 1):
        r = get(d)
        log(f"  {k}/{len(todo)}　{d}　{len(r) if r else 0} 檔")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--range" in argv:
        k = argv.index("--range")
        backfill_range(argv[k + 1], argv[k + 2])
    elif "--backfill" in argv:
        k = argv.index("--backfill")
        backfill(int(argv[k + 1]) if len(argv) > k + 1 else 100)
    elif "--daily" in argv:
        d = days()[-1]
        r = get(d)
        log(f"開高低收 {d}：{len(r) if r else 0} 檔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
