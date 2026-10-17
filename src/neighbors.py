# -*- coding: utf-8 -*-
"""每一檔股票「走勢最像的 20 檔」。

**這是候選名單，不是族群認定。**

使用者否決過「用相關性自動貼族群標籤」，理由完全正確：同一天很多檔會因為
各種不同的原因一起漲，一起動 ≠ 同族群。自己的資料就反證過——建榮 5340 的
第一名鄰居是穩懋（太空經濟），完全無關；隴華被投票成「口罩概念股」也是錯的。

但那是在講**誰下結論**。自動貼標是系統下結論（會錯），這裡是系統只負責
「把走勢相近的撈出來」，結論由人下。差別很大：

    建榮 5340 第一次進榜那天，它不屬於任何族群。
    鄰居名單的第 2、3 名是台玻與富喬，兩檔都掛著「電子級玻纖布」——
    一眼就知道它是玻纖布，不用去查公司在做什麼。

這是唯一能在「零事先定義」下運作的東西：全新題材不可能有做好的名單。

── 算法 ──────────────────────────────────────────────
超額報酬相關性：先把大盤漲跌從每檔的日報酬裡扣掉，再算兩兩相關。
**不扣大盤不行**——多頭市場裡什麼都跟什麼相關，建榮的前 15 名會混進
太空經濟、CPO 矽光子、半導體測試介面，全部是「同期都在漲的中小型股」。
扣掉之後台玻與富喬才浮到第 2、3 名。

用對數報酬而不是簡單報酬：兩者在日頻差異很小，但對數可加，缺漏日
（停牌、無成交）接起來不會累積偏差。
"""
from __future__ import annotations

TOP_N = 20          # 每檔留幾個鄰居
MIN_COVER = 0.90    # 價格覆蓋率門檻：缺太多天的不納入，相關性會是雜訊
MIN_CORR = 0.20     # 低於這個就不是「走勢相近」，寧可給少也不要給雜訊


def build(days: dict, idx_all: dict) -> dict:
    """days = {日期: {股號: [...收盤在 index 4...]}}；idx_all = {日期: {close:…}}

    回傳 {股號: [[鄰居股號, 相關性×100 的整數], …]}，由高到低。
    整數是為了省體積：1,724 檔 × 20 個鄰居，小數會讓這一塊大一倍，
    而「0.63 還是 0.634」對判讀沒有任何差別。
    """
    try:
        import numpy as np
    except ImportError:
        print("  [注意] 沒有 numpy，略過鄰居計算（畫面上那一區會是空的）。")
        return {}

    dates = sorted(days)
    n = len(dates)
    if n < 25:
        print(f"  [注意] 只有 {n} 天，不足以算相關性，略過鄰居計算。")
        return {}

    mkt = [(idx_all.get(d) or {}).get("close") for d in dates]
    if sum(1 for x in mkt if x) < n:
        print("  [注意] 大盤指數有缺，無法扣除市場因子，略過鄰居計算。")
        return {}

    px = {}
    for i, d in enumerate(dates):
        for k, v in days[d].items():
            if len(v) > 4 and v[4]:
                px.setdefault(k, {})[i] = v[4]
    px = {k: v for k, v in px.items() if len(v) >= n * MIN_COVER}
    ids = sorted(px)
    if len(ids) < 50:
        print(f"  [注意] 只有 {len(ids)} 檔有足夠價格，略過鄰居計算。")
        return {}

    M = np.full((len(ids), n), np.nan)
    for r, k in enumerate(ids):
        for i, c in px[k].items():
            M[r, i] = c
    R = np.diff(np.log(M), axis=1)
    mr = np.diff(np.log(np.array(mkt, dtype=float)))
    X = R - mr                                   # 超額報酬
    X = np.nan_to_num(X - np.nanmean(X, axis=1, keepdims=True))
    X /= (np.linalg.norm(X, axis=1, keepdims=True) + 1e-12)
    C = X @ X.T                                  # 正規化後內積＝相關係數
    np.fill_diagonal(C, -9)                      # 自己不是自己的鄰居

    out = {}
    for r, k in enumerate(ids):
        row = C[r]
        top = np.argpartition(-row, TOP_N)[:TOP_N]
        top = top[np.argsort(-row[top])]
        lst = [[ids[j], int(round(row[j] * 100))] for j in top if row[j] >= MIN_CORR]
        if lst:
            out[k] = lst
    print(f"  鄰居：{len(out)} 檔　每檔最多 {TOP_N} 個（{n - 1} 日超額報酬相關性）")
    return out


def cohesion(days: dict, idx_all: dict, groups: dict) -> dict:
    """每一組的「黏著度」＝組內兩兩超額報酬相關性的平均。

    **它不是分類，是替分類標註「這一組能不能當族群用」。**
    MoneyDJ 的細產業分類本身是對的（UPS 就是 UPS），但同一組的公司
    客戶與終端景氣可能完全不同，所以不會一起動——而產業輪動選股的前提
    正是「第一檔進來，其他會跟」。分類表回答不了這件事，只有價格行為可以。

    實測 507 組細產業：中位數 0.329，>=0.45 的只有 34%，<0.30 的佔 44%。
    最高是天然氣 0.895、乳製品 0.863、貨櫃航運 0.836（大家吃同一個報價），
    最低是車用充電相關 0.057、射頻前端晶片 0.060、無線充電 0.065。
    規律很清楚：**傳產與原物料黏得緊，電子次產業黏不緊。**

    groups: {鍵: [名稱, [股號…]]}　回傳 {鍵: 相關係數}（小數兩位）
    """
    try:
        import numpy as np
    except ImportError:
        return {}
    dates = sorted(days)
    n = len(dates)
    if n < 25:
        return {}
    mkt = [(idx_all.get(d) or {}).get("close") for d in dates]
    if sum(1 for x in mkt if x) < n:
        return {}
    px = {}
    for i, d in enumerate(dates):
        for k, v in days[d].items():
            if len(v) > 4 and v[4]:
                px.setdefault(k, {})[i] = v[4]
    px = {k: v for k, v in px.items() if len(v) >= n * MIN_COVER}
    ids = sorted(px)
    pos = {k: i for i, k in enumerate(ids)}
    M = np.full((len(ids), n), np.nan)
    for r, k in enumerate(ids):
        for i, c in px[k].items():
            M[r, i] = c
    R = np.diff(np.log(M), axis=1)
    mr = np.diff(np.log(np.array(mkt, dtype=float)))
    X = R - mr
    X = np.nan_to_num(X - np.nanmean(X, axis=1, keepdims=True))
    X /= (np.linalg.norm(X, axis=1, keepdims=True) + 1e-12)
    out = {}
    for key, val in groups.items():
        ss = [x for x in val[1] if x in pos]
        if len(ss) < 3:
            continue
        Y = np.array([X[pos[x]] for x in ss])
        C = Y @ Y.T
        out[key] = round(float((C.sum() - len(C)) / (len(C) ** 2 - len(C))), 2)
    return out
