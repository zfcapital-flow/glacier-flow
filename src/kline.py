# -*- coding: utf-8 -*-
"""個股面板的 K 線資料（2026-10-25 本機試做）。

一檔一個小檔：output/k/<代號>.js →  KD['2330']=[["2026-10-22",開,高,低,收,量],…]
面板點開哪一檔才用 <script> 載入哪一檔（不用 fetch：直接雙擊開的 file:// 也能用），
所以網頁本身不會變大。資料來源 data/_ohlc（每天自動更新，**沒有還原權息**，除權息日會有缺口）。
畫圖用 TradingView 開源的 lightweight-charts（面板第一次打開時才從 CDN 載入，版本鎖死）。

  python src/kline.py            # 重寫 output/k/
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OHLC = ROOT / "data" / "_ohlc"
MKT = ROOT / "data" / "_mkt"                   # 加權、櫃買每日收盤（market_extra.taiex／otc_index）
DAYS = 480     # 2026-10-25 加週K：日K預設看近半年，週K要更長，有多少給多少（data/_ohlc 目前從 2024-10 起）


def export(out_dir: Path) -> int:
    k_dir = out_dir / "k"
    ds = sorted(p.stem for p in OHLC.glob("20??-??-??.json"))[-DAYS:]
    if not ds:                                   # 沒有原始資料（雲端建置）：不動既有的 k/（2026-10-27 上線版也用 K 線）
        return 0
    if k_dir.exists():
        shutil.rmtree(k_dir)
    k_dir.mkdir(parents=True)
    ser: dict = {}
    for d in ds:
        for sid, (o, h, l, c, v) in json.loads((OHLC / f"{d}.json").read_text(encoding="utf-8")).items():
            if c:
                ser.setdefault(sid, []).append([d, o, h, l, c, v])
    # 比大盤（2026-11-06 使用者）：每檔多記上市／上櫃（KDM），面板拿來選要比加權還是櫃買；
    # 大盤另外寫 TAIEX.js／TPEX.js（data/_mkt 只有收盤 → 開高低收都放收盤、量 0，面板只畫收盤線）
    mk = _rd(OHLC / "market.json")
    for sid, rows in ser.items():
        (k_dir / f"{sid}.js").write_text(
            "window.KD=window.KD||{};KD[" + json.dumps(sid) + "]=" +
            json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + ";" +
            ("window.KDM=window.KDM||{};KDM[" + json.dumps(sid) + "]=" + json.dumps(mk[sid]) + ";" if mk.get(sid) else "") + "\n", encoding="utf-8")
    for bid, fn in (("TAIEX", "taiex.json"), ("TPEX", "otc.json")):
        px = _rd(MKT / fn)
        rows = [[d, c, c, c, c, 0] for d, c in sorted(px.items()) if d >= ds[0] and c]
        if rows:
            (k_dir / f"{bid}.js").write_text(
                "window.KD=window.KD||{};KD[" + json.dumps(bid) + "]=" + json.dumps(rows, separators=(",", ":")) + ";\n", encoding="utf-8")
    return len(ser)


def _rd(f: Path) -> dict:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


if __name__ == "__main__":
    n = export(ROOT / "output")
    print(f"output/k/ 寫了 {n} 檔", file=sys.stderr)
