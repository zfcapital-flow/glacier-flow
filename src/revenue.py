# -*- coding: utf-8 -*-
"""月營收（「接到單」）——公開資訊觀測站 每月營業收入彙總表。

使用者最早的問題有兩半：資金進場（法人在買）跟**接到單**（營收在長）。
前一半是每日的法人與選股站，這支補後一半：每個月 1~10 日各公司公布上個月營收。

── 來源 ───────────────────────────────────────────────────
  https://mopsov.twse.com.tw/nas/t21/sii/t21sc03_<民國年>_<月>_0.html   上市
  https://mopsov.twse.com.tw/nas/t21/otc/t21sc03_<民國年>_<月>_0.html   上櫃
  結尾 _0 是國內公司、_1 是外國公司（KY 股，例如 3661 世芯-KY、6415 矽力*-KY），兩頁都要抓。
  （2026-12-05 使用者發現世芯沒有月營收：原本只抓 _0，KY 股整串漏掉。）
  一頁就是全市場（依產業分表），欄位：代號、名稱、當月、上月、去年當月、
  上月增減%、去年同月增減%、當月累計、去年累計、累計增減%、備註。單位千元，Big5。
  （openapi.twse.com.tw 的 t187ap05_L 只有最新一個月、只有上市，所以不用它。）

── 存法 ───────────────────────────────────────────────────
  data/_rev/<YYYY-MM>.json  →  {代號: [名稱, 當月營收(千元), 月增%, 年增%]}
  已抓過的月份不重抓；**最新那個月在每月 1~15 日會重抓**——那段時間各公司陸續公布，
  早上抓到的只是一部分。觀測站有封鎖門檻，請求之間固定間隔 GAP 秒。

  python src/revenue.py              # 補齊近 BACK 個月、更新最新月
  python src/revenue.py --back 13    # 只補近 13 個月
"""
from __future__ import annotations

import html
import json
import re
import ssl
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "_rev"
URL = "https://mopsov.twse.com.tw/nas/t21/{mk}/t21sc03_{roc}_{m}_{k}.html"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0"}
BACK = 37            # 3 年新高要 36 個月＋當月
GAP = 3.0
TIMEOUT = 60


def log(m: str) -> None:
    print(m, flush=True)


def _ctx():
    # 觀測站的憑證缺 Subject Key Identifier，Python 3.13+ 的 VERIFY_X509_STRICT 會拒絕；
    # 跟 twse.py 一樣只關這一項，憑證與主機名照樣驗證。
    c = ssl.create_default_context()
    c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return c


CTX = _ctx()


def num(s: str):
    s = (s or "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def fetch_month(y: int, m: int) -> dict | None:
    """一個月的上市＋上櫃（國內 _0＋外國 _1）。任一頁抓不到回 None（不要存半份）。"""
    out = {}
    for mk, k in (("sii", 0), ("sii", 1), ("otc", 0), ("otc", 1)):
        u = URL.format(mk=mk, roc=y - 1911, m=m, k=k)
        raw = None
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers=UA),
                                            timeout=TIMEOUT, context=CTX) as r:
                    raw = r.read()
                break
            except Exception as e:                             # noqa: BLE001
                if attempt == 3:
                    log(f"    {y}-{m:02d} {mk}_{k} 下載失敗：{type(e).__name__}")
                    return None
                time.sleep(2 ** attempt)
        t = raw.decode("cp950", errors="replace")
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
            cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                     for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)]
            if len(cells) < 7 or not re.fullmatch(r"\d{4}", cells[0]):
                continue
            rev = num(cells[2])
            if rev is None:
                continue
            out[cells[0]] = [cells[1], rev, num(cells[5]), num(cells[6])]
        time.sleep(GAP)
    return out


def months_back(n: int, today: date | None = None) -> list[tuple[int, int]]:
    """最新可能有資料的月份（上個月）往回 n 個月，舊到新。"""
    t = today or date.today()
    y, m = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
    out = []
    for _ in range(n):
        out.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    back = BACK
    if "--back" in argv:
        back = int(argv[argv.index("--back") + 1])
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()
    ms = months_back(back, today)
    latest = ms[-1]
    todo = []
    for y, m in ms:
        f = DATA_DIR / f"{y}-{m:02d}.json"
        if not f.exists() or ((y, m) == latest and today.day <= 15):
            todo.append((y, m))
    log(f"月營收：近 {back} 個月（{ms[0][0]}-{ms[0][1]:02d} ~ {latest[0]}-{latest[1]:02d}），"
        f"要抓 {len(todo)} 個月（間隔 {GAP} 秒）")
    ok = 0
    for y, m in todo:
        d = fetch_month(y, m)
        if d is None:
            continue
        if not d and (y, m) == latest:
            log(f"  {y}-{m:02d}：還沒有公司公布，略過")
            continue
        (DATA_DIR / f"{y}-{m:02d}.json").write_text(
            json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        ok += 1
        log(f"  {y}-{m:02d}：{len(d)} 家")
    log(f"完成：{ok}/{len(todo)} 個月")
    return 0


if __name__ == "__main__":
    sys.exit(main())
