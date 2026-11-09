# -*- coding: utf-8 -*-
"""最新資訊頁的重大新聞。

2026-11-03 使用者改版：來源只留三家的 RSS，原本 Google 新聞的關鍵字搜尋（搶單、掉單…）整個拿掉。
  Seeking Alpha（快訊＋文章，英文原標題不翻譯）、工商時報國際、科技新報。
  RSS 一次只保留最新幾則（SA 快訊 7 則約 1 小時就換一輪），所以每 30 分鐘跑一次、24 小時都跑（Mac launchd「news」）。
  只看標題判斷（摘要會讓誤認變多），只存標題、來源、時間、連結，不存摘要或內文。

收錄規則（使用者 2026-11-03 定的）：
  個股新聞    ＝（認到台股公司，或詞庫 C08–C35 產業技術、C43–C47 企業對象）且同時有 C36–C40 企業事件詞
  總經政策新聞＝ 有任一個 C01–C07 詞就收
  詞庫＝使用者的「AI資訊蒐集關鍵字_結構化詞庫.json」精簡成 data/_mediakw/kw_lib.json（keyword＋observed_forms＋
  normalization_only_aliases，不用 original_tag_phrases——那份檔自己說不該直接全部啟用）。
  英文：前後不能接英數字；4 個字以上不分大小寫（Nvidia＝NVIDIA），3 個字以下的縮寫（AI、Fed、ARM）分大小寫。
公司辨識不靠詞庫（使用者：被刷掉的原因不該是詞庫裡沒有這家）：全台股上市櫃簡稱＋標題裡的「（1234）」代號。
  同一處取最長的名字（南亞科不會多認南亞）；data/_mediakw/公司名誤認名單.txt 裡的兩字名稱只靠代號或名單上的長寫法認。
  認到的公司對到 13 大產業（custom_class.json 的 primary → sub_theme）。

  data/_mediakw/items.json   [[日期, 時間, 來源, 標題, [關鍵字], 連結, 類型, "", "", [公司代號], [13 大產業]], ...]，新到舊，留 KEEP_DAYS 天
                             （第 7、8 欄留空，跟重訊的「內文、代號」同位置，網頁、個股頁照舊分得出來）
  rows()                     三個 RSS 來源的新聞，給 BUNDLE.infonews
  live()                     近 5 個交易日的新聞，給 realtime.py 推到網站（每 30 分鐘就看得到，不用等晚上建置）；policy 欄＝政策專區（policy.py）
  python src/news_kw.py                  # 抓一輪（排程用）
  python src/news_kw.py --lib [詞庫.json] # 從使用者的詞庫 JSON 重產 kw_lib.json（預設讀桌面那份）
"""
from __future__ import annotations

import html
import json
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "_mediakw" / "items.json"
LIB = ROOT / "data" / "_mediakw" / "kw_lib.json"
STOP = ROOT / "data" / "_mediakw" / "公司名誤認名單.txt"
LIB_SRC = Path.home() / "Desktop" / "AI資訊蒐集關鍵字_結構化詞庫.json"
SOURCES = [("Seeking Alpha", "https://seekingalpha.com/market_currents.xml"),
           ("Seeking Alpha", "https://seekingalpha.com/feed.xml"),
           ("工商時報", "https://www.ctee.com.tw/rss_web/livenews/world"),
           ("科技新報", "https://technews.tw/feed/")]
TOP = {f"C{i:02d}" for i in list(range(8, 36)) + list(range(43, 48))}   # 產業技術、企業對象
CORP = {f"C{i:02d}" for i in range(36, 41)}                            # 企業事件
MACRO = {f"C{i:02d}" for i in range(1, 8)}                             # 總經、政策
LIVE_DAYS = 5                # 網頁最新資訊只看近 5 個交易日
KEEP_DAYS = 40
MAX_KW = 8
TW = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36"}


def build_lib(src: Path = LIB_SRC) -> int:
    """使用者的詞庫 JSON → kw_lib.json：[{k: 詞, f: [比對字串], c: [分類代號]}]。"""
    j = json.loads(Path(src).read_text(encoding="utf-8"))
    out = []
    for k in j["keywords"]:
        forms = {k["keyword"], *k.get("observed_forms", []), *k.get("normalization_only_aliases", [])}
        out.append({"k": k["keyword"], "f": sorted(f.strip() for f in forms if f and f.strip()), "c": k.get("category_ids", [])})
    LIB.parent.mkdir(parents=True, exist_ok=True)
    LIB.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(out)


_M = {}


def _matchers():
    """(詞庫比對清單, 公司簡稱由長到短, 誤認名單, 公司長寫法, 代號→13 大產業)，一次執行只讀一次。"""
    if _M:
        return _M["v"]
    pats = []
    for x in json.loads(LIB.read_text(encoding="utf-8")):
        for f in x["f"]:
            if re.fullmatch(r"[\x00-\x7f]+", f):
                p = re.compile(r"(?<![A-Za-z0-9])" + re.escape(f) + r"(?![A-Za-z0-9])", re.I if len(f) >= 4 else 0)
            else:
                p = f
            pats.append((p, x["k"], set(x["c"])))
    S = json.loads((ROOT / "data" / "_glacier" / "index.json").read_text(encoding="utf-8"))["stocks"]
    names = {}
    for k, v in S.items():
        if len(k) == 4 and k.isdigit() and v.get("m") == "tw" and v.get("n"):
            n = v["n"].replace("-KY", "").replace("*", "").strip()
            if len(n) >= 2:
                names[n] = k
    stop, longs = set(), {}
    if STOP.exists():
        for ln in STOP.read_text(encoding="utf-8").splitlines():
            a = ln.split("#")[0].split()
            if len(a) >= 2:
                stop.add(a[0])
                for alias in a[2:]:                      # 第三欄起可以寫長寫法（例：中華 2204 中華汽車）
                    longs[alias] = a[1]
    cc = json.loads((ROOT / "data" / "custom_class.json").read_text(encoding="utf-8"))
    prim, sub = cc.get("primary", {}), cc.get("sub_theme", {})
    sup = {k: sub[prim[k]] for k in names.values() if k in prim and prim[k] in sub}
    allnames = sorted(list(names.items()) + list(longs.items()), key=lambda x: -len(x[0]))
    _M["v"] = (pats, allnames, stop, set(names.values()), sup)
    return _M["v"]


def judge(title: str):
    """回 (類型, [關鍵字], [公司代號], [13 大產業])；不收就回 None。"""
    pats, allnames, stop, codes, sup = _matchers()
    cs, kws = set(), []
    for p, k, c in pats:
        if ((p in title) if isinstance(p, str) else p.search(title)) and k not in kws:
            cs |= c
            kws.append(k)
    cos = [m for m in re.findall(r"[（(](\d{4})[）)]", title) if m in codes]
    t = title
    for n, k in allnames:                                   # 長的先比，比到就從標題拿掉
        if n in t:
            t = t.replace(n, "　")
            if n not in stop and k not in cos:
                cos.append(k)
    if (cos or cs & TOP) and cs & CORP:
        kind = "個股"
    elif cs & MACRO:
        kind = "總經政策"
    else:
        return None
    sups = []
    for k in cos:
        if sup.get(k) and sup[k] not in sups:
            sups.append(sup[k])
    return kind, kws[:MAX_KW], cos, sups


def _clean(s: str) -> str:
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s or "")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _when(s: str):
    s = (s or "").strip()
    try:
        return parsedate_to_datetime(s).astimezone(TW)
    except (TypeError, ValueError):
        pass
    try:
        d = datetime.fromisoformat(s)                       # 工商時報：2026-11-03T14:51:13，沒寫時區＝台灣時間
        return d.replace(tzinfo=TW) if d.tzinfo is None else d.astimezone(TW)
    except ValueError:
        return None


def _fetch(src: str, url: str) -> list:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        t = r.read().decode("utf-8", "replace")
    out = []
    for it in re.findall(r"<item>(.*?)</item>", t, re.S):
        g = lambda tag: (re.search(r"<" + tag + r"[^>]*>(.*?)</" + tag + ">", it, re.S) or [None, ""])[1]  # noqa: E731
        title, link, dt = _clean(g("title")), _clean(g("link")), _when(_clean(g("pubDate")))
        if title and link and dt:
            out.append((dt, src, title, link))
    return out


def load() -> list:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def rows() -> list:
    # 2026-11-03 使用者：重大新聞先只收三個 RSS 來源，公司重訊（資本支出）不再混進來
    return sorted(load(), key=lambda r: r[:2], reverse=True)


def live() -> dict:
    """推到網站的那份：近 LIVE_DAYS 個交易日（看 data/_twse 的日期；週末的新聞也在裡面）。"""
    ds = sorted(p.stem for p in (ROOT / "data" / "_twse").glob("20??-??-??.json"))
    lo = ds[-LIVE_DAYS] if len(ds) >= LIVE_DAYS else (date.today() - timedelta(days=8)).isoformat()
    try:
        at = int(OUT.stat().st_mtime)
    except OSError:
        at = 0
    try:                                                      # 政策專區（2026-11-05）跟重大新聞一起推，見 policy.py
        import policy
        pol = policy.live()
    except Exception:                                         # noqa: BLE001
        pol = []
    rows = [r for r in load() if r[0] >= lo]
    # 英文標題的中文（2026-11-07）：政策、新聞、機構報告用得到的譯文一起推，網頁不用等重建；翻譯更新也算「有新資料」
    tr = {}
    try:
        import title_translate
        tr = title_translate.lookup([str(r[3]) for r in rows] + [str(r[4]) for r in pol] + title_translate.titles()[:600])
        at = max(at, int(title_translate.AUTO.stat().st_mtime))
    except Exception:                                         # noqa: BLE001
        pass
    return {"at": at, "rows": rows, "policy": pol, "tr": tr}


def update() -> dict:
    """抓四個 RSS，合併進 items.json（用連結去重）。一個來源抓不到不影響其他。舊的 Google 新聞格式整批拿掉。"""
    by = {r[5]: r for r in load() if len(r) >= 11}
    stat = {}
    for src, url in SOURCES:
        s = stat.setdefault(src, [0, 0, 0])
        try:
            got = _fetch(src, url)
        except Exception as e:                                # noqa: BLE001
            print(f"  [注意] {src} 抓不到：{type(e).__name__} {e}", flush=True)
            continue
        for dt, src_, title, link in got:
            s[0] += 1
            j = judge(title)
            if not j:
                continue
            s[1] += 1
            s[2] += bool(j[2])
            if link not in by:
                by[link] = [dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M"), src_, title, j[1], link, j[0], "", "", j[2], j[3]]
    lo = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    out = sorted((r for r in by.values() if r[0] >= lo), key=lambda r: r[:2], reverse=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    stat["_total"] = len(out)
    return stat


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--lib":
        print("詞庫", build_lib(Path(argv[1]) if len(argv) > 1 else LIB_SRC), "個詞 →", LIB)
        return 0
    st = update()
    msg = "　".join(f"{k} {v[0]} 則收 {v[1]}（認到公司 {v[2]}）" for k, v in st.items() if k != "_total")
    print(datetime.now().strftime("%H:%M"), "新聞", msg, "｜共存", st["_total"], "則", flush=True)
    try:                                                      # 政策專區（2026-11-05）：同一個排程順便抓，見 policy.py
        import policy
        ps = policy.update()
        print(datetime.now().strftime("%H:%M"), "政策專區", "　".join(f"{k} {v} 則" for k, v in ps.items() if k != "_total"), "｜共存", ps["_total"], "則", flush=True)
    except Exception as e:                                    # noqa: BLE001
        print("  [注意] 政策專區抓不到：", type(e).__name__, e, flush=True)
    return 0


if __name__ == "__main__":
    main()
