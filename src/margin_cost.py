# -*- coding: utf-8 -*-
"""融資戶推估成本／維持率（2026-10-31 同事同事：要像 ToAlpha 那張表：推估維持率、距追繳、融資戶損益）。

官方公布每檔融資餘額與每天的融資買進、賣出、現償，也公布全市場融資金額，但沒有每檔的融資成本，所以維持率只能推估：
  1. 逐日重播 data/_margin_flow：買進用當天約略均價（(高＋低＋收＋收)÷4）併入平均成本，賣出與現償不動成本。
     除權、分割（單日跳動超過漲跌幅）時成本同比例調整。第一天把現有餘額當成當天買的，跑一段時間後就沒影響。
  2. 上市、上櫃各自校正：個股加總要等於 market_extra.py 用官方融資金額算出的維持率，成本乘同一個比例
  3. 融資戶損益＝收盤 ÷ 成本 − 1；推估維持率＝收盤 ÷（成本 × 60%）；距追繳＝1 − 130% ÷ 維持率
做法跟 ToAlpha 公開的一樣（toalpha.tw/market/chips 的說明），差別只有均價是估的、歷史較短。

2026-10-31 對照 ToAlpha（只比對、不轉載），10/30 全部 255 檔融資戶損益：
  逐日重播              平均差 0.83、中位數 0.6、九成在 1.5 以內、最大 11.1，相關 0.997
  舊法：股價移動平均    平均差 4.8、中位數 2.6、九成在 13 以內、最大 31.8，相關 0.89
歷史 14 天 24 檔大型股：平均差 0.3～2.2。差最多的冠西電 -11.1（損益 +171%，大漲股基期效果）。
買賣先後、均價算法試過六種組合，差距都在 0.1 以內，所以沒有再調。
data/_margin_hist/ 是更早回補的淨額，現在沒有程式讀。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OHLC = ROOT / "data" / "_ohlc"
FLOW = ROOT / "data" / "_margin_flow"
OFFICIAL = ROOT / "data" / "_mkt" / "margin"
LOAN = 0.6             # 融資成數
CALL = 130.0           # 追繳線


def _replay(on_day=None) -> tuple:
    """回傳 (最新日期, {代號: 未校正成本}, {代號: 餘額}, {代號: 't'|'o'}, {代號: 最新收盤})。
    on_day(日期, cost, qty, mk, last)：每重播完一天叫一次（2026-11-07 每天的維持率，history() 用）"""
    cost, qty, last, mk = {}, {}, {}, {}
    day = None
    for f in sorted(FLOW.glob("20??-??-??.json")):
        pf = OHLC / f.name
        if not pf.exists():
            continue
        day = f.stem
        px = json.loads(pf.read_text(encoding="utf-8"))
        F = json.loads(f.read_text(encoding="utf-8"))
        for m in ("t", "o"):
            for s, (buy, _sell, _repay, bal) in F[m].items():
                mk[s] = m
                x = px.get(s)
                if x:
                    _o, h, l, c = x[:4]
                    if last.get(s) and s in cost:
                        j = c / last[s]
                        if j < 0.87 or j > 1.13:
                            cost[s] *= j
                    last[s] = c
                    p = (h + l + c + c) / 4
                else:
                    p = last.get(s)
                if p is None:
                    continue
                q = qty.get(s, 0)
                if s not in cost or q <= 0:
                    cost[s] = p
                    if s not in qty and bal > 0:
                        qty[s] = bal
                        continue
                    q = 0
                if q + buy > 0:
                    cost[s] = (cost[s] * q + p * buy) / (q + buy)
                qty[s] = bal
        if on_day:
            on_day(day, cost, qty, mk, last)
    return day, cost, qty, mk, last


def _calib(cost, qty, mk, last, o) -> dict:
    """校正到官方融資金額 → {代號: (成本, 維持率, 距追繳, 損益, 餘額)}"""
    S = {}
    for m, key in (("t", "tw"), ("o", "otc")):
        ids = [s for s in cost if mk.get(s) == m and qty.get(s, 0) > 0 and last.get(s)]
        if not ids or not o.get(key):
            continue
        raw = sum(qty[s] * last[s] for s in ids) / sum(qty[s] * cost[s] * LOAN for s in ids) * 100
        k = o[key] / raw
        for s in ids:
            c, p = cost[s] / k, last[s]
            keep = p / (c * LOAN) * 100
            S[s] = (c, keep, (1 - CALL / keep) * 100, (p / c - 1) * 100, int(qty[s]))
    return S


def history(n: int = 60) -> dict:
    """最近 n 個交易日、每天一份（2026-11-07 使用者：所有頁面跟著頁首日期）：
    {日期: {"s": {代號: [維持率, 距追繳, 融資餘額張]}（整數）, "m": 全市場自算, "k": 官方}}。
    官方融資金額用那天（含）以前最近一份校正。"""
    of = sorted(OFFICIAL.glob("20??-??-??.json"))
    if not of:
        return {}
    days = sorted(f.stem for f in FLOW.glob("20??-??-??.json") if (OHLC / f.name).exists())[-n:]
    want, out = set(days), {}
    try:
        kp = json.loads((OFFICIAL.parent / "keep.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kp = {}

    def snap(day, cost, qty, mk, last):
        if day not in want:
            return
        fs = [f for f in of if f.stem <= day]
        if not fs:
            return
        o = json.loads(fs[-1].read_text(encoding="utf-8"))
        S = _calib(cost, qty, mk, last, o)
        official = (o["tw"] * o["tw_amt"] + o["otc"] * o["otc_amt"]) / (o["tw_amt"] + o["otc_amt"])
        k = kp.get(fs[-1].stem)
        out[day] = {"s": {s: [round(v[1]), round(v[2]), v[4]] for s, v in S.items()}, "m": round(official, 1), "k": k[0] if k else None}
    _replay(snap)
    return out


def latest() -> dict:
    """{"d": 日期, "s": {代號: [推估成本, 推估維持率%, 距追繳%, 融資戶損益%, 融資餘額張]}, "m": 全市場官方維持率}。"""
    of = sorted(OFFICIAL.glob("20??-??-??.json"))
    if not of:
        return {}
    day, cost, qty, mk, last = _replay()
    if not day:
        return {}
    # 當天融資金額還沒出來就用最近一天
    o = json.loads(of[-1].read_text(encoding="utf-8"))
    S = {}
    for m, key in (("t", "tw"), ("o", "otc")):
        ids = [s for s in cost if mk.get(s) == m and qty.get(s, 0) > 0 and last.get(s)]
        if not ids:
            continue
        raw = sum(qty[s] * last[s] for s in ids) / sum(qty[s] * cost[s] * LOAN for s in ids) * 100
        k = o[key] / raw
        for s in ids:
            c, p = cost[s] / k, last[s]
            keep = p / (c * LOAN) * 100
            S[s] = [round(c, 2), round(keep, 1), round((1 - CALL / keep) * 100, 1), round((p / c - 1) * 100, 1), int(qty[s])]
    official = (o["tw"] * o["tw_amt"] + o["otc"] * o["otc_amt"]) / (o["tw_amt"] + o["otc_amt"])
    # 2026-11-05：證交所儀表板有那天的全市場擔保維持率就顯示官方的（k），沒有才顯示自算的 m
    try:
        kp = json.loads((OFFICIAL.parent / "keep.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kp = {}
    k = kp.get(of[-1].stem)
    return {"d": day, "s": S, "m": round(official, 1), "k": k[0] if k else None}


if __name__ == "__main__":
    r = latest()
    print(r["d"], "全市場", r["m"], len(r["s"]), "檔；低於 130%：", sum(v[1] < CALL for v in r["s"].values()))
