# -*- coding: utf-8 -*-
"""股票期貨每日成交量，按標的股票加總。

來源：期交所
  商品清單  https://www.taifex.com.tw/cht/2/stockLists
            「股票期貨、選擇權商品代碼」→ 標的證券代號、每口股數
  每日行情  https://www.taifex.com.tw/cht/3/dlFutDataDown（POST，CSV，Big5）
            一次可下載一段日期、全部契約

── 怎麼把期貨對回股票 ──────────────────────────────────
行情裡的契約代碼是「商品代碼 + F」：CDF ＝ CD（台積電）的標準型期貨，
QFF ＝ QF（台積電）的小型期貨。清單頁的第一欄就是商品代碼，後面有標的與每口股數。

── 為什麼換算成「約當張數」 ──────────────────────────
標準型一口 2,000 股（2 張），小型一口 100 股（0.1 張），同一檔股票的
口數不能直接相加；換成約當張數（口數 × 每口股數 ÷ 1,000）之後，
才跟現股的成交量（張）放在同一個單位上比。

只收：
  • 一般交易時段（盤後另算，這裡不收）
  • 單一到期月份（月份欄含「/」的是價差單，排除；週別契約不收）
  • 標的是 4 碼股票或 ETF 的契約

指數期貨（TX 台指、MTX 小台、TMF 微台）另外存口數，畫面上只當一行摘要。

輸出：data/_fut/<日期>.json
      {"s": {標的代號: [約當張, 標準口, 小型口]}, "i": {"TX": 口, "MTX": 口, "TMF": 口}}
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse                                                   # noqa: E402

BASE = Path(__file__).resolve().parent.parent / "data"
OUT = BASE / "_fut"
LIST_URL = "https://www.taifex.com.tw/cht/2/stockLists"
DL_URL = "https://www.taifex.com.tw/cht/3/dlFutDataDown"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0"
IDX = ("TX", "MTX", "TMF")


def _fetch(url: str, data: dict | None = None) -> bytes:
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
    last = None
    for i in range(4):
        try:
            return urllib.request.urlopen(req, timeout=60).read()
        except Exception as e:                    # noqa: BLE001
            last = e
            time.sleep(2 + i * 2)
    raise last


def contract_map() -> dict:
    """{契約代碼(如 CDF): (標的代號, 每口股數, 標的簡稱)}"""
    p = OUT / "_contracts.json"
    if p.exists():
        cached = json.loads(p.read_text(encoding="utf-8"))
        if cached and len(next(iter(cached.values()))) >= 3:     # 舊版沒有簡稱
            return cached
    html = _fetch(LIST_URL).decode("utf-8", "replace")
    out = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        c = [re.sub(r"<[^>]+>", "", x).strip()
             for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        if len(c) < 12 or not c[4].startswith("●"):       # 不是股票期貨標的
            continue
        try:
            shares = int(c[11].replace(",", ""))
        except ValueError:
            continue
        out[c[0] + "F"] = (c[2], shares, c[3])
    if not out:
        raise RuntimeError("商品清單解析不到任何契約（頁面改版？）")
    OUT.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def download(d0: str, d1: str) -> dict:
    """{日期: {"s":…, "i":…}}。d0、d1 為 YYYY-MM-DD，區間不要超過一個月。"""
    cm = contract_map()
    raw = _fetch(DL_URL, {"down_type": "1", "commodity_id": "all",
                          "queryStartDate": d0.replace("-", "/"),
                          "queryEndDate": d1.replace("-", "/")})
    txt = raw.decode("big5", "replace")
    days = {}
    names = {}
    for r in csv.DictReader(io.StringIO(txt)):
        d = (r.get("交易日期") or "").strip().replace("/", "-")
        if not d or (r.get("交易時段") or "").strip() != "一般":
            continue
        mon = (r.get("到期月份(週別)") or "").strip()
        if "/" in mon or not mon.isdigit() or len(mon) != 6:
            continue                                      # 價差單、週契約
        try:
            v = int((r.get("成交量") or "0").replace(",", "") or 0)
        except ValueError:
            continue
        if v <= 0:
            continue
        c = (r.get("契約") or "").strip()
        rec = days.setdefault(d, {"s": {}, "i": {}})
        if c in IDX:
            rec["i"][c] = rec["i"].get(c, 0) + v
            continue
        m = cm.get(c)
        if not m:
            continue
        sid, sh = m[0], m[1]
        names[sid] = m[2] if len(m) > 2 else sid
        x = rec["s"].setdefault(sid, [0.0, 0, 0])
        x[0] += v * sh / 1000
        x[1 if sh >= 1000 else 2] += v
    for rec in days.values():
        for x in rec["s"].values():
            x[0] = round(x[0], 1)
    nm = BASE / "_fut" / "_names.json"
    old = json.loads(nm.read_text(encoding="utf-8")) if nm.exists() else {}
    old.update(names)
    nm.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    return days


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    back = 50
    for i, a in enumerate(argv):
        if a.startswith("--back"):
            back = int(a.split("=")[-1] if "=" in a else argv[i + 1])
    tdays = twse.available()[-back:]
    need = [d for d in tdays if not (OUT / f"{d}.json").exists()]
    print(f"股票期貨：{len(tdays)} 個交易日，需要抓 {len(need)} 天")
    OUT.mkdir(parents=True, exist_ok=True)
    # 以月為單位下載（期交所限制區間不能跨太久）
    months = sorted({d[:7] for d in need})
    for ym in months:
        ds = [d for d in need if d[:7] == ym]
        try:
            got = download(min(ds), max(ds))
        except Exception as e:                            # noqa: BLE001
            print(f"  [失敗] {ym}：{str(e)[:70]}")
            continue
        for d in ds:
            rec = got.get(d)
            if not rec or not rec["s"]:
                print(f"  {d}  沒有資料")
                continue
            (OUT / f"{d}.json").write_text(
                json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            top = max(rec["s"].items(), key=lambda kv: kv[1][0])
            print(f"  {d}  標的 {len(rec['s'])} 檔　最大 {top[0]} {top[1][0]:,.0f} 約當張")
        time.sleep(2)


if __name__ == "__main__":
    main()
