# -*- coding: utf-8 -*-
"""資產負債表、現金流量表（2026-11-10 使用者：個股頁基本資訊要有 ROA／ROE、營業現金流、營業現金流對淨利比、資產負債結構、負債比）。

── 來源（跟 eps.py 同一個觀測站，一頁就是全市場）──────────────────────────
  資產負債表彙總表  POST https://mopsov.twse.com.tw/mops/web/ajax_t163sb05   那一季季底的餘額
  現金流量表彙總表  POST https://mopsov.twse.com.tw/mops/web/ajax_t163sb20   **年初累計**（Q2＝上半年），單季＝相減
  TYPEK=sii（上市）／otc（上櫃）、year=民國年、season=01～04。依行業別分好幾張表（一般業、銀行、證券、金控、保險、其他），欄名不同。

── 存法（金額單位千元；沒有那一欄就是 null）───────────────────────────────
  data/_bs/<YYYY>Q<n>.json  →  {代號: [流動資產, 非流動資產, 資產總計, 流動負債, 非流動負債, 負債總計, 歸屬母公司權益, 權益總計]}
    銀行、保險的表沒有分流動／非流動 → 那四欄是 null（負債比照樣算得出來）。
  data/_cf/<YYYY>Q<n>.json  →  {代號: [營業活動淨現金流, 投資活動淨現金流, 籌資活動淨現金流]}（年初累計）

  資本支出、合約負債不在彙總表裡（要個別財報），這支不抓。

  python src/fin_more.py            # 補齊 2021Q1 起、更新公布中的季度
  python src/fin_more.py --all      # 全部重抓
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from revenue import CTX, UA, log, num  # noqa: E402
from eps import GAP, GRACE, TIMEOUT, due, seasons  # noqa: E402  公布期限、季別都跟 EPS 一樣

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://mopsov.twse.com.tw/mops/web/"

# 每張表：(端點, 存放資料夾, 欄位清單)。欄位清單每一項是「照順序找第一個有的欄名」
KINDS = {
    "bs": ("ajax_t163sb05", ROOT / "data" / "_bs", [
        ("流動資產",),
        ("非流動資產",),
        ("資產總計", "資產總額"),
        ("流動負債",),
        ("非流動負債",),
        ("負債總計", "負債總額"),
        ("歸屬於母公司業主之權益合計", "歸屬於母公司業主之權益"),
        ("權益總計", "權益總額"),
    ]),
    "cf": ("ajax_t163sb20", ROOT / "data" / "_cf", [
        ("營業活動之淨現金流入（流出）",),
        ("投資活動之淨現金流入（流出）",),
        ("籌資活動之淨現金流入（流出）",),
    ]),
}


def _pick(ths: list, cols: list) -> list:
    out = []
    for names in cols:
        k = None
        for nm in names:
            if nm in ths:
                k = ths.index(nm)
                break
        out.append(k)
    return out


def fetch_season(kind: str, y: int, s: int) -> dict | None:
    """一季的上市＋上櫃 {代號: [...]}。任一邊抓不到或被擋回 None。"""
    ep, _dir, cols = KINDS[kind]
    out = {}
    for mk in ("sii", "otc"):
        body = urllib.parse.urlencode({"encodeURIComponent": 1, "step": 1, "firstin": 1, "off": 1, "isQuery": "Y",
                                       "TYPEK": mk, "year": str(y - 1911), "season": f"{s:02d}"}).encode()
        hdr = dict(UA, Referer=BASE + ep.replace("ajax_", ""))
        raw = None
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(urllib.request.Request(BASE + ep, data=body, headers=hdr),
                                            timeout=TIMEOUT, context=CTX) as r:
                    raw = r.read().decode("utf-8", errors="replace")
                break
            except Exception as e:                             # noqa: BLE001
                if attempt == 3:
                    log(f"    {kind} {y}Q{s} {mk} 下載失敗：{type(e).__name__}")
                    return None
                time.sleep(2 ** attempt * 3)
        if "查詢過於頻繁" in raw or "THE PAGE CANNOT BE ACCESSED" in raw.upper():
            log(f"    {kind} {y}Q{s} {mk}：觀測站擋了（查詢過於頻繁），這次先停")
            return None
        for tb in re.findall(r"<table[^>]*hasBorder[^>]*>(.*?)</table>", raw, flags=re.S | re.I):
            pos = None
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, flags=re.S | re.I):
                ths = [html.unescape(re.sub(r"<[^>]+>|\s", "", c))
                       for c in re.findall(r"<th[^>]*>(.*?)</th>", tr, flags=re.S | re.I)]
                if ths:
                    pos = _pick(ths, cols)
                    continue
                if not pos:
                    continue
                tds = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                       for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)]
                if not tds or not re.fullmatch(r"\d{4}", tds[0]):
                    continue
                v = [None if k is None or k >= len(tds) else num(tds[k]) for k in pos]
                if any(x is not None for x in v):
                    out[tds[0]] = v
        time.sleep(GAP)
    return out


def update(kind: str, argv: list) -> int:
    _ep, d, _cols = KINDS[kind]
    d.mkdir(parents=True, exist_ok=True)
    today = date.today()
    todo = [(y, s) for y, s in seasons(today)
            if "--all" in argv or not (d / f"{y}Q{s}.json").exists() or today <= due(y, s) + timedelta(days=GRACE)]
    name = {"bs": "資產負債表", "cf": "現金流量表"}[kind]
    log(f"{name}：要抓 {len(todo)} 季（間隔 {GAP} 秒）")
    ok = 0
    for y, s in todo:
        r = fetch_season(kind, y, s)
        if r is None:
            return -1                                          # 被擋或斷線：剩下的下次再補，另一張表也先別抓
        if not r:
            log(f"  {y}Q{s}：還沒有公司公布，略過")
            continue
        (d / f"{y}Q{s}.json").write_text(json.dumps(r, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        ok += 1
        log(f"  {y}Q{s}：{len(r)} 家")
    return ok


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for kind in ("bs", "cf"):
        if update(kind, argv) < 0:
            break
    return 0


def load(kind: str) -> dict:
    """{'2025Q2': {代號: [...]}, ...}"""
    d = KINDS[kind][1]
    out = {}
    for f in sorted(d.glob("20??Q?.json")):
        try:
            out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        except Exception:                                      # noqa: BLE001
            pass
    return out


if __name__ == "__main__":
    sys.exit(main())
