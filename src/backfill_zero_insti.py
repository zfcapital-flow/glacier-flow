# -*- coding: utf-8 -*-
"""補回「法人當天沒動作」而被丟掉的股票。

2026-10-14 發現的缺陷：twse.fetch_day() 原本以法人名單（T86／櫃買法人）為骨架組當天的股票，
而法人名單只列「當天有法人買賣」的股票，沒有任何法人動作的股票整檔消失，
連同它在選股站的命中一起被丟掉（海柏特、實威、中茂…每天 3~8 檔）。
fetch_day() 已改成以收盤價為骨架；這支把「已經快取」的歷史日期補回來。

只重抓收盤價兩個端點（上市 MI_INDEX、上櫃 otc），每天 2 次請求，不碰法人。
只處理完整日（非半天份）；補進去的股票法人欄位為 0（法人名單已發布而它不在裡面＝當天沒動作）。

  python src/backfill_zero_insti.py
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
    print(f"檢查 {len(days)} 個交易日")
    total = 0
    for d in days:
        p = twse.OUT_DIR / f"{d}.json"
        j = json.loads(p.read_text(encoding="utf-8"))
        if j.get("partial"):
            continue
        if j.get("zero_insti_filled"):
            continue                                   # 已補過
        ymd, slash = d.replace("-", ""), d.replace("-", "/")
        try:
            px_tw = twse.parse_mi(twse.get(twse.MI.format(d=ymd)))
            time.sleep(twse.GAP)
            px_otc = twse.parse_tpex_otc(twse.get(twse.TPEX_OTC.format(d=slash)))
            time.sleep(twse.GAP)
        except Exception as e:                            # noqa: BLE001
            print(f"  [失敗] {d}：{str(e)[:60]}")
            continue
        st = j["stocks"]
        added = []
        for px, mkt in ((px_tw, 0), (px_otc, 1)):
            for sid, q in (px or {}).items():
                if not sid.isdigit() or len(sid) != 4 or not q or sid in st:
                    continue
                st[sid] = [0, 0, 0, 0, q["close"], q["chg"], mkt, q.get("amt"), q.get("vol")]
                added.append(sid)
        j["zero_insti_filled"] = True
        p.write_text(json.dumps(j, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        total += len(added)
        print(f"  {d}  補回 {len(added)} 檔　共 {len(st)} 檔")
    print(f"完成，共補回 {total} 檔次")


if __name__ == "__main__":
    main()
