#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自建資金流 — 官方資料抓取
=========================
從證交所與櫃買中心抓每日三大法人買賣超與收盤行情，存成本機每日檔。
這是 Tide 版本的替代來源：資料完全來自官方公開資訊，沒有第三方商業產品的
授權問題，可以自由分享，而且**回溯得比 Tide 深得多**（Tide 只到 2026-06-03）。

四個端點（全部免金鑰，已實測）：
  上市法人  TWSE  fund/T86?date=YYYYMMDD&selectType=ALL      可回溯至 2015
  上市收盤  TWSE  afterTrading/MI_INDEX?date=&type=ALLBUT0999 表中含「證券代號」者
  上櫃法人  TPEX  insti/dailyTrade  (POST, date=YYYY/MM/DD)   可回溯至 2020
  上櫃收盤  TPEX  afterTrading/otc?type=EW&date=YYYY/MM/DD

**欄位對應是用算術驗證的，不是照名稱猜的**（櫃買的欄位名稱全叫「買賣超股數」，
分不出類別）。驗證方式見 verify()：外資合計＝外陸資＋外資自營商、
自營合計＝自行＋避險、三大法人＝外資＋投信＋自營。各 400 列零誤差。

用法：
    python twse.py 2026-09-23            # 抓指定日
    python twse.py 2026-09-01 2026-09-23 # 抓區間（含頭尾）
    python twse.py --back 30             # 從今天往前抓 30 個日曆日
    python twse.py --verify 2026-09-23   # 只做欄位算術驗證
"""
from __future__ import annotations

import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "_twse"
MARGIN_DIR = ROOT / "data" / "_margin"   # 融資融券另存，現有法人資料不必重抓
MARGIN_FLOW = ROOT / "data" / "_margin_flow"   # 每天融資買進、賣出、現償（margin_cost.py 重播推估成本用）

UA = {"User-Agent": "Mozilla/5.0 (glacier-selfbuilt; local analysis)"}
GAP = 3.0            # 證交所會限流，請求間隔放保守一點
TIMEOUT = 45

T86 = "https://www.twse.com.tw/rwd/zh/fund/T86?date={d}&selectType=ALL&response=json"
MI = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={d}&type=ALLBUT0999&response=json"
TPEX_INSTI = "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade"
TPEX_OTC = "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?type=EW&date={d}&response=json"
TWSE_MARGN = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={d}&selectType=ALL&response=json"
TPEX_MARGIN = "https://www.tpex.org.tw/www/zh-tw/margin/balance?date={d}&response=json"


def _ssl_ctx():
    """證交所的 TLS 憑證缺少 Subject Key Identifier 擴充欄位，
    Python 3.13+ 預設的嚴格 X.509 檢查（VERIFY_X509_STRICT）會直接拒絕
    （curl 比較寬鬆所以過得了，這是兩邊行為差異，不是程式錯誤）。

    這裡**只關掉擴充欄位的嚴格檢查**，憑證鏈驗證與主機名稱比對都保留
    （verify_mode=CERT_REQUIRED、check_hostname=True），不是停用 TLS 驗證。
    """
    c = ssl.create_default_context()
    c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return c


SSL_CTX = _ssl_ctx()


def log(m):
    print(m, flush=True)


def num(s) -> float:
    s = str(s or "").replace(",", "").strip()
    if not s or s in ("--", "-", "---"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def get(url: str, data: dict | None = None, retries: int = 4):
    body = urllib.parse.urlencode(data).encode() if data else None
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=UA)
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=SSL_CTX) as r:
                return json.loads(r.read().decode("utf-8", errors="replace"))
        except Exception as e:
            last = e
            if attempt < retries:
                time.sleep(min(2 ** attempt, 15))
    log(f"    下載失敗：{type(last).__name__} {url[:70]}")
    return None


# ---------------------------------------------------------------- 解析

def parse_t86(j) -> dict:
    """上市法人。欄位索引已用算術驗證：
       [4]外陸資 [7]外資自營商 [10]投信 [11]自營商 [18]三大法人"""
    out = {}
    for r in (j or {}).get("data", []):
        if len(r) < 19:
            continue
        sid = r[0].strip()
        out[sid] = {
            "fg": num(r[4]) + num(r[7]),     # 外資（外陸資 ＋ 外資自營商）
            "it": num(r[10]),                # 投信
            "dl": num(r[11]),                # 自營商
            "tot": num(r[18]),               # 三大法人
        }
    return out


def parse_tpex_insti(j) -> dict:
    """上櫃法人。欄位索引已用算術驗證：
       [10]外資合計 [13]投信 [22]自營合計 [23]三大法人"""
    out = {}
    for t in (j or {}).get("tables", []):
        for r in t.get("data", []):
            if len(r) < 24:
                continue
            sid = r[0].strip()
            out[sid] = {
                "fg": num(r[10]),
                "it": num(r[13]),
                "dl": num(r[22]),
                "tot": num(r[23]),
            }
    return out


def parse_index(j) -> dict | None:
    """大盤。MI_INDEX 第一張表「價格指數(臺灣證券交易所)」裡的發行量加權股價指數。

    這張表跟每日收盤行情在**同一個回應**裡，抓股價時本來就下載了，
    先前只是沒解析——所以補這個不需要多一次請求。

    漲跌百分比那一欄，負數自己帶負號、正數不帶，所以一律以「漲跌(+/-)」欄為準
    （那一欄是 HTML 片段，紅 + 綠 -，跟個股的 parse_mi 同一套判斷）。
    """
    for t in (j or {}).get("tables", []):
        f = t.get("fields") or []
        if not f or str(f[0]) != "指數":
            continue
        for r in t.get("data", []):
            if not r or str(r[0]).strip() != "發行量加權股價指數":
                continue
            close = num(r[1])
            if close <= 0:
                return None
            sign = -1 if "-" in str(r[2]) else 1
            return {"close": close, "chg": round(abs(num(r[4])) * sign, 2),
                    "pts": round(abs(num(r[3])) * sign, 2)}
    return None


def parse_mi(j) -> dict:
    """上市收盤。取含「證券代號」的那張表。
       [2]成交股數 [4]成交金額 [8]收盤價 [9]漲跌符號 [10]漲跌價差
       量能欄位一直都在同一個回應裡，先前只是沒取。
       驗證式：成交金額 / 成交股數 = 均價，必落在當日最低[7]與最高[6]之間。"""
    out = {}
    for t in (j or {}).get("tables", []):
        f = t.get("fields") or []
        if not f or "證券代號" not in str(f[0]):
            continue
        for r in t.get("data", []):
            if len(r) < 11:
                continue
            close = num(r[8])
            if close <= 0:
                continue
            sign = -1 if "-" in str(r[9]) else 1
            diff = num(r[10]) * sign
            prev = close - diff
            out[r[0].strip()] = {
                "close": close,
                "chg": round(diff / prev * 100, 2) if prev else 0.0,
                "vol": num(r[2]),          # 成交股數
                "amt": num(r[4]),          # 成交金額（元）
            }
    return out


def parse_tpex_otc(j) -> dict:
    """上櫃收盤：[2]收盤 [3]漲跌（已含正負號）[7]成交股數 [8]成交金額（元）
       驗證式同上市：成交金額 / 成交股數 = 均價，落在最低[6]與最高[5]之間。"""
    out = {}
    for t in (j or {}).get("tables", []):
        for r in t.get("data", []):
            if len(r) < 4:
                continue
            close = num(r[2])
            if close <= 0:
                continue
            diff = num(r[3])
            prev = close - diff
            out[r[0].strip()] = {
                "close": close,
                "chg": round(diff / prev * 100, 2) if prev else 0.0,
                "vol": num(r[7]) if len(r) > 8 else None,
                "amt": num(r[8]) if len(r) > 8 else None,
            }
    return out


def parse_twse_margin(j) -> dict:
    """上市融資融券。取欄位首欄為「代號」的那張表。
       [5]融資前日 [6]融資今日 [11]融券前日 [12]融券今日，單位為張。
       驗證式：融資今日 = 前日 + 買進[2] - 賣出[3] - 現金償還[4]"""
    out = {}
    for t in (j or {}).get("tables", []):
        f = t.get("fields") or []
        if not f or ("代號" not in str(f[0]) and "證券代號" not in str(f[0])):
            continue
        for r in t.get("data", []):
            if len(r) < 13:
                continue
            out[r[0].strip()] = {"mg": num(r[6]), "mg_prev": num(r[5]),
                                 "sh": num(r[12]), "sh_prev": num(r[11]),
                                 "buy": num(r[2]), "sell": num(r[3]), "repay": num(r[4])}
    return out


def parse_tpex_margin(j) -> dict:
    """上櫃融資融券。[2]前資 [6]資餘額 [10]前券 [14]券餘額，單位為張。
       驗證式：資餘額 = 前資 + 資買[3] - 資賣[4] - 現償[5]
               券餘額 = 前券 + 券賣[11] - 券買[12] - 券償[13]"""
    out = {}
    for t in (j or {}).get("tables", []):
        for r in t.get("data", []):
            if len(r) < 15:
                continue
            out[r[0].strip()] = {"mg": num(r[6]), "mg_prev": num(r[2]),
                                 "sh": num(r[14]), "sh_prev": num(r[10]),
                                 "buy": num(r[3]), "sell": num(r[4]), "repay": num(r[5])}
    return out


def save_margin_flow(d: str, tw: dict, otc: dict) -> None:
    """{"t": 上市, "o": 上櫃}，每市場 {代號: [買進, 賣出, 現償, 餘額]}，單位張，只收 4 碼。"""
    pick = lambda src: {s: [v["buy"], v["sell"], v["repay"], v["mg"]] for s, v in src.items() if s.isdigit() and len(s) == 4}
    MARGIN_FLOW.mkdir(parents=True, exist_ok=True)
    (MARGIN_FLOW / f"{d}.json").write_text(json.dumps({"t": pick(tw), "o": pick(otc)}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def fetch_margin_day(d: str, force: bool = False) -> dict | None:
    """融資融券。單位張。非交易日回 None。"""
    cache = MARGIN_DIR / f"{d}.json"
    if cache.exists() and not force and (MARGIN_FLOW / f"{d}.json").exists():
        return json.loads(cache.read_text(encoding="utf-8"))

    tw = parse_twse_margin(get(TWSE_MARGN.format(d=d.replace("-", ""))))
    time.sleep(GAP)
    otc = parse_tpex_margin(get(TPEX_MARGIN.format(d=d.replace("-", "/"))))
    if not tw and not otc:
        return None

    stocks = {}
    for src in (tw, otc):
        for sid, v in src.items():
            if not sid.isdigit() or len(sid) != 4:
                continue
            stocks[sid] = [v["mg"], v["sh"], v["mg_prev"], v["sh_prev"]]
    if not stocks:
        return None
    save_margin_flow(d, tw, otc)
    rec = {"date": d, "stocks": stocks}
    MARGIN_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return rec


def margin_available() -> list:
    if not MARGIN_DIR.exists():
        return []
    return sorted(p.stem for p in MARGIN_DIR.glob("*.json"))


# ---------------------------------------------------------------- 抓一天

def fetch_day(d: str, force: bool = False, partial_ok: bool = True) -> dict | None:
    """d = YYYY-MM-DD。非交易日回 None。

    partial_ok：法人資料還沒出、但收盤價已經有的時候，先寫一份只有價格的
    「半天份」。**半天份永遠會在下次執行時重抓**，所以法人一出就自動補齊。
    """
    cache = OUT_DIR / f"{d}.json"
    cached = None
    if cache.exists() and not force:
        cached = json.loads(cache.read_text(encoding="utf-8"))
        # 半天份不算數：直接往下重抓，拿得到完整的就覆蓋，
        # 拿不到就在最後原樣寫回去。沒有這一段，半天份會跟完整的一樣被永久保留。
        if not cached.get("partial"):
            return cached

    ymd = d.replace("-", "")
    slash = d.replace("-", "/")

    insti_tw = parse_t86(get(T86.format(d=ymd)));            time.sleep(GAP)
    mi = get(MI.format(d=ymd))
    px_tw = parse_mi(mi)
    idx = parse_index(mi);                                   time.sleep(GAP)
    insti_otc = parse_tpex_insti(get(TPEX_INSTI, {"type": "Daily", "sect": "EW",
                                                  "date": slash, "response": "json"}))
    time.sleep(GAP)
    px_otc = parse_tpex_otc(get(TPEX_OTC.format(d=slash)))

    if not insti_tw and not insti_otc and not (partial_ok and (px_tw or px_otc)):
        return None                        # 非交易日

    stocks = {}
    for insti, px, mkt in ((insti_tw, px_tw, 0), (insti_otc, px_otc, 1)):
        if not insti:
            continue                       # 這個市場的法人還沒發布：不收（半天份由 build_partial 處理）
        # **以收盤價為骨架，不是以法人名單為骨架。**
        # T86／櫃買法人只列「當天有法人買賣」的股票；沒有任何法人動作的股票根本不在名單裡。
        # 原本迴圈走法人名單，於是這些股票整檔消失——連同它們在選股站的命中一起（2026-10-14 發現：
        # 海柏特、實威、中茂等每天有 3~8 檔選股命中被丟掉，半天份有、法人發布後反而沒了）。
        # 法人名單已發布而這檔不在裡面，就是「法人當天沒動作」＝ 0，不是「沒有資料」。
        for sid, p in px.items():
            if not sid.isdigit() or len(sid) != 4 or not p:
                continue                   # 只留 4 碼普通股，排除 ETF/權證/DR；沒收盤價算不出金額
            v = insti.get(sid) or {"fg": 0, "it": 0, "dl": 0, "tot": 0}
            # [7]成交金額（元）。金額而非股數：要拿來當「法人買超佔多少比重」的分母，
            # 買超本身是金額，分母也必須是金額，除以股數會得到沒有意義的數字。
            stocks[sid] = [v["fg"], v["it"], v["dl"], v["tot"], p["close"], p["chg"], mkt,
                           p.get("amt"), p.get("vol")]       # [8]成交股數（2026-10-13 新增）

    if not stocks:
        # 法人兩邊都空（T86 還沒發布）但價格有了——這是最常見的半天份情形，
        # 走到這裡 stocks 會是空的，因為上面那個迴圈是以法人為骨架。
        if partial_ok and (px_tw or px_otc):
            r = build_partial(d, px_tw, px_otc, idx, cache)
            if r:
                return r
        return cached

    # 完整性防護：官方法人資料是「陸續出」的，16:00~17:30 之間抓到的可能只有一部分。
    # 2026-09-30 實測：17:00 左右抓到 792 檔（缺台積電），17:42 重抓變 1,880 檔——
    # 而半成品一旦寫進快取就永遠不會再更新，畫面上看起來只像「那天股票比較少」。
    # 這跟 §7.1 的「藏鋒 0 檔防護」是同一類問題：把上游未就緒偽裝成正常結果。
    # 用「最近一個已快取交易日」當基準，低於七成就拒絕快取並大聲警告。
    # 基準日有兩個條件，兩個都踩過坑：
    #   1. **不能是 d 自己。** 半天份會先寫檔，下一輪重抓時 available() 就包含 d，
    #      prev[-1] 變成 d 本身 -> 「2026-10-12 只有 787 檔，前一交易日 2026-10-12
    #      有 1960 檔」，自己跟自己比，永遠過不了。
    #   2. **不能是半天份。** 半天份以價格為骨架（1,960 檔），比完整日（1,870 檔）
    #      還多，拿它當門檻會把正常的日子也擋下來。
    prev = [x for x in available() if x < d]
    base_day = None
    for x in reversed(prev):
        try:
            b = json.loads((OUT_DIR / f"{x}.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        if not b.get("partial"):
            base_day, base = x, b
            break
    if base_day:
        try:
            n0 = len(base.get("stocks") or {})
            if n0 and len(stocks) < n0 * 0.7:
                log(f"  [警告] {d} 只有 {len(stocks)} 檔，前一交易日 {base_day} 有 {n0} 檔")
                log(f"         法人資料還沒出齊，不當成完整的一天")
                if partial_ok:
                    r = build_partial(d, px_tw, px_otc, idx, cache)
                    if r:
                        return r
                return cached
        except Exception as e:
            log(f"  完整性檢查略過：{e}")

    rec = {"date": d, "stocks": stocks, "zero_insti_filled": True}   # 以收盤價為骨架組出來的，不需要 backfill_zero_insti.py
    if idx:
        rec["index"] = idx
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return rec


def build_partial(d: str, px_tw: dict, px_otc: dict, idx, cache) -> dict | None:
    """只有收盤價的半天份。

    **為什麼值得做。** 證交所的法人買賣超（T86）常常要到 17:30~18:00 才出，
    但收盤價 16:00 前就有了。族群進榜那一頁只用到選股站紀錄 ＋ 收盤價 ＋ 大盤，
    根本不碰法人——為了法人而讓整天的資料都進不來，等於把一個小時前就能看的
    東西鎖住。法人欄位全部填 None（不是 0），畫面顯示「—」。

    **0 和 None 的差別在這裡是關鍵。** 填 0 的話「法人今天沒買賣」和
    「法人資料還沒出」在畫面上長得一樣，而且會被算進 5 日／20 日累計，
    把真實的買超稀釋掉。
    """
    stocks = {}
    for px, mkt in ((px_tw, 0), (px_otc, 1)):
        for sid, p in (px or {}).items():
            if not sid.isdigit() or len(sid) != 4 or not p:
                continue
            stocks[sid] = [None, None, None, None, p["close"], p["chg"], mkt, p.get("amt"), p.get("vol")]
    if not stocks:
        return None
    rec = {"date": d, "stocks": stocks, "partial": True}
    if idx:
        rec["index"] = idx
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"  {d}  半天份：收盤價 {len(stocks)} 檔，法人資料尚未發布（稍後重跑會自動補齊）")
    return rec


def available() -> list:
    if not OUT_DIR.exists():
        return []
    return sorted(p.stem for p in OUT_DIR.glob("*.json"))


# ---------------------------------------------------------------- 驗證

def verify(d: str) -> int:
    """欄位對應的算術自我檢查。改動索引後務必重跑。"""
    ymd, slash = d.replace("-", ""), d.replace("-", "/")
    ok = True

    j = get(T86.format(d=ymd))
    rows = [r for r in (j or {}).get("data", []) if len(r) >= 19][:400]
    bad = [r[0] for r in rows if abs(num(r[18]) - (num(r[4]) + num(r[7]) + num(r[10]) + num(r[11]))) > 1]
    log(f"  T86  三大法人 == 外陸資+外資自營商+投信+自營　{'OK' if not bad else 'X ' + str(bad[:3])}"
        f"（n={len(rows)}）")
    ok &= not bad

    time.sleep(GAP)
    j = get(TPEX_INSTI, {"type": "Daily", "sect": "EW", "date": slash, "response": "json"})
    rows = [r for t in (j or {}).get("tables", []) for r in t.get("data", []) if len(r) >= 24][:400]
    b1 = [r[0] for r in rows if abs(num(r[10]) - (num(r[4]) + num(r[7]))) > 1]
    b2 = [r[0] for r in rows if abs(num(r[23]) - (num(r[10]) + num(r[13]) + num(r[22]))) > 1]
    log(f"  TPEX 外資合計 == 外陸資+外資自營商　　　　　{'OK' if not b1 else 'X ' + str(b1[:3])}（n={len(rows)}）")
    log(f"  TPEX 三大法人 == 外資+投信+自營　　　　　　{'OK' if not b2 else 'X ' + str(b2[:3])}（n={len(rows)}）")
    ok &= not b1 and not b2

    time.sleep(GAP)
    j = get(TWSE_MARGN.format(d=ymd))
    rows = [r for t in (j or {}).get("tables", []) for r in t.get("data", [])
            if len(r) >= 13 and str(r[0]).strip().isdigit()][:400]
    b3 = [r[0] for r in rows if abs(num(r[6]) - (num(r[5]) + num(r[2]) - num(r[3]) - num(r[4]))) > 1]
    log(f"  TWSE 融資今日 == 前日+買進-賣出-現金償還　　{'OK' if not b3 else 'X ' + str(b3[:3])}（n={len(rows)}）")
    ok &= not b3

    time.sleep(GAP)
    j = get(TPEX_MARGIN.format(d=slash))
    rows = [r for t in (j or {}).get("tables", []) for r in t.get("data", []) if len(r) >= 15][:400]
    b4 = [r[0] for r in rows if abs(num(r[6]) - (num(r[2]) + num(r[3]) - num(r[4]) - num(r[5]))) > 1]
    b5 = [r[0] for r in rows if abs(num(r[14]) - (num(r[10]) + num(r[11]) - num(r[12]) - num(r[13]))) > 1]
    log(f"  TPEX 資餘額 == 前資+資買-資賣-現償　　　　　{'OK' if not b4 else 'X ' + str(b4[:3])}（n={len(rows)}）")
    log(f"  TPEX 券餘額 == 前券+券賣-券買-券償　　　　　{'OK' if not b5 else 'X ' + str(b5[:3])}（n={len(rows)}）")
    ok &= not b4 and not b5

    # 成交金額／成交股數欄位（2026-09-30 新增）
    # 驗證式：成交金額 / 成交股數 = 當日均價，必落在當日最低與最高之間。
    # 這比「欄位名稱看起來對」強得多——名稱可能改、欄位可能挪，但均價不可能跑到區間外。
    #
    # 篩選條件必須與 fetch_day 實際採用的範圍一致（四碼普通股、有收盤價），否則會誤報：
    #   - 開高低收皆為 '--'：當天只有盤後定價或零股成交（如 1341、1538 曾各成交 15 股、126 股）。
    #     parse_mi 本來就會因 close<=0 跳過，不在我們的資料裡。
    #   - 六碼 ETF（如 006203）：均價可能因鉅額交易落在盤中區間外，而 fetch_day 只收四碼普通股。
    # 對不會用到的列報警，久了就會養成忽略警告的習慣，那比沒有驗證更糟。
    time.sleep(GAP)
    j = get(MI.format(d=ymd))
    rows = [r for t in (j or {}).get("tables", []) if "證券代號" in str((t.get("fields") or [""])[0])
            for r in t.get("data", [])
            if len(r) >= 11 and num(r[2]) > 0 and num(r[6]) > 0 and num(r[8]) > 0
            and r[0].strip().isdigit() and len(r[0].strip()) == 4][:400]
    b6 = [r[0] for r in rows
          if not (num(r[7]) - 0.02 <= num(r[4]) / num(r[2]) <= num(r[6]) + 0.02)]
    log(f"  TWSE 成交金額/成交股數 落在最低~最高之間　{'OK' if not b6 else 'X ' + str(b6[:3])}（n={len(rows)}）")

    time.sleep(GAP)
    j = get(TPEX_OTC.format(d=slash))
    rows = [r for t in (j or {}).get("tables", []) for r in t.get("data", [])
            if len(r) >= 9 and num(r[7]) > 0 and num(r[5]) > 0 and num(r[2]) > 0
            and r[0].strip().isdigit() and len(r[0].strip()) == 4][:400]
    b7 = [r[0] for r in rows
          if not (num(r[6]) - 0.02 <= num(r[8]) / num(r[7]) <= num(r[5]) + 0.02)]
    log(f"  TPEX 成交金額/成交股數 落在最低~最高之間　{'OK' if not b7 else 'X ' + str(b7[:3])}（n={len(rows)}）")
    ok &= not b6 and not b7

    return 0 if ok else 1


# ---------------------------------------------------------------- 主流程

def index_backfill() -> int:
    """替已快取但沒有 index 欄位的日檔補抓大盤。

    加權指數是後來才開始存的，先前 65 天的快取都沒有。
    整天重抓要六個端點、約 20 分鐘，而這裡只需要 MI_INDEX 一個——
    所以單獨做一個補抓模式，只打那一個端點、只改 index 欄位，不動 stocks。
    """
    todo = []
    for d in available():
        p = OUT_DIR / f"{d}.json"
        if "index" not in json.loads(p.read_text(encoding="utf-8")):
            todo.append(d)
    if not todo:
        log("所有日檔都已有大盤指數，不用補")
        return 0
    log(f"要補 {len(todo)} 天的大盤指數，間隔 {GAP} 秒，預估約 {len(todo)*GAP/60:.0f} 分")
    ok = fail = 0
    for i, d in enumerate(todo, 1):
        idx = parse_index(get(MI.format(d=d.replace("-", ""))))
        p = OUT_DIR / f"{d}.json"
        if idx:
            rec = json.loads(p.read_text(encoding="utf-8"))
            rec["index"] = idx
            p.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            ok += 1
        else:
            log(f"  {d} 取不到大盤指數")
            fail += 1
        if i % 10 == 0 or i == len(todo):
            log(f"  {i}/{len(todo)}　成功 {ok} 失敗 {fail}")
        if i < len(todo):
            time.sleep(GAP)
    log(f"完成：成功 {ok}，失敗 {fail}")
    return 0


def recheck_insti(d: str) -> int:
    """事後核對法人買賣超（2026-12-26 學員反映研華近 5 日法人被證交所事後修正，從 -6.41 億變 +11.02 億）。
    證交所／櫃買的投信等數字會在公布後修正，而 fetch_day 抓完整的一天就永遠跳過，所以舊數字會一直留著。
    這裡只重打兩個法人端點（上市 T86、上櫃），跟已存的 [0]外資 [1]投信 [2]自營 [3]合計 比，不同就覆蓋；
    價格、成交量不動。官方名單太短（還沒出齊）就略過那個市場，不拿殘缺名單去改。回傳改了幾檔。"""
    p = OUT_DIR / f"{d}.json"
    if not p.exists():
        return 0
    rec = json.loads(p.read_text(encoding="utf-8"))
    if rec.get("partial"):
        return 0                                          # 半天份本來就會整份重抓
    st = rec.get("stocks") or {}
    ymd, slash = d.replace("-", ""), d.replace("-", "/")
    tw = parse_t86(get(T86.format(d=ymd)))
    time.sleep(GAP)
    otc = parse_tpex_insti(get(TPEX_INSTI, {"type": "Daily", "sect": "EW", "date": slash, "response": "json"}))
    n = 0
    for mkt, ins, need in ((0, tw, 700), (1, otc, 150)):
        have = sum(1 for r in st.values() if len(r) > 6 and r[6] == mkt)
        if len(ins) < min(need, have * 0.3) or len(ins) < 50:
            continue                                      # 這個市場官方名單還沒出齊或抓不到：不動
        for sid, r in st.items():
            if len(r) < 7 or r[6] != mkt:
                continue
            v = ins.get(sid) or {"fg": 0, "it": 0, "dl": 0, "tot": 0}   # 名單沒列＝當天法人沒動作＝0
            new = [v["fg"], v["it"], v["dl"], v["tot"]]
            if r[:4] != new:
                r[:4] = new
                n += 1
    if n:
        p.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"  {d} 法人複查：更新 {n} 檔" if n else f"  {d} 法人複查：沒有變動")
    return n


def refresh_vol(d: str) -> int:
    """晚上再對一次上市的成交量／成交金額（對內版 2026-11-20 起就有；2026-11-30 搬到對外版，兩邊資料才會一樣）。
    16:00 多抓的時候法人已出齊，程式就當這天完整、不再重抓；但收盤後的鉅額交易（最晚到 17:00 左右）
    證交所晚上才併進當天總量 → 11/09、11/10、11/16 各約 26 檔大型股量少 1～5%（11/16 台積電少 4.6%）。
    只打 MI_INDEX 一個端點、只改 data/_twse 的 [7]成交金額 [8]成交股數 與 data/_ohlc 的成交張數，不動價格與法人。回傳改了幾檔。"""
    p = OUT_DIR / f"{d}.json"
    if not p.exists():
        return 0
    px = parse_mi(get(MI.format(d=d.replace("-", ""))))
    if len(px) < 900:                                     # 抓不到或不完整：不動
        log(f"  {d} 成交量複查：證交所回應不完整（{len(px)} 檔），略過")
        return 0
    rec = json.loads(p.read_text(encoding="utf-8"))
    st, n = rec.get("stocks") or {}, 0
    oh_p = OUT_DIR.parent / "_ohlc" / f"{d}.json"
    oh = json.loads(oh_p.read_text(encoding="utf-8")) if oh_p.exists() else {}
    n_oh = 0
    for sid, x in px.items():
        r = st.get(sid)
        if r and len(r) >= 9 and (r[7] != x["amt"] or r[8] != x["vol"]):
            r[7], r[8] = x["amt"], x["vol"]
            n += 1
        o = oh.get(sid)
        if o and len(o) >= 5 and o[4] != round(x["vol"] / 1000):
            o[4] = round(x["vol"] / 1000)
            n_oh += 1
    if n:
        p.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if n_oh:
        oh_p.write_text(json.dumps(oh, separators=(",", ":")), encoding="utf-8")
    log(f"  {d} 成交量複查：法人檔更新 {n} 檔、K 線檔更新 {n_oh} 檔" if n or n_oh else f"  {d} 成交量複查：沒有變動")
    return n + n_oh


def main(argv: list) -> int:
    def dates_in(args):
        return [a for a in args if len(a) == 10 and a.count("-") == 2 and not a.startswith("-")]

    if "--index-backfill" in argv:
        return index_backfill()

    if "--refresh-vol" in argv:                           # python src/twse.py --refresh-vol 2026-11-09 2026-11-16
        for k, d in enumerate(dates_in(argv) or available()[-1:]):
            if k:
                time.sleep(GAP)
            refresh_vol(d)
        return 0

    if "--recheck-insti" in argv:                         # python src/twse.py --recheck-insti 5（最近 5 個已存交易日）；或給日期
        ds = dates_in(argv)
        if not ds:
            k = int(argv[argv.index("--recheck-insti") + 1])
            ds = available()[-k:] if k > 0 else available()
        tot = 0
        for i, d in enumerate(ds):
            if i:
                time.sleep(GAP)
            try:
                tot += recheck_insti(d)
            except Exception as e:                        # noqa: BLE001
                log(f"  {d} 法人複查失敗：{type(e).__name__}")
        log(f"法人複查完成：共更新 {tot} 檔")
        return 0

    if "--verify" in argv:
        d = dates_in(argv)
        return verify(d[0] if d else date.today().isoformat())

    days = []
    if "--back" in argv:
        n = int(argv[argv.index("--back") + 1])
        today = date.today()
        days = [(today - timedelta(days=i)).isoformat() for i in range(n)]
        days = [d for d in days if datetime.strptime(d, "%Y-%m-%d").weekday() < 5]
    else:
        ds = dates_in(argv)
        if len(ds) == 2:
            a, b = sorted(ds)
            cur, end = date.fromisoformat(a), date.fromisoformat(b)
            while cur <= end:
                if cur.weekday() < 5:
                    days.append(cur.isoformat())
                cur += timedelta(days=1)
        else:
            days = ds
    if not days:
        raise SystemExit("[中止] 請指定日期，或用 --back N")

    days = sorted(set(days), reverse=True)
    have = set(available()) & set(margin_available())   # 兩份都有才算抓過
    todo = [d for d in days if d not in have]
    log(f"要處理 {len(days)} 個平日；已快取 {len(days)-len(todo)}，本次抓 {len(todo)}")
    if todo:
        log(f"每日 6 個端點（含融資融券）、間隔 {GAP} 秒，預估約 {len(todo)*6*(GAP+1)/60:.0f} 分鐘")

    ok = holiday = fail = 0
    t0 = time.time()
    for k, d in enumerate(todo, 1):
        try:
            rec = fetch_day(d)
            if rec:
                time.sleep(GAP)
                fetch_margin_day(d)          # 融資融券，另存一份
        except Exception as e:
            log(f"  {d} 例外：{type(e).__name__}")
            rec = None
            fail += 1
        if rec:
            ok += 1
            log(f"  {d}  {len(rec['stocks'])} 檔")
        elif rec is None:
            holiday += 1
            log(f"  {d}  非交易日或無資料")
        if k % 10 == 0:
            el = time.time() - t0
            log(f"  -- {k}/{len(todo)}　已花 {el/60:.0f} 分，估計剩 {(el/k)*(len(todo)-k)/60:.0f} 分")
        if k < len(todo):
            time.sleep(GAP)

    log(f"完成：交易日 {ok}，非交易日 {holiday}，失敗 {fail}")
    a, m = available(), margin_available()
    log(f"本機已有 法人 {len(a)} 天、融資融券 {len(m)} 天："
        f"{(a or [chr(45)])[0]} ~ {(a or [chr(45)])[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
