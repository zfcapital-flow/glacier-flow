# -*- coding: utf-8 -*-
"""首頁的市場儀表（2026-10-24 使用者要的，本機試做）。

  大盤＋季線（60 日均）        證交所 FMTQIK（每月一份，每日收盤指數）
  櫃買指數＋季線               櫃買 indexInfo/inx（每月一份）
  融資維持率（上市／上櫃）      自己算＝Σ(各檔融資餘額張 × 1000 × 收盤價) ÷ 融資金額
                               融資金額取 MI_MARGN「信用交易統計」與櫃買 margin/balance 的合計列；
                               收盤價要含 ETF（槓桿／反向 ETF 的融資很多，只算個股會少三成），所以重抓當天全部行情。
  全市場擔保維持率（官方）     證交所臺股儀表板 BFIJ3U_TREND（2026-09-23 上線，每日盤後）：上市＋上櫃、融資＋融券合併的
                               整戶擔保維持率，加 130% 以下戶數、追繳戶數／金額、處分（斷頭）戶數／金額。存 keep.json
  費半＋季線                   Yahoo ^SOX 日線
  MMTH／NDTH                  **自己算**（Barchart、TradingView 官方值擋程式抓取）：
                               Yahoo 報價的 200 日均線 vs 現價，站上的比例。
                               MMTH 母體＝Nasdaq 交易所公布的全美上市普通股（ETF、權證、特別股、單位排除）且股價 > 2 美元；
                               NDTH 母體＝Nasdaq-100 成分股。
                               2026-10-23 對帳（Barchart 官方）：MMTH 43.87 vs 自算 44.06；NDTH 55.44 vs 54.5。
                               「股價 > 2 美元」是對帳時找到最接近的母體（全部普通股 37.6、>1 美元 41.0、>5 美元 48.8），
                               只對了一天，之後每天會存一筆自算值，跟官方再對幾天確認。
                               TradingView 的 MMTH 就是 Barchart 提供的（symbol_search 的 provider_id=barchart），
                               沒有公開 API；Barchart 網站擋程式（403）——不繞。
  台股站上季線％／台股 MMTH    data/_ohlc：上市櫃一般股（代號不是 0 開頭）收盤 > 60／200 日均線的比例

存放 data/_mkt/：taiex.json、otc.json、sox.json、spx.json（{日期: 收盤}）、margin/<日>.json、us/<美股日>.json

  python src/market_extra.py --daily            # 每日：補指數、當天融資維持率、美股快照
  python src/market_extra.py --margin-back 80   # 融資維持率回補最近 80 個有融資資料的交易日
  python src/market_extra.py --keep             # 官方全市場擔保維持率回補（儀表板 9/18 起才有）
  python src/market_extra.py --ndth-back        # NDTH 用日線回補歷史（MMTH 母體太大，只能從今天起累積）
"""
from __future__ import annotations

import http.cookiejar
import io
import json
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "data" / "_mkt"
OHLC = ROOT / "data" / "_ohlc"
GAP = 3.0
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}


def log(m):
    try:
        print(m, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(m.encode(enc, "replace").decode(enc), flush=True)


def _rd(p: Path, d=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return d


def _wr(p: Path, o) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _roc(s: str) -> str:
    """115/10/01 → 2026-10-01"""
    y, m, d = s.strip().split("/")
    return f"{int(y) + 1911:04d}-{int(m):02d}-{int(d):02d}"


def _months(n: int):
    t = date.today().replace(day=1)
    out = []
    for _ in range(n):
        out.append(t)
        t = (t - timedelta(days=1)).replace(day=1)
    return out[::-1]


# ---------------------------------------------------------------- 指數（大盤、櫃買）

def taiex(months: int = 5) -> dict:
    """{日期: 收盤}。過去的月份抓過就不再抓，當月每次重抓。"""
    f = BASE / "taiex.json"
    s = _rd(f, {})
    have = {k[:7] for k in s}
    for m in _months(months):
        ym = m.strftime("%Y-%m")
        if ym in have and ym != date.today().strftime("%Y-%m"):
            continue
        j = twse.get(f"https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date={m.strftime('%Y%m%d')}&response=json")
        for r in (j or {}).get("data", []) or []:
            v = twse.num(r[4])
            if v > 0:
                s[_roc(r[0])] = v
        time.sleep(GAP)
    _wr(f, dict(sorted(s.items())))
    return s


def otc_index(months: int = 5) -> dict:
    f = BASE / "otc.json"
    s = _rd(f, {})
    have = {k[:7] for k in s}
    for m in _months(months):
        ym = m.strftime("%Y-%m")
        if ym in have and ym != date.today().strftime("%Y-%m"):
            continue
        j = twse.get(f"https://www.tpex.org.tw/www/zh-tw/indexInfo/inx?date={m.strftime('%Y/%m/01')}&response=json")
        for t in (j or {}).get("tables", []):
            for r in t.get("data", []) or []:
                v = twse.num(r[4])
                if v > 0:
                    s[r[0].replace("/", "-")] = v
        time.sleep(GAP)
    _wr(f, dict(sorted(s.items())))
    return s


# ---------------------------------------------------------------- 融資維持率

def _all_px(d: str) -> dict:
    """當天上市＋上櫃全部代號（含 ETF）的收盤價。"""
    px = {}
    for t in (twse.get(twse.MI.format(d=d.replace("-", ""))) or {}).get("tables", []):
        f = t.get("fields") or []
        if f and "證券代號" in str(f[0]):
            for r in t.get("data", []):
                c = twse.num(r[8]) if len(r) > 8 else 0
                if c > 0:
                    px[r[0].strip()] = c
    time.sleep(GAP)
    for t in (twse.get(twse.TPEX_OTC.format(d=d.replace("-", "/"))) or {}).get("tables", []):
        for r in t.get("data", []):
            c = twse.num(r[2]) if len(r) > 2 else 0
            if c > 0:
                px[r[0].strip()] = c
    time.sleep(GAP)
    return px


def margin_ratio(d: str, force: bool = False) -> dict | None:
    """{tw: 上市維持率%, otc: 上櫃維持率%, tw_amt, otc_amt（億）}；融資資料還沒出回 None。"""
    f = BASE / "margin" / f"{d}.json"
    if f.exists() and not force:
        return _rd(f)
    jt = twse.get(twse.TWSE_MARGN.format(d=d.replace("-", "")))
    time.sleep(GAP)
    jo = twse.get(twse.TPEX_MARGIN.format(d=d.replace("-", "/")))
    time.sleep(GAP)
    tw, otc = twse.parse_twse_margin(jt), twse.parse_tpex_margin(jo)
    amt_tw = amt_otc = None
    for t in (jt or {}).get("tables", []):
        if (t.get("fields") or [""])[0] == "項目":
            for r in t.get("data", []):
                if str(r[0]).startswith("融資金額"):
                    amt_tw = twse.num(r[5]) * 1000
    for t in (jo or {}).get("tables", []):
        for r in t.get("summary", []) or []:
            if "融資金" in str(r[1]):
                amt_otc = twse.num(r[6]) * 1000
    if not (tw and otc and amt_tw and amt_otc):
        return None
    px = _all_px(d)
    if len(px) < 1500:
        return None
    # 當天沒成交（暫停交易、冷門股）的沒有收盤價：往前 10 個交易日找最近一個收盤補上（2026-10-24：上櫃有幾天漏 1% 張數）
    prev = sorted(f.stem for f in OHLC.glob("20??-??-??.json") if f.stem < d)[-10:]
    for pd in reversed(prev):
        need = [s_ for s_ in list(tw) + list(otc) if s_ not in px]
        if not need:
            break
        o = _rd(OHLC / f"{pd}.json", {}) or {}
        for s_ in need:
            if s_ in o:
                px[s_] = o[s_][3]

    def ratio(src, amt):
        mv = sum(v["mg"] * 1000 * px[s] for s, v in src.items() if s in px)
        miss = sum(v["mg"] for s, v in src.items() if s not in px)
        tot = sum(v["mg"] for v in src.values()) or 1
        return round(mv / amt * 100, 2), round(miss / tot * 100, 2)

    (rt, mt), (ro, mo) = ratio(tw, amt_tw), ratio(otc, amt_otc)
    rec = {"tw": rt, "otc": ro, "tw_amt": round(amt_tw / 1e8, 1), "otc_amt": round(amt_otc / 1e8, 1),
           "miss": [mt, mo]}                                  # 找不到收盤價的融資張數占比（%），應該接近 0
    _wr(f, rec)
    return rec


# 2026-11-05 使用者：官方有每天公布的全市場擔保維持率就接官方的；自算的上市／上櫃融資維持率保留當參考
KEEP_URL = "https://www.twse.com.tw/rwd/zh/marginTrading/BFIJ3U_TREND?response=json&date={d}&days={n}"


def keep_rows(j) -> dict:
    """BFIJ3U_TREND → {日期: [維持率%, 130%以下戶數, 追繳戶數, 追繳金額億, 處分戶數, 處分金額億]}（金額原本是元）。"""
    out = {}
    if not j or j.get("stat") != "OK":
        return out
    for r in j.get("data") or []:
        d = str(r.get("date") or "")
        if len(d) != 8 or r.get("keepRate") is None:
            continue
        out[f"{d[:4]}-{d[4:6]}-{d[6:]}"] = [r["keepRate"], r.get("belowAccNum"), r.get("callAccNum"),
                                            round((r.get("callAmt") or 0) / 1e8, 2), r.get("exeAccNum"),
                                            round((r.get("exeAmt") or 0) / 1e8, 2)]
    return out


def official_keep(n: int = 30) -> str | None:
    """抓最近 n 個交易日併進 keep.json，回傳手上最新的日期。"""
    f = BASE / "keep.json"
    s = _rd(f, {}) or {}
    s.update(keep_rows(twse.get(KEEP_URL.format(d=date.today().strftime("%Y%m%d"), n=n))))
    time.sleep(GAP)
    if s:
        _wr(f, dict(sorted(s.items())))
    return max(s) if s else None


def margin_back(n: int = 80) -> None:
    ds = sorted(p.stem for p in (ROOT / "data" / "_margin").glob("20??-??-??.json"))[-n:]
    todo = [d for d in ds if not (BASE / "margin" / f"{d}.json").exists()]
    log(f"融資維持率回補：{len(todo)} 天（約 {len(todo) * 4 * (GAP + 1) / 60:.0f} 分鐘）")
    for k, d in enumerate(reversed(todo), 1):
        r = margin_ratio(d)
        log(f"  {k}/{len(todo)}　{d}　{r and (r['tw'], r['otc'])}")


# ---------------------------------------------------------------- 美股（Yahoo）

class _Yahoo:
    def __init__(self):
        cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        self.crumb = None

    def get(self, u: str) -> str:
        return self.op.open(urllib.request.Request(u, headers=UA), timeout=40).read().decode("utf-8", "replace")

    def chart(self, sym: str, rng: str = "2y") -> dict:
        j = json.loads(self.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(sym)}?range={rng}&interval=1d"))
        r = j["chart"]["result"][0]
        off = r.get("meta", {}).get("gmtoffset", -14400)
        out = {}
        for ts, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0].get("close") or []):
            if c:
                out[datetime.fromtimestamp(ts + off, timezone.utc).strftime("%Y-%m-%d")] = round(c, 2)
        return out

    def quotes(self, syms: list) -> list:
        if not self.crumb:
            try:
                self.get("https://fc.yahoo.com")
            except Exception:                                  # noqa: BLE001  這一頁本來就回 404，只是要它的 cookie
                pass
            self.crumb = self.get("https://query2.finance.yahoo.com/v1/test/getcrumb").strip()
        out = []
        for k in range(0, len(syms), 100):
            q = ",".join(syms[k:k + 100])
            u = ("https://query2.finance.yahoo.com/v7/finance/quote?symbols=" + urllib.request.quote(q, safe=",") +
                 "&fields=regularMarketPrice,twoHundredDayAverage,regularMarketTime,firstTradeDateMilliseconds&crumb=" + urllib.request.quote(self.crumb))
            try:
                out += json.loads(self.get(u))["quoteResponse"]["result"]
            except Exception as e:                             # noqa: BLE001
                log(f"  [注意] Yahoo 報價第 {k // 100 + 1} 批失敗（{type(e).__name__}）")
            time.sleep(0.5)
        return out


BAD = ("warrant", "unit", "right", "preferred", "depositary share", "notes due", "% notes", "debenture",
       "trust preferred", "subordinated", "when issued", "beneficial interest")


def us_universe() -> list:
    """全美普通股（Nasdaq 交易所公布的兩份代號表）。"""
    syms = []
    for u, ix_sym, ix_name, ix_etf, ix_test in (
            ("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", 0, 1, 6, 3),
            ("https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", 0, 1, 4, 6)):
        t = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40).read().decode("utf-8", "replace")
        for ln in t.splitlines()[1:]:
            c = ln.split("|")
            if len(c) <= max(ix_etf, ix_test) or c[ix_etf] != "N" or c[ix_test] != "N":
                continue
            nm = c[ix_name].lower()
            # 2026-10-24 用 Barchart 59 天官方值校準（見 mmth_recalc）：普通股＋受益憑證（信託、部分 REIT）最接近；
            # ADR、特別股、權證、單位、權利、債券不算
            if any(k in nm for k in ("warrant", " unit", " right", "preferred", "note", "debenture", "depositary")):
                continue
            if "-p" in c[ix_sym].replace(".", "-").replace("$", "-P").lower():
                continue
            if not (any(k in nm for k in ("common stock", "ordinary share", "common share", "class a", "class b"))
                    or "beneficial" in nm):
                continue
            syms.append(c[ix_sym].replace(".", "-").replace("$", "-P"))
    return sorted(set(syms))


def ndx_members() -> list:
    t = urllib.request.urlopen(urllib.request.Request("https://api.nasdaq.com/api/quote/list-type/nasdaq100", headers=UA),
                               timeout=40).read().decode("utf-8", "replace")
    return [r["symbol"].replace(".", "-") for r in json.loads(t)["data"]["data"]["rows"]]


MMTH_MIN_PX = 2.0      # 見 mmth_recalc()：59 天官方值校準後的母體條件


def _young(q) -> bool:
    """上市不到 200 個交易日（約 290 個日曆天）。Barchart 把這種股票算「站上」，見 ndth_back()。"""
    ft = q.get("firstTradeDateMilliseconds")
    return bool(ft) and (time.time() * 1000 - ft) < 290 * 86400000


def sox_members() -> list:
    """費半（PHLX Semiconductor, SOX）30 檔成分股。來源：Nasdaq 指數網站成分頁背後的 WeightingData（2026-10-24 確認回 30 檔）。
    抓不到就用上次存的 data/_mkt/sox_members.json。"""
    f = BASE / "sox_members.json"
    try:
        d = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT00:00:00.000")
        body = urllib.request.urlopen(urllib.request.Request(
            "https://indexes.nasdaq.com/Index/WeightingData", method="POST", headers=UA,
            data=f"id=SOX&tradeDate={d}&timeOfDay=EOD".encode()), timeout=40).read().decode("utf-8", "replace")
        syms = sorted({r["Symbol"].replace(".", "-") for r in json.loads(body).get("aaData") or [] if r.get("Symbol")})
        if len(syms) >= 25:
            _wr(f, {"date": d[:10], "syms": syms})
            return syms
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 費半成分股抓不到（{type(e).__name__}），用上次的名單")
    return (_rd(f, {}) or {}).get("syms", [])


def spx_members() -> list:
    """標普 500 成分股（約 503 檔）。來源：維基百科「List of S&P 500 companies」成分股表（2026-10-24 確認抓到 502 檔）。
    抓不到就用上次存的 data/_mkt/spx_members.json。"""
    import re
    f = BASE / "spx_members.json"
    try:
        u = ("https://en.wikipedia.org/w/api.php?action=parse&page=List_of_S%26P_500_companies"
             "&prop=wikitext&format=json&section=1")
        t = json.loads(urllib.request.urlopen(urllib.request.Request(
            u, headers={"User-Agent": "flow-research/1.0"}), timeout=40).read())["parse"]["wikitext"]["*"]
        syms = sorted({x.replace(".", "-") for x in re.findall(
            r"\{\{\s*(?:NyseSymbol|NasdaqSymbol|nyse|nasdaq|NYSE|Nasdaq)\s*\|\s*([A-Z.]+)", t)})
        if len(syms) >= 480:
            _wr(f, {"date": date.today().isoformat(), "syms": syms})
            return syms
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 標普 500 成分股抓不到（{type(e).__name__}），用上次的名單")
    return (_rd(f, {}) or {}).get("syms", [])


def _breadth(qs: list, min_px: float = 0, young_up: bool = True):
    """young_up：上市不滿 200 天算站上（NDTH 對帳確認是 Barchart 的算法）。
    MMTH 先關掉：開了變 49.0、官方 43.87，母體還沒對準，等日線回補完用 17 天官方值重新校準（2026-10-24）。"""
    yg = (lambda q: _young(q)) if young_up else (lambda q: False)
    ok = [q for q in qs if q.get("regularMarketPrice") and (q.get("twoHundredDayAverage") and not (young_up is False and _young(q)) or yg(q))
          and q["regularMarketPrice"] > min_px]
    if not ok:
        return None, None, 0
    up = sum(1 for q in ok if yg(q) or q["regularMarketPrice"] > q["twoHundredDayAverage"])
    ts = max(q.get("regularMarketTime") or 0 for q in ok)
    d = datetime.fromtimestamp(ts - 4 * 3600, timezone.utc).strftime("%Y-%m-%d") if ts else None
    return round(up / len(ok) * 100, 1), d, len(ok)


def us_daily() -> None:
    y = _Yahoo()
    try:
        sox = _rd(BASE / "sox.json", {})
        sox.update(y.chart("^SOX", "2y"))
        _wr(BASE / "sox.json", dict(sorted(sox.items())))
        log(f"  費半：{len(sox)} 天，最新 {max(sox)} {sox[max(sox)]}")
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 費半抓不到（{type(e).__name__}）")
    try:                                                       # 標普 500（2026-10-24 使用者：指數卡跟費半並排）
        spx = _rd(BASE / "spx.json", {})
        spx.update(y.chart("^GSPC", "2y"))
        _wr(BASE / "spx.json", dict(sorted(spx.items())))
        log(f"  標普 500：{len(spx)} 天，最新 {max(spx)} {spx[max(spx)]}")
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 標普 500 抓不到（{type(e).__name__}）")
    # 道瓊、那斯達克（2026-11-04 使用者：大盤觀測美股改兩列四張 道瓊／標普／那斯達克／費半）
    for sym, fn, nm in (("^DJI", "dji", "道瓊"), ("^IXIC", "ixic", "那斯達克")):
        try:
            s = _rd(BASE / f"{fn}.json", {})
            s.update(y.chart(sym, "2y"))
            _wr(BASE / f"{fn}.json", dict(sorted(s.items())))
            log(f"  {nm}：{len(s)} 天，最新 {max(s)} {s[max(s)]}")
        except Exception as e:                                 # noqa: BLE001
            log(f"  [注意] {nm}抓不到（{type(e).__name__}）")
    try:
        ndx = ndx_members()
        v, d, n = _breadth(y.quotes(ndx))
        allus = us_universe()
        v2, d2, n2 = _breadth(y.quotes(allus), MMTH_MIN_PX, young_up=False)
        if d and v is not None:
            f = BASE / "us" / f"{d}.json"
            rec = _rd(f, {})
            rec.update({"ndth": v, "ndth_n": n})
            if v2 is not None:
                rec.update({"mmth": v2, "mmth_n": n2})
            _wr(f, rec)
        sx = sox_members()
        v3, d3, n3 = _breadth(y.quotes(sx)) if sx else (None, None, 0)
        if d3 and v3 is not None:
            f = BASE / "us" / f"{d3}.json"
            rec = _rd(f, {}) or {}
            rec.update({"soxth": v3, "soxth_n": n3})
            _wr(f, rec)
        sp = spx_members()
        v4, d4, n4 = _breadth(y.quotes(sp)) if sp else (None, None, 0)
        if d4 and v4 is not None:
            f = BASE / "us" / f"{d4}.json"
            rec = _rd(f, {}) or {}
            rec.update({"s5th": v4, "s5th_n": n4})
            _wr(f, rec)
        log(f"  NDTH（自算）{v}%（{n} 檔）　MMTH（自算）{v2}%（{n2} 檔）　費半成分 {v3}%（{n3} 檔）　S5TH {v4}%（{n4} 檔）　美股日 {d}")
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] MMTH／NDTH 算不出來（{type(e).__name__}: {e}）")


def ndth_back(force: bool = False) -> None:
    """NDTH 歷史：100 檔各抓 2 年日線，逐日算站上 200 日均線的比例。只寫還沒有的日子（force 全部重寫）。
    **上市不滿 200 天的股票一律算「站上」**——對帳 Barchart 19 天找出來的規則（2026-10-24）：
    跳過它們 → 每天固定少 0.4～1；用上市以來平均比 → 還是少 1～2；而差的檔數剛好等於
    當天低於均線的新上市成分股數（SPCX、HONA），算成站上之後才對齊。"""
    y = _Yahoo()
    ser = {}
    for k, s in enumerate(ndx_members(), 1):
        try:
            ser[s] = y.chart(s, "2y")
        except Exception:                                      # noqa: BLE001
            pass
        time.sleep(0.3)
    days = sorted({d for v in ser.values() for d in v})[-120:]
    n_new = 0
    for d in days:
        up = tot = 0
        for s, c in ser.items():
            ds = sorted(x for x in c if x <= d)
            if not ds or ds[-1] != d:
                continue
            tot += 1
            if len(ds) < 200:
                up += 1
                continue
            up += c[d] > sum(c[x] for x in ds[-200:]) / 200
        if tot < 80:
            continue
        f = BASE / "us" / f"{d}.json"
        rec = _rd(f, {})
        if force or "ndth" not in rec:
            rec.update({"ndth": round(up / tot * 100, 1), "ndth_n": tot})
            _wr(f, rec)
            n_new += 1
    log(f"NDTH 回補：{n_new} 天")


def s5th_back(force: bool = False) -> None:
    """標普 500 成分股站上 200 日線比例（Barchart 代號 $S5TH）的歷史，算法同 NDTH。約 500 檔日線，3～8 分鐘。"""
    _members_back("s5th", spx_members(), force, min_tot=400)


def _members_back(key: str, syms: list, force: bool = False, min_tot: int = 20) -> None:
    y = _Yahoo()
    ser = {}
    for s_ in syms:
        try:
            ser[s_] = y.chart(s_, "2y")
        except Exception:                                      # noqa: BLE001
            pass
        time.sleep(0.3)
    pre = {}
    for s_, c in ser.items():
        ks = sorted(c)
        cum, pos = [0.0], {}
        for i, d in enumerate(ks):
            cum.append(cum[-1] + c[d])
            pos[d] = i
        pre[s_] = (pos, cum, c)
    days = sorted({d for v in ser.values() for d in v})[-120:]
    n_new = 0
    for d in days:
        up = tot = 0
        for s_, (pos, cum, c) in pre.items():
            if d not in pos:
                continue
            i = pos[d]
            tot += 1
            if i + 1 < 200:
                up += 1
                continue
            up += c[d] > (cum[i + 1] - cum[i + 1 - 200]) / 200
        if tot < min_tot:
            continue
        f = BASE / "us" / f"{d}.json"
        rec = _rd(f, {}) or {}
        if force or key not in rec:
            rec.update({key: round(up / tot * 100, 1), key + "_n": tot})
            _wr(f, rec)
            n_new += 1
    log(f"{key} 回補：{n_new} 天（{len(ser)} 檔）")


def soxth_back(force: bool = False) -> None:
    """費半成分股站上 200 日線比例的歷史（2026-10-24 使用者要的「費半版 MMTH」）。
    算法跟 NDTH 一樣（NDTH 對帳 Barchart 19 天一致的那套）：成分股用現在的 30 檔；上市不滿 200 天的算站上。
    注意：成分股是「現在」的名單，回補的舊日子不會反映當時的成分股異動。"""
    y = _Yahoo()
    ser = {}
    for s_ in sox_members():
        try:
            ser[s_] = y.chart(s_, "2y")
        except Exception:                                      # noqa: BLE001
            pass
        time.sleep(0.3)
    days = sorted({d for v in ser.values() for d in v})[-120:]
    n_new = 0
    for d in days:
        up = tot = 0
        for s_, c in ser.items():
            ds = sorted(x for x in c if x <= d)
            if not ds or ds[-1] != d:
                continue
            tot += 1
            if len(ds) < 200:
                up += 1
                continue
            up += c[d] > sum(c[x] for x in ds[-200:]) / 200
        if tot < 20:
            continue
        f = BASE / "us" / f"{d}.json"
        rec = _rd(f, {}) or {}
        if force or "soxth" not in rec:
            rec.update({"soxth": round(up / tot * 100, 1), "soxth_n": tot})
            _wr(f, rec)
            n_new += 1
    log(f"費半成分站上年線回補：{n_new} 天（{len(ser)} 檔）")


def mmth_back(days: int = 120) -> None:
    """MMTH 歷史：全美普通股各抓 2 年日線（約 4,000 多檔、20～40 分鐘），逐日算站上 200 日均線的比例
    （母體條件跟每日快照一樣：當天收盤 > 2 美元）。只補還沒有 mmth 的日子；被限流就停下、下次接著跑不會重抓已存的序列。"""
    y = _Yahoo()
    cache = BASE / "_mmth_series"
    cache.mkdir(parents=True, exist_ok=True)
    syms = us_universe()
    log(f"MMTH 回補：{len(syms)} 檔")
    fail = 0
    for k, s_ in enumerate(syms, 1):
        f = cache / f"{s_}.json"
        if f.exists():
            continue
        try:
            _wr(f, y.chart(s_, "2y"))
            fail = 0
        except Exception as e:                                 # noqa: BLE001
            fail += 1
            if "429" in str(e) or fail >= 20:
                log(f"  第 {k} 檔被限流／連續失敗，先停（{e}）")
                break
        if k % 500 == 0:
            log(f"  {k}/{len(syms)}")
        time.sleep(0.25)
    ser = {f.stem: _rd(f, {}) for f in cache.glob("*.json")}
    all_d = sorted({d for v in ser.values() for d in v})[-days:]
    pre = {}
    for s_, c in ser.items():
        ks = sorted(c)
        acc, p_ = 0.0, {}
        for i, d in enumerate(ks):
            acc += c[d]
            p_[d] = (i, acc)
        pre[s_] = (ks, p_)
    n_new = 0
    for d in all_d:
        up = tot = 0
        for s_, (ks, p_) in pre.items():
            if d not in p_:
                continue
            i, acc = p_[d]
            if ser[s_][d] <= MMTH_MIN_PX:
                continue
            tot += 1
            if i + 1 < 200:                                    # 上市不滿 200 天算站上（同 Barchart，見 ndth_back）
                up += 1
                continue
            base = p_[ks[i - 200]][1] if i >= 200 else 0.0
            up += ser[s_][d] > (acc - base) / 200
        if tot < 1000:
            continue
        f = BASE / "us" / f"{d}.json"
        rec = _rd(f, {})
        if "mmth" not in rec:
            rec.update({"mmth": round(up / tot * 100, 1), "mmth_n": tot, "mmth_src": "back"})
            _wr(f, rec)
            n_new += 1
    log(f"MMTH 回補：寫入 {n_new} 天（序列 {len(ser)} 檔）")


def mmth_recalc(days: int = 120) -> None:
    """用已抓好的日線（_mmth_series 普通股＋_mmth_extra 的 ADR／其他）重算 MMTH 歷史，覆蓋舊值。
    2026-10-24 校準（data/_mkt/official_check.json 的 59 天 Barchart 官方值，8/3～10/23）：
      普通股＋受益憑證、股價 > 2 美元、上市不滿 200 天不算 → 平均差 0.24、最大差 0.64、平均偏差 −0.04（59 天）。
      17 天時最好的「普通股＋ADR＋其他、> 1 美元、新股算站上」放到 59 天變成舊日子差 2 以上，淘汰。
      上百種組合裡沒有一種能壓到 0.2 以下：官方母體沒公開，加上我們只有「現在還在上市」的股票
      （已下市的抓不到，越舊的日子越偏），以及 Yahoo 與 Barchart 的價格／均線來源不同。"""
    cat = _rd(BASE / "_mmth_extra" / "_cat.json", {}) or {}
    ser = {}
    for f in (BASE / "_mmth_series").glob("*.json"):
        ser[f.stem] = _rd(f, {}) or {}
    for f in (BASE / "_mmth_extra").glob("*.json"):
        if not f.stem.startswith("_") and cat.get(f.stem) == "benef":
            ser[f.stem] = _rd(f, {}) or {}
    pre = {}
    for s_, c in ser.items():
        ks = sorted(c)
        cum, pos = [0.0], {}
        for i, d in enumerate(ks):
            cum.append(cum[-1] + c[d])
            pos[d] = i
        pre[s_] = (pos, cum, c)
    all_d = sorted({d for v in ser.values() for d in v})[-days:]
    for d in all_d:
        up = tot = 0
        for s_, (pos, cum, c) in pre.items():
            if d not in pos or c[d] <= MMTH_MIN_PX:
                continue
            i = pos[d]
            if i + 1 < 200:                                    # 新股不算（校準結果）
                continue
            tot += 1
            up += c[d] > (cum[i + 1] - cum[i + 1 - 200]) / 200
        if tot < 1000:
            continue
        f = BASE / "us" / f"{d}.json"
        rec = _rd(f, {}) or {}
        rec.update({"mmth": round(up / tot * 100, 1), "mmth_n": tot, "mmth_src": "recalc"})
        _wr(f, rec)
    log(f"MMTH 重算：{len(all_d)} 天")


# ---------------------------------------------------------------- 台股寬度

def tw_breadth(dates: list) -> dict:
    """{日期: [站上季線%, 站上年線%（台股 MMTH）, 母體數, 上市 MMTH%, 上櫃 MMTH%]}。年線不足 200 天的股票不算進母體。
    每檔用自己的收盤序列（停牌日不算）＋前綴和，算一次就好。
    2026-11-02 使用者：大盤觀測改成「加權指數的 MMTH」「櫃買指數的 MMTH」→ 用 ohlc 記的 market.json 分上市／上櫃各算一次
    （沒有市場別的股票只算進合計）。"""
    fs = sorted(OHLC.glob("20??-??-??.json"))
    want = set(dates)
    mk = _rd(OHLC / "market.json", {}) or {}
    ser: dict = {}
    for f in fs:
        for sid, v in (_rd(f, {}) or {}).items():
            if sid[0] == "0":                                  # 0 開頭＝ETF
                continue
            ser.setdefault(sid, []).append((f.stem, v[3]))
    cnt = {d: [0, 0, 0, 0, 0, 0, 0, 0] for d in want}        # 站上60, 母體60, 站上200, 母體200, 上市站上200, 上市母體, 上櫃站上200, 上櫃母體
    for sid, rows in ser.items():
        pre = [0.0]
        for _, c in rows:
            pre.append(pre[-1] + c)
        j = 4 if mk.get(sid) == "tse" else 6 if mk.get(sid) == "otc" else None
        for k, (d, c) in enumerate(rows):
            if d not in want:
                continue
            x = cnt[d]
            if k + 1 >= 60:
                x[1] += 1
                x[0] += c > (pre[k + 1] - pre[k + 1 - 60]) / 60
            if k + 1 >= 200:
                up = c > (pre[k + 1] - pre[k + 1 - 200]) / 200
                x[3] += 1
                x[2] += up
                if j is not None:
                    x[j + 1] += 1
                    x[j] += up
    pc = lambda a, b, n: round(a / b * 100, 1) if b > n else None
    return {d: [pc(x[0], x[1], 500), pc(x[2], x[3], 500), x[1], pc(x[4], x[5], 200), pc(x[6], x[7], 200)]
            for d, x in cnt.items() if x[1]}


# ---------------------------------------------------------------- 藏鋒選股站的檔數

def screener_counts() -> dict:
    """{市場: {日期: [共, 新進, 舊, 強勢, 新高, 三線開花, 量大強漲, 同時上榜, 回鍋]}}——跟選股站日期頁的「今日上榜／新進／回鍋／舊」一樣。
    2026-11-04 改（使用者：大盤健康度跟今日訊號、選股站對不上）：選股站改版成 新進／回鍋／舊，這裡照新規則算，
    跟 template pickState() 同一套：只看強勢、新高、三線開花（量大強漲不比，也不算進新進＋回鍋＋舊），各市場用自己的交易日——
      - 舊＝前一個交易日也在榜
      - 新進＝前一天不在榜，前 20 個交易日都沒上過；回鍋＝前一天不在榜，但前 20 個交易日內上過（中間隔 1～19 天）
    11/03 台股對帳：共 139、新進 3、回鍋 6、舊 125，跟選股站一致。
    畫面（使用者選 B）：新馬＝新進、舊馬＝舊，回鍋寫在卡片下面小字。舊算法（台美股日期合在一起數、回鍋算在舊）已停用。"""
    g = ROOT / "data" / "_glacier"
    idx = (_rd(g / "index.json", {}) or {}).get("stocks", {})
    byd: dict = {}
    for f in sorted(g.glob("20??-??.json")):
        for e in _rd(f, []) or []:
            byd.setdefault(e["d"], []).append(e)
    out = {"tw": {}, "us": {}}
    for mk in ("tw", "us"):
        st_by, core = {}, {}
        for d in sorted(byd):
            st = {}
            for e in byd[d]:
                if (idx.get(e["id"]) or {}).get("m") != mk:
                    continue
                x = st.setdefault(e["id"], [0, 0, 0, 0])            # 強勢, 新高, 三線, 量大
                if e.get("t") == "sx":
                    x[2] = 1
                elif e.get("t") == "vol":
                    x[3] = 1
                elif e.get("t") != "absent":
                    x[0] |= bool(e.get("s"))
                    x[1] |= bool(e.get("h"))
            st = {k: v for k, v in st.items() if any(v)}
            if st:
                st_by[d] = st
                core[d] = {k for k, v in st.items() if v[0] or v[1] or v[2]}
        ds = sorted(st_by)
        for i in range(max(20, len(ds) - 150), len(ds)):             # 畫面只用最近幾個月；回看不到 20 天的不算
            d, st = ds[i], st_by[ds[i]]
            yest = core[ds[i - 1]]
            seen = set().union(*(core[x] for x in ds[i - 20:i - 1]))
            el = core[d]
            new = sum(1 for k in el if k not in yest and k not in seen)
            back = sum(1 for k in el if k not in yest and k in seen)
            out[mk][d] = [len(st), new, len(el) - new - back, sum(v[0] for v in st.values()), sum(v[1] for v in st.values()),
                          sum(v[2] for v in st.values()), sum(v[3] for v in st.values()),
                          sum(1 for v in st.values() if (v[0] or v[1]) and v[2]), back]
    return out


# ---------------------------------------------------------------- 給畫面

def _ma(series: dict, d: str, n: int = 60):
    ks = [k for k in sorted(series) if k <= d]
    if len(ks) < n:
        return None
    return round(sum(series[k] for k in ks[-n:]) / n, 2)


def _prev(series: dict, d: str):
    ks = [k for k in sorted(series) if k < d]
    return series[ks[-1]] if ks else None


def _pw(keys: list, d: str):
    """上一根週 K：d 所在那一週之前，最後一個有資料的日子（keys 已排序）。"""
    wk = date.fromisoformat(d).isocalendar()[:2]
    for k in reversed(keys):
        if k < d and date.fromisoformat(k).isocalendar()[:2] < wk:
            return k
    return None


def bundle(dates: list) -> dict:
    """{日期: {...}}，selfbuilt 用。美股取「台股這天之前最後一個美股交易日」（美股收盤在台灣隔天清晨）；
    最新一天例外：直接用手上最新的美股資料（看首頁的當下，美股可能已經又收了一天）。"""
    tx, ot, sx = _rd(BASE / "taiex.json", {}), _rd(BASE / "otc.json", {}), _rd(BASE / "sox.json", {})
    spx = _rd(BASE / "spx.json", {}) or {}
    dji, ixic = _rd(BASE / "dji.json", {}) or {}, _rd(BASE / "ixic.json", {}) or {}
    us = {p.stem: _rd(p, {}) for p in sorted((BASE / "us").glob("*.json"))} if (BASE / "us").exists() else {}
    all_tw = sorted(p.stem for p in OHLC.glob("20??-??-??.json"))
    br = tw_breadth(sorted(set(all_tw) | set(dates)))
    try:
        sc = screener_counts()
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 選股站檔數算不出來（{e}）")
        sc = {"tw": {}, "us": {}}
    us_sc = sorted(sc["us"])
    br_keys = sorted(br)
    mr_keys = sorted(p.stem for p in (BASE / "margin").glob("*.json")) if (BASE / "margin").exists() else []
    kp = _rd(BASE / "keep.json", {}) or {}
    kp_keys = sorted(kp)
    out = {}
    for d in dates:
        r = {}
        if d in tx:
            r["tx"] = [tx[d], _ma(tx, d)]
        if d in ot:
            p = _prev(ot, d)
            r["otc"] = [ot[d], round((ot[d] / p - 1) * 100, 2) if p else None, _ma(ot, d)]
        last = d == dates[-1]
        sd = [k for k in sorted(sx) if last or k < d]
        if sd:
            k = sd[-1]
            p = _prev(sx, k)
            r["sox"] = [k, sx[k], round((sx[k] / p - 1) * 100, 2) if p else None, _ma(sx, k)]
        sd = [k for k in sorted(spx) if last or k < d]
        if sd:
            k = sd[-1]
            p = _prev(spx, k)
            r["spx"] = [k, spx[k], round((spx[k] / p - 1) * 100, 2) if p else None, _ma(spx, k)]
        for key, ser in (("dji", dji), ("ixic", ixic)):
            sd = [k for k in sorted(ser) if last or k < d]
            if sd:
                k = sd[-1]
                p = _prev(ser, k)
                r[key] = [k, ser[k], round((ser[k] / p - 1) * 100, 2) if p else None, _ma(ser, k)]
        m = _rd(BASE / "margin" / f"{d}.json")
        if m:
            r["mr"] = [m["tw"], m["otc"]]
            pk = _pw(mr_keys, d)
            if pk:
                pm = _rd(BASE / "margin" / f"{pk}.json")
                r["mrw"] = [pk, pm["tw"], pm["otc"]]          # 上一根週 K 那天的 [上市, 上櫃]
        # 官方全市場擔保維持率：[資料日, 維持率, 130%以下戶數, 追繳戶數, 追繳億, 處分戶數, 處分億]；
        # 官方比融資晚出來時，最新一天先放手上最新的那天（畫面標資料日）
        kk = [k for k in kp_keys if k <= d] if last else ([d] if d in kp else [])
        if kk:
            r["kr"] = [kk[-1]] + kp[kk[-1]]
        ud = [k for k in us if last or k < d]
        for key in ("mmth", "ndth", "soxth", "s5th"):
            kk = [k for k in ud if key in us[k]]
            if kk:
                pk = _pw(sorted(k for k in us if key in us[k]), kk[-1])
                # [美股日, 值, 上週日, 上週值, 母體檔數, 上週母體檔數]（費半只有 30 檔，畫面改顯示「幾檔／30」）
                r[key] = [kk[-1], us[kk[-1]][key], pk, us[pk][key] if pk else None,
                          us[kk[-1]].get(key + "_n"), us[pk].get(key + "_n") if pk else None]
        if d in sc["tw"]:
            r["scr"] = sc["tw"][d]
        uk = [k for k in us_sc if last or k < d]
        if uk:
            r["scru"] = [uk[-1]] + sc["us"][uk[-1]]
        if d in br:
            r["b60"], r["b200"] = br[d][0], br[d][1]
            r["b200t"], r["b200o"] = br[d][3], br[d][4]       # 上市（加權）／上櫃（櫃買）MMTH（2026-11-02）
            pk = _pw(br_keys, d)
            if pk:
                r["bw"] = [pk, br[pk][0], br[pk][1], br[pk][3], br[pk][4]]   # 上一根週 K 那天的 [站上季線, 台股 MMTH, 上市, 上櫃]
        out[d] = r
    return out


def daily() -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    try:
        taiex(); otc_index()
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 指數抓不到（{type(e).__name__}）")
    ds = sorted(p.stem for p in (ROOT / "data" / "_margin").glob("20??-??-??.json"))
    if ds:
        try:
            r = margin_ratio(ds[-1])
            log(f"  融資維持率 {ds[-1]}：{r and (r['tw'], r['otc'])}")
        except Exception as e:                                 # noqa: BLE001
            log(f"  [注意] 融資維持率算不出來（{type(e).__name__}）")
    try:
        log(f"  官方全市場擔保維持率：最新 {official_keep()}")
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 官方維持率抓不到（{type(e).__name__}）")
    us_daily()


def main(argv=None) -> int:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    if "--margin-back" in argv:
        k = argv.index("--margin-back")
        margin_back(int(argv[k + 1]) if len(argv) > k + 1 else 80)
    elif "--ndth-back" in argv:
        ndth_back("--force" in argv)
    elif "--mmth-back" in argv:
        mmth_back()
    elif "--s5th-back" in argv:
        s5th_back("--force" in argv)
    elif "--soxth-back" in argv:
        soxth_back("--force" in argv)
    elif "--mmth-recalc" in argv:
        mmth_recalc()
    elif "--keep" in argv:
        log(f"官方全市場擔保維持率：最新 {official_keep(120)}")
    elif "--daily" in argv:
        daily()
    return 0


if __name__ == "__main__":
    sys.exit(main())
