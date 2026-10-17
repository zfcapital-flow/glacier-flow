# -*- coding: utf-8 -*-
"""
把「從頁面排除」的股票，從本機快取的資料裡一併清掉（法人／融資融券／集保／權證／股票期貨）。

為什麼要有這支：分類調整表的排除只是「不顯示」，原始資料還躺在 data/ 裡，每天還會繼續抓。
使用者 2026-10-14：「我刪掉的這些企業就是我未來高機率不會想投資的，所以我也不想留他的資料
（法人/集保/融資），不過不要去影響到藏鋒投資資料庫那邊的東西」。

只動本機 data/ 底下的快取，**完全不碰 Google Drive 的藏鋒投資資料庫**。
清單來源與頁面排除同一份：selfbuilt.excluded_ids()（分類調整.xlsx「從頁面排除」欄）。

安全措施：
  - 預設只試跑（dry-run），列出會動哪些檔、幾筆。要實際動手加 --apply。
  - --apply 前一律先把會被改到的資料夾整份複製到 data/_備份_刪股前_<日期時間>/ 。
  - 不刪檔案：集保的單檔（_tdcc/web/<代號>.json）是搬到備份資料夾，不是 rm。
  - 冪等：重複執行不會有副作用，每日更新抓回來的也會再被清掉。

不動：_glacier（藏鋒選股站鏡像）、_etf（主動 ETF 持股，清掉會讓 ETF 的持股合計變掉）、
      _line、_mdj、_tpex、_probe。

用法：
    python src/prune_data.py            # 試跑
    python src/prune_data.py --apply    # 實際清理（會先備份）
    python src/prune_data.py --apply --quiet
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TOUCH_DIRS = ("_twse", "_margin", "_warrant", "_tdcc", "_fut")


def _excluded() -> set:
    import selfbuilt
    return set(selfbuilt.excluded_ids())


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _save(p: Path, o) -> None:
    p.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def plan(ex: set) -> dict:
    """回傳 {檔案: (類型, 要清掉的筆數)}；不改任何東西。"""
    out = {}
    for p in sorted((DATA / "_twse").glob("2*.json")):
        n = len(ex & set((_load(p).get("stocks") or {})))
        if n:
            out[p] = ("stocks", n)
    for p in sorted((DATA / "_margin").glob("2*.json")):
        n = len(ex & set((_load(p).get("stocks") or {})))
        if n:
            out[p] = ("stocks", n)
    for p in sorted((DATA / "_warrant").glob("2*.json")):
        n = len(ex & set(_load(p)))
        if n:
            out[p] = ("top", n)
    for name in ("tdcc.json", "sheet.json"):
        p = DATA / "_tdcc" / name
        if p.exists():
            n = len(ex & set(_load(p)))
            if n:
                out[p] = ("top", n)
    for p in sorted((DATA / "_fut").glob("2*.json")):
        n = len(ex & set((_load(p).get("s") or {})))
        if n:
            out[p] = ("fut", n)
    web = DATA / "_tdcc" / "web"
    if web.exists():
        for sid in sorted(ex):
            p = web / f"{sid}.json"
            if p.exists():
                out[p] = ("file", 1)
    return out


def main(argv: list) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    apply_ = "--apply" in argv
    quiet = "--quiet" in argv
    ex = _excluded()
    if not ex:
        if not quiet:
            print("  分類調整表沒有標記排除的股票，不需要清理。")
        return 0
    pl = plan(ex)
    if not pl:
        if not quiet:
            print(f"  排除 {len(ex)} 檔；本機快取裡已經沒有它們的資料。")
        return 0

    by_dir = {}
    for p, (kind, n) in pl.items():
        by_dir.setdefault(p.parent.name if kind != "file" else "_tdcc/web", [0, 0])
        k = p.parent.name if kind != "file" else "_tdcc/web"
        by_dir[k][0] += 1
        by_dir[k][1] += n
    print(f"  排除 {len(ex)} 檔，涉及 {len(pl)} 個快取檔：")
    for k, (files, recs) in sorted(by_dir.items()):
        print(f"    {k:<12} {files:>4} 檔　共 {recs} 筆")
    if not apply_:
        print("  （試跑，沒有改任何東西；實際清理請加 --apply）")
        return 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak = DATA / f"_備份_刪股前_{stamp}"
    for d in TOUCH_DIRS:
        src = DATA / d
        if src.exists():
            shutil.copytree(src, bak / d)
    print(f"  已備份到 {bak}")

    web_bak = bak / "_tdcc_web_moved"
    for p, (kind, n) in pl.items():
        if kind == "file":
            web_bak.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(web_bak / p.name))
            continue
        o = _load(p)
        if kind == "stocks":
            for sid in ex:
                o["stocks"].pop(sid, None)
        elif kind == "top":
            for sid in ex:
                o.pop(sid, None)
        elif kind == "fut":
            for sid in ex:
                o["s"].pop(sid, None)
        _save(p, o)
    print(f"  完成：{len(pl)} 個檔案已清掉 {len(ex)} 檔的資料。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
