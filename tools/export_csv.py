# -*- coding: utf-8 -*-
"""同事共用的量化數據 CSV（2026-11-10 使用者：同事要營收、EPS、利潤率，用 CSV 就好，放公司雲端硬碟）。

資料中心＝對外版 GitHub 倉庫 zfcapital2025-tech/glacier-flow 的 data/（觀測站彙總表，上市＋上櫃、4 位數代號、2021 起）：
  data/_rev/<YYYY-MM>.json  {代號: [名稱, 當月營收(千元), 月增%, 年增%]}
  data/_eps/<YYYY>Q<n>.json {代號: [EPS, 營收, 營業毛利, 營業費用, 營業利益, 稅前淨利, 歸屬母公司淨利, (本期淨利)]}，千元、年初累計
  data/_bs/<YYYY>Q<n>.json  {代號: [流動資產, 非流動資產, 資產總計, 流動負債, 非流動負債, 負債總計, 歸屬母公司權益, 權益總計]}，千元、季底餘額
  data/_cf/<YYYY>Q<n>.json  {代號: [營業活動, 投資活動, 籌資活動 淨現金流]}，千元、年初累計
  data/_xb/<YYYY>Q<n>.json  {代號: [資本支出（年初累計，正數）, 合約負債（季底）]}，千元（觀測站 XBRL，回補中）
  data/_xd/<YYYY>Q<n>.json  {代號: [18 項，順序見 data/_xd/_cols.json]}，千元；損益、折舊攤銷、股利＝年初累計，資產負債＝季底（2024Q2 起，只有一般業）
2026-11-10 使用者：「反正都抓了就好好利用」→ 季報.csv 加 ROE、ROA、現金流、資本支出、負債比、資產負債表科目（算法同對外 selfbuilt._fin 的 more()）
同日使用者改定義（對外 commit 89c8474）：資本支出%＝÷營業現金流（≤0 不算）、營業現金流÷淨利 改名「盈餘品質」、籌資→融資、加淨現金流

產出兩個檔（UTF-8 含 BOM，Excel 直接開不亂碼）：
  月營收.csv：代號,名稱,年月,營收(千元),月增率%,年增率%,累計營收(千元),累計年增率%
  季報.csv  ：代號,名稱,年度,季,營收(千元),毛利率%,營益率%,淨利率%,稅後淨利(千元),EPS(元)
算法跟網站 src/selfbuilt.py 的 _fin() 同一套：
  - 單季＝本季累計 − 上季累計（Q1 就是本身）；上一季缺檔就算不出來（留空）
  - 毛利率＝單季毛利 ÷ 單季營收；營益率＝營業利益 ÷ 營收；淨利率＝歸屬母公司淨利 ÷ 營收；營收 ≤ 0 不算
  - 稅後淨利＝歸屬母公司淨利（單季）
  - 金融業（近 8 季毛利、營業利益都沒有）：營收與利潤率留空、只給 EPS（收入定義不同，單季可差好幾倍）
  - 季報只放財報已公布的季（不用月營收加總去補）
  - 累計營收＝同年 1 月到當月加總（中間有缺月就留空）；累計年增率＝跟去年同期累計比

用法：
  python export_csv.py <data 資料夾> <輸出資料夾>                 只產生檔案（輸出資料夾請放 data/ 以外，例如 out_csv/，別被 commit 回倉庫）
  python export_csv.py <data 資料夾> <輸出資料夾> --upload         產生後送到雲端硬碟（GAS「共用數據CSV」，
                                                                   網址與 secret 讀環境變數 SHARED_CSV_URL、SHARED_CSV_SECRET）
"""
from __future__ import annotations

import base64
import csv
import gzip
import io
import json
import os
import sys
import urllib.request
from pathlib import Path

REV_HEAD = ["代號", "名稱", "年月", "營收(千元)", "月增率%", "年增率%", "累計營收(千元)", "累計年增率%"]
Q_HEAD = ["代號", "名稱", "年度", "季", "營收(千元)", "營收年增率%", "毛利率%", "營益率%", "淨利率%", "稅後淨利(千元)", "EPS(元)",
          "ROE%(年化)", "ROA%(年化)", "營業現金流(千元)", "投資現金流(千元)", "融資現金流(千元)", "淨現金流(千元)", "自由現金流(千元)", "盈餘品質%",
          "資本支出(千元)", "資本支出÷營業現金流%", "自由現金流利潤率%", "Rule of 40", "負債比%", "流動比率%", "流動資產(千元)", "非流動資產(千元)", "資產總計(千元)",
          "流動負債(千元)", "非流動負債(千元)", "負債總計(千元)", "權益總計(千元)", "合約負債(千元)"]
# 2026-11-10 使用者核准「18 個科目照這樣做」：對外版 data/_xd（觀測站 XBRL）。順序＝_xd/_cols.json；YTD＝年初累計（CSV 換成單季），其他是季底餘額
XD_COLS = ["營業成本", "推銷費用", "管理費用", "研究發展費用", "營業外收入及支出", "所得稅費用", "現金及約當現金", "應收帳款含票據", "存貨",
           "不動產廠房及設備", "短期借款", "長期借款含一年內到期", "應付帳款含票據", "股本", "保留盈餘", "折舊", "攤銷", "發放現金股利"]
XD_YTD = {0, 1, 2, 3, 4, 5, 15, 16, 17}
Q_HEAD += [c + "(千元)" for c in XD_COLS]


def _num(v, nd=None):
    if v is None:
        return ""
    if nd is None:
        return str(int(round(v))) if abs(v - round(v)) < 1e-9 else str(v)
    r = round(v, nd)
    return str(0.0 if r == 0 else r)


def _load_dir(d: Path, pat: str) -> dict:
    return {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted(d.glob(pat))} if d.exists() else {}


def build(data: Path) -> dict:
    rev = _load_dir(data / "_rev", "20??-??.json")
    eps = _load_dir(data / "_eps", "20??Q?.json")
    bs = _load_dir(data / "_bs", "20??Q?.json")
    cf = _load_dir(data / "_cf", "20??Q?.json")
    xb = _load_dir(data / "_xb", "20??Q?.json")
    xd = _load_dir(data / "_xd", "20??Q?.json")
    names = {}
    for m in sorted(rev):
        for c, r in rev[m].items():
            if r and r[0]:
                names[c] = str(r[0]).strip()

    # ── 月營收
    rows = []
    for c in sorted({c for m in rev.values() for c in m}):
        for m in sorted(rev):
            r = rev[m].get(c)
            if not r or r[1] is None:
                continue
            y, mm = m[:4], int(m[5:7])

            def cumv(yy):
                vs = [(rev.get(f"{yy}-{k:02d}") or {}).get(c) for k in range(1, mm + 1)]
                return None if any(v is None or v[1] is None for v in vs) else sum(v[1] for v in vs)
            cu, cu0 = cumv(y), cumv(str(int(y) - 1))
            cy = None if (cu is None or not cu0 or cu0 <= 0) else (cu / cu0 - 1) * 100
            rows.append([c, names.get(c, ""), m, _num(r[1]), _num(r[2], 2), _num(r[3], 2), _num(cu), _num(cy, 2)])
    out = {"月營收.csv": [REV_HEAD] + rows}

    # ── 季報
    qs = sorted(eps)

    def prev(q):
        y, n = int(q[:4]), int(q[5])
        return f"{y}Q{n - 1}" if n > 1 else None

    def single_of(src, c, q, k):
        """年初累計 → 單季（Q1 就是本身；上一季缺就算不出來）"""
        r = (src.get(q) or {}).get(c)
        if not r or len(r) <= k or r[k] is None:
            return None
        p = prev(q)
        if p is None:
            return r[k]
        rp = (src.get(p) or {}).get(c)
        if not rp or len(rp) <= k or rp[k] is None:
            return None
        return r[k] - rp[k]

    def single(c, q, k):
        return single_of(eps, c, q, k)

    def qprev(q):
        y, n = int(q[:4]), int(q[5])
        return f"{y}Q{n - 1}" if n > 1 else f"{y - 1}Q4"

    def bsv(c, q, k):
        r = (bs.get(q) or {}).get(c)
        return r[k] if r and len(r) > k else None

    def avg2(a, b):                                                  # 期初、期末平均；沒有期初就用期末（同網站）
        return (a + b) / 2 if a is not None and b is not None else b

    def ni_all(c, q):
        """本期淨利（含非控制權益）單季；舊資料沒有這欄就用母公司淨利"""
        v = single(c, q, 7)
        return v if v is not None else single(c, q, 6)

    def pct(a, b):
        return None if a is None or not b or b <= 0 else a / b * 100

    qrows = []
    for c in sorted({c for q in eps.values() for c in q}):
        have = [q for q in qs if c in eps[q]]
        fin_co = all(single(c, q, 2) is None and single(c, q, 4) is None for q in have[-8:])
        for q in have:
            e, rv = single(c, q, 0), single(c, q, 1)

            def ratio(k):
                v = None if fin_co or not rv or rv <= 0 else single(c, q, k)
                return None if v is None else v / rv * 100
            ni = single(c, q, 6)
            # ROE＝母公司淨利×4 ÷ 平均母公司權益；ROA＝本期淨利×4 ÷ 平均資產總計（單季年化，期初＝上一季季底）
            eq, ta = avg2(bsv(c, qprev(q), 6), bsv(c, q, 6)), avg2(bsv(c, qprev(q), 2), bsv(c, q, 2))
            na = ni_all(c, q)
            ocf, icf, fcf_ = (single_of(cf, c, q, k) for k in range(3))
            capex = single_of(xb, c, q, 0)
            fcf = None if ocf is None or capex is None else ocf - capex     # 自由現金流＝營業現金流 − 資本支出
            net = None if None in (ocf, icf, fcf_) else ocf + icf + fcf_      # 淨現金流＝營業＋投資＋融資（不含匯率影響）
            # Rule of 40（2026-11-10 同事 AI 報告要用）＝單季營收年增率 ＋ 自由現金流利潤率（自由現金流÷營收）；金融業不算
            rv0 = None if fin_co else single(c, f"{int(q[:4]) - 1}Q{q[5]}", 1)
            yoy = None if fin_co or rv is None or not rv0 or rv0 <= 0 else (rv / rv0 - 1) * 100
            fm = None if fin_co else pct(fcf, rv)
            r40 = None if yoy is None or fm is None else yoy + fm
            xr = (xb.get(q) or {}).get(c)
            cl = xr[1] if xr and len(xr) > 1 else None                       # 合約負債（季底）
            qrows.append([c, names.get(c, ""), q[:4], "Q" + q[5], "" if fin_co else _num(rv), _num(yoy, 2), _num(ratio(2), 2), _num(ratio(4), 2),
                          _num(ratio(6), 2), _num(ni), _num(e, 2),
                          _num(pct(None if ni is None else ni * 4, eq), 2), _num(pct(None if na is None else na * 4, ta), 2),
                          _num(ocf), _num(icf), _num(fcf_), _num(net), _num(fcf), _num(pct(ocf, na) if na and na > 0 else None, 1),
                          _num(capex), _num(pct(capex, ocf), 2), _num(fm, 2), _num(r40, 2), _num(pct(bsv(c, q, 5), bsv(c, q, 2)), 2), _num(pct(bsv(c, q, 0), bsv(c, q, 3)), 1),
                          _num(bsv(c, q, 0)), _num(bsv(c, q, 1)), _num(bsv(c, q, 2)), _num(bsv(c, q, 3)), _num(bsv(c, q, 4)), _num(bsv(c, q, 5)),
                          _num(bsv(c, q, 7)), _num(cl)] +
                         [_num(single_of(xd, c, q, k) if k in XD_YTD else ((xd.get(q) or {}).get(c) or [None] * 18)[k]) for k in range(18)])
    out["季報.csv"] = [Q_HEAD] + qrows
    return out


README = """藏鋒共用數據（CSV）欄位說明
資料來源：公開資訊觀測站彙總表（上市＋上櫃、4 位數代號，2021 年起），每天 08:00、17:50、21:40 左右自動更新。
金額單位都是千元。

【月營收.csv】代號、名稱、年月、營收、月增率%、年增率%、累計營收（同年 1 月到當月）、累計年增率%
  - 每月 1～15 日公司陸續公布，最新月份會一直補進來；之後公司若更正前幾個月營收，這裡不會跟著改。
  - 2021 年沒有前一年可比，累計年增率留空。

【季報.csv】代號、名稱、年度、季、營收、毛利率%、營益率%、淨利率%、稅後淨利、EPS
  - 全部是「單季」：財報是年初累計，單季＝本季累計－上季累計；上一季缺資料就算不出來（留空）。
  - 毛利率＝毛利÷營收；營益率＝營業利益÷營收；淨利率＝歸屬母公司淨利÷營收；稅後淨利＝歸屬母公司淨利。
  - 金融業（銀行、證券、保險、金控）收入定義不同，營收與利潤率留空，只給 EPS 與稅後淨利。
  - 股本有變動的那一季，單季 EPS 用累計相減會有一點誤差。
  - 一律當曆年季別，會計年度不是曆年的公司要另外注意。
  - 營收很小的季（例如幾百萬元以下），利潤率會出現好幾百 % 的極端值，是真實相除結果。
  - ROE＝單季母公司淨利×4 ÷ 平均母公司權益（上季底與本季底平均）；ROA＝單季本期淨利×4 ÷ 平均資產總計。都是「年化」。
  - 現金流（營業、投資、融資）是單季；淨現金流＝營業＋投資＋融資（不含匯率影響）；自由現金流＝營業現金流－資本支出。
  - 盈餘品質＝營業現金流÷本期淨利，淨利為正才計算。
  - 營收年增率＝單季營收÷去年同季－1；自由現金流利潤率＝自由現金流÷營收；Rule of 40＝營收年增率＋自由現金流利潤率（≥ 40 算健康，多用在成長型公司）。
  - 資本支出＝取得不動產、廠房及設備（單季，正數），來自財報 XBRL，歷史回補中。
  - 資本支出÷營業現金流＝資本支出÷營業現金流，營業現金流 ≤ 0 那季不算。
  - 負債比＝負債總計÷資產總計；流動比率＝流動資產÷流動負債。資產負債表科目、合約負債都是季底餘額。
  - 合約負債空白＝那家公司的資產負債表沒有單獨列這一項（例如台積電併在其他流動負債），不是 0。
  - 銀行、保險的資產負債表沒有分流動／非流動，那幾欄留空。
  - 最新一季財報陸續公布中，還沒公布的公司那一季沒有資料。
  - 最後 18 欄（營業成本～發放現金股利）來自財報 XBRL，2024 年起、只有一般產業（金融業留空）：
      營業成本、推銷／管理／研究發展費用、營業外收入及支出、所得稅費用、折舊、攤銷、發放現金股利＝單季（累計相減，2024Q2 因缺 Q1 留空）；
      現金及約當現金、應收帳款（含票據）、存貨、不動產廠房及設備、短期借款、長期借款（含一年內到期）、應付帳款（含票據）、股本、保留盈餘＝季底餘額。
      空白＝那家公司財報沒有單獨列這一項，不是 0。
"""


def to_bytes(rows: list) -> bytes:
    s = io.StringIO()
    csv.writer(s, lineterminator="\r\n").writerows(rows)
    return ("﻿" + s.getvalue()).encode("utf-8")


def upload(files: dict) -> None:
    url, secret = os.environ.get("SHARED_CSV_URL", ""), os.environ.get("SHARED_CSV_SECRET", "")
    if not url or not secret:
        raise SystemExit("沒有 SHARED_CSV_URL／SHARED_CSV_SECRET，不上傳")
    body = json.dumps({"secret": secret, "files": [{"name": n, "b64gz": base64.b64encode(gzip.compress(b)).decode("ascii")} for n, b in files.items()]}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        res = json.loads(r.read().decode("utf-8"))
    if not res.get("ok"):
        raise SystemExit(f"上傳失敗：{res.get('error')}")
    print("已上傳：", "、".join(f"{x['name']}（{x['kb']} KB）" for x in res.get("files", [])))


def main(argv: list) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 1
    data, outd = Path(argv[0]), Path(argv[1])
    outd.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, rows in build(data).items():
        b = to_bytes(rows)
        (outd / name).write_bytes(b)
        files[name] = b
        print(f"{name}：{len(rows) - 1:,} 列，{len(b) / 1e6:.1f} MB")
    files["欄位說明.txt"] = ("﻿" + README).encode("utf-8")
    (outd / "欄位說明.txt").write_bytes(files["欄位說明.txt"])
    if "--upload" in argv:
        try:
            upload(files)
        except BaseException as e:                                   # noqa: BLE001  上傳失敗不讓每日更新整個失敗（對外版建議），只印出來
            print(f"[注意] 共用 CSV 上傳失敗：{e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
