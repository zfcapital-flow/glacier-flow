# -*- coding: utf-8 -*-
"""機構報告（外資券商 PDF，每天一個日期資料夾）整理成「最新資訊」頁用的清單（2026-11-02 使用者：先上架，欄位之後再決定）。

來源：雲端硬碟「投資部 - 01 專案 - 藏鋒 投資流程 > 機構報告」（YOUR_INST_FOLDER_ID），
底下每天一個 YYYY-MM-DD 資料夾（那天收到的），一天約 60 份，大多是海外公司。
資料怎麼來：drive_reports.py 向同一支「報告索引」GAS 多要一次 {"what": "inst"}，GAS 現場列最近 10 個日期資料夾的檔名＋ID
→ data/_inst/raw.json → 這支拆檔名 → files.json。GAS 還沒換新版時沿用上一次。

只看檔名，不讀 PDF。檔名格式（2026-11-01 那批 61 份都是）：
  券商-公司（代號）標題-YYMMDD.pdf
  BofA Securities-ASE Technology Holding（3711.TW）Another beat and raise …-261030.pdf
  BofA Securities-Haier Smart Home Co Ltd （H A）（600690）3Q soft …-261030.pdf     （H A）是股別，不是代號
  Morgan Stanley-Commodities：The European Gas Manual ~ Chartbook-261030.pdf        產業／總經報告沒有代號
檔名裡的全形標點與 ~ 是存檔時替換掉的半形字（雲端硬碟不收 : ; ? 等），顯示時換回來。

輸出 data/_inst/files.json：[[收到日, 報告日, 券商, 公司, 代號, 台股代號, 標題, FileId], ...]  收到日新到舊
  台股代號：代號是 .TW／.TWO 才有，網站拿來接個股面板。

  python src/inst_reports.py            # 用 raw.json 重新整理一次
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "data" / "_inst"
RAW = BASE / "raw.json"              # drive_reports.py 從 GAS 拿回來的 {"rows": [[資料夾日期, 檔名, FileId], ...]}
OUT = BASE / "files.json"

NAME = re.compile(r"^(?P<bk>[^-]+?)-(?P<rest>.+)-(?P<d>\d{6})$")
PAREN = re.compile(r"（([^（）]*)）")
# 3711.TW、TAL.US、600690、SOGN.PA、ADSGn.DE（路透代號有小寫）；純數字至少 4 碼，（2）這種續集編號不算（2026-11-02 Nomura China healthcare）
TICK = re.compile(r"^(?:[0-9A-Za-z]{1,8}\.[A-Z]{1,3}|\d{4,6})$")
TW = re.compile(r"^(\d{4,6})\.TWO?$")
PUNCT = {"：": ": ", "；": "; ", "，": ", ", "？": "?", "！": "!", "~": "-", "＆": "&"}


def log(m):
    try:
        print(m, flush=True)
    except UnicodeEncodeError:                                 # 排程的主控台是 cp950
        print(str(m).encode("cp950", "replace").decode("cp950"), flush=True)


def tidy(s: str) -> str:
    for a, b in PUNCT.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip(" :;-_")


def parse(folder: str, name: str, fid: str) -> list | None:
    stem = re.sub(r"\.pdf$", "", name.strip(), flags=re.I)
    m = NAME.match(stem)
    if not m:
        return [folder, folder, "", "", "", "", tidy(stem), fid]      # 不照格式的檔名：整個當標題
    d = m["d"]
    rest, co, tick = m["rest"], "", ""
    # 第一個「看起來像代號」的括號：（H A）（A）這種股別不算
    for p in PAREN.finditer(rest):
        x = p.group(1).strip()
        if TICK.match(x):
            co, tick, rest = PAREN.sub(" ", rest[:p.start()]), x, rest[p.end():]
            break
    tw = TW.match(tick)
    return [folder, f"20{d[:2]}-{d[2:4]}-{d[4:]}", m["bk"].strip(), tidy(co), tick, tw.group(1) if tw else "", tidy(rest), fid]


def build() -> list:
    j = json.loads(RAW.read_text(encoding="utf-8"))
    out = [r for r in (parse(*x[:3]) for x in j.get("rows", []) if len(x) >= 3) if r]
    out.sort(key=lambda r: (r[0], r[1], r[2], r[6]), reverse=True)
    return out


def save(rows: list) -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    days = sorted({r[0] for r in rows})
    log(f"  機構報告：{len(rows)} 份（{days[0] if days else '-'}～{days[-1] if days else '-'}，台股 {sum(1 for r in rows if r[5])} 份）")


def load() -> list:
    """selfbuilt 用；沒有就空的。"""
    if not OUT.exists():
        return []
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return []


if __name__ == "__main__":
    save(build())
    sys.exit(0)
