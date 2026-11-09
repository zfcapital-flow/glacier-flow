# -*- coding: utf-8 -*-
"""族群觀察名單（2026-10-25 使用者的做法，本機試做）。

使用者原話整理：
  強勢新高、三線開花是「產業輪動」的關鍵條件；量大強漲是攻擊型態。
  一個族群裡有 2～3 檔開始符合強勢新高或三線開花 → 認為這個族群開始有資金進駐，
  之後每天盯這個族群「全部的公司」，盤中在訊號出現的當下買進
  （例如前一天盤整、離頸線 <10%，當天漲停直接突破；或直接出量大強漲）。
  族群先用現有的（產業輪動的子產業＝custom_class.json 的 primary）。

規則：
  族群啟動＝近 LOOK 個交易日內，族群裡有 ≥K 檔「新」符合強勢新高(vcp) 或 三線開花(sx)
           （新＝前 5 個交易日都沒有 vcp/sx）。
  啟動第幾天＝連續啟動的交易日數。
  回測（2025-10～2026-09，訊號當天收盤進、看 20 天）：
    剛啟動 1～3 天 +5.4%／啟動 4～10 天 +4.0%／**啟動超過 10 天 +0.8%、上漲比例 39%**／沒啟動 +7.3%
    → 族群啟動本身沒有讓訊號變好；但啟動太久的族群後面的訊號明顯變差，畫面上標灰提醒。
  腳本在 scratchpad group_activation.py（會消失，邏輯同此）。

成員的「準備度」（每檔一列）：
  離頸線＝頸線距今天收盤的 %，負的＝今天已站上
  頸線（2026-10-28 改）＝最近一個「已確認」波段高點的**最高價**（ZigZag 2%，跟 K 線上的頭、trend_tags 同一套）。
    原本是前 60 個交易日最高收盤；使用者拿瀧澤科對照：前波高點 10/20 最高 44.7、收 41，舊法抓到 43.75（別天的收盤），
    他看圖是「過 44.7 才算突破」，選 B「最近一個波段高點」。K 線上另外把那根的實體上緣～最高價畫成淡色帶（只是視覺參考）。
    突破＝最高價過頸線（盤中衝過又拉回也算突破過；現價還在上面＝成立、拉回＝已回落）。
  量比＝今天量 ÷ 前 20 日均量（2026-11-02 使用者：量的監控一律以 20 日均量 2 倍為基本值；原本前 5 日）；趨勢＝trend_tags（1 多頭 2 空頭 3 盤整）
  今天的訊號 bit：1 強勢新高 2 三線開花 4 量大強漲（新出現） 8 漲停 16 突破 60 日高 32 盤整突破 64 在選股站

輸出：{日期: [{"g": 族群, "age": 第幾天, "trig": [代號…], "mem": [[代號, bit, 離頸線%, 漲跌%, 量比, 趨勢], …]}, …]}
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
K = 2
LOOK = 5


def _picks() -> dict:
    gidx = json.loads((DATA / "_glacier" / "index.json").read_text(encoding="utf-8")).get("stocks", {})
    out: dict = defaultdict(dict)
    for f in sorted((DATA / "_glacier").glob("2*.json")):
        for r in json.loads(f.read_text(encoding="utf-8")):
            if (gidx.get(r["id"]) or {}).get("m") != "tw":
                continue
            out[r["d"]].setdefault(r["id"], set()).add(r.get("t"))
    return out


def compute(dates: list) -> dict:
    import six
    import trend_tags as T
    grp = json.loads((DATA / "custom_class.json").read_text(encoding="utf-8")).get("primary", {})
    members = defaultdict(list)
    for sid, g in grp.items():
        members[g].append(sid)
    picks = _picks()
    pdays = sorted(picks)
    newvs, active, age = {}, {}, {}
    for k, d in enumerate(pdays):
        prev = set()
        for x in pdays[max(0, k - 5):k]:
            prev |= {s for s, t in picks[x].items() if t & {"vcp", "sx"}}
        newvs[d] = {s for s, t in picks[d].items() if t & {"vcp", "sx"} and s not in prev}
        cnt = defaultdict(set)
        for x in pdays[max(0, k - LOOK + 1):k + 1]:
            for s in newvs[x]:
                if s in grp:
                    cnt[grp[s]].add(s)
        active[d] = {g: sorted(ss) for g, ss in cnt.items() if len(ss) >= K}
        age[d] = {g: (age[pdays[k - 1]].get(g, 0) + 1 if k else 1) for g in active[d]}

    want = [d for d in dates if d in active]
    if not want:
        return {}
    ds, ser = six.load(400)
    need = {s for d in want for g in active[d] for s in members[g]}
    tags = {}
    for sid in need:
        if sid in ser:
            dd, O, H, L, C, V = ser[sid]
            tags[sid] = T.series_tags(dd, O, H, L, C, V, set(want))
    res = {}
    for d in want:
        k = pdays.index(d)
        pv = pdays[k - 1] if k else None
        out = []
        for g in sorted(active[d], key=lambda x: (age[d][x], x)):
            mem = []
            for sid in members[g]:
                if sid not in ser:
                    continue
                dd, O, H, L, C, V = ser[sid]
                try:
                    i = dd.index(d)
                except ValueError:
                    continue
                if i < 61:
                    continue
                ty = picks[d].get(sid, set())
                b = 0
                if "vcp" in ty: b |= 1
                if "sx" in ty: b |= 2
                if "vol" in ty and "vol" not in (picks[pv].get(sid, set()) if pv else set()): b |= 4
                if C[i] >= C[i - 1] * 1.095: b |= 8
                h60 = max(C[i - 60:i])
                if C[i] > h60 and C[i - 1] <= h60: b |= 16
                v = tags.get(sid, {}).get(d, 0)
                if v & 8: b |= 32
                if ty: b |= 64
                va = sum(V[i - 20:i]) / 20
                mem.append([sid, b, round((h60 / C[i] - 1) * 100, 1), round((C[i] / C[i - 1] - 1) * 100, 2),
                            round(V[i] / va, 1) if va else None, v & 3])
            out.append({"g": g, "age": age[d][g], "trig": active[d][g], "mem": mem})
        res[d] = out
    return res


def readiness(dates: list) -> dict:
    """畫面用（2026-10-25）：每檔股票每天的準備度 {日期: {代號: [離頸線%, 放量倍數, 漲跌%, bit, 頸線價]}}。

    族群啟動與啟動天數改在畫面上算（用網頁自己的族群成員 parMembers，跟產業輪動頁一致），
    這裡只給畫面算不出來、要 60 天日K 的東西。bit：8 漲停、16 今天最高價突破頸線（今天才突破的）、
    256 頸線在今天以前已經被突破過（盤中提醒就不再算「今天才突破」）。
    每列 [離頸線%, 量比, 漲跌%, bit, 頸線價, 0, 頸線色帶下緣（那根波段高點的實體上緣）]；第 6 格（0）留給畫面標「手畫」。
    只給有分到族群的台股（custom_class primary），控制本機檔案大小。
    """
    import six
    import trend_tags
    grp = json.loads((DATA / "custom_class.json").read_text(encoding="utf-8")).get("primary", {})
    ds, ser = six.load(400)
    want = set(dates)
    out = {d: {} for d in dates}
    for sid, (dd, O, H, L, C, V) in ser.items():
        if sid not in grp:
            continue
        hiA, _lo = trend_tags._pivots_all(H, L)

        def neck_at(j):
            """第 j 天收盤時的頸線：確認日 ≤ j 的最後一個波段高點 →（位置, 最高價）"""
            k = None
            for x in hiA:
                if x[2] <= j:
                    k = x[0]
                else:
                    break
            return (k, H[k]) if k is not None else (None, None)

        for i, d in enumerate(dd):
            if d not in want or i < 61 or not C[i] or not C[i - 1]:
                continue
            pk, neck = neck_at(i)
            if neck is None:
                continue
            b = 0
            if C[i] >= C[i - 1] * 1.095: b |= 8
            # 今天才突破：用「昨天收盤時」的頸線，波段高點之後到昨天都沒有人過它，今天最高價過了
            pj, nj = neck_at(i - 1)
            if nj is not None and H[i] > nj and all(H[k] <= nj for k in range(pj + 1, i)): b |= 16
            if any(H[k] > neck for k in range(pk + 1, i + 1)): b |= 256
            va = sum(V[i - 20:i]) / 20
            out[d][sid] = [round((neck / C[i] - 1) * 100, 1), round(V[i] / va, 1) if va else None,
                           round((C[i] / C[i - 1] - 1) * 100, 2), b, neck, 0, max(O[pk], C[pk])]
    return out


if __name__ == "__main__":
    import io
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    d = sys.argv[1] if len(sys.argv) > 1 else "2026-10-22"
    r = compute([d]).get(d, [])
    print(d, len(r), "個族群啟動，成員", sum(len(x["mem"]) for x in r), "檔")
    for x in r:
        print(f"  第 {x['age']:>2} 天  {x['g']}（{len(x['mem'])} 檔）觸發：{'、'.join(x['trig'])}")
