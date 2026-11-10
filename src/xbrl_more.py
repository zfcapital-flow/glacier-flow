# -*- coding: utf-8 -*-
"""資本支出、合約負債（2026-11-10 使用者：個股頁現金流量要有「資本支出%」、財務體質要有「合約負債」）。

這兩項不在觀測站的彙總表裡（彙總表只有投資活動現金流合計、流動負債合計），要看每一家的完整財報。
來源是觀測站「財務報告 XBRL 檔案下載」：每一季一個 zip，裡面每家公司一份 inline XBRL（HTML 裡帶標籤），全市場一次拿到。

  https://mopsov.twse.com.tw/server-java/FileDownLoad?step=9&fileName=tifrs-<YYYY>Q<n>.zip&filePath=/home/html/nas/ifrs/<YYYY>/
  2026Q2 實測：112 MB、2,719 份、下載約 16 分鐘（觀測站給的速度約 120 KB/s）。

取的標籤（金額單位千元，scale=3）：
  資本支出  ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities（取得不動產、廠房及設備，年初累計，存正數）
  合約負債  ifrs-full:CurrentContractLiabilities ＋ ifrs-full:NoncurrentContractLiabilities（季底餘額）
           資產負債表沒有單獨列這個科目的公司（例：台積電併在其他負債）＝null，不是 0（2026-11-10 改；只寫在附註表格、沒有標籤的抓不到）
同一家有合併（-cr-）也有個體（-ir-）報表時用合併的。

── 存法 ──
  data/_xb/<YYYY>Q<n>.json  →  {代號: [資本支出（年初累計）, 合約負債]}

  python src/xbrl_more.py             # 補齊 2021Q1 起沒抓過的季、更新公布中的季
  python src/xbrl_more.py --only 2026Q2
因為一季要下載十幾分鐘，排在每週集保（weekly.py）跑，不放每日更新。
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
URL = "https://mopsov.twse.com.tw/server-java/FileDownLoad?step=9&fileName=tifrs-{y}Q{s}.zip&filePath=/home/html/nas/ifrs/{y}/"
END = {1: "0331", 2: "0630", 3: "0930", 4: "1231"}
CAPEX = "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
CL = ("ifrs-full:CurrentContractLiabilities", "ifrs-full:NoncurrentContractLiabilities")
FACT = re.compile(r'<ix:nonFraction([^>]*)>([^<]*)<', re.S)
ATTR = re.compile(r'(\w+(?::\w+)?)="([^"]*)"')
FNAME = re.compile(r"tifrs-fr\d-m\d-[a-z]+-(cr|ir|er)-([0-9A-Z]{4,6})-\d{4}Q\d\.html$")


def _num(txt: str, attrs: dict) -> float | None:
    s = re.sub(r"[^\d.]", "", txt or "")
    if not s:
        return None
    v = float(s) * (10 ** (int(attrs.get("scale", "0")) - 3))      # 存千元
    return -v if attrs.get("sign") == "-" else v


def parse_one(html_text: str, y: int, s: int) -> list | None:
    ytd, inst = f"From{y}0101To{y}{END[s]}", f"AsOf{y}{END[s]}"
    capex, cl, seen = None, 0.0, False                          # seen：財報上真的有這個科目
    for m in FACT.finditer(html_text):
        a = dict(ATTR.findall(m.group(1)))
        nm, ctx = a.get("name"), a.get("contextRef")
        if nm == CAPEX and ctx == ytd:
            v = _num(m.group(2), a)
            if v is not None:
                capex = abs(v)
        elif nm in CL and ctx == inst:
            v = _num(m.group(2), a)
            if v is not None:
                cl += v
                seen = True
    if capex is None and not seen:
        return None
    return [capex, cl if seen else None]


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


def fetch_season(y: int, s: int) -> dict | None:
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        if not download(y, s, tmp):
            time.sleep(60)                                     # 觀測站偶爾一次沒回 zip（2026-11-10 實測 2024Q4），隔一分鐘再試一次
            if not download(y, s, tmp):
                return None
        pick = {}
        with zipfile.ZipFile(tmp) as z:
            for n in z.namelist():
                m = FNAME.search(n)
                if not m:
                    continue
                kind, code = m.groups()
                if kind == "er" or (code in pick and pick[code][0] == "cr"):
                    continue
                pick[code] = (kind, n)
            out = {}
            for code, (_k, n) in pick.items():
                try:
                    r = parse_one(z.read(n).decode("utf-8", errors="replace"), y, s)
                except Exception:                              # noqa: BLE001
                    r = None
                if r:
                    out[code] = r
        return out
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()
    if "--only" in argv:
        q = argv[argv.index("--only") + 1]
        todo = [(int(q[:4]), int(q[5]))]
    else:
        todo = [(y, s) for y, s in seasons(today)
                if not (DATA_DIR / f"{y}Q{s}.json").exists() or today <= due(y, s) + timedelta(days=GRACE)]
    log(f"資本支出／合約負債（XBRL）：要抓 {len(todo)} 季（一季約 15 分鐘）")
    for y, s in reversed(todo):                                # 新的先抓：中途斷了，畫面最常看的那幾季先有
        d = fetch_season(y, s)
        if d is None:
            break
        if not d:
            log(f"  {y}Q{s}：還沒有資料，略過")
            continue
        (DATA_DIR / f"{y}Q{s}.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        log(f"  {y}Q{s}：{len(d)} 家（有資本支出 {sum(1 for v in d.values() if v[0] is not None)}、有合約負債 {sum(1 for v in d.values() if v[1] is not None)}）")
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
