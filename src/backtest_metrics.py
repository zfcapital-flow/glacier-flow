#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
板塊指標的煙霧測試 —— 這些欄位到底有沒有預測力
=================================================
2026-10-03 加了一批板塊層的指標（集中度／廣度／融資5日／相對大盤／法人5日），
全部沒有驗證過。這支就是去驗證它們。

**先講清楚這個測試能回答什麼、不能回答什麼**

能回答：「有沒有明顯的反訊號」——例如萬一集中度低的板塊後續反而比較差，
        那這一欄不只沒用，還會誤導，應該拿掉。
不能回答：「這個指標有沒有用」。法人資料只有 65 天，扣掉 5 日窗口與持有期，
        實際只剩約 50 個**獨立的交易日**。同一天的 74 個板塊高度相關
        （共同的大盤因子），所以觀測數看起來有三千多筆是假的，
        有效樣本是天數，不是板塊天數。50 天測不出東西。

**方法**

每個交易日，對每個板塊算指標，再算未來 HOLD 天的等權報酬，
然後**減去當天所有板塊的橫斷面平均**。這一步是關鍵：
不減掉的話，測出來的只是「那段期間大盤漲不漲」，跟指標完全無關。

分組看平均超額報酬，另外算每日的 Spearman 等級相關（IC）：
IC 的平均值除以標準差再乘 sqrt(天數)，大致是個 t 值。
|t| < 2 基本上就是雜訊。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import selfbuilt  # noqa: E402
import twse        # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
YI = 1e8
HOLD = 5          # 持有天數
MIN_N = 3         # 成分股太少的板塊不納入（比值會亂跳）


def log(m):
    print(m, flush=True)


def spearman(xs, ys):
    """等級相關。資料量小、又有極端值（集中度 340%），用等級比用原值穩。"""
    n = len(xs)
    if n < 5:
        return None

    def rank(v):
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx, ry = rank(xs), rank(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    dx = sum((rx[i] - mx) ** 2 for i in range(n)) ** 0.5
    dy = sum((ry[i] - my) ** 2 for i in range(n)) ** 0.5
    return num / (dx * dy) if dx and dy else None


def main():
    days = selfbuilt.load_days()
    margin = selfbuilt.load_margin()
    idx_all = selfbuilt.load_index()
    gindex = json.loads((ROOT / "data" / "_glacier" / "index.json").read_text(encoding="utf-8"))
    gstocks = gindex.get("stocks", {})
    dates = sorted(days)
    log(f"快取 {len(dates)} 個交易日：{dates[0]} ~ {dates[-1]}")

    # 指標 -> {日期: [(板塊, 指標值, 未來超額報酬)]}
    recs = {k: [] for k in ("集中度", "廣度", "融資5日", "相對大盤", "法人5日")}
    used_days = 0

    for i in range(5, len(dates) - HOLD):
        d = dates[i]
        fwd_date = dates[i + HOLD]
        cur, fwd = days[d], days[fwd_date]
        w5 = dates[i - 4:i + 1]            # 含當日共 5 個交易日
        base5 = dates[i - 5]               # 5 個交易日前，算報酬與融資變化的基準

        # 大盤同期
        a = (idx_all.get(base5) or {}).get("close")
        b = (idx_all.get(d) or {}).get("close")
        mkt5 = (b / a - 1) * 100 if a and b else None

        buckets = {}
        for sid, r in cur.items():
            meta = gstocks.get(sid)
            if not meta or meta.get("m") != "tw":
                continue
            name, _ = selfbuilt.sector_of(meta)
            buckets.setdefault(name, []).append(sid)

        rows = []
        for name, sids in buckets.items():
            if len(sids) < MIN_N:
                continue
            n5s, pos, c5s, mgv, fwds = [], 0, [], 0.0, []
            for sid in sids:
                v = 0.0
                for dd in w5:
                    rr = days[dd].get(sid)
                    if rr:
                        v += rr[3] * rr[4] / YI
                n5s.append(v)
                if (cur.get(sid) or [0, 0, 0, 0])[3] > 0:
                    pos += 1
                # 5 日股價報酬
                old = days[base5].get(sid)
                if old and old[4] and cur[sid][4]:
                    c5s.append((cur[sid][4] / old[4] - 1) * 100)
                # 融資 5 日變化（張 -> 億）
                m0 = (margin.get(d) or {}).get(sid)
                mp = (margin.get(base5) or {}).get(sid)
                if m0 and mp and cur[sid][4]:
                    mgv += (m0[0] - mp[0]) * 1000 * cur[sid][4] / YI
                # 未來報酬
                f = fwd.get(sid)
                if f and f[4] and cur[sid][4]:
                    fwds.append((f[4] / cur[sid][4] - 1) * 100)
            if not fwds or not c5s:
                continue
            n5 = sum(n5s)
            top = max(n5s)
            rows.append({
                "name": name,
                "集中度": (round(top / n5 * 100) if n5 > 1 and top > 0 else None),
                "廣度": pos / len(sids) * 100,
                "融資5日": round(mgv, 2),
                "相對大盤": (round(sum(c5s) / len(c5s) - mkt5, 2) if mkt5 is not None else None),
                "法人5日": round(n5, 2),
                "fwd": sum(fwds) / len(fwds),
            })
        if len(rows) < 20:
            continue
        used_days += 1
        mean_fwd = sum(r["fwd"] for r in rows) / len(rows)   # 當天橫斷面平均 = 基準
        for k in recs:
            pairs = [(r[k], r["fwd"] - mean_fwd) for r in rows if r[k] is not None]
            if len(pairs) >= 10:
                recs[k].append(pairs)

    log(f"實際納入 {used_days} 個交易日，持有 {HOLD} 天，基準＝當天所有板塊的平均報酬\n")

    for k, per_day in recs.items():
        if not per_day:
            continue
        flat = [p for day in per_day for p in day]
        flat.sort(key=lambda t: t[0])
        n = len(flat)
        q = n // 5
        log(f"── {k} ──  板塊·日 {n} 筆 / {len(per_day)} 天")
        for qi, label in enumerate(["最低 20%", "次低", "中間", "次高", "最高 20%"]):
            seg = flat[qi * q:(qi + 1) * q] if qi < 4 else flat[4 * q:]
            if not seg:
                continue
            avg = sum(x[1] for x in seg) / len(seg)
            win = sum(1 for x in seg if x[1] > 0) / len(seg) * 100
            lo, hi = seg[0][0], seg[-1][0]
            log(f"   {label:<9} 指標 {lo:>8.1f} ~ {hi:>8.1f}　"
                f"未來{HOLD}日超額 {avg:+.3f}%　贏過平均 {win:.0f}%")
        ics = [spearman([p[0] for p in day], [p[1] for p in day]) for day in per_day]
        ics = [x for x in ics if x is not None]
        if len(ics) > 5:
            m = sum(ics) / len(ics)
            sd = (sum((x - m) ** 2 for x in ics) / (len(ics) - 1)) ** 0.5
            t = m / sd * (len(ics) ** 0.5) if sd else 0
            log(f"   每日 IC 平均 {m:+.3f}　t 值 {t:+.2f}　"
                f"{'→ 與雜訊無法區分' if abs(t) < 2 else '→ 達統計顯著（但樣本仍太短）'}")
        log("")


if __name__ == "__main__":
    main()
