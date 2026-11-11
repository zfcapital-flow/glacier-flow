# -*- coding: utf-8 -*-
"""財報 XBRL：資本支出、合約負債＋三大報表細項（2026-11-10 使用者）。

彙總表沒有的科目（資本支出、合約負債、營業成本、三項費用、存貨、借款、折舊……）要看每一家的完整財報。
來源是觀測站「財務報告 XBRL 檔案下載」：每一季一個 zip，裡面每家公司一份 inline XBRL（HTML 裡帶標籤），全市場一次拿到。

  https://mopsov.twse.com.tw/server-java/FileDownLoad?step=9&fileName=tifrs-<YYYY>Q<n>.zip&filePath=/home/html/nas/ifrs/<YYYY>/
  實測：一季 80～130 MB、2,000～2,700 份，下載 4～10 分鐘；解析全部只要約 10 秒。
同一家有合併（-cr-）也有個體（-ir-）報表時用合併的。金額單位千元（scale=3）。

── data/_xb/<YYYY>Q<n>.json  →  {代號: [資本支出（年初累計）, 合約負債（季底）]}
  資本支出  ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities（取得不動產、廠房及設備，存正數）
  合約負債  ifrs-full:CurrentContractLiabilities ＋ NoncurrentContractLiabilities
           資產負債表沒有單獨列這一項的公司（例：台積電併在其他負債）＝null，不是 0；只寫在附註表格、沒有標籤的抓不到

── data/_xd/<YYYY>Q<n>.json  →  {代號: [18 個科目，順序見 XD 與 data/_xd/_cols.json]}（2026-11-10 使用者：三大報表細項，給同事的 AI 報告）
  只有一般業（檔名 -ci-）；銀行、保險、證券、金控用另一套標籤，不放。
  損益表、現金流量表的科目＝年初累計（單季要相減）；資產負債表的科目＝季底餘額。
  財報上沒有那一項＝null（不是 0），例：沒研發、沒借款、還沒發股利的公司。
  數值照財報的正負：費用是正數、營業外收支有正有負、所得稅是利益時為負；發放現金股利存正數（流出）。

  python src/xbrl_more.py             # 補齊 2021Q1 起沒抓過的季、更新公布中的季
  python src/xbrl_more.py --only 2026Q2
  python src/xbrl_more.py --all       # 全部重抓（加了科目時用）
因為一季要下載好幾分鐘，排在每週集保（weekly.py）跑，不放每日更新。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from revenue import CTX, UA, log  # noqa: E402
from eps import GRACE, due, seasons  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "_xb"
XD_DIR = Path(__file__).resolve().parent.parent / "data" / "_xd"
URL = "https://mopsov.twse.com.tw/server-java/FileDownLoad?step=9&fileName=tifrs-{y}Q{s}.zip&filePath=/home/html/nas/ifrs/{y}/"
END = {1: "0331", 2: "0630", 3: "0930", 4: "1231"}
CAPEX = "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
CL = ("ifrs-full:CurrentContractLiabilities", "ifrs-full:NoncurrentContractLiabilities")

# 三大報表細項：(欄名, 期間 d＝年初累計／i＝季底, 取法 first＝照順序第一個有的／sum＝有的全部加總, 標籤, 存絕對值)
# 標籤是 2026Q2 一般業 2,525 家實測出現最多的那幾個（2026-11-10）
XD = [
    ("營業成本", "d", "first", ["tifrs-bsci-ci:OperatingCosts", "ifrs-full:CostOfSales"], False),
    ("推銷費用", "d", "first", ["ifrs-full:SellingExpense"], False),
    ("管理費用", "d", "first", ["ifrs-full:AdministrativeExpense", "ifrs-full:GeneralAndAdministrativeExpense"], False),
    ("研究發展費用", "d", "first", ["ifrs-full:ResearchAndDevelopmentExpense"], False),
    ("營業外收入及支出", "d", "first", ["tifrs-bsci-ci:NonoperatingIncomeAndExpenses"], False),
    ("所得稅費用", "d", "first", ["ifrs-full:IncomeTaxExpenseContinuingOperations"], False),
    ("現金及約當現金", "i", "first", ["ifrs-full:CashAndCashEquivalents"], False),
    ("應收帳款含票據", "i", "sum", ["tifrs-bsci-ci:NotesReceivableNet", "tifrs-bsci-ci:AccountsReceivableNet",
                              "tifrs-bsci-ci:AccountsReceivableDuefromRelatedPartiesNet", "tifrs-bsci-ci:NotesReceivableDueFromRelatedPartiesNet"], False),
    ("存貨", "i", "first", ["ifrs-full:Inventories"], False),
    ("不動產廠房及設備", "i", "first", ["ifrs-full:PropertyPlantAndEquipment"], False),
    ("短期借款", "i", "first", ["ifrs-full:ShorttermBorrowings"], False),
    ("長期借款含一年內到期", "i", "sum", ["ifrs-full:LongtermBorrowings", "ifrs-full:CurrentPortionOfLongtermBorrowings"], False),
    ("應付帳款含票據", "i", "sum", ["tifrs-bsci-ci:NotesPayable", "ifrs-full:TradeAndOtherCurrentPayablesToTradeSuppliers",
                              "ifrs-full:TradeAndOtherCurrentPayablesToRelatedParties"], False),
    ("股本", "i", "first", ["ifrs-full:IssuedCapital", "tifrs-bsci-ci:OrdinaryShare"], False),
    ("保留盈餘", "i", "first", ["ifrs-full:RetainedEarnings"], False),
    ("折舊", "d", "first", ["ifrs-full:AdjustmentsForDepreciationExpense"], False),
    ("攤銷", "d", "first", ["ifrs-full:AdjustmentsForAmortisationExpense"], False),
    ("發放現金股利", "d", "sum", ["ifrs-full:DividendsPaidClassifiedAsFinancingActivities",
                            "ifrs-full:DividendsPaidClassifiedAsOperatingActivities"], True),
]
FACT = re.compile(r'<ix:nonFraction([^>]*)>([^<]*)<', re.S)
ATTR = re.compile(r'(\w+(?::\w+)?)="([^"]*)"')
FNAME = re.compile(r"tifrs-fr\d-m\d-([a-z]+)-(cr|ir|er)-([0-9A-Z]{4,6})-\d{4}Q\d\.html$")


def _num(txt: str, attrs: dict) -> float | None:
    s = re.sub(r"[^\d.]", "", txt or "")
    if not s:
        return None
    v = float(s) * (10 ** (int(attrs.get("scale", "0")) - 3))      # 存千元
    return -v if attrs.get("sign") == "-" else v


def facts(html_text: str, y: int, s: int) -> dict:
    """{(標籤, 'd' 或 'i'): 值}，只收這一季（年初累計、季底）的、沒有維度的事實；同一個標籤出現好幾次取第一個"""
    ytd, inst = f"From{y}0101To{y}{END[s]}", f"AsOf{y}{END[s]}"
    out = {}
    for m in FACT.finditer(html_text):
        a = dict(ATTR.findall(m.group(1)))
        ctx = a.get("contextRef")
        k = "d" if ctx == ytd else "i" if ctx == inst else None
        if not k:
            continue
        key = (a.get("name"), k)
        if key in out:
            continue
        v = _num(m.group(2), a)
        if v is not None:
            out[key] = v
    return out


def parse_xb(F: dict) -> list | None:
    capex = F.get((CAPEX, "d"))
    cls = [F[(t, "i")] for t in CL if (t, "i") in F]
    if capex is None and not cls:
        return None
    return [None if capex is None else abs(capex), sum(cls) if cls else None]


def parse_xd(F: dict) -> list | None:
    row = []
    for _n, per, how, tags, ab in XD:
        vs = [F[(t, per)] for t in tags if (t, per) in F]
        v = (vs[0] if vs else None) if how == "first" else (sum(vs) if vs else None)
        row.append(None if v is None else abs(v) if ab else v)
    return row if any(v is not None for v in row) else None


def download(y: int, s: int, dest: str) -> bool:
    req = urllib.request.Request(URL.format(y=y, s=s), headers=UA)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=600) as r, open(dest, "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
    except Exception as e:                                     # noqa: BLE001
        log(f"    {y}Q{s} 下載失敗：{type(e).__name__} {e}")
        return False
    if not zipfile.is_zipfile(dest):
        log(f"    {y}Q{s} 不是 zip（觀測站還沒放或擋了）")
        return False
    log(f"    {y}Q{s} 下載 {os.path.getsize(dest) / 1e6:.0f} MB，{time.time() - t0:.0f} 秒")
    return True


def fetch_season(y: int, s: int) -> tuple[dict, dict] | None:
    """(_xb 那份, _xd 那份)；下載不到回 None"""
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        ok = download(y, s, tmp)
        for wait in (120, 300):                                # 觀測站短時間下載太多大檔會暫時不給 zip（2026-11-10 實測），等久一點再試
            if ok:
                break
            log(f"    {y}Q{s} 等 {wait // 60} 分鐘再試")
            time.sleep(wait)
            ok = download(y, s, tmp)
        if not ok:
            return None
        pick = {}
        with zipfile.ZipFile(tmp) as z:
            for n in z.namelist():
                m = FNAME.search(n)
                if not m:
                    continue
                ind, kind, code = m.groups()
                if kind == "er" or (code in pick and pick[code][1] == "cr"):
                    continue
                pick[code] = (ind, kind, n)
            xb, xd = {}, {}
            for code, (ind, _k, n) in pick.items():
                try:
                    F = facts(z.read(n).decode("utf-8", errors="replace"), y, s)
                except Exception:                              # noqa: BLE001
                    continue
                r = parse_xb(F)
                if r:
                    xb[code] = r
                if ind == "ci":                                # 只有一般業
                    r = parse_xd(F)
                    if r:
                        xd[code] = r
        return xb, xd
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    XD_DIR.mkdir(parents=True, exist_ok=True)
    (XD_DIR / "_cols.json").write_text(json.dumps({
        "欄位": [x[0] for x in XD],
        "期間": {x[0]: ("年初累計" if x[1] == "d" else "季底餘額") for x in XD},
        "說明": "單位千元；沒有那一項＝null；只有一般業；來源觀測站財報 XBRL（src/xbrl_more.py）"},
        ensure_ascii=False, indent=1), encoding="utf-8")
    today = date.today()
    if "--only" in argv:
        q = argv[argv.index("--only") + 1]
        todo = [(int(q[:4]), int(q[5]))]
    else:
        todo = [(y, s) for y, s in seasons(today)
                if "--all" in argv or not (DATA_DIR / f"{y}Q{s}.json").exists() or not (XD_DIR / f"{y}Q{s}.json").exists()
                or today <= due(y, s) + timedelta(days=GRACE)]
        # --recent（2026-11-11 使用者：財報細項移到平日）：平日只重抓「公布中」的那一季；
        # 以前缺的舊季（觀測站下載常逾時、一次 15～30 分鐘）留給週六 weekly 慢慢補，平日不重試
        if "--recent" in argv:
            todo = [(y, s) for y, s in todo if today <= due(y, s) + timedelta(days=GRACE)]
    log(f"財報 XBRL（資本支出、合約負債、三大報表細項）：要抓 {len(todo)} 季（一季約 5～10 分鐘）")
    # 2026-11-11 使用者：「不是抓更新的就好？」——觀測站只有整季一包（約 100 MB），也看不出檔案有沒有變，
    # 所以改看每天都會抓的 EPS 彙總表（data/_eps）：申報的公司數跟上次下載時一樣，就表示沒有新公司申報，這一季不重抓。
    meta_f = DATA_DIR / "_meta.json"
    try:
        meta = json.loads(meta_f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}

    def filers(y, s):
        try:
            return len(json.loads((DATA_DIR.parent / "_eps" / f"{y}Q{s}.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None

    for y, s in reversed(todo):                                # 新的先抓：中途斷了，畫面最常看的那幾季先有
        q, nf = f"{y}Q{s}", filers(y, s)
        if ("--recent" in argv and nf is not None and meta.get(q) == nf
                and (DATA_DIR / f"{q}.json").exists() and (XD_DIR / f"{q}.json").exists()):
            log(f"  {q}：申報公司數 {nf} 家跟上次下載時一樣，沒有新申報，不重抓")
            continue
        r = fetch_season(y, s)
        if r is None:
            break
        xb, xd = r
        if not xb and not xd:
            log(f"  {y}Q{s}：還沒有資料，略過")
            continue
        (DATA_DIR / f"{y}Q{s}.json").write_text(json.dumps(xb, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        (XD_DIR / f"{y}Q{s}.json").write_text(json.dumps(xd, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        log(f"  {y}Q{s}：資本支出／合約負債 {len(xb)} 家（有合約負債 {sum(1 for v in xb.values() if v[1] is not None)}）、三大報表細項 {len(xd)} 家")
        if nf is not None:
            meta[q] = nf
            meta_f.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def load() -> dict:
    out = {}
    for f in sorted(DATA_DIR.glob("20??Q?.json")):
        try:
            out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        except Exception:                                      # noqa: BLE001
            pass
    return out


if __name__ == "__main__":
    sys.exit(main())
