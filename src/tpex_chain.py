# -*- coding: utf-8 -*-
"""抓「產業價值鏈資訊平台」(ic.tpex.org.tw) 的產業鏈分類。

證交所＋櫃買中心合辦，**免費、官方、而且公司名單是各公司自己填報的**——
比新聞整理的概念股名單可靠，也比證交所的 29 個產業別細得多。

用途是族群定義的素材：它給「這條產業鏈分成哪幾段、每一段有哪些上市櫃公司」。
注意它**不是盤面分類**——同一段裡的公司終端市場可能差很遠
（連接器中游 53 家涵蓋 PC／通訊／車用／工業），所以抓下來之後還是要
配合黏著度判斷要不要當成一個族群。見 feedback_correlation_cannot_define_groups。

輸出：data/_tpex/chains.json
  {產業鏈代碼: {"name":…, "nodes": [{"code":…, "name":…, "stocks":[[代號,股名],…]}]}}
"""
from __future__ import annotations

import json
import re
import ssl
import time
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "_tpex" / "chains.json"
BASE = "https://ic.tpex.org.tw/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
GAP = 1.5          # 官方站台，不要連打


def _ctx():
    c = ssl.create_default_context()
    c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return c


CTX = _ctx()


def get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-TW"})
    with urllib.request.urlopen(req, timeout=40, context=CTX) as r:
        return r.read().decode("utf-8", "replace")


def chains() -> list:
    """首頁的產業鏈代碼清單。

    **只抓代碼，名稱到各自的頁面再取。** 首頁的連結文字包在巢狀 span 裡
    （有的還是 onclick="location.href=…" 不是 href），想用一條 regex 同時
    抓代碼與名稱會一個都抓不到——實測回傳 0 條。
    """
    html = get(BASE)
    seen, out = set(), []
    for m in re.finditer(r'introduce\.php\?ic=(\w{4})', html):
        if m.group(1) not in seen:
            seen.add(m.group(1))
            out.append(m.group(1))
    return out


def chain_name(html: str, code: str) -> str:
    m = re.search(r'<title>[^<]*?>\s*([^<>]+?)產業鏈簡介', html)
    if m:
        return m.group(1).strip()
    m = re.search(r'<title>([^<]+)</title>', html)
    return (m.group(1).strip() if m else code)


def nodes(code: str) -> list:
    """一條產業鏈的各節點與成員公司。

    節點名稱在 div 的 title 屬性；公司是 company_basic.php?stk_code=NNNN。
    **外國公司要排掉**——它們的連結是公司官網不是 company_basic.php，
    但保險起見還是只收 4 碼數字代號（台股普通股）。
    """
    html = get(BASE + "introduce.php?ic=" + code)
    out, seen = [], set()
    nodes.last_name = chain_name(html, code)
    for m in re.finditer(r'<div id="companyList_(\w+)" title="([^"]*)"', html):
        nc, nn = m.group(1), m.group(2).strip()
        if nc in seen:
            continue           # 同一個節點在頁面裡出現兩次（彈窗 ＋ 列印版）
        seen.add(nc)
        seg = html[m.end():]
        end = seg.find('<div id="companyList_')
        if end > 0:
            seg = seg[:end]
        stocks, sseen = [], set()
        for s in re.finditer(r'company_basic\.php\?stk_code=(\d{4})"[^>]*>(?:<[^>]+>)*([^<]{1,12})<', seg):
            sid, nm = s.group(1), s.group(2).strip()
            if sid not in sseen:
                sseen.add(sid)
                stocks.append([sid, nm])
        out.append({"code": nc, "name": nn, "stocks": stocks})
    return out


def main() -> None:
    cs = chains()
    print(f"產業鏈 {len(cs)} 條")
    data = {}
    for i, code in enumerate(cs, 1):
        try:
            ns = nodes(code)
        except Exception as e:
            print(f"  [失敗] {code}：{e}")
            continue
        name = getattr(nodes, "last_name", code)
        tot = sum(len(x["stocks"]) for x in ns)
        data[code] = {"name": name, "nodes": ns}
        print(f"  {i:2d}/{len(cs)}  {name:<14} {code}　節點 {len(ns):>2}　公司 {tot:>4}")
        time.sleep(GAP)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {OUT}  ({OUT.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
