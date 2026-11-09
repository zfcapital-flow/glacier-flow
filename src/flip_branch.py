# -*- coding: utf-8 -*-
"""隔日沖分點追蹤（2026-10-21 本機試做；仿 toalpha.tw/market/daytrade）。

── 跟 branch_fetch.py 的差別 ──────────────────────────────
  branch_fetch：以「股票」為主，一檔一天一頁（只有前 15 名分點、只有張數）。
  這支　　　　：以「分點」為主，一個分點一天一頁，列出它當天買超／賣超的所有股票（各約 50 檔），
  　　　　　　　而且有**實際買賣金額**——均價、損益都能算，不用拿當天均價去推估。
  10 個分點 × 61 天 × 2 頁（金額、張數）≈ 1,200 頁，約 50 分鐘；每天只要 20 頁。

── 來源 ───────────────────────────────────────────────────
  https://fubon-ebrokerdj.fbs.com.tw/z/zg/zgb/zgb0.djhtm?a=<券商>&b=<分點>&c=<B 金額|E 張數>&e=<日>&f=<日>
  頁面有「資料日期：YYYYMMDD」，跟要查的日期不同（還沒出、或非交易日）就當沒抓到。
  分點代號從 /z/js/zbrokerjs.djjs 的 g_BrokerList 查（存 data/_branch/brokers.json）。
  股票名稱用 GenLink2stk('AS3231','緯創') 寫在網頁程式裡；ETF 直接是文字（00405A主動富邦台灣龍耀）。

── 存法 ───────────────────────────────────────────────────
  data/_branch/by_branch/<日期>/<分點>.json →
     {"date", "branch", "rows": {代號: [名稱, 買進金額, 賣出金額, 買進張數, 賣出張數]}}
  金額單位千元（頁面是「仟元」）。只在買超或賣超表其中一邊出現的，另一種頁面可能沒有它 → 欄位 None。

  python src/flip_branch.py --backfill 61     # 回補最近 61 個交易日（已抓過的跳過）
  python src/flip_branch.py --daily           # 今天（晚間排程）
  python src/flip_branch.py --report 2026-10-21
"""
from __future__ import annotations

import html
import json
import os
import re
import ssl
import sys
import time
import urllib.request
from datetime import date as _date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "_branch" / "by_branch"
BROKERS = DATA / "_branch" / "brokers.json"
TRACK = DATA / "_branch" / "flip_track.json"
HOST = "https://fubon-ebrokerdj.fbs.com.tw"
URL = HOST + "/z/zg/zgb/zgb0.djhtm?a={a}&b={b}&c={c}&e={d}&f={d}"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0"}
GAP = 2.0
_CTX = ssl.create_default_context()
_CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT

# 預設追蹤：branch_flip.rank() 裡「隔日沖率 ≥60% 且 5 日短沖率 ≥70%」的典型隔日沖（2026-10-21 使用者確認的名單）。
# 要增減改 data/_branch/flip_track.json（{"branches": [...]}）。
DEFAULT_TRACK = ["凱基-城中", "元大-竹科", "統一-城中", "富邦-南屯", "台新-松德",
                 "富邦-南京", "凱基-市政", "凱基-敦北", "富邦-豐原", "統一-南京"]

LIMIT_UP = 9.5        # 漲幅 ≥ 9.5% 當漲停（跟 ToAlpha 同）
BIG_AMT = 30000       # 千元＝3,000 萬：漲停股上「大買」的門檻（跟 ToAlpha 同）
FLIP_SOLD = 0.7       # 隔天賣掉 ≥ 七成＝這次是隔日沖
TAX = 0.003           # 證交稅（賣出金額）
QUAL_EVENTS = 20      # 近 61 天漲停大買至少 20 次，而且
QUAL_RATE = 0.7       # 隔天賣七成以上的比例 ≥ 70% → 算隔日沖（同 ToAlpha）；不到的只在排行裡標「觀察中」
CAND_EVENTS = 8       # 候選名單：股票資料只涵蓋約一半漲停股，次數門檻放低


def log(m: str) -> None:
    print(m, flush=True)


def _num(s: str):
    s = (s or "").replace(",", "").strip()
    try:
        return int(float(s))
    except ValueError:
        return None


def _get(u: str) -> str | None:
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40, context=_CTX) as r:
                return r.read().decode("big5", "replace")
        except Exception:                                      # noqa: BLE001
            time.sleep(3 * (attempt + 1))
    return None


def brokers(refresh: bool = False) -> dict:
    """{分點名稱: [券商代號, 分點代號]}"""
    if BROKERS.exists() and not refresh:
        return json.loads(BROKERS.read_text(encoding="utf-8"))
    t = _get(HOST + "/z/js/zbrokerjs.djjs") or ""
    m = re.search(r"g_BrokerList\s*=\s*'([^']*)'", t)
    out = {}
    for grp in (m.group(1) if m else "").split(";"):
        items = [i.split(",", 1) for i in grp.split("!") if "," in i]
        if not items:
            continue
        a = items[0][0]
        for bid, nm in items[1:]:
            out[nm] = [a, bid]
    if out:
        BROKERS.parent.mkdir(parents=True, exist_ok=True)
        BROKERS.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    return out


def track() -> list:
    if TRACK.exists():
        try:
            return json.loads(TRACK.read_text(encoding="utf-8")).get("branches") or DEFAULT_TRACK
        except ValueError:
            pass
    return DEFAULT_TRACK


def _parse(t: str, d: str) -> dict | None:
    """一頁 → {代號: [名稱, 買進, 賣出]}；資料日期對不上回 None。"""
    m = re.search(r"資料日期：(\d{8})", t or "")
    if not m or m.group(1) != d.replace("-", ""):
        return None
    rows = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)
        if len(tds) != 4:
            continue
        g = re.search(r"GenLink2stk\('AS([^']+)','([^']*)'\)", tds[0])
        if g:
            sid, nm = g.group(1), g.group(2)
        else:
            txt = re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", tds[0])))
            g2 = re.match(r"^(\d{4,6}[A-Z]?)(.+)$", txt)
            if not g2:
                continue
            sid, nm = g2.group(1), g2.group(2)
        b, s = _num(re.sub(r"<[^>]+>", "", tds[1])), _num(re.sub(r"<[^>]+>", "", tds[2]))
        if b is None or s is None:
            continue
        rows[sid] = [nm, b, s]
    return rows


def fetch(branch: str, d: str) -> dict | None:
    """一個分點一天：金額頁＋張數頁。"""
    bk = brokers()
    if branch not in bk:
        bk = brokers(refresh=True)
    if branch not in bk:
        log(f"  [注意] 找不到分點代號：{branch}")
        return None
    a, b = bk[branch]
    dd = "-".join(str(int(x)) for x in d.split("-"))
    amt = _parse(_get(URL.format(a=a, b=b, c="B", d=dd)), d)
    time.sleep(GAP)
    if amt is None:
        return None
    lot = _parse(_get(URL.format(a=a, b=b, c="E", d=dd)), d) or {}
    time.sleep(GAP)
    rows = {}
    for sid in set(amt) | set(lot):
        x, y = amt.get(sid), lot.get(sid)
        rows[sid] = [(x or y)[0], x[1] if x else None, x[2] if x else None,
                     y[1] if y else None, y[2] if y else None]
    return {"date": d, "branch": branch, "rows": rows}


def get(branch: str, d: str) -> dict | None:
    f = OUT / d / f"{branch}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    if d == _date.today().isoformat() and datetime.now().hour < 20 and os.environ.get("BRANCH_EARLY") != "1":
        return None                                            # 當天晚上才有（同 branch_fetch）；晚間偵測確認過富邦已更新會帶 BRANCH_EARLY=1
    rec = fetch(branch, d)
    if rec is not None:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return rec


def _days() -> list:
    return sorted(p.stem for p in (DATA / "_twse").glob("*.json"))


def backfill(n: int = 61) -> None:
    ds = _days()[-n:]
    tr = track()
    todo = [(b, d) for d in reversed(ds) for b in tr if not (OUT / d / f"{b}.json").exists()]
    log(f"隔日沖分點回補：{len(tr)} 個分點 × {len(ds)} 天，還要抓 {len(todo)} 筆（約 {len(todo) * (GAP * 2 + 1) / 60:.0f} 分鐘）")
    ok = 0
    for k, (b, d) in enumerate(todo, 1):
        if get(b, d) is not None:
            ok += 1
        if k % 20 == 0 or k == len(todo):
            log(f"  {k}/{len(todo)}　成功 {ok}")


def daily() -> int:
    d = _days()[-1]
    n = sum(1 for b in track() if get(b, d) is not None)
    log(f"隔日沖分點：{d} 抓到 {n}/{len(track())} 個分點")
    return n


# ── 分析 ───────────────────────────────────────────────────────────

def _stocks(d: str) -> dict:
    f = DATA / "_twse" / f"{d}.json"
    return (json.loads(f.read_text(encoding="utf-8")).get("stocks") or {}) if f.exists() else {}


def _load(b: str, d: str) -> dict:
    f = OUT / d / f"{b}.json"
    return json.loads(f.read_text(encoding="utf-8"))["rows"] if f.exists() else {}


def analyze(n: int = 61) -> dict:
    """{"days": [...], "branches": {分點: {"events", "flips", "rate", "amt"}},
        "d": {日期: {"buy": [[分點, 代號, 名稱, 漲跌%, 收盤, 買超千元, 買超張, 佔成交%]...],
                      "sell": [[分點, 代號, 名稱, 昨天漲跌%, 今天漲跌%, 收盤, 昨天買超千元, 今天賣超千元, 賣掉幾成, 損益千元,
                                昨天收盤, 昨天佔成交%, 今天賣超佔成交%]...]}}}
    buy ＝ 這天在漲停股大買（≥3,000 萬）；sell ＝ 前一天大買、今天的處理。"""
    ds = [d for d in _days()[-n:] if (OUT / d).exists()]
    tr = track()
    out = {"days": ds, "branches": {}, "d": {}}
    for b in tr:
        out["branches"][b] = {"events": 0, "flips": 0, "amt": 0}
    for i, d in enumerate(ds):
        st = _stocks(d)
        day = out["d"].setdefault(d, {"buy": [], "sell": []})
        for b in tr:
            rows = _load(b, d)
            for sid, r in rows.items():
                a = st.get(sid)
                if not a or a[5] is None or a[5] < LIMIT_UP or r[1] is None:
                    continue
                net = r[1] - r[2]
                if net < BIG_AMT:
                    continue
                lots = (r[3] or 0) - (r[4] or 0) if r[3] is not None else None
                turn = (a[7] / 1000) if len(a) > 7 and a[7] else None      # 成交金額（元→千元）
                day["buy"].append([b, sid, r[0], a[5], a[4], net, lots,
                                   round(net / turn * 100, 1) if turn else None])
        if i == 0:
            continue
        y = ds[i - 1]
        for row in out["d"][y]["buy"]:
            b, sid = row[0], row[1]
            ry, rt = _load(b, y).get(sid), _load(b, d).get(sid)
            a = st.get(sid)
            if not a:
                continue
            ybuy = row[5]
            tsell = ((rt[2] or 0) - (rt[1] or 0)) if rt and rt[1] is not None else 0
            # 賣掉幾成用「張數」算（2026-10-29 使用者：今天續漲時，同樣張數賣出金額變大，用金額算會超過 100%）：
            # 今天賣超張數 ÷ 昨天買超張數；缺張數才退回用金額。賣超張數比昨天買的還多（連更早的庫存一起賣）照實寫，會 > 100%
            ylots = row[6]
            tlots = ((rt[4] or 0) - (rt[3] or 0)) if rt and rt[3] is not None else None
            if ylots and ylots > 0 and tlots is not None:
                sold = max(tlots, 0) / ylots
            else:
                sold = (tsell / ybuy) if ybuy else None
            # 損益（推估，同 ToAlpha）：兩天賣出金額 − 兩天買進金額 ＋ 沒賣掉的張數 × 今天收盤 − 證交稅
            pnl = None
            if ry and rt and None not in (ry[1], ry[2], rt[1], rt[2], ry[3], ry[4], rt[3], rt[4]):
                buy_amt, sell_amt = ry[1] + rt[1], ry[2] + rt[2]
                left = (ry[3] + rt[3]) - (ry[4] + rt[4])
                pnl = sell_amt - buy_amt + left * a[4] - sell_amt * TAX       # 張 × 元 ＝ 千元
            ya = _stocks(y).get(sid) or [None] * 9
            turn = (a[7] / 1000) if len(a) > 7 and a[7] else None
            out["d"][d]["sell"].append([b, sid, row[2], ya[5], a[5], a[4], ybuy, tsell,
                                        None if sold is None else round(sold, 2),
                                        None if pnl is None else round(pnl),
                                        ya[4], row[7],                               # [10] 昨天收盤 [11] 昨天佔成交%
                                        round(tsell / turn * 100, 1) if turn and tsell > 0 else None])  # [12] 今天賣超佔成交%
            B = out["branches"][b]
            B["events"] += 1
            B["amt"] += ybuy
            if sold is not None and sold >= FLIP_SOLD:
                B["flips"] += 1
    for b, B in out["branches"].items():
        B["rate"] = round(B["flips"] / B["events"], 3) if B["events"] else None
        # 是不是隔日沖由數字決定（2026-10-21 使用者：資料照抓，顯示自動判斷），標準同 ToAlpha
        B["qual"] = bool(B["events"] >= QUAL_EVENTS and B["rate"] is not None and B["rate"] >= QUAL_RATE)
    try:
        out["cand"] = candidates(n)
    except Exception as e:                                     # noqa: BLE001
        log(f"  [注意] 候選名單算不出來（{e}）")
        out["cand"] = []
    return out


def candidates(n: int = 61) -> list:
    """還沒追蹤、但看起來是隔日沖的分點（給使用者確認後加進 flip_track.json）。

    來源是 branch_fetch 以「股票」為主的資料（data/_branch/<日>/<代號>.json，每檔前 15 名、只有張數）：
    T 日漲停股的買方前 15 名裡，買超金額 ≥ 3,000 萬（張數 × 收盤推估）＝大買；
    T+1 那檔的賣方前 15 名裡，同一分點賣超 ≥ 七成＝隔日沖；T+1 不在前 15 名賣方＝沒賣。
    只抓入選股與庫存（漲停股約一半有資料），所以次數門檻放低到 CAND_EVENTS。
    回傳 [[分點, 大買次數, 隔天賣七成以上次數, 比率]...]，比率高的在前。"""
    base = DATA / "_branch"
    ds = _days()[-n:]
    tr = set(track())
    cnt = {}
    for i, d in enumerate(ds[:-1]):
        nx = ds[i + 1]
        st = _stocks(d)
        for f in (base / d).glob("*.json"):
            a = st.get(f.stem)
            if not a or a[5] is None or a[5] < LIMIT_UP or not a[4]:
                continue
            f2 = base / nx / f.name
            if not f2.exists():
                continue
            try:
                r1 = json.loads(f.read_text(encoding="utf-8"))
                r2 = json.loads(f2.read_text(encoding="utf-8"))
            except ValueError:
                continue
            sell2 = {x[0]: (x[3] or 0) for x in r2.get("sell", [])}
            for x in r1.get("buy", []):
                lots = x[3] or 0
                if x[0] in tr or lots * a[4] < BIG_AMT:          # 張 × 元 ＝ 千元
                    continue
                c = cnt.setdefault(x[0], [0, 0])
                c[0] += 1
                if sell2.get(x[0], 0) >= lots * FLIP_SOLD:
                    c[1] += 1
    out = [[b, e, f, round(f / e, 3)] for b, (e, f) in cnt.items()
           if e >= CAND_EVENTS and f / e >= QUAL_RATE]
    out.sort(key=lambda r: (-r[3], -r[1]))
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--backfill" in argv:
        k = argv.index("--backfill")
        backfill(int(argv[k + 1]) if len(argv) > k + 1 else 61)
        return 0
    if "--daily" in argv:
        daily()
        return 0
    if "--report" in argv:
        r = analyze()
        for b, B in sorted(r["branches"].items(), key=lambda x: -(x[1]["events"])):
            log(f"{b}　漲停大買 {B['events']} 次　隔天賣七成以上 {B['rate']}")
        return 0
    if len(argv) >= 2:
        print(json.dumps(get(argv[0], argv[1]), ensure_ascii=False)[:1500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
