# -*- coding: utf-8 -*-
"""雲端執行前，把 GitHub Secrets／Variables 寫成程式要讀的設定檔。

**有才寫**，沒有就不寫——程式本來就是「沒設定檔＝略過那一步」：
  LINE_URL + LINE_SECRET                      → data/_line/config.json         （LINE 推播，對外版預設不設）
  CLOUDFLARE_API_TOKEN + PAGES_PROJECT（變數）→ web/deploy.json                （上架到 Cloudflare Pages）
  D1_DATABASE_ID、ACCESS_TEAM、ACCESS_AUD、LINE_EDITORS（變數）→ 填進 cf_pages/ 的 YOUR_…（見 fill_cf_pages）
  GEMINI_API_KEY                              → ../_credentials/gemini_translate.json（重大新聞英文標題翻譯）

這些檔案都在 .gitignore 裡或在專案外，不會被存回倉庫。
"""
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def put(path: Path, obj: dict, what: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    print(f"  已設定：{what}")


def fill_cf_pages(proj: str) -> None:
    """把 cf_pages/ 裡的 YOUR_… 換成 GitHub 變數的值（只改這次執行的工作目錄，不會存回倉庫）。

      PAGES_PROJECT    Pages 專案名稱
      D1_DATABASE_ID   畫線用的 D1 資料庫 ID；沒設就拿掉 D1 綁定（畫線只存在各自的瀏覽器）
      ACCESS_TEAM      Cloudflare Access 團隊名稱（https://<這個>.cloudflareaccess.com）
      ACCESS_AUD       Access 應用程式的 AUD
      LINE_EDITORS     能改共用畫線的人的 Email，逗號分隔
    """
    cf = ROOT / "cf_pages"
    wj = cf / "wrangler.jsonc"
    t = wj.read_text(encoding="utf-8").replace("YOUR_PAGES_PROJECT", proj)
    d1 = (env("D1_DATABASE_ID") or "").strip()
    if d1:
        t = t.replace("YOUR_D1_DATABASE_ID", d1)
    else:
        t = re.sub(r',?\s*//[^\n]*\n\s*"d1_databases"\s*:\s*\[.*?\]\s*', "\n", t, flags=re.S)
        print("  [注意] 沒有設定變數 D1_DATABASE_ID：不綁 D1，K 線畫線只存在各自的瀏覽器")
    wj.write_text(t, encoding="utf-8")
    mw = cf / "functions" / "_middleware.js"
    team, aud = (env("ACCESS_TEAM") or "").strip(), (env("ACCESS_AUD") or "").strip()
    if team and aud:
        m = mw.read_text(encoding="utf-8").replace("YOUR_TEAM", team).replace("YOUR_ACCESS_APP_AUD", aud)
        mw.write_text(m, encoding="utf-8")
    else:
        print("  [注意] 沒有設定變數 ACCESS_TEAM／ACCESS_AUD：畫線 API 一律 404（網站其他部分正常）")
    eds = [e.strip() for e in (env("LINE_EDITORS") or "").split(",") if e.strip()]
    if eds:
        lj = cf / "functions" / "internal" / "api" / "lines.js"
        s = lj.read_text(encoding="utf-8")
        s = re.sub(r"const EDITORS = \[[^\]]*\];", "const EDITORS = " + json.dumps([e.lower() for e in eds]) + ";", s)
        lj.write_text(s, encoding="utf-8")
    print("  已設定：Cloudflare Pages 設定（cf_pages/）")


env = os.environ.get
if env("LINE_URL") and env("LINE_SECRET"):
    put(ROOT / "data/_line/config.json", {"url": env("LINE_URL"), "secret": env("LINE_SECRET")}, "LINE 推播")
if env("GEMINI_API_KEY"):
    put(ROOT.parent / "_credentials" / "gemini_translate.json", {"key": env("GEMINI_API_KEY")}, "標題翻譯")
if env("CLOUDFLARE_API_TOKEN"):
    proj = (env("PAGES_PROJECT") or "").strip()
    if not proj:
        print("  [注意] 有 CLOUDFLARE_API_TOKEN 但沒有設定變數 PAGES_PROJECT（Pages 專案名稱），這次不上架")
    else:
        put(ROOT / "web/deploy.json", {"project": proj}, f"上架到 Cloudflare Pages：{proj}")
        if env("GITHUB_ENV"):
            with open(env("GITHUB_ENV"), "a", encoding="utf-8") as f:
                f.write("FLOW_DEPLOY=1\n")
        fill_cf_pages(proj)
else:
    print("  沒有 CLOUDFLARE_API_TOKEN：不上架")
