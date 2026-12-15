# -*- coding: utf-8 -*-
"""最新資訊的英文標題自動翻成中文（2026-11-07 使用者：政策專區、重大新聞 Seeking Alpha、機構報告，英文標題下面加一行中文）。

每半小時資訊更新（info_refresh.py）最後跑一次：找出還沒翻過的英文標題 → 交給 Gemini 翻 → 存進 data/_tr/auto.json。
同一則只翻一次。src/title_tr.json 是人工確認過的（一開始那 731 則），優先用它，不重翻。
網頁怎麼拿到：建置時 selfbuilt._title_tr() 併進 BUNDLE.tr；平常不用重建，news_kw.live() 會把目前清單用得到的譯文一起推上去，
網頁每 5 分鐘讀新聞時順便更新（所以新翻好的最慢約 5 分鐘出現在畫面上）。

金鑰：ROOT.parent/_credentials/gemini_translate.json（{"key": ...}，公司帳號的翻譯專案，免費層）。
沒有金鑰、Gemini 掛掉、額度用完：這一輪就不翻、標題維持英文，下一輪再補，不影響新聞更新。

翻譯規則跟使用者確認過的那 15 則同一套（公司名保留英文、OW＝加碼、beats＝優於預期…），寫在 RULES。

用法：python src/title_translate.py            翻還沒翻的
      python src/title_translate.py --dry      只列出有幾則要翻
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
CRED = ROOT.parent / "_credentials" / "gemini_translate.json"
SEED = SRC / "title_tr.json"
AUTO = ROOT / "data" / "_tr" / "auto.json"
# 2026-11-12 使用者：對內版（Mac）把翻好的「新聞＋政策」標題推進這個倉庫，有的直接用、沒有的才自己翻；檔案不存在就照舊
INTERNAL = ROOT / "data" / "_tr" / "news_tr.json"
# 2026-12-15 使用者：額度要省著用 → 先用最便宜的 flash-lite（別名不存在回 404 就自動換下一個），貴的 flash 只當備援
MODELS = ["gemini-flash-lite-latest", "gemini-3.5-flash", "gemini-3.8-flash"]
BATCH = 60                                              # 一次呼叫翻 60 則（規則文字只送一次，呼叫數更少）
MAX_PER_RUN = 400                                        # 一輪最多翻幾則（第一次補舊的、或某天暴量時不要一次打太多）

RULES = """你是財經新聞編輯，把下面的英文標題翻成台灣用語的繁體中文，給內部投資網站用。
規則：
- 公司、基金、產品、ETF 名稱保留英文原文（例：James Hardie Industries、SCHD、AES）。常見機構可用中文：S&P→標普（S&P MidCap 400→標普中型股 400 指數）、Nasdaq→那斯達克、Fed→聯準會、White House→白宮、Treasury→美國財政部；IEA、BIS 保留英文。國家地區用中文（LatAm→拉美、Brazil→巴西）。
- 券商用語：OW/Overweight→加碼、UW/Underweight→減碼、EW/Equal-weight→中立、Buy→買進、Sell→賣出、Neutral→中立、Upgrade→調升、Downgrade→調降、PT/price target→目標價、Initiate coverage→首次評等、Preview→前瞻、Takeaways→重點、3Q26→2026 年第三季、FY→財年、YoY→年增、QoQ→季增、bps→個基點、beats/misses by $X→優於/低於預期 X、guidance→財測、EPS→每股盈餘（GAAP/Non-GAAP 保留）、revenue→營收、EV→電動車、capex→資本支出。
- 金額：$3.87B→38.7 億美元、$700M→7 億美元、$0.76→0.76 美元。中文用全形標點（：，「」（）——），數字或英文跟中文之間留一個空格（2026 年第三季、AI 數據）。
- 報告標題「產業: 主題: 細節」寫成「產業：主題——細節」。
- 忠實、中性、精簡像標題；不加評論、不加解釋、句尾不加句號。政治或立場性的標題照字面翻。
- 只是代號或專有名詞無法翻的，給最接近的中文寫法，不要留空。
輸出：只輸出一個 JSON 陣列，順序、數量跟輸入完全一樣，每個元素是那一則的中文譯文字串。"""


def say(m: str) -> None:
    print(f"[{datetime.now():%m-%d %H:%M}] {m}", flush=True)


def _en(s) -> bool:
    s = str(s or "")
    return bool(re.search(r"[A-Za-z]{3,}", s)) and not re.search(r"[一-鿿]", s)


def _load(p: Path, key=None):
    try:
        j = json.loads(p.read_text(encoding="utf-8"))
        return j.get(key) if key else j
    except (OSError, ValueError, AttributeError):
        return None


def titles() -> list:
    """目前最新資訊會出現的英文標題：政策專區、重大新聞（Seeking Alpha 等英文的）、機構報告。新的排前面"""
    out = []
    for f, ti, di in ((ROOT / "data" / "_policy" / "items.json", 4, 0),
                      (ROOT / "data" / "_mediakw" / "items.json", 3, 0),
                      (ROOT / "data" / "_inst" / "files.json", 6, 0)):
        for r in _load(f) or []:
            try:
                t, d = str(r[ti]).strip(), str(r[di])
            except (IndexError, TypeError):
                continue
            if _en(t):
                out.append((d, t))
    out.sort(reverse=True)
    seen, res = set(), []
    for _, t in out:
        if t not in seen:
            seen.add(t)
            res.append(t)
    return res


def known() -> dict:
    """優先順序：人工確認（title_tr.json）＞ 對外自己翻的（auto.json）＞ 對內版推來的（news_tr.json）"""
    t = {str(k).strip(): v for k, v in (_load(INTERNAL, "t") or {}).items() if v}
    t.update(_load(AUTO, "t") or {})
    t.update(_load(SEED, "t") or {})
    return t


def lookup(ts) -> dict:
    """給 news_kw.live() 用：這些標題裡有譯文的那些"""
    k = known()
    return {t: k[t] for t in ts if t in k}


def _key():
    j = _load(CRED) or {}
    return str(j.get("key") or "").strip()


def _ask(key: str, batch: list):
    body = {"contents": [{"parts": [{"text": RULES + "\n\n輸入：\n" + json.dumps(batch, ensure_ascii=False)}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    last = None
    for model in MODELS:
        if last and ("HTTP 402" in last or "HTTP 429" in last):   # 402＝預付用完、429＝額度或頻率超過：整把金鑰的問題，換模型也一樣 → 這輪不再多打，下一輪再試
            break
        for attempt in range(3):
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                         data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json", "x-goog-api-key": key})
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    j = json.loads(r.read().decode("utf-8"))
                txt = j["candidates"][0]["content"]["parts"][0]["text"]
                arr = json.loads(txt)
                if isinstance(arr, list) and len(arr) == len(batch) and all(isinstance(x, str) and x.strip() for x in arr):
                    return [x.strip().rstrip("。") for x in arr]
                last = f"{model} 回的數量不對（{len(arr) if isinstance(arr, list) else '?'}／{len(batch)}）"
            except urllib.error.HTTPError as e:
                last = f"{model} HTTP {e.code}"
                if e.code in (400, 401, 402, 403, 404, 429):            # 402＝金鑰的帳單／額度問題，重試也沒用
                    break                                   # 這個模型不能用（402 時上面的檢查會直接結束），換下一個
            except Exception as e:                          # noqa: BLE001
                last = f"{model} {type(e).__name__}"
            time.sleep(4 * (attempt + 1))
    raise RuntimeError(last or "翻譯失敗")


def main(argv=None) -> int:
    argv = argv or []
    k = known()
    todo = [t for t in titles() if t not in k]
    if "--dry" in argv:
        say(f"英文標題要翻 {len(todo)} 則")
        return 0
    if not todo:
        return 0
    key = _key()
    if not key:
        say(f"標題翻譯：沒有金鑰（{CRED.name}），{len(todo)} 則先維持英文")
        return 0
    todo = todo[:MAX_PER_RUN]
    auto = dict(_load(AUTO, "t") or {})
    done = 0
    for i in range(0, len(todo), BATCH):
        b = todo[i:i + BATCH]
        try:
            zh = _ask(key, b)
        except Exception as e:                              # noqa: BLE001
            say(f"標題翻譯失敗（{e}），這輪先停，下一輪再補")
            break
        auto.update(dict(zip(b, zh)))
        done += len(b)
        AUTO.parent.mkdir(parents=True, exist_ok=True)
        tmp = AUTO.with_suffix(".tmp")
        tmp.write_text(json.dumps({"_說明": "Gemini 自動翻的英文標題（title_translate.py）；人工確認過的在 src/title_tr.json", "t": auto},
                                  ensure_ascii=False, indent=0), encoding="utf-8")
        tmp.replace(AUTO)
    if done:
        say(f"標題翻譯：翻好 {done} 則（還有 {len(todo) - done} 則下一輪）" if done < len(todo) else f"標題翻譯：翻好 {done} 則")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
