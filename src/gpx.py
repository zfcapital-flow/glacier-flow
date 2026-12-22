"""選股站資料庫（2026-11-11 使用者：選股專區技術面改用選股站資料庫的股價，結果才會跟它一樣）。

2026-11-19 使用者：對外版不再依賴同事公開的倉庫（glaciercapitaltw-tech/glacier），改用公司自己的私人倉庫
zfcapital-stock/zf-stock-system（同一套選股程式，每天跑完把整個 SQLite 資料庫壓縮後放在 Release，標籤 db-backup）。
私人倉庫要金鑰才能下載：
  · 雲端（GitHub Actions）：Secret ZF_STOCK_TOKEN（GitHub 細粒度權杖，只給 zf-stock-system 的 Contents 唯讀）
  · 本機：沒有 ZF_STOCK_TOKEN 時改用已登入的 gh 指令（gh release download）
都拿不到就沿用上次存的檔，不會讓每日更新失敗。

從資料庫寫出三樣東西（內容沒變的檔不重寫，倉庫不會每天多一堆差異）：
  data/_gpx/YYYY-MM-DD.json：{代號: [開, 高, 低, 收, 成交量(張)]}   技術面（指標篩選）用
  data/_gpx/taiex.json：{日期: 加權指數}
  data/_glacier/index.json、data/_glacier/YYYY-MM.json：股票清單（名稱、產業、上市櫃）與每日篩選紀錄，
      格式跟原本選股站網站的 data/index.json、data/months/*.json 一樣，建置程式照舊讀，只是不再上網抓

  python src/gpx.py
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = "zfcapital-stock/zf-stock-system"
PUBLIC = "glaciercapitaltw-tech/glacier"   # 2026-11-22 使用者：私人倉庫停了，改用公開的；兩邊挑新的（見 _download）
TAG, ASSET = "db-backup", "zf_trend_full.db.gz"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "_gpx"
GDIR = ROOT / "data" / "_glacier"
KEEP = 330           # 技術面用 300 個交易日，多留一點
TYPE = {"sanxian": "sx", "vcp": "vcp", "volume_surge": "vol"}


def log(s: str) -> None:
    print(s, flush=True)


def _n(v):
    if v is None:
        return None
    v = float(v)
    return int(v) if v == int(v) else round(v, 4)


def _write(f: Path, obj) -> bool:
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    if f.exists() and f.read_text(encoding="utf-8") == s:
        return False
    f.write_text(s, encoding="utf-8")
    return True


def _asset(repo: str, toks=("",)):
    """回傳 (下載網址, 更新時間, headers)；拿不到回 None。toks 依序試，第一個成功的就用。

    2026-11-29 使用者：11/26 晚上公開倉庫的查詢沒帶權杖，被 GitHub 的次數限制擋掉（403），
    結果只剩私人倉庫 11/19 的舊資料庫可用。公開倉庫也改成帶權杖查（雲端用 Actions 自帶的 GITHUB_TOKEN），
    權杖不能用時才退回不帶權杖。
    """
    err = None
    for tok in dict.fromkeys(toks):
        h = {"Accept": "application/vnd.github+json", "User-Agent": "glacier-flow"}
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/tags/{TAG}", headers=h), timeout=60) as r:
                rel = json.loads(r.read().decode("utf-8"))
            a = next(x for x in rel.get("assets", []) if x.get("name") == ASSET)
            return a["url"], a.get("updated_at") or "", h
        except Exception as e:                                # noqa: BLE001
            err = e
    log(f"  {repo}：拿不到資料庫資訊（{type(err).__name__} {getattr(err, 'code', '')}）")
    return None


def _download(gz: Path) -> str:
    """下載資料庫到 gz；回傳用了哪種方式。失敗丟例外。

    2026-11-22 使用者：公司私人倉庫 11/19 之後停了，改用同事公開的倉庫（同一套程式、同樣的檔名）。
    兩邊都看，挑資料庫比較新的那一份；哪一邊停了都不會卡住。
    """
    tok = "".join((os.environ.get("ZF_STOCK_TOKEN") or "").split())   # 貼的時候多了空白或換行也照樣能用
    gtok = "".join((os.environ.get("GITHUB_TOKEN") or "").split())
    cands = [(PUBLIC, _asset(PUBLIC, (gtok, tok, "")))] + ([(REPO, _asset(REPO, (tok,)))] if tok else [])
    cands = [(r, x) for r, x in cands if x]
    if cands:
        repo, (url, upd, h) = max(cands, key=lambda c: c[1][1])
        h2 = dict(h, Accept="application/octet-stream")
        with urllib.request.urlopen(urllib.request.Request(url, headers=h2), timeout=600) as r, open(gz, "wb") as w:
            shutil.copyfileobj(r, w)
        return f"{repo}，資料庫更新於 {upd}"
    if tok:
        h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json", "User-Agent": "glacier-flow"}
        with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}", headers=h), timeout=60) as r:
            rel = json.loads(r.read().decode("utf-8"))
        a = next(x for x in rel.get("assets", []) if x.get("name") == ASSET)
        h2 = dict(h, Accept="application/octet-stream")
        with urllib.request.urlopen(urllib.request.Request(a["url"], headers=h2), timeout=600) as r, open(gz, "wb") as w:
            shutil.copyfileobj(r, w)
        return "金鑰"
    gh = shutil.which("gh")
    if not gh:
        raise RuntimeError("沒有 ZF_STOCK_TOKEN，也找不到 gh 指令")
    subprocess.run([gh, "release", "download", TAG, "-R", REPO, "-p", ASSET, "-O", str(gz), "--clobber"],
                   check=True, capture_output=True, timeout=600)
    return "gh"


def _have_prices() -> str:
    """目前存著的股價最新日期（沒有回空字串）。"""
    return max((f.stem for f in OUT.glob("20??-??-??.json")), default="")


def _have_filter() -> str:
    """目前存著的篩選紀錄最新日期（沒有回空字串）。"""
    try:
        return json.loads((GDIR / "index.json").read_text(encoding="utf-8")).get("last_date") or ""
    except Exception:                                         # noqa: BLE001
        return ""


def _prices(c) -> int:
    ds = [r[0] for r in c.execute("SELECT DISTINCT date FROM daily_price ORDER BY date DESC LIMIT ?", (KEEP,))][::-1]
    if not ds:
        log("  [注意] 選股站資料庫沒有股價")
        return 0
    have = _have_prices()
    if ds[-1] < have:                                         # 2026-11-29 使用者：下載到的資料庫比現有的舊，不蓋掉
        log(f"  [注意] 下載的資料庫股價只到 {ds[-1]}，比現有的 {have} 舊，技術面沿用現有的")
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    day: dict[str, dict] = {d: {} for d in ds}
    for sid, d, o, h, lo, cl, v in c.execute(
            "SELECT stock_id, date, open_price, high_price, low_price, close_price, volume FROM daily_price WHERE date >= ?", (ds[0],)):
        if d in day and cl is not None:
            day[d][sid] = [_n(o), _n(h), _n(lo), _n(cl), None if v is None else _n(round(float(v) / 1000, 3))]   # 2026-12-22 使用者：保留小數（成交不到 1 張的股票原本被捨成 0，跟選股站不一致）
    tx = {d: _n(v) for d, v in c.execute("SELECT date, taiex FROM market_index WHERE date >= ? ORDER BY date", (ds[0],)) if v is not None}
    n = sum(_write(OUT / f"{d}.json", day[d]) for d in ds)
    _write(OUT / "taiex.json", tx)
    for f in OUT.glob("20??-??-??.json"):                    # 太舊的刪掉
        if f.stem < ds[0]:
            f.unlink()
    log(f"  選股站股價：{ds[0]} ~ {ds[-1]}（{len(ds)} 天，更新 {n} 個檔）")
    return len(ds)


def _glacier(c) -> None:
    """股票清單＋每日篩選紀錄，寫成原本選股站網站的格式（index.json＋每月一檔）。"""
    GDIR.mkdir(parents=True, exist_ok=True)
    months: dict[str, list] = {}
    stock_ms: dict[str, set] = {}
    for d, t, sid, r20, s, h in c.execute(
            "SELECT filter_date, filter_type, stock_id, return_20d, is_strong_list, is_new_high_list FROM filter_result ORDER BY filter_date, stock_id, filter_type"):
        if not d or not sid or t not in TYPE:
            continue
        rec = {"d": d, "id": sid, "t": TYPE[t]}
        if s:
            rec["s"] = True
        if h:
            rec["h"] = True
        if r20 is not None:
            rec["r"] = round(float(r20) * 100, 2)
        months.setdefault(d[:7], []).append(rec)
        stock_ms.setdefault(sid, set()).add(d[:7])
    if not months:
        log("  [注意] 選股站資料庫沒有篩選紀錄，股票清單沿用上次的")
        return
    stocks = {}
    # 產業文字照原本選股站網站的寫法：有自訂（藏鋒主題）→「藏鋒 · 主題」；否則「大類 · 細類」（細類是「-」就只寫大類）
    def ind_of(cat, cat2, c1, c2):
        if c1 and c2:
            return f"{c1} · {c2}"
        if cat and cat2 and cat2 != "-":
            return f"{cat} · {cat2}"
        return cat or ""
    for sid, nm, cat, cat2, c1, c2, typ in c.execute(
            "SELECT stock_id, stock_name, industry_category, industry_category2, custom_industry1, custom_industry2, stock_type FROM stock_info"):
        if not sid:
            continue
        stocks[sid] = {"n": nm or sid, "m": "tw", "i": ind_of(cat, cat2, c1, c2), "e": typ or "", "ms": sorted(stock_ms.get(sid, ()), reverse=True)}
    allr = [r for m in months.values() for r in m]
    first, last = min(r["d"] for r in allr), max(r["d"] for r in allr)
    have = _have_filter()
    if last < have:                                           # 2026-11-29 使用者：下載到的資料庫比現有的舊，不蓋掉
        log(f"  [注意] 下載的資料庫篩選紀錄只到 {last}，比現有的 {have} 舊，股票清單沿用現有的")
        return
    idx = {"generated_at": last, "total_records": len(allr), "total_stocks": len(stocks),
           "first_date": first, "last_date": last, "months": sorted(months, reverse=True), "stocks": stocks}
    n = sum(_write(GDIR / f"{m}.json", recs) for m, recs in months.items())
    _write(GDIR / "index.json", idx)
    log(f"  選股站股票清單 {len(stocks)} 檔、篩選紀錄 {first} ~ {last}（更新 {n} 個月檔）")


def main(argv: list | None = None) -> int:
    with tempfile.TemporaryDirectory() as td:
        gz, db = Path(td) / "db.gz", Path(td) / "zf.db"
        try:
            how = _download(gz)
            with gzip.open(gz, "rb") as r, open(db, "wb") as w:
                shutil.copyfileobj(r, w)
        except Exception as e:                                # noqa: BLE001
            code = getattr(e, "code", "")
            hint = {401: "權杖無效或貼錯", 403: "權杖沒有這個倉庫的權限（或組織尚未核准）", 404: "找不到倉庫或 Release（權杖看不到私人倉庫時也是 404）"}.get(code, "")
            log(f"  [注意] 公司選股資料庫下載失敗（{type(e).__name__} {code} {hint}），技術面、股票清單沿用上次的")
            return 0
        log(f"  公司選股資料庫已下載（{how}）")
        c = sqlite3.connect(db)
        try:
            _prices(c)
            _glacier(c)
        finally:
            c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
