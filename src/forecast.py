# -*- coding: utf-8 -*-
"""法人預估營收／EPS＋獲利上下修（2026-10-25 使用者，本機試做）。

來源（**對內版**，使用者指定；只讀，服務帳戶 spreadsheets.readonly，不會改任何格子）：
  長投：《台美股 營收&EPS 基準表 (長投用)》YOUR_LONGTERM_SHEET_ID
        「PEG優化版(10/11更新,持續使用這分頁)」gid 704992689：代號 D 欄，營收 G–L（2025–2030），EPS O–T
        「上下修紀錄表(10/11更新)」gid 758041156
  波段：《台美股 營收&EPS 基準表 (波段用)》YOUR_SWING_SHEET_ID
        「波段投資清單(10/11更新,持續使用這分頁)」gid 151064873：代號 C 欄，營收 I–N（2025A–2030E），EPS Q–V
        「上下修紀錄表(10/11更新) (波段)」gid 1671207161
  不用對外版（對外版有擾動）。營收單位億台幣（台股）。
預估表每家兩列：$ 列＝數值、下一列＝YoY。同一檔兩邊都有時用長投的。
上下修紀錄表每次修正三列：原有（A 欄更新日＝Sheets 日期序號、B 代號）／全新／修正幅度；營收 E–O（2025A–2035E）、EPS Q–AA。
使用者 2026-10-25：母檔只收修正 ≥5% 的，所以「有一筆紀錄」就算一次上下修，不再另設門檻；標籤掛 7 天。

輸出 data/_fcst/fcst.json：
  {"fetched": 時間, "y": [2025..2030],
   "e": {代號: {"src": "長投"|"波段", "rev": [6], "eps": [6]}},
   "v": {代號: [[日期, 來源, 營收原[], 營收新[], 營收幅[], EPS原[], EPS新[], EPS幅[]], ...]}}   年份同 y（2025–2030）
抓不到（沒網路、權限）就沿用上一次的檔案。

  python src/forecast.py        # 重抓並印摘要
"""
from __future__ import annotations

import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "_fcst" / "fcst.json"
CRED = ROOT.parent / "_credentials"
YEARS = [2025, 2026, 2027, 2028, 2029, 2030]
LT = "YOUR_LONGTERM_SHEET_ID"
SW = "YOUR_SWING_SHEET_ID"
SOURCES = [  # (來源, 試算表, 預估分頁, 代號欄, 營收起欄, EPS起欄, 上下修分頁)
    ("長投", LT, "PEG優化版(10/11更新,持續使用這分頁)", 3, 6, 14, "上下修紀錄表(10/11更新)"),
    ("波段", SW, "波段投資清單(10/11更新,持續使用這分頁)", 2, 8, 16, "上下修紀錄表(10/11更新) (波段)"),
]
TW = re.compile(r"^\d{4}$")


def _num(x):
    if x is None or x == "" or (isinstance(x, str) and not x.strip()):
        return None
    try:
        return round(float(x), 4)
    except (TypeError, ValueError):
        return None


def _date(serial) -> str | None:
    try:
        return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(serial)))).isoformat()
    except (TypeError, ValueError):
        return None


def fetch() -> dict:
    sys.path.insert(0, str(CRED))
    from sheets_client import get_values  # noqa: E402
    est, rev = {}, {}
    for src, sid, tab, ci, ri, ei, rtab in SOURCES:
        rows = get_values(sid, f"'{tab}'!A3:AJ1200")
        for k, r in enumerate(rows):
            code = str(r[ci]).strip() if len(r) > ci else ""
            if not TW.match(code) or code in est:              # 兩邊都有→先讀到的長投為準
                continue
            row = r + [""] * 40
            est[code] = {"src": src, "rev": [_num(row[ri + j]) for j in range(6)], "eps": [_num(row[ei + j]) for j in range(6)]}
        R = get_values(sid, f"'{rtab}'!A3:AI3000")
        k = 0
        while k + 2 < len(R):
            a, b, c = (R[k] + [""] * 40), (R[k + 1] + [""] * 40), (R[k + 2] + [""] * 40)
            if str(a[3]).strip() == "原有" and str(b[3]).strip() == "全新" and str(c[3]).strip() == "修正幅度":
                code, d = str(a[1]).strip(), _date(a[0])
                if TW.match(code) and d:
                    rev.setdefault(code, []).append([
                        d, src,
                        [_num(a[4 + j]) for j in range(6)], [_num(b[4 + j]) for j in range(6)], [_num(c[4 + j]) for j in range(6)],
                        [_num(a[16 + j]) for j in range(6)], [_num(b[16 + j]) for j in range(6)], [_num(c[16 + j]) for j in range(6)]])
                k += 3
            else:
                k += 1
    for code in rev:
        rev[code].sort(key=lambda x: x[0], reverse=True)        # 新→舊
    return {"fetched": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "y": YEARS, "e": est, "v": rev}


def load(refresh: bool = True) -> dict:
    """refresh=True 先重抓（失敗就沿用舊檔）。"""
    if refresh:
        try:
            d = fetch()
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            return d
        except Exception as e:                                  # noqa: BLE001
            print(f"  [注意] 法人預估抓不到（{e}），沿用上一次的資料。", file=sys.stderr)
    return json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}


if __name__ == "__main__":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    d = load(True)
    print("抓取", d.get("fetched"), "預估", len(d.get("e", {})), "檔　有上下修", len(d.get("v", {})), "檔　共",
          sum(len(v) for v in d.get("v", {}).values()), "筆")
    for code in list(d.get("v", {}))[:3]:
        print(code, d["e"].get(code), d["v"][code][0])
