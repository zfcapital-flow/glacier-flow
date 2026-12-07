# -*- coding: utf-8 -*-
"""配股配息（2026-12-07 使用者：個股頁加「配股配息」段；示意圖 _示意/配股配息_個股頁示意.html 已確認）

資料另存 data/_div：
  ev.json   歷次除權息 {"代號|YYYY-MM-DD": {m, id, n, d, cash, stk, pre}}（2021 起）
  up.json   預告（還沒除權息的）{代號: [日期, 現金|null(待公告), 股票股利元]}
每天 daily.py 跑 main([])（最近 40 天＋預告）；第一次用 --backfill 補 2021 起（證交所配股明細要一筆一筆查，約 800 筆、40 分鐘）。
selfbuilt 把 bundle() 放進 BUNDLE.div，前端 panel.js divHTML（資金心理頁、處置注意下面）。

來源（全部是交易所公開資料）：
  上市 歷次  TWT49U  https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=YYYYMMDD&endDate=YYYYMMDD&response=json
             [0]資料日期(115年09月01日) [1]代號 [2]名稱 [3]除權息前收盤價 [4]參考價 [5]權值+息值 [6]權/息(息／權／權息)
             「息」：現金股利＝[5]；「權」「權息」要再查明細（[5] 是權值＋息值合計，拆不開）
  上市 明細  TWT49UDetail?STK_NO=代號&T1=YYYYMMDD&response=json
             [2]"0.5 元／股"＝現金股利  [4]"8.9 股"＝每千股無償配股 → 股票股利（元）＝股數/1000×面額10＝股數/100
             「權」也可能是純現金增資（例：2345 智邦 2026-12-04 現金 0、無償 0）→ 不算股利，不收
  上櫃 歷次  exDailyQ https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ（POST startDate=YYYY/MM/DD）
             [0]除權息日期(115/09/01) [1]代號 [2]名稱 [3]除權息前收盤價 [8]除息/除權/除權息 [13]現金股利 [14]每仟股無償配股
  上市 預告  TWT48U  https://www.twse.com.tw/rwd/zh/exRight/TWT48U?response=json
             [0]除權除息日期(115年12月10日) [1]代號 [4]無償配股率(每股，×10＝元) [7]現金股利（ETF 可能是「待公告實際收益分配金額」）
  上櫃 預告  https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost（ExRrightsExDividendDate 1151126、CashDividend、StockDividendRatio 每股）
             會混著已經過去的日子 → 只收今天以後
填息：除息日起（含當天）第一個收盤 ≥ 除息前收盤的交易日，是第幾個交易日（當天填息＝1）；
      到最新一天都還沒回去 → 負數＝已經過了幾個交易日；收盤資料 data/_ohlc 只有 2024-10-24 起，更早的事件填息是 null（前端「—」）。
價格沒有還原權息（同 K 線）。只留 4 碼個股和 00 開頭的 ETF。
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "data" / "_div"
EV = BASE / "ev.json"
UP = BASE / "up.json"
OHLC = ROOT / "data" / "_ohlc"
SINCE = "2021-01-01"
KEEP_N = 8                 # 每檔帶最近幾次（表格）
KEEP_DAYS = 400            # 另外近 400 天內的全部帶（月配 ETF 算近 12 個月要 12 次）
YEARS = 6                  # 每年合計帶幾年

TW_EX = "https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate={a}&endDate={b}&response=json"
TW_DT = "https://www.twse.com.tw/rwd/zh/exRight/TWT49UDetail?STK_NO={id}&T1={d}&response=json"
TW_UP = "https://www.twse.com.tw/rwd/zh/exRight/TWT48U?response=json"
TP_EX = "https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ"
TP_UP = "https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost"

CODE_OK = re.compile(r"^(\d{4}|00\d{2,3}[A-Z]?)$")


def log(m):
    print(m, flush=True)


def _d(s) -> str | None:
    """115年09月01日／115/09/01／1151126 → 2026-09-01"""
    s = str(s or "").strip()
    m = re.match(r"^(\d{2,3})\D(\d{1,2})\D(\d{1,2})\D?$", s) or re.match(r"^(\d{3})(\d{2})(\d{2})$", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


def _f(s) -> float | None:
    """數字；抓不到（"待公告…"、空白）→ None"""
    m = re.search(r"-?\d+(?:\.\d+)?", str(s or "").replace(",", ""))
    return float(m.group(0)) if m else None


def _load(p: Path, dft):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dft


def _save(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def _months(a: date, b: date):
    x = a
    while x <= b:
        y = min(b, (x.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
        yield x, y
        x = y + timedelta(days=1)


def _put(E: dict, m: int, sid: str, n: str, d: str, cash: float, stk: float, pre: float) -> int:
    k = f"{sid}|{d}"
    if cash <= 0 and stk <= 0:                   # 純現金增資：不是股利；記下來免得每天重查明細
        E[k] = {"id": sid, "d": d, "pre": pre, "skip": 1}
        return 0
    new = k not in E
    E[k] = {"m": m, "id": sid, "n": n, "d": d, "cash": round(cash, 6), "stk": round(stk, 6), "pre": pre}
    return int(new)


def _tw_detail(sid: str, d: str):
    j = twse.get(TW_DT.format(id=sid, d=d.replace("-", "")))
    time.sleep(twse.GAP)
    r = ((j or {}).get("data") or [None])[0]
    if not r or len(r) < 5:
        return None
    return _f(r[2]) or 0.0, (_f(r[4]) or 0.0) / 100


def _tw(a: date, b: date, E: dict) -> int:
    j = twse.get(TW_EX.format(a=a.strftime("%Y%m%d"), b=b.strftime("%Y%m%d")))
    time.sleep(twse.GAP)
    n = 0
    for r in (j or {}).get("data") or []:
        if len(r) < 7:
            continue
        sid, d, kind = str(r[1]).strip(), _d(r[0]), str(r[6]).strip()
        if not d or not CODE_OK.match(sid):
            continue
        pre, val = _f(r[3]) or 0.0, _f(r[5]) or 0.0
        if kind == "息":
            n += _put(E, 0, sid, str(r[2]).strip(), d, val, 0.0, pre)
            continue
        old = E.get(f"{sid}|{d}")
        if old and old.get("pre") == pre:        # 明細查過了（每天重抓最近 40 天，不要重查）
            continue
        x = _tw_detail(sid, d)
        if x is None:
            log(f"    配股明細查不到：{sid} {d}")
            continue
        n += _put(E, 0, sid, str(r[2]).strip(), d, x[0], x[1], pre)
    return n


def _tp(a: date, b: date, E: dict) -> int:
    j = twse.get(TP_EX, {"startDate": a.strftime("%Y/%m/%d"), "endDate": b.strftime("%Y/%m/%d"), "response": "json"})
    time.sleep(1)
    n = 0
    for t in (j or {}).get("tables") or []:
        for r in t.get("data") or []:
            if len(r) < 15:
                continue
            sid, d = str(r[1]).strip(), _d(r[0])
            if not d or not CODE_OK.match(sid):
                continue
            n += _put(E, 1, sid, str(r[2]).strip(), d, _f(r[13]) or 0.0, (_f(r[14]) or 0.0) / 100, _f(r[3]) or 0.0)
    return n


def _upcoming() -> dict:
    t = date.today().isoformat()
    U = {}
    j = twse.get(TW_UP)
    for r in (j or {}).get("data") or []:
        if len(r) < 8:
            continue
        sid, d = str(r[1]).strip(), _d(r[0])
        if d and d >= t and CODE_OK.match(sid):
            cash, stk = _f(re.sub(r"<[^>]+>", "", str(r[7]))), (_f(r[4]) or 0.0) * 10
            if cash == 0 and stk <= 0:
                continue
            if sid not in U or d < U[sid][0]:
                U[sid] = [d, cash, round(stk, 4)]
    for x in twse.get(TP_UP) or []:
        sid, d = str(x.get("SecuritiesCompanyCode", "")).strip(), _d(x.get("ExRrightsExDividendDate"))
        if not d or d < t or not CODE_OK.match(sid):
            continue
        cash, stk = _f(x.get("CashDividend")) or 0.0, (_f(x.get("StockDividendRatio")) or 0.0) * 10
        if cash <= 0 and stk <= 0:
            continue
        if sid not in U or d < U[sid][0]:
            U[sid] = [d, cash, round(stk, 4)]
    return U


def update(since: date, until: date) -> int:
    E = _load(EV, {})
    n = 0
    for a, b in _months(since, until):
        n += _tw(a, b, E)
        n += _tp(a, b, E)
        _save(EV, E)                              # 每個月存一次（回補中斷可以接著跑）
    return n


def _closes(ids: set, since: str):
    """{代號: [(日期, 收盤)…]}、最新交易日"""
    out, last = {}, None
    for p in sorted(OHLC.glob("20??-??-??.json")):
        if p.stem < since:
            continue
        j = _load(p, {})
        last = p.stem
        for sid in ids:
            r = j.get(sid)
            if r and len(r) >= 4 and r[3]:
                out.setdefault(sid, []).append((p.stem, float(r[3])))
    return out, last


def _fill(cl: list, d: str, pre: float):
    """除息日起第幾個交易日填息；還沒填 → −已過交易日數；沒有收盤資料 → None"""
    if not cl or d < cl[0][0] or pre <= 0:
        return None
    k = 0
    for dd, c in cl:
        if dd < d:
            continue
        k += 1
        if c >= pre - 1e-9:
            return k
    return -k if k else None


def bundle() -> dict:
    """BUNDLE.div：asof＝收盤資料最新一天
         E＝{代號: [[除權息日, 現金, 股票股利元, 除息前收盤, 填息]]}（舊→新；最近 KEEP_N 次＋近 KEEP_DAYS 天全部）
         Y＝{代號: [[年, 現金股利合計]]}（最近 YEARS 年，有配才有）
         U＝{代號: [日期, 現金|null(待公告), 股票股利元]}（預告）
         c＝{代號: 最新收盤}（算殖利率）"""
    E = _load(EV, {})
    U = _load(UP, {})
    by = {}
    for x in E.values():
        if x.get("skip"):
            continue
        by.setdefault(x["id"], []).append(x)
    t = date.today()
    cut = (t - timedelta(days=KEEP_DAYS)).isoformat()
    y0 = t.year - YEARS + 1
    ids = set(by) | set(U)
    cl, last = _closes(ids, "2024-10-24")
    last = last or t.isoformat()
    oE, oY, oC = {}, {}, {}
    for sid, L in by.items():
        L.sort(key=lambda x: x["d"])
        L = [x for x in L if x["d"] <= last]      # 還沒到的放預告
        if not L:
            continue
        keep = [x for i, x in enumerate(L) if i >= len(L) - KEEP_N or x["d"] >= cut]
        oE[sid] = [[x["d"], x["cash"], x["stk"], x["pre"], _fill(cl.get(sid), x["d"], x["pre"])] for x in keep]
        ys = {}
        for x in L:
            yy = int(x["d"][:4])
            if yy >= y0 and x["cash"] > 0:
                ys[yy] = ys.get(yy, 0) + x["cash"]
        if ys:
            oY[sid] = [[yy, round(v, 4)] for yy, v in sorted(ys.items())]
    for sid in ids:
        if cl.get(sid):
            oC[sid] = cl[sid][-1][1]
    oU = {}
    for sid, u in U.items():
        if u[0] > last:
            oU[sid] = u
    for sid, L in by.items():                    # 證交所 TWT49U 先列出的未來幾天（預告表可能已經拿掉）
        for x in L:
            if x["d"] > last and (sid not in oU or x["d"] < oU[sid][0]):
                oU[sid] = [x["d"], x["cash"], x["stk"]]
    return {"asof": last, "E": oE, "Y": oY, "U": oU, "c": oC}


def main(argv: list) -> int:
    t = date.today()
    if "--backfill" in argv:
        n = update(date.fromisoformat(SINCE), t + timedelta(days=10))
        log(f"配股配息歷史：新增 {n} 筆")
    else:
        n = update(t - timedelta(days=40), t + timedelta(days=10))
    U = _upcoming()
    if U:
        _save(UP, U)
    log(f"  配股配息：除權息新增 {n} 筆、預告 {len(U)} 檔")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
