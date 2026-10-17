# -*- coding: utf-8 -*-
"""「大戶買什麼（成交值）」與「權證買什麼」有沒有預測力。

**不是要證明它有用，是要看它有沒有。** 這個專案做過好幾次這種檢驗
（見規格 §14、§15），多數「看起來合理的訊號」測出來沒有優勢。
這份回測的結論可能是「沒有」，那就不放進頁面。

── 設計 ────────────────────────────────────────────
特徵（在日期 t 收盤後就知道）：
  amt      標的當日成交值
  W        該標的所有權證當日成交值（認購＋認售）
  Wrel     W ÷ 標的成交值——權證相對於現股的熱度
  call%    認購佔權證成交值的比例（>50% ＝ 偏多押注）
  fl       法人當日買賣超金額 ÷ 成交值

結果（都扣掉加權指數，所以是超額報酬）：
  r1   t 收盤 → t+1 收盤       最理想的情況，實際上買不到 t 收盤
  r1x  t+1 收盤 → t+2 收盤     **可執行**：看完 t 的資料，隔天收盤進、再隔天收盤出
                              （沒有開盤價，這是最接近「隔天進場」的代理）

三種檢驗：
  1. 每日橫斷面 Spearman 等級相關（IC），取平均與 t 值
  2. 每日前 5 / 前 10 名 與「全體」的平均超額報酬差，取平均與 t 值
  3. 成交值前 10 名中，法人買超 vs 賣超 兩組的差

**樣本只有約 50 個交易日、一個市況（多頭、傳產金融輪動）**。t 值要看，但
不要把它當成能外推的結論——這份回測的功能是「排除明顯沒有的東西」，
不是「確認有用」。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent.parent / "data"


def load():
    px, amt, flow, mk = {}, {}, {}, {}
    dates = []
    for p in sorted((BASE / "_twse").glob("2*.json")):
        d = p.stem
        j = json.loads(p.read_text(encoding="utf-8"))
        ix = j.get("index")
        c = ix.get("close") if isinstance(ix, dict) else ix
        if not c:
            continue
        dates.append(d)
        mk[d] = float(c)
        for sid, v in j["stocks"].items():
            if len(v) > 7 and v[4] and v[7] and v[3] is not None:
                px.setdefault(sid, {})[d] = float(v[4])
                amt.setdefault(sid, {})[d] = float(v[7])             # 元
                flow.setdefault(sid, {})[d] = float(v[3]) * float(v[4])  # 法人買賣超金額（元）
    wr = {}
    for p in sorted((BASE / "_warrant").glob("2*.json")):
        wr[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    return dates, px, amt, flow, mk, wr


def spearman(a, b):
    if len(a) < 20:
        return None
    ra = np.argsort(np.argsort(a)).astype(float)
    rb = np.argsort(np.argsort(b)).astype(float)
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def tstat(x):
    x = np.array([v for v in x if v is not None and np.isfinite(v)])
    if len(x) < 8:
        return None, None, len(x)
    m, sd = x.mean(), x.std(ddof=1)
    return float(m), float(m / (sd / np.sqrt(len(x)))) if sd > 0 else None, len(x)


def main() -> None:
    dates, px, amt, flow, mk, wr = load()
    use = [d for d in dates if d in wr]
    if len(use) < 15:
        print(f"權證資料只有 {len(use)} 天，不夠回測。")
        return
    pos = {d: i for i, d in enumerate(dates)}

    def exret(sid, d0, d1):
        a, b = px.get(sid, {}).get(d0), px.get(sid, {}).get(d1)
        if not a or not b or d0 not in mk or d1 not in mk:
            return None
        return (b / a - 1) - (mk[d1] / mk[d0] - 1)

    def fwd(d, k):
        i = pos[d] + k
        return dates[i] if i < len(dates) else None

    feats = ["W", "Wrel", "call%", "amt", "fl"]
    ic = {(f, r): [] for f in feats for r in ("r1", "r1x")}
    spr = {(f, n, r): [] for f in ("W", "Wrel", "amt") for n in (5, 10) for r in ("r1", "r1x")}
    amt_flow = {r: {"買": [], "賣": [], "差": []} for r in ("r1", "r1x")}
    ncross = []

    for d in use:
        d1, d2 = fwd(d, 1), fwd(d, 2)
        if not d1:
            continue
        rows = []
        for sid, ar in amt.items():
            if d not in ar:
                continue
            w = wr[d].get(sid)
            W = (w[0] + w[1]) if w else 0.0
            rows.append({
                "sid": sid, "amt": ar[d], "W": W,
                "Wrel": W / ar[d] if ar[d] > 0 else 0.0,
                "call%": (w[0] / W) if (w and W > 0) else None,
                "fl": flow[sid][d] / ar[d] if ar[d] > 0 else 0.0,
                "r1": exret(sid, d, d1),
                "r1x": exret(sid, d1, d2) if d2 else None,
            })
        rows = [r for r in rows if r["r1"] is not None]
        ncross.append(len(rows))
        for r in ("r1", "r1x"):
            sub = [x for x in rows if x[r] is not None]
            if len(sub) < 50:
                continue
            allm = np.mean([x[r] for x in sub])
            for f in feats:
                s2 = [x for x in sub if x[f] is not None]
                # 權證類特徵只在「有權證」的股票上比：沒權證的股票不是 0，是不適用
                if f in ("W", "Wrel", "call%"):
                    s2 = [x for x in s2 if x["W"] > 0]
                v = spearman([x[f] for x in s2], [x[r] for x in s2])
                if v is not None:
                    ic[(f, r)].append(v)
            for f in ("W", "Wrel", "amt"):
                ss = sorted(sub, key=lambda x: -x[f])
                for n in (5, 10):
                    top = [x[r] for x in ss[:n]]
                    spr[(f, n, r)].append(float(np.mean(top) - allm))
            top10 = sorted(sub, key=lambda x: -x["amt"])[:10]
            b = [x[r] for x in top10 if x["fl"] > 0]
            s_ = [x[r] for x in top10 if x["fl"] < 0]
            if len(b) >= 2 and len(s_) >= 2:
                amt_flow[r]["買"].append(float(np.mean(b)))
                amt_flow[r]["賣"].append(float(np.mean(s_)))
                amt_flow[r]["差"].append(float(np.mean(b) - np.mean(s_)))

    L = []
    L.append(f"樣本：{len(use)} 個有權證資料的交易日，每天約 {int(np.mean(ncross))} 檔個股")
    L.append("結果都已扣掉加權指數（超額報酬）。r1＝t→t+1（理想）、r1x＝t+1→t+2（可執行）。")
    L.append("")
    L.append("【1】每日橫斷面等級相關 IC（正＝特徵大的隔天比較好）")
    L.append("   特徵        r1：IC 平均 / t 值        r1x：IC 平均 / t 值       天數")
    names = {"W": "權證成交值", "Wrel": "權證/現股", "call%": "認購佔比", "amt": "成交值", "fl": "法人買超佔比"}
    for f in feats:
        a = tstat(ic[(f, "r1")])
        b = tstat(ic[(f, "r1x")])
        fm = lambda m, t: "—" if m is None else f"{m:+.3f} / {t:+.1f}" if t is not None else f"{m:+.3f} / —"
        L.append(f"   {names[f]:<10} {fm(a[0], a[1]):<24} {fm(b[0], b[1]):<24} {a[2]}")
    L.append("")
    L.append("【2】前 N 名 vs 全體的平均超額報酬差（%，每天算一次再取平均）")
    L.append("   組別                      r1：差 / t 值        r1x：差 / t 值")
    for f in ("W", "Wrel", "amt"):
        for n in (5, 10):
            a = tstat(spr[(f, n, "r1")])
            b = tstat(spr[(f, n, "r1x")])
            fm = lambda m, t: "—" if m is None else f"{m*100:+.2f}% / {t:+.1f}" if t is not None else f"{m*100:+.2f}%"
            L.append(f"   {names[f]}前 {n:<3}            {fm(a[0], a[1]):<20} {fm(b[0], b[1]):<20}")
    L.append("")
    L.append("【3】成交值前 10 名裡，法人買超 vs 法人賣超（大戶在買 vs 換手）")
    for r, lab in (("r1", "r1 "), ("r1x", "r1x")):
        m1, t1, n1 = tstat(amt_flow[r]["買"])
        m2, t2, n2 = tstat(amt_flow[r]["賣"])
        md, td, nd = tstat(amt_flow[r]["差"])
        if m1 is None:
            L.append(f"   {lab}  樣本不足")
            continue
        L.append(f"   {lab}  法人買 {m1*100:+.2f}%　法人賣 {m2*100:+.2f}%　買－賣 "
                 f"{md*100:+.2f}%（t={td:+.1f}，{nd} 天）")
    L.append("")
    L.append("判讀：|t| < 2 視為沒有可辨識的差異；r1 有、r1x 沒有，代表優勢只存在於")
    L.append("「收盤前就得買」的那一天，實際上拿不到。")
    txt = "\n".join(L)
    print(txt)
    out = BASE.parent / "docs" / "回測-成交值與權證.txt"
    out.parent.mkdir(exist_ok=True)
    out.write_text(txt + "\n", encoding="utf-8")
    print(f"\n-> {out}")


if __name__ == "__main__":
    main()
