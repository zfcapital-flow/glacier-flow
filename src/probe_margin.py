#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
融資融券公布時間探測
=====================
2026-10-05 發現：19:00 的排程抓得到法人資料，卻抓不到當天的融資融券——
證交所回「很抱歉，沒有符合條件的資料」、櫃買 0 筆，20:25 重試仍然沒有。
所以融資那幾欄會永遠慢一天。

要把排程調到正確時間，得先知道它**實際**幾點出，而不是猜。
這支就是去量：每隔幾分鐘打一次，把第一次成功的時間記下來。

用法：
    python probe_margin.py                # 探測今天
    python probe_margin.py 2026-10-06     # 探測指定日期
    python probe_margin.py --gap 300      # 改間隔秒數（預設 600）

輸出累加在 logs/margin_probe.log，**可中斷續跑**：
重新啟動時會讀既有紀錄，已經成功的日期直接跳過。
兩個來源都成功才算完成；只有一邊出來也會記下來（它們可能不同步）。
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "logs" / "margin_probe.log"
CUTOFF_HOUR = 23          # 超過這個鐘點就收工，隔天再探


def log(msg: str):
    line = f"{datetime.now():%Y-%m-%d %H:%M}  {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def probe(d: str) -> tuple[int, int]:
    """回傳 (證交所筆數, 櫃買筆數)。網路失敗一律當 0，不中斷探測。"""
    try:
        tw = twse.parse_twse_margin(twse.get(twse.TWSE_MARGN.format(d=d.replace("-", ""))))
    except Exception:
        tw = {}
    time.sleep(3)
    try:
        otc = twse.parse_tpex_margin(twse.get(twse.TPEX_MARGIN.format(d=d.replace("-", "/"))))
    except Exception:
        otc = {}
    return len(tw or {}), len(otc or {})


def already_done(d: str) -> bool:
    if not LOG.exists():
        return False
    return f"[{d}] 兩邊都出來了" in LOG.read_text(encoding="utf-8")


def main(argv: list) -> int:
    gap = 600
    for i, a in enumerate(argv):
        if a == "--gap":
            gap = int(argv[i + 1])
    days = [a for a in argv if len(a) == 10 and a.count("-") == 2]
    d = days[0] if days else date.today().isoformat()

    if already_done(d):
        log(f"[{d}] 先前已探測完成，跳過")
        return 0

    log(f"[{d}] 開始探測，間隔 {gap} 秒，{CUTOFF_HOUR}:00 收工")
    seen_tw = seen_otc = False
    while True:
        tw, otc = probe(d)
        if tw and not seen_tw:
            seen_tw = True
            log(f"[{d}] ★ 證交所出來了：{tw} 檔")
        if otc and not seen_otc:
            seen_otc = True
            log(f"[{d}] ★ 櫃買出來了：{otc} 檔")
        if seen_tw and seen_otc:
            log(f"[{d}] 兩邊都出來了")
            return 0
        if not tw and not otc:
            log(f"[{d}] 還沒有（證交所 0、櫃買 0）")
        if datetime.now().hour >= CUTOFF_HOUR:
            log(f"[{d}] 到 {CUTOFF_HOUR}:00 仍未齊（證交所 {tw}、櫃買 {otc}），收工")
            return 1
        time.sleep(gap)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
