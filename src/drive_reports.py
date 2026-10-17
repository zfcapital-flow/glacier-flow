# -*- coding: utf-8 -*-
"""藏鋒報告索引：雲端硬碟「藏鋒重點企業 > 代號 > 1.資訊摘要」裡有哪些報告。

本機沒有 Google 金鑰。清單由一支自己的 Google Apps Script（gas/報告索引_資金流向.gs）
每天 14:00 掃好、存成 JSON；這支只負責 POST 過去拿回來，存到 data/_reports/index.json。
selfbuilt 建置時讀這個檔，網站的個股面板顯示「藏鋒報告」連結（點了開雲端硬碟）。

**只讀。** GAS 那邊對藏鋒資料夾只讀名稱／連結／修改日，不改任何檔案。
網站上只放連結：看得到內容的，還是只有原本就有雲端硬碟權限的人。

設定檔 data/_reports/config.json（沒有這個檔＝不抓，每日流程照跑、不報錯）：
    { "url": "https://script.google.com/macros/s/…/exec", "secret": "跟 GAS 的 REPORT_SECRET 一樣" }

抓失敗不覆蓋舊檔：網站沿用上一次的清單。

  python src/drive_reports.py          # 抓一次
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "data" / "_reports"
CONFIG = BASE / "config.json"
INDEX = BASE / "index.json"


def say(m: str) -> None:
    try:
        print(m)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(m.encode(enc, "replace").decode(enc))


def load_config():
    if not CONFIG.exists():
        return None
    try:
        c = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception as e:                                     # noqa: BLE001
        say(f"  [注意] 報告索引設定檔讀不了（{e}），略過。")
        return None
    return c if c.get("url") and c.get("secret") else None


def fetch(cfg: dict) -> dict:
    body = json.dumps({"secret": cfg["secret"]}).encode("utf-8")
    req = urllib.request.Request(cfg["url"], data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    # GAS 網頁應用程式：POST 後回 302，內容在轉址後的網址（urllib 預設會跟）。
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def load() -> dict:
    """{代號: [{n 檔名, u 連結, m 修改日}]}；沒有就空的。selfbuilt 用。"""
    if not INDEX.exists():
        return {}
    try:
        return json.loads(INDEX.read_text(encoding="utf-8")).get("stocks", {})
    except Exception:                                          # noqa: BLE001
        return {}


def main(argv=None) -> int:
    cfg = load_config()
    if not cfg:
        say("  藏鋒報告索引未設定（沒有 data/_reports/config.json），略過。")
        return 0
    try:
        j = fetch(cfg)
    except Exception as e:                                     # noqa: BLE001
        say(f"  [注意] 藏鋒報告索引抓不到（{type(e).__name__}），沿用上一次的清單。")
        return 1
    if not j.get("ok") or not isinstance(j.get("stocks"), dict):
        say(f"  [注意] 藏鋒報告索引回應不對（{str(j.get('error', ''))[:80]}），沿用上一次的清單。")
        return 1
    BASE.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
    n = sum(len(v) for v in j["stocks"].values())
    say(f"  藏鋒報告索引：{len(j['stocks'])} 家、{n} 個檔案（雲端建立於 {j.get('built', '?')}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
