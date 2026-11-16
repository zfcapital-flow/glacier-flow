# -*- coding: utf-8 -*-
"""最新資訊頁的「政策專區」（2026-11-05 使用者：最新資訊下面建一個政策專區，先用白宮、S&P Global）。

來源：
  白宮        官方 RSS：/news/feed/（全部新聞）＋ /presidential-actions/feed/（總統行政命令、公告…，一次多留幾則）。
              類別照白宮自己的分類換成中文（行政命令、公告、備忘錄、人事、重點說明、聲明、新聞稿）。
  S&P Global  官網擋程式（www.spglobal.com 一律 403，Mac 也一樣），改用 Google 新聞的站內搜尋 site:spglobal.com，
              標題後面的「 - S&P Global」拿掉；類別看標題，只收 PMI、指數調整、評等異動、經濟研究（見 SP_CAT）。連結是 Google 新聞的轉址。
  2026-11-05 使用者給的來源表（試算表「未命名的試算表」）再加四家：
  IEA         官網擋程式（403），Google 新聞 site:iea.org；標題後面的「 - IEA …」拿掉。類別：報告（Report/Outlook/Review）、分析
  BIS         官方 RSS 兩支：研究出版品（bis_fsi_publs）全收；央行官員演講（cbspeeches）只收主要央行（BIS_BANKS，
              全世界的央行都在裡面，巴貝多、冰島那種不收），標題前面加央行簡稱
  BlackRock   站內搜尋只搜得到基金頁 → 直接讀 BlackRock Investment Institute 出版品頁（卡片的 componentprops 裡有標題、日期、連結）。
              每週評論每週都是同一個網址 → 連結後面加「#日期」才不會被當成同一篇
  TrendForce  Google 新聞 site:trendforce.com.tw（中文站：價格報告、市場快訊）；類別：價格、市場快訊、研究
只存標題、時間、來源、類別、連結，不存內文；英文標題不翻譯（同重大新聞的 Seeking Alpha）。

  data/_policy/items.json   [[日期, 時間, 來源, 類別, 標題, 連結], ...]，台灣時間，新到舊，留 KEEP_DAYS 天
  rows()                    全部，給 BUNDLE.policy
  live()                    近 LIVE_DAYS 天，跟重大新聞一起推到網站（news_kw.live 的 policy 欄）
  update()                  news_kw.py 每 30 分鐘跑一輪時順便抓（同一個 Mac 排程，不另外開）
  python src/policy.py      手動抓一輪
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import news_kw                                                             # noqa: E402  抓 RSS、時間換台灣時間共用

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "_policy" / "items.json"
KEEP_DAYS = 60
LIVE_DAYS = 14
SOURCES = [("白宮", "https://www.whitehouse.gov/news/feed/"),
           ("白宮", "https://www.whitehouse.gov/presidential-actions/feed/"),
           ("S&P Global", "https://news.google.com/rss/search?q=site:spglobal.com+when:7d&hl=en-US&gl=US&ceid=US:en"),
           ("IEA", "https://news.google.com/rss/search?q=site:iea.org+when:7d&hl=en-US&gl=US&ceid=US:en"),
           ("BIS", "https://www.bis.org/doclist/bis_fsi_publs.rss"),
           ("BIS", "https://www.bis.org/doclist/cbspeeches.rss"),
           ("BlackRock", "https://www.blackrock.com/corporate/insights/blackrock-investment-institute/publications"),
           ("TrendForce", "https://news.google.com/rss/search?q=site:trendforce.com.tw+when:7d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant")]
# BIS 央行演講只收這幾家（2026-11-05）：[說明裡的央行名稱, 畫面上的簡稱]
BIS_BANKS = [("Federal Reserve", "聯準會"), ("European Central Bank", "歐洲央行"), ("Bank of Japan", "日本央行"),
             ("People's Bank of China", "人行"), ("Bank of England", "英國央行"), ("Central Bank of the Republic of China", "台灣央行"),
             ("Bank for International Settlements", "BIS")]
# 白宮的分類（RSS 的 <category>），排前面的優先：「Presidential Actions」底下還有一層細分
WH_CAT = [("Executive Orders", "行政命令"), ("Presidential Memoranda", "備忘錄"), ("Proclamations", "公告"),
          ("Nominations & Appointments", "人事"), ("Fact Sheets", "重點說明"), ("Presidential Actions", "總統令"),
          ("Briefings & Statements", "聲明"), ("Remarks", "演說"), ("Releases", "新聞稿"), ("Research", "研究")]
# S&P Global 站內搜尋九成是冷門債券的評等（地方公債、CLO、房貸證券、新發債），只留四類（2026-11-05）：
#   PMI、指數調整（加入 S&P 500 這種）、評等異動（公司／國家被調升、調降、展望改變、列入觀察）、經濟研究（關稅、財政、經濟…）
#   評等異動、經濟研究兩類先排除地方政府、學校、醫院與結構型商品（SP_JUNK）；評等「維持」「新發債給評等」「撤銷」都不收
SP_JUNK = re.compile(r"\b(County|Township|School|District|Universit\w*|College|Authority|Health|Hospital|Medical|City of|Village|Parish|Housing|"
                     r"Bonds?|Series \d{4}\w*|CLO|RMBS|CMBS|ABS|Trust|Certificates|Transactions?|Classes|Loan Fund|Lending Fund|Notes|Term Loan|"
                     r"Commercial Paper|Fund)\b", re.I)
SP_CAT = [(re.compile(r"\bPMI\b"), "PMI", False),
          (re.compile(r"\bSet to Join\b|\bto Join S&P\b|\bIndex(es)? (Changes|Rebalanc)"), "指數調整", False),
          (re.compile(r"\bUpgraded\b|\bDowngraded\b|\bOutlook Revised\b|\bPlaced On CreditWatch\b|\bRatings? (Raised|Lowered)\b", re.I), "評等異動", True),
          (re.compile(r"\b(Economic|Economy|Tariffs?|Trade War|Inflation|GDP|Recession|Midterm|Ballot|Central Bank|Fiscal|Budget|"
                      r"Credit Conditions|Sovereign|Country Risk|Interest Rates?)\b", re.I), "經濟研究", True)]

# PMI、GDP 這類經濟數據只留美國（2026-11-05 使用者）：S&P 的 PMI、經濟研究兩類標題要有美國字樣
SP_US = re.compile(r"\b(US|USA|United States|America|American|Federal Reserve|Fed)\b|\bU\.S\.")
# 白宮只留跟金融市場有關的（2026-11-05 使用者：抓來的很多跟金融市場無關）：標題有這些字才收
WH_KEEP = re.compile(r"Tariff|Duties|\bDuty\b|\bImports?\b|\bExports?\b|\bTrade\b|Reciproc|Section (232|301)|IEEPA|Sanction|\bTax|Econom|\bGDP\b|Inflation|"
                     r"\bPrices?\b|\bJobs\b|Employment|Manufactur|Industr|Invest|Energy|\bOil\b|\bGas\b|Petrol|Diesel|\bFuel|Electricity|Power Grid|Nuclear|"
                     r"Mineral|Rare Earth|Steel|Alumin|Copper|Lumber|Semiconductor|\bChips?\b|Artificial Intelligence|\bAI\b|Super Intelligence|"
                     r"Technolog|Crypto|Digital Asset|Stablecoin|Bitcoin|\bBanks?\b|Banking|Financ|\bMarkets?\b|\bStocks?\b|Treasury|Budget|\bDebt\b|Deficit|Interest Rate|"
                     r"Federal Reserve|\bFed\b|Lisa (DeNell )?Cook|Powell|Dollar|Housing|Mortgage|Pharmac|\bDrugs?\b|Robotic|Machinery|Wind Turbine|Shipbuild|"
                     r"Automo|\bDeals?\b|Trade Agreement|Procurement|Defense Production|H-1B|Nonimmigrant Workers", re.I)
# 有關鍵字但不是政策的：節日／紀念月、第一夫人、總統致詞、各州行程宣傳
WH_DROP = re.compile(r"\b(Day|Week|Month), 20\d\d|First Lady|Presidential Message|WHAT THEY ARE SAYING|\bTravel|Returns to|Coast to Coast", re.I)


def _keep(r) -> bool:
    """存檔裡的舊資料也照現在的規則重篩（規則改了不用砍檔）"""
    if r[2] == "白宮":
        return bool(WH_KEEP.search(r[4])) and not WH_DROP.search(r[4])
    if r[2] == "S&P Global" and r[3] in ("PMI", "經濟研究"):
        return bool(SP_US.search(r[4]))
    return True


def _wh_cat(item: str) -> str:
    cs = [news_kw._clean(c) for c in re.findall(r"<category>(.*?)</category>", item, re.S)]
    for k, v in WH_CAT:
        if k in cs:
            return v
    return "其他"


def _sp_cat(title: str):
    """四類之一，或 None（不收）"""
    for pat, v, junk in SP_CAT:
        if pat.search(title) and not (junk and SP_JUNK.search(title)):
            return v
    return None


def _blackrock(t: str) -> list:
    """BlackRock Investment Institute 出版品頁：每張卡片的 componentprops（HTML 轉義過的 JSON）有標題、發佈日（毫秒）、連結"""
    import html as _h
    from datetime import datetime
    out = []
    for m in re.finditer(r'componentprops="(\{[^"]*?publicationDate[^"]*?\})"', t):
        try:
            j = json.loads(_h.unescape(m.group(1)))
        except ValueError:
            continue
        title, ms, link = (j.get("heading") or j.get("title") or "").strip(), j.get("publicationDate"), j.get("buttonHrefPrimary") or j.get("link")
        if not (title and ms and isinstance(link, str) and link.startswith("http")):
            continue
        dt = datetime.fromtimestamp(ms / 1000, news_kw.TW)
        cat = "週評" if "weekly-commentary" in link else "展望" if "outlook" in link else "研究"
        if "weekly-commentary" in link:
            link += "#" + dt.strftime("%Y%m%d")                 # 每週同一個網址：加日期才分得出是哪一週
        out.append([dt.strftime("%Y-%m-%d"), "", "BlackRock", cat, title, link])
    return out


def _fetch(src: str, url: str) -> list:
    import urllib.request
    with urllib.request.urlopen(urllib.request.Request(url, headers=news_kw.UA), timeout=25) as r:
        t = r.read().decode("utf-8", "replace")
    if src == "BlackRock":
        return [r for r in _blackrock(t) if _keep(r)]
    out = []
    for it in re.findall(r"<item[ >].*?</item>", t, re.S):
        g = lambda tag: (re.search(r"<" + tag + r"[^>]*>(.*?)</" + tag + ">", it, re.S) or [None, ""])[1]  # noqa: E731
        title, link = news_kw._clean(g("title")), news_kw._clean(g("link"))
        dt = news_kw._when(news_kw._clean(g("pubDate")) or news_kw._clean(g("dc:date")).replace("Z", "+00:00"))   # BIS 只有 dc:date（…Z），Mac 的 Python 3.9 不認得 Z
        if not (title and link and dt):
            continue
        if src == "BIS":
            if "/speeches/" in link:                            # 央行演講：只收主要央行，標題前面加簡稱
                # 只看講者自己的單位（「Speech by X, Member of the Executive Board of the ECB, at the Federal Reserve Bank … conference」
                # 整段比對會把歐洲央行的演講認成聯準會）：取第一個逗號到「, at」之間
                desc = news_kw._clean(g("description"))
                aff = (re.search(r"^[^,]+,\s*(.*?),\s*(?:at|on|in|before|to)\b", desc) or [None, desc])[1]
                bank = next((v for k, v in BIS_BANKS if k in aff), None)
                if not bank:
                    continue
                title, cat = "（" + bank + "）" + title, "央行演講"
            else:
                cat = "研究"
        elif src == "IEA":
            title = re.sub(r"\s+[-–]\s+(Analysis\s+[-–]\s+)?IEA(\s+[-–]\s+International Energy Agency)?\s*$", "", title)
            title = re.sub(r"\s+[-–]\s+International Energy Agency\s*$", "", title)
            title = re.sub(r"^\s*-\s*IEA\s*$", "", title).strip()
            if (len(title) < 8 or not re.search(r"[a-z]", title)
                    or re.search(r"\b(Event|Webinar|Workshop|Conference|Roundtable|Dialogue|Meeting|Board|Committee)\b", title, re.I)):
                continue                                        # 空標題、全大寫的單位頁、活動研討會、委員會頁面都不是消息
            cat = "報告" if re.search(r"\b(Report|Outlook|Review|Market)\b", title) else "分析"
        elif src == "TrendForce":
            title = re.sub(r"\s*-\s+TrendForce\s*$", "", title).strip()
            if not title:
                continue
            cat = "價格" if re.search(r"價格|報價|合約價|現貨價|Price", title) else "市場快訊" if "快訊" in title else "研究"
        elif src == "S&P Global":
            title = re.sub(r"\s+[-|]\s+S&P Global( Ratings)?\s*$", "", title)
            title = re.sub(r"\s+[-|]\s+S&P Global( Ratings)?\s*$", "", title)     # 有些是「… | S&P Global Ratings - S&P Global」兩層
            title = re.sub(r"^Research Update:\s*", "", title)
            cat = _sp_cat(title)
            if not cat:
                continue
        else:
            cat = _wh_cat(it)
        r = [dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M"), src, cat, title, link]
        if _keep(r):
            out.append(r)
    return out


def load() -> list:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


# 2026-11-16 使用者：CSV、資料集這種一點開就下載檔案的不要顯示（看標題判斷，連結都是 Google 新聞轉址看不出來）
_DL = re.compile(r"\b(csv|xlsx?|zip)\b|\bdata ?sets?\b|資料集", re.I)


def rows() -> list:
    return sorted((r for r in load() if not _DL.search(r[4] or "")), key=lambda r: r[:2], reverse=True)


def live() -> list:
    lo = (date.today() - timedelta(days=LIVE_DAYS)).isoformat()
    return [r for r in rows() if r[0] >= lo]


def update() -> dict:
    """三個 RSS 抓一輪，用連結去重合併；同一篇白宮文章兩個 RSS 都有，保留先抓到的（類別一樣）。一個來源抓不到不影響其他。"""
    by = {r[5]: r for r in load() if _keep(r)}
    stat = {}
    for src, url in SOURCES:
        try:
            got = _fetch(src, url)
        except Exception as e:                                # noqa: BLE001
            print(f"  [注意] 政策專區 {src} 抓不到：{type(e).__name__} {e}", flush=True)
            continue
        stat[src] = stat.get(src, 0) + len(got)
        for r in got:
            by.setdefault(r[5], r)
    # 同一篇在 Google 新聞常出現兩次（「Research Update:」版、標題被截斷的版本）：比去掉標點後的前 36 個字，留最早的
    seen, uniq = set(), {}
    for r in sorted(by.values(), key=lambda r: r[:2]):
        k = r[2] + re.sub(r"[^A-Za-z0-9]", "", r[4]).lower()[:36]
        if k not in seen:
            seen.add(k)
            uniq[r[5]] = r
    by = uniq
    lo =(date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    out = sorted((r for r in by.values() if r[0] >= lo), key=lambda r: r[:2], reverse=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    stat["_total"] = len(out)
    return stat


if __name__ == "__main__":
    st = update()
    print("政策專區", "　".join(f"{k} {v} 則" for k, v in st.items() if k != "_total"), "｜共存", st["_total"], "則")
