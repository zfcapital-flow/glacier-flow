#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自建版模型 — 用官方資料取代 Tide
=================================
把 `twse.py` 抓下來的官方每日資料，算成與 Tide 版**相同結構**的模型，
這樣 template.html / chart.js / panel.js 全部可以直接沿用，不必改畫面。

與 Tide 版的差異：
  板塊     Tide 有 110 個人工細分類（他們的智慧財產，不能照搬）；
           自建改用「藏鋒 32 主題 ＋ 證交所產業別」——那是**使用者自己的分類**
  法人     Tide 公開資料只有三大法人合計；自建**多了外資／投信／自營分項**
  潮汐位置  Tide 自有演算法，自建沒有（畫面顯示 —），不硬湊
  大盤     自建的每日檔沒存加權指數，暫時留空（見 §待辦）
  可分享   自建全部來自官方公開資訊，沒有第三方商業產品的授權顧慮

用法：
    python selfbuilt.py              # 用所有已抓到的交易日
    python selfbuilt.py --days=20    # 只輸出最近 20 天（快取仍全部保留供滾動計算）
"""
from __future__ import annotations

import hashlib
import json
import os
import pickle
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build      # noqa: E402  沿用 compact / render / 集保 / 入選紀錄
import neighbors  # noqa: E402
import mdj_super                                           # noqa: E402
import twse       # noqa: E402
import dividend   # noqa: E402  配股配息（2026-12-07）

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SRC_DIR = Path(__file__).resolve().parent
OUT_FILE = "資金流向選股對照_自建.html"

YI = 1e8


def log(m):
    print(m, flush=True)


def load_days() -> dict:
    """{日期: {股號: [fg, it, dl, tot, close, chg, mkt, amt]}}，日期由舊到新。
       amt = 當日成交金額（元），2026-09-30 新增。**舊快取沒有這一欄**，
       讀取端一律用 len(r) > 7 判斷，不要假設長度。"""
    out = {}
    for d in twse.available():
        out[d] = json.loads((twse.OUT_DIR / f"{d}.json").read_text(encoding="utf-8"))["stocks"]
    out = dict(sorted(out.items()))
    _fill_no_trade(out)
    return out


NO_TRADE_KEEP = 20   # 最後一次成交後，最多再補幾個交易日（下市、停牌太久的就不留）


def _fill_no_trade(days: dict) -> None:
    """整天沒有成交的冷門股，那天的官方資料裡根本沒有這一檔。

    2026-12-02 使用者：6997 博弘「原本在雲端資安，現在不見了」。它一天只成交一兩張，
    沒成交的那天就從最新一天消失，搜尋、產業觀測、族群都找不到它。
    → 沿用前一天的收盤價、漲跌 0、成交量 0 補進去（法人：完整日補 0，半天份補 None）。
    """
    last, gap = {}, {}
    for d, st in days.items():
        part = False
        try:
            part = bool(json.loads((twse.OUT_DIR / f"{d}.json").read_text(encoding="utf-8")).get("partial"))
        except Exception:
            pass
        filled = set()
        for sid, r in list(last.items()):
            if sid in st:
                continue
            gap[sid] = gap.get(sid, 0) + 1
            if gap[sid] > NO_TRADE_KEEP:
                del last[sid]
                continue
            z = None if part else 0
            st[sid] = [z, z, z, z, r[4], 0.0, r[6] if len(r) > 6 else 0] + [0.0] * max(0, len(r) - 7)
            filled.add(sid)
        for sid, r in st.items():
            if sid not in filled and r and len(r) > 6 and r[4]:
                gap[sid] = 0
                last[sid] = r


def load_partial_days() -> set:
    """哪幾天是半天份（只有收盤價、法人還沒發布）。

    必須傳到畫面上。半天份的法人欄位全是 None，畫面會顯示「—」——
    跟「這檔今天法人沒動作」長得一樣，不講的話使用者會把「資料還沒出」
    讀成「沒有資金進出」，那是完全相反的結論。
    """
    out = set()
    for d in twse.available():
        try:
            if json.loads((twse.OUT_DIR / f"{d}.json").read_text(encoding="utf-8")).get("partial"):
                out.add(d)
        except Exception:
            pass
    return out


def load_chain() -> dict:
    """TPEx 產業價值鏈的節點 -> 成員。{節點代碼: [節點名, [股號,…]]}

    來源 data/_tpex/chains.json，由 `python src/tpex_chain.py` 抓取（約 1 分鐘）。
    **它不是盤面族群**——同一個節點裡的公司終端市場可能差很遠，
    所以它的定位是「盲區股票的對照名單」，不是「這一群會一起漲」。
    用途在於覆蓋率：今天沒有族群的 213 檔裡有 202 檔（95%）在這裡查得到。

    少於 3 檔的節點不收，那種不成族群。
    """
    p = DATA_DIR / "_tpex" / "chains.json"
    if not p.exists():
        return {}
    try:
        ch = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        log(f"  [注意] 產業鏈讀取失敗：{e}")
        return {}
    out = {}
    for c in ch.values():
        for nd in c.get("nodes", []):
            ss = [x[0] for x in nd.get("stocks", []) if len(x[0]) == 4 and x[0].isdigit()]
            if len(ss) >= 3:
                out[nd["code"]] = [c["name"] + "｜" + nd["name"], ss]
    return out


def load_groups_date() -> str:
    """groups.json 的 _同步日期。讀不到就回空字串，不要擋建置。"""
    p = DATA_DIR / "groups.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("_同步日期", "")
    except Exception:
        return ""


def load_groups() -> list:
    """自訂族群名單（data/groups.json）。

    名單的來源是使用者的 Google Sheet，但工具是本機離線的、讀不到 Sheet，
    所以用這份 JSON 同步過來。**Sheet 改了之後要重新同步**，不會自己更新。
    檔案不存在就回空陣列——這個功能是加分項，不該讓整個建置失敗。
    """
    p = DATA_DIR / "groups.json"
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("groups", [])
    except Exception as e:
        log(f"  [注意] groups.json 讀取失敗，自訂族群分頁會是空的：{e}")
        return []


# ── MoneyDJ 細產業：板塊分類的底圖 ─────────────────────────
#
# **為什麼不再用藏鋒主題當板塊。** 這個工具是拿來做產業輪動的，
# 而輪動要看的是「錢從哪裡流到哪裡」。藏鋒主題只覆蓋 446 檔（約四分之一市場），
# 而且是題材導向、有選擇偏差——流出的那一邊常常是沒有題材的傳產，
# 主題裡根本沒有它們，等於只看得到輪動的終點看不到起點。
# 使用者原話：「如果使用藏鋒分類，可能會過度限縮自己」。
#
# 選股訊號（強勢/新高/三線開花/量大強漲）完全不受影響——那是另一個軸，
# 它回答「這檔有沒有被選到」，跟用哪一套座標看資金流向無關。
#
# 來源 data/_mdj/*.json，由 `python src/mdj_industry.py` 抓取（約 7 分鐘）。
_MDJ = None


ADJUST_ON = True        # False＝完全不套分類調整（class_excel 匯出「MoneyDJ 原樣」時用）


def _adjust():
    """分類調整表（data/分類調整.xlsx）；沒有檔案或不套用時回 None。"""
    if not ADJUST_ON:
        return None
    try:
        import class_excel
        return class_excel.load()
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 分類調整表讀取失敗（{e}），略過。")
        return None


def merge_map() -> dict:
    """分類調整表「合併產業別」：{合併前產業別: 合併後名稱}。"""
    adj = _adjust()
    return dict(adj.get("merge", {})) if adj else {}


HID_KEEP: set = set()   # 近 20 天入選過的隱藏股；main 每次建置前重算

# 自動解除隱藏（2026-11-04 使用者：「被選到的隱藏股改成自動解除隱藏」）：
# 被選股站選到的隱藏股記進 data/_dash/auto_unhide.json，從此不再隱藏（過了 20 天也不會藏回去），子產業用 hidden_class.json 的建議。
# 分類調整表、custom_class.json 不動：那兩個是 LG 手動維護、push 會蓋掉；這個檔在 Mac 上自己長。
# 手動整批解除的先例：11/04 那 178 檔（data/_dash/restored_20261104.json）。
AUTO_UNHIDE = DATA_DIR / "_dash" / "auto_unhide.json"
# hidden_class 的子產業有些是 10/28 合併前的舊名，改成現名
SUB_RENAME = {"連接器｜傳統連接器": "連接器｜傳統連接器與線材", "連接器｜連接線材": "連接器｜傳統連接器與線材",
              "企業軟體｜軟體代理與通路": "企業軟體", "雲端與資安｜代理與支付": "雲端與資安"}
_AUTO = None


def auto_unhide() -> dict:
    """{股號: {date 第一次被選到, name, sub, theme}}"""
    global _AUTO
    if _AUTO is None:
        try:
            _AUTO = json.loads(AUTO_UNHIDE.read_text(encoding="utf-8"))
        except Exception:                                      # noqa: BLE001
            _AUTO = {}
    return _AUTO


def _update_auto_unhide(picks: dict, usable: list) -> None:
    """近 20 個交易日被選股站選到的隱藏股，加進自動解除名單。"""
    global _MDJ
    adj = _adjust()
    ex = set(adj.get("exclude", set())) if adj else set()
    auto = auto_unhide()
    try:
        hc = json.loads((DATA_DIR / "_dash" / "hidden_class.json").read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        hc = {}
    new = {}
    for d in usable[-20:]:
        for sid in (picks.get(d) or {}):
            if sid in ex and sid not in auto and sid not in new:
                h = hc.get(sid) or {}
                new[sid] = {"date": d, "name": h.get("name", ""), "sub": SUB_RENAME.get(h.get("sub", ""), h.get("sub", "")), "theme": h.get("theme", "")}
    if new:
        auto.update(new)
        AUTO_UNHIDE.parent.mkdir(parents=True, exist_ok=True)
        AUTO_UNHIDE.write_text(json.dumps(auto, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"  自動解除隱藏：新增 {len(new)} 檔（{'、'.join(v['name'] or k for k, v in list(new.items())[:8])}{'…' if len(new) > 8 else ''}），累計 {len(auto)} 檔")
    _MDJ = None                                                # 分類要用新名單重算


def excluded_ids() -> set:
    """分類調整表「從頁面排除」填 Y 的股號，扣掉自動解除隱藏的。排除的股票不出現在任何頁面、族群統計、LINE 訊息。"""
    adj = _adjust()
    return (set(adj.get("exclude", set())) if adj else set()) - set(auto_unhide())


def promoted_subs() -> list:
    """要升成產業別的 MoneyDJ 細產業名稱。
    優先用分類調整表（data/分類調整.xlsx 的「細產業」分頁，金色欄填 Y）；
    沒有那個檔案才讀 data/sector_promote.json（JSON 陣列）。
    都沒有或壞掉＝不升級，維持純 MoneyDJ。"""
    if not ADJUST_ON:
        return []
    adj = _adjust()
    if adj is not None:
        return list(adj.get("promote", []))
    p = DATA_DIR / "sector_promote.json"
    try:
        v = json.loads(p.read_text(encoding="utf-8"))
        return [x for x in v if isinstance(x, str)]
    except Exception:                                         # noqa: BLE001
        return []


def custom_class() -> dict | None:
    """自訂分類（五層蛋糕）：data/custom_class.json。

    啟用後頁面的三層改成你自己的：
      大類   ＝ 13 個自訂產業（① 底層能源… ⑬ 傳統化工與消費）
      產業別 ＝ 子產業（108 個，一檔只屬於一個，資金才能加總）
      細產業 ＝ 環節（必留清單有環節的才有，一檔可屬多個）
    啟用條件：檔案裡 enabled 為 true，或環境變數 FLOW_CUSTOM=1（本機預覽用，不改檔案）。
    環境變數 FLOW_CUSTOM=0 強制關掉。分類調整表匯出「MoneyDJ 原樣」時（ADJUST_ON=False）一律不套用。
    """
    import os
    if not ADJUST_ON:
        return None
    env = os.environ.get("FLOW_CUSTOM")
    p = DATA_DIR / "custom_class.json"
    # 排程上線版用「已核准」的分類（見 build.RELEASE_DIR）
    rp = ROOT / "release" / "custom_class.json"
    if os.environ.get("FLOW_RELEASE") == "1" and rp.exists():
        p = rp
    if env == "0" or not p.exists():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 自訂分類讀取失敗（{e}），沿用 MoneyDJ。")
        return None
    if not (doc.get("enabled") or env == "1"):
        return None
    return doc


def load_mdj() -> dict:
    """回傳 {"primary": {股號: 產業別}, "sub": {細產業代碼: [名稱, [股號…]]}}

    **一檔股票屬於多個細產業**（平均 3 個，聯發科 6 個），所以要挑一個主分類
    才能當板塊——板塊要拿來加總資金，不互斥的話台積電的買超會被算進兩個板塊。

    規則：多數決。該股的細產業最常落在哪個產業別就歸哪個，平手時取
    「成分股最少的細產業」的產業別（最小通常最具體）。
    實測這個規則把 鴻海 分到「電腦系統業」是對的；
    改用「最小細產業」會分到「網通設備」，那是它的業務之一但不是主體。
    """
    global _MDJ
    if _MDJ is not None:
        return _MDJ
    base = DATA_DIR / "_mdj"
    _MDJ = {"primary": {}, "sub": {}}
    try:
        ind = json.loads((base / "industries.json").read_text(encoding="utf-8"))
        tree = json.loads((base / "tree.json").read_text(encoding="utf-8"))
    except Exception as e:
        log(f"  [注意] MoneyDJ 分類讀取失敗，板塊退回證交所產業別：{e}")
        return _MDJ
    parent = {}
    for p in tree:
        parent[p["code"]] = p["name"]
        for k in p["kids"]:
            parent[k[0]] = p["name"]
    # 分類調整表（data/分類調整.xlsx）各產業別分頁的 ✓ 直接決定「哪家企業屬於哪個細產業」。
    # 只覆蓋「匯出當時列在表裡」的股票；範圍以外的原始成員照舊保留。
    adj0 = _adjust()
    if adj0 and adj0.get("members"):
        uni = adj0.get("universe", set())
        changed = 0
        for code, v in list(ind.items()):
            key = (parent.get(code), v[0])
            if key not in adj0["members"]:
                continue
            orig = set(v[1])
            final = set(adj0["members"][key]) | {i for i in orig if i not in uni}
            if final != orig:
                changed += 1
            ind[code] = [v[0], sorted(final)]
        log(f"  分類調整表：{changed} 個細產業的成員有調整")
    from collections import Counter, defaultdict
    belong = defaultdict(list)          # 股號 -> [(細產業檔數, 細產業名, 產業別)]
    for code, (name, ss) in ind.items():
        par = parent.get(code)
        if not par:
            continue
        for sid in ss:
            belong[sid].append((len(ss), name, par))
    for sid, lst in belong.items():
        c = Counter(x[2] for x in lst)
        top = max(c.values())
        cand = {k for k, v in c.items() if v == top}
        _MDJ["primary"][sid] = sorted(x for x in lst if x[2] in cand)[0][2]
    _MDJ["sub"] = ind
    # 升級成產業別：把指定的 MoneyDJ 細產業整組升成獨立的產業別（名單見 promoted_subs()）。
    # 成員仍然完全來自 MoneyDJ，只是「歸在哪一格」改了——多數決會把矽晶圓的 10 檔
    # 分散在 IC製造／分離式元件／IC設計，產業別層就看不到它，而它是獨立的一條供應鏈。
    # 一檔股票若同時在多個升級名單裡，取名單裡排前面的那一個（互斥才能加總資金）。
    done = set()
    for nm in promoted_subs():
        for code, (n2, ss) in ind.items():
            if n2 != nm:
                continue
            moved = [s for s in ss if s not in done]
            for s in moved:
                _MDJ["primary"][s] = nm
                done.add(s)
            log(f"  升級為產業別：{nm}（{len(moved)} 檔）")
    ex = excluded_ids()
    if ex:
        for code in list(ind):
            ind[code] = [ind[code][0], [i for i in ind[code][1] if i not in ex]]
        for sid in ex:
            _MDJ["primary"].pop(sid, None)
        log(f"  分類調整表：{len(ex)} 檔從頁面排除")
    # 個別股票的主分類調整（分類調整表「股票主分類」分頁）。排在升級之後，所以可以改歸到升級出來的產業別。
    adj = _adjust()
    if adj and adj.get("primary"):
        valid = set(parent.values()) | set(promoted_subs())
        n_ok = 0
        for sid, sec in adj["primary"].items():
            if sec not in valid:
                log(f"  [注意] 分類調整表：{sid} 的主分類「{sec}」不是已知的產業別，略過")
                continue
            _MDJ["primary"][sid] = sec
            n_ok += 1
        log(f"  分類調整表：{n_ok} 檔改了主分類")
    mg = merge_map()
    if mg:
        for sid, p in list(_MDJ["primary"].items()):
            if p in mg:
                _MDJ["primary"][sid] = mg[p]
        log(f"  分類調整表：{len(mg)} 個產業別合併成 {len(set(mg.values()))} 個（{'、'.join(sorted(set(mg.values())))}）")
    cc = custom_class()
    if cc:
        # 自訂分類：產業別 ＝ 子產業；細產業 ＝ 環節；大類 ＝ 13 個自訂產業。
        ex2 = excluded_ids()
        n_set = 0
        for sid, sub in cc["primary"].items():
            if sid in ex2:
                continue
            _MDJ["primary"][sid] = sub
            n_set += 1
        # 自動解除隱藏的：custom_class 沒寫到的，用 hidden_class 建議的子產業；子產業還不存在就新開一組（只在這次建置裡）
        n_au = 0
        for sid, v in auto_unhide().items():
            if sid in cc["primary"] or not v.get("sub"):
                continue
            if v["sub"] not in cc["sub_theme"] and v.get("theme"):
                cc["sub_theme"][v["sub"]] = v["theme"]
            _MDJ["primary"][sid] = v["sub"]
            n_au += 1
        if n_au:
            log(f"  自動解除隱藏：{n_au} 檔歸到建議子產業")
        # 沒寫在 primary 的股票（新股、平常隱藏的）還是 MoneyDJ 名稱：用 mdj_map 歸到自訂子產業，
        # 不然會冒出只有一檔的舊名稱產業別。
        mm = cc.get("mdj_map", {})
        n_map = 0
        for sid, p in list(_MDJ["primary"].items()):
            if p not in cc["sub_theme"] and mm.get(p) in cc["sub_theme"]:
                _MDJ["primary"][sid] = mm[p]
                n_map += 1
        if n_map:
            log(f"  自訂分類：{n_map} 檔 MoneyDJ 舊名稱改歸自訂子產業")
        seg = {}
        for s in cc.get("seg", []):
            mem = [i for i in s["members"] if i not in ex2]
            if len(mem) >= 1:
                seg[s["code"]] = [s["name"], mem]
        _MDJ["sub"] = seg
        _MDJ["custom_parent"] = {s["code"]: s["parent"] for s in cc.get("seg", []) if s["code"] in seg}
        # 大類：自訂產業名稱；沒在自訂分類裡的舊名稱歸「其他」
        themes = list(cc["themes"])
        table = {sub: th for sub, th in cc["sub_theme"].items()}
        for name in set(_MDJ["primary"].values()):
            table.setdefault(name, "其他")
        mdj_super.TABLE.clear()
        mdj_super.TABLE.update(table)
        mdj_super.ORDER[:] = themes + ["其他"]
        log(f"  自訂分類：{n_set} 檔改用自訂產業　子產業 {len(cc['sub_theme'])} 個　環節 {len(seg)} 個")
    log(f"  分類：產業別 {len(set(_MDJ['primary'].values()))} 個　"
        f"細產業 {len(_MDJ['sub'])} 個　涵蓋 {len(_MDJ['primary'])} 檔")
    return _MDJ


def _mdj_with_coh(days: dict, idx_all: dict) -> dict:
    """細產業 ＋ 黏著度。{代碼: [名稱, [股號…], 黏著度]}

    黏著度是第三個元素，讀取端用 len() 判斷有沒有（舊快取沒有這一欄）。
    """
    sub = load_mdj()["sub"]
    coh = neighbors.cohesion(days, idx_all, sub)
    if coh:
        hi = sum(1 for v in coh.values() if v >= 0.45)
        lo = sum(1 for v in coh.values() if v < 0.30)
        log(f"  細產業黏著度：{len(coh)} 組　可信(>=0.45) {hi}　"
            f"參考用(<0.30) {lo}")
    return {k: [v[0], v[1], coh[k]] if k in coh else [v[0], v[1]]
            for k, v in sub.items()}


def _fut_day(d: str):
    """當日股票期貨成交量前 30 名（標的）＋ 指數期貨口數。見 futures.py。
    輸出 {"s": [[標的, 約當張, 標準型口, 小型口], …], "i": {"TX": 口, …}}。"""
    p = DATA_DIR / "_fut" / f"{d}.json"
    if not p.exists():
        return None
    j = json.loads(p.read_text(encoding="utf-8"))
    top = sorted(j.get("s", {}).items(), key=lambda kv: -kv[1][0])[:30]
    cp = DATA_DIR / "_fut" / "_contracts.json"
    names = {}
    if cp.exists():
        for v in json.loads(cp.read_text(encoding="utf-8")).values():
            if len(v) > 2:
                names[v[0]] = v[2]
    # 第五格是標的簡稱：ETF（0050 等）不在個股清單裡，畫面靠它顯示名字。
    return {"s": [[sid, v[0], v[1], v[2], names.get(sid, "")] for sid, v in top],
            "i": j.get("i", {})}


def _prev_vol(days: dict, dates: list, sid: str):
    """dates 的倒數第二天該股的成交量（張）；沒有就 None。"""
    if len(dates) < 2:
        return None
    r = days[dates[-2]].get(sid)
    return round(r[8] / 1000) if r and len(r) > 8 and r[8] else None


def _sum_or_none(vs: list):
    """加總；全部都是 None（法人還沒發布）就回 None，不要變成 0。"""
    xs = [v for v in vs if v is not None]
    return round(sum(xs), 2) if xs else None


def _revenue() -> dict:
    """月營收（接到單）：近 13 個月營收＋年增，以及三個訊號。見 revenue.py。

    回傳 {"m": [13 個月], "s": {代號: [營收13(億), 年增13(%), 創N個月新高, 訊號]}}。
    訊號字串：h＝創 12 個月以上新高、a＝年增加速（近 3 月平均年增 ≥20% 且比前 3 月高 5 個百分點以上）、
    t＝年增轉正（前 3 個月都衰退、本月成長）。

    2026-10-25 使用者說「營收圖上架」：上線版也帶（個股面板的月營收柱狀圖＋歷年單月營收折線圖）。
    """
    base = DATA_DIR / "_rev"
    fs = sorted(base.glob("20??-??.json")) if base.exists() else []
    if len(fs) < 13:
        return {}
    months = [f.stem for f in fs][-38:]                    # 訊號只看近 37 個月（回補到 2021 只給歷年折線圖用）；多抓 1 個月給公布中的月份
    tab = {mo: json.loads((base / f"{mo}.json").read_text(encoding="utf-8")) for mo in months}
    last = months[-1]
    # 2026-11-04 使用者「月營收不見」：每月 1～10 號新月份檔只有已公布的幾十家（11/03 只有 55 家），
    # 原本拿最新月份當名單，其他 1800 家整個消失。新月份家數不到上個月一半＝還在公布中：
    # 已公布的用到新月份，還沒公布的照舊停在上個月（row[4]=1，面板改讀 mp 那組月份）。
    # 2026-11-10：門檻原本是「不到一半」，結果 10 號前已經過半時，還沒公布的 680 家月營收整個消失（年、歷年也跟著沒了）→ 改成「比上個月少」就算公布中
    partial = len(months) >= 2 and len(tab[last]) < len(tab[months[-2]])
    full_m = months[:-1] if partial else months
    out = {}
    codes = list(tab[last]) + ([c for c in tab[full_m[-1]] if c not in tab[last]] if partial else [])
    for code in codes:
        late = partial and code not in tab[last]
        win = (full_m if late else months)[-37:]
        series = [(tab[mo].get(code) or [None, None, None, None]) for mo in win]
        rev = [r[1] for r in series]
        yoy = [r[3] for r in series]
        cur = rev[-1]
        if cur is None:
            continue
        hi = 0
        for k in range(len(rev) - 2, -1, -1):          # 往回數：連續幾個月都比這個月低
            if rev[k] is None or rev[k] >= cur:
                break
            hi += 1
        y = [v for v in yoy[-6:]]
        flags = ""
        if hi >= 12:
            flags += "h"
        if None not in y:
            a3, p3 = sum(y[-3:]) / 3, sum(y[-6:-3]) / 3
            if a3 >= 20 and a3 >= p3 + 5:
                flags += "a"
            if y[-1] > 0 and all(v < 0 for v in y[-4:-1]):
                flags += "t"
        out[code] = [[None if v is None else round(v / 1e5, 4) for v in rev[-13:]],   # 4 位＝到萬（2026-11-09 小公司改用萬顯示，原本 2 位只到百萬，萬會變成 9,100 這種假整數）
                     [None if v is None else round(v, 1) for v in yoy[-13:]], hi, flags] + ([1] if late else [])
    # 歷年單月營收（2026-10-25 使用者：每一年一條線、橫軸 1～12 月；先只開 REV_YEARLY_IDS 試）
    # data/_rev 回補到 2021-01；只取最近 5 個年度。{代號: {年: [12 個月，億，沒資料 null]}}
    yr = {}
    all_m = sorted(f.stem for f in fs)
    years = sorted({mo[:4] for mo in all_m})[-5:]
    ids = REV_YEARLY_IDS or list(out)
    cache = {mo: (tab.get(mo) or json.loads((base / f"{mo}.json").read_text(encoding="utf-8"))) for mo in all_m if mo[:4] in years}
    for code in ids:
        per = {}
        for y in years:
            row = []
            for k in range(1, 13):
                r = (cache.get(f"{y}-{k:02d}") or {}).get(code)
                row.append(None if not r or r[1] is None else round(r[1] / 1e5, 4))
            if any(v is not None for v in row):
                per[y] = row
        if per:
            yr[code] = per
    res = {"m": months[-13:], "s": out, "y": yr}
    if partial:
        res["mp"] = full_m[-13:]
    return res


FIN_Q = 12      # 個股頁「價值面」季資料顯示幾季（3 年）


def _fin() -> dict:
    """季 EPS／季營收／利潤率（2026-10-29 使用者：個股頁價值面要 EPS、季 EPS 與季營收，毛利率、營益率一併處理）。

    來源 data/_eps/<YYYY>Q<n>.json（eps.py，觀測站綜合損益表彙總表，年初累計），單季＝本季累計 − 上季累計。
    最新一季財報還沒出來時，季營收先用月營收三個月加總（data/_rev）補上、EPS 與利潤率留空，畫面標「月營收加總」。
    回傳 {"q": [季別], "s": {代號: [EPS, 營收(億), 營收年增%, 毛利率, 營業費用率, 營益率, 淨利率, 月營收補的(1/0)]}（每項 FIN_Q 個）,
          "y": {代號: [[年, 全年或累計 EPS, 幾季], …近 5 年]}}
    """
    base = DATA_DIR / "_eps"
    fs = sorted(base.glob("20??Q?.json")) if base.exists() else []
    if not fs:
        return {}
    cum = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in fs}
    qs = sorted(cum)

    def prev(q):
        y, n = int(q[:4]), int(q[5])
        return f"{y}Q{n - 1}" if n > 1 else None

    def single(code, q, k):
        """單季值：第 k 欄（0 EPS、1 營收、2 毛利、3 營業費用、4 營業利益、5 稅前、6 母公司淨利）。"""
        r = (cum.get(q) or {}).get(code)
        if not r or r[k] is None:
            return None
        p = prev(q)
        if p is None:
            return r[k]
        rp = (cum.get(p) or {}).get(code)
        if not rp or rp[k] is None:
            return None
        return r[k] - rp[k]

    # 季營收備援：財報還沒出來的季（最新一季陸續公布中，例：10 月底 2026Q3 只有 42 家）用月營收三個月加總
    rev_dir = DATA_DIR / "_rev"
    _mq = {}

    def mq(q):
        if q not in _mq:
            yy, nn = int(q[:4]), int(q[5])
            mfs = [rev_dir / f"{yy}-{m:02d}.json" for m in range(3 * nn - 2, 3 * nn + 1)]
            d = None
            if all(f.exists() for f in mfs):
                mm = [json.loads(f.read_text(encoding="utf-8")) for f in mfs]
                d = {c: sum(t[c][1] for t in mm) for c in mm[-1] if all(c in t and t[c][1] is not None for t in mm)}
            _mq[q] = d or {}
        return _mq[q]

    last = qs[-1]
    nxt = f"{last[:4]}Q{int(last[5]) + 1}" if last[5] != "4" else f"{int(last[:4]) + 1}Q1"
    show = (qs + ([nxt] if mq(nxt) else []))[-FIN_Q:]
    codes = set(cum[qs[-2]] if len(qs) > 1 else {}) | set(cum[last]) | set(mq(show[-1]))

    def qrev(code, q):
        """(單季營收 千元, 是不是月營收補的)"""
        v = single(code, q, 1)
        if v is not None:
            return v, 0
        v = mq(q).get(code)
        return (v, 1) if v is not None else (None, 0)

    # ── 資本報酬、現金流、財務體質（2026-11-10 使用者）：fin_more.py 的資產負債表（季底餘額）、現金流量表（年初累計） ──
    import fin_more
    BS, CF = fin_more.load("bs"), fin_more.load("cf")
    import xbrl_more
    XB = xbrl_more.load()          # 資本支出（年初累計）、合約負債（季底），見 xbrl_more.py

    def xbv(code, q, k, single_q):
        r = (XB.get(q) or {}).get(code)
        if not r or r[k] is None:
            return None
        if k == 1 or not single_q:
            return r[k]
        p = prev(q)
        if p is None:
            return r[k]
        rp = (XB.get(p) or {}).get(code)
        return None if not rp or rp[k] is None else r[k] - rp[k]

    def qprev(q):
        """上一季（Q1 的上一季是去年 Q4）；資產負債表是餘額，平均要用上一季季底"""
        y, n = int(q[:4]), int(q[5])
        return f"{y}Q{n - 1}" if n > 1 else f"{y - 1}Q4"

    def cumv(code, q, k):
        r = (cum.get(q) or {}).get(code)
        return r[k] if r and len(r) > k else None

    def ni_all(code, q, single_q):
        """本期淨利（含非控制權益）；舊資料沒有這欄就用母公司淨利"""
        if single_q:
            a, p = cumv(code, q, 7), prev(q)
            if a is not None and (p is None or cumv(code, p, 7) is not None):
                return a - (cumv(code, p, 7) if p else 0)
            return single(code, q, 6)
        v = cumv(code, q, 7)
        return v if v is not None else cumv(code, q, 6)

    def bsv(code, q, k):
        r = (BS.get(q) or {}).get(code)
        return r[k] if r else None

    def avg2(a, b):
        return (a + b) / 2 if a is not None and b is not None else b

    def cfv(code, q, single_q, k=0):
        """現金流量表第 k 欄（0 營業、1 投資、2 籌資），單季＝本季累計 − 上季累計"""
        r = (CF.get(q) or {}).get(code)
        if not r or r[k] is None:
            return None
        p = prev(q) if single_q else None
        if p is None:
            return r[k]
        rp = (CF.get(p) or {}).get(code)
        return None if not rp or rp[k] is None else r[k] - rp[k]

    def pct(a, b):
        return None if a is None or not b or b <= 0 else round(a / b * 100, 1) or 0.0

    def oku(v):
        return None if v is None else round(v / 1e5, 2)

    def more(code, q, single_q, n_q):
        """[ROE, ROA（年化 %）, 營業現金流（億）, 營業現金流對淨利比 %, 負債比 %, 流動資產, 非流動資產, 流動負債, 非流動負債, 權益總計（億）,
            資本支出 ÷ 營業現金流 %, 合約負債（億）, 投資現金流, 籌資現金流, 自由現金流（營業−資本支出）, 淨現金流, 資本支出（億）, 合約負債佔營收 %]"""
        if single_q:
            nip, ni, k, base = single(code, q, 6), ni_all(code, q, True), 4, qprev(q)
        else:
            nip, ni, k, base = cumv(code, q, 6), ni_all(code, q, False), 4 / n_q, f"{int(q[:4]) - 1}Q4"
        eq, ta = avg2(bsv(code, base, 6), bsv(code, q, 6)), avg2(bsv(code, base, 2), bsv(code, q, 2))
        ocf, icf, fnc = cfv(code, q, single_q, 0), cfv(code, q, single_q, 1), cfv(code, q, single_q, 2)
        capex = xbv(code, q, 0, single_q)
        # 2026-11-10 使用者：淨現金流＝營業＋投資＋籌資（不含匯率影響）；資本支出% ＝ 資本支出 ÷ 營業現金流；
        # 自由現金流＝營業現金流 − 資本支出（放在「資本支出」那段，跟資本支出同一張圖）
        fcf = None if ocf is None or capex is None else ocf - capex
        # 合約負債佔營收（2026-11-10 使用者）：季＝÷ 單季營收、年＝÷ 全年（或前 N 季累計）營收
        clv = xbv(code, q, 1, single_q)
        rvq = single(code, q, 1) if single_q else cumv(code, q, 1)
        ncf = None if ocf is None or icf is None or fnc is None else ocf + icf + fnc
        return [pct(None if nip is None else nip * k, eq), pct(None if ni is None else ni * k, ta),
                oku(ocf), pct(ocf, ni) if ni and ni > 0 else None,
                pct(bsv(code, q, 5), bsv(code, q, 2)),
                oku(bsv(code, q, 0)), oku(bsv(code, q, 1)), oku(bsv(code, q, 3)), oku(bsv(code, q, 4)), oku(bsv(code, q, 7)),
                pct(capex, ocf), oku(xbv(code, q, 1, single_q)),
                oku(icf), oku(fnc), oku(fcf), oku(ncf), oku(capex), pct(clv, rvq)]

    out, yr, ann = {}, {}, {}
    ya = sorted({q[:4] for q in qs})[-6:]
    for code in codes:
        row = [[] for _ in range(8)]
        for q in show:
            e = single(code, q, 0)
            rv, filled = qrev(code, q)
            rv0, _ = qrev(code, f"{int(q[:4]) - 1}Q{q[5]}")

            def ratio(k):
                v = None if filled or not rv or rv <= 0 else single(code, q, k)
                return None if v is None else (round(v / rv * 100, 1) or 0.0)      # or 0.0：不要出現 -0.0
            row[0].append(None if e is None else round(e, 2))
            row[1].append(None if rv is None else round(rv / 1e5, 4))
            row[2].append(None if (rv is None or not rv0 or rv0 <= 0) else (round((rv / rv0 - 1) * 100, 1) or 0.0))
            row[3].append(ratio(2)); row[4].append(ratio(3)); row[5].append(ratio(4)); row[6].append(ratio(6))
            row[7].append(filled)
        # 金融業（銀行、證券、保險、金控）彙總表沒有毛利、營業利益，「收入」定義也跟一般公司不同（含投資損益，單季可以差好幾倍）
        # → 只留 EPS，營收與利潤率清空，畫面就只畫 EPS（2026-10-29：富邦金單季「收入」38 億～1,246 億）
        fin_co = all(single(code, q, 2) is None and single(code, q, 4) is None for q in qs[-8:] if code in cum.get(q, {}))
        if fin_co:
            for k in range(1, 8):
                row[k] = [None] * len(show)
        # 2026-11-04 使用者：EPS 要能看「近四季」→ 第 9 欄＝每季往回加總四季的 EPS（本季累計＋去年全年−去年同期累計）
        tt = []
        for q in show:
            a_, y0 = (cum.get(q) or {}).get(code), int(q[:4]) - 1
            b_, c_ = (cum.get(f"{y0}Q4") or {}).get(code), (cum.get(f"{y0}Q{q[5]}") or {}).get(code)
            if not a_ or a_[0] is None:
                tt.append(None)
            elif q[5] == "4":
                tt.append(round(a_[0], 2))
            else:
                tt.append(None if not (b_ and c_) or None in (b_[0], c_[0]) else round(a_[0] + b_[0] - c_[0], 2))
        row.append(tt)
        # 第 10～19 欄（2026-11-10）：ROE、ROA、營業現金流、營業現金流對淨利比、負債比、流動資產、非流動資產、流動負債、非流動負債、權益總計
        mq_ = [more(code, q, True, 1) for q in show]
        for j in range(18):
            row.append([m[j] for m in mq_])
        if any(v is not None for v in row[0]) or any(v is not None for v in row[1]):
            out[code] = row
        # 年度（2026-11-04 使用者：利潤率、費用率、EPS 要能切「年」）：該年最後一季的年初累計，當年還沒結束＝前 N 季
        ar = []
        for yy in ya:
            got = [q for q in qs if q[:4] == yy and (cum[q].get(code) or [None])[0] is not None]
            if not got:
                ar.append(None)
                continue
            q = got[-1]
            r = cum[q][code]
            r0 = (cum.get(f"{int(yy) - 1}Q{q[5]}") or {}).get(code)
            rv = None if fin_co else r[1]

            def ar_ratio(k):
                return None if not rv or rv <= 0 or r[k] is None else (round(r[k] / rv * 100, 1) or 0.0)
            ar.append([round(r[0], 2), None if rv is None else round(rv / 1e5, 4),
                       None if (rv is None or not r0 or not r0[1] or r0[1] <= 0) else (round((rv / r0[1] - 1) * 100, 1) or 0.0),
                       ar_ratio(2), ar_ratio(3), ar_ratio(4), ar_ratio(6), int(q[5])] + more(code, q, False, int(q[5])))
        if any(ar):
            ann[code] = ar
        # 年度 EPS：該年最後一個有資料的季的累計值（Q4＝全年）
        ys = []
        for yy in sorted({q[:4] for q in qs})[-5:]:
            got = [q for q in qs if q[:4] == yy and code in cum[q] and cum[q][code][0] is not None]
            if got:
                ys.append([int(yy), cum[got[-1]][code][0], int(got[-1][5])])
        if ys:
            yr[code] = ys
    # 同業損益基期比較（2026-10-31 同事同事）：只吃財報。全年＝Q4 累計；近四季＝最近一季累計＋去年全年−去年同期累計。
    # 「最近一季」取已有上千家公布的那季，整組才比得起來（季報公布期間只有少數幾家的新一季）。
    yrs = [y_ for y_ in sorted({q[:4] for q in qs}) if f"{y_}Q4" in cum][-5:]
    lq = [q for q in qs if len(cum[q]) >= 1000][-1]

    def peer(vals):
        if not vals or vals[1] is None or vals[1] <= 0:
            return None
        return [round(vals[1] / 1e5, 1)] + [None if vals[k] is None else (round(vals[k] / vals[1] * 100, 1) or 0.0) for k in (2, 4, 6)]

    def ttm(code):
        a_ = cum[lq].get(code)
        if lq[5] == "4":
            return a_
        y0 = int(lq[:4]) - 1
        b_, c_ = cum.get(f"{y0}Q4", {}).get(code), cum.get(f"{y0}Q{lq[5]}", {}).get(code)
        if not (a_ and b_ and c_):
            return None
        return [None if None in (a_[k], b_[k], c_[k]) else a_[k] + b_[k] - c_[k] for k in range(7)]

    pv = {}
    for code, row in out.items():
        if all(v is None for v in row[1]):                    # 金融業上面清空了
            continue
        r_ = [peer(cum[f"{y_}Q4"].get(code)) for y_ in yrs] + [peer(ttm(code))]
        if any(r_):
            pv[code] = r_
    y1, n1 = int(lq[:4]), int(lq[5])
    t0 = f"{y1 - 1}Q{n1 + 1}" if n1 < 4 else f"{y1}Q1"
    try:
        import margin_cost
        mgc = margin_cost.latest()
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 融資推估算不出來（{e}），個股頁這段不顯示。")
        mgc = {}
    try:                                                      # 每天一份（2026-11-07 使用者：頁面跟著頁首日期），近 60 個交易日
        import margin_cost
        mgh = margin_cost.history(110)   # 2026-11-08 頁首放寬到 7/1 起，涵蓋整段
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 融資逐日推估算不出來（{e}），看舊日期時融資維持率不顯示。")
        mgh = {}
    # ── 選股專區（2026-11-10 使用者）：每檔基本面指標的 [近一季, 近一年, 近二年平均, 近三年平均, 近五年平均] ──
    # 近一季＝最新一季（單季，ROE／ROA 年化）；近一年＝最近一個完整年度；近 N 年平均＝最近 N 個完整年度的平均（有一年缺就不算）。
    # 成長率一律跟去年同期比（季＝去年同季、年＝前一年），基期 ≤ 0 不算；每股營收／每股營業利益用 data/_xd 的股本（÷ 面額 10 元）換算股數。
    XDQ = {}
    for f in sorted((DATA_DIR / "_xd").glob("20??Q?.json")):
        try:
            XDQ[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        except Exception:                                     # noqa: BLE001
            pass

    def shares(code, q):
        r = (XDQ.get(q) or {}).get(code)
        return r[13] / 10 if r and len(r) > 13 and r[13] else None

    def gr(a, b):
        return None if a is None or b is None or b <= 0 else (a / b - 1) * 100

    def div(a, b):
        return None if a is None or not b or b <= 0 else a / b

    SK = ["gm", "om", "nm", "roa", "roe", "dr", "ocn", "g_rev", "g_rps", "g_oi", "g_ops", "g_ni", "g_eps", "g_roa", "g_roe", "g_ocf", "cpx", "clb", "clr"]

    def level(code, q, single_q, fin_co):
        """一期的水準值＋算成長率要的金額"""
        if single_q:
            rv, gp, oi, ni, ep = (single(code, q, k) for k in (1, 2, 4, 6, 0))
        else:
            rv, gp, oi, ni, ep = (cumv(code, q, k) for k in (1, 2, 4, 6, 0))
        m = more(code, q, single_q, 4 if not single_q else 1)
        sh = shares(code, q)
        rr = None if fin_co or rv is None or rv <= 0 else rv
        return {"gm": None if rr is None or gp is None else gp / rr * 100, "om": None if rr is None or oi is None else oi / rr * 100,
                "nm": None if rr is None or ni is None else ni / rr * 100, "roa": m[1], "roe": m[0], "dr": m[4], "ocn": m[3],
                "cpx": m[10], "clb": m[11], "clr": m[17],
                "_rev": None if fin_co else rv, "_oi": None if fin_co else oi, "_ni": ni, "_eps": ep, "_ocf": m[2],
                "_rps": None if fin_co else div(rv, sh), "_ops": None if fin_co else div(oi, sh)}

    def growth(a, b):
        return {"g_rev": gr(a["_rev"], b["_rev"]), "g_rps": gr(a["_rps"], b["_rps"]), "g_oi": gr(a["_oi"], b["_oi"]),
                "g_ops": gr(a["_ops"], b["_ops"]), "g_ni": gr(a["_ni"], b["_ni"]), "g_eps": gr(a["_eps"], b["_eps"]),
                "g_roa": gr(a["roa"], b["roa"]), "g_roe": gr(a["roe"], b["roe"]), "g_ocf": gr(a["_ocf"], b["_ocf"])}

    scr = {}
    for code in codes:
        qd = [q for q in qs if (cum.get(q) or {}).get(code)]
        if not qd:
            continue
        fin_co = all(single(code, q, 2) is None and single(code, q, 4) is None for q in qd[-8:])
        qL = qd[-1]
        a = level(code, qL, True, fin_co)
        a.update(growth(a, level(code, f"{int(qL[:4]) - 1}Q{qL[5]}", True, fin_co)))
        ys = [int(q[:4]) for q in qd if q[5] == "4"]
        yl = {}
        for y_ in ys[-6:]:
            v = level(code, f"{y_}Q4", False, fin_co)
            v.update(growth(v, level(code, f"{y_ - 1}Q4", False, fin_co)) if (y_ - 1) in ys else {k: None for k in SK if k.startswith("g_")})
            yl[y_] = v
        yk = sorted(yl)

        def avg(k, n):
            if len(yk) < n:
                return None
            vs = [yl[y_][k] for y_ in yk[-n:]]
            return None if any(v is None for v in vs) else sum(vs) / n

        row = []
        for k in SK:
            vals = [a.get(k), yl[yk[-1]].get(k) if yk else None, avg(k, 2), avg(k, 3), avg(k, 5)]
            row.append([None if v is None else round(v, 2) for v in vals])
        if any(v is not None for r_ in row for v in r_):
            scr[code] = row
    try:
        import listing
        lsd = listing.load()
        osh = listing.load_shares()
    except Exception:                                         # noqa: BLE001
        lsd, osh = {}, {}
    return {"q": show, "s": out, "y": yr, "py": yrs + ["近四季"], "pv": pv, "pt": f"{t0}～{lq}", "mgc": mgc, "mgh": mgh, "ya": ya, "a": ann,
            "scr": {"k": SK, "s": scr, "ls": lsd, "os": osh}}


# 歷年單月營收折線圖開給哪些股票（空 list＝全部）。2026-10-25 使用者：先 3017 試，同天改成全部股票。
REV_YEARLY_IDS = []


def _branches() -> dict:
    """2026-11-19 使用者：對外版不提供主力分點、隔日沖、券商／機構報告，相關程式已刪除；留空讓網頁照舊讀得到這個欄位。"""
    return {}


def _flip() -> dict:
    """2026-11-19 使用者：對外版不提供主力分點、隔日沖、券商／機構報告，相關程式已刪除；留空讓網頁照舊讀得到這個欄位。"""
    return {}


def _broker() -> dict:
    """2026-11-19 使用者：對外版不提供主力分點、隔日沖、券商／機構報告，相關程式已刪除；留空讓網頁照舊讀得到這個欄位。"""
    return {}


def _mkt(dates: list) -> dict:
    """首頁市場儀表：{日期: {tx, otc, sox, mr, mmth, ndth, b60, b200, ...}}。見 market_extra.bundle()。
    2026-10-24 使用者核准上架（線上版也帶）。"""
    try:
        import market_extra
        return market_extra.bundle(dates)
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 市場儀表算不出來（{e}），首頁不顯示。")
        return {}


def _mkix() -> dict:
    out = {}
    for k, f in (("tx", "taiex"), ("otc", "otc"), ("sox", "sox"), ("spx", "spx"), ("dji", "dji"), ("ixic", "ixic")):
        try:
            d = json.loads((DATA_DIR / "_mkt" / f"{f}.json").read_text(encoding="utf-8"))
            out[k] = [[x, round(float(d[x]), 2)] for x in sorted(d)[-260:] if d[x]]
        except Exception as e:                                # noqa: BLE001
            log(f"  [注意] 指數歷史 {f} 讀不到（{e}），首頁 {k} 不畫均線。")
    return out


def _trend(dates: list) -> dict:
    """趨勢小標籤（2026-10-24 本機試做，上線版不帶）：{日期: {代號: 數字}}。見 trend_tags.py。"""
    import os
    if os.environ.get("FLOW_RELEASE") == "1":
        return {}
    try:
        import trend_tags
        return trend_tags.compute(dates)
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 趨勢標籤算不出來（{e}），不顯示。")
        return {}


def _gwatch(dates: list) -> dict:
    """族群觀察：每檔準備度（離頸線、量比、漲停、突破 60 日高），2026-10-25 本機試做，上線版不帶。見 group_watch.readiness()。只算最近 20 天。"""
    import os
    if os.environ.get("FLOW_RELEASE") == "1":
        return {}
    try:
        import group_watch
        return group_watch.readiness(dates[-20:])
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 族群觀察名單算不出來（{e}），不顯示。")
        return {}


def _fcst() -> dict:
    """2026-11-19 使用者：對外版不提供法人預估（法律考量），forecast.py 已刪除；留空讓網頁照舊讀得到這個欄位。"""
    return {}


def _hidden_supported() -> bool:
    """這次建置用的網頁範本會處理隱藏股嗎？本機預覽用 src/，上線版用 release/（見 build.py）。"""
    import os
    if os.environ.get("FLOW_RELEASE") != "1":
        return True
    t = ROOT / "release" / "template.html"
    return t.exists() and "BUNDLE.hidden" in t.read_text(encoding="utf-8")


def _hidden(gindex: dict) -> dict:
    if not _hidden_supported():
        return {}
    hc = {}
    p = DATA_DIR / "_dash" / "hidden_class.json"
    if p.exists():
        try:
            hc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                                      # noqa: BLE001
            hc = {}
    st = gindex.get("stocks", {})
    return {sid: [(hc.get(sid) or {}).get("name") or st.get(sid, {}).get("n", sid),
                  (hc.get(sid) or {}).get("theme", ""), (hc.get(sid) or {}).get("sub", "")]
            for sid in sorted(excluded_ids())}


def _reports() -> dict:
    """2026-11-19 使用者：對外版不提供主力分點、隔日沖、券商／機構報告，相關程式已刪除；留空讓網頁照舊讀得到這個欄位。"""
    return {}


def _etf() -> list:
    """主動式 ETF 的持股與逐日進出。

    **這是「單一經理人的實際買賣」**，跟三大法人買賣超不同——法人買超是
    整個市場所有外資／投信的合計，看不出是誰在買；PCF 看得到一檔基金的
    完整部位與每日變化，而且是法規強制揭露的，不是推估。
    """
    base = DATA_DIR / "_etf"
    if not base.exists():
        return []
    import etf_pcf
    out = []
    for fund, (code, name) in etf_pcf.FUNDS.items():
        # 只取日期開頭的檔。同一個資料夾還有 _pub.json（發布時間），
        # glob("*.json") 會把它當成「最新一份持股」讀進來——"_" 排在數字後面。
        fs = sorted((base / fund).glob("2*.json")) if (base / fund).exists() else []
        if len(fs) < 2:
            continue
        cur = json.loads(fs[-1].read_text(encoding="utf-8"))
        prev = json.loads(fs[-2].read_text(encoding="utf-8"))
        rows = _etf_rows(cur, prev)
        # 每一天的異動（2026-11-06 使用者：切換日期時 ETF 要跟著變）：近 30 個持股日，各自跟前一份比
        days = {}
        for a0, b0 in list(zip(fs[:-1], fs[1:]))[-30:]:
            try:
                c1 = json.loads(b0.read_text(encoding="utf-8")); p1 = json.loads(a0.read_text(encoding="utf-8"))
                days[b0.stem] = {"prev": a0.stem, "n": len(c1), "rows": _etf_rows(c1, p1)}
            except Exception:
                pass
        # 持股檔數的近期軌跡，看得出經理人是在集中還是分散
        hist = []
        for f in fs[-20:]:
            try:
                hist.append([f.stem, len(json.loads(f.read_text(encoding="utf-8")))])
            except Exception:
                pass
        out.append({"code": code, "name": name,
                    "date": fs[-1].stem, "prev": fs[-2].stem,
                    "n": len(cur), "rows": rows, "hist": hist, "days": days})
    if out:
        log("  主動 ETF：" + "　".join(
            f"{x['code']} {x['n']} 檔（{x['date']}）" for x in out))
    return out


def _etf_rows(cur: dict, prev: dict) -> list:
    """一份持股跟前一份比：[代號, 名稱, 張數, 權重, 張數變動, 變動%, 權重變動, 種類 new/up/dn/flat/rm]。"""
    rows = []
    for sid, v in cur.items():
        nm, sh, w = v[0], v[1], v[2] or 0
        if sid in prev:
            p0 = prev[sid][1]
            d = sh - p0
            kind = "up" if d > 0 else "dn" if d < 0 else "flat"
            pct = (d / p0 * 100) if p0 else None
            dw = round(w - (prev[sid][2] or 0), 2)
        else:
            d, kind, pct, dw = sh, "new", None, round(w, 2)
        rows.append([sid, nm, sh, round(w, 2), d, (None if pct is None else round(pct, 2)), dw, kind])
    for sid, v in prev.items():
        if sid not in cur:
            rows.append([sid, v[0], 0, 0, -v[1], -100.0, round(-(v[2] or 0), 2), "rm"])
    return rows


def _etf_daily(keep: int = 60) -> dict:
    """主動 ETF 每天買了誰（2026-10-27 使用者：小標籤要有「981A買」「403A買」）。
    {日期: {代號: [[簡稱, 增加張數, 前一份張數（0＝新建倉）], ...]}}；只記買進（新建倉＋加碼），減碼／出清不記。
    日期＝持股的 TranDate（跟交易日對齊，見 etf_pcf.py 開頭的說明）。"""
    base = DATA_DIR / "_etf"
    if not base.exists():
        return {}
    import etf_pcf
    out = {}
    for fund, (code, _name) in etf_pcf.FUNDS.items():
        fs = sorted((base / fund).glob("2*.json")) if (base / fund).exists() else []
        fs = fs[-(keep + 1):]
        short = code[2:] if code.startswith("00") else code
        prev = None
        for f in fs:
            try:
                cur = json.loads(f.read_text(encoding="utf-8"))
            except Exception:                                  # noqa: BLE001
                prev = None
                continue
            if prev is not None:
                for sid, v in cur.items():
                    if not (len(sid) == 4 and sid.isdigit()):
                        continue
                    p0 = prev.get(sid)
                    d = v[1] - (p0[1] if p0 else 0)
                    if d > 0:
                        out.setdefault(f.stem, {}).setdefault(sid, []).append([short, d, p0[1] if p0 else 0])
            prev = cur
    return out


def _sec_coh(days: dict, idx_all: dict) -> dict:
    """{產業別名: 黏著度}。產業別＝細產業的父層，也是板塊。"""
    from collections import defaultdict
    sec = defaultdict(list)
    for sid, par in load_mdj()["primary"].items():
        sec[par].append(sid)
    g = {k: [k, v] for k, v in sec.items()}
    return neighbors.cohesion(days, idx_all, g)


def _mdj_parent() -> dict:
    """{細產業代碼: 產業別名稱}"""
    if custom_class():
        load_mdj()
        return dict(_MDJ.get("custom_parent", {}))
    base = DATA_DIR / "_mdj"
    try:
        tree = json.loads((base / "tree.json").read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for p in tree:
        out[p["code"]] = p["name"]
        for k in p["kids"]:
            out[k[0]] = p["name"]
    # 合併後的名稱（跟 load_mdj() 一致）：細產業的上層也要改，不然族群進榜的成員會對不起來
    mg = merge_map()
    if mg:
        out = {c: mg.get(n, n) for c, n in out.items()}
    # 升級成產業別的細產業，上層就是它自己（跟 load_mdj() 一致）
    prom = set(promoted_subs())
    if prom:
        try:
            ind = json.loads((base / "industries.json").read_text(encoding="utf-8"))
            for code, v in ind.items():
                if v[0] in prom:
                    out[code] = v[0]
        except Exception:                                     # noqa: BLE001
            pass
    return out


def _themes(gindex: dict) -> dict:
    """{藏鋒主題名: [股號…]}　板塊改用 MoneyDJ 之後，主題只剩這裡還留著。"""
    out = {}
    for sid, meta in (gindex.get("stocks") or {}).items():
        i = (meta or {}).get("i") or ""
        if meta.get("m") == "tw" and i.startswith("藏鋒"):
            out.setdefault(i.replace("藏鋒 · ", "").strip(), []).append(sid)
    return {k: v for k, v in out.items() if len(v) >= 2}


def load_index() -> dict:
    """{日期: {close, chg, pts}}。大盤跟股價在同一個回應裡，由 twse.py 一併存下。
       2026-10-03 以前的舊快取沒有這一欄 → 該日就沒有大盤，畫面顯示「—」。
       要補跑 `python src/twse.py --index-backfill`。"""
    out = {}
    for d in twse.available():
        rec = json.loads((twse.OUT_DIR / f"{d}.json").read_text(encoding="utf-8"))
        if rec.get("index"):
            out[d] = rec["index"]
    return out


def load_margin() -> dict:
    """{日期: {股號: [融資餘額, 融券餘額, 融資前日, 融券前日]}}，單位張。"""
    out = {}
    for d in twse.margin_available():
        out[d] = json.loads((twse.MARGIN_DIR / f"{d}.json").read_text(encoding="utf-8"))["stocks"]
    return dict(sorted(out.items()))


def _mgv5(stocks: list) -> float | None:
    """板塊的融資 5 日變化金額（億元）＝ Σ(融資張數變化 × 收盤 × 1000)。

    成分股裡只要有人缺融資資料就跳過那一檔（不是當成 0）——
    當成 0 會讓「沒資料」和「融資沒變」混在一起。全部都缺就回 None。
    """
    tot, n = 0.0, 0
    for x in stocks:
        if x.get("mg5") is None or not x.get("price"):
            continue
        tot += x["mg5"] * 1000 * x["price"]
        n += 1
    return round(tot / 1e8, 2) if n else None


def sector_of(meta: dict, sid: str = "") -> tuple:
    """(板塊名, 大分類)。**MoneyDJ 產業別優先**，查不到才退回證交所產業別。

    2026-10-12 之前是「藏鋒主題優先」，改掉的理由見 load_mdj() 的註解。
    """
    pri = load_mdj()["primary"].get(sid)
    if pri:
        # 自訂分類啟用時，分組＝13 個自訂產業（① 底層能源… ⑬ 傳統化工與消費），
        # 下拉選單與排行榜才會依你的產業分組、依 ①→⑬ 順序排，不是一長串依字母排。
        if custom_class():
            return (pri, mdj_super.TABLE.get(pri, "其他"))
        # 大分類就叫「產業別」。**資料來源不該出現在使用者看得到的標籤上**——
        # 下拉選單會變成「MoneyDJ 產業別 / — MoneyDJ 產業別 全部 —」，
        # 同一個詞講三次，而且使用者要的是分類不是出處。
        return (pri, "產業別")
    i = (meta or {}).get("i") or ""
    if not i or i == "-":
        return ("未分類", "未分類")
    if i.startswith("藏鋒"):
        return (i.replace("藏鋒 · ", "").strip(), "藏鋒主題")
    # 「電子工業 · 半導體業」-> 板塊取最細的那段，大分類取第一段
    parts = [p.strip() for p in i.split("·") if p.strip()]
    if len(parts) >= 2:
        return (parts[-1], parts[0])
    return (parts[0], parts[0])


def build_model(date: str, days: dict, gindex: dict, picks_by_date: dict,
                margin: dict | None = None, idx_all: dict | None = None,
                partial_days: set | None = None) -> dict:
    dates = [d for d in days if d <= date]
    if not dates:
        return {}
    cur = days[date]
    gstocks = gindex.get("stocks", {})

    def window(n):
        return dates[-n:]

    w1, w5, w20 = window(1), window(5), window(20)

    def flow(sid, wnd, idx=3):
        """idx: 0外資 1投信 2自營 3三大法人合計。金額＝股數 × 當日收盤 / 1e8"""
        s = 0.0
        got = 0                       # 有幾天真的有法人資料；0 天＝整段都沒發布
        for d in wnd:
            r = days[d].get(sid)
            # r[idx] is None ＝ 那天是半天份（法人還沒發布）。**跳過，不要當 0。**
            # 當 0 會把那一天算進分母卻不算進分子，5 日／20 日累計被稀釋，
            # 而且畫面上看不出來少了一天。
            if r and r[idx] is not None and r[4]:
                s += r[idx] * r[4] / YI
                got += 1
        # **小數第四位，不是第二位。** 單位是億，round(…, 2) 等於解析度只到
        # 0.01 億＝100 萬——小型股的單日法人買賣超常常只有幾萬到幾十萬，
        # 全部會被四捨五入成 0.00，畫面上顯示「0 萬」而且柱子是平的。
        # 2026-10-08 實測：全市場「整段最大值」的最小值剛好就是 100 萬，
        # 那是被這一行壓出來的地板，不是真實分布。
        # 四位小數＝解析度 1 萬，成品只增加約 4%。
        # **整段都沒有資料就回 None，不是 0.0。** 半天份當日的 n1 若回 0.0，
        # 排行榜上全市場都是「0.0 億」、長條全空——看起來像「今天法人完全沒動」，
        # 實際是「還沒發布」（2026-10-13 15:40 使用者看到的就是這個）。
        if not got:
            return None
        return round(s, 4)

    def streak(sid):
        """連續同方向天數；正=連買，負=連賣。"""
        r = cur.get(sid)
        # r[3] 是 None＝那天是半天份（法人還沒發布）。不能當 0、也不能拿前一天的
        # 連買天數冒充今天的——回 None，畫面顯示「—」，等法人出來重跑會自動補。
        # （2026-10-13 15:20 實測：半天份直接 `None > 0` 丟 TypeError，整個建置中斷。）
        if r and r[3] is None:
            return None
        if not r or r[3] == 0:
            return 0
        sign = 1 if r[3] > 0 else -1
        n = 0
        for d in reversed(dates):
            x = days[d].get(sid)
            if not x or x[3] is None or x[3] == 0 or (1 if x[3] > 0 else -1) != sign:
                break
            n += 1
        return n * sign

    picks = picks_by_date.get(date, {})
    margin = margin or {}
    idx_all = idx_all or {}
    # 融資融券是**精確日期比對**，沒有往前找替代。
    # 證交所的融資餘額要等結算，約 21:00 才公布，而排程 19:00 就跑了——
    # 所以當天的融資常常是空的（隔天的排程會自動補）。
    # 全部是 None 時畫面上每一格都是「—」，看起來跟「有資料但沒變動」一樣，
    # 所以要把「這一天到底有沒有融資資料」帶到前端去標示。
    mg_today = margin.get(date, {})
    # 5 個交易日前的融資餘額，用來算變化
    mdates = [d for d in margin if d <= date]
    mg_prev5 = margin.get(mdates[-6], {}) if len(mdates) >= 6 else {}

    rows = {}
    excl = excluded_ids()                 # 分類調整表「從頁面排除」
    for sid, r in cur.items():
        # 瘦身隱藏股：一律不進族群與統計。但近 20 個交易日被選股站選中過的（HID_KEEP）
        # 保留個股資料當「孤兒」，讓搜尋找得到、個股面板打得開（使用者 2026-10-20 選方案 A）。
        if sid in excl and sid not in HID_KEEP:
            continue
        meta = gstocks.get(sid)
        if not meta or meta.get("m") != "tw":
            continue                      # 只處理藏鋒宇宙內的台股，才對得上選股
        p = picks.get(sid)
        # 5 日股價漲幅（用 5 個交易日前的收盤）
        c5 = None
        if len(dates) >= 6:
            old = days[dates[-6]].get(sid)
            if old and old[4]:
                c5 = round((r[4] / old[4] - 1) * 100, 2)
        rows[sid] = {
            "id": sid, "name": meta.get("n", sid),
            "price": r[4], "chg": r[5],
            # 成交金額（億）。舊快取沒有這欄 → None，畫面顯示「—」而不是 0。
            # 0 會被當成「今天沒成交」，跟「這天的資料還沒補」是兩回事。
            # 成交金額同理：小型股一天可能只成交幾百萬，2 位小數會失真
            "amt": (round(r[7] / 1e8, 4) if len(r) > 7 and r[7] else None),
            # 成交量（張）。[8] 是成交股數；舊快取沒有 → None。
            # v1＝法人當日買賣超（張），跟成交量放在同一個單位上看。
            "vol": (round(r[8] / 1000) if len(r) > 8 and r[8] else None),
            # 前一個交易日的成交量（張）。成交量排行榜要並排「昨天多少」，
            # 才看得出今天的量是放大還是原本就大。
            "pvol": _prev_vol(days, dates, sid),
            "v1": (round(r[3] / 1000) if r[3] is not None else None),
            # 外資、投信當日買賣超（張）。2026-12-04 使用者：個股頁法人買賣拆外資、投信（對內、對外都開放）。
            # 半天份（法人還沒發布）r[0]/r[1] 是 None → None，不當 0。
            "f1": (round(r[0] / 1000) if r[0] is not None else None),
            "t1": (round(r[1] / 1000) if r[1] is not None else None),
            "n1": flow(sid, w1), "n5": flow(sid, w5), "n20": flow(sid, w20),
            "streak": streak(sid), "fh": None, "badge": "",
            # 自建獨有：法人分項（5 日）
            "fg5": flow(sid, w5, 0), "it5": flow(sid, w5, 1), "dl5": flow(sid, w5, 2),
            "c5": c5,
            "mg": (mg_today.get(sid) or [None])[0],          # 融資餘額（張）
            "sh": (mg_today.get(sid) or [None, None])[1],     # 融券餘額（張）
            "mg5": (None if not mg_today.get(sid) or not mg_prev5.get(sid)
                    else round(mg_today[sid][0] - mg_prev5[sid][0])),
            "sr": (None if not mg_today.get(sid) or not mg_today[sid][0]
                   else round(mg_today[sid][1] / mg_today[sid][0] * 100, 2)),
            "hit": bool(p), "types": p["types"] if p else [],
            "strong": p["strong"] if p else False,
            "newhigh": p["newhigh"] if p else False,
            "r20": p["r"] if p else None,
            "gsector": meta.get("i", ""),
        }

    # --- 法人買超佔成交金額比重
    # 這是讓所有金額有分母的那一步。法人買超 10 億，在日成交 400 億的台積電是雜訊，
    # 在日成交 30 億的中小型股是主導力量——不除以成交金額就分不出這兩件事。
    # 用「淨買超 ÷ 成交金額」而非「買進 ÷ 成交金額」：我們手上只有淨額，
    # 而淨額佔比本來就是衡量「今天這檔的價格是不是被法人推動」比較直接的指標。
    # 流動性下限：成交金額低於 MIN_AMT 億就不算比重。
    # 2026-09-30 實測：不設下限時，當天幾乎沒成交的股票（宏碩系統、欣欣、紅木-KY
    # 成交金額都不到 0.05 億）會算出 ±100%，直接霸佔「佔比最高」榜首。
    # 那不是訊號，是分母太小的算術假象——而且包裝成訊號比沒有這個指標更糟。
    # 門檻取 0.1 億（1,000 萬）：出問題的是成交不到 0.05 億那種，0.1 億就擋得掉。
    # 一度設成 0.5 億，結果 1,679 檔只剩 576 檔通過——排掉了一千多檔中小型股。
    # 那違背初衷：**法人佔比最有價值的地方正是中小型股**，大型股的買超本來就看得出輕重。
    # 門檻設得太嚴等於把功能做掉，寧可保留邊緣案例，也不要為了乾淨砍掉主要用途。
    MIN_AMT = 0.1
    for x in rows.values():
        x["fpct"] = (None if not x["amt"] or x["amt"] < MIN_AMT or x["n1"] is None
                     else round(x["n1"] / x["amt"] * 100, 1))

    # --- 板塊加總
    buckets = {}
    for sid, x in rows.items():
        if sid in excl:
            # 隱藏股：入選旗標清掉，首頁、產業輪動、LINE 用的「在榜」都不會算到它；
            # 真正的入選紀錄在 BUNDLE.hist，搜尋結果與個股面板從那裡讀。
            x["hit"], x["types"], x["strong"], x["newhigh"] = False, [], False, False
            continue                      # 不進任何板塊 → 落在 orphans
        name, group = sector_of(gstocks.get(sid), sid)
        b = buckets.setdefault(name, {"name": name, "group": group, "stocks": []})
        b["stocks"].append(x)

    # 大盤同期漲幅。用完整的 idx_all（65 天）而不是畫面上的 46 天，
    # 否則最早那 5 個顯示日會算不出來——跟個股 c5 取 dates[-6] 是同一個基準。
    mkt5 = None
    if len(dates) >= 6:
        a = (idx_all.get(dates[-6]) or {}).get("close")
        b0 = (idx_all.get(date) or {}).get("close")
        if a and b0:
            mkt5 = round((b0 / a - 1) * 100, 2)

    sectors = []
    for b in buckets.values():
        st = sorted(b["stocks"], key=lambda x: (x["n5"] is None, -(x["n5"] or 0)))
        c5s = [x["c5"] for x in st if x["c5"] is not None]
        sectors.append({
            "name": b["name"], "group": b["group"],
            "n1": _sum_or_none([x["n1"] for x in st]),
            "n5": _sum_or_none([x["n5"] for x in st]),
            "n20": _sum_or_none([x["n20"] for x in st]),
            # 法人分項（5 日）加總。個股層本來就有，但停在那裡——
            # 板塊層只有三大法人合計，等於「外資買但投信賣」這種背離完全看不到，
            # 而合計恰好會把它抵銷成一個接近零的數字，比沒有還誤導。
            "fg5": round(sum((x.get("fg5") or 0) for x in st), 2),
            "it5": round(sum((x.get("it5") or 0) for x in st), 2),
            "dl5": round(sum((x.get("dl5") or 0) for x in st), 2),
            "chg1": round(sum(x["chg"] for x in st) / len(st), 2) if st else None,
            "chg5": round(sum(c5s) / len(c5s), 2) if c5s else None,
            # 融資 5 日變化，換算成**金額**（億元）。
            # 不能直接加總張數——不同股價的股票，一張代表的錢差好幾十倍，相加沒有意義。
            # 換成億元之後就跟「法人5日」同單位、可以並排看，而那個對照本身就是訊號：
            # 法人買＋融資增＝散戶在追；法人買＋融資減＝散戶退場、籌碼轉乾淨。
            "mgv5": _mgv5(st),
            # 相對大盤（百分點）。板塊漲 16% 在大盤漲 3% 和漲 15% 的時候是兩回事。
            # 注意兩邊的加權方式不同——見下方 rs5 的說明與規格 §5.2b。
            "rs5": (None if (mkt5 is None or not c5s)
                    else round(sum(c5s) / len(c5s) - mkt5, 2)),
            "pos": None,                      # Tide 自有演算法，自建不硬湊
            "streak": None,
            "total": len(st),
            "hits": sum(1 for x in st if x["hit"]),
            "stocks": st,
        })
    sectors.sort(key=lambda x: (x["n5"] is None, -(x["n5"] or 0)))

    in_sec = {x["id"] for s in sectors for x in s["stocks"]}
    orphans = [x for sid, x in rows.items() if sid not in in_sec]

    return {
        "date": date,
        "updated_at": f"{date} 官方資料",
        "margin_ok": bool(mg_today),
        "partial": date in (partial_days or ()),
        "market_chg": (idx_all.get(date) or {}).get("chg"),
        "market_chg5": mkt5,
        "market_idx": (idx_all.get(date) or {}).get("close"),
        "glacier_latest": max(picks_by_date) if picks_by_date else date,
        "lag": False,
        "pick_count": sum(1 for x in rows.values() if x["hit"]),
        "pick_in_tide": sum(1 for x in rows.values() if x["hit"]),
        "sector_hit": sum(1 for s in sectors if s["hits"] > 0),
        "sector_total": len(sectors),
        "sectors": sectors, "orphans": orphans,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "green_up": build.GREEN_IS_UP, "screener": build.SCREENER,
    }


def glacier_picks(gindex: dict) -> dict:
    """{日期: {股號: {types, strong, newhigh, r}}}，取自藏鋒月檔（台股）。"""
    gstocks = gindex.get("stocks", {})
    out = {}
    for f in sorted((DATA_DIR / "_glacier").glob("2*.json")):
        for r in json.loads(f.read_text(encoding="utf-8")):
            sid = r.get("id")
            meta = gstocks.get(sid)
            if not meta or meta.get("m") != "tw":
                continue
            p = out.setdefault(r["d"], {}).setdefault(
                sid, {"types": [], "strong": False, "newhigh": False, "r": None})
            t = r.get("t")
            if t and t not in p["types"]:
                p["types"].append(t)
            p["strong"] = p["strong"] or bool(r.get("s"))
            p["newhigh"] = p["newhigh"] or bool(r.get("h"))
            if r.get("r") is not None:
                p["r"] = r["r"]
    return out


def _infonews() -> list:
    """最新資訊頁的重大新聞（2026-10-31）：見 news_kw.py，新聞只有標題、媒體、時間、連結；重訊帶內文。"""
    try:
        import news_kw
        return news_kw.rows()
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 新聞讀不到（{e}），最新資訊這段會是空的。")
        return []


def _esb_names() -> dict:
    """興櫃股名（2026-11-07 使用者：報告清單裡的興櫃公司只顯示代號）：data/_esb 最新一份日檔 {代號: [名稱, …]}"""
    fs = sorted((ROOT / "data" / "_esb").glob("20??-??-??.json"))
    try:
        return {k: v[0] for k, v in json.loads(fs[-1].read_text(encoding="utf-8")).items() if v and v[0]} if fs else {}
    except (OSError, ValueError, IndexError, TypeError):
        return {}


def _title_tr() -> dict:
    """英文標題的中文譯文（2026-11-07 使用者：政策專區、重大新聞 SA、機構報告英文標題下面加一行中文）。
    src/title_tr.json 是手動確認過的；data/_tr/auto.json 之後給自動翻譯用（有的話一起併進來，手動的優先）"""
    out = {}
    for f in (ROOT / "data" / "_tr" / "news_tr.json", ROOT / "data" / "_tr" / "auto.json", Path(__file__).resolve().parent / "title_tr.json"):   # news_tr＝對內版推來的（2026-11-12）
        try:
            out.update(json.loads(f.read_text(encoding="utf-8")).get("t") or {})
        except (OSError, ValueError, AttributeError):
            pass
    return out


def _policy() -> list:
    """最新資訊頁的政策專區（2026-11-05）：白宮、S&P Global 的標題與連結，見 policy.py。"""
    try:
        import policy
        return policy.rows()
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 政策專區讀不到（{e}），最新資訊這段會是空的。")
        return []


def _idxw() -> dict:
    """大盤觀測的權值股（2026-11-05）：加權、櫃買成分股比重，推到最新收盤日與前一日。見 index_weights.py。抓不到就用上一次存的。"""
    try:
        import index_weights
        return index_weights.update() or index_weights.load()
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 權值股比重讀不到（{e}），大盤觀測不顯示權值股。")
        return {}


def _inst() -> list:
    """2026-11-19 使用者：對外版不提供主力分點、隔日沖、券商／機構報告，相關程式已刪除；留空讓網頁照舊讀得到這個欄位。"""
    return []


def _confcal() -> list:
    """法說會行事曆（2026-12-14 使用者）：見 conf_slides.py，[代號, 名稱, YYYYMMDD, 時間, 地點, 簡報檔名, 市場]"""
    try:
        import conf_slides
        return conf_slides.load_cal()
    except Exception:                                         # noqa: BLE001
        return []


def _conf() -> dict:
    try:
        import conf_slides
        return conf_slides.load()
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 法說會簡報清單讀不到（{e}），財報法說不顯示簡報。")
        return {}


TECH_N = 300      # 選股專區技術面：最近幾個交易日（200MA 要 200 天＋往前 20 天比上彎＋歷史 20 天）
TECH_N_TW = 540  # 2026-12-26 使用者：台股技術面（指標篩選、量價色帶）放倉庫裡全部歷史（2024-10-24 起約 529 個交易日）；美股仍用 TECH_N


def _tech() -> dict:
    """選股專區技術面（2026-11-10 使用者：潛在強勢、股價漲幅、均線組合、成交量能改成自己算，所有數字都能調）。

    畫面上的條件（均線天數、區間天數、倍數、漲幅範圍）都由瀏覽器即時算，所以這裡只給原始資料：
      {"d": [最近 TECH_N 個交易日], "s": {代號: [收盤[], 最高[], 最低[], 成交量[]]}（缺的日子是 null），
       "ix": {"tse": 加權指數收盤[], "otc": 櫃買指數收盤[]}, "mk": {代號: "tse"/"otc"}}
    網頁版拆成獨立一支、打開選股專區技術面才下載（web.py），不拖慢平常開頁。
    """
    od, gd = DATA_DIR / "_ohlc", DATA_DIR / "_gpx"
    # 2026-11-11 使用者：股價改用原本選股站資料庫的（src/gpx.py 每天下載），結果才會跟它一樣。
    # 選股站還沒更新到的日子（16:00 那次更新），用我們自己的收盤價補上；選股站完全沒有的股票也用我們的。
    ofs = {f.stem: f for f in od.glob("20??-??-??.json")}
    gfs = {f.stem: f for f in gd.glob("20??-??-??.json")}
    ds = sorted(set(ofs) | set(gfs))[-TECH_N_TW:]
    if not ds:
        return {}
    rd = lambda f: json.loads(f.read_text(encoding="utf-8")) if f else None  # noqa: E731
    gdays = [rd(gfs.get(d)) for d in ds]
    odays = [rd(ofs.get(d)) for d in ds]
    try:
        mk = json.loads((od / "market.json").read_text(encoding="utf-8"))
    except Exception:                                         # noqa: BLE001
        mk = {}
    gids = {c for d in gdays if d for c in d}
    ok = lambda c: len(c) == 4 and c.isdigit() and not c.startswith("00")  # noqa: E731
    ids = sorted({c for d in gdays + odays if d for c in d if ok(c)})
    s, ng = {}, 0
    for c in ids:
        if c in gids:      # 選股站有的股票：選股站有資料的日子照它（它缺的日子就留空），還沒更新到的日子用我們的
            rows = [(g.get(c) if g is not None else (o or {}).get(c)) for g, o in zip(gdays, odays)]
            ng += 1
        else:
            rows = [(o or {}).get(c) for o in odays]
        if sum(1 for r in rows if r) < 20:   # 2026-12-21 使用者：新上市股票（資料不足 60 天）選股站也會選，所以放寬到 20 天
            continue
        s[c] = [[None if not r else r[k] for r in rows] for k in (3, 1, 2)] + [[None if not r or r[4] is None else r[4] for r in rows]]   # 2026-12-22 成交量（張）保留小數
    log(f"  技術面股價：選股站 {ng} 檔，選股站到 {max(gfs) if gfs else '（沒有）'}，我們到 {max(ofs) if ofs else '（沒有）'}")
    try:
        gtx = json.loads((gd / "taiex.json").read_text(encoding="utf-8"))
    except Exception:                                         # noqa: BLE001
        gtx = {}
    ix = {}
    for k, f in (("tse", "taiex.json"), ("otc", "otc.json")):
        try:
            m = json.loads((DATA_DIR / "_mkt" / f).read_text(encoding="utf-8"))
        except Exception:                                     # noqa: BLE001
            m = {}
        ix[k] = [(gtx.get(d) if k == "tse" and gtx.get(d) else m.get(d)) for d in ds]
    return {"d": ds, "s": s, "ix": ix, "mk": {c: mk.get(c) for c in s if mk.get(c)}}


US_MIN_PX, US_MIN_AMT = 0, 0   # 美股篩選範圍（2026-12-03 使用者：全部美股，結果才跟公司美股程式一樣；原本是收盤 ≥ 2 美元、成交 ≥ 500 萬美元）


def _ustech() -> dict:
    """指標篩選「美股」（2026-12-03 使用者）：格式跟 _tech 一樣，大盤（ix.tse）換成標普 500，另外帶名稱、產業。

    資料是 src/usx.py 每天從公司美股資料庫整理的 data/_usx。範圍是最新一天有收盤價的普通股全部（約 5,500 檔，上市未滿 60 個交易日的不放）。網頁版拆成獨立一支、切到美股才下載（web.py）。
    """
    ud = DATA_DIR / "_usx"
    fs = sorted(ud.glob("20??-??-??.json"))[-TECH_N:]
    try:
        idx = json.loads((ud / "index.json").read_text(encoding="utf-8"))
    except Exception:                                         # noqa: BLE001
        return {}
    if len(fs) < 60:
        return {}
    ds = [f.stem for f in fs]
    days = [json.loads(f.read_text(encoding="utf-8")) for f in fs]
    last = days[-1]
    info = idx.get("stocks") or {}
    s = {}
    for c, r in last.items():
        if c not in info or r[3] < US_MIN_PX:
            continue
        amt = [d[c][3] * d[c][4] * 1000 for d in days[-20:] if c in d]
        if not amt or sum(amt) / len(amt) < US_MIN_AMT:
            continue
        rows = [d.get(c) for d in days]
        if sum(1 for x in rows if x) < 60:
            continue
        s[c] = [[None if not x else x[k] for x in rows] for k in (3, 1, 2)] + [[None if not x else x[4] for x in rows]]
    spx = idx.get("spx") or {}
    log(f"  美股技術面：{len(s)} 檔，{ds[0]} ~ {ds[-1]}")
    return {"d": ds, "s": s, "ix": {"tse": [spx.get(d) for d in ds]},
            "nm": {c: info[c][0] for c in s}, "sec": {c: info[c][1] for c in s if info[c][1]},
            "th": {c: info[c][2] for c in s if len(info[c]) > 2}}


# 美股子產業合併（2026-12-07 使用者：四大指數 524 檔分成 113 個子產業太零碎，很多只有 1、2 檔 → 相近的併起來，約 57 組）
# 左邊是美股資料庫的產業（usx 翻好的中文），右邊是產業觀測用的子產業；沒列到的（之後新出現的）照原本的名字
US_MERGE = {
    "特用化學": "化學", "化學": "化學", "農業資材": "化學",
    "鋼鐵": "金屬與礦業", "銅": "金屬與礦業", "黃金": "金屬與礦業",
    "娛樂": "媒體娛樂", "電玩與多媒體": "媒體娛樂", "廣告代理": "媒體娛樂",
    "網路內容與資訊": "網路平台",
    "旅遊服務": "旅遊休閒", "度假村與賭場": "旅遊休閒", "旅館": "旅遊休閒", "休閒": "旅遊休閒",
    "專賣零售": "專門零售", "居家修繕零售": "專門零售", "服飾零售": "專門零售",
    "汽車零組件": "汽車與零組件", "汽車製造": "汽車與零組件", "汽車經銷": "汽車與零組件",
    "家具與家電": "住宅營建",
    "鞋類與配件": "服飾鞋類與精品", "成衣製造": "服飾鞋類與精品", "精品": "服飾鞋類與精品",
    "非酒精飲料": "飲料菸酒", "啤酒": "飲料菸酒", "菸草": "飲料菸酒",
    "包裝食品": "食品", "糖果零食": "食品", "農產品": "食品",
    "量販折扣店": "量販與超市", "超市": "量販與超市", "食品通路": "量販與超市",
    "油氣探勘生產": "油氣上游", "綜合石油": "油氣上游",
    "油氣中游": "油氣中下游", "煉油與銷售": "油氣中下游",
    "區域銀行": "銀行", "大型銀行": "銀行", "房貸金融": "銀行",
    "產險": "保險", "壽險": "保險", "綜合保險": "保險", "再保險": "保險",
    "信用卡與消費金融": "支付與消費金融",
    "醫療儀器與耗材": "醫療器材",
    "大型製藥": "製藥", "特殊與學名藥": "製藥",
    "醫療院所": "醫療服務與通路", "醫藥通路": "醫療服務與通路", "醫療資訊服務": "醫療服務與通路",
    "特殊工業機械": "工業機械", "農業與重型機械": "工業機械", "工具與配件": "工業機械", "綜合企業": "工業機械",
    "物流": "運輸物流", "鐵路": "運輸物流", "航空公司": "運輸物流", "卡車運輸": "運輸物流",
    "建築產品與設備": "建築與工程", "工程營建": "建築與工程",
    "電機設備與零件": "電力設備", "太陽能": "電力設備",
    "專業商業服務": "商業服務", "顧問服務": "商業服務", "工業品通路": "商業服務", "租賃服務": "商業服務", "保全與防護": "商業服務", "個人服務": "商業服務",
    "廢棄物處理": "環境服務", "污染防治": "環境服務",
    "REIT 醫療設施": "其他 REIT 與不動產服務", "REIT 工業": "其他 REIT 與不動產服務", "REIT 辦公室": "其他 REIT 與不動產服務",
    "REIT 旅館": "其他 REIT 與不動產服務", "REIT 綜合": "其他 REIT 與不動產服務", "不動產服務": "其他 REIT 與不動產服務",
    "消費電子": "電腦硬體",
    "電子零組件": "電子零組件與儀器", "科學與技術儀器": "電子零組件與儀器",
    "綜合公用事業": "電力",
    "天然氣": "天然氣與水務", "水務": "天然氣與水務",
}


def _usfin() -> dict:
    """美股財報（2026-12-07 使用者，usfin.py）：跟 _fin() 同樣格式，個股頁「基本資訊」共用同一套圖；讀不到就空的"""
    try:
        import usfin
        return usfin.bundle()
    except Exception:                                         # noqa: BLE001
        return {}


def _usobs() -> dict:
    """美股產業觀測＋企業基本頁（2026-12-07 使用者：範圍＝道瓊＋標普 500＋那斯達克 100＋費半的成分股）。

    成分股名單是 src/usidx.py 寫的 data/_usx/members.json，股價、名稱、產業是 usx.py 的 data/_usx（同指標篩選美股那一份）。
    帶最近 252 個交易日（約一年）的開高低收量，前端算漲跌幅、畫 K 線；大盤＝標普 500。網頁版拆成獨立一支、切到美股才下載（web.py）。
    """
    ud = DATA_DIR / "_usx"
    try:
        mb = json.loads((ud / "members.json").read_text(encoding="utf-8"))
        idx = json.loads((ud / "index.json").read_text(encoding="utf-8"))
    except Exception:                                         # noqa: BLE001
        return {}
    fs = sorted(ud.glob("20??-??-??.json"))[-252:]
    if len(fs) < 30:
        return {}
    ds = [f.stem for f in fs]
    days = [json.loads(f.read_text(encoding="utf-8")) for f in fs]
    info, sect = idx.get("stocks") or {}, idx.get("sector") or {}
    flag = {}   # 屬於哪幾個指數：d＝道瓊、s＝標普 500、n＝那斯達克 100、x＝費半
    for k, ch in (("dji", "d"), ("spx", "s"), ("ndx", "n"), ("sox", "x")):
        for c in mb.get(k) or []:
            flag[c] = flag.get(c, "") + ch
    s = {}
    for c in sorted(flag):
        if c not in info:
            continue
        rows = [d.get(c) for d in days]
        if not rows[-1]:
            continue
        s[c] = [[None if not x else x[k] for x in rows] for k in range(5)]
    spx = idx.get("spx") or {}
    log(f"  美股產業觀測：{len(s)} 檔（名單 {len(flag)} 檔），{ds[0]} ~ {ds[-1]}")
    return {"d": ds, "s": s, "spx": [spx.get(d) for d in ds], "upd": mb.get("upd", ""),
            "nm": {c: info[c][0] for c in s}, "ind": {c: US_MERGE.get(info[c][1], info[c][1]) for c in s if info[c][1]},
            "ind0": {c: info[c][1] for c in s if info[c][1] and US_MERGE.get(info[c][1], info[c][1]) != info[c][1]},   # 合併前的細產業（個股頁顯示）
            "th": {c: info[c][2] for c in s if len(info[c]) > 2}, "sec": {c: sect[c] for c in s if c in sect},
            "mb": {c: flag[c] for c in s}, "fin": _usfin()}


def _news() -> dict:
    """企業重訊（2026-10-30）：每檔最新 5 則的日期、時間、標題，跟季財報放同一支快取檔；全文點開才抓（mops_news.export_full）。"""
    try:
        import mops_news
        return {k: [r[:3] for r in v] for k, v in mops_news.latest().items() if len(k) == 4}
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 企業重訊讀不到（{e}），個股頁這段會是空的。")
        return {}


def _dc_norm(x) -> str:
    return json.dumps(x, sort_keys=True, ensure_ascii=False, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else str(o))


def _daycache_key(usable, days, gindex, picks, margin, idx_all, partial_days) -> str:
    """日檔快取的鑰匙：程式碼、每天資料實際吃到的輸入、分類設定、本週週別。任何一項不同就不是同一把。"""
    h = hashlib.sha256()
    h.update(datetime.now().strftime("%G-W%V").encode())
    for f in sorted(SRC_DIR.glob("*.py")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    ex = sorted(excluded_ids())
    parts = (usable, days, gindex, picks, margin, idx_all, sorted(partial_days), ex, merge_map(), auto_unhide(),
             custom_class(), promoted_subs(), load_mdj(), [_fut_day(d) for d in usable])
    for o in parts:
        h.update(_dc_norm(o).encode())
    return h.hexdigest()


def main(argv: list) -> int:
    limit = 0
    # 預設兩個都產：單檔（本機自用、複製給誰都能開）＋ 拆檔站（上網給同事）。
    # --no-web 可以只產單檔，手動除錯時省幾秒。
    web_too = "--no-web" not in argv
    for a in argv:
        if a.startswith("--days="):
            limit = int(a.split("=", 1)[1])

    days = load_days()
    if not days:
        raise SystemExit("[中止] data/_twse 沒有資料，先跑 python src/twse.py")
    margin = load_margin()
    idx_all = load_index()
    if not margin:
        log("  [注意] 沒有融資融券資料，相關欄位會留白。跑 python src/twse.py <日期> 可補。")

    # index.json 一律重抓，不要讀本機那份。
    # 它是「有哪些月檔」的唯一來源，build_history 只掃 index["months"] 列到的月份。
    # 2026-10-01 實測：本機快取停在 09-30，months 最新只到 2026-09，
    # 於是遠端已經有的 2026-10.json 完全沒被讀到，整張表的最新交易日卡在 09-30。
    # 原本只有 Tide 路徑會重抓，自建版改成預設後就沒人更新它了。
    gindex = build.fetch_json(f"{build.GLACIER}/data/index.json",
                              DATA_DIR / "_glacier" / "index.json", True)

    # build_history 必須在 glacier_picks 之前跑：它負責把月檔下載到 _glacier/，
    # 而 glacier_picks 只是 glob 那個資料夾。先 picks 後 history 的話，
    # 新月份的第一個交易日永遠要跑兩次才出得來（2026-10-01 就是這樣卡住的）。
    hist = build.build_history(gindex)
    picks = glacier_picks(gindex)

    # 前 19 天要留給 20 日滾動，不輸出
    usable = [d for d in days if len(([x for x in days if x <= d])) >= 20]
    # 2026-11-22 使用者：不再卡日期。原本「沒有選股紀錄的日子不輸出」，公司選股系統一停（11/20 就停了），
    # 整站日期就卡在前一天，法人、融資、股價明明都有了也出不來。現在照樣輸出，那天只是沒有選股紀錄。
    if usable and usable[-1] not in picks:
        log(f"  [注意] 公司選股系統沒有 {usable[-1]} 的選股紀錄（最新 {max(picks) if picks else '無'}），那天照樣輸出，只是沒有選股紀錄")
    if limit:
        usable = usable[-limit:]
    if not usable:
        raise SystemExit("[中止] 可輸出的日期為 0（可能是資料不足 20 天，或缺選股紀錄）")

    partial_days = load_partial_days()
    log("")
    log(f"--- 自建版：{len(usable)} 天（{usable[0]} ~ {usable[-1]}）---")
    if partial_days & set(usable):
        log(f"    半天份（法人尚未發布）：{'、'.join(sorted(partial_days & set(usable)))}")
    _update_auto_unhide(picks, usable)
    # 近 20 個交易日入選過的隱藏股（見 build_model 開頭）
    global HID_KEEP
    _ex = excluded_ids()
    HID_KEEP = {sid for d in usable[-20:] for sid in (picks.get(d) or {}) if sid in _ex}
    if not _hidden_supported():
        # 上線版網頁還不認得隱藏股：舊版 buildStocks() 會把孤兒當一般股票放進排行榜／泡泡圖。
        # 等 release/template.html 也有 BUNDLE.hidden 的處理（上架之後）才輸出。
        HID_KEEP = set()
    log(f"  瘦身隱藏股：{len(_ex)} 檔，近 20 天入選過 {len(HID_KEEP)} 檔（搜尋找得到，不進族群）")
    # 2026-12-15 日檔快取（只在雲端「重建上架」開：環境變數 DAYCACHE_DIR）：只改畫面時，這 116 天的算法和輸入都沒變，
    # 不必每次重算（約 1.5～3 分）。鑰匙＝所有 src/*.py ＋ 建每天資料實際吃到的輸入（逐日資料、選股紀錄、融資、分類設定…）＋ 本週週別；
    # 任何一項有變、或換週，鑰匙就變，整批重建。DAYCACHE_VERIFY=1：就算命中也完整重算一次，兩邊內容不同就中止。
    out_days, empty = {}, []
    _dc_dir = os.environ.get("DAYCACHE_DIR")
    _dc_key, _dc_hit = None, None
    if _dc_dir:
        try:
            _dc_key = _daycache_key(usable, days, gindex, picks, margin, idx_all, partial_days)
            _dcp = Path(_dc_dir) / "days.pkl"
            if _dcp.exists():
                _c = pickle.loads(_dcp.read_bytes())
                if _c.get("key") == _dc_key and os.environ.get("DAYCACHE_FULL") != "1":
                    _dc_hit = _c
        except Exception as e:                                # noqa: BLE001
            log(f"  [注意] 日檔快取讀不到（{e}），整批重建。")
            _dc_key, _dc_hit = None, None
    if _dc_hit is not None:
        out_days, empty = _dc_hit["out_days"], _dc_hit["empty"]
        log(f"  沿用快取的日檔：{len(out_days)} 天（鑰匙 {_dc_key[:10]}，資料與程式都沒變）")
    if _dc_hit is None or os.environ.get("DAYCACHE_VERIFY") == "1":
        fresh_days, fresh_empty = {}, []
        for d in usable:
            m = build_model(d, days, gindex, picks, margin, idx_all, partial_days)
            if not m or (m["pick_count"] == 0 and d in picks):   # 2026-11-22：公司選股系統沒給紀錄的日子照樣輸出（見上面 usable）
                fresh_empty.append(d)
                continue
            fresh_days[d] = build.compact(m)
            fu = _fut_day(d)
            if fu:
                fresh_days[d]["fut"] = fu
            log(f"  {d}  藏鋒 {m['pick_count']:>3} 檔　板塊 {m['sector_hit']}/{m['sector_total']}")
        if _dc_hit is not None:    # 驗證：快取版和完整重算版逐日比對（generated 是建置時間，不算）
            _bad = [d for d in sorted(set(fresh_days) | set(out_days)) if _dc_norm(fresh_days.get(d)) != _dc_norm(out_days.get(d))]
            if _bad or fresh_empty != empty:
                raise SystemExit(f"[中止] 日檔快取和完整重算不一致：{_bad[:5]}（共 {len(_bad)} 天）")
            log(f"  日檔快取驗證：{len(fresh_days)} 天逐日比對，快取版與完整版一致")
        out_days, empty = fresh_days, fresh_empty
        if _dc_dir and _dc_key:
            try:
                Path(_dc_dir).mkdir(parents=True, exist_ok=True)
                (Path(_dc_dir) / "days.pkl").write_bytes(pickle.dumps({"key": _dc_key, "out_days": out_days, "empty": empty}, protocol=4))
            except Exception as e:                            # noqa: BLE001
                log(f"  [注意] 日檔快取存不下來（{e}），不影響成品。")
    if empty:
        log(f"  [注意] 0 檔命中已排除：{', '.join(empty)}")
    if not out_days:
        raise SystemExit("[中止] 沒有可輸出的日期")

    tdcc_p = DATA_DIR / "_tdcc" / "tdcc.json"
    tdcc = json.loads(tdcc_p.read_text(encoding="utf-8")) if tdcc_p.exists() else {}

    dates = sorted(out_days)
    # 大類歸類檢查：新出現、沒歸到的產業別會默默掉進「其他」，在這裡喊出來。
    adj = _adjust()
    # 合併後的新名稱沒有大類：沿用被合併的那幾個裡最多的大類
    for dst in set(merge_map().values()):
        if dst not in mdj_super.TABLE:
            srcs = [s for s, d in merge_map().items() if d == dst]
            cnt = {}
            for s in srcs:
                g = mdj_super.TABLE.get(s, "其他")
                cnt[g] = cnt.get(g, 0) + 1
            mdj_super.TABLE[dst] = max(cnt, key=cnt.get)
    if adj and adj.get("super"):
        log(f"  分類調整表：{mdj_super.apply(adj['super'])} 個產業別改了大類")
    miss = mdj_super.unmapped(x[0] for x in out_days[dates[-1]]["sectors"])
    if miss:
        log(f"  [注意] 這些產業別沒有歸到大類（先放「其他」）：{'、'.join(miss)}　→ 補到 src/mdj_super.py")
    bundle = {
        "dates": dates, "days": out_days, "tdcc": tdcc, "hist": hist,
        "groups": [],   # 2026-11-29 使用者：對外版不提供「我的族群」，名單（含內部註記）不放進網站資料
        # 走勢相近的股票 2026-10-12 拿掉（畫面不再顯示）。bundle 少約 0.43 MB。
        # neighbors.build() 留著；cohesion() 仍在用，訊號頁靠它擋掉連動太弱的細產業。
        # **TPEx 產業價值鏈 2026-10-12 移除。** 分類來源統一成 MoneyDJ：
        # TPEx 是產業鏈導向（上中下游），顆粒度太粗——連接器中游一個節點 53 家、
        # 黏著度 0.178；MoneyDJ 的連接器／連接線材是分開的，而且每組算得出黏著度。
        # 抓取腳本 src/tpex_chain.py 與 data/_tpex/ 留著，要用隨時可以接回來。
        # MoneyDJ 細產業（548 個）。板塊用的是它的父層「產業別」，
        # 這裡存子層給族群觀測表用——顆粒度細很多（連接器／連接線材是分開的）。
        "mdj": _mdj_with_coh(days, idx_all or {}),
        # 細產業 -> 產業別。訊號頁要按上層分組：上層說「哪個大方向在動」，
        # 細產業說「是裡面的哪一塊」——今天上層只講「金融業 15/44 增溫」，
        # 細產業才講得出「是銀行 8/21、金控 6/13、投信 5/10，不是壽險產險」。
        "mdjpar": _mdj_parent(),
        # 產業別 -> 大類（15 個）。MoneyDJ 只有產業別／細產業兩層，這一層是我們歸的，
        # 見 mdj_super.py。族群進榜頁用它收斂：先看大類、再看產業別、再看細產業。
        "mdjsup": mdj_super.TABLE,
        "supord": mdj_super.ORDER,
        # 產業別層的黏著度。訊號頁有「細產業／產業別」切換，兩層都要標。
        "secoh": _sec_coh(days, idx_all or {}),
        # 主動式 ETF 的每日持股與進出。見 etf_pcf.py。
        "etf": _etf(),
        # 主動 ETF 每天買進（2026-10-27）：小標籤「981A買」用。見 _etf_daily()。
        "etfd": _etf_daily(),
        # 藏鋒報告（雲端硬碟 1.資訊摘要 的檔名＋連結），個股面板用。見 drive_reports.py。
        "reports": _reports(),
        # 瘦身隱藏股：{代號: [名稱, 建議產業, 建議產業別]}。搜尋用，見 build_model 的 HID_KEEP。
        "hidden": _hidden(gindex),
        # 上市／上櫃（2026-11-30 使用者：產業輪動的公司列要標上市、上櫃）：選股站股票清單的市場別，t＝上市、o＝上櫃
        "exch": {"t": sorted(k for k, v in (gindex.get("stocks") or {}).items() if (v or {}).get("e") == "twse"),
                 "o": sorted(k for k, v in (gindex.get("stocks") or {}).items() if (v or {}).get("e") == "tpex")},
        # 月營收（接到單）。2026-10-17 本機試做中，上線版不帶。見 _revenue()。
        # 配股配息（2026-12-07 使用者）：個股頁資金心理「配股配息」段。見 dividend.py
        "div": dividend.bundle(),
        "rev": _revenue(),
        # 季 EPS／季營收／利潤率（2026-10-29，個股頁「價值面」）。見 _fin()／eps.py。
        "fin": _fin(),
        "tech": _tech(),                         # 選股專區技術面的原始資料（網頁版拆成獨立一支、用到才載入）
        "ustech": _ustech(),                     # 指標篩選「美股」（2026-12-03），網頁版也拆成獨立一支
        "usobs": _usobs(),                       # 美股產業觀測＋企業基本頁（2026-12-07），網頁版也拆成獨立一支
        "news": _news(),
        "usq": __import__("us_quotes").load(),   # 大盤觀測美股那排（對外版：建置時抓的那一份，見 us_quotes.py）
        "infonews": _infonews(),
        "policy": _policy(),
        "tr": _title_tr(),
        "esbn": _esb_names(),
        "idxw": _idxw(),
        "inst": _inst(),
        # 法說會原始簡報（2026-11-02）：{代號: [YYYYMMDD, 副檔名]}，個股頁「財報法說」用。見 conf_slides.py
        "conf": _conf(),
        "confcal": _confcal(),
        # 主力分點＋短沖分點（2026-10-20 本機試做，上線版不帶）。見 _branches()。
        "branch": _branches(),
        # 隔日沖分點追蹤（2026-10-21 本機試做，仿 ToAlpha）。見 _flip()／flip_branch.py。
        "flip": _flip(),
        # 券商報告（2026-10-24 本機試做，B 方案：個股面板時間軸＋股票旁的「報告 N」標）。見 _broker()。
        "broker": _broker(),
        # 首頁市場儀表（2026-10-24 本機試做，上線版不帶）。見 _mkt()／market_extra.py。
        "mkt": _mkt(dates),
        # 首頁指數小折線的月線／季線（2026-10-29 使用者）：四個指數的長歷史 {鍵: [[日期, 收盤], …近 260 天]}，前端自己算 20／60 日均線
        "mkix": _mkix(),
        # 趨勢小標籤＋快速判斷（2026-10-24 本機試做）。見 _trend()／trend_tags.py。
        "trend": _trend(dates),
        # 族群觀察名單（2026-10-25 本機試做）。見 _gwatch()／group_watch.py。
        "gwrd": _gwatch(dates),
        # 法人預估：對外版不提供（2026-11-19 刪除），固定留空
        "fcst": _fcst(),
        # 個股面板 K 線（2026-10-25 本機試做）：資料是 output/k/<代號>.js，面板點開才載。上線版不帶（沒有這把鑰匙面板就不畫）。
        # 2026-10-27 使用者：K 線圖（含測量、比較、畫線）開放到上線版 → 兩版都帶；上線版的 K 線檔另外寫到 web/k/
        # 沒有 data/_ohlc（雲端建置）就不帶，免得 web/k/ 被清空
        "kline": ({"base": "k/"} if any((DATA_DIR / "_ohlc").glob("20??-??-??.json")) else {}),
        # 畫面功能開關（2026-10-24）：上架版只開使用者核准的。資料型功能（隔日沖、分點、月營收）靠上面的資料閘門，
        # 這裡只管「同一份資料、兩種排法」的——ETF 異動欄位對齊還沒核准上架。
        "feat": {"etf_align": __import__("os").environ.get("FLOW_RELEASE") != "1"},
        # **藏鋒主題降級成族群來源之一。** 它不再是板塊分類（見 load_mdj()），
        # 但 CPO & 矽光子、FOPLP 這些題材有獨特性，當觀測名單還是有價值，
        # 所以把成員另外存一份，不然改掉板塊之後它就整個消失了。
        "theme": _themes(gindex),
        # 同步日期要帶進畫面。名單是手動快照，過期時畫面上完全看不出來——
        # 它只會安靜地顯示舊名單。標上日期，看到「9/20 同步」就知道該重抓了。
        "groups_synced": "",
        "sector_total": len(out_days[dates[-1]]["sectors"]),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "green_up": build.GREEN_IS_UP, "screener": build.SCREENER,
        "selfbuilt": True,
    }
    # LINE 推播的訊息（只組字、存檔，不送；送出在 line_push.py）。
    # 失敗不能影響成品，所以整段包起來。
    try:
        if os.environ.get("SKIP_LINE_MSG") == "1":   # 雲端「重建上架」不存資料回倉庫，LINE 訊息組了也用不到
            raise RuntimeError("略過（重建上架用不到）")
        import line_msg
        lm = line_msg.build(bundle)
        if lm:
            ob = DATA_DIR / "_line" / "outbox"
            ob.mkdir(parents=True, exist_ok=True)
            (ob / f"{lm['date']}.json").write_text(
                json.dumps(lm, ensure_ascii=False, indent=1), encoding="utf-8")
            log(f"  LINE 訊息：{lm['date']}　{'完整' if lm['complete'] else '半天份'}　"
                f"第一檔 {lm['kinds']['first']}／一次多 {lm['kinds']['surge']}／變多 {lm['kinds']['spread']}")
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] LINE 訊息組不出來（{e}），不影響成品。")

    # 上線版建置（FLOW_RELEASE=1：上架、每天 19:00 排程）**不寫 output/**，改寫 release/output/。
    # 2026-10-28 使用者：「又不見了，為什麼有時候會這樣」——output/ 是本機版（盯盤、盤中即時）的網頁，
    # 上線版寫進去會把它蓋掉，要等最後 _preview_build 重建回來，中間 10～20 分鐘盯盤頁消失。上線版只需要 web/。
    import os as _osr
    _rel = _osr.environ.get("FLOW_RELEASE") == "1"
    out_dir = (build.OUT_DIR.parent / "release" / "output") if _rel else build.OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / OUT_FILE
    out.write_text(build.render(bundle), encoding="utf-8")
    if bundle.get("kline") and not _rel:                     # 上線版的 K 線檔另外寫 web/k/（下面 web_too 那段）
        try:
            import kline
            log(f"  -> output/k/  K 線 {kline.export(build.OUT_DIR)} 檔")
        except Exception as e:                                # noqa: BLE001
            log(f"  [注意] K 線資料寫不出來（{e}），面板不畫 K 線。")
    # 快速預覽用：只改畫面（template.html）時不必重抓資料，fast_render.py 讀這份直接重畫（約幾秒）。
    try:
        import os as _os
        if _os.environ.get("FLOW_RELEASE") == "1":
            raise RuntimeError("上線版建置不寫預覽快取")
        (DATA_DIR / "_cache").mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "_cache" / "last_bundle.json").write_text(
            json.dumps(bundle, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        # 盤中族群熱度（2026-10-29）：本機報價伺服器每輪掃描後自己算族群共振、記第一次共振的時間，要知道每檔屬於哪個產業別
        (DATA_DIR / "_rt").mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "_rt" / "sec_map.json").write_text(
            json.dumps(load_mdj()["primary"], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] 預覽快取寫不出來（{e}），不影響成品。")
    log(f"  集保 {len(tdcc)} 檔　入選紀錄 {len(hist['picks'])} 檔　融資融券 {len(margin)} 天")
    log(f"  -> {'release/output' if _rel else 'output'}/{OUT_FILE}  ({out.stat().st_size/1024/1024:.1f} MB，{len(dates)} 天)")

    # 拆檔版（給同事看的託管站）。單檔版照舊產出，兩個都要——
    # 單檔是本機自用與「複製給誰都能開」，拆檔是上網用的。
    if web_too:
        import web as webmod
        z = webmod.render_web(bundle)
        log(f"  -> web/  骨架 {z['shell']/1e6:.2f} MB　core {z['core']/1e6:.2f} MB　"
            f"集保 {z['tdcc']/1e6:.2f} MB　日檔 {z['dates']} 支共 {z['days']/1e6:.2f} MB")
        log(f"     每日只需重傳：骨架 + core + 當天日檔 約  "
            f"{(z['shell']+z['core']+z['days']/max(1,z['dates']))/1e6:.2f} MB")
        # K 線檔（每檔一支 .js，面板點開才載）：上線版放 web/k/。每天每檔都多一根 → 全部重傳，約 40 MB
        if bundle.get("kline"):
            try:
                import kline
                log(f"  -> web/k/  K 線 {kline.export(webmod.WEB_DIR)} 檔")
            except Exception as e:                            # noqa: BLE001
                log(f"  [注意] 上線版 K 線資料寫不出來（{e}），線上面板不畫 K 線。")
        # 企業重訊全文（個股頁點標題才抓，約 18 MB）：mops_news 產在 data/_newsfull/，複製到 web/newsfull/
        nf = ROOT / "data" / "_newsfull"
        if nf.exists():
            import shutil
            (webmod.WEB_DIR / "newsfull").mkdir(parents=True, exist_ok=True)
            n_nf = 0
            for f in nf.glob("*.json"):
                shutil.copyfile(f, webmod.WEB_DIR / "newsfull" / f.name); n_nf += 1
            log(f"  -> web/newsfull/  企業重訊全文 {n_nf} 檔")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
