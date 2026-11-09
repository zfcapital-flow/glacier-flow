# -*- coding: utf-8 -*-
"""加權指數、櫃買指數的權值股比重（2026-11-05 使用者：權值股前 30 名的比重與影響點數放進大盤觀測）。

來源：期交所公布的成分股市值比重（免登入、每天更新，但不一定是最新收盤日——加權那頁 11/05 時還是 10/30 的）
  加權  https://www.taifex.com.tw/cht/9/futuresQADetail
  櫃買  https://www.taifex.com.tw/cht/2/tPEXPropertion

跟官方同一算法：個股影響點數＝昨收指數 × 昨天收盤時的市值比重 × 今日漲跌。
期交所的比重不一定是昨天的 → 用每一檔「公布日收盤 → 目標日收盤」的股價變化把全部成分股的比重推過去，再重新加總成 100%
（data/_ohlc 的日 K 收盤；2026-11-05 驗證：用 11/05 公布的櫃買比重反推回 11/04，信驊 6.0744%，期交所 11/04 公布 6.0743%）。
增資、減資、除權息、成分股調整那幾天會有一點誤差。

輸出 data/_idxw/weights.json：
  {"tw": {"src": 公布日, "d": 最新收盤日, "w": [[代號, 名稱, 最新收盤日比重%], …前 TOP 名], "dp": 前一交易日, "wp": [[代號, 名稱, 前一交易日比重%], …]},
   "otc": {…}}
  w  ＝明天盤中算影響用（今天收盤時的比重）
  wp ＝畫面看最新收盤日時算那一天的影響用（前一天收盤時的比重）

  python src/index_weights.py      # 抓一次（每日流程呼叫 update()）
"""
from __future__ import annotations

import html
import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OHLC = ROOT / "data" / "_ohlc"
OUT = ROOT / "data" / "_idxw" / "weights.json"
TOP = 50
HIST_DAYS, HIST_TOP = 110, 40  # 每天一份（2026-11-07 使用者：權值前 30 名跟著頁首日期）：近 110 個交易日（2026-11-08 頁首放寬到 7/1 起）、每天前 40 名
URLS = {"tw": "https://www.taifex.com.tw/cht/9/futuresQADetail", "otc": "https://www.taifex.com.tw/cht/2/tPEXPropertion"}
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36"}


def _fetch(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        t = r.read().decode("utf-8", "replace")
    m = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", t)
    d = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):      # 櫃買那頁的標籤是大寫
        c = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        for k in range(0, len(c) - 3, 4):                               # 一列左右兩組：排行、代號、名稱、比重
            if c[k].isdigit() and c[k + 3].endswith("%"):
                rows.append((c[k + 1], c[k + 2], float(c[k + 3].rstrip("%"))))
    return d, rows


_CL = {}


def _closes(day: str) -> dict:
    if day in _CL:
        return _CL[day]
    _CL[day] = _closes0(day)
    return _CL[day]


def _closes0(day: str) -> dict:
    try:
        return {k: v[3] for k, v in json.loads((OHLC / f"{day}.json").read_text(encoding="utf-8")).items() if v and v[3]}
    except (OSError, ValueError):
        pass
    # 今天的日 K 晚上才建：今天就跟本機報價程式要全市場最新價（收盤後就是收盤價）
    from datetime import date
    if day != date.today().isoformat():
        return {}
    try:
        with urllib.request.urlopen("http://127.0.0.1:8795/scan", timeout=15) as r:
            s = json.loads(r.read().decode("utf-8"))
        if s.get("d") != day:
            return {}
        A = dict(s.get("all") or {})
        A.update(s.get("lo") or {})
        return {k: v[5] for k, v in A.items() if v and len(v) > 5 and v[5]}
    except Exception:                                           # noqa: BLE001
        return {}


def _days() -> list:
    return sorted(p.stem for p in OHLC.glob("20??-??-??.json"))


def _roll(rows, src: str, dst: str):
    """公布日 src 的比重推到 dst 收盤時（src 晚於 dst 就反推）。公布日沒有日 K（休市、還沒抓）就照原比重"""
    if src == dst:
        return sorted([list(r) for r in rows], key=lambda x: -x[2])
    a, b = _closes(src), _closes(dst)
    if not a or not b:
        return sorted([list(r) for r in rows], key=lambda x: -x[2])
    adj = [[i, n, w * (b[i] / a[i]) if a.get(i) and b.get(i) else w] for i, n, w in rows]
    tot = sum(x[2] for x in adj) or 1
    for x in adj:
        x[2] = x[2] / tot * 100
    return sorted(adj, key=lambda x: -x[2])


def update() -> dict:
    ds = _days()
    if len(ds) < 2:
        return {}
    d, dp = ds[-1], ds[-2]
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    out = {}
    for k, u in URLS.items():
        try:
            src, rows = _fetch(u)
        except Exception as e:                                       # noqa: BLE001
            print(f"  [注意] 權值股比重 {k} 抓不到（{type(e).__name__}），沿用上一次", flush=True)
            if k in old:
                out[k] = old[k]
            continue
        if not rows:
            continue
        if src not in ds and not _closes(src):
            # 公布日比最新日 K 還新、也拿不到那天的價格：推不回去 → 沿用上一次算好的；沒有上一次就當成最新日 K 那天的比重
            if src > d and (old.get(k) or {}).get("d") == d:
                out[k] = old[k]
                continue
            src = max([x for x in ds if x <= src] or [d])
        out[k] = {"src": src, "d": d, "w": [[i, n, round(w, 4)] for i, n, w in _roll(rows, src, d)[:TOP]],
                  "dp": dp, "wp": [[i, n, round(w, 4)] for i, n, w in _roll(rows, src, dp)[:TOP]]}
        # 過去每一天的比重（推算）：期交所只公布最新一份，用同一套股價變化往回推（股數不變的假設；除權、增資那幾天有一點誤差）
        h, nm = {}, {}
        for day in ds[-HIST_DAYS:]:
            if not _closes(day):
                continue
            top = _roll(rows, src, day)[:HIST_TOP]
            h[day] = [[i, round(w, 3)] for i, n, w in top]
            nm.update({i: n for i, n, w in top})
        out[k]["h"], out[k]["nm"] = h, nm
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return out


def load() -> dict:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


if __name__ == "__main__":
    j = update()
    for k, v in j.items():
        print(k, "公布", v["src"], "→", v["d"], "前 5：", [(x[1], x[2]) for x in v["w"][:5]], "｜", v["dp"], [(x[1], x[2]) for x in v["wp"][:3]])
