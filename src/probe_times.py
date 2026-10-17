# -*- coding: utf-8 -*-
"""量測各資料來源「每天最早什麼時候拿得到」。

**為什麼要自己量。** 證交所與櫃買的回應沒有發布時間（沒有 Last-Modified，
資料本身也不帶時間戳），事後完全查不到；只有藏鋒選股站有 Last-Modified，
而且那是整個站最後一次部署的時間，不一定是第一次發布。唯一的辦法是
**盯著看**：定時探測，記下每個來源第一次出現的時間。

每次探測對 6 個來源各記一列：
    時間, 交易日, 來源, 筆數, 已就緒

「已就緒」不是「有回應」——證交所的法人資料會陸續出（2026-09-30 實測
17:00 只有 792 檔、缺台積電，17:42 才 1,880 檔），所以**筆數要跟門檻比**，
同時把每次的筆數都記下來，這樣連「半天份是從幾點開始長的」都看得到。

只讀取，不寫任何快取、不動 data/_twse。

  python src/probe_times.py            # 探測一次，附加到 log
  python src/probe_times.py --report   # 彙整：每天各來源第一次就緒的時間
"""
from __future__ import annotations

import csv
import json
import sys
import time
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twse                                           # noqa: E402

LOG = Path(__file__).resolve().parent.parent / "data" / "_probe" / "log.csv"
HEAD = ["時間", "交易日", "來源", "筆數", "已就緒"]

# 就緒門檻。依 2026-10 的實測筆數取約七成：
#   上市法人 T86  完整約 1,300（含 ETF 等）；半天份曾見 787
#   上櫃法人      完整約 900
#   上市收盤價    MI_INDEX 個股表約 1,000+
#   融資融券      上市約 1,000、上櫃約 700
#   藏鋒選股站    近一個月每天約 300~1,100 筆，取 200 當「已經有東西」
THRESH = {
    # 實測完整日的 4 碼股號筆數（2026-10-12）取約七成。
    "大盤指數":   1,
    "上市收盤價": 800,     # 1,092
    "上櫃收盤價": 600,     # 868
    "上櫃法人":   550,     # 787（半天份 T86 沒出時，twse.py 看到的 787 就是它）
    "上市法人":   800,     # 1,085
    "融資融券":   1400,    # 1,869（上市＋上櫃）
    "藏鋒選股":   200,     # 480
    # 主動 ETF：持股約 50 檔。**就緒＝最新一份的「持股日」等於今天**，
    # 不是「有回應」——統一投信永遠會回一份最新的，昨天的也會回。
    "主動ETF 981A": 40,
    "主動ETF 403A": 40,
}


def n4(d: dict) -> int:
    """只數 4 碼股號。

    **口徑要跟 twse.py 的完整性防護一致。** T86 的 selectType=ALL 連權證、
    ETF 全收，原始筆數 19,539；個股只有一千多檔。拿原始筆數比門檻的話，
    只出了一小部分的半天份也會超過，「就緒」就失去意義。
    """
    return sum(1 for k in d if isinstance(k, str) and k.isdigit() and len(k) == 4)


def one(name, fn):
    try:
        return name, int(fn() or 0)
    except Exception as e:                         # 探測失敗＝筆數 0，不中斷
        return name, -1


def probe(d: str) -> list:
    ymd, slash = d.replace("-", ""), d.replace("-", "/")
    g = twse.get
    out = []

    def idx():
        j = g(twse.MI.format(d=ymd))
        r = twse.parse_index(j)
        return 1 if r else 0

    out.append(one("大盤指數", idx))
    out.append(one("上市收盤價", lambda: n4(twse.parse_mi(g(twse.MI.format(d=ymd))))))
    out.append(one("上櫃收盤價", lambda: n4(twse.parse_tpex_otc(g(twse.TPEX_OTC.format(d=slash))))))
    out.append(one("上櫃法人", lambda: n4(twse.parse_tpex_insti(
        g(twse.TPEX_INSTI, {"type": "Daily", "sect": "EW", "date": slash, "response": "json"})))))
    out.append(one("上市法人", lambda: n4(twse.parse_t86(g(twse.T86.format(d=ymd))))))
    out.append(one("融資融券", lambda: n4(twse.parse_twse_margin(g(twse.TWSE_MARGN.format(d=ymd))))
                   + n4(twse.parse_tpex_margin(g(twse.TPEX_MARGIN.format(d=slash))))))

    def screener():
        import ssl
        import urllib.request
        ctx = ssl.create_default_context()
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
        u = ("https://glaciercapitaltw-tech.github.io/glacier/data/months/"
             + d[:7] + ".json")
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 Chrome/130.0"})
        rows = json.load(urllib.request.urlopen(req, timeout=40, context=ctx))
        return sum(1 for x in rows if x.get("d") == d)

    out.append(one("藏鋒選股", screener))

    def etf(fund):
        import etf_pcf
        h = etf_pcf.latest(fund)
        if not h:
            return 0
        tran, _edit, rec = h
        return len(rec) if tran == d else 0          # 持股日是今天才算

    out.append(one("主動ETF 981A", lambda: etf("49YTW")))
    out.append(one("主動ETF 403A", lambda: etf("63YTW")))
    return out


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if "--report" in argv:
        return report()
    d = date.today().isoformat()
    # 週末不探測。國定假日探了也只是記到 0 筆，不影響彙整（彙整只看有就緒的日子）。
    if date.today().weekday() >= 5:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    new = not LOG.exists()
    with LOG.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(HEAD)
        for nm, n in probe(d):
            ok = int(n >= THRESH[nm])
            w.writerow([now, d, nm, n, ok])
            time.sleep(0.2)
    print(f"{now}  已記錄 {len(THRESH)} 個來源")


def report() -> None:
    """彙整並同時寫成 data/_probe/report.txt（排程自動跑時看檔案就好）。"""
    out = []
    if not LOG.exists():
        out.append("還沒有紀錄。")
    else:
        first, peak, nprobe = {}, {}, {}
        for r in csv.DictReader(LOG.open(encoding="utf-8-sig")):
            k = (r["交易日"], r["來源"])
            n = int(r["筆數"])
            peak[k] = max(peak.get(k, 0), n)
            nprobe.setdefault(r["交易日"], set()).add(r["時間"])
            if r["已就緒"] == "1" and k not in first:
                first[k] = r["時間"][11:16]
        days = [d for d in sorted({k[0] for k in peak})
                if any((d, n) in first for n in THRESH)]      # 休市日整天沒就緒，不列
        names = list(THRESH)
        out.append("各來源每天「第一次就緒」的時間（台灣時間）")
        out.append("")
        out.append("交易日      " + "  ".join(f"{n:<5}" for n in names))
        for d in days:
            out.append(d + "  " + "  ".join(f"{first.get((d, n), '—'):<7}" for n in names))
        if days:
            out.append("")
            out.append("各來源在這幾天裡「最晚的一天」（排程要設在這個時間之後）：")
            for n in names:
                ts = [first[(d, n)] for d in days if (d, n) in first]
                if ts:
                    out.append(f"  {n:<6} 最早 {min(ts)}　最晚 {max(ts)}")
            allmax = max((max(first[(d, n)] for n in names if (d, n) in first) for d in days))
            out.append("")
            out.append(f"全部都齊的最晚時間：{allmax}　→ 排程建議設在這之後 15 分鐘")
        out.append("")
        out.append("— ＝ 探測期間內都還沒就緒（可能是探測時段沒涵蓋）")
        out.append(f"產生時間 {datetime.now():%Y-%m-%d %H:%M}　探測批次："
                   + "　".join(f"{d[5:]}:{len(v)}" for d, v in sorted(nprobe.items())))
    txt = chr(10).join(out)
    print(txt)
    try:
        (LOG.parent / "report.txt").write_text(txt + chr(10), encoding="utf-8")
        # 另存一份帶日期的。report.txt 會被下一次彙整覆蓋，
        # 要拿今天跟之後幾天比的話得留著今天那份。
        (LOG.parent / f"report_{date.today().isoformat()}.txt").write_text(
            txt + chr(10), encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    main()
