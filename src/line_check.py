# -*- coding: utf-8 -*-
"""今天的 LINE 自動推播有沒有送出去？

看三樣東西：
  data/_line/sent.json     推播成功的記錄（GAS 回 ok 才會寫）→ 這是「LINE 真的收下了」
  data/_line/watch.json    盯盤跑過每日更新的時間
  data/_line/watch_<日期>.log  盯盤實際跑每日更新的輸出（失敗原因在這裡）
  data/_probe/log.csv      各資料來源當天第一次就緒的時間（對照「為什麼還沒送」）

輸出同時存成 data/_line/check_<日期>.txt。排程跑它時看檔案就好。

  python src/line_check.py            # 檢查今天
  python src/line_check.py 2026-10-14 # 檢查指定日期
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import date, datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "data"
LINE = BASE / "_line"


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    d = argv[0] if argv else date.today().isoformat()
    out = [f"LINE 自動推播檢查　{d}　（檢查時間 {datetime.now():%H:%M}）", ""]

    def load(p):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:                                      # noqa: BLE001
            return {}

    sent = load(LINE / "sent.json").get(d, {})
    watch = load(LINE / "watch.json").get(d, {})
    names = {"signal": "🔔 今日訊號", "flow": "💰 資金流向", "all": "合併一則", "complete": "（舊版合併）"}
    out.append("【推播結果】（LINE 回 ok 才會記錄）")
    if sent:
        for k, v in sent.items():
            out.append(f"  已送出　{names.get(k, k)}　{v}")
    else:
        out.append("  今天還沒有任何一則送出。")
    for k in ("signal", "flow"):
        if k not in sent and "complete" not in sent and "all" not in sent:
            out.append(f"  未送出　{names[k]}")

    out.append("")
    out.append("【盯盤】")
    out.append(f"  訊號觸發　{watch.get('sig', '—')}　資金觸發　{watch.get('flow', '—')}")

    probe = {}
    p = BASE / "_probe" / "log.csv"
    if p.exists():
        for r in csv.DictReader(p.open(encoding="utf-8-sig")):
            if r["交易日"] == d and r["已就緒"] == "1" and r["來源"] not in probe:
                probe[r["來源"]] = r["時間"][11:16]
    out.append("")
    out.append("【資料來源第一次就緒】（探測每 10 分鐘一次，實際可能早最多 10 分鐘）")
    for k in ("上市收盤價", "上櫃法人", "藏鋒選股", "上市法人", "融資融券", "主動ETF 981A", "主動ETF 403A"):
        out.append(f"  {k:<10} {probe.get(k, '—')}")

    lg = LINE / f"watch_{d}.log"
    out.append("")
    if lg.exists():
        lines = lg.read_text(encoding="utf-8", errors="replace").splitlines()
        err = [x for x in lines if any(w in x for w in ("失敗", "Traceback", "Error", "錯誤", "[注意]", "[警告]"))]
        out.append(f"【盯盤 log】共 {len(lines)} 行，異常相關 {len(err)} 行")
        for x in err[-8:]:
            out.append("  " + x.strip()[:140])
    else:
        out.append("【盯盤 log】今天沒有（代表盯盤沒有觸發過每日更新）")

    txt = chr(10).join(out)
    print(txt)
    try:
        (LINE / f"check_{d}.txt").write_text(txt + chr(10), encoding="utf-8")
    except Exception:                                          # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
