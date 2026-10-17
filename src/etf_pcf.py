# -*- coding: utf-8 -*-
"""主動式 ETF 的每日持股（PCF 申購買回清單）。

**為什麼這個資料值得抓。** 主動式 ETF 依法每個交易日收盤後要揭露完整持股，
所以「今天買了什麼、賣了什麼」是公開的——那是一位主動經理人的實際動作，
不是推估。跟三大法人買賣超不同：法人買超是整個市場所有外資／投信的合計，
看不出是誰在買；PCF 看得到單一一檔基金的完整部位與逐日變化。

目前收：
  00981A 主動統一台股增長　fundCode 49YTW
  00403A 主動統一升級50　　fundCode 63YTW
兩檔都是統一投信，所以同一個 API。

── 日期的語意（2026-10-13 搞清楚的，之前一直弄錯）──────────
PCF 裡有三個日期：

    TranDate   持股的日期（收盤後的部位）
    EditTime   發布時間，約 16:30
    PostDate   申購買回的「生效日」＝下一個交易日

**API 的 date 參數對應的是 PostDate，不是 TranDate。**
查 date=10/12 拿到的是 10/08 收盤的持股（10/08 16:32 發布、給 10/12 用）。
以前快取檔名直接用 date，於是畫面上標「10/12」的其實是 10/08 的部位，
而 10/12 收盤後 16:32 就已經發布的新資料要等到隔天收盤後才會被抓到——
慢了一整個交易日。

現在：檔名一律用 **TranDate**（持股真正的日期），並且每次先用
`specificDate=false` 拿「最新一份」，不必等下一個交易日的日期出現。

── API ───────────────────────────────────────────────
  POST https://www.ezmoney.com.tw/ETF/Transaction/GetPCF
  {"fundCode":"49YTW","date":"115/10/13","specificDate":false}

date 是民國年，而且要帶 cookie（先 GET 一次 /ETF/Transaction/PCF）。
specificDate=true 帶休市日會回空；false 則一律回最新一份。

回應的欄位型態**在兩種模式下不同**：specificDate=true 時日期是 ISO 字串
（"2026-10-08T16:32:27"）；false 時是 "/Date(1791793967000)/"（毫秒時間戳）。
parse_dt() 兩種都吃。

輸出：data/_etf/<fundCode>/<TranDate>.json  {股號: [股名, 張數, 權重%]}
      data/_etf/<fundCode>/_pub.json        {TranDate: "HH:MM:SS"}  發布時間
"""
from __future__ import annotations

import http.cookiejar
import json
import re
import ssl
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse                                     # noqa: E402  借它的交易日清單

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "_etf"
API = "https://www.ezmoney.com.tw/ETF/Transaction/GetPCF"
PAGE = "https://www.ezmoney.com.tw/ETF/Transaction/PCF"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
GAP = 0.8
TW = timezone(timedelta(hours=8))

FUNDS = {
    "49YTW": ("00981A", "主動統一台股增長"),
    "63YTW": ("00403A", "主動統一升級50"),
}

_OP = None


def opener():
    """帶 cookie 的 opener。**一定要先 GET 頁面**，否則 POST 會 307 導回自己。"""
    global _OP
    if _OP is not None:
        return _OP
    c = ssl.create_default_context()
    c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    cj = http.cookiejar.CookieJar()
    _OP = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj),
                                      urllib.request.HTTPSHandler(context=c))
    _OP.addheaders = [("User-Agent", UA)]
    _OP.open(PAGE, timeout=40).read()
    return _OP


def roc(d: str) -> str:
    """2026-10-12 -> 115/10/12"""
    y, m, dd = d.split("-")
    return f"{int(y) - 1911}/{m}/{dd}"


def parse_dt(v) -> datetime | None:
    """兩種格式：'2026-10-08T16:32:27' 或 '/Date(1791793967000)/'。回台灣時間。"""
    if not v:
        return None
    s = str(v)
    m = re.match(r"/Date\((-?\d+)", s)
    if m:
        return datetime.fromtimestamp(int(m.group(1)) / 1000, TW)
    try:
        return datetime.fromisoformat(s[:19]).replace(tzinfo=TW)
    except ValueError:
        return None


def call(fund: str, d: str, specific: bool) -> dict:
    body = json.dumps({"fundCode": fund, "date": roc(d), "specificDate": specific}).encode()
    req = urllib.request.Request(API, data=body, headers={
        "User-Agent": UA, "Content-Type": "application/json; charset=utf-8",
        "Referer": PAGE, "X-Requested-With": "XMLHttpRequest"})
    return json.load(opener().open(req, timeout=40))


def num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def holdings(j: dict):
    """從回應取出 (持股日 TranDate 字串, 發布時間 datetime, {股號: [股名, 張, 權重]})。
    沒有股票持股時回 None。"""
    for a in j.get("asset") or []:
        if a.get("AssetCode") != "ST":
            continue
        det = a.get("Details") or []
        if not det:
            return None
        out = {}
        for x in det:
            sid = (x.get("DetailCode") or "").strip()
            if not sid.isdigit():
                continue
            # Share 是股數，換算成張（1 張＝1000 股）。
            # **數值欄位一律轉型。** specificDate=false（最新一份）時 NavRate、
            # Share 回的是字串（"10.3"），true 時是數字——不轉的話後面
            # round() 直接丟 TypeError，整份成品建不出來。
            out[sid] = [(x.get("DetailName") or "").strip(),
                        round(num(x.get("Share")) / 1000),
                        num(x.get("NavRate"))]
        t = parse_dt(det[0].get("TranDate"))
        e = parse_dt(det[0].get("EditTime"))
        if not out or t is None:
            return None
        return t.date().isoformat(), e, out
    return None


def path(fund: str, d: str) -> Path:
    return DATA_DIR / fund / f"{d}.json"


def _pub(fund: str) -> dict:
    p = DATA_DIR / fund / "_pub.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(fund: str, tran: str, edit, rec: dict) -> bool:
    """寫入一份持股。回傳是不是新的。"""
    p = path(fund, tran)
    new = not p.exists()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if edit is not None:
        pub = _pub(fund)
        pub[tran] = edit.strftime("%Y-%m-%d %H:%M:%S")
        (DATA_DIR / fund / "_pub.json").write_text(
            json.dumps(pub, ensure_ascii=False, indent=0), encoding="utf-8")
    return new


def latest(fund: str):
    """最新一份（specificDate=false，日期參數隨便給——它一律回最新）。"""
    h = holdings(call(fund, date.today().isoformat(), False))
    return h


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    back = 12
    for i, a in enumerate(argv):
        if a.startswith("--back"):
            back = int(a.split("=")[-1] if "=" in a else argv[i + 1])
    # 回補要用「生效日」去查：想拿持股日 T，要查 T 的下一個交易日。
    tdays = twse.available()
    cand = tdays[-back:]
    print(f"主動 ETF 持股：{len(FUNDS)} 檔")
    for fund, (code, name) in FUNDS.items():
        new = 0
        # 1. 先拿最新一份——這是「最早能看到」的那一份，不依賴任何日期清單。
        try:
            h = latest(fund)
        except Exception as e:
            h = None
            print(f"    [失敗] {code} 最新：{str(e)[:60]}")
        if h:
            tran, edit, rec = h
            if save(fund, tran, edit, rec):
                new += 1
            tag = edit.strftime("%H:%M") if edit else "?"
            print(f"  {code} 最新持股日 {tran}（{tag} 發布）　{len(rec)} 檔")
        # 2. 回補：用各交易日當生效日查，拿到的是它前一個交易日的持股。
        for d in cand:
            try:
                got = holdings(call(fund, d, True))
            except Exception as e:
                print(f"    [失敗] {code} {d}：{str(e)[:50]}")
                continue
            time.sleep(GAP)
            if not got:
                continue
            tran, edit, rec = got
            if path(fund, tran).exists() and tran in _pub(fund):
                continue
            if save(fund, tran, edit, rec):
                new += 1
        n = len(list((DATA_DIR / fund).glob("2*.json")))
        print(f"  {code} {name}　共 {n} 天（本次新增 {new}）")


if __name__ == "__main__":
    main()
