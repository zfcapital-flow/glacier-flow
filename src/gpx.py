"""原本選股站的股價（2026-11-11 使用者：選股專區技術面改用選股站資料庫的股價，結果才會跟它一樣）。

選股站（公開倉庫 glaciercapitaltw-tech/glacier）每天跑完把整個 SQLite 資料庫壓縮後放在 Release（標籤 db-backup），
台灣時間約 16:05 更新。這支下載它，取出最近 KEEP 個交易日的開高低收量與加權指數，存成跟 data/_ohlc 一樣的每日檔：

  data/_gpx/YYYY-MM-DD.json：{代號: [開, 高, 低, 收, 成交量(張)]}
  data/_gpx/taiex.json：{日期: 加權指數}

內容沒變的檔不重寫（倉庫不會每天多一堆差異）。只用標準函式庫。

  python src/gpx.py
"""
from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
import sys
import tempfile
import urllib.request
from pathlib import Path

URL = "https://github.com/glaciercapitaltw-tech/glacier/releases/download/db-backup/zf_trend_full.db.gz"
OUT = Path(__file__).resolve().parent.parent / "data" / "_gpx"
KEEP = 330           # 技術面用 300 個交易日，多留一點


def log(s: str) -> None:
    print(s, flush=True)


def _n(v):
    if v is None:
        return None
    v = float(v)
    return int(v) if v == int(v) else round(v, 4)


def _write(f: Path, obj) -> bool:
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    if f.exists() and f.read_text(encoding="utf-8") == s:
        return False
    f.write_text(s, encoding="utf-8")
    return True


def main(argv: list | None = None) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        gz, db = Path(td) / "db.gz", Path(td) / "zf.db"
        try:
            req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=300) as r, open(gz, "wb") as w:
                shutil.copyfileobj(r, w)
            with gzip.open(gz, "rb") as r, open(db, "wb") as w:
                shutil.copyfileobj(r, w)
        except Exception as e:                                # noqa: BLE001
            log(f"  [注意] 選股站資料庫下載失敗（{e}），技術面沿用上次的股價")
            return 0
        c = sqlite3.connect(db)
        ds = [r[0] for r in c.execute("SELECT DISTINCT date FROM daily_price ORDER BY date DESC LIMIT ?", (KEEP,))][::-1]
        if not ds:
            log("  [注意] 選股站資料庫沒有股價")
            return 0
        day: dict[str, dict] = {d: {} for d in ds}
        for sid, d, o, h, lo, cl, v in c.execute(
                "SELECT stock_id, date, open_price, high_price, low_price, close_price, volume FROM daily_price WHERE date >= ?", (ds[0],)):
            if d in day and cl is not None:
                day[d][sid] = [_n(o), _n(h), _n(lo), _n(cl), None if v is None else int(v) // 1000]
        tx = {d: _n(v) for d, v in c.execute("SELECT date, taiex FROM market_index WHERE date >= ? ORDER BY date", (ds[0],)) if v is not None}
        c.close()
    n = sum(_write(OUT / f"{d}.json", day[d]) for d in ds)
    _write(OUT / "taiex.json", tx)
    for f in OUT.glob("20??-??-??.json"):                    # 太舊的刪掉
        if f.stem < ds[0]:
            f.unlink()
    log(f"  選股站股價：{ds[0]} ~ {ds[-1]}（{len(ds)} 天，更新 {n} 個檔）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
