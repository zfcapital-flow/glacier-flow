"""美股財報（2026-12-07 使用者：美股個股頁的「基本資訊」照台股格式，資料用 SEC 公開財報）。

來源：SEC EDGAR XBRL companyfacts（https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json），官方、免費。
SEC 規定程式要在 User-Agent 帶聯絡信箱，信箱放在 GitHub Variables 的 SEC_UA_EMAIL（程式裡不寫）；沒設就整段跳過。
範圍：data/_usx/members.json 的四大指數成分股（usidx.py）。用 IFRS 報表的外國公司（20-F）沒有 us-gaap 數字，先不顯示。

每次跑：沒抓過的、或距上次抓超過 REFRESH_DAYS 天的才重抓（每次最多 MAX_FETCH 家），SEC 限制每秒 10 次，這裡每秒最多 5 次。
寫出 data/_usfin/facts.json：
  {"upd": 日期, "got": {代號: 上次抓的日期}, "s": {代號: {"q": {"2025Q3": [欄...]}, "y": {"2025": [欄...]}, "i": {"2025Q3": [欄...]}}}}
  季／年的欄位見 FLOW；季底餘額（"i"）見 INST。金額單位美元。
季別：一季的中點落在哪個日曆季（例：蘋果 9/27 結束的那一季算 Q3、沃爾瑪 1/31 結束的那一季算前一年 Q4）；
年別：會計年度的中點落在哪一年。

bundle() 把 facts.json 換成跟台股 BUNDLE.fin 一樣的格式（{q, s, a, ya}，金額單位億美元），個股頁共用同一套圖。

  python src/usfin.py
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "data" / "_usfin"
OUT = DIR / "facts.json"
MEMBERS = ROOT / "data" / "_usx" / "members.json"
TICKERS = "https://www.sec.gov/files/company_tickers.json"
FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json"
REFRESH_DAYS = 3
MAX_FETCH = 260
KEEP_Q = 20
KEEP_Y = 8
FIN_Q = 12

# 期間數字（季、年）：每一欄依序找第一個有值的科目
FLOW = [
    ("rev", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
             "SalesRevenueNet", "SalesRevenueGoodsNet", "RevenuesNetOfInterestExpense"]),
    ("cost", ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"]),
    ("gp", ["GrossProfit"]),
    ("opx", ["OperatingExpenses"]),
    ("oi", ["OperatingIncomeLoss"]),
    ("nia", ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"]),
    ("ni", ["ProfitLoss", "NetIncomeLoss"]),
    ("eps", ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"]),
    ("ocf", ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]),
    ("icf", ["NetCashProvidedByUsedInInvestingActivities", "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations"]),
    ("fnc", ["NetCashProvidedByUsedInFinancingActivities", "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations"]),
    ("capex", ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"]),
]
# 季底餘額
INST = [
    ("ta", ["Assets"]),
    ("ca", ["AssetsCurrent"]),
    ("tl", ["Liabilities"]),
    ("cl", ["LiabilitiesCurrent"]),
    ("le", ["LiabilitiesAndStockholdersEquity"]),
    ("eq", ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity"]),
    ("eqp", ["StockholdersEquity"]),
    ("clb", ["ContractWithCustomerLiability"]),
    ("clbc", ["ContractWithCustomerLiabilityCurrent"]),
    ("clbn", ["ContractWithCustomerLiabilityNoncurrent"]),
]
FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A", "10-KT"}


def log(m):
    print(m, flush=True)


def _ua() -> dict | None:
    em = (os.environ.get("SEC_UA_EMAIL") or "").strip()
    if not em or "@" not in em:
        return None
    return {"User-Agent": f"GlacierFlow-data {em}", "Accept-Encoding": "gzip"}


def _get(url, ua) -> bytes:
    req = urllib.request.Request(url, headers=ua)
    with urllib.request.urlopen(req, timeout=60) as r:
        b = r.read()
        return gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b


def _d(s: str) -> date:
    return date(int(s[:4]), int(s[5:7]), int(s[8:10]))


def _qlab(end: date, days: int = 91) -> str:
    m = end - timedelta(days=days // 2)
    return f"{m.year}Q{(m.month - 1) // 3 + 1}"


def _ylab(end: date) -> str:
    return str((end - timedelta(days=182)).year)


def _facts(units: dict, key: str) -> list:
    """同一個期間（起訖日）只留最晚申報的那一筆（有重編就用重編後的數字）"""
    best = {}
    for f in units.get(key) or []:
        if f.get("form") not in FORMS or f.get("val") is None:
            continue
        k = (f.get("start"), f["end"])
        if k not in best or (f.get("filed") or "") > (best[k].get("filed") or ""):
            best[k] = f
    return list(best.values())


def _periods(fs: list) -> tuple[dict, dict]:
    """期間數字 → ({季別: 單季值}, {年別: 全年值})。單季沒有直接報的，用年初累計相減（例：Q4＝全年 − 前三季累計）"""
    dur = {}
    for f in fs:
        if not f.get("start"):
            continue
        s, e = _d(f["start"]), _d(f["end"])
        dur[(s, e)] = f["val"]
    q, y = {}, {}
    by_start = {}
    for (s, e), v in dur.items():
        by_start.setdefault(s, []).append((e, v))
    for (s, e), v in dur.items():
        n = (e - s).days
        if 80 <= n <= 100:
            q.setdefault(_qlab(e), v)
        elif 350 <= n <= 380:
            y.setdefault(_ylab(e), (v, _qlab(e)))
    for (s, e), v in dur.items():
        n = (e - s).days
        if n <= 100 or n > 380:
            continue
        lab = _qlab(e)
        if lab in q:
            continue
        for e2, v2 in by_start.get(s, []):
            if 80 <= (e - e2).days <= 100:
                q[lab] = v - v2
                break
    return q, y


def _prevy(lab):
    return None if not lab else f"{int(lab[:4]) - 1}{lab[4:]}"


def _inst(fs: list) -> dict:
    out = {}
    for f in sorted(fs, key=lambda f: f["end"]):
        if f.get("start"):
            continue
        out[_qlab(_d(f["end"]))] = f["val"]
    return out


def parse(j: dict) -> dict | None:
    g = (j.get("facts") or {}).get("us-gaap") or {}
    if not g:
        return None
    Q, Y, I, YE = {}, {}, {}, {}
    for ci, (nm, keys) in enumerate(FLOW):
        unit = "USD/shares" if nm == "eps" else "USD"
        for k in keys:
            if k not in g:
                continue
            q, y = _periods(_facts(g[k].get("units") or {}, unit))
            for lab, v in q.items():
                Q.setdefault(lab, [None] * len(FLOW))
                if Q[lab][ci] is None:
                    Q[lab][ci] = v
            for lab, (v, eq) in y.items():
                YE.setdefault(lab, eq)
                Y.setdefault(lab, [None] * len(FLOW))
                if Y[lab][ci] is None:
                    Y[lab][ci] = v
    for ci, (nm, keys) in enumerate(INST):
        for k in keys:
            if k not in g:
                continue
            for lab, v in _inst(_facts(g[k].get("units") or {}, "USD")).items():
                I.setdefault(lab, [None] * len(INST))
                if I[lab][ci] is None:
                    I[lab][ci] = v
    if not Q and not Y:
        return None
    kq = sorted(Q)[-KEEP_Q:]
    ky = sorted(Y)[-KEEP_Y:]
    ki = sorted(I)[-(KEEP_Q + 1):]
    ki = sorted(set(ki) | {YE[k] for k in ky if YE.get(k) in I} | {I_ for k in ky for I_ in [_prevy(YE.get(k))] if I_ in I})
    return {"q": {k: Q[k] for k in kq}, "y": {k: Y[k] for k in ky}, "i": {k: I[k] for k in ki}, "ye": {k: YE[k] for k in ky if k in YE}}


def main(argv: list | None = None) -> int:
    ua = _ua()
    if not ua:
        log("  沒有設定 SEC_UA_EMAIL（SEC 要求的聯絡信箱），美股財報跳過")
        return 0
    try:
        mb = json.loads(MEMBERS.read_text(encoding="utf-8"))
    except Exception:                                         # noqa: BLE001
        log("  [注意] 沒有美股成分股名單，美股財報跳過")
        return 0
    syms = sorted(set(mb.get("dji") or []) | set(mb.get("spx") or []) | set(mb.get("ndx") or []) | set(mb.get("sox") or []))
    old = {}
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:                                         # noqa: BLE001
        pass
    got, S = dict(old.get("got") or {}), dict(old.get("s") or {})
    try:
        tk = json.loads(_get(TICKERS, ua))
    except Exception as e:                                    # noqa: BLE001
        log(f"  [注意] SEC 代號對照表抓不到（{type(e).__name__}），沿用上次的財報")
        return 0
    cik = {}
    for r in tk.values():
        cik[str(r.get("ticker") or "").upper().replace("-", ".")] = int(r["cik_str"])
    today = date.today()
    lim = (today - timedelta(days=REFRESH_DAYS)).isoformat()
    todo = [s for s in syms if s in cik and (s not in got or got[s] <= lim)]
    todo.sort(key=lambda s: got.get(s, ""))
    todo = todo[:MAX_FETCH]
    ok = bad = 0
    for s in todo:
        t0 = time.time()
        try:
            r = parse(json.loads(_get(FACTS.format(cik[s]), ua)))
            if r:
                S[s] = r
                ok += 1
            got[s] = today.isoformat()
        except Exception:                                     # noqa: BLE001
            bad += 1
        time.sleep(max(0, 0.2 - (time.time() - t0)))
    S = {k: v for k, v in S.items() if k in set(syms)}
    DIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"upd": today.isoformat(), "got": got, "s": S}, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    nocik = [s for s in syms if s not in cik]
    log(f"  美股財報：這次抓 {len(todo)} 家（成功 {ok}、失敗 {bad}），共有 {len(S)} 家有財報" +
        (f"；SEC 查不到代號 {len(nocik)} 家" if nocik else ""))
    return 0


# ── 換成個股頁的格式（跟 selfbuilt._fin 一樣的欄位）──
FI = {nm: k for k, (nm, _) in enumerate(FLOW)}
II = {nm: k for k, (nm, _) in enumerate(INST)}


def _pct(a, b):
    return None if a is None or not b or b <= 0 else (round(a / b * 100, 1) or 0.0)


def _oku(v):
    return None if v is None else round(v / 1e8, 2)


def _prevq(lab: str) -> str:
    y, n = int(lab[:4]), int(lab[5])
    return f"{y}Q{n - 1}" if n > 1 else f"{y - 1}Q4"


def _row(f: list, ib: list | None, ie: list | None, k: float, eps_v, rv0):
    """一期的欄位：[EPS, 營收, 營收年增, 毛利率, 營業費用率, 營益率, 淨利率, 補的(0)] 與 18 欄 more（同 selfbuilt.more）"""
    g = lambda nm: f[FI[nm]]
    bi = lambda r, nm: None if not r else r[II[nm]]
    rev = g("rev")
    gp = g("gp")
    if gp is None and rev is not None and g("cost") is not None:
        gp = rev - g("cost")
    oi = g("oi")
    opx = gp - oi if gp is not None and oi is not None else g("opx")
    ok = rev is not None and rev > 0
    ratio = lambda v: None if not ok or v is None else (round(v / rev * 100, 1) or 0.0)
    head = [None if eps_v is None else round(eps_v, 2), _oku(rev) if rev is not None else None,
            None if rev is None or not rv0 or rv0 <= 0 else (round((rev / rv0 - 1) * 100, 1) or 0.0),
            ratio(gp), ratio(opx), ratio(oi), ratio(g("nia")), 0]
    avg = lambda nm: (bi(ib, nm) + bi(ie, nm)) / 2 if bi(ib, nm) is not None and bi(ie, nm) is not None else bi(ie, nm)
    ta, eqp = avg("ta"), avg("eqp")
    nia, ni = g("nia"), g("ni")
    ocf, icf, fnc, cap = g("ocf"), g("icf"), g("fnc"), g("capex")
    tA, cA, cL, tL = bi(ie, "ta"), bi(ie, "ca"), bi(ie, "cl"), bi(ie, "tl")
    eq = bi(ie, "eq")
    if tL is None and bi(ie, "le") is not None and eq is not None:
        tL = bi(ie, "le") - eq
    clb = bi(ie, "clb")
    if clb is None and (bi(ie, "clbc") is not None or bi(ie, "clbn") is not None):
        clb = (bi(ie, "clbc") or 0) + (bi(ie, "clbn") or 0)
    more = [_pct(None if nia is None else nia * k, eqp), _pct(None if ni is None else ni * k, ta),
            _oku(ocf), _pct(ocf, ni) if ni and ni > 0 else None,
            _pct(tL, tA),
            _oku(cA), _oku(None if tA is None or cA is None else tA - cA), _oku(cL), _oku(None if tL is None or cL is None else tL - cL), _oku(eq),
            _pct(cap, ocf), _oku(clb),
            _oku(icf), _oku(fnc), _oku(None if ocf is None or cap is None else ocf - cap),
            _oku(None if None in (ocf, icf, fnc) else ocf + icf + fnc), _oku(cap), _pct(clb, rev)]
    return head + more


def bundle() -> dict:
    try:
        F = json.loads(OUT.read_text(encoding="utf-8")).get("s") or {}
    except Exception:                                         # noqa: BLE001
        return {}
    if not F:
        return {}
    cnt = {}
    for r in F.values():
        for lab, f in r["q"].items():
            if f[FI["rev"]] is not None or f[FI["eps"]] is not None:
                cnt[lab] = cnt.get(lab, 0) + 1
    labs = sorted(l for l, n in cnt.items() if n >= max(20, len(F) // 10))
    if not labs:
        return {}
    show = labs[-FIN_Q:]
    ya = sorted({y for r in F.values() for y in r["y"]})[-6:]
    s, a = {}, {}
    for sym, r in F.items():
        Q, Y, I = r["q"], r["y"], r["i"]
        rows = []
        for lab in show:
            f = Q.get(lab) or [None] * len(FLOW)
            ly = f"{int(lab[:4]) - 1}Q{lab[5]}"
            rv0 = (Q.get(ly) or [None] * len(FLOW))[FI["rev"]]
            rows.append(_row(f, I.get(_prevq(lab)), I.get(lab), 4, f[FI["eps"]], rv0))
        cols = [[x[j] for x in rows] for j in range(8)]
        tt = []
        for lab in show:
            ls, ll = [], lab
            for _ in range(4):
                ls.append((Q.get(ll) or [None] * len(FLOW))[FI["eps"]])
                ll = _prevq(ll)
            tt.append(None if None in ls else round(sum(ls), 2))
        cols.append(tt)
        for j in range(18):
            cols.append([x[8 + j] for x in rows])
        if any(v is not None for v in cols[0]) or any(v is not None for v in cols[1]):
            s[sym] = cols
        ar = []
        for yy in ya:
            f = Y.get(yy)
            if not f:
                ar.append(None)
                continue
            ye = (r.get("ye") or {}).get(yy)
            ie, ib = I.get(ye), I.get(_prevy(ye))
            rv0 = (Y.get(str(int(yy) - 1)) or [None] * len(FLOW))[FI["rev"]]
            x = _row(f, ib, ie, 1, f[FI["eps"]], rv0)
            x[7] = 4
            ar.append(x)
        if any(ar):
            a[sym] = ar
    return {"q": show, "s": s, "a": a, "ya": ya}


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
