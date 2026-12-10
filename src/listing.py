# -*- coding: utf-8 -*-
"""上市櫃日期（2026-11-10 使用者：選股專區「其他指標」要有「上市櫃時間」）。

來源（官方開放資料，一次全市場）：
  上市  https://openapi.twse.com.tw/v1/opendata/t187ap03_L   欄位「公司代號」「上市日期」（YYYYMMDD）
  上櫃  https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O  欄位 SecuritiesCompanyCode、DateOfListing

存法：data/_info/listing.json  →  {代號: "YYYY-MM-DD"}。抓不到就沿用上一份（上市日期幾乎不會變）。
同一份資料順便存已發行股數（2026-12-10 使用者：企業法人動向加「股份買賣超比」＝法人淨買賣超股數 ÷ 已發行股數）：
  data/_info/shares.json  →  {代號: 已發行普通股數（股）}；上市欄位「已發行普通股數或TDR原股發行股數」、上櫃欄位 IssueShares。
每週集保（weekly.py）跑一次。

  python -X utf8 src/listing.py
"""
from __future__ import annotations

import json
import ssl
import sys
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "_info" / "listing.json"
OUT_SH = OUT.with_name("shares.json")
SRC = (("https://openapi.twse.com.tw/v1/opendata/t187ap03_L", "公司代號", "上市日期", "已發行普通股數或TDR原股發行股數"),
       ("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O", "SecuritiesCompanyCode", "DateOfListing", "IssueShares"))
_CTX = ssl.create_default_context()
_CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT      # 政府網站憑證少 Subject Key Identifier，Python 3.14 嚴格檢查會擋


def fetch() -> tuple[dict, dict]:
    out, sh = {}, {}
    for url, kc, kd, ks in SRC:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), context=_CTX, timeout=90) as r:
            rows = json.loads(r.read().decode("utf-8-sig"))
        for x in rows:
            c, d = str(x.get(kc) or "").strip(), str(x.get(kd) or "").strip()
            if c and len(d) == 8 and d.isdigit():
                out[c] = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            n = str(x.get(ks) or "").replace(",", "").strip()
            if c and n.isdigit() and int(n) > 0:
                sh[c] = int(n)
    return out, sh


def main(argv=None) -> int:
    try:
        d, sh = fetch()
    except Exception as e:                                     # noqa: BLE001
        print(f"  [注意] 上市櫃日期抓不到（{type(e).__name__}），沿用上一份。")
        return 0
    if len(d) < 1000:
        print(f"  [注意] 上市櫃日期只抓到 {len(d)} 家，太少，沿用上一份。")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"  上市櫃日期：{len(d)} 家")
    if len(sh) >= 1000:
        OUT_SH.write_text(json.dumps(sh, separators=(",", ":")), encoding="utf-8")
        print(f"  已發行股數：{len(sh)} 家")
    else:
        print(f"  [注意] 已發行股數只抓到 {len(sh)} 家，沿用上一份。")
    return 0


def load() -> dict:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return {}


def load_shares() -> dict:
    """{代號: 已發行股數（股）}；沒有這份檔回 {}（頁面那一欄留空）"""
    try:
        return json.loads(OUT_SH.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return {}


if __name__ == "__main__":
    sys.exit(main())
