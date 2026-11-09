# -*- coding: utf-8 -*-
"""趨勢小標籤（2026-10-24 使用者：跟短線籌碼一樣的小標籤，不點進去就知道是多頭、空頭還是盤整，加幾個快速判斷）。

規則來源：朱家泓《飆股在線等》——跟使用者的 TradingView「自用技術」指標同一套。
  趨勢（第 27、30 集）：最近兩個波段高點、兩個波段低點
    多頭＝頭頭高＋底底高；空頭＝頭頭低＋底底低；其餘（頭頭低底底高、頭頭高底底低、一樣高）＝盤整
    【2026-10-27 改】頭／底＝ZigZag：從高點往下掉超過 SWING（2%）那個高點才算一個頭，從低點往上彈超過 2% 那個低點才算一個底；
    收盤跌破前一個底當下就算底底低、突破前一個頭當下就算頭頭高（不等新的頭底確認）；兩個一樣高＝持平→盤整。
    原本是「比前後各 5 天都高（低）」，使用者拿光鼎、南亞、鴻海、仁寶、中鋼、南亞科、友達 7 檔逐一對照，
    舊法 7 檔全錯（例：光鼎 51.7 之後 47、45.8 一路頭頭低又跌破前低，舊法還標多頭），新法 6 檔一致
    （友達是使用者看較大尺度的頭，固定規則難兩全）。使用者的 TradingView 指標仍是前後 5 根，沒有跟著改。
  當天的狀況（只標當天發生的）：
    回後買（第 30 集五字訣）：多頭的回檔、回檔沒破前低、收盤在月線上、紅K收盤站上 5 日線、收盤過昨天最高（量不必要）
                             只標「第一天」：前一天沒有同樣的紅K過昨高
    盤整突破（第 30 集）：盤整中、紅K、放量（5 日均量×1.2，同指標）、收盤突破上頸線（最後兩個高點的連線延伸到今天）
    破5日線（第 30 集出場）：收盤從 5 日線上跌到 5 日線下（2026-11-02 起不再限多頭）
    破前低（第 27 集）：收盤跌破最近一個波段低點（前一天還在上面）
回測見 --backtest（2026-10-24：回後買 120 天，5 天後平均 +0.70% vs 全市場 +0.33%，上漲比例沒有變高）。

輸出給畫面：{日期: {代號: 數字}}，數字＝趨勢（0 無資料 1 多頭 2 空頭 3 盤整）＋ 狀況 bit×4
（4 回後買、8 盤整突破、16 破5日線、32 破前低、64 轉多）。
  轉多（2026-10-27）：多頭（頭頭高＋底底高）但股價在季線下、或季線比 5 天前低 → 畫面顯示「轉多」不顯示「多頭」，篩選也分開。

  python src/trend_tags.py 2330 2026-10-22     # 單檔：印出判斷依據
  python src/trend_tags.py --backtest          # 各狀況出現後 1/3/5 日報酬
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import six  # noqa: E402  共用 data/_ohlc 的讀取

PIVOT_K = 5          # 舊法參數（已不用；留給回測比較）
SWING = 0.02         # ZigZag 反轉幅度：2%
VOL_X = 1.2
BULL, BEAR, RANGE = 1, 2, 3
F_PULLBACK, F_BREAKOUT, F_BREAK5, F_BREAKLOW = 4, 8, 16, 32
F_WEAK = 64          # 轉多：多頭但季線還沒跟上（2026-10-27）
F_VPD = 128          # 量價背離（2026-10-29 使用者：量增價漲之後出現量縮、最高價不過前高，就標＋通知，不做預測）
VPD_UP, VPD_VX, VPD_WIN = 3.0, 2.0, 3   # 量增價漲＝收漲 ≥3%、量 > 前一天、量 ≥ 20 日均 2 倍
VPD_RUN = 40         # 一路創新高最多往回追 40 天


def _vpd_setup(C, V, j):
    """第 j 天是不是「量增價漲」。"""
    if j < 21 or not C[j - 1] or not V[j - 1]:
        return False
    a20 = sum(V[j - 20:j]) / 20
    return (C[j] / C[j - 1] - 1) * 100 >= VPD_UP and V[j] > V[j - 1] and a20 > 0 and V[j] >= VPD_VX * a20


def _vpd(H, C, V, i):
    """第 i 天量價背離：今天量 < 昨天、最高價 ≤ 昨天最高；而且昨天還在一段「量增價漲之後一路創新高」的走勢裡。

    2026-10-29 使用者：「量縮過高當然最強，但總有一天會量縮不過高」——原本只回看 3 天，連續好幾天量縮過高之後
    才出現的那個量縮不過高（真正的出場點）會被漏掉。改成：從昨天往回，只要每天最高價都比前一天高就算同一段走勢，
    這段裡（或昨天本身）有量增價漲就成立。中間只要有一天沒創新高，這段就結束。
    """
    if i < 22 or not (V[i] < V[i - 1] and H[i] <= H[i - 1]):
        return False
    return _vpd_active(H, C, V, i - 1)


def _vpd_active(H, C, V, e):
    """到第 e 天為止，是不是在「量增價漲之後一路創新高」的走勢裡（第 e 天本身是量增價漲也算）。"""
    if _vpd_setup(C, V, e):
        return True
    k = e
    while k > 21 and e - k < VPD_RUN and H[k] > H[k - 1]:      # 第 k 天有創新高 → 往前一天看
        k -= 1
        if _vpd_setup(C, V, k):
            return True
    return False


def _pivots_all(H, L, th=SWING):
    """全部頭／底：[(位置, 價, 確認位置)]。ZigZag：從極值反轉超過 th 才確認；確認位置＝反轉那一根。
    同一根 K 棒先看有沒有創新極值，創了就不同時算反轉（不知道盤中先後）。最後一段還沒反轉的不算。"""
    hi, lo = [], []
    n = len(H)
    if n < 2:
        return hi, lo
    mode = None
    h, hi_i, l, lo_i = H[0], 0, L[0], 0
    ext, ext_i = None, None
    for i in range(1, n):
        if mode is None:
            if H[i] > h:
                h, hi_i = H[i], i
            if L[i] < l:
                l, lo_i = L[i], i
            if hi_i > lo_i and h >= l * (1 + th):
                lo.append((lo_i, l, i)); mode, ext, ext_i = "up", h, hi_i
            elif lo_i > hi_i and l <= h * (1 - th):
                hi.append((hi_i, h, i)); mode, ext, ext_i = "dn", l, lo_i
        elif mode == "up":
            if H[i] > ext:
                ext, ext_i = H[i], i
            elif L[i] <= ext * (1 - th):
                hi.append((ext_i, ext, i)); mode, ext, ext_i = "dn", L[i], i
        else:
            if L[i] < ext:
                ext, ext_i = L[i], i
            elif H[i] >= ext * (1 + th):
                lo.append((ext_i, ext, i)); mode, ext, ext_i = "up", H[i], i
    return hi, lo


def _ma(c, i, n):
    return sum(c[i - n + 1:i + 1]) / n if i + 1 >= n else None


def series_tags(dd, O, H, L, C, V, want: set) -> dict:
    """一檔股票：{日期: 數字}（只算 want 裡的日期）。"""
    hiA, loA = _pivots_all(H, L)
    out = {}
    for i, d in enumerate(dd):
        if d not in want or i < 60:
            continue
        hi = [x for x in hiA if x[2] <= i]
        lo = [x for x in loA if x[2] <= i]
        if len(hi) < 2 or len(lo) < 2:
            continue
        (_, h1, _), (hix, h2, _) = hi[-2], hi[-1]
        (_, l1, _), (lix, l2, _) = lo[-2], lo[-1]
        # 收盤突破前頭＝頭頭高、跌破前底＝底底低，當下就算（2026-10-27 使用者）；一樣高＝持平
        hu = h2 > h1 or C[i] > h2
        hd = h2 < h1 and not C[i] > h2
        ld = l2 < l1 or C[i] < l2
        lu = l2 > l1 and not C[i] < l2
        if hu and lu:
            tr = BULL
        elif hd and ld:
            tr = BEAR
        else:
            tr = RANGE
        f = 0
        # 轉多（2026-10-27 使用者看英業達：頭頭高底底高沒錯，但季線還在下彎、股價剛好卡在季線上，「不太漂亮」）
        # 多頭裡 股價在季線下 或 季線比 5 天前低 → 標轉多（趨勢仍是多頭，回後買等判斷照舊）
        # 2026-10-28 拿掉（使用者看回測後決定合併回多頭）：兩年回測 20 天後上漲比例 多頭 43.7%／轉多 44.5%，分不出差別；
        # 多頭平均 +1.97% 較高只是少數大漲股拉的（中位數反而 -1.58%）。程式留著、不再標，F_WEAK 位元保留不重用。
        if False and tr == BULL and i >= 64:
            m60, m60p = _ma(C, i, 60), _ma(C, i - 5, 60)
            if C[i] < m60 or m60 < m60p:
                f |= F_WEAK
        m5, m20 = _ma(C, i, 5), _ma(C, i, 20)
        m5p = _ma(C, i - 1, 5)
        red = C[i] > O[i]
        # 回後買：多頭、最近高點之後有回檔（之後的收盤都沒過那個高點）、回檔低點沒破前低、月線上、紅K站上5MA、過昨高、第一天
        if tr == BULL and i - hix >= 2:
            prior = [x for x in lo if x[0] < hix]
            if prior and min(L[hix + 1:i + 1]) > prior[-1][1] and max(C[hix + 1:i]) < h2 \
                    and C[i] > m20 and red and C[i] > m5 and C[i] > H[i - 1]:
                j = i - 1
                if not (C[j] > O[j] and C[j] > (_ma(C, j, 5) or 0) and C[j] > H[j - 1]):
                    f |= F_PULLBACK
        # 盤整突破：上頸線＝最後兩個高點連線延伸到今天
        if tr == RANGE and red and i >= 6:
            (x1, y1, _), (x2, y2, _) = hi[-2], hi[-1]
            neck = y2 + (y2 - y1) / (x2 - x1) * (i - x2) if x2 != x1 else y2
            vavg = sum(V[i - 5:i]) / 5
            neck_p = y2 + (y2 - y1) / (x2 - x1) * (i - 1 - x2) if x2 != x1 else y2
            if vavg and V[i] >= vavg * VOL_X and C[i] > neck and C[i - 1] <= neck_p:
                f |= F_BREAKOUT
        # 2026-11-02 使用者刪除多頭／空頭趨勢概念 → 破5日線不再限多頭，收盤從 5 日線上跌到線下就標
        if m5p and C[i] < m5 and C[i - 1] >= m5p:
            f |= F_BREAK5
        if C[i] < l2 and C[i - 1] >= l2:
            f |= F_BREAKLOW
        if _vpd(H, C, V, i):
            f |= F_VPD
        out[d] = tr + f
    return out


def compute(dates: list) -> dict:
    ds, ser = six.load(400)
    want = set(dates)
    res = {d: {} for d in dates}
    for sid, (dd, O, H, L, C, V) in ser.items():
        for d, v in series_tags(dd, O, H, L, C, V, want).items():
            res[d][sid] = v
    return res


def explain(sid: str, d: str) -> None:
    ds, ser = six.load(400)
    dd, O, H, L, C, V = ser[sid]
    v = series_tags(dd, O, H, L, C, V, {d}).get(d)
    i = dd.index(d)
    hiA, loA = _pivots_all(H, L)
    hi = [x for x in hiA if x[2] <= i][-2:]
    lo = [x for x in loA if x[2] <= i][-2:]
    print(f"{sid} {d}　收 {C[i]}　波段高 {[(dd[x[0]], x[1]) for x in hi]}　波段低 {[(dd[x[0]], x[1]) for x in lo]}")
    if v is None:
        print("資料不足")
        return
    print("趨勢", {1: "多頭", 2: "空頭", 3: "盤整"}[v & 3],
          "狀況", [n for b, n in ((4, "回後買"), (8, "盤整突破"), (16, "破5日線"), (32, "破前低")) if v & b])


def backtest(last: int = 120) -> None:
    ds, ser = six.load(400)
    test = ds[-last - 5:-5]
    want = set(test)
    idx = {d: k for k, d in enumerate(ds)}
    rows = []
    for sid, (dd, O, H, L, C, V) in ser.items():
        if sid[0] == "0":
            continue
        tags = series_tags(dd, O, H, L, C, V, want)
        pos = {d: k for k, d in enumerate(dd)}
        for d, v in tags.items():
            i = pos[d]
            fw = {}
            for h in (1, 3, 5):
                if i + h < len(C) and idx.get(dd[i + h]) == idx[d] + h:
                    fw[h] = (C[i + h] / C[i] - 1) * 100
            if fw:
                rows.append((v, fw))

    def stat(sub, lab):
        s = f"  {lab:8s} {len(sub):7d} 筆"
        for h in (1, 3, 5):
            vv = [x[1][h] for x in sub if h in x[1]]
            if vv:
                s += f"｜T+{h} {sum(vv) / len(vv):+5.2f}% 漲 {100 * sum(a > 0 for a in vv) / len(vv):3.0f}%"
        print(s)
    print(f"回測 {test[0]}～{test[-1]}（{len(test)} 天）")
    stat(rows, "全部")
    for b, n in ((1, "多頭"), (2, "空頭"), (3, "盤整")):
        stat([x for x in rows if x[0] & 3 == b], n)
    for b, n in ((4, "回後買"), (8, "盤整突破"), (16, "破5日線"), (32, "破前低")):
        stat([x for x in rows if x[0] & b], n)


def main(argv=None) -> int:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    if "--backtest" in argv:
        backtest()
    elif len(argv) >= 2:
        explain(argv[0], argv[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
