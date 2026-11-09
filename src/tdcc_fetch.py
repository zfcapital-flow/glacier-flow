#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
集保股權分散 — 從神秘金字塔（norway.twsthr.info）補抓
=====================================================
「神秘金字塔」Google Sheet 只涵蓋約 130 檔精選名單，但藏鋒選股是掃全市場
（一天 200~300 檔），重疊只有一成多。缺的從 norway 抓。

這站很慢（實測單次 2.5~7 秒、約 300KB），所以：
  - 每檔存成獨立檔案 data/_tdcc/web/<代號>.json，**可中斷續跑**
  - 已抓過的預設跳過（集保是週更，一次請求就給約 199 週歷史）
  - 請求間固定間隔，不併發

用法：
    python tdcc_fetch.py                  # 補齊所有已快取日期的選股聯集
    python tdcc_fetch.py --limit 50       # 只抓 50 檔（試跑）
    python tdcc_fetch.py --gap 2          # 改間隔秒數（預設 3）
    python tdcc_fetch.py 2330 2454        # 指定股票
    python tdcc_fetch.py --weekly         # 每週更新：只抓落後於最新週次的股票
    python tdcc_fetch.py --weekly --include-sheet   # 連 Sheet 來源的也從網站更新
    python tdcc_fetch.py --refresh        # 全部重抓（很少用到）

抓完會自動重建 data/_tdcc/tdcc.json（Sheet 優先，其餘用網站值）。
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
TDCC_DIR = DATA_DIR / "_tdcc"
WEB_DIR = TDCC_DIR / "web"
GLACIER_DIR = DATA_DIR / "_glacier"

URL = "https://norway.twsthr.info/StockHolders.aspx?stock={}"
UA = {"User-Agent": "Mozilla/5.0 (glacier-tide-overlay; local analysis)"}
KEEP_WEEKS = 26          # 站上有約 199 週，只留近半年，避免成品 HTML 過胖
GAP = 3.0                # 請求間隔（秒）
TIMEOUT = 45


def log(m):
    print(m, flush=True)


def parse(page: str, code: str) -> dict | None:
    """解析明細表。欄位順序沿用 glacier-tdcc-weekly-card skill 已驗證的版本：
       date, 集保總張數, 總股東人數, 平均張數/人, >400張持有張數, >400張持有百分比,
       400~600張人數, 600~800張人數, 800~1000張人數, >1000張人數, >1000張持有百分比, 收盤價
       （共 12 個資料欄，加最前面的 date 共 13 格）。
       第 9 欄（索引 9）是">1000張人數"，常被誤認成">1000張持有張數"，其實不是——
       真正的">1000張持有張數"這張明細表完全沒有，只在「前期比較」分頁才查得到
       （且只公布最新 3 週），所以這支函式回傳的 g1 一律是 None。
    """
    body = page[page.find("<body"):] if "<body" in page else page
    name_m = re.search(rf"{code}\s+([^\s<&]+)", re.sub(r"<[^>]+>", " ", body))
    name = html.unescape(name_m.group(1)) if name_m else code

    cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
             for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", page, flags=re.S)]
    rows, i = [], 0
    while i < len(cells):
        if re.fullmatch(r"20\d{6}", cells[i]):
            rows.append(cells[i:i + 13])
            i += 13
        else:
            i += 1
    rows = [r for r in rows if len(r) == 13][:KEEP_WEEKS]
    if len(rows) < 2:
        return None

    def num(s):
        s = (s or "").replace(",", "").strip()
        try:
            return float(s)
        except ValueError:
            return None

    dates = [datetime.strptime(r[0], "%Y%m%d").strftime("%Y-%m-%d") for r in rows]
    if dates != sorted(dates, reverse=True):
        return None                         # 站上應是新到舊，不是就別猜

    rec = {
        "name": name,
        "dates": dates,
        "lots":    [num(r[1]) for r in rows],
        "holders": [num(r[2]) for r in rows],
        "g4":      [num(r[4]) for r in rows],     # >400張持有張數（明細表這欄是張數，欄位本身正確）
        "p400":    [num(r[5]) for r in rows],     # 站上已是百分比（87.49），不再 ×100
        "g1":      [None for r in rows],          # 明細表第 10 欄其實是「>1000張人數」不是張數，
                                                     # 真正的 >1000張持有張數明細表沒有，只能從「前期比較」
                                                     # 分頁拿（該分頁只公布最新 3 週）——這支函式沒抓那個
                                                     # 分頁，所以一律留空，不要拿人數冒充張數。
        "p1000":   [num(r[11]) for r in rows],
        "src": "twsthr",
    }
    rec["hchg"] = [None if (rec["holders"][k] is None or k + 1 >= len(rows)
                            or rec["holders"][k + 1] is None)
                   else rec["holders"][k] - rec["holders"][k + 1] for k in range(len(rows))]
    for key in ("g4", "p400", "g1", "p1000"):
        seq = rec[key]
        rec[key + "_chg"] = [None if (seq[k] is None or k + 1 >= len(seq) or seq[k + 1] is None)
                             else round(seq[k] - seq[k + 1], 2) for k in range(len(seq))]
    return rec


def fetch_one(code: str, retries: int = 3) -> dict | None:
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(URL.format(code), headers=UA)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                page = r.read().decode("utf8", errors="replace")
            return parse(page, code)
        except Exception as e:
            last = e
            if attempt < retries:
                time.sleep(2 ** attempt)
    log(f"    {code} 下載失敗：{type(last).__name__}")
    return None


def targets(all_market: bool = False) -> list:
    """所有已快取日期的藏鋒台股選股聯集，最近的日期排前面。

    `all_market=True` 時再把 **data/_twse 當日檔裡的全部台股**接在後面
    （選股聯集優先，因為那些是真正會被點開來看的）。

    為什麼預設不是全市場：集保一檔要打一次 twsthr、間隔 3 秒，
    多 351 檔就是多 18 分鐘，而那些是從沒被選股站選到過的。
    但排行榜 2026-10-12 開放全市場之後，畫面上看得到 1,826 檔卻只有
    1,565 檔有集保——點進去是空的。**半套的涵蓋比慢一點更糟**，
    所以提供這個開關，要不要讓每週排程也吃它由使用者決定。

    日期來源必須同時看 Tide 日資料夾**和**自建版的 data/_twse/。
    原本只看 `<日期>/tide.json`，Tide 停止更新之後那邊就不再長新資料夾
    （2026-10-02 實測：Tide 9 天、自建版 65 天），於是每天新入選的股票
    永遠進不了聯集——成品上看得到的股票，集保欄位卻是空的。

    index.json 與當月月檔也在這裡自己重抓一次。daily.py 的步驟順序是
    集保 → 成品，而月檔是在成品那一步才下載的，不自己抓就永遠慢一天。
    """
    import build  # noqa: E402  只為了共用 fetch_json 的重試與快取規則

    idx = build.fetch_json(f"{build.GLACIER}/data/index.json",
                           GLACIER_DIR / "index.json", True)
    st = idx["stocks"]

    tide_days = {p.name for p in DATA_DIR.iterdir()
                 if p.is_dir() and len(p.name) == 10 and (p / "tide.json").exists()}
    self_days = {p.stem for p in (DATA_DIR / "_twse").glob("*.json")}
    dates = sorted(tide_days | self_days)
    if not dates:
        raise SystemExit("[中止] 沒有任何日資料，先跑 python src/twse.py")

    months = sorted({d[:7] for d in dates}, reverse=True)
    cur_month = datetime.now().strftime("%Y-%m")
    recs = []
    for m in months:
        f = GLACIER_DIR / f"{m}.json"
        # 當月月檔每天都在長，一律重抓；已結束的月份內容不會再變
        if m >= cur_month or not f.exists():
            recs += build.fetch_json(f"{build.GLACIER}/data/months/{m}.json", f, True)
        else:
            recs += json.loads(f.read_text(encoding="utf-8"))

    seen, out = set(), []
    for d in sorted(dates, reverse=True):          # 最新日期優先抓
        for r in recs:
            if r.get("d") != d:
                continue
            sid = r["id"]
            if sid in seen or st.get(sid, {}).get("m") != "tw":
                continue
            seen.add(sid)
            out.append(sid)

    if all_market:
        # 全市場名單取自**最新一天**的 data/_twse 日檔（證交所＋櫃買當日有交易的）。
        # 四位數純數字才收：ETF、權證、存託憑證之類不在集保股權分散的範圍。
        latest = sorted((DATA_DIR / "_twse").glob("*.json"))
        extra = 0
        if latest:
            day = json.loads(latest[-1].read_text(encoding="utf-8"))
            for sid in sorted((day.get("stocks") or {})):
                if len(sid) == 4 and sid.isdigit() and sid not in seen:
                    seen.add(sid)
                    out.append(sid)
                    extra += 1
        log(f"  全市場模式：選股聯集 {len(out) - extra} 檔 ＋ 其餘 {extra} 檔")
    return out


def _recalc(rec: dict) -> dict:
    """dates 為新到舊；重算週變化。"""
    n = len(rec["dates"])
    rec["hchg"] = [None if (rec["holders"][k] is None or k + 1 >= n or rec["holders"][k + 1] is None)
                   else rec["holders"][k] - rec["holders"][k + 1] for k in range(n)]
    for key in ("g4", "p400", "g1", "p1000"):
        seq = rec[key]
        rec[key + "_chg"] = [None if (seq[k] is None or k + 1 >= n or seq[k + 1] is None)
                             else round(seq[k] - seq[k + 1], 2) for k in range(n)]
    return rec


FIELDS = ("lots", "holders", "g4", "p400", "g1", "p1000")


def merge() -> None:
    """逐週拼接，而非整檔取代。

    Sheet 是使用者信任、人工核過的來源，但只有 6 週；網站有 26 週。
    若整檔以 Sheet 取代，那 132 檔就只剩 6 週，而且 Sheet 沒重新匯出時會卡在舊日期，
    同一張表上出現兩個資料日。所以：**Sheet 有值的週次用 Sheet，其餘週次用網站補**。
    """
    sheet_p = TDCC_DIR / "sheet.json"
    sheet = json.loads(sheet_p.read_text(encoding="utf-8")) if sheet_p.exists() else {}

    web = {}
    if WEB_DIR.exists():
        for f in sorted(WEB_DIR.glob("*.json")):
            web[f.stem] = json.loads(f.read_text(encoding="utf-8"))

    def _val(rec, k, j):
        # 2026-10-24 加 g4/g1 之前寫的 sheet.json／web/<代號>.json 沒有這兩個鍵，
        # 缺的一律當 None，不要讓舊檔案把整支腳本炸掉——下次那個來源重新產出時會自己補上。
        seq = rec.get(k)
        return seq[j] if seq is not None and j < len(seq) else None

    merged, spliced = {}, 0
    for code in sorted(set(sheet) | set(web)):
        w, sh = web.get(code), sheet.get(code)
        if w and not sh:
            for k in FIELDS:
                w.setdefault(k, [None] * len(w.get("dates", [])))
            merged[code] = w
            continue
        if sh and not w:
            sh["src"] = "sheet"
            for k in FIELDS:
                sh.setdefault(k, [None] * len(sh.get("dates", [])))
            merged[code] = sh
            continue

        # 兩邊都有：以日期為鍵拼接，Sheet 的值優先
        bag = {}
        for j, d in enumerate(w["dates"]):
            bag[d] = {k: _val(w, k, j) for k in FIELDS}
        for j, d in enumerate(sh["dates"]):
            cell = bag.setdefault(d, {k: None for k in FIELDS})
            for k in FIELDS:
                v = _val(sh, k, j)
                if v is not None:
                    cell[k] = v
        dates = sorted(bag, reverse=True)[:KEEP_WEEKS]
        rec = {"name": sh.get("name") or w.get("name") or code,
               "dates": dates, "src": "sheet+web"}
        for k in FIELDS:
            rec[k] = [bag[d][k] for d in dates]
        merged[code] = _recalc(rec)
        spliced += 1

    out = TDCC_DIR / "tdcc.json"
    out.write_text(json.dumps(merged, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    only_sheet = sum(1 for r in merged.values() if r.get("src") == "sheet")
    only_web = sum(1 for r in merged.values() if r.get("src") == "twsthr")
    log(f"  合併：{len(merged)} 檔（Sheet 獨有 {only_sheet}、網站獨有 {only_web}、"
        f"拼接 {spliced}）　({out.stat().st_size/1024:.0f} KB)")


OFFICIAL_URL = "https://opendata.tdcc.com.tw/getOD.ashx?id=1-5"
OFFICIAL_DIR = TDCC_DIR / "official"


def official_week() -> tuple[str, dict] | None:
    """集保**官方**開放資料（集保戶股權分散表，全市場、只有最新一週）。

    2026-10-17 改成每週更新的主要來源，原因：
      - norway（第三方）會落後：10/17 早上它還停在 10/08，官方已經是 10/16。
      - 一次請求就是全市場（約 2.4 MB），幾秒完成；norway 要一檔一檔抓、一個多小時。
      - norway 擋國外機房（GitHub Actions 實測 403），官方不擋——之後搬雲端也能用。
    norway 仍保留：新股票第一次進來要補 26 週歷史，官方沒有歷史。

    欄位對應（10/16 官方 vs 10/08 norway，1,934 檔比對：中位數比值 1.000、差異都是一週的正常變動）：
      持股分級 17（合計）的人數 → holders；股數 ÷ 1000 → lots
      分級 12~15（400 張以上）的比例加總 → p400；分級 15（1000 張以上）→ p1000
      分級 12~15 的股數加總 ÷ 1000 → g4（>400張持有張數）；分級 15 的股數 ÷ 1000 → g1（>1000張持有張數）
      —— g4、g1 跟 p400、p1000 一樣是官方原始股數/比例直接加總，不是用比例回推的估計值
      （2026-10-24 補上這兩欄：glacier-tdcc-weekly-card 的集保週報圖卡要畫這兩個柱狀圖，
      norway 的明細表完全沒有 >1000張持有張數，只能在只公布最新 3 週的「前期比較」分頁才查得到；
      改用這份官方資料後，>400、>1000 張的張數每週都能拿到精確值，不再受那 3 週限制）
    回傳 (週次 YYYY-MM-DD, {代號: {lots, holders, g4, p400, g1, p1000}})；抓不到回 None。
    """
    import csv
    import io
    import ssl
    # 集保的憑證缺 Subject Key Identifier，Python 3.13+ 預設的 VERIFY_X509_STRICT 會拒絕
    # （curl 正常）。跟 twse.py 的 _ssl_ctx() 同一招：憑證照樣驗、主機名照樣比對，只關掉嚴格格式檢查。
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    try:
        req = urllib.request.Request(OFFICIAL_URL, headers=UA)
        with urllib.request.urlopen(req, timeout=120, context=ctx) as r:
            raw = r.read()
    except Exception as e:
        log(f"  [注意] 集保官方開放資料抓不到（{type(e).__name__}）。")
        return None
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))
    if not rows or rows[0][:3] != ["資料日期", "證券代號", "持股分級"]:
        log("  [注意] 集保官方開放資料格式跟預期不同，不使用。")
        return None
    lv: dict[str, dict[int, tuple]] = {}
    days = set()
    for r in rows[1:]:
        if len(r) < 6:
            continue
        code = r[1].strip()
        if not (len(code) == 4 and code.isdigit()):
            continue                                   # 只收一般股票（ETF、權證等不在範圍）
        try:
            lv.setdefault(code, {})[int(r[2])] = (int(r[3]), int(r[4]), float(r[5]))
        except ValueError:
            continue
        days.add(r[0])
    if len(days) != 1:
        log(f"  [注意] 集保官方開放資料的日期不只一個（{sorted(days)[:3]}），不使用。")
        return None
    d8 = days.pop()
    wk = f"{d8[:4]}-{d8[4:6]}-{d8[6:]}"
    OFFICIAL_DIR.mkdir(parents=True, exist_ok=True)
    (OFFICIAL_DIR / f"{wk}.csv").write_bytes(raw)      # 原檔留存，日後可回頭核對
    out = {}
    for code, g in lv.items():
        if 17 not in g:
            continue
        out[code] = {
            "lots": round(g[17][1] / 1000),
            "holders": float(g[17][0]),
            "g4": round(sum(g[k][1] for k in (12, 13, 14, 15) if k in g) / 1000),
            "p400": round(sum(g[k][2] for k in (12, 13, 14, 15) if k in g), 2),
            "g1": round(g[15][1] / 1000) if 15 in g else None,
            "p1000": round(g[15][2], 2) if 15 in g else 0.0,
        }
    return wk, out


def apply_official(wk: str, data: dict, scope: set) -> tuple[int, int]:
    """把官方這一週接到每檔的網站紀錄（data/_tdcc/web/<代號>.json）最前面。

    已有同一週＝用官方值覆蓋；範圍內但還沒有紀錄的股票，先建一筆只有這一週的紀錄
    （之後每週自動長；要補 26 週歷史可另跑 python src/tdcc_fetch.py <代號>，走 norway）。
    回傳 (更新檔數, 新建檔數)。
    """
    WEB_DIR.mkdir(parents=True, exist_ok=True)
    upd = new = 0
    for code in sorted(scope):
        v = data.get(code)
        if not v:
            continue
        f = WEB_DIR / f"{code}.json"
        rec = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        if rec is None:
            rec = {"name": code, "dates": [], "src": "twsthr"}
            for k in FIELDS:
                rec[k] = []
            new += 1
        else:
            upd += 1
            # 舊檔案（2026-10-24 加 g4/g1 欄位之前寫的）沒有這兩個鍵，補成跟其他欄位
            # 一樣長的 None 陣列，不然下面 rec[k][0] / rec[k].insert(0, …) 會 KeyError
            for k in FIELDS:
                if k not in rec:
                    rec[k] = [None] * len(rec["dates"])
        if rec["dates"] and rec["dates"][0] == wk:
            for k in FIELDS:
                rec[k][0] = v[k]
        elif not rec["dates"] or rec["dates"][0] < wk:
            rec["dates"].insert(0, wk)
            for k in FIELDS:
                rec[k].insert(0, v[k])
        else:
            continue                                   # 紀錄比官方還新（不該發生）就不動
        for k in ["dates", *FIELDS]:
            rec[k] = rec[k][:KEEP_WEEKS]
        _recalc(rec)
        f.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return upd, new


def local_latest_week() -> str | None:
    """本機集保最新週次（看 2330 的網站紀錄；沒有就看任一檔）。"""
    for f in [WEB_DIR / "2330.json", *sorted(WEB_DIR.glob("*.json"))[:5]]:
        try:
            d = json.loads(f.read_text(encoding="utf-8")).get("dates") or []
            if d:
                return d[0]
        except (OSError, ValueError):
            continue
    return None


def latest_week() -> str | None:
    """用一檔大型股探測站上最新的集保週次，避免整批抓完才發現沒更新。"""
    rec = fetch_one("2330")
    return rec["dates"][0] if rec and rec["dates"] else None


def weekly(gap: float, include_sheet: bool, all_market: bool = False) -> int:
    """每週更新：只重抓「落後於最新週次」的股票。

    集保每週五結算。norway 一次請求就給約 199 週，沒有「只要最新一週」的端點，
    所以更新＝整檔重抓；但已經是最新週次的可以整個跳過，所以第二次之後很快。
    """
    global GAP
    GAP = gap

    # 先走集保官方開放資料（全市場一次到位、不落後）。成功就結束；失敗才退回 norway 逐檔抓。
    off = official_week()
    # **開放資料可能比我們手上的還舊**（2026-10-23 實測：官網查詢頁已是 10/16，開放資料卻退回 10/08）。
    # 以前只要拿到東西就算成功、也不退回 norway，結果整週卡在舊資料（10/16 那週拖到週日才抓到）。
    # 現在：官方週次沒有比本機新 → 看 norway 有沒有比本機新；都沒有就當「還沒公布」，
    # 回非 0 讓下一次排程（週五 21:30 → 週六 09:00 → 週六 10:00 補跑）繼續重試，不上架舊東西。
    have = local_latest_week()
    if off and have and off[0] <= have:
        log(f"集保官方開放資料仍是 {off[0]}，沒有比本機的 {have} 新。")
        off_wk, off = off[0], None
        import os as _os
        nw = None if _os.environ.get("FLOW_CLOUD") == "1" else latest_week()
        if not nw or nw <= have:
            raise SystemExit(f"集保這週還沒公布（官方開放資料 {off_wk}、norway {nw or '查不到'}、本機已有 {have}），下一次排程再試。")
        log(f"  norway 已經有 {nw}，改用 norway 逐檔更新。")
    if off:
        wk, data = off
        log(f"集保官方開放資料：{wk}　{len(data)} 檔")
        merge()
        tdcc_p = TDCC_DIR / "tdcc.json"
        cur = json.loads(tdcc_p.read_text(encoding="utf-8")) if tdcc_p.exists() else {}
        scope = set(cur) | set(targets(all_market))
        upd, new = apply_official(wk, data, scope)
        log(f"  已接上 {wk}：更新 {upd} 檔、新建 {new} 檔（範圍 {len(scope)} 檔，官方沒有的 "
            f"{len(scope - set(data))} 檔維持原樣）")
        merge()
        return 0
    import os
    if os.environ.get("FLOW_CLOUD") == "1":
        # norway 擋國外機房，退回去只會一檔一檔失敗、白跑一個多小時
        raise SystemExit("集保官方開放資料抓不到；雲端不退回 norway，下一次排程再試。")
    log("  改用 norway 逐檔更新。")

    wk = latest_week()
    if not wk:
        raise SystemExit("[中止] 探測不到最新週次（2330 抓取失敗）。")
    log(f"站上最新集保週次：{wk}")

    # **先合併一次，再判斷誰落後。**
    # 「是不是最新」是讀 tdcc.json 判斷的，而 tdcc.json 只在整輪跑完時才由 merge() 重寫。
    # 一旦中途被中止（背景作業有時間上限，這支要跑一個多小時，必然會被切成好幾段），
    # 個股檔其實已經更新了，tdcc.json 卻還是舊的——下一輪就從頭再抓一次同樣的股票。
    # 2026-10-04 實測：第三輪 30 分鐘只多了 14 檔，其餘時間都在重抓已經有的。
    # merge() 只做本地檔案合併、不連網，先跑一次成本接近零。
    merge()

    tdcc_p = TDCC_DIR / "tdcc.json"
    cur = json.loads(tdcc_p.read_text(encoding="utf-8")) if tdcc_p.exists() else {}
    sheet_p = TDCC_DIR / "sheet.json"
    in_sheet = set(json.loads(sheet_p.read_text(encoding="utf-8"))) if sheet_p.exists() else set()

    scope = set(cur) | set(targets(all_market))   # 已收錄的 ＋ 目前範圍
    stale, fresh, skipped_sheet = [], 0, 0
    for c in sorted(scope):
        have = cur.get(c, {}).get("dates", [])
        if have and have[0] >= wk:
            fresh += 1
            continue
        if c in in_sheet and not include_sheet:
            skipped_sheet += 1
            continue
        stale.append(c)

    log(f"涵蓋 {len(scope)} 檔：已是最新 {fresh}，需更新 {len(stale)}"
        + (f"，Sheet 來源略過 {skipped_sheet}（加 --include-sheet 可一併更新）" if skipped_sheet else ""))

    if in_sheet:
        sheet_latest = max((r["dates"][0] for r in json.loads(sheet_p.read_text(encoding="utf-8")).values()
                            if r.get("dates")), default="?")
        if sheet_latest < wk:
            log(f"[注意] 集保 Sheet 停在 {sheet_latest}，站上已是 {wk}。")
            log(f"       重新匯出「神秘金字塔」xlsx 到 data/_tdcc/ 後跑 python src/tdcc.py，")
            log(f"       或用 --include-sheet 直接從網站更新那些股票。")

    if not stale:
        merge()
        if skipped_sheet:
            log(f"網站來源已是最新；Sheet 來源 {skipped_sheet} 檔仍停在舊週次（見上方提示）。")
        else:
            log("全部已是最新，無需更新。")
        return 0

    log(f"間隔 {GAP} 秒，預估約 {len(stale)*(GAP+4.5)/60:.0f} 分鐘")
    ok = fail = 0
    t0 = time.time()
    for k, code in enumerate(stale, 1):
        rec = fetch_one(code)
        if rec:
            (WEB_DIR / f"{code}.json").write_text(
                json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            ok += 1
        else:
            fail += 1
        if k % 25 == 0 or k == len(stale):
            el = time.time() - t0
            log(f"  {k}/{len(stale)}　成功 {ok} 失敗 {fail}　"
                f"已花 {el/60:.0f} 分，估計剩 {(el/k)*(len(stale)-k)/60:.0f} 分")
        if k < len(stale):
            time.sleep(GAP)
    log(f"完成：成功 {ok}，失敗 {fail}")
    merge()
    log("記得跑 python src/build.py --rebuild 讓成品帶上新資料。")
    return 0


def main(argv: list) -> int:
    global GAP
    refresh = "--refresh" in argv
    limit = 0
    for a in argv:
        if a.startswith("--limit"):
            limit = int(a.split("=", 1)[1]) if "=" in a else int(argv[argv.index(a) + 1])
        if a.startswith("--gap"):
            GAP = float(a.split("=", 1)[1]) if "=" in a else float(argv[argv.index(a) + 1])

    if "--weekly" in argv:
        WEB_DIR.mkdir(parents=True, exist_ok=True)
        return weekly(GAP, "--include-sheet" in argv, "--all" in argv)

    explicit = [a for a in argv if a.isdigit() and len(a) >= 4]
    codes = explicit or targets("--all" in argv)

    WEB_DIR.mkdir(parents=True, exist_ok=True)
    have = {f.stem for f in WEB_DIR.glob("*.json")}
    sheet_p = TDCC_DIR / "sheet.json"
    in_sheet = set(json.loads(sheet_p.read_text(encoding="utf-8"))) if sheet_p.exists() else set()

    todo = [c for c in codes if refresh or (c not in have and c not in in_sheet)]
    if limit:
        todo = todo[:limit]

    log(f"目標 {len(codes)} 檔　Sheet 已有 {len(set(codes) & in_sheet)}　"
        f"已抓過 {len(set(codes) & have)}　本次要抓 {len(todo)}")
    if not todo:
        merge()
        return 0
    log(f"間隔 {GAP} 秒，預估約 {len(todo)*(GAP+4.5)/60:.0f} 分鐘")

    ok = fail = 0
    t0 = time.time()
    for k, code in enumerate(todo, 1):
        rec = fetch_one(code)
        if rec:
            (WEB_DIR / f"{code}.json").write_text(
                json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            ok += 1
        else:
            fail += 1
        if k % 25 == 0 or k == len(todo):
            el = time.time() - t0
            log(f"  {k}/{len(todo)}　成功 {ok} 失敗 {fail}　"
                f"已花 {el/60:.0f} 分，估計剩 {(el/k)*(len(todo)-k)/60:.0f} 分")
        if k < len(todo):
            time.sleep(GAP)

    log(f"完成：成功 {ok}，失敗 {fail}")
    merge()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
