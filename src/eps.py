# -*- coding: utf-8 -*-
"""每股盈餘（EPS）——公開資訊觀測站 綜合損益表彙總表（2026-10-29 使用者：個股頁「價值面」要有 EPS、季 EPS）。

── 來源 ───────────────────────────────────────────────────
  POST https://mopsov.twse.com.tw/mops/web/ajax_t163sb04
       TYPEK=sii（上市）／otc（上櫃）、year=民國年、season=01～04
  一頁就是全市場（依行業別分好幾張表：一般業、銀行、證券、金控、保險、其他），
  每張表最後一欄「基本每股盈餘（元）」。**是年初累計到那一季**：Q2＝上半年、Q4＝全年。
  單季 EPS＝這季累計 − 上季累計（Q1 就是本身）。股本變動的季，相減會有一點誤差（業界一樣這樣算）。

── 存法 ───────────────────────────────────────────────────
  data/_eps/<YYYY>Q<n>.json  →  {代號: [EPS, 營收, 毛利, 營業費用, 營業利益, 稅前淨利, 歸屬母公司淨利, 本期淨利]}
    全部是年初累計；金額單位千元；沒有那一欄（金融業沒有毛利、營業費用）就是 null。
  2026-10-29 使用者：毛利率、營益率一併處理 → 同一份表就有，一起存（推銷／管理／研發三大費用彙總表沒有拆，要個別財報）。
  財報公布期限：Q1 5/15、Q2 8/14、Q3 11/14、Q4 隔年 3/31。季度結束後到「期限＋20 天」之間每次都重抓
  （陸續公布），過了就不再動。觀測站有封鎖門檻，請求之間固定間隔 GAP 秒。

  python src/eps.py               # 補齊 2021Q1 起、更新公布中的季度
  python src/eps.py --all         # 全部重抓（改了存的欄位時用）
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
from revenue import CTX, UA, log, num  # noqa: E402  同一個觀測站，憑證處理一樣

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "_eps"
URL = "https://mopsov.twse.com.tw/mops/web/ajax_t163sb04"
FIRST = (2021, 1)          # 跟月營收回補的起點一樣（歷年營收也是 2021 起）
GAP = 3.0
TIMEOUT = 90
DUE = {1: (5, 15), 2: (8, 14), 3: (11, 14), 4: (3, 31)}     # 公布期限（Q4 是隔年）
GRACE = 20                 # 期限過後再多抓幾天（補申報、更正）


def season_end(y: int, s: int) -> date:
    return date(y, 3 * s, 31 if s in (1, 4) else 30)


def due(y: int, s: int) -> date:
    m, d = DUE[s]
    return date(y + 1 if s == 4 else y, m, d)


# 欄名（照順序找第一個有的；各行業別的表欄名不同：一般業「營業收入」、金融「收入／淨收益」）
COLS = [("每股盈餘",),
        ("營業收入", "收益", "收入", "淨收益"),
        ("營業毛利（毛損）淨額", "營業毛利（毛損）"),
        ("營業費用",),
        ("營業利益（損失）",),
        ("稅前淨利（淨損）", "繼續營業單位稅前淨利（淨損）", "繼續營業單位稅前損益", "稅前損益"),
        ("淨利（淨損）歸屬於母公司業主",),
        # 2026-11-10 使用者：ROA、營業現金流對淨利比要用含非控制權益的本期淨利（加在最後，前面的欄位順序不動）
        ("本期淨利（淨損）", "本期稅後淨利（淨損）")]


def _pick(ths: list) -> list:
    out = []
    for names in COLS:
        k = None
        for nm in names:
            hit = [j for j, h in enumerate(ths) if (h == nm if nm != "每股盈餘" else nm in h)]
            if hit:
                k = hit[-1] if nm == "每股盈餘" else hit[0]
                break
        out.append(k)
    return out


def fetch_season(y: int, s: int) -> dict | None:
    """一季的上市＋上櫃 {代號: [EPS, 營收, 毛利, 營業費用, 營業利益, 稅前, 母公司淨利]}（累計）。任一邊抓不到回 None。"""
    out = {}
    for mk in ("sii", "otc"):
        body = urllib.parse.urlencode({"encodeURIComponent": 1, "step": 1, "firstin": 1, "off": 1, "isQuery": "Y",
                                       "TYPEK": mk, "year": str(y - 1911), "season": f"{s:02d}"}).encode()
        hdr = dict(UA, Referer="https://mopsov.twse.com.tw/mops/web/t163sb04")
        raw = None
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(urllib.request.Request(URL, data=body, headers=hdr),
                                            timeout=TIMEOUT, context=CTX) as r:
                    raw = r.read().decode("utf-8", errors="replace")
                break
            except Exception as e:                             # noqa: BLE001
                if attempt == 3:
                    log(f"    {y}Q{s} {mk} 下載失敗：{type(e).__name__}")
                    return None
                time.sleep(2 ** attempt * 3)
        if "查詢過於頻繁" in raw or "THE PAGE CANNOT BE ACCESSED" in raw.upper():
            log(f"    {y}Q{s} {mk}：觀測站擋了（查詢過於頻繁），這次先停")
            return None
        for tb in re.findall(r"<table[^>]*hasBorder[^>]*>(.*?)</table>", raw, flags=re.S | re.I):
            rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tb, flags=re.S | re.I)
            cols = None
            for tr in rows:
                ths = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                       for c in re.findall(r"<th[^>]*>(.*?)</th>", tr, flags=re.S | re.I)]
                if ths:
                    cols = _pick(ths)
                    continue
                if not cols or cols[0] is None:
                    continue
                tds = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                       for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)]
                if len(tds) <= cols[0] or not re.fullmatch(r"\d{4}", tds[0]):
                    continue
                v = [None if k is None or k >= len(tds) else num(tds[k]) for k in cols]
                if v[0] is not None:
                    out[tds[0]] = v
        time.sleep(GAP)
    return out


def seasons(today: date) -> list[tuple[int, int]]:
    """FIRST 起到「已經結束」的最後一季，舊到新。"""
    out, (y, s) = [], FIRST
    while season_end(y, s) < today:
        out.append((y, s))
        y, s = (y, s + 1) if s < 4 else (y + 1, 1)
    return out


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()
    todo = []
    for y, s in seasons(today):
        f = DATA_DIR / f"{y}Q{s}.json"
        if "--all" in argv or not f.exists() or today <= due(y, s) + timedelta(days=GRACE):
            todo.append((y, s))
    log(f"EPS：要抓 {len(todo)} 季（間隔 {GAP} 秒）")
    ok = 0
    for y, s in todo:
        d = fetch_season(y, s)
        if d is None:
            break                                              # 被擋或斷線：剩下的下次再補
        if not d:
            log(f"  {y}Q{s}：還沒有公司公布，略過")
            continue
        # 2026-12-01 使用者：12/1 晚上上櫃那邊回了空頁（沒被擋、也沒斷線），只剩上市的 1095 家把整季 1987 家蓋掉，上櫃公司近四季全空。
        # → 新抓到的併進舊檔：有抓到的公司更新，這次沒抓到的保留舊值，一季的家數只會變多不會變少。
        f = DATA_DIR / f"{y}Q{s}.json"
        old = {}
        if f.exists():
            try:
                old = json.loads(f.read_text(encoding="utf-8"))
            except Exception:                                  # noqa: BLE001
                old = {}
        kept = [c for c in old if c not in d]
        merged = dict(old)
        merged.update(d)
        f.write_text(json.dumps(merged, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        ok += 1
        log(f"  {y}Q{s}：{len(merged)} 家（這次抓到 {len(d)} 家" + (f"，{len(kept)} 家這次沒抓到、保留舊的）" if kept else "）"))
    log(f"完成：{ok}/{len(todo)} 季")
    return 0


if __name__ == "__main__":
    sys.exit(main())
