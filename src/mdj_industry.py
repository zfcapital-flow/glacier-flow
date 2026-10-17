# -*- coding: utf-8 -*-
"""抓 MoneyDJ 的台股細產業分類。

**不需要登入。** 一開始以為要——`/z/zh/zhb/zhb.djhtm`（類股總表）確實會跳 SSO，
而且登入後還會導去付費櫃檯（VIP 一年 5,888）。但我們要的兩個端點都是公開的：

  /Z/ZH/ZHA/ZHA.djhtm          整棵細產業樹，1,063 個分類的代碼與名稱
  /z/zh/zha/zh00.djhtm?a=<代碼>  該細產業的成分股（14 KB，很輕）

**跟 TPEx 產業價值鏈的差別**（見 tpex_chain.py）：
  TPEx  產業鏈導向，上中下游，359 個節點 —— 「這家公司在產業鏈的哪一段」
  MDJ   投資導向，1,063 個細產業 —— 「盤面上這檔跟誰同類」
顆粒度差很多：TPEx 把連接器全部塞進「中游製造 53 家」，
MoneyDJ 則有 連接器／連接線材／貨櫃航運／散裝航運／晶圓代工／測試介面 這種分法。
兩套互補，都是對照名單，**都不保證同一組會一起漲**。

編碼是 Big5（不是 UTF-8），而且成分股就內嵌在頁面表格裡：`>2330台積電</a>`。

輸出：data/_mdj/industries.json  {代碼: [名稱, [股號,…]]}
"""
from __future__ import annotations

import json
import re
import ssl
import time
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "_mdj" / "industries.json"
BASE = "https://www.moneydj.com"
TREE = BASE + "/Z/ZH/ZHA/ZHA.djhtm"
ONE = BASE + "/z/zh/zha/zh00.djhtm?a="
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
GAP = 0.35          # 1,063 頁，不要連打
MIN_N = 3           # 少於 3 檔不成族群


def _ctx():
    c = ssl.create_default_context()
    c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return c


CTX = _ctx()


def get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    b = urllib.request.urlopen(req, timeout=40, context=CTX).read()
    # Big5 優先。decode 失敗或解出來沒有中文就退回 UTF-8。
    for enc in ("big5", "cp950", "utf-8"):
        try:
            t = b.decode(enc)
        except Exception:
            continue
        if "相關公司" in t or "同業" in t or "產業" in t:
            return t
    return b.decode("utf-8", "replace")


# 產業別（父）與細產業（子）在同一張表裡：
#   <td class="t3t1"><a …>水泥</a></td>                      <- 父，沒有 width
#   <td class="t3t1" width="25%"><a …>水泥製品</a></td>       <- 子，有 width="25%"
# **class 會在 t3t1 與 t3t1_rev 之間交替**（斑馬紋）。只比對 t3t1 的話
# 偶數列整列會被略過——實測 61 個父層裡漏掉一半，242 個細產業找不到父層，
# 連台積電都分不到產業別。
ROW = re.compile(r'<td class="t3t1(?:_rev)?"(\s+width="25%")?>'
                 r'<a href="/z/zh/zha/zh00\.djhtm\?a=(C\d{6})">([^<]{1,20})</a></td>')


def hierarchy() -> list:
    """[{code, name, kids:[[代碼,名稱],…]}, …]　產業別 -> 細產業"""
    body = get(TREE)
    body = body[body.find('id="oMainTable"'):]
    out = []
    for m in ROW.finditer(body):
        is_kid, code, name = m.group(1) is not None, m.group(2), m.group(3).strip()
        if not is_kid:
            out.append({"code": code, "name": name, "kids": []})
        elif out and code != out[-1]["code"]:
            out[-1]["kids"].append([code, name])
    return out


def tree() -> list:
    """[(代碼, 名稱), …]　全部細產業（含父層自身），去重。"""
    seen, out = set(), []
    for p in hierarchy():
        for code, name in [(p["code"], p["name"])] + p["kids"]:
            if code not in seen:
                seen.add(code)
                out.append((code, name))
    return out


def members(code: str) -> list:
    html = get(ONE + code)
    out, seen = [], set()
    for m in re.finditer(r'>(\d{4})([^<>]{1,10})</a>', html):
        if m.group(1) not in seen:
            seen.add(m.group(1))
            out.append(m.group(1))
    return out


def main() -> None:
    ts = tree()
    print(f"細產業 {len(ts)} 個")
    data, kept = {}, 0
    for i, (code, name) in enumerate(ts, 1):
        try:
            ss = members(code)
        except Exception as e:
            print(f"  [失敗] {name} {code}：{e}")
            continue
        if len(ss) >= MIN_N:
            data[code] = [name, ss]
            kept += 1
        if i % 100 == 0:
            print(f"  {i}/{len(ts)}　保留 {kept}")
        time.sleep(GAP)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    h = hierarchy()
    (OUT.parent / "tree.json").write_text(
        json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"階層：產業別 {len(h)} 個　細產業 {sum(len(x['kids']) for x in h)} 個")
    tot = sum(len(v[1]) for v in data.values())
    print(f"保留 {len(data)} 個（>= {MIN_N} 檔）　總成分 {tot}")
    print(f"-> {OUT}  ({OUT.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
