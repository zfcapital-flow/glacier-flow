# -*- coding: utf-8 -*-
"""大盤觀測「美股」最上面那排（道瓊、標普 500、那斯達克、費半）——對外版（2026-11-09 使用者：大盤觀測要有美股）。

內部版是 Mac 上的報價程式每分鐘抓一次（us_live.py）；對外版沒有一直開著的主機，
改成**每次建置時抓一份**存到 data/_mkt/usq.json，建置時放進 BUNDLE.usq，畫面照原本的樣子畫（標題寫「美股行情」＋更新時間）。
每日更新 08:00 那一輪剛好是美股收盤後，拿得到整個交易時段（含盤前、盤後）的走勢。

每一格三個數字：指數（只有正常盤）、ETF（含盤前盤後）、期貨（費半沒有常用的期貨）。
來源：Yahoo chart（跟 market_extra 抓收盤同一個來源），非官方授權，偶爾會斷——抓不到就沿用上一份。

  python -X utf8 src/us_quotes.py      # 抓一份、存檔、印出來
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import market_extra  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "data" / "_mkt" / "usq.json"

# [代號, 名稱, 指數, ETF, 期貨]
ROWS = [("dji", "道瓊工業指數", "^DJI", "DIA", "YM=F"),
        ("spx", "標普 500 指數", "^GSPC", "SPY", "ES=F"),
        ("ixic", "那斯達克綜合指數", "^IXIC", "QQQ", "NQ=F"),
        ("sox", "費城半導體指數", "^SOX", "SOXX", None)]
_Y = None


def _one(sym: str):
    """[最新價, 漲跌%, 最新那筆的台灣時間 HH:MM, 前收, 每分鐘走勢]；抓不到回 None。"""
    global _Y
    if _Y is None:
        _Y = market_extra._Yahoo()
    j = json.loads(_Y.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(sym)}?range=1d&interval=1m&includePrePost=true"))
    r = j["chart"]["result"][0]
    mt, ts = r["meta"], r.get("timestamp") or []
    cl = (r.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    last = next(((t, c) for t, c in zip(reversed(ts), reversed(cl)) if c is not None), None)
    px, t = (last[1], last[0]) if last else (mt.get("regularMarketPrice"), mt.get("regularMarketTime"))
    pc = mt.get("chartPreviousClose") or mt.get("previousClose")
    if px is None:
        return None, mt
    ser = [[int(a) // 60, round(c, 2)] for a, c in zip(ts, cl) if c is not None]
    return [round(px, 2), round((px / pc - 1) * 100, 2) if pc else None, datetime.fromtimestamp(t).strftime("%H:%M") if t else "", pc, ser], mt


def _session(mt: dict) -> str:
    """pre／regular／post／closed：看 SPY 的 currentTradingPeriod"""
    p, now = mt.get("currentTradingPeriod") or {}, time.time()
    for k in ("pre", "regular", "post"):
        s = p.get(k) or {}
        if s.get("start", 0) <= now < s.get("end", 0):
            return k
    return "closed"


def payload() -> dict | None:
    rows, state, sess, ok = [], "closed", None, 0
    for k, nm, ix, etf, fut in ROWS:
        row = {"k": k, "name": nm}
        for key, sym in (("idx", ix), ("etf", etf), ("fut", fut)):
            if not sym:
                continue
            try:
                v, mt = _one(sym)
            except Exception:                                  # noqa: BLE001
                v, mt = None, {}
            if v:
                ok += 1
                row[key] = [sym] + v[:4]                       # [代號, 價, 漲跌%, 時間, 前收]
                if key != "fut":
                    row["s" + key] = v[4]
            if sym == "SPY" and mt:
                state = _session(mt)
                p = mt.get("currentTradingPeriod") or {}
                sess = {x: [(p.get(x) or {}).get("start", 0) // 60, (p.get(x) or {}).get("end", 0) // 60] for x in ("pre", "regular", "post")}
        rows.append(row)
    if not ok:
        return None
    return {"at": int(time.time()), "time": datetime.now().strftime("%m/%d %H:%M"), "state": state, "sess": sess, "rows": rows}


def update() -> bool:
    """抓一份存起來；全部抓不到就留著上一份，回 False。"""
    j = payload()
    if not j:
        print("  [注意] 美股行情一檔都抓不到，沿用上一份。")
        return False
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(j, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n = sum(1 for r in j["rows"] for k in ("idx", "etf", "fut") if k in r)
    print(f"  美股行情：{n} 個報價（{j['time']}，{j['state']}）")
    return True


def load() -> dict | None:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return None


if __name__ == "__main__":
    update()
    print(json.dumps(load(), ensure_ascii=False)[:600])
