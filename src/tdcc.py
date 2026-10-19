#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
集保股權分散（神秘金字塔）→ 本機 JSON
=====================================
把「神秘金字塔」Google Sheet 匯出的 xlsx 轉成 data/_tdcc/tdcc.json，
供 build.py 併進成品 HTML 的個股面板。

集保是**週更**資料（每週五結算），與 Tide 的日頻法人買賣超是不同時間尺度：
  Tide  = 短期，法人這幾天在買什麼
  集保  = 中期，大戶持股比例在增還是在減
兩者疊起來才看得到「法人在買、但大戶在減」這種背離。

用法：
    python tdcc.py                      # 讀 data/_tdcc/神秘金字塔.xlsx
    python tdcc.py <某個.xlsx>

Sheet 結構（來源變了要改這裡）：
  第一個分頁「總覽」：每檔一列的最新值 + 週變化
  其餘每檔一個分頁，分頁名 `<代號> <公司>`：
    第 1 列：分頁名 + 6 個日期（新到舊）
    第 2-8 列：集保總張數 / 總股東人數 / 總股東人數變化 /
               >400張持有張數 / >400張持有比例 / >1000張持有張數 / >1000張持有比例
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

try:
    import openpyxl
except ImportError:
    raise SystemExit("[中止] 需要 openpyxl：pip install openpyxl")

ROOT = Path(__file__).resolve().parent.parent
TDCC_DIR = ROOT / "data" / "_tdcc"
DEFAULT_XLSX = TDCC_DIR / "神秘金字塔.xlsx"
OUT_JSON = TDCC_DIR / "sheet.json"   # 合併後的成品是 tdcc.json，見 tdcc_fetch.merge()


def d2s(v):
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    return str(v) if v is not None else None


def pct(v):
    """Sheet 存的是小數（0.7348），轉成百分比（73.48）。"""
    return None if v is None else round(float(v) * 100, 2)


def parse(xlsx: Path) -> dict:
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    out = {}

    for name in wb.sheetnames:
        head = name.split()
        if not head or not head[0].isdigit():
            continue                      # 跳過「總覽」
        code = head[0]
        ws = wb[name]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        if len(rows) < 8:
            continue

        dates = [d2s(v) for v in rows[0][1:] if v is not None]
        n = len(dates)
        if not n:
            continue

        def col(i):
            r = rows[i][1:1 + n] if len(rows) > i else []
            return list(r) + [None] * (n - len(r))

        rec = {
            "name": " ".join(head[1:]) or code,
            "dates": dates,                        # 新 -> 舊
            "lots":   [None if v is None else float(v) for v in col(1)],   # 集保總張數
            "holders": [None if v is None else float(v) for v in col(2)],  # 總股東人數
            "hchg":   [None if v is None else float(v) for v in col(3)],   # 股東人數週變化
            "g4":     [None if v is None else float(v) for v in col(4)],   # >400張持有張數
            "p400":   [pct(v) for v in col(5)],                            # >400張持有比例
            "g1":     [None if v is None else float(v) for v in col(6)],   # >1000張持有張數
            "p1000":  [pct(v) for v in col(7)],                            # >1000張持有比例
        }
        # 週變化（本週 − 上週）。Sheet 只存最新值的變化，其餘自己算。
        def wow(seq):
            return [None if (seq[i] is None or i + 1 >= len(seq) or seq[i + 1] is None)
                    else round(seq[i] - seq[i + 1], 2) for i in range(len(seq))]
        rec["g4_chg"] = wow(rec["g4"])
        rec["p400_chg"] = wow(rec["p400"])
        rec["g1_chg"] = wow(rec["g1"])
        rec["p1000_chg"] = wow(rec["p1000"])
        out[code] = rec

    return out


def main(argv: list) -> int:
    xlsx = Path(argv[0]) if argv else DEFAULT_XLSX
    if not xlsx.exists():
        raise SystemExit(
            f"[中止] 找不到 {xlsx}\n"
            f"       從「神秘金字塔」Google Sheet 匯出 xlsx 放到 {TDCC_DIR}"
        )
    data = parse(xlsx)
    if not data:
        raise SystemExit("[中止] 沒有解析到任何個股分頁，Sheet 結構可能變了。")

    latest = max((r["dates"][0] for r in data.values() if r["dates"]), default="?")
    TDCC_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                        encoding="utf-8")
    print(f"Sheet 集保資料 {len(data)} 檔　最新資料日 {latest}")
    print(f"  -> {OUT_JSON.relative_to(ROOT)}  ({OUT_JSON.stat().st_size/1024:.0f} KB)")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tdcc_fetch
    tdcc_fetch.merge()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
