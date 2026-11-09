# -*- coding: utf-8 -*-
"""補歷史的每日融資買進、賣出、現償到 data/_margin_flow/（2026-10-31，margin_cost.py 逐日重播用）。
從 data/_ohlc 有的日子往回補，新的先補，已抓過的跳過。之後每天由 twse.fetch_margin_day 順手存。

  python src/margin_flow_backfill.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse  # noqa: E402

GAP = 3.0


def main() -> int:
    days = sorted(p.stem for p in (twse.ROOT / "data" / "_ohlc").glob("20??-??-??.json"))
    todo = [d for d in reversed(days) if not (twse.MARGIN_FLOW / f"{d}.json").exists()]
    print(f"融資買賣回補：{len(todo)} 天（約 {len(todo) * 2 * GAP / 60:.0f} 分鐘）", flush=True)
    bad = 0
    for k, d in enumerate(todo):
        tw = twse.parse_twse_margin(twse.get(twse.TWSE_MARGN.format(d=d.replace("-", ""))))
        time.sleep(GAP)
        otc = twse.parse_tpex_margin(twse.get(twse.TPEX_MARGIN.format(d=d.replace("-", "/"))))
        time.sleep(GAP)
        if len(tw or {}) < 500 or len(otc or {}) < 300:
            bad += 1
            print(f"  {d} 沒拿到（上市 {len(tw or {})}／上櫃 {len(otc or {})}）", flush=True)
            if bad >= 5:
                print("連續 5 天沒拿到，先停（可能被擋，不要硬抓）", flush=True)
                return 1
            continue
        bad = 0
        twse.save_margin_flow(d, tw, otc)
        if k % 25 == 0:
            print(f"  {k + 1}/{len(todo)} {d}", flush=True)
    print("完成", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
