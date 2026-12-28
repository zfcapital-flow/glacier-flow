# -*- coding: utf-8 -*-
"""把一則圖卡（一到多張圖＋台詞）加進 data/_cards/index.json（圖卡產生端／cards_publish.py 用）。

用法：python tools/cards_add.py 2026-12-28 c1545 --img /path/a.png [--img /path/b.png] --asof "12/28 收盤" --line "第一句" --line "第二句"
會：檢查台詞（句數 1～4、每句 ≤ 60 字、不含個股建議／買賣暗示／預測／選股站用語）→ 圖複製成 日期_時段_序號.副檔名 → 寫進 index.json。
推上倉庫（data/_cards/）後，重建上架自動跑，約 5 分鐘網站才看得到。
"""
import argparse, json, re, shutil, sys
from pathlib import Path
D = Path(__file__).resolve().parent.parent / "data" / "_cards"
BAD = ["買進", "賣出", "加碼", "減碼", "進場", "出場", "停損", "停利", "目標價", "看好", "看壞", "建議", "推薦", "必漲", "必跌", "會漲", "會跌", "將上漲", "將下跌", "預期上", "強勢", "新高", "三線開花", "量大強漲", "新馬", "舊馬", "入選", "選股站"]


def add_card(day, slot, imgs, lines, asof=""):
    idx = json.loads((D / "index.json").read_text(encoding="utf-8"))
    if slot not in [s["id"] for s in idx["slots"]]: raise SystemExit("[中止] 沒有這個時段：" + slot)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day): raise SystemExit("[中止] 日期格式要 YYYY-MM-DD")
    if not 1 <= len(lines) <= 4: raise SystemExit("[中止] 台詞要 1～4 句")
    if not imgs: raise SystemExit("[中止] 至少要一張圖")
    for t in lines:
        if len(t) > 60: raise SystemExit("[中止] 台詞太長（>60 字）：" + t)
        for w in BAD:
            if w in t: raise SystemExit("[中止] 台詞含不可用字詞「%s」：%s" % (w, t))
    names = []
    for i, f in enumerate(imgs, 1):
        src = Path(f)
        if not src.exists(): raise SystemExit("[中止] 找不到圖：" + str(f))
        names.append("%s_%s_%d%s" % (day, slot, i, src.suffix.lower()))
    for f, n in zip(imgs, names): shutil.copy(f, D / n)
    idx["days"].setdefault(day, {})[slot] = {"imgs": names, "asof": asof, "lines": list(lines)}
    (D / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return names


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("day"); ap.add_argument("slot")
    ap.add_argument("--img", action="append", default=[]); ap.add_argument("--line", action="append", default=[]); ap.add_argument("--asof", default="")
    a = ap.parse_args()
    print("ok", add_card(a.day, a.slot, a.img, a.line, a.asof))
