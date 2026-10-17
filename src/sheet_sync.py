# -*- coding: utf-8 -*-
"""從 Google Sheet 的「發布到網路」CSV 同步「我的族群」。

來源是「每日投資組合觀測輪動表 · 輪動總表」分頁發布出來的 CSV。
**不需要任何授權**——發布過的分頁是公開可讀的網址，所以本機排程直接抓得到，
不用 OAuth、不用服務帳號、不用把金鑰放在這台電腦上。

CSV 長這樣（三種列交替出現）：

    散熱,,,,,                                       <- 族群標題：只有第一欄有字
    量大強漲,強勢新高,三線開花,股票代號,企業名稱,產業類別   <- 欄位列
    ,2026-07-23,2026-08-12,3653,健策, 精密加工與均熱技術  <- 成員
    ...
    IP / IC 設計,,,,,                                <- 下一個族群

我們只取「股票代號 / 企業名稱 / 產業類別」三欄。三個日期欄不取——
那是 GAS 自己算的進榜日，工具會從選股站原始紀錄重算（而且算法不同：
工具按條件類型分別切波）。兩邊各算各的，不要互相污染。

── 兩層架構 ───────────────────────────────────────────
groups.json 裡每一組都有 `_來源`：

  sheet  Sheet 維護的，**每次同步整批取代**
  built  上網查證後寫死的，Sheet 沒有，同步完全不碰

沒有這個區分的話，同步會把查證過的族群洗掉。
"""
from __future__ import annotations

import csv
import io
import json
import ssl
import urllib.request
from collections import OrderedDict
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
GROUPS = DATA_DIR / "groups.json"
SOURCE = DATA_DIR / "sheet_source.json"      # {"csv_url": "..."}；不存在就不同步

TIMEOUT = 40
HDR_CODE = "股票代號"


def log(m: str) -> None:
    print(m)


def _ssl_ctx():
    # 與 twse.py 同一套：只放寬 X509 嚴格旗標，驗證本身照常。
    c = ssl.create_default_context()
    c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return c


def csv_url() -> str | None:
    try:
        return json.loads(SOURCE.read_text(encoding="utf-8")).get("csv_url") or None
    except Exception:
        return None


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_ctx()) as r:
        # utf-8-sig：Google 發布的 CSV 帶 BOM，不吃掉的話第一個族群名會多一個 ﻿，
        # 跟既有的註記對不起來（名字看起來一樣，字串比對卻不相等）。
        return r.read().decode("utf-8-sig")


def parse(text: str) -> list:
    """CSV -> [{'name':…, 'members':[[代號,股名],…], 'sub':{代號:產業類別}}]"""
    out, cur = [], None
    for row in csv.reader(io.StringIO(text)):
        if not row:
            continue
        cells = [(c or "").strip() for c in row]
        head = cells[0]
        rest = [c for c in cells[1:] if c]
        if head and not rest:                     # 族群標題列
            cur = {"name": head, "members": [], "sub": OrderedDict()}
            out.append(cur)
            continue
        if cur is None:
            continue
        if len(cells) > 3 and cells[3] == HDR_CODE:   # 欄位列
            continue
        if len(cells) < 5:
            continue
        code, name = cells[3], cells[4]
        if not code or not name:
            continue
        cur["members"].append([code, name])
        if len(cells) > 5 and cells[5]:
            cur["sub"][code] = cells[5]
    return [g for g in out if g["members"]]


def sync(url: str | None = None) -> bool:
    """回傳是否真的寫入。任何疑慮都不寫——保留舊的比寫壞的好。"""
    url = url or csv_url()
    if not url:
        log("  沒有 data/sheet_source.json，略過 Sheet 同步。")
        return False

    try:
        parsed = parse(fetch(url))
    except Exception as e:
        log(f"  [注意] Sheet 同步失敗（{e}），沿用現有名單。")
        return False

    g = json.loads(GROUPS.read_text(encoding="utf-8"), object_pairs_hook=OrderedDict)
    old = {x["name"]: x for x in g["groups"]}
    old_sheet = [x for x in g["groups"] if x.get("_來源") == "sheet"]

    # 防護：Sheet 改到一半抓下來會是殘缺的。少於原本的七成就當作沒抓到——
    # 這跟 twse.py 的「法人資料沒出齊就不寫快取」是同一個判斷：
    # 把上游未就緒寫進檔案，之後看不出哪裡不對，只會覺得「族群怎麼變少了」。
    if old_sheet and len(parsed) < len(old_sheet) * 0.7:
        log(f"  [注意] Sheet 只解析出 {len(parsed)} 組，原本有 {len(old_sheet)} 組，"
            f"疑似讀到編輯中的狀態 —— **不寫入**，沿用現有名單。")
        return False
    if not parsed:
        log("  [注意] Sheet 解析不到任何族群，沿用現有名單。")
        return False

    out = []
    for p in parsed:
        d = OrderedDict([("name", p["name"]), ("_來源", "sheet")])
        prev = old.get(p["name"])
        if prev:        # 保留手寫的註記（黏著度、查證紀錄…），它們不在 Sheet 裡
            for k, v in prev.items():
                if k.startswith("_") and k not in ("_來源", "_細分類"):
                    d[k] = v
        if p["sub"]:
            d["_細分類"] = p["sub"]
        d["members"] = p["members"]
        out.append(d)

    built = [x for x in g["groups"] if x.get("_來源") != "sheet"]
    g["groups"] = out + built

    from datetime import date
    g["_同步日期"] = date.today().isoformat()
    g["_同步方式"] = "自動（Sheet 發布的 CSV，每日隨 daily.py 執行）"

    GROUPS.write_text(json.dumps(g, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    n = sum(len(x["members"]) for x in out)
    log(f"  Sheet 同步完成：{len(out)} 組 / {n} 檔（另有 built 層 {len(built)} 組未動）")
    return True


def main(argv=None) -> None:
    import sys
    argv = sys.argv[1:] if argv is None else argv
    sync(argv[0] if argv else None)


if __name__ == "__main__":
    main()
