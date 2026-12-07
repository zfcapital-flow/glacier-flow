"""美股股價（2026-12-03 使用者：指標篩選加「美股」，技術面條件跟台股一樣）。

資料來源跟台股的 gpx.py 一樣是公司選股程式每天產出的資料庫，只是換成美股那一份：
同事公開的倉庫 glaciercapitaltw-tech/glacier 的 Release「us-db-backup」裡的 zf_trend_us.db.gz
（約台灣早上 8 點前後更新；有 ZF_STOCK_TOKEN 時也看公司私人倉庫，兩邊挑新的）。

寫出（內容沒變的檔不重寫）：
  data/_usx/YYYY-MM-DD.json：{代號: [開, 高, 低, 收, 成交量(千股)]}，普通股全部都留
      （權證、單位、優先股、債券、空殼公司不要）。2026-12-03：原本每天只留成交夠多的，
      冷門日子被拿掉後歷史有缺口，均線、高低點跟公司美股程式對不起來 → 改成整段都留；篩選範圍由建置時決定（selfbuilt._ustech）
  data/_usx/index.json：{"upd": 資料庫更新時間, "last": 最新日期, "stocks": {代號: [名稱, 中文產業, 藏鋒主題（有才有）]}, "spx": {日期: 標普 500}}

  python src/usx.py            # 下載後整理
  python src/usx.py --db 檔案  # 本機用已下載的資料庫（.db 或 .db.gz）
"""
from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import urllib.request
from pathlib import Path

import gpx

TAG, ASSET = "us-db-backup", "zf_trend_us.db.gz"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "_usx"
KEEP = 330
FMT = 3              # 整理方式改了就加 1：資料庫沒更新也會重做一次（2：整段歷史全留、4 位小數；3：index.json 多 sector）

# 不是普通股的：權證、單位、權利、優先股、債券（名稱判斷）
SKIP = re.compile(r"\b(warrants?|units?,? each|rights?|preferred|preference|notes? due|debentures?|subordinated|depositary shares,? each representing a 1/)", re.I)
TAIL = re.compile(r"\s*[-,]?\s*(\(|\bclass [a-c]\b|common stock|ordinary shares?|common shares?|american deposit|\badrs?\b|\bads\b|new york registry|shares of beneficial|common units|limited voting|subordinate voting).*$", re.I)

SECTOR = {
    "Technology": "科技", "Healthcare": "醫療保健", "Financial Services": "金融", "Industrials": "工業",
    "Consumer Cyclical": "非必需消費", "Consumer Defensive": "必需消費", "Communication Services": "通訊服務",
    "Energy": "能源", "Basic Materials": "原物料", "Real Estate": "不動產", "Utilities": "公用事業"}
INDUSTRY = {
    "Advertising Agencies": "廣告代理", "Aerospace & Defense": "航太國防", "Agricultural Inputs": "農業資材", "Airlines": "航空公司",
    "Airports & Air Services": "機場與航空服務", "Aluminum": "鋁", "Apparel Manufacturing": "成衣製造", "Apparel Retail": "服飾零售",
    "Asset Management": "資產管理", "Auto & Truck Dealerships": "汽車經銷", "Auto Manufacturers": "汽車製造", "Auto Parts": "汽車零組件",
    "Banks - Diversified": "大型銀行", "Banks - Regional": "區域銀行", "Beverages - Brewers": "啤酒", "Beverages - Non-Alcoholic": "非酒精飲料",
    "Beverages - Wineries & Distilleries": "葡萄酒與烈酒", "Biotechnology": "生技", "Broadcasting": "廣播電視", "Building Materials": "建材",
    "Building Products & Equipment": "建築產品與設備", "Business Equipment & Supplies": "辦公設備與用品", "Capital Markets": "證券與投資銀行",
    "Chemicals": "化學", "Coking Coal": "冶金煤", "Communication Equipment": "通訊設備", "Computer Hardware": "電腦硬體",
    "Confectioners": "糖果零食", "Conglomerates": "綜合企業", "Consulting Services": "顧問服務", "Consumer Electronics": "消費電子",
    "Copper": "銅", "Credit Services": "信用卡與消費金融", "Department Stores": "百貨公司", "Diagnostics & Research": "檢測與研究服務",
    "Discount Stores": "量販折扣店", "Drug Manufacturers - General": "大型製藥", "Drug Manufacturers - Specialty & Generic": "特殊與學名藥",
    "Education & Training Services": "教育訓練", "Electrical Equipment & Parts": "電機設備與零件", "Electronic Components": "電子零組件",
    "Electronic Gaming & Multimedia": "電玩與多媒體", "Electronics & Computer Distribution": "電子通路", "Engineering & Construction": "工程營建",
    "Entertainment": "娛樂", "Farm & Heavy Construction Machinery": "農業與重型機械", "Farm Products": "農產品", "Financial Conglomerates": "金融控股",
    "Financial Data & Stock Exchanges": "金融資訊與交易所", "Food Distribution": "食品通路", "Footwear & Accessories": "鞋類與配件",
    "Furnishings, Fixtures & Appliances": "家具與家電", "Gambling": "博弈", "Gold": "黃金", "Grocery Stores": "超市",
    "Health Information Services": "醫療資訊服務", "Healthcare Plans": "健康保險", "Home Improvement Retail": "居家修繕零售",
    "Household & Personal Products": "家用與個人用品", "Industrial Distribution": "工業品通路", "Information Technology Services": "資訊服務",
    "Infrastructure Operations": "基礎設施營運", "Insurance - Diversified": "綜合保險", "Insurance - Life": "壽險",
    "Insurance - Property & Casualty": "產險", "Insurance - Reinsurance": "再保險", "Insurance - Specialty": "特殊保險", "Insurance Brokers": "保險經紀",
    "Integrated Freight & Logistics": "物流", "Internet Content & Information": "網路內容與資訊", "Internet Retail": "網路零售", "Leisure": "休閒",
    "Lodging": "旅館", "Lumber & Wood Production": "木材", "Luxury Goods": "精品", "Marine Shipping": "航運", "Medical Care Facilities": "醫療院所",
    "Medical Devices": "醫療器材", "Medical Distribution": "醫藥通路", "Medical Instruments & Supplies": "醫療儀器與耗材", "Metal Fabrication": "金屬加工",
    "Mortgage Finance": "房貸金融", "Oil & Gas Drilling": "油氣鑽探", "Oil & Gas E&P": "油氣探勘生產", "Oil & Gas Equipment & Services": "油氣設備與服務",
    "Oil & Gas Integrated": "綜合石油", "Oil & Gas Midstream": "油氣中游", "Oil & Gas Refining & Marketing": "煉油與銷售",
    "Other Industrial Metals & Mining": "其他工業金屬與礦業", "Other Precious Metals & Mining": "其他貴金屬與礦業", "Packaged Foods": "包裝食品",
    "Packaging & Containers": "包裝容器", "Paper & Paper Products": "紙業", "Personal Services": "個人服務", "Pharmaceutical Retailers": "藥局",
    "Pollution & Treatment Controls": "污染防治", "Publishing": "出版", "REIT - Diversified": "REIT 綜合", "REIT - Healthcare Facilities": "REIT 醫療設施",
    "REIT - Hotel & Motel": "REIT 旅館", "REIT - Industrial": "REIT 工業", "REIT - Mortgage": "REIT 房貸", "REIT - Office": "REIT 辦公室",
    "REIT - Residential": "REIT 住宅", "REIT - Retail": "REIT 零售", "REIT - Specialty": "REIT 特殊", "Railroads": "鐵路",
    "Real Estate - Development": "不動產開發", "Real Estate - Diversified": "綜合不動產", "Real Estate Services": "不動產服務",
    "Recreational Vehicles": "休旅車與遊艇", "Rental & Leasing Services": "租賃服務", "Residential Construction": "住宅營建",
    "Resorts & Casinos": "度假村與賭場", "Restaurants": "餐飲", "Scientific & Technical Instruments": "科學與技術儀器",
    "Security & Protection Services": "保全與防護", "Semiconductor Equipment & Materials": "半導體設備與材料", "Semiconductors": "半導體",
    "Shell Companies": "空殼公司", "Silver": "白銀", "Software - Application": "應用軟體", "Software - Infrastructure": "基礎架構軟體",
    "Solar": "太陽能", "Specialty Business Services": "專業商業服務", "Specialty Chemicals": "特用化學", "Specialty Industrial Machinery": "特殊工業機械",
    "Specialty Retail": "專賣零售", "Staffing & Employment Services": "人力派遣", "Steel": "鋼鐵", "Telecom Services": "電信服務",
    "Textile Manufacturing": "紡織", "Thermal Coal": "動力煤", "Tobacco": "菸草", "Tools & Accessories": "工具與配件", "Travel Services": "旅遊服務",
    "Trucking": "卡車運輸", "Uranium": "鈾", "Utilities - Diversified": "綜合公用事業", "Utilities - Independent Power Producers": "獨立發電",
    "Utilities - Regulated Electric": "電力", "Utilities - Regulated Gas": "天然氣", "Utilities - Regulated Water": "水務",
    "Utilities - Renewable": "再生能源", "Waste Management": "廢棄物處理"}


def log(s: str) -> None:
    print(s, flush=True)


def _name(nm: str, sid: str) -> str:
    s = (nm or sid).strip()
    for _ in range(2):
        s = TAIL.sub("", s).strip(" -,")
    return s or sid


def _industry(sec, ind) -> str:
    """中文細產業；沒有細產業用中文大類。"""
    return INDUSTRY.get(ind or "") or SECTOR.get(sec or "") or ""


def _skip(sid: str, nm: str, ind) -> bool:
    """權證、SPAC 單位、權利、優先股、債券、空殼公司。合夥事業的「Units」（例如 AB）是普通持分，要留。"""
    if ind == "Shell Companies" or SKIP.search(nm or ""):
        return True
    return bool(re.search(r"(-\s*units?|\bunits?)\s*$", nm or "", re.I)) and sid.replace(".", "").endswith("U")


def _px(v):
    """股價留 4 位小數：公司資料庫的價格有還原權息（不是整數美分），只留 2 位時新高會被四捨五入成平手（例如 57.259 和 57.26）。"""
    if not v:
        return None
    return gpx._n(round(v, 4))


def _have() -> dict:
    try:
        return json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    except Exception:                                         # noqa: BLE001
        return {}


def _download(gz: Path) -> str | None:
    """下載美股資料庫；回傳資料庫更新時間。資料庫跟上次一樣新就回 None（不用重做）。"""
    tok = "".join((os.environ.get("ZF_STOCK_TOKEN") or "").split())
    gtok = "".join((os.environ.get("GITHUB_TOKEN") or "").split())
    old = gpx.TAG, gpx.ASSET
    gpx.TAG, gpx.ASSET = TAG, ASSET           # 借用 gpx 查 Release 的程式（同一套權杖規則），用完改回去
    try:
        cands = [(gpx.PUBLIC, gpx._asset(gpx.PUBLIC, (gtok, tok, "")))] + ([(gpx.REPO, gpx._asset(gpx.REPO, (tok,)))] if tok else [])
    finally:
        gpx.TAG, gpx.ASSET = old
    cands = [(r, x) for r, x in cands if x]
    if not cands:
        raise RuntimeError("兩個倉庫都拿不到美股資料庫資訊")
    repo, (url, upd, h) = max(cands, key=lambda c: c[1][1])
    if upd and upd == _have().get("upd") and _have().get("fmt") == FMT:
        log(f"  美股資料庫沒有更新（{upd}），沿用現有的")
        return None
    with urllib.request.urlopen(urllib.request.Request(url, headers=dict(h, Accept="application/octet-stream")), timeout=900) as r, open(gz, "wb") as w:
        shutil.copyfileobj(r, w)
    log(f"  美股資料庫已下載（{repo}，更新於 {upd}）")
    return upd or "?"


def build(c, upd: str) -> int:
    # 美國休市日（感恩節、勞動節…）資料庫偶爾留下幾檔零星的資料，不算交易日：只留檔數有最多那天三成以上的日子
    cnt = c.execute("SELECT date, COUNT(*) FROM us_daily_price GROUP BY date ORDER BY date DESC LIMIT ?", (KEEP + 40,)).fetchall()
    top = max((n for _, n in cnt), default=0)
    ds = [d for d, n in cnt if n >= top * 0.3][:KEEP + 25][::-1]
    if len(ds) < 30:
        log("  [注意] 美股資料庫沒有股價")
        return 0
    have = _have().get("last") or ""
    if ds[-1] < have:
        log(f"  [注意] 下載的美股資料庫只到 {ds[-1]}，比現有的 {have} 舊，沿用現有的")
        return 0
    info, keep_ids, sect = {}, set(), {}
    for sid, nm, sec, ind, c2 in c.execute("SELECT stock_id, stock_name, sector, industry, custom_industry2 FROM us_stock_info"):
        if not sid or _skip(sid, nm, ind):
            continue
        th = (c2 or "").strip()
        info[sid] = [_name(nm, sid), _industry(sec, ind)] + ([th] if th and th != "-" else [])   # 第三個是藏鋒自訂主題（有的才有）
        if sec:
            sect[sid] = sec   # 2026-12-07 美股產業觀測：大產業（英文 11 類，前端翻成中文）
    di = {d: i for i, d in enumerate(ds)}
    rows: dict[str, list] = {}
    for sid, d, o, h, lo, cl, v in c.execute(
            "SELECT stock_id, date, open_price, high_price, low_price, close_price, volume FROM us_daily_price WHERE date >= ?", (ds[0],)):
        if sid in info and d in di and cl:
            rows.setdefault(sid, [None] * len(ds))[di[d]] = (o, h, lo, cl, v or 0)
    OUT.mkdir(parents=True, exist_ok=True)
    days = ds[-KEEP:]
    out: dict[str, dict] = {d: {} for d in days}
    for sid, R in rows.items():
        for k in range(len(ds) - len(days), len(ds)):
            r = R[k]
            if not r:
                continue
            out[ds[k]][sid] = [_px(r[0]), _px(r[1]), _px(r[2]), _px(r[3]), int(r[4]) // 1000]
            keep_ids.add(sid)
    n = sum(gpx._write(OUT / f"{d}.json", out[d]) for d in days)
    for f in OUT.glob("20??-??-??.json"):
        if f.stem not in out:          # 太舊的、休市日誤留的都刪掉
            f.unlink()
    spx = {d: gpx._n(round(v, 2)) for d, v in c.execute("SELECT date, sp500 FROM us_market_index WHERE date >= ? ORDER BY date", (days[0],)) if v}
    gpx._write(OUT / "index.json", {"upd": upd, "fmt": FMT, "last": days[-1], "stocks": {s: info[s] for s in sorted(keep_ids)}, "spx": spx,
                                     "sector": {s: sect[s] for s in sorted(keep_ids) if s in sect}})
    log(f"  美股股價：{days[0]} ~ {days[-1]}（{len(days)} 天、{len(keep_ids)} 檔，更新 {n} 個檔）")
    return len(days)


def main(argv: list | None = None) -> int:
    argv = list(argv or [])
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "us.db"
        try:
            if "--db" in argv:
                src = Path(argv[argv.index("--db") + 1])
                upd = "local"
                if src.suffix == ".gz":
                    with gzip.open(src, "rb") as r, open(db, "wb") as w:
                        shutil.copyfileobj(r, w)
                else:
                    db = src
            else:
                gz = Path(td) / "us.db.gz"
                upd = _download(gz)
                if not upd:
                    return 0
                with gzip.open(gz, "rb") as r, open(db, "wb") as w:
                    shutil.copyfileobj(r, w)
                gz.unlink()
        except Exception as e:                                # noqa: BLE001
            log(f"  [注意] 美股資料庫下載失敗（{type(e).__name__} {getattr(e, 'code', '')}），美股篩選沿用上次的")
            return 0
        c = sqlite3.connect(db)
        try:
            build(c, upd)
        finally:
            c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
