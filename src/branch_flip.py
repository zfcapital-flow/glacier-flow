# -*- coding: utf-8 -*-
"""隔日沖分點：用實際紀錄算「隔日沖率」（2026-10-20 試算）。

一次「大買」：某分點在 T 日某檔股票的買超 ≥ MIN_LOTS 張（而且在買超前 15 名）。
一次「隔日沖」：同一個分點在 T+1 日、同一檔，出現在賣超前 15 名，賣超 ≥ 大買張數的 FLIP_RATIO。
隔日沖率 ＝ 隔日沖次數 ÷ 大買次數。大買次數少於 MIN_EVENTS 的不排名（樣本太少）。

不用網路上流傳的名單：那些常常過時、沒有數字佐證；這裡每一個分點都有次數可以查。

  python src/branch_flip.py            # 用 data/_branch/ 現有資料算，印排行並存 data/_branch/flip_rank.json
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BR = ROOT / "data" / "_branch"
MIN_LOTS = 50
FLIP_RATIO = 0.5
MIN_EVENTS = 5
WINDOW = 61            # 60 個 T 日＋最後一個 T+1


def load() -> dict:
    out = defaultdict(dict)                    # out[日期][代號] = {"buy":..., "sell":...}
    # 只用最近 WINDOW 個交易日：名單要跟著市場變（每次建置都重算，等於每天更新）
    days = sorted(p.name for p in BR.glob("20??-??-??") if p.is_dir())[-WINDOW:]
    for d in days:
        for f in (BR / d).glob("*.json"):
            out[d][f.stem] = json.loads(f.read_text(encoding="utf-8"))
    return out


def rank() -> list:
    data = load()
    days = sorted(data)
    ev = defaultdict(lambda: {"n": 0, "flip": 0, "lots": 0, "ex": [], "n5": 0, "flip5": 0})
    for i, d in enumerate(days[:-1]):
        nxt = days[i + 1]
        for sid, rec in data[d].items():
            tom = data[nxt].get(sid)
            if not tom:
                continue                         # 沒抓隔天，這檔這天不算
            sold = {r[0]: r[3] for r in tom.get("sell", []) if r[3]}
            # 短沖（籌碼K線的定義）：T+1～T+5 累計賣超 ≥ 一半。區間頁存在 range5/<T>/
            rf = BR / "range5" / d / f"{sid}.json"
            sold5 = None
            if rf.exists():
                rr = json.loads(rf.read_text(encoding="utf-8"))
                sold5 = {r[0]: r[3] for r in rr.get("sell", []) if r[3]}
            for b, bi, so, net in rec.get("buy", []):
                if not net or net < MIN_LOTS:
                    continue
                e = ev[b]
                e["n"] += 1
                e["lots"] += net
                if sold5 is not None:
                    e["n5"] += 1
                    if sold5.get(b, 0) >= net * FLIP_RATIO:
                        e["flip5"] += 1
                if sold.get(b, 0) >= net * FLIP_RATIO:
                    e["flip"] += 1
                    if len(e["ex"]) < 3:
                        e["ex"].append(f"{d} {sid} 買{net}→隔天賣{sold[b]}")
    rows = [{"branch": b, "events": e["n"], "flips": e["flip"],
             "rate": round(e["flip"] / e["n"], 3), "avg_lots": round(e["lots"] / e["n"]), "examples": e["ex"],
             "rate5": round(e["flip5"] / e["n5"], 3) if e["n5"] else None}
            for b, e in ev.items() if e["n"] >= MIN_EVENTS]
    rows.sort(key=lambda r: (-r["rate"], -r["events"]))
    return rows


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = rank()
    (BR / "flip_rank.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"分點 {len(rows)} 個（大買 ≥ {MIN_EVENTS} 次才排名）　隔日沖＝隔天在同一檔賣超 ≥ 大買的 {FLIP_RATIO:.0%}")
    print(f"{'分點':<14}{'大買次數':>6}{'隔日沖':>6}{'隔日沖率':>8}{'平均買超':>8}　例子")
    for r in rows[:30]:
        print(f"{r['branch']:<14}{r['events']:>6}{r['flips']:>6}{r['rate']:>8.0%}{r['avg_lots']:>8}　{r['examples'][0] if r['examples'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
