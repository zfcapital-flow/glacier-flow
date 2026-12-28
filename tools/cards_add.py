# -*- coding: utf-8 -*-
"""把一張圖卡加進 data/_cards/index.json（圖卡產生端用）。

用法：python tools/cards_add.py 2026-12-28 c1545 /path/卡片.png --asof "12/28 收盤" --line "第一句" --line "第二句" [--line ...]
會：檢查台詞（句數 1～4、每句 ≤ 60 字、不含個股建議／買賣暗示／預測／選股站用語）→ 圖複製成 日期_時段.副檔名 → 寫進 index.json。
推上倉庫（data/_cards/）後，重建上架自動跑，約 3 分鐘網站才看得到。
"""
import argparse, json, re, shutil, sys
from pathlib import Path
D = Path(__file__).resolve().parent.parent / "data" / "_cards"
BAD = ["買進", "賣出", "加碼", "減碼", "進場", "出場", "停損", "停利", "目標價", "看好", "看壞", "建議", "推薦", "必漲", "必跌", "會漲", "會跌", "將上漲", "將下跌", "預期上", "強勢", "新高", "三線開花", "量大強漲", "新馬", "舊馬", "入選", "選股站"]
ap = argparse.ArgumentParser()
ap.add_argument("day"); ap.add_argument("slot"); ap.add_argument("img")
ap.add_argument("--line", action="append", default=[]); ap.add_argument("--asof", default="")
a = ap.parse_args()
idx = json.loads((D / "index.json").read_text(encoding="utf-8"))
if a.slot not in [s["id"] for s in idx["slots"]]: sys.exit("[中止] 沒有這個時段：" + a.slot)
if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.day): sys.exit("[中止] 日期格式要 YYYY-MM-DD")
if not 1 <= len(a.line) <= 4: sys.exit("[中止] 台詞要 1～4 句")
for t in a.line:
    if len(t) > 60: sys.exit("[中止] 台詞太長（>60 字）：" + t)
    for w in BAD:
        if w in t: sys.exit("[中止] 台詞含不可用字詞「%s」：%s" % (w, t))
src = Path(a.img)
if not src.exists(): sys.exit("[中止] 找不到圖：" + a.img)
name = "%s_%s%s" % (a.day, a.slot, src.suffix.lower())
shutil.copy(src, D / name)
idx["days"].setdefault(a.day, {})[a.slot] = {"img": name, "asof": a.asof, "lines": a.line}
(D / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("ok", name)
