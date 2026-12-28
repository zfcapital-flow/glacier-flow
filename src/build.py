#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
資金流向 x 藏鋒選股 對照工具
============================
以 Tide 潮汐 (tide-tw.app) 的法人資金流向為底，
把藏鋒選股站 (glaciercapitaltw-tech.github.io/glacier) 當日篩選結果疊為標記層。

規格：docs/規格-2026-09-23.md

用法：
    python build.py                       # 最新可用日期
    python build.py 2026-09-22            # 指定日期
    python build.py 2026-09-21 2026-09-22 # 多日
    python build.py --force 2026-09-22    # 忽略本機快取，重新下載

定位：本機自用分析工具。Tide 為第三方商業產品，產出的 HTML 不應對外發佈。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------- 設定

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "output"

TIDE = "https://tide-tw.app"
GLACIER = "https://glaciercapitaltw-tech.github.io/glacier"

# 漲跌配色。True = 綠漲紅跌（與藏鋒選股站一致，美股慣例）
#              False = 紅漲綠跌（台股慣例，與 Tide 預設一致）
GREEN_IS_UP = True

UA = {"User-Agent": "Mozilla/5.0 (glacier-tide-overlay; local analysis)"}
TIMEOUT = 60


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------- 下載

_MEM: dict = {}   # 單次執行內的記憶體快取：同一次跑多天時，大檔只抓一次


def http_get(url: str, retries: int = 5) -> bytes:
    """下載，失敗時重試。大檔（index.json 1.9MB）偶發連線重置，非程式錯誤。"""
    if url in _MEM:
        return _MEM[url]
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                raw = r.read()
            _MEM[url] = raw
            return raw
        except urllib.error.HTTPError:
            raise                      # 404 等要往上拋，由呼叫端判斷
        except Exception as e:         # 連線重置／逾時 → 重試
            last = e
            if attempt < retries:
                wait = min(2 ** attempt, 20)
                log(f"  [重試 {attempt}/{retries - 1}] {url.rsplit('/', 1)[-1]}：{type(e).__name__}，{wait}s 後再試")
                time.sleep(wait)
    raise SystemExit(f"[中止] 下載失敗（已重試 {retries} 次）：{url}  |  {last}")


def fetch_json(url: str, cache: Path, force: bool = False):
    """下載並快取 JSON。已存在且非 force 時直接讀本機。

    2026-11-19 使用者：對外版不再上網抓選股站（GLACIER）——股票清單與篩選紀錄改由 gpx.py 從公司私人倉庫的資料庫寫到本機，
    這裡一律讀本機那份；沒有就當空的，不讓建置中斷。"""
    if url.startswith(GLACIER):
        if cache.exists():
            raw = cache.read_bytes()
            _MEM.setdefault(url, raw)
            return json.loads(raw.decode("utf-8"))
        return {} if url.endswith("index.json") else []
    if cache.exists() and not force:
        raw = cache.read_bytes()
        _MEM.setdefault(url, raw)        # 同一次執行的後續日期可重用，免得重抓大檔
        return json.loads(raw.decode("utf-8"))
    _MEM.pop(url, None)      # force 必須真的重抓：記憶體快取不能擋在前面
    raw = http_get(url)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(raw)
    return json.loads(raw.decode("utf-8"))


def tide_latest_date() -> str:
    """讀 Tide latest.json 取得目前最新可用日期。"""
    return json.loads(http_get(f"{TIDE}/data/latest.json").decode("utf-8"))["date"]


# ---------------------------------------------------------------- 載入

SCREENER = {"vcp": "VCP", "sx": "三線開花", "vol": "量大強漲"}


def load_day(date: str, force: bool = False) -> dict:
    """抓齊某一天所需的四份 JSON。Tide 該日不存在即中止（不 fallback 到別天）。"""
    day_dir = DATA_DIR / date
    month = date[:7]

    try:
        tide = fetch_json(f"{TIDE}/data/{date}.json", day_dir / "tide.json", force)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise SystemExit(
                f"\n[中止] Tide 沒有 {date} 的資料（HTTP 404）。\n"
                f"       可能是週末、假日，或當日尚未發佈（約 18:30 更新）。\n"
                f"       規格 §4：不自動改抓其他日期。\n"
            )
        raise

    if tide.get("date") != date:
        raise SystemExit(f"[中止] {date}.json 內含日期為 {tide.get('date')}，與檔名不符。")

    groups = fetch_json(f"{TIDE}/data/sector_groups.json", day_dir / "tide_sector_groups.json", force)
    names = fetch_json(f"{TIDE}/data/stock_names.json", day_dir / "tide_stock_names.json", force)

    # 藏鋒資料與日期無關（月檔含整月），共用快取即可。
    # 來源在使用者自家站上、歷史回溯至 2024-01，不像 Tide 有「現在不存就補不回來」的問題。
    gdir = DATA_DIR / "_glacier"
    # index.json 一律重抓：它是月份與股票清單的來源，過期會讓整條鏈跟著錯
    # （本機那份 generated_at 停在 2026-09-23，正好是選股站資料被清空那天）。
    index = fetch_json(f"{GLACIER}/data/index.json", gdir / "index.json", True)
    mon_url = f"{GLACIER}/data/months/{month}.json"
    mon = fetch_json(mon_url, gdir / f"{month}.json", force)

    # 正確性檢查：共用快取可能是舊的，不含所請求的日期 -> 強制重抓一次
    if not any(r.get("d") == date for r in mon):
        log(f"  共用快取不含 {date}，重新下載月檔")
        mon = fetch_json(mon_url, gdir / f"{month}.json", force=True)
        if not any(r.get("d") == date for r in mon):
            log(f"  [注意] 藏鋒 {month} 月檔中沒有 {date} 的選股紀錄（該日可能無選股結果）")

    return {"tide": tide, "groups": groups, "names": names, "index": index, "month": mon}


# ---------------------------------------------------------------- 合併

def build_model(date: str, src: dict) -> dict:
    tide, index, month = src["tide"], src["index"], src["month"]
    gstocks = index.get("stocks", {})

    # --- 藏鋒當日台股選股（規格 §3.2：三種篩選器都算）
    picks: dict[str, dict] = {}
    for rec in month:
        if rec.get("d") != date:
            continue
        sid = rec.get("id")
        meta = gstocks.get(sid)
        if not meta or meta.get("m") != "tw":   # 月檔含美股，須過濾
            continue
        p = picks.setdefault(sid, {
            "name": meta.get("n", sid),
            "gsector": meta.get("i", ""),
            "types": [], "strong": False, "newhigh": False, "r": None,
        })
        t = rec.get("t")
        if t and t not in p["types"]:
            p["types"].append(t)
        p["strong"] = p["strong"] or bool(rec.get("s"))
        p["newhigh"] = p["newhigh"] or bool(rec.get("h"))
        if rec.get("r") is not None:
            p["r"] = rec["r"]

    # 藏鋒選股站本身的最新日期（用於 16:00-18:30 落差橫幅）
    glacier_latest = max((r["d"] for r in month), default=date)

    # --- 股名：Tide 為主，藏鋒補位
    raw_names = src.get("names") or {}
    names: dict[str, str] = {}
    if isinstance(raw_names, dict):
        for k, v in raw_names.items():
            names[str(k)] = v if isinstance(v, str) else (v or {}).get("name", str(k))
    for sid, meta in gstocks.items():
        names.setdefault(sid, meta.get("n", sid))

    # --- 板塊 -> 大分類
    group_of: dict[str, str] = {}
    for gname, members in (src["groups"] or {}).items():
        for s in members:
            group_of[s] = gname

    sd = tide.get("stock_data", {})

    def stock_row(sid: str) -> dict:
        d = sd.get(sid) or {}
        p = picks.get(sid)
        return {
            "id": sid,
            "name": names.get(sid, sid),
            "price": d.get("price"),
            "chg": d.get("chg_1d"),
            "n1": d.get("net_1d_yi"),
            "n5": d.get("net_5d_yi"),
            "n20": d.get("net_20d_yi"),
            "streak": d.get("inflow_streak"),
            "fh": d.get("foreign_hold_pct"),
            "badge": d.get("anomaly_badge") or "",
            # 標記層
            "hit": bool(p),
            "types": p["types"] if p else [],
            "strong": p["strong"] if p else False,
            "newhigh": p["newhigh"] if p else False,
            "r20": p["r"] if p else None,
            "gsector": p["gsector"] if p else "",
        }

    sectors = []
    for s in tide.get("sectors", []):
        members = [m for m in s.get("stocks", []) if m]
        rows = [stock_row(m) for m in members]
        rows.sort(key=lambda x: (x["n5"] is None, -(x["n5"] or 0)))
        hits = sum(1 for r in rows if r["hit"])
        sectors.append({
            "name": s.get("name", ""),
            "group": group_of.get(s.get("name", ""), "其他"),
            "n1": s.get("net_1d_yi"), "n5": s.get("net_5d_yi"), "n20": s.get("net_20d_yi"),
            "chg1": s.get("chg_1d"), "chg5": s.get("chg_5d"),
            "pos": s.get("position"), "streak": s.get("inflow_streak"),
            "total": len(rows), "hits": hits, "stocks": rows,
        })
    sectors.sort(key=lambda x: (x["n5"] is None, -(x["n5"] or 0)))

    # 藏鋒選股未出現在任何 Tide 板塊者（規格 §8 誠實標示）
    in_sector = {r["id"] for s in sectors for r in s["stocks"] if r["hit"]}
    orphans = [stock_row(sid) for sid in picks if sid not in in_sector]

    return {
        "date": date,
        "updated_at": tide.get("updated_at", ""),
        "market_chg": tide.get("market_chg_1d"),
        "glacier_latest": glacier_latest,
        "lag": glacier_latest > date,
        "pick_count": len(picks),
        "pick_in_tide": sum(1 for sid in picks if sid in sd),
        "sector_hit": sum(1 for s in sectors if s["hits"] > 0),
        "sector_total": len(sectors),
        "sectors": sectors,
        "orphans": orphans,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "green_up": GREEN_IS_UP,
        "screener": SCREENER,
    }


# ---------------------------------------------------------------- 緊湊編碼

def compact(m: dict) -> dict:
    """把單日模型壓成內嵌用的緊湊形式。

    兩個省法：個股只存一份（原本每個板塊各存一份，跨板塊重複約 12%），
    以及用陣列取代物件（省掉重複 2000 多次的欄位名）。實測 445KB -> 143KB。
    順序必須與 template.html 的 expand() 完全一致。
    """
    def enc(y):
        """個股的緊湊編碼。**順序必須與 template.html 的 expand() 一致。**
        原本板塊與孤兒兩處各寫一份，縮排不同、容易改一邊漏一邊，故抽成同一個函式。
        末九欄是自建版才有的：法人分項（外資／投信／自營近 5 日）、
        融資融券（融資餘額、融券餘額、融資5日變化、券資比），
        以及 2026-09-30 加的成交金額（億）與法人買超佔成交金額比重（%）。
        Tide 版為 None。"""
        return [
            y["name"], y["price"], y["chg"], y["n1"], y["n5"], y["n20"],
            y["streak"], y["fh"], 1 if y["hit"] else 0, y["types"],
            1 if y["strong"] else 0, 1 if y["newhigh"] else 0, y["r20"],
            y.get("fg5"), y.get("it5"), y.get("dl5"),
            y.get("mg"), y.get("sh"), y.get("mg5"), y.get("sr"),
            y.get("amt"), y.get("fpct"), y.get("c5"),
            y.get("vol"), y.get("v1"), y.get("pvol"),
            y.get("f1"), y.get("t1"),
        ]

    stocks = {}
    for sec in m["sectors"]:
        for y in sec["stocks"]:
            stocks.setdefault(y["id"], enc(y))
    for y in m["orphans"]:
        stocks.setdefault(y["id"], enc(y))
    # 10~12 是自建版獨有的法人分項（Tide 版沒有 → None，前端整欄不顯示）。
    # 新欄位一律接在最後面，不要插在中間——前端是位置解碼，插中間會整排錯位。
    sectors = [[s["name"], s["group"], s["n1"], s["n5"], s["n20"], s["chg1"],
                s["chg5"], s["pos"], s["streak"], [y["id"] for y in s["stocks"]],
                s.get("fg5"), s.get("it5"), s.get("dl5"), s.get("rs5"),
                s.get("mgv5")]
               for s in m["sectors"]]
    return {
        "date": m["date"], "updated_at": m["updated_at"], "market_chg": m["market_chg"],
        "partial": 1 if m.get("partial") else 0,
        "market_idx": m.get("market_idx"), "market_chg5": m.get("market_chg5"),
        "margin_ok": m.get("margin_ok"),
        "glacier_latest": m["glacier_latest"], "pick_count": m["pick_count"],
        "stocks": stocks, "sectors": sectors,
        "orphans": [y["id"] for y in m["orphans"]],
    }


HIST_MONTHS = 60         # 入選紀錄回溯幾個月（每月檔約 1~2MB，一次抓完永久快取）
HIST_FROM = "2024-01"   # 2026-11-06 使用者：全部統一從 2024-01 開始（選股站最早就是 2024-01；原本只抓最近 12 個月，「首次入選」會被截在 2025-12）
# 為什麼是 12 不是 6：選股站的新舊判斷要往回看 20 個交易日（NEW_STOCK_LOOKBACK），
# 只讀 6 個月的話，最早那 20 個交易日湊不滿回看視窗，該段的新舊「無法判斷」。
# 而且一檔股票可能好幾個月才出現一次（實測志聖的三線開花上一次在 4 月以前），
# 視窗太短會把「很久沒出現」誤報成「沒有資料」。選股站本身有 20 個月（2024-01 起）。

TYPE_BIT = {"strong": 1, "newhigh": 2, "sx": 4, "vol": 8}


def build_history(index: dict, months: int = HIST_MONTHS, force: bool = False) -> dict:
    """每檔股票「被選股系統選到過的所有日期」。

    這跟 Tide 的資金資料是兩件事：選股站月檔有完整歷史（回溯到 2024-01），
    而我們只會保留少數幾天的 Tide 快照。拿到一檔陌生股票時，第一個問題是
    「它什麼時候開始被篩到的」，那個答案只在這裡。

    以 bitmask 編碼篩選器（強勢1 / 新高2 / 三線開花4 / 量大強漲8），
    日期存索引而非字串，避免成品 HTML 過胖。
    """
    gstocks = index.get("stocks", {})
    avail = [m for m in index.get("months", [])[:months] if m >= HIST_FROM]
    gdir = DATA_DIR / "_glacier"

    # 當月月檔每天都在長（選股站每個交易日往裡面追加紀錄），
    # 但 fetch_json 的規則是「檔案存在就不重抓」——於是本機會一直用舊快照。
    # 2026-09-30 實測：GAS 版（每次重抓）顯示友達 VCP 已於 09-24 結束，
    # 本機版卻還標「仍在榜」，差異就是這個。已結束的月份內容不會再變，跳過沒問題；
    # 當月一律強制重抓。
    cur_month = datetime.now().strftime("%Y-%m")
    recs = []
    for m in sorted(avail):
        recs += fetch_json(f"{GLACIER}/data/months/{m}.json", gdir / f"{m}.json",
                           force or m >= cur_month)

    by_stock: dict[str, dict[str, int]] = {}
    for r in recs:
        sid = r.get("id")
        meta = gstocks.get(sid)
        if not meta or meta.get("m") != "tw":
            continue
        d, t = r.get("d"), r.get("t")
        bits = by_stock.setdefault(sid, {})
        v = bits.get(d, 0)
        if t == "sx":
            v |= TYPE_BIT["sx"]
        elif t == "vol":
            v |= TYPE_BIT["vol"]
        else:
            if r.get("s"):
                v |= TYPE_BIT["strong"]
            if r.get("h"):
                v |= TYPE_BIT["newhigh"]
        bits[d] = v

    all_dates = sorted({d for v in by_stock.values() for d in v})
    di = {d: i for i, d in enumerate(all_dates)}
    picks = {sid: sorted(([di[d], v] for d, v in v0.items()), key=lambda x: x[0])
             for sid, v0 in by_stock.items()}
    # 選股站自己的篩選日（2026-10-30 使用者問 6865 為什麼不是「新」）：all_dates 只算台股紀錄，
    # 台股休市、美股開盤那幾天（10/9、10/23、10/26）只有美股紀錄，就被漏掉 → 「新」往回看 20 天時多看了 3 天。
    # 選股站的 isNewStock 是用全部紀錄的日期算，所以另外存一份給 screenerNew 用（dates 維持原樣，其他功能不受影響）。
    sdays = sorted({r.get("d") for r in recs if r.get("d")})
    return {"months": sorted(avail), "dates": all_dates, "picks": picks, "sdays": sdays}


def available_dates() -> list:
    """data/ 底下已快取的日期（含 Tide 原始檔的才算數）。"""
    if not DATA_DIR.exists():
        return []
    out = []
    for p in DATA_DIR.iterdir():
        if p.is_dir() and len(p.name) == 10 and (p / "tide.json").exists():
            try:
                datetime.strptime(p.name, "%Y-%m-%d")
                out.append(p.name)
            except ValueError:
                pass
    return sorted(out)


# ---------------------------------------------------------------- 輸出

SRC_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = SRC_DIR / "template.html"
CHART_PATH = SRC_DIR / "chart.js"
PANEL_PATH = SRC_DIR / "panel.js"

# 「本機先改、說上線才上線」（使用者 2026-10-16）。
# 排程（daily.py）設 FLOW_RELEASE=1，只用 release/ 裡已核准的畫面；
# src/ 的是工作中的版本，本機預覽（selfbuilt / fast_render）照用 src/。
# 核准上線＝ python src/release.py（把 src/ 的版本複製進 release/ 並部署）。
RELEASE_DIR = ROOT / "release"
if os.environ.get("FLOW_RELEASE") == "1" and (RELEASE_DIR / "template.html").exists():
    TEMPLATE_PATH = RELEASE_DIR / "template.html"
    CHART_PATH = RELEASE_DIR / "chart.js"
    PANEL_PATH = RELEASE_DIR / "panel.js"


def _trim_single(bundle: dict) -> dict:
    """單檔版（output/ 雙擊開啟用）只留最近 N 天的逐日資料（2026-12-23 使用者）。
    N 由環境變數 FLOW_SINGLE_DAYS 決定，預設 30；設 0 表示不裁（完整版）。
    只裁 dates／days／trend／gwrd 這幾個以日期為鍵的項目；上線的 web/ 是另一條建置，不經過這裡，完全不受影響。
    回傳新字典，不改動傳進來的 bundle（last_bundle.json 仍是完整版）。"""
    try:
        n = int(os.environ.get("FLOW_SINGLE_DAYS", "30"))
    except ValueError:
        n = 30
    dates = bundle.get("dates") or []
    if n <= 0 or len(dates) <= n:
        return bundle
    keep = set(dates[-n:])
    out = dict(bundle)
    out["dates"] = dates[-n:]
    for k in ("days", "trend", "gwrd"):
        v = bundle.get(k)
        if isinstance(v, dict):
            out[k] = {d: x for d, x in v.items() if d in keep}
    return out


def fill_extras(tpl: str) -> str:
    """換掉小精靈台詞、每日圖卡這兩個佔位字。單檔版（render）和上架版（web.py）都要走這個，漏換頁面會直接報錯。"""
    _sl = SRC_DIR / "sprite" / "lines.json"   # 講師小精靈台詞（去掉 _readme 後內嵌；缺檔＝null）
    _sd = json.loads(_sl.read_text(encoding="utf-8")) if _sl.exists() else None
    if _sd:
        _sd.pop("_readme", None)
    tpl = tpl.replace("__SPRITE_LINES__", json.dumps(_sd, ensure_ascii=False, separators=(",", ":")).replace("</", r"<\/"))
    _cj = DATA_DIR / "_cards" / "index.json"   # 每日圖卡清單（建置時內嵌一份當初始值；缺檔＝null）
    _cd = json.loads(_cj.read_text(encoding="utf-8")) if _cj.exists() else None
    tpl = tpl.replace("__CARDS_BOOT__", json.dumps(_cd, ensure_ascii=False, separators=(",", ":")).replace("</", r"<\/"))
    return tpl


def render(bundle: dict) -> str:
    """把模板、泡泡圖程式與多日資料打包成單一自足 HTML。

    刻意內嵌而非外部引用 chart.js：成品要能雙擊開啟、複製到任何地方都不會壞。
    """
    bundle = _trim_single(bundle)
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    tpl = tpl.replace("__CHART_JS__", CHART_PATH.read_text(encoding="utf-8"))
    tpl = tpl.replace("__PANEL_JS__", PANEL_PATH.read_text(encoding="utf-8"))
    tpl = tpl.replace("__MEMBER_WATCHLISTS_JS__", (SRC_DIR / "member_watchlists.js").read_text(encoding="utf-8"))
    tpl = fill_extras(tpl)
    payload = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"))
    # 避免 JSON 內容提前關閉 <script> 標籤
    payload = payload.replace("</", r"<\/")
    latest = bundle["dates"][-1] if bundle["dates"] else ""
    return (tpl.replace("__DATE__", latest)
               .replace("__DATA_SCRIPTS__", "")
               .replace("__DATA__", payload))


# ---------------------------------------------------------------- 主流程

def run(date: str, force: bool = False) -> dict:
    log("")
    log(f"--- {date} ---")
    src = load_day(date, force)
    m = build_model(date, src)

    # 自我檢查（規格 section 4：絕不跨日 join）
    assert src["tide"]["date"] == date, "Tide 日期與請求不符"
    if m["pick_count"] and m["pick_in_tide"] != m["pick_count"]:
        miss = m["pick_count"] - m["pick_in_tide"]
        log(f"  [注意] 藏鋒選股 {m['pick_count']} 檔，其中 {miss} 檔不在 Tide 個股資料中")
    if m["lag"]:
        log(f"  [注意] 藏鋒已更新至 {m['glacier_latest']}，Tide 停在 {date}")
        log(f"         本頁以 {date} 對 {date} 對齊，未跨日合併")

    log(f"  藏鋒選股 {m['pick_count']} 檔　有命中的板塊 {m['sector_hit']}/{m['sector_total']}")

    hit = [s for s in m["sectors"] if s["hits"] > 0]
    log("  資金流入前三（有命中）：")
    for s in [x for x in hit if (x["n5"] or 0) > 0][:3]:
        log(f"    {s['name']:<18} 5日 {s['n5']:>8.1f} 億   命中 {s['hits']}/{s['total']}")
    out_flow = sorted([x for x in hit if (x["n5"] or 0) < 0], key=lambda x: x["n5"])[:3]
    if out_flow:
        log("  技術面命中但資金流出：")
        for s in out_flow:
            log(f"    {s['name']:<18} 5日 {s['n5']:>8.1f} 億   命中 {s['hits']}/{s['total']}")

    return m


OUT_FILE = "資金流向選股對照.html"


def build_bundle(days_limit: int = 0) -> Path:
    """把 data/ 底下所有已快取的日期打包成單一 HTML（含日期下拉）。"""
    dates = available_dates()
    if days_limit > 0:
        dates = dates[-days_limit:]
    if not dates:
        raise SystemExit("[中止] data/ 底下沒有任何已快取的日期，先跑一次指定日期。")

    log("")
    log(f"--- 打包 {len(dates)} 天 ---")
    days, empty = {}, []
    for d in dates:
        m = build_model(d, load_day(d))
        if m["pick_count"] == 0:
            # 2026-09-23 曾發生選股站台股資料被整批清空（見規格 §10）。
            # 把 0 檔的日子放進成品，畫面上看起來只像「那天沒篩到東西」，
            # 會把上游故障偽裝成正常結果。寧可排除並大聲說。
            empty.append(d)
            log(f"  {d}  藏鋒   0 檔  <<< 排除")
            continue
        days[d] = compact(m)
        log(f"  {d}  藏鋒 {m['pick_count']:>3} 檔")

    if empty:
        log("")
        log(f"  [警告] 下列日期的藏鋒選股是 0 檔，已排除出成品：{', '.join(empty)}")
        log(f"         0 檔通常代表選股站上游故障，而不是當天真的沒篩到。")
        log(f"         Tide 資料已快取，選股站修好後重跑即可補回。")
        log("")

    if not days:
        raise SystemExit("[中止] 所有日期的藏鋒選股都是 0 檔，不產生成品。")

    dates = [d for d in dates if d in days]

    # 入選紀錄（選股站完整歷史，與 Tide 快照無關）
    index = fetch_json(f"{GLACIER}/data/index.json", DATA_DIR / "_glacier" / "index.json", True)
    hist = build_history(index)
    if hist["dates"]:
        log(f"  入選紀錄 {len(hist['picks'])} 檔　涵蓋 {hist['months'][0]} ~ {hist['months'][-1]}"
            f"（{len(hist['dates'])} 個交易日）")

    # 集保（週更，與日期無關）：一份給所有日期共用
    tdcc_path = DATA_DIR / "_tdcc" / "tdcc.json"
    tdcc = json.loads(tdcc_path.read_text(encoding="utf-8")) if tdcc_path.exists() else {}
    if tdcc:
        latest_day = days[dates[-1]]
        picked = {sid for sid, a in latest_day["stocks"].items() if a[8]}
        hit = len(picked & set(tdcc))
        day = max((r["dates"][0] for r in tdcc.values() if r["dates"]), default="?")
        log(f"  集保 {len(tdcc)} 檔（資料日 {day}）　覆蓋當日選股 {hit}/{len(picked)} 檔")
    else:
        log("  [注意] 沒有集保資料，個股面板的籌碼區塊會留白。先跑 python src/tdcc.py")

    bundle = {
        "dates": dates,
        "days": days,
        "tdcc": tdcc,
        "hist": hist,
        "sector_total": len(days[dates[-1]]["sectors"]),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "green_up": GREEN_IS_UP,
        "screener": SCREENER,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / OUT_FILE
    out.write_text(render(bundle), encoding="utf-8")
    log(f"  -> output/{OUT_FILE}  ({out.stat().st_size/1024/1024:.1f} MB，{len(dates)} 天)")
    return out


def main(argv: list) -> int:
    force = "--force" in argv
    limit = 0
    for a in argv:
        if a.startswith("--days="):
            limit = int(a.split("=", 1)[1])
    dates = [a for a in argv if not a.startswith("-")]

    if not dates and "--rebuild" not in argv:
        d = tide_latest_date()
        log(f"未指定日期，使用 Tide 最新可用日期：{d}")
        dates = [d]

    for d in dates:
        try:
            datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            raise SystemExit(f"[中止] 日期格式須為 YYYY-MM-DD，收到：{d}")
        run(d, force)          # 下載並快取該日；成品在下面統一打包

    build_bundle(limit)
    log("")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
