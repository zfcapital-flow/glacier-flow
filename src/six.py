# -*- coding: utf-8 -*-
"""朱家泓「進場前六問」（飆股在線等 第 29 集）的程式化判斷（2026-10-24 本機試做）。

六問有順序，指標放最後：
  1 趨勢  最近兩個波段高點、兩個波段低點：頭頭高＋底底高
  2 位置  剛起漲：(a) 拉回後再上漲（拉回沒跌破前低、今天收盤過昨高）或 (b) 盤整突破
  3 均線  5／10／20／60 日線多頭排列，收盤在所有均線之上
  4 價量  今天量 ≥ 昨天的 2 倍（影片說「約昨天的一倍以上」）
  5 紅K   收紅（收 > 開）＋站上 5 日線＋收盤 > 昨天最高
  6 指標  KD(9,3,3) 黃金交叉，或 MACD(12,26,9) 紅柱延長（只是配合）
老師說五項約八成、六項約九成——**沒驗證過**，回測見 --backtest。

第 2 題本來就帶判斷，下面的門檻（PIVOT_K、BOX_DAYS、BOX_RANGE）是我定的近似，回測後再調。
資料：data/_ohlc/<日>.json（ohlc.py）。

  python src/six.py 2330 2026-10-22     # 單檔單日，印出每題依據
  python src/six.py --backtest          # 回測：分數 vs 之後 1/3/5 日報酬
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OHLC = ROOT / "data" / "_ohlc"

PIVOT_K = 3          # 波段高（低）點：比前後各 K 天都高（低）
BOX_DAYS = 20        # 盤整突破：前 N 天
BOX_RANGE = 0.15     # 盤整：前 N 天最高／最低 − 1 ≤ 15%
VOL_X = 2.0          # 放量：今天量 ≥ 昨天 × 2
MIN_LOTS = 200       # 成交量太小（< 200 張）不判斷第 4 題，避免 10 張變 25 張就算放量

_CACHE: dict = {}


def load(ndays: int = 120):
    """{代號: (日期 list, O, H, L, C, V)}，日期由舊到新。"""
    key = ndays
    if key in _CACHE:
        return _CACHE[key]
    ds = sorted(p.stem for p in OHLC.glob("20??-??-??.json"))[-ndays:]
    ser: dict = {}
    for d in ds:
        rec = json.loads((OHLC / f"{d}.json").read_text(encoding="utf-8"))
        for sid, (o, h, l, c, v) in rec.items():
            s = ser.setdefault(sid, ([], [], [], [], [], []))
            s[0].append(d); s[1].append(o); s[2].append(h); s[3].append(l); s[4].append(c); s[5].append(v)
    _CACHE[key] = (ds, ser)
    return _CACHE[key]


def _ma(c, i, n):
    return sum(c[i - n + 1:i + 1]) / n if i + 1 >= n else None


def _ema_series(x, n):
    out, k, e = [], 2 / (n + 1), None
    for v in x:
        e = v if e is None else e + k * (v - e)
        out.append(e)
    return out


def _pivots(h, l, end):
    """end（含）以前、已經確認的波段高低點（右邊要有 K 天才算確認）。回傳 [(i, 價)]。"""
    K = PIVOT_K
    hi, lo = [], []
    for i in range(K, end - K + 1):
        if h[i] >= max(h[i - K:i]) and h[i] > max(h[i + 1:i + K + 1]):
            hi.append((i, h[i]))
        if l[i] <= min(l[i - K:i]) and l[i] < min(l[i + 1:i + K + 1]):
            lo.append((i, l[i]))
    return hi, lo


def check(sid: str, d: str, ser=None) -> dict | None:
    """回傳 {"q": [6 個 True/False/None], "n": 符合題數, "why": [6 段說明]}；資料不足回 None。"""
    if ser is None:
        ser = load()[1]
    s = ser.get(sid)
    if not s or d not in s[0]:
        return None
    dates, O, H, L, C, V = s
    i = dates.index(d)
    if i < 60:
        return None
    q, why = [None] * 6, [""] * 6

    # 1 趨勢
    hi, lo = _pivots(H, L, i)
    if len(hi) >= 2 and len(lo) >= 2:
        (_, h1), (_, h2) = hi[-2], hi[-1]
        (_, l1), (_, l2) = lo[-2], lo[-1]
        q[0] = h2 > h1 and l2 > l1
        why[0] = f"高 {h1:g}→{h2:g}、低 {l1:g}→{l2:g}"
    else:
        why[0] = "波段高低點不足"

    # 2 位置
    a = b = False
    if len(lo) >= 2 and hi:
        last_hi_i = hi[-1][0]
        pull = lo[-1][0] > last_hi_i                      # 最近一個波段低點在最近一個高點之後＝有拉回
        hold = lo[-1][1] > lo[-2][1]                      # 拉回沒跌破前低
        a = pull and hold and C[i] > H[i - 1]
    box_h, box_l = max(H[i - BOX_DAYS:i]), min(L[i - BOX_DAYS:i])
    b = box_h / box_l - 1 <= BOX_RANGE and C[i] > box_h
    q[1] = a or b
    why[1] = ("拉回後上漲" if a else "") + ("、" if a and b else "") + (f"盤整突破（前 {BOX_DAYS} 日高 {box_h:g}）" if b else "") \
        or f"非起漲（前 {BOX_DAYS} 日區間 {box_l:g}～{box_h:g}）"

    # 3 均線
    m5, m10, m20, m60 = (_ma(C, i, n) for n in (5, 10, 20, 60))
    q[2] = m5 > m10 > m20 > m60 and C[i] > max(m5, m10, m20, m60)
    why[2] = f"5日 {m5:.1f}／10日 {m10:.1f}／20日 {m20:.1f}／60日 {m60:.1f}"

    # 4 價量
    if V[i] < MIN_LOTS or not V[i - 1]:
        q[3] = None
        why[3] = f"量 {V[i]:,} 張（太小不判斷）"
    else:
        q[3] = V[i] >= V[i - 1] * VOL_X
        why[3] = f"今 {V[i]:,} 張／昨 {V[i - 1]:,} 張（{V[i] / V[i - 1]:.1f} 倍）"

    # 5 紅K
    q[4] = C[i] > O[i] and C[i] > m5 and C[i] > H[i - 1]
    why[4] = f"開 {O[i]:g} 收 {C[i]:g}、昨高 {H[i - 1]:g}"

    # 6 指標
    k = dd = 50.0
    ks, ds_ = [], []
    for j in range(len(C[:i + 1])):
        lo9, hi9 = min(L[max(0, j - 8):j + 1]), max(H[max(0, j - 8):j + 1])
        rsv = (C[j] - lo9) / (hi9 - lo9) * 100 if hi9 > lo9 else 50
        k = k * 2 / 3 + rsv / 3
        dd = dd * 2 / 3 + k / 3
        ks.append(k); ds_.append(dd)
    kd_x = ks[-1] > ds_[-1] and ks[-2] <= ds_[-2]
    e12, e26 = _ema_series(C[:i + 1], 12), _ema_series(C[:i + 1], 26)
    dif = [x - y for x, y in zip(e12, e26)]
    dea = _ema_series(dif, 9)
    osc = [x - y for x, y in zip(dif, dea)]
    macd_up = osc[-1] > 0 and osc[-1] > osc[-2]
    q[5] = kd_x or macd_up
    why[5] = (f"K {ks[-1]:.0f}／D {ds_[-1]:.0f}" + ("（黃金交叉）" if kd_x else "")
              + f"、MACD 柱 {osc[-1]:+.2f}" + ("（紅柱延長）" if macd_up else ""))
    return {"q": q, "n": sum(1 for x in q if x), "why": why}


def day(d: str, ids=None) -> dict:
    """某一天所有（或指定）股票：{代號: [題目 bitmask, 符合題數]}；畫面用。"""
    ser = load()[1]
    out = {}
    for sid in (ids if ids is not None else ser):
        r = check(sid, d, ser)
        if r:
            out[sid] = [sum(1 << k for k, x in enumerate(r["q"]) if x), r["n"]]
    return out


def backtest(last: int = 60):
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    ds, ser = load()
    picks = {}
    for f in sorted((ROOT / "data" / "_glacier").glob("20??-??.json"))[-4:]:
        for r in json.loads(f.read_text(encoding="utf-8")):
            picks.setdefault(r["d"], set()).add(r["id"])
    test_days = [d for d in ds[-last - 5:-5]]
    rows = []
    for d in test_days:
        i0 = ds.index(d)
        for sid, s in ser.items():
            if d not in s[0]:
                continue
            r = check(sid, d, ser)
            if not r:
                continue
            j = s[0].index(d)
            fw = {}
            for h in (1, 3, 5):
                if j + h < len(s[4]) and s[0][j + h] == ds[i0 + h]:
                    fw[h] = (s[4][j + h] / s[4][j] - 1) * 100
            rows.append((d, sid, r["n"], r["q"], fw, sid in picks.get(d, set())))
    print(f"回測 {test_days[0]}～{test_days[-1]}（{len(test_days)} 天），樣本 {len(rows)} 筆")
    for scope, flt in (("全市場", lambda x: True), ("入選股", lambda x: x[5])):
        print(f"\n== {scope}：符合題數 vs 之後報酬 ==")
        for n in range(7):
            sub = [x for x in rows if flt(x) and x[2] == n]
            if not sub:
                continue
            line = f"  {n} 題  {len(sub):6d} 筆"
            for h in (1, 3, 5):
                v = [x[4][h] for x in sub if h in x[4]]
                if v:
                    line += f"｜T+{h} 平均 {sum(v) / len(v):+5.2f}% 上漲 {100 * sum(a > 0 for a in v) / len(v):3.0f}%"
            print(line)
    print("\n== 每一題單獨（全市場）：符合 vs 不符合的 T+5 平均 ==")
    for k, nm in enumerate(["趨勢", "位置", "均線", "價量", "紅K", "指標"]):
        y = [x[4][5] for x in rows if 5 in x[4] and x[3][k]]
        n_ = [x[4][5] for x in rows if 5 in x[4] and x[3][k] is False]
        if y and n_:
            print(f"  {k + 1} {nm}：符合 {len(y)} 筆 {sum(y) / len(y):+.2f}%｜不符合 {len(n_)} 筆 {sum(n_) / len(n_):+.2f}%")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--backtest" in argv:
        backtest()
        return 0
    if len(argv) >= 2:
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
        r = check(argv[0], argv[1])
        if not r:
            print("資料不足")
            return 1
        for k, nm in enumerate(["趨勢", "位置", "均線", "價量", "紅K", "指標"]):
            print(f"{k + 1} {nm}　{'✔' if r['q'][k] else ('—' if r['q'][k] is None else '✘')}　{r['why'][k]}")
        print(f"符合 {r['n']} / 6")
    return 0


if __name__ == "__main__":
    sys.exit(main())
