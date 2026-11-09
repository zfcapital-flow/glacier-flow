# -*- coding: utf-8 -*-
"""券商報告（LINE 機器人收的報告）整理成網站用的資料（2026-10-24 本機試做，B 方案）。

來源：Sheet「券商報告總表」（YOUR_BROKER_SHEET_ID）的「整理總表」分頁。
資料怎麼來（2026-10-24 使用者：跟 AI 報告索引一起抓）：
  每日流程呼叫 drive_reports.py，它向同一支「報告索引」GAS 多要一次 {"what": "broker"}，
  GAS 現場讀整理總表回傳 → data/_broker/sheet.json → 這支整理成 reports.json。
  GAS 還沒更新（舊版不認得 what）時沿用上一次；手動匯出的 data/_broker/總表.xlsx 只在沒有 sheet.json 時用。

整理總表欄位（0 起算）：
  1 報告日期  3 類型（只收「企業」）  4 股號 / 主題（"2408 南亞科"）  5 來源（券商）
  7 摘要  9 FileId（PDF）  13 評等（買進／中立／賣出／未評等）  14 評等原文  15 評等動作
  16 目標價  17 前次目標價  18 報告時股價

清理（2026-10-24 抓樣本時看到的問題）：
  - 同一檔、同一天、同一券商出現兩列 → 留欄位比較齊的那一列（群益 10/13 南亞科）
  - 目標價抓錯：報告時股價跟當天實際收盤差超過 35% → 這份的目標價、前值、股價都不用（矽格 群益 10/07 寫 4,000）；
    沒有實際收盤可比的，目標價 ÷ 目前收盤 超出 0.3～4 倍也不用
  - 前次目標價跟目標價差 3 倍以上 → 前值不用
  - 評等、目標價、摘要全空的列不收

輸出 data/_broker/reports.json：
  {"asof": 來源檔時間, "s": {代號: [[日期, 券商, 評等, 評等原文, 動作, 目標價, 前值, 摘要, FileId], ...]}}  新到舊

  python src/broker_reports.py            # 重新整理（有 sheet.json 讀它，沒有讀 總表.xlsx）
"""
from __future__ import annotations

import io
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "data" / "_broker"
SRC = BASE / "總表.xlsx"
SHEET = BASE / "sheet.json"          # drive_reports.py 從 GAS 拿回來的整理總表（企業列）
OUT = BASE / "reports.json"
OHLC = ROOT / "data" / "_ohlc"

PX_TOL = 0.35          # 報告時股價 vs 實際收盤 容許差距
TP_RANGE = (0.3, 4.0)  # 沒實際收盤可比時：目標價 ÷ 目前收盤 的合理範圍
PREV_X = 3.0           # 前值 vs 目標價 超過幾倍就不信


def log(m):
    try:
        print(m, flush=True)
    except UnicodeEncodeError:                                 # 排程的主控台是 cp950
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(m.encode(enc, "replace").decode(enc), flush=True)


def _num(v):
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def _txt(v):
    s = "" if v is None else str(v).strip()
    return "" if s in ("None", "null", "NULL") else s


def _closes():
    """{日期: {代號: 收盤}}，給「報告時股價」對帳用。"""
    out = {}
    for f in sorted(OHLC.glob("20??-??-??.json")):
        try:
            out[f.stem] = {k: v[3] for k, v in json.loads(f.read_text(encoding="utf-8")).items()}
        except Exception:                                      # noqa: BLE001
            pass
    return out


def _close_near(cl, days, sid, d):
    """報告日（含）往前 7 天內最近一個有收盤的交易日。報告多半寫前一天收盤。"""
    dd = date.fromisoformat(d)
    for k in range(0, 8):
        x = (dd - timedelta(days=k)).isoformat()
        if x in cl and sid in cl[x]:
            return cl[x][sid]
    return None


def _rows_xlsx(src: Path):
    import openpyxl
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    return wb["整理總表"].iter_rows(values_only=True), datetime.fromtimestamp(src.stat().st_mtime).strftime("%Y-%m-%d %H:%M")


def _date(v):
    if isinstance(v, datetime):
        return v.date().isoformat()
    s = _txt(v)[:10]
    return s if len(s) == 10 and s[4] == "-" else None


def build(rows=None, asof: str = "") -> dict:
    """rows：整理總表的列（第 0 列是表頭）。沒給就讀 sheet.json，再沒有讀 總表.xlsx。"""
    if rows is None:
        if SHEET.exists():
            j = json.loads(SHEET.read_text(encoding="utf-8"))
            rows, asof = [None] + j["rows"], j.get("built", "")
        else:
            rows, asof = _rows_xlsx(SRC)
    cl = _closes()
    days = sorted(cl)
    last = cl[days[-1]] if days else {}
    best, n_raw, n_tp_bad, n_prev_bad = {}, 0, 0, 0
    for i, r in enumerate(rows):
        if i == 0 or not r or len(r) < 19 or _txt(r[3]) != "企業":
            continue
        head = _txt(r[4]).split(" ")[0]
        if not (len(head) == 4 and head.isdigit()):
            continue                                           # 只收台股一般股票（美股、興櫃另議）
        d = _date(r[1]) or _date(r[0])
        if not d:
            continue
        n_raw += 1
        broker, summ, fid = _txt(r[5]) or "其他", _txt(r[7]), _txt(r[9])
        rating, raw, act = _txt(r[13]), _txt(r[14]), _txt(r[15])
        act = {"調高": "調升"}.get(act, act)
        tp, prev, px = _num(r[16]), _num(r[17]), _num(r[18])
        if tp:
            real = _close_near(cl, days, head, d)
            bad = False
            if real and px:
                bad = abs(px / real - 1) > PX_TOL
            elif real:
                bad = not (TP_RANGE[0] <= tp / real <= TP_RANGE[1])
            elif last.get(head):
                bad = not (TP_RANGE[0] <= tp / last[head] <= TP_RANGE[1])
            if bad:
                n_tp_bad += 1
                tp = prev = None
        if tp and prev and max(tp, prev) / min(tp, prev) > PREV_X:
            n_prev_bad += 1
            prev = None
        if not (summ or rating or tp):
            continue
        rec = [d, broker, rating, raw, act, tp, prev, summ, fid]
        key = (head, d, broker)
        score = sum(1 for x in rec[2:7] if x) * 1000 + len(summ)
        if key not in best or score > best[key][0]:
            best[key] = (score, rec)
    s = {}
    for (sid, _, _), (_, rec) in best.items():
        s.setdefault(sid, []).append(rec)
    for v in s.values():
        v.sort(key=lambda x: x[0], reverse=True)
    n = sum(len(v) for v in s.values())
    log(f"券商報告：整理總表台股企業 {n_raw} 列 → {n} 份（去重 {n_raw - n}）、{len(s)} 檔；"
        f"目標價不採用 {n_tp_bad} 份、前值不採用 {n_prev_bad} 份")
    return {"asof": asof, "s": s}


def save(out: dict) -> None:
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"  → {OUT.relative_to(ROOT)}（{OUT.stat().st_size / 1024:.0f} KB）")


def main(argv=None) -> int:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    if not (SHEET.exists() or SRC.exists()):
        log(f"找不到 {SHEET.name} 也找不到 {SRC.name}")
        return 1
    save(build())
    return 0


if __name__ == "__main__":
    sys.exit(main())
