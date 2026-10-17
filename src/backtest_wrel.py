# -*- coding: utf-8 -*-
"""權證/現股 前 N 名的「看起來有效」到底穩不穩。

backtest_flow.py 裡 12 個檢驗只有這一組 t>2（r1 約 3.2、r1x 約 2.4）。
12 次裡冒出 1 組 t>2 本來就不稀奇，所以要拷問它，不能直接採用：

  1. 流動性底線：比值的分母是現股成交值，分母很小的冷門股會被排到最前面
  2. 中位數 / 勝率：平均數會被少數幾天、少數幾檔拉走
  3. 前後半段：兩半都要有
  4. 集中度：是不是同幾檔股票天天進榜（t 值被自相關灌水）
  5. 隔天一日 vs 持有 5 日（不重疊）
  6. 扣掉交易成本（來回約 0.585%：手續費 0.1425%×2 + 證交稅 0.3%）
"""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
import backtest_flow as B


def main():
    dates, px, amt, flow, mk, wr = B.load()
    use = [d for d in dates if d in wr]
    pos = {d: i for i, d in enumerate(dates)}

    def exret(sid, d0, d1):
        a, b = px.get(sid, {}).get(d0), px.get(sid, {}).get(d1)
        if not a or not b:
            return None
        return (b / a - 1) - (mk[d1] / mk[d0] - 1)

    def run(N, floor, hold):
        """每天取 Wrel 前 N（現股成交值 >= floor 元），t+1 收盤進、t+1+hold 收盤出。
        回傳 [(日期, 當日組合超額, [標的...])]"""
        out = []
        for d in use:
            i = pos[d]
            if i + 1 + hold >= len(dates):
                continue
            d1, d2 = dates[i + 1], dates[i + 1 + hold]
            rows = []
            for sid, ar in amt.items():
                if d not in ar or ar[d] < floor:
                    continue
                w = wr[d].get(sid)
                if not w:
                    continue
                W = w[0] + w[1]
                if W <= 0:
                    continue
                rows.append((W / ar[d], sid))
            if len(rows) < 100:
                continue
            rows.sort(reverse=True)
            base = [exret(s, d1, d2) for _, s in rows]
            base = [x for x in base if x is not None]
            top = []
            for _, s in rows[:N]:
                r = exret(s, d1, d2)
                if r is not None:
                    top.append((s, r))
            if len(top) < max(2, N // 2):
                continue
            out.append((d, float(np.mean([r for _, r in top]) - np.mean(base)), [s for s, _ in top]))
        return out

    def ts(x):
        x = np.array(x)
        if len(x) < 5:
            return float("nan")
        return x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))

    print("權證/現股 前 N 名（超額＝扣加權指數，再扣「同樣流動性門檻下全體」的平均）")
    print("floor＝現股成交值下限；hold＝持有天數（t+1 收盤進場）\n")
    print(f"{'N':>3} {'floor':>6} {'hold':>4} {'天數':>4} {'平均':>8} {'t':>6} {'中位數':>8} {'勝率':>6}"
          f" {'前半':>8} {'後半':>8} {'不重疊t':>8} {'不同標的':>7} {'扣成本':>8}")
    for hold in (1, 5):
        for floor in (0, 5e7, 1e8, 3e8):
            for N in (5, 10, 20):
                res = run(N, floor, hold)
                if not res:
                    continue
                v = [x[1] for x in res]
                h = len(v) // 2
                nonov = v[::hold] if hold > 1 else v[::2]
                names = set(s for r in res for s in r[2])
                cost = 0.00585
                # 持有 hold 天的組合報酬已含在 v 裡；每天都換一批的話成本是每天一次
                # （這裡 v 每天一筆，持有期重疊，成本照「一次來回」扣即可近似單筆）
                print(f"{N:>3} {floor/1e8:>5.1f}億 {hold:>4} {len(v):>4} "
                      f"{np.mean(v)*100:>+7.2f}% {ts(v):>+6.1f} {np.median(v)*100:>+7.2f}% "
                      f"{np.mean([x > 0 for x in v])*100:>5.0f}% "
                      f"{np.mean(v[:h])*100:>+7.2f}% {np.mean(v[h:])*100:>+7.2f}% "
                      f"{ts(nonov):>+8.1f} {len(names):>7} {(np.mean(v)-cost)*100:>+7.2f}%")
        print()

    # 集中度：N=10, floor=1億, hold=1，哪些標的最常進榜、各貢獻多少
    res = run(10, 1e8, 1)
    cnt = {}
    for _, _, ss in res:
        for s in ss:
            cnt[s] = cnt.get(s, 0) + 1
    top = sorted(cnt.items(), key=lambda x: -x[1])[:10]
    print("N=10, floor=1億 最常進榜（標的:天數）:", "  ".join(f"{s}:{c}" for s, c in top))
    print(f"共 {len(res)} 天，不同標的 {len(cnt)} 檔，進榜次數合計 {sum(cnt.values())}")


main()
