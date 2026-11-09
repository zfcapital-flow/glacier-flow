# -*- coding: utf-8 -*-
"""分點買賣超（主力進出前 15 名）——富邦證券 MoneyDJ 系統的公開頁面。

2026-10-20 使用者要做「分點籌碼」與「隔日沖分點」。

── 來源 ───────────────────────────────────────────────────
  https://fubon-ebrokerdj.fbs.com.tw/z/zc/zco/zco.djhtm?a=<代號>&e=<YYYY-M-D>&f=<YYYY-M-D>
  一檔一天一頁：買超前 15 名、賣超前 15 名分點（買進、賣出、買超張數、佔成交比重）。
  可以查指定日期。Big5。
  證交所官方「買賣日報表」每查一檔要驗證碼，不用（也不繞過）。

  10/20 實測跟「籌碼K線」App 的鉅橡（8074）買方 Top15 一致（凱基-台北 571、元大-竹科 188…）。

── 存法 ───────────────────────────────────────────────────
  data/_branch/<YYYY-MM-DD>/<代號>.json → {"buy": [[分點, 買進, 賣出, 買超]...], "sell": [[分點, 買進, 賣出, 賣超]...]}
  已抓過不重抓。這是第三方網站：固定間隔 GAP 秒、不併發。

  python src/branch_fetch.py --trial            # 試算用回補：近 20 天、每天大漲入選股 10 檔＋隔天
  python src/branch_fetch.py 2330 2026-10-20    # 單檔單日
"""
from __future__ import annotations

import html
import json
import os
import re
import ssl
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "_branch"
URL = "https://fubon-ebrokerdj.fbs.com.tw/z/zc/zco/zco.djhtm?a={sid}&e={d}&f={d}"
# 指定日期的查法當天還查不到（10/20 實測只有表頭）；當天用不帶日期的頁面
URL_TODAY = "https://fubon-ebrokerdj.fbs.com.tw/z/zc/zco/zco_{sid}.djhtm"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0"}
GAP = 2.0
_CTX = ssl.create_default_context()
_CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT


def log(m: str) -> None:
    print(m, flush=True)


def _num(s: str):
    s = (s or "").replace(",", "").strip()
    try:
        return int(float(s))
    except ValueError:
        return None


def fetch(sid: str, date: str) -> dict | None:
    """一檔一天。抓不到或日期對不上回 None。"""
    y, m, d = (int(x) for x in date.split("-"))
    from datetime import date as _date, datetime as _dt
    is_today = _date(y, m, d) == _date.today()
    # **當天的頁面晚上才可信**（2026-10-20 實測）：下午標題已經寫今天，內容卻還是前一天的。
    # 所以 20:00 前不抓當天；抓到的若跟前一個交易日一模一樣，也當成還沒更新（見 get()）。
    # 2026-10-27 使用者要 17:00 就抓：晚間偵測先用 2330 確認富邦真的換成今天（最後更新日＋內容跟前一天不同），
    # 才帶 BRANCH_EARLY=1 叫我；這時改用「指定日期」網址（有最後更新日可對），不用下午會給舊內容的當天頁。
    early = os.environ.get("BRANCH_EARLY") == "1"
    if is_today and _dt.now().hour < 20 and not early:
        return None
    u = URL_TODAY.format(sid=sid) if (is_today and not early) else URL.format(sid=sid, d=f"{y}-{m}-{d}")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40, context=_CTX) as r:
                t = r.read().decode("big5", "replace")
            break
        except Exception:                                      # noqa: BLE001
            if attempt == 2:
                return None
            time.sleep(3 * (attempt + 1))
    upd = re.search(r"最後更新日：(?:(\d{4})/)?(\d{1,2})/(\d{1,2})", t)
    if not upd or (int(upd.group(2)), int(upd.group(3))) != (m, d):
        return None                                            # 那天沒交易或資料還沒出
    buy, sell = [], []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        c = [re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", x)))
             for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if len(c) != 10 or _num(c[1]) is None:
            continue
        if c[0]:
            buy.append([c[0], _num(c[1]), _num(c[2]), _num(c[3])])
        if c[5]:
            sell.append([c[5], _num(c[6]), _num(c[7]), _num(c[8])])
    if not buy and not sell:
        return None                                            # 只有表頭＝還沒有資料，不要存
    return {"buy": buy, "sell": sell}


def get(sid: str, date: str) -> dict | None:
    f = OUT / date / f"{sid}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    rec = fetch(sid, date)
    time.sleep(GAP)
    if rec is not None:
        prev = sorted(p.name for p in OUT.glob("20??-??-??") if p.is_dir() and p.name < date)
        pf = OUT / prev[-1] / f"{sid}.json" if prev else None
        if pf and pf.exists() and json.loads(pf.read_text(encoding="utf-8")) == rec:
            return None                                        # 跟前一天一模一樣＝網站還沒換成今天的
    if rec is not None:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return rec


def fetch_range(sid: str, d1: str, d2: str) -> dict | None:
    """d1～d2 區間累計的買賣超前 15 名（富邦頁面的「自設區間」）。短沖率用：T 日大買後 T+1～T+5 有沒有賣。"""
    u = URL.replace("e={d}&f={d}", "e={a}&f={b}").format(
        sid=sid, a="-".join(str(int(x)) for x in d1.split("-")), b="-".join(str(int(x)) for x in d2.split("-")))
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40, context=_CTX) as r:
                t = r.read().decode("big5", "replace")
            break
        except Exception:                                      # noqa: BLE001
            if attempt == 2:
                return None
            time.sleep(3 * (attempt + 1))
    # 區間結尾還沒有資料時，網站**不會報錯，而是默默只給到最後更新日**
    # （2026-10-21 早上實測：查 10/15～10/21，回的其實是 10/15～10/20）。
    # 所以「最後更新日」必須 ≥ 區間結尾，否則當沒抓到。
    upd = re.search(r"最後更新日：(\d{4})/(\d{1,2})/(\d{1,2})", t)
    if not upd or tuple(int(x) for x in upd.groups()) < tuple(int(x) for x in d2.split("-")):
        return None
    buy, sell = [], []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        c = [re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", x)))
             for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if len(c) != 10 or _num(c[1]) is None:
            continue
        if c[0]:
            buy.append([c[0], _num(c[1]), _num(c[2]), _num(c[3])])
        if c[5]:
            sell.append([c[5], _num(c[6]), _num(c[7]), _num(c[8])])
    if not buy and not sell:
        return None
    return {"from": d1, "to": d2, "buy": buy, "sell": sell}


# ── 1 日／5 日籌碼（2026-10-21 使用者：1 日符合＝先試單；1 日＋5 日都符合＝可加碼）──
# 籌碼集中度＝（買超前 15 名合計 − 賣超前 15 名合計）÷ 期間成交量（張），跟籌碼K線的「集中度」同一算法。
# 5 日只替「1 日已經達標」的股票查（5 日只用來區分試單／加碼），省掉大半請求。
C1_MIN = 10.0          # 1 日集中度門檻（%）
C5_MIN = 5.0           # 5 日集中度門檻（%）
VOL_MIN = 200          # 成交量太小比例沒意義（同短沖佔比的防呆）


def conc(rec: dict | None, vol_lots: float | None) -> float | None:
    if not rec or not vol_lots or vol_lots < VOL_MIN:
        return None
    b = sum(x[3] or 0 for x in rec.get("buy", []))
    s = sum(abs(x[3] or 0) for x in rec.get("sell", []))
    return (b - s) / vol_lots * 100


_VOLC: dict = {}


def _vol(day: str, sid: str) -> float | None:
    """成交量（張），讀 data/_twse/<日>.json 的 [8]（股數）。每天的檔只讀一次。"""
    if day not in _VOLC:
        f = DATA / "_twse" / f"{day}.json"
        _VOLC[day] = (json.loads(f.read_text(encoding="utf-8")).get("stocks") or {}) if f.exists() else {}
    a = _VOLC[day].get(sid)
    return a[8] / 1000 if a and len(a) > 8 and a[8] else None


def conc5_day(D: str) -> None:
    """D 日 1 日集中度達標的股票 → 抓 D 往前 5 個交易日的區間（data/_branch/c5/<D>/<代號>.json）。"""
    twse = sorted(p.stem for p in (DATA / "_twse").glob("*.json"))
    if D not in twse or twse.index(D) < 4 or not (OUT / D).exists():
        return
    a5 = twse[twse.index(D) - 4]
    todo = []
    for f in (OUT / D).glob("*.json"):
        dst = OUT / "c5" / D / f.name
        if dst.exists():
            continue
        c1 = conc(json.loads(f.read_text(encoding="utf-8")), _vol(D, f.stem))
        if c1 is not None and c1 >= C1_MIN:
            todo.append((f.stem, dst))
    log(f"5 日籌碼：{D} 有 {len(todo)} 檔 1 日集中度達 {C1_MIN:g}% 以上，抓 {a5}～{D}")
    ok = 0
    for sid, dst in todo:
        rec = fetch_range(sid, a5, D)
        time.sleep(GAP)
        if rec is not None:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            ok += 1
    log(f"  完成 {ok}/{len(todo)}")


def trial_range(n_after: int = 5) -> None:
    """試算的每個 (股票, T 日)，補抓 T+1～T+n_after 的區間累計（存 data/_branch/range5/<T>/<代號>.json）。"""
    twse = sorted(p.stem for p in (DATA / "_twse").glob("*.json"))
    todo = []
    for dd in sorted(p for p in OUT.glob("20??-??-??") if p.is_dir()):
        d = dd.name
        if d not in twse:
            continue
        after = [x for x in twse if x > d][:n_after]
        if len(after) < 1:
            continue
        for f in dd.glob("*.json"):
            dst = OUT / "range5" / d / f.name
            # 只補「T 日」那一頁（試算時有抓隔天的才是 T 日），隔天那頁本身不需要
            if not dst.exists() and (OUT / after[0] / f.name).exists():
                todo.append((f.stem, d, after[0], after[-1], dst))
    log(f"短沖區間回補：{len(todo)} 頁（約 {len(todo) * (GAP + 0.5) / 60:.0f} 分鐘）")
    ok = 0
    for k, (sid, d, a, b, dst) in enumerate(todo, 1):
        rec = fetch_range(sid, a, b)
        time.sleep(GAP)
        if rec is not None:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            ok += 1
        if k % 25 == 0 or k == len(todo):
            log(f"  {k}/{len(todo)}　成功 {ok}")


def trial(days_back: int = 20, per_day: int = 10) -> None:
    """近 days_back 個交易日，每天挑「入選、而且當天漲幅最大」的 per_day 檔，抓當天與隔天。"""
    twse = sorted(p.stem for p in (DATA / "_twse").glob("*.json"))
    picks = {}
    for f in sorted((DATA / "_glacier").glob("20??-??.json"))[-5:]:
        for r in json.loads(f.read_text(encoding="utf-8")):
            picks.setdefault(r["d"], set()).add(r["id"])
    days = [d for d in twse if d in picks][-(days_back + 1):]
    todo = []
    for i, d in enumerate(days[:-1]):
        st = json.loads((DATA / "_twse" / f"{d}.json").read_text(encoding="utf-8")).get("stocks") or {}
        cand = [(sid, a[5]) for sid, a in st.items()
                if sid in picks[d] and len(sid) == 4 and sid.isdigit() and a[5] is not None]
        cand.sort(key=lambda x: -x[1])
        for sid, _ in cand[:per_day]:
            todo += [(sid, d), (sid, days[i + 1])]
    todo = list(dict.fromkeys(todo))
    left = [x for x in todo if not (OUT / x[1] / f"{x[0]}.json").exists()]
    log(f"分點試算回補：{len(days) - 1} 天 × {per_day} 檔＋隔天，共 {len(todo)} 頁，還要抓 {len(left)} 頁（約 {len(left) * (GAP + 0.5) / 60:.0f} 分鐘）")
    ok = 0
    for k, (sid, d) in enumerate(left, 1):
        if get(sid, d) is not None:
            ok += 1
        if k % 25 == 0 or k == len(left):
            log(f"  {k}/{len(left)}　成功 {ok}")


def daily() -> None:
    """每日（晚上那一輪）：
      a. 今天所有入選台股的分點（個股面板用）
      b. 昨天入選、今天沒入選的 → 今天的分點（算隔日沖要看「隔天」）
      c. 5 個交易日前抓過的 → T+1～T+5 區間（算短沖率）；只補那天有分點大買 ≥ 50 張的
    已抓過的跳過。富邦是第三方網站：固定間隔、不併發。"""
    twse = sorted(p.stem for p in (DATA / "_twse").glob("*.json"))
    if len(twse) < 7:
        return
    picks = {}
    for f in sorted((DATA / "_glacier").glob("20??-??.json"))[-2:]:
        for r in json.loads(f.read_text(encoding="utf-8")):
            if len(r["id"]) == 4 and r["id"].isdigit():
                picks.setdefault(r["d"], set()).add(r["id"])
    D, Y = twse[-1], twse[-2]
    wl = OUT / "watchlist.json"                      # 自選追蹤（庫存等），沒入選也每天抓
    watch = set(json.loads(wl.read_text(encoding="utf-8")).get("ids", [])) if wl.exists() else set()
    want = sorted(picks.get(D, set()) | picks.get(Y, set()) | watch)
    left = [sid for sid in want if not (OUT / D / f"{sid}.json").exists()]
    log(f"分點：{D} 要抓 {len(left)} 檔（今天入選 {len(picks.get(D, set()))}＋昨天入選 {len(picks.get(Y, set()))}，已抓過的跳過）")
    ok = 0
    for k, sid in enumerate(left, 1):
        if get(sid, D) is not None:
            ok += 1
        if k % 50 == 0 or k == len(left):
            log(f"  {k}/{len(left)}　成功 {ok}")
    if ok == 0 and left:
        log("  [注意] 一檔都沒抓到——富邦當天資料可能還沒出來，明天晚上會再補（已抓過的跳過）。")
    if ok:
        conc5_day(D)
    T = twse[-6]
    a5, b5 = twse[-5], twse[-1]
    todo = []
    for f in (OUT / T).glob("*.json") if (OUT / T).exists() else []:
        dst = OUT / "range5" / T / f.name
        if dst.exists():
            continue
        r = json.loads(f.read_text(encoding="utf-8"))
        if any((x[3] or 0) >= 50 for x in r.get("buy", [])):
            todo.append((f.stem, dst))
    log(f"短沖區間：{T} 的 {len(todo)} 檔，抓 {a5}～{b5}")
    for sid, dst in todo:
        rec = fetch_range(sid, a5, b5)
        time.sleep(GAP)
        if rec is not None:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def backfill_picks(n_days: int = 10) -> None:
    """最近 n_days 個交易日，每天「全部入選台股」的分點（新的日期先補），讓網頁切日期也看得到。"""
    twse = sorted(p.stem for p in (DATA / "_twse").glob("*.json"))
    picks = {}
    for f in sorted((DATA / "_glacier").glob("20??-??.json"))[-2:]:
        for r in json.loads(f.read_text(encoding="utf-8")):
            if len(r["id"]) == 4 and r["id"].isdigit():
                picks.setdefault(r["d"], set()).add(r["id"])
    for d in reversed(twse[-n_days:]):
        left = [sid for sid in sorted(picks.get(d, set())) if not (OUT / d / f"{sid}.json").exists()]
        log(f"{d}：入選 {len(picks.get(d, set()))} 檔，要補 {len(left)} 檔")
        ok = 0
        for sid in left:
            if get(sid, d) is not None:
                ok += 1
        log(f"  完成 {ok}/{len(left)}")


# 慢慢補抓全市場分點（2026-10-25 使用者：往前慢慢補齊，**保守為主、不要被擋是第一優先**）
NIGHT_GAP = 8.0          # 每檔至少間隔 8 秒，再加 0～4 秒隨機（平均約 10 秒，一小時約 350 檔）
NIGHT_JITTER = 4.0
NIGHT_BATCH = 250        # 每抓 250 檔休息 NIGHT_REST 秒
NIGHT_REST = 15 * 60
NIGHT_QUIET = (18, 30, 24, 0)   # 18:30～24:00 不抓：讓給晚上那一輪的正式抓取（入選股），兩份不要同時打富邦
NIGHT_FAIL_STOP = 8      # 連續 8 檔抓不到＝可能被擋 → 整輪停下，而且 12 小時內不再開始
NIGHT_COOLDOWN = 12 * 3600
NIGHT_STOP_HOUR = 8      # 只在半夜跑（沒帶 --now）時：早上 8 點停


def _net_ok() -> bool:
    """連得到一般網站嗎（用來分辨「網路斷了」跟「被富邦擋」）。"""
    for u in ("https://www.google.com", "https://www.cloudflare.com"):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=15, context=_CTX):
                return True
        except Exception:                                      # noqa: BLE001
            continue
    return False


def _quiet(now) -> bool:
    # 休市日不用讓路（晚上那一輪沒有新資料要抓）：data/_branch/night.noquiet 寫一個日期（YYYY-MM-DD），到那天為止都不讓路
    # （2026-10-25 使用者：今晚跟明天都休市，讓路時段也照抓）
    nq = OUT / "night.noquiet"
    try:
        if nq.exists() and now.strftime("%Y-%m-%d") <= nq.read_text(encoding="utf-8").strip():
            return False
    except OSError:
        pass
    h1, m1, h2, m2 = NIGHT_QUIET
    t = now.hour * 60 + now.minute
    return h1 * 60 + m1 <= t < h2 * 60 + m2


def night(days: int = 60, anytime: bool = False) -> None:
    """慢慢補抓全市場分點（2026-10-25 使用者：分點不要只有入選股，往前慢慢補齊，保守為主）。

    富邦分點頁可以查過去的日期，所以不必當天抓完：近 days 個交易日、還沒抓過的台股（四碼）全部補，
    新的日期先補、同一天成交值大的先補。已抓過的跳過，中途停了下次接著補。
    保守規則（不要被擋是第一優先）：一次只抓一檔、每檔間隔 8～12 秒（隨機）、每 250 檔休息 15 分鐘、
    18:30～24:00 不抓（晚上那一輪的正式抓取在跑）；連續 8 檔失敗就整輪停下，12 小時內不再開始（data/_branch/night.cool）。
    anytime=True（--now）：白天也跑；否則只跑到早上 8 點。
    不補 5 日籌碼（「1+5日籌碼」標籤 2026-10-25 拿掉）；短沖區間（算分點短沖率用）仍只做入選股。"""
    import random
    from datetime import datetime as _dt
    # 速度可用環境變數調（2026-10-25 使用者要試著加速；預設值是最保守的那組）
    global NIGHT_GAP, NIGHT_JITTER, NIGHT_BATCH, NIGHT_REST
    NIGHT_GAP = float(os.environ.get("BRANCH_GAP", NIGHT_GAP))
    NIGHT_JITTER = float(os.environ.get("BRANCH_JITTER", NIGHT_JITTER))
    NIGHT_BATCH = int(os.environ.get("BRANCH_BATCH", NIGHT_BATCH))
    NIGHT_REST = int(os.environ.get("BRANCH_REST", NIGHT_REST))
    cool = OUT / "night.cool"
    if cool.exists() and time.time() - cool.stat().st_mtime < NIGHT_COOLDOWN:
        log("慢慢補抓：上次疑似被擋，冷卻中（12 小時），這次不跑")
        return
    twse = sorted(p.stem for p in (DATA / "_twse").glob("*.json"))
    if not twse:
        return
    todo = []
    for D in reversed(twse[-days:]):
        st = json.loads((DATA / "_twse" / f"{D}.json").read_text(encoding="utf-8")).get("stocks", {})
        ids = [k for k in st if len(k) == 4 and k.isdigit() and not k.startswith("0")]
        ids.sort(key=lambda k: -((st[k][7] if len(st[k]) > 7 and st[k][7] else 0)))
        todo += [(D, k) for k in ids if not (OUT / D / f"{k}.json").exists()]
    if os.environ.get("BRANCH_NIGHT_MAX"):                      # 測試用：只抓前幾檔
        todo = todo[:int(os.environ["BRANCH_NIGHT_MAX"])]
    left = todo
    # 同時只跑一份：鎖檔 30 分鐘內有更新就當作有人在跑（休息 15 分鐘時也會定時碰一下鎖檔）
    lock = OUT / "night.lock"
    if lock.exists() and time.time() - lock.stat().st_mtime < 1800:
        log("慢慢補抓：已經有另一份在跑，這次略過")
        return
    lock.write_text(str(os.getpid()), encoding="utf-8")
    log(f"慢慢補抓：近 {days} 個交易日（{twse[-days]}～{twse[-1]}）還沒抓的 {len(left)} 檔次（每檔 {NIGHT_GAP:g}～{NIGHT_GAP + NIGHT_JITTER:g} 秒）")

    def nap(sec):                                               # 長休息時每 5 分鐘碰一下鎖檔
        end = time.time() + sec
        while time.time() < end:
            lock.touch()
            time.sleep(min(300, max(1, end - time.time())))

    ok = fail = run = 0
    try:
        for k, (D, sid) in enumerate(left, 1):
            now = _dt.now()
            if not anytime and NIGHT_STOP_HOUR <= now.hour < 20:
                log(f"  到 {NIGHT_STOP_HOUR} 點了，先停（抓了 {k - 1} 檔次，剩下下次接著補）")
                break
            if _quiet(now):
                log(f"  {now:%H:%M} 進入 18:30～24:00 讓路時段，休息到半夜")
                while _quiet(_dt.now()):
                    nap(300)
                log("  繼續補抓")
            rec = fetch(sid, D)
            lock.touch()
            if rec is not None:
                (OUT / D).mkdir(parents=True, exist_ok=True)
                (OUT / D / f"{sid}.json").write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                ok += 1; run = 0
            else:
                fail += 1; run += 1
                if run >= NIGHT_FAIL_STOP:
                    # 先分辨是「家裡網路斷了」還是「富邦擋我們」（2026-10-25 22:35 實際遇到：DNS 解析失敗，連 github 也連不上，
                    # 卻被當成被擋停了 12 小時）。連得到 Google 但抓不到富邦＝可能被擋 → 冷卻；連 Google 都不行＝網路斷 → 等 10 分鐘再試
                    if _net_ok():
                        cool.write_text(_dt.now().isoformat(), encoding="utf-8")
                        log(f"  [注意] 連續 {run} 檔抓不到、但網路正常，可能被富邦擋了 → 整輪停下，12 小時內不再開始")
                        break
                    log(f"  {_dt.now():%H:%M} 網路好像斷了（連 Google 也連不上），等 10 分鐘再試")
                    while not _net_ok():
                        nap(600)
                    log("  網路恢復，繼續補抓")
                    run = 0
            time.sleep(NIGHT_GAP + random.random() * NIGHT_JITTER)
            if k % 50 == 0:
                log(f"  {now:%m/%d %H:%M}　{k}/{len(left)}　成功 {ok}　失敗 {fail}")
            if k % NIGHT_BATCH == 0:
                log(f"  休息 {NIGHT_REST // 60} 分鐘")
                nap(NIGHT_REST)
    finally:
        log(f"慢慢補抓結束：成功 {ok}　失敗 {fail}")
        try:
            lock.unlink()
        except OSError:
            pass


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--night" in argv:
        # 排程用 pythonw 跑時沒有主控台，print 會直接消失 → 自己寫紀錄檔（2026-10-28 使用者：要看得到補到哪、為什麼停）
        # 手動用 Start-Process -RedirectStandardOutput 跑的照舊寫到它指定的檔
        logf = None
        if sys.stdout is None:
            from datetime import datetime as _dtl
            logf = open(OUT / f"night_{_dtl.now():%Y%m%d_%H%M}.log", "a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = logf
        nd = int(argv[argv.index("--days") + 1]) if "--days" in argv else 60
        if "--since" in argv:                        # 從某天起往後全補（2026-10-26 使用者：先補到 10 月初）
            since = argv[argv.index("--since") + 1]
            nd = len([p for p in (DATA / "_twse").glob("*.json") if p.stem >= since])
        night(nd, anytime="--now" in argv)
        if "--rebuild" in argv:                      # 補完重建本機預覽（個股面板才看得到新分點）
            import subprocess
            env = {k: v for k, v in os.environ.items() if k != "FLOW_RELEASE"}
            subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("selfbuilt.py")), "--no-web"], env=env,
                           stdout=logf, stderr=logf, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return 0
    if "--trial" in argv:
        nd = int(argv[argv.index("--days") + 1]) if "--days" in argv else 20
        npd = int(argv[argv.index("--per") + 1]) if "--per" in argv else 10
        trial(nd, npd)
        return 0
    if "--picks" in argv:
        backfill_picks(int(argv[argv.index("--picks") + 1]) if len(argv) > argv.index("--picks") + 1 else 10)
        return 0
    if "--daily" in argv:
        daily()
        return 0
    if "--c5" in argv:                               # 回補最近 N 天的 5 日籌碼：--c5 10
        k = argv.index("--c5")
        n = int(argv[k + 1]) if len(argv) > k + 1 else 10
        for d in sorted(p.stem for p in (DATA / "_twse").glob("*.json"))[-n:]:
            conc5_day(d)
        return 0
    if "--range5" in argv:
        trial_range()
        return 0
    if len(argv) >= 2:
        r = get(argv[0], argv[1])
        print(json.dumps(r, ensure_ascii=False, indent=1)[:2000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
