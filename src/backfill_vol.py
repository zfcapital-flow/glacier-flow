# -*- coding: utf-8 -*-
"""替 data/_twse 裡既有的每日快取補上 [8] 成交股數。

2026-10-13 起 twse.py 新寫入的紀錄是 9 欄：
    [fg, it, dl, tot, close, chg, mkt, amt, vol]
舊的 8 欄紀錄沒有 vol。這支只重抓「收盤價」兩個端點（上市 MI_INDEX、
上櫃 otc），不碰法人，也不動其他欄位，每天 2 次請求。

  python src/backfill_vol.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse                                                   # noqa: E402


def main() -> None:
    days = twse.available()
    todo = []
    for d in days:
        p = twse.OUT_DIR / f"{d}.json"
        j = json.loads(p.read_text(encoding="utf-8"))
        rows = list(j["stocks"].values())
        if rows and any(len(r) < 9 for r in rows):
            todo.append(d)
    print(f"需要補成交量的交易日：{len(todo)} / {len(days)}")
    for d in todo:
        ymd, slash = d.replace("-", ""), d.replace("-", "/")
        try:
            px_tw = twse.parse_mi(twse.get(twse.MI.format(d=ymd)))
            time.sleep(twse.GAP)
            px_otc = twse.parse_tpex_otc(twse.get(twse.TPEX_OTC.format(d=slash)))
            time.sleep(twse.GAP)
        except Exception as e:
            print(f"  [失敗] {d}：{str(e)[:60]}")
            continue
        p = twse.OUT_DIR / f"{d}.json"
        j = json.loads(p.read_text(encoding="utf-8"))
        hit = miss = 0
        for sid, r in j["stocks"].items():
            px = (px_otc if len(r) > 6 and r[6] == 1 else px_tw) or {}
            v = (px.get(sid) or {}).get("vol")
            while len(r) < 8:
                r.append(None)
            if len(r) == 8:
                r.append(v)
            else:
                r[8] = v
            hit += int(bool(v))
            miss += int(not v)
        p.write_text(json.dumps(j, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"  {d}  補上 {hit} 檔　沒有 {miss} 檔")


if __name__ == "__main__":
    main()
