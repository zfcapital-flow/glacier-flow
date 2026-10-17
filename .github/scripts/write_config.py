# -*- coding: utf-8 -*-
"""雲端執行前，把 GitHub Secrets 寫成程式要讀的設定檔。

**有 Secret 才寫**，沒有就不寫——程式本來就是「沒設定檔＝略過那一步」：
  LINE_URL + LINE_SECRET          → data/_line/config.json      （LINE 推播）
  REPORT_URL + REPORT_SECRET      → data/_reports/config.json   （藏鋒報告清單）
  CLOUDFLARE_API_TOKEN            → web/deploy.json             （上架到 glacier-flow）

第一階段（跟本機並行比對）一個 Secret 都不放：雲端只抓資料、建成品、存回倉庫，
不上架、不發 LINE，不會跟本機重複。這些檔案都在 .gitignore 裡，不會被存回倉庫。
"""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def put(path: Path, obj: dict, what: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    print(f"  已設定：{what}")


env = os.environ.get
if env("LINE_URL") and env("LINE_SECRET"):
    put(ROOT / "data/_line/config.json", {"url": env("LINE_URL"), "secret": env("LINE_SECRET")}, "LINE 推播")
else:
    print("  沒有 LINE Secrets：不發 LINE")
if env("REPORT_URL") and env("REPORT_SECRET"):
    put(ROOT / "data/_reports/config.json", {"url": env("REPORT_URL"), "secret": env("REPORT_SECRET")}, "藏鋒報告清單")
else:
    print("  沒有報告清單 Secrets：沿用倉庫裡的清單")
if env("CLOUDFLARE_API_TOKEN"):
    put(ROOT / "web/deploy.json", {"project": "glacier-flow"}, "上架到 glacier-flow")
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as f:
        f.write("FLOW_DEPLOY=1\n")
else:
    print("  沒有 Cloudflare Secret：不上架")
