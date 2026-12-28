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
    try:                                          # 走勢比較圖的長期收盤價（kc/），寫不出來不影響 K 線
        print(f"  kc/ 長期收盤價 {export_cmp(out_dir)} 檔", file=sys.stderr)
    except Exception as e:                        # noqa: BLE001
        print(f"  [注意] kc/ 寫不出來（{e}），比較圖自訂日期只能選網站資料包有的日子。", file=sys.stderr)
    return len(ser)


def export_cmp(out_dir: Path) -> int:
    """走勢比較圖的長期收盤價（2026-12-28 使用者：自訂日期要能選到 2023）。

    data/_ohlc 全部的日子，收盤價**還原權息**（除權息日之前的價格乘上 參考價÷前收盤價，跟 selfbuilt._tech 同一種算法），
    一檔一個 kc/<代號>.js →  KC['2330']=[起始位置, [收盤…]]（位置對 kc/_meta.js 的日期表；缺價是 null）；
    kc/_meta.js →  KCM={d:[日期…], tx:[加權…], otc:[櫃買…]}（沒有的日子是 null）。
    比較圖打開時才載入畫面上那幾檔，網頁本身不會變大。
    """
    c_dir = out_dir / "kc"
    ds = sorted(p.stem for p in OHLC.glob("20??-??-??.json"))
    if not ds:
        return 0
    if c_dir.exists():
        shutil.rmtree(c_dir)
    c_dir.mkdir(parents=True)
    import exright
    ev = exright.load()
    ix = {d: i for i, d in enumerate(ds)}
    raw: dict = {}
    for d in ds:
        for sid, v in json.loads((OHLC / f"{d}.json").read_text(encoding="utf-8")).items():
            if v[3]:
                raw.setdefault(sid, {})[d] = v[3]
    n = 0
    for sid, px in raw.items():
        days = sorted(px)
        evs = [(e[0], e[2] / e[1]) for e in ev.get(sid, []) if e[1] and e[2]]
        # 從最新往舊走：遇到除權息日就把之前的價格再乘一次比例
        fac, k, out = 1.0, len(evs) - 1, {}
        for d in reversed(days):
            while k >= 0 and evs[k][0] > d:
                fac *= evs[k][1]
                k -= 1
            out[d] = round(px[d] * fac, 2)
        s0, s1 = ix[days[0]], ix[days[-1]]
        arr = [out.get(ds[i]) for i in range(s0, s1 + 1)]
        # 相鄰兩個交易日漲跌超過 10.5％（漲跌幅上限 10％，還原權息後還這麼大＝減資、分割、恢復交易這類沒還原到的跳空），記下日期給畫面標註
        fl = [ds[s0 + i] for i in range(1, len(arr)) if arr[i] and arr[i - 1] and abs(arr[i] / arr[i - 1] - 1) > 0.105]
        row = [s0, arr] + ([fl] if fl else [])
        (c_dir / f"{sid}.js").write_text("window.KC=window.KC||{};KC[" + json.dumps(sid) + "]=" + json.dumps(row, separators=(",", ":")) + ";\n", encoding="utf-8")
        n += 1
    meta = {"d": ds}
    for key, fn in (("tx", "taiex.json"), ("otc", "otc.json")):
        px = _rd(MKT / fn)
        meta[key] = [px.get(d) or None for d in ds]
    (c_dir / "_meta.js").write_text("window.KCM=" + json.dumps(meta, separators=(",", ":")) + ";\n", encoding="utf-8")
    return n


def _rd(f: Path) -> dict:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


if __name__ == "__main__":
    n = export(ROOT / "output")
    print(f"output/k/ 寫了 {n} 檔", file=sys.stderr)
