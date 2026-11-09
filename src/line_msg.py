# -*- coding: utf-8 -*-
"""LINE 推播的訊息內容（選股系統 × 資金分析）。

**只組字，不送。** 送出在 line_push.py。分開的理由：內容要能在沒有 LINE 設定的
機器上產出、預覽、對照畫面，出錯時分得清是「訊息算錯」還是「沒送出去」。

── 兩則訊息 ───────────────────────────────────────
一、訊號（選股站出來就能送，約 15:00~15:40，不需要等法人）
    跟畫面「今日訊號」頁同一套規則（產業別層）：
      多檔同時冒出    昨天 0 檔在榜、今天同時冒出 2 檔以上（重點）
      隔天仍在榜      前天 0 檔、昨天只冒 1 檔、今天那一檔還在榜（只代表沒掉出榜，不代表族群在漲）
      只冒 1 檔       昨天 0 檔在榜、今天只有 1 檔（觀察；43% 隔天就掉出榜）
      一次多 3 檔以上  今天比昨天多 3 檔以上
      從 1~2 檔變多    昨天 1~2 檔、今天更多
    依據：52 個交易日實測，多檔同時冒出的 5 天內擴散到 >=3 檔約 31%，單檔約 10%。
    排序、黏著度門檻（>=0.30）、近 10 日窗口都與 template.html 的 signalScan() 相同；
    改那邊的規則時這裡要跟著改。
    另附「細產業 今天第一檔」——產業別層看不到的細項（例如運輸事業底下的貨櫃航運）。

二、資金（要等三大法人買賣超發布，約 16:30~17:45）
    當日、近 5 日的產業別買超／賣超前三名，以及個股成交量前五名（附相對昨天的倍數）。

**為什麼拆成兩則、每個族群固定兩行。** 原本合成一則 30 多行，每行塞
「名稱 0→1／8檔　股名、股名、股名」，手機一行放不下會自動折行，讀起來是一團
（使用者回報「手機閱讀起來很不好閱讀」）。現在每個族群固定兩行：
    族群名　0→1
    　股名、股名、股名
一眼掃得到名稱與變化，股名縮排在下面。

不放：個股買賣建議、目標價。畫面頁尾本來就寫「不構成投資建議」，推播沿用。
"""
from __future__ import annotations

import datetime as _dt

SIG_BACK = 10
SIG_MIN_COH = 0.30
URL = "https://YOUR_PAGES_PROJECT.pages.dev"
WEEK = "一二三四五六日"
NL = chr(10)


def _isdigit4(s: str) -> bool:
    return isinstance(s, str) and len(s) == 4 and s.isdigit()


def _signals(groups: list, ds: list, hits: dict, names: dict) -> list:
    """groups: [(名稱, [股號], 黏著度或None, 上層或'')] → 依規則挑出並排序。
    與 template.html signalScan() 同一套（改一邊要改另一邊）：
      multi    前一天 0 檔、今天同時冒出 >=2 檔
      expand   族群擴散確認：近 10 日內最近一次 0 -> >=1 的起點只有 1~2 檔、之後一直有人在榜、
               今天 >=3 檔且比起點多 >=2 檔、昨天還沒達標（只在第一次達標那天出現）
      confirm  前天 0 檔、昨天只冒 1 檔、今天那一檔還在榜（隔天仍在榜，不代表族群在漲）
      first    前一天 0 檔、今天只冒 1 檔（觀察）
      surge    今天比昨天多 >=3 檔
      spread   昨天 1~2 檔、今天更多
    """
    today, yday = ds[-1], ds[-2]
    out = []
    for name, ids, coh, par in groups:
        if coh is not None and coh < SIG_MIN_COH:
            continue
        mem = [i for i in ids if _isdigit4(i)]
        if not mem:
            continue
        series = [sum(1 for m in mem if m in hits[d]) for d in ds]
        now, prev = series[-1], series[-2]
        if not now:
            continue

        prev2 = series[-3] if len(series) >= 3 else None
        held = []
        if prev2 == 0 and prev == 1:
            held = [m for m in mem if m in hits[yday] and m in hits[today]]

        expand = None
        for si in range(len(series) - 1, 0, -1):
            if series[si] > 0 and series[si - 1] == 0:
                if si < len(series) - 1:
                    c0 = series[si]
                    if (c0 <= 2 and min(series[si:]) >= 1
                            and (now >= 3 and now - c0 >= 2)
                            and not (prev >= 3 and prev - c0 >= 2)):
                        expand = (c0, len(series) - 1 - si)
                break

        if expand:
            kind = "expand"
        elif prev == 0:
            kind = "multi" if now >= 2 else "first"
        elif now - prev >= 3:
            kind = "surge"
        elif held:
            kind = "confirm"
        elif prev <= 2 and now > prev:
            kind = "spread"
        else:
            continue
        if kind == "confirm":
            fresh = held
        else:
            fresh = [m for m in mem if m in hits[today] and m not in hits[yday]]
        rise = now - min(series)
        out.append({"name": name, "kind": kind, "now": now, "prev": prev,
                    "total": len(mem), "fresh": [names.get(m, m) for m in fresh],
                    "riseR": rise / max(1, len(mem)), "par": par,
                    "coh": coh if coh is not None else 0,
                    "c0": expand[0] if expand else None, "ago": expand[1] if expand else None})
    rank = {"multi": 0, "expand": 1, "confirm": 2, "first": 3, "surge": 4, "spread": 5}

    def key(x):
        if x["kind"] == "expand":
            return (1, -(x["now"] - x["c0"]), -x["coh"], -x["total"])
        if x["kind"] in ("multi", "confirm", "first"):
            return (rank[x["kind"]], -x["now"], -x["coh"], -x["total"])
        return (rank[x["kind"]], -x["riseR"], -len(x["fresh"]), -(x["now"] - x["prev"]))
    out.sort(key=key)
    return out


def _yi(v: float) -> str:
    return f"{v:+,.0f}" if abs(v) >= 10 else f"{v:+.1f}"


def _names(ns: list, k: int) -> str:
    return "、".join(ns[:k]) + ("…" if len(ns) > k else "")


def _head(emoji: str, title: str, d: str) -> str:
    y, m, dd = (int(x) for x in d.split("-"))
    wk = WEEK[_dt.date(y, m, dd).weekday()]
    return f"{emoji} {title}{NL}{m}/{dd}（{wk}）盤後"


def _use_v2() -> bool:
    """訊號那則用新版（今天誰進入系統）還是舊版（族群訊號）。
    排程（FLOW_RELEASE=1）要等使用者核准上線：release.py 會寫 release/line_version.txt＝v2。
    本機預覽一律用新版。"""
    import os
    from pathlib import Path
    if os.environ.get("FLOW_RELEASE") != "1":
        return True
    f = Path(__file__).resolve().parent.parent / "release" / "line_version.txt"
    try:
        return f.read_text(encoding="utf-8").strip() in ("v2", "v3", "v4")
    except OSError:
        return False


def _use_marks() -> bool:
    """族群名前面加標示圖案（2026-10-21 使用者：文字擠在一起不好讀）。
    跟 _use_v2 一樣受上架閘門管：本機一律用；排程要 release/line_version.txt＝v3（release.py 會寫）。"""
    import os
    from pathlib import Path
    if os.environ.get("FLOW_RELEASE") != "1":
        return True
    f = Path(__file__).resolve().parent.parent / "release" / "line_version.txt"
    try:
        return f.read_text(encoding="utf-8").strip() in ("v3", "v4")
    except OSError:
        return False


def _use_v4() -> bool:
    """訊號那則依「大產業 → 子產業」分段（2026-10-23 使用者：先產業別再子產業比較快懂，①～⑬ 優先）。
    跟前面兩個一樣受上架閘門管：本機一律用；排程要 release/line_version.txt＝v4（release.py 會寫）。"""
    import os
    from pathlib import Path
    if os.environ.get("FLOW_RELEASE") != "1":
        return True
    f = Path(__file__).resolve().parent.parent / "release" / "line_version.txt"
    try:
        return f.read_text(encoding="utf-8").strip() == "v4"
    except OSError:
        return False


def _new_back(bundle: dict, today: str) -> tuple:
    """今天新進／今天回鍋（2026-10-31 同事同事定義），跟網頁 template.html pickState() 同一套：
    強勢、新高、三線開花三擇一才算進入系統，量大強漲不算（2026-11-02 深夜使用者改回；
    同日稍早曾改成四擇一）。b＝0 是舊紀錄沒分條件，當強勢。
      新進＝前 20 個交易日都沒進入過，今天進入
      回鍋＝前 20 個交易日內進入過、前一個交易日沒有，今天又進入
    回看用完整入選紀錄（BUNDLE.hist.picks），隱藏股也算進回看。回傳 (新進 set, 回鍋 set)。"""
    H = bundle.get("hist") or {}
    dates = H.get("dates") or []
    if today not in dates:
        return set(), set()
    di = dates.index(today)
    fresh, back = set(), set()
    for sid, prs in (H.get("picks") or {}).items():
        core = {i for i, b in prs if not b or b & 7}
        if di not in core or di - 1 in core:
            continue
        (back if any(di - 20 <= i < di - 1 for i in core) else fresh).add(sid)
    return fresh, back


def _signal_v2(bundle: dict, ds: list, hits: dict, names: dict, D: dict) -> list:
    """新版訊號（2026-10-16，跟網頁首頁「今天誰進入系統」同一套）：
      今天新進、今天回鍋見 _new_back()。依主分類產業別分組，
      每組寫「近 10 天進過幾檔 / 族群總檔數」；「10 天來第一個」（這組近 10 天第一次有人進來）
      單獨放最前面——那是新題材的起點，也是使用者最想先看到的。
    手機閱讀：每組固定兩行（名稱＋比例／縮排的股名），超過上限寫「見網頁」。"""
    today, yday = ds[-1], ds[-2]
    st = D.get("stocks") or {}
    mdj0 = bundle.get("mdj") or {}
    par0 = bundle.get("mdjpar") or {}
    order = bundle.get("supord") or []
    prim, members, sup = {}, {}, {}
    for s in (D.get("sectors") or []):
        name, grp, ids = s[0], s[1], s[9]
        sup[name] = grp
        for i in ids:
            prim.setdefault(i, name)
        m = set(ids)
        for k, v in mdj0.items():
            if par0.get(k) == name:
                m.update(i for i in v[1] if i in st)
        members[name] = m
    # hits 是 set，迭代順序每次執行都不同（Python 字串雜湊每個行程隨機）——
    # 2026-10-17 雲端／本機並行比對時才發現同一組股名順序會變。一律照股號排，結果才可重現。
    fresh, back = _new_back(bundle, today)
    new = sorted(i for i in hits[today] & fresh if _isdigit4(i))
    bak = sorted(i for i in hits[today] & back if _isdigit4(i))
    by = {}
    for i in new + bak:
        by.setdefault(prim.get(i, "未分類"), []).append(i)
    groups = []
    for sec, ids in by.items():
        mem = members.get(sec, set(ids)) | set(ids)
        seen = {i for i in mem if any(i in hits[d] for d in ds)}
        others = len(seen - set(ids))
        groups.append({"sec": sec, "sup": sup.get(sec, "其他"), "news": [i for i in ids if i in fresh],
                       "backs": [i for i in ids if i in back],
                       "seen": len(seen), "total": len(mem), "first": others == 0,
                       "on_y": sum(1 for i in mem if i in hits[yday]),
                       "on_t": sum(1 for i in mem if i in hits[today]),
                       "out": sorted(i for i in mem if i in hits[yday] and i not in hits[today])})
    rank = {k: n for n, k in enumerate(order)}
    groups.sort(key=lambda g: (rank.get(g["sup"], 99), -len(g["news"]) - len(g["backs"]), g["total"]))

    def nm(i):
        return names.get(i, i)

    def md(d):
        return f"{int(d[5:7])}/{int(d[8:10])}"

    # 使用者 2026-10-16：要看「總共有多少、變多少」——每組寫昨天→今天的在榜檔數
    #   晶圓製程材料
    #   　10/14 1/12 → 10/15 2/12（+1）
    #   　新進：鑫科
    # 族群名前的標示：⭐ 區（10 天來第一個）用 🔸、📈 區（跟進）用 🔹，一眼分得出每組從哪裡開始
    marks = _use_marks()

    def who(g, k):
        """「新進：甲｜回鍋：乙」，只寫有的那一邊"""
        return "｜".join(t + "：" + _names([nm(i) for i in L], k) for t, L in (("新進", g["news"]), ("回鍋", g["backs"])) if L)

    # 同一個閘門：組與組之間空一行（使用者 2026-10-21：加強區分）
    def block(g):
        d = g["on_t"] - g["on_y"]
        return ([""] if marks else []) + [(("🔸 " if g["first"] else "🔹 ") if marks else "") + short(g["sec"]),
                f"　{md(yday)} {g['on_y']}/{g['total']} → {md(today)} {g['on_t']}/{g['total']}"
                + (f"（{d:+d}）" if d else "（持平）"),
                "　" + who(g, 4)
                + ("｜掉出：" + _names([nm(i) for i in g["out"]], 3) if g["out"] else "")]

    def short(sec):
        # 手機一行放得下：去掉「大類｜」前綴與括號裡的補充說明
        # 但「被動元件｜總類」這種後半段單獨看不懂的，保留前綴（2026-10-21 預覽出現「總類：勤凱」）
        import re as _re
        parts = sec.split("｜")
        tailp = _re.sub(r"[（(].*?[）)]", "", parts[-1]).strip()
        if len(parts) > 1 and tailp in ("總類", "其他", "綜合"):
            return _re.sub(r"[（(].*?[）)]", "", parts[-2]).strip() + "｜" + tailp
        return tailp

    # 超過上限的組（使用者 2026-10-21 選「折衷版」）：不再只寫「另 N 組見網頁」，
    # 每組濃縮成一行「・族群：股名」，今天新進的每一檔都看得到；跟標示圖案同一個閘門
    def tail(gs):
        if not marks:
            return [f"　另 {len(gs)} 組見網頁"]
        return ["", f"其他 {len(gs)} 組"] + [
            f"・{short(g['sec'])}　" + who(g, 4) for g in gs]

    if _use_v4():
        return _by_sup(groups, today, yday, block, short, who, len(new), len(bak), order)

    S = [_head("🔔", "藏鋒選股　今天誰進入系統", today)]
    S.append("")
    S.append(f"今天新進 {len(new)} 檔、今天回鍋 {len(bak)} 檔，分在 {len(groups)} 個子產業")
    firsts = [g for g in groups if g["first"]]
    if firsts:
        S.append("")
        S.append(f"⭐ 10 天來第一個　{len(firsts)} 組")
        for g in firsts[:8]:
            S += block(g)
        if len(firsts) > 8:
            S += tail(firsts[8:])
    rest = [g for g in groups if not g["first"]]
    rest.sort(key=lambda g: (-(g["on_t"] - g["on_y"]), -g["on_t"]))
    if rest:
        S.append("")
        S.append(f"📈 跟進（這組近 10 天已有人進過）　{len(rest)} 組")
        LIM = 10
        for g in rest[:LIM]:
            S += block(g)
        if len(rest) > LIM:
            S += tail(rest[LIM:])
    if not groups:
        S.append("")
        S.append("今天沒有新進或回鍋的股票。")
    S.append("")
    # 「數字＝在榜檔數 / 族群總檔數」2026-10-22 使用者說不需要，拿掉
    S.append(URL)
    return S


def _by_sup(groups, today, yday, block, short, who, n_new, n_back, order):
    """v4：依大產業分段（①～⑬ 照順序，其他放最後），段內先「10 天來第一個」（🔸）、再跟進（🔹，在榜增加多的在前）。
    超過 LINE_MAX 字時，段內「跟進且只多 1 檔、或沒變」的組濃縮成一行「・子產業：股名」。"""
    rank = {k: n for n, k in enumerate(order)}
    secs = {}
    for g in groups:
        secs.setdefault(g["sup"], []).append(g)
    sup_order = sorted(secs, key=lambda k: (k not in rank, rank.get(k, 99), k))

    def render(compress):
        S = [_head("🔔", "藏鋒選股　今天誰進入系統", today), "",
             f"今天新進 {n_new} 檔、今天回鍋 {n_back} 檔，分在 {len(groups)} 個子產業",
             "🔸＝10 天來第一個　🔹＝跟進"]
        for k in sup_order:
            gs = sorted(secs[k], key=lambda g: (not g["first"], -(g["on_t"] - g["on_y"]), -g["on_t"]))
            nn, nb = sum(len(g["news"]) for g in gs), sum(len(g["backs"]) for g in gs)
            S += ["", f"━━ {k}（" + "・".join(t for t in (f"新進 {nn} 檔" if nn else "", f"回鍋 {nb} 檔" if nb else "") if t) + "）━━"]
            small = []
            for g in gs:
                if compress and not g["first"] and g["on_t"] - g["on_y"] <= 1:
                    small.append(g)
                else:
                    S += block(g)
            if small:
                S.append("")
                S += [f"・{short(g['sec'])}　" + who(g, 4) for g in small]
        if not groups:
            S += ["", "今天沒有新進或回鍋的股票。"]
        S += ["", URL]
        return S

    S = render(False)
    if len("\n".join(S)) > LINE_MAX:
        S = render(True)
    return S


LINE_MAX = 4500        # LINE 單則上限 5,000 字，留一點餘裕


def build(bundle: dict):
    """回傳 {"date","complete","signal_text","flow_text","text","kinds"}；資料不足回 None。
    complete＝法人買賣超已發布（資金那則才有內容）。"""
    dates = bundle.get("dates") or []
    days = bundle.get("days") or {}
    if len(dates) < 3:
        return None
    ds = dates[-SIG_BACK:]
    today = ds[-1]
    D = days[today]
    partial = bool(D.get("partial"))

    hits = {d: {sid for sid, a in (days[d].get("stocks") or {}).items() if a[8]}
            for d in ds}
    names = {sid: a[0] for sid, a in (D.get("stocks") or {}).items()}

    secoh = bundle.get("secoh") or {}
    # 產業別的成員用「全部成員」：主分類名單 ＋ 底下所有細產業的成員（一檔可以屬於多個產業別），
    # 與網頁 parMembers() 同一套。資金統計仍用主分類（D["sectors"] 的名單）。
    mdj0 = bundle.get("mdj") or {}
    par0 = bundle.get("mdjpar") or {}
    par_groups = []
    for s in (D.get("sectors") or []):
        ids = set(s[9])
        for k, v in mdj0.items():
            if par0.get(k) == s[0]:
                ids.update(i for i in v[1] if i in (D.get("stocks") or {}))
        par_groups.append((s[0], sorted(ids), secoh.get(s[0]), ""))
    par_sig = _signals(par_groups, ds, hits, names)

    mdj = bundle.get("mdj") or {}
    mdjpar = bundle.get("mdjpar") or {}
    sub_groups = [(v[0], v[1], v[2] if len(v) > 2 else None, mdjpar.get(k, ""))
                  for k, v in mdj.items() if len(v) > 2]
    sub_sig = [x for x in _signals(sub_groups, ds, hits, names)
               if x["kind"] in ("multi", "expand", "confirm", "first")]
    # 同一個產業別底下已經在產業別層出現過的就不重複列
    par_names = {x["name"] for x in par_sig if x["kind"] in ("multi", "expand", "confirm", "first")}
    sub_sig = [x for x in sub_sig if x["par"] not in par_names]

    # ── 訊號 ────────────────────────────────────────
    S = [_head("🔔", "藏鋒選股　台股訊號", today)]
    # 三區（與網頁一致）：多檔跟進／只冒 1 檔（觀察）／原本就有人在榜又增加。
    bands = [
        ("🔴", "多檔上榜（不只一檔）", ("multi", "expand"), 8),
        ("⚪", "只有 1 檔新上榜（觀察）", ("confirm", "first"), 5),
        ("📈", "原本就有在榜，今天又增加", ("surge", "spread"), 5),
    ]

    def label(x):
        if x["kind"] == "expand":
            return f"第一檔後持續增加　{x['ago']} 天前 {x['c0']} 檔 → 今天 {x['now']} 檔"
        if x["kind"] == "confirm":
            # 昨天 1 檔、今天可能已經多了幾檔：兩個數字都寫，不然「2 檔」配一個股名會讀不通
            return (f"昨天新上榜、今天仍在　{x['now']} 檔" if x["prev"] == x["now"]
                    else f"昨天 {x['prev']} 檔 → 今天 {x['now']} 檔（昨天那檔仍在）")
        return f"{x['prev']}→{x['now']}"

    shown = 0
    for emoji, title, kinds, lim in bands:
        rows = [x for x in par_sig if x["kind"] in kinds]
        if not rows:
            continue
        shown += len(rows)
        S.append("")
        S.append(f"{emoji} {title}　{len(rows)} 組")
        for x in rows[:lim]:
            S.append(f"{x['name']}　{label(x)}")
            if x["fresh"]:
                S.append("　" + _names(x["fresh"], 4))
        if len(rows) > lim:
            S.append(f"　另 {len(rows) - lim} 組見網頁")
    # 細產業：只列「多檔上榜」「第一檔後持續增加」「昨天新上榜、今天仍在」。
    # 單檔的細產業有二十幾組，全列在手機上是噪音，只留一句帶過。
    #
    # **今天新上榜的股票完全相同的細產業併成一行。** MoneyDJ 的細產業一檔可以屬於多個：
    # 達新、遠東新同時在「成衣製造」「成衣」，遠東新又在「紡紗」「化學纖維」，
    # 逐個列出來看起來像四組訊號，其實是同一批股票（使用者 2026-10-14 看過今天的訊息後指出）。
    # 只併「名單完全一樣」的；只重疊一部分的仍然各自一行，因為它們不是同一件事。
    SUB_LIMIT = 4
    sub_hi = [x for x in sub_sig if x["kind"] in ("multi", "expand", "confirm")]
    sub_lo = [x for x in sub_sig if x["kind"] == "first"]
    merged = []
    seen = {}
    for x in sub_hi:
        key = (x["kind"], tuple(sorted(x["fresh"])))
        if x["fresh"] and key in seen:
            seen[key]["names"].append(x["name"])
            continue
        m = {"x": x, "names": [x["name"]]}
        merged.append(m)
        if x["fresh"]:
            seen[key] = m
    if merged or sub_lo:
        S.append("")
        S.append(f"🔎 細產業　{len(merged)} 組")
        for m in merged[:SUB_LIMIT]:
            x = m["x"]
            tag = {"confirm": "昨天新上榜、今天仍在　", "expand": "第一檔後持續增加　"}.get(x["kind"], "")
            if x["kind"] == "expand":
                chg = f"{x['c0']}→{x['now']} 檔"
            else:
                chg = f"仍 {x['now']} 檔" if x["prev"] == x["now"] else f"{x['prev']}→{x['now']}"
            nm = "／".join(m["names"][:2]) + (f" 等 {len(m['names'])} 個" if len(m["names"]) > 2 else "")
            S.append(f"{nm}　{tag}{chg}")
            if x["fresh"]:
                S.append("　" + _names(x["fresh"], 4))
        rest = len(merged) - SUB_LIMIT
        tail = []
        if rest > 0:
            tail.append(f"另 {rest} 組")
        if sub_lo:
            tail.append(f"只冒 1 檔 {len(sub_lo)} 組")
        if tail:
            S.append("　" + "、".join(tail) + "，見網頁")
        shown += len(merged) + len(sub_lo)
    if not shown:
        S.append("")
        S.append("今天沒有新的族群訊號。")
    S.append("")
    S.append(URL)

    if _use_v2():
        S = _signal_v2(bundle, ds, hits, names, D)

    # ── 資金 ────────────────────────────────────────
    F = [_head("💰", "資金流向　三大法人", today)]
    complete = not partial
    if partial:
        F.append("")
        F.append("法人買賣超尚未發布，發布後送出。")
    else:
        sec = D.get("sectors") or []

        def top(idx, n=3):
            v = [(s[0], s[idx]) for s in sec if s[idx] is not None]
            v.sort(key=lambda x: -x[1])
            return ([x for x in v[:n] if x[1] > 0],
                    [x for x in v[::-1][:n] if x[1] < 0])

        for idx, lab in ((2, "當日"), (3, "近 5 日")):
            buy, sell = top(idx)
            if buy:
                F.append("")
                F.append(f"🔴 {lab}買超（億）")
                F += [f"{n}　{_yi(v)}" for n, v in buy]
            if sell:
                F.append("")
                F.append(f"🟢 {lab}賣超（億）")
                F += [f"{n}　{_yi(v)}" for n, v in sell]

    st = D.get("stocks") or {}
    vols = [(sid, a[0], a[23], (a[25] if len(a) > 25 else None))
            for sid, a in st.items() if len(a) > 23 and a[23]]
    vols.sort(key=lambda x: -x[2])
    if vols:
        F.append("")
        F.append("📊 成交量前五")
        for sid, nm, v, pv in vols[:5]:
            vs = f"{v / 10000:.1f} 萬張" if v >= 10000 else f"{v:,.0f} 張"
            F.append(f"{nm}　{vs}" + (f"　×{v / pv:.1f}" if pv else ""))
        F.append("（×＝今天是昨天的幾倍）")
    F.append("")
    F.append(URL)
    F.append("內部參考，不構成投資建議。")

    sig_text, flow_text = NL.join(S), NL.join(F)
    return {"date": today, "complete": complete,
            "signal_text": sig_text, "flow_text": flow_text,
            "text": sig_text + NL + NL + "――――――――" + NL + NL + flow_text,
            "kinds": {k: sum(1 for x in par_sig if x["kind"] == k)
                      for k in ("multi", "expand", "confirm", "first", "surge", "spread")}}


if __name__ == "__main__":
    # 預覽：用 web/ 已建好的檔案組訊息，不送。
    import json
    import re
    import sys
    from pathlib import Path
    web = Path(__file__).resolve().parent.parent / "web" / "d"

    def load(p, key):
        # core.js 是「var BUNDLE={...};BUNDLE.days={};BUNDLE.tdcc={};」，取第一個物件就好
        s = p.read_text(encoding="utf-8")
        obj, _ = json.JSONDecoder().raw_decode(s[s.index(key) + len(key):])
        return obj

    core = load(web / "core.js", "var BUNDLE=")
    core["days"] = {}
    for d in core["dates"][-SIG_BACK:]:
        s = (web / f"{d}.js").read_text(encoding="utf-8")
        m = re.search(r"BUNDLE\.days\[[^\]]+\]=(.*);\s*$", s, re.S)
        core["days"][d] = json.loads(m.group(1))
    r = build(core)
    sys.stdout.reconfigure(encoding="utf-8")
    if r:
        print(r["signal_text"])
        print(NL + "――――――――" + NL)
        print(r["flow_text"])
        print(NL + "--", len(r["signal_text"]), "字／", len(r["flow_text"]), "字　",
              r["kinds"], "完整" if r["complete"] else "半天份")
    else:
        print("資料不足")
