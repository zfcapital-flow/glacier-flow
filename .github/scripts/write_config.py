# -*- coding: utf-8 -*-
"""雲端執行前，把 GitHub Secrets／Variables 寫成程式要讀的設定檔。

**有才寫**，沒有就不寫——程式本來就是「沒設定檔＝略過那一步」：
  LINE_URL + LINE_SECRET                      → data/_line/config.json         （LINE 推播，對外版預設不設）
  CLOUDFLARE_API_TOKEN + PAGES_PROJECT（變數）→ web/deploy.json                （上架到 Cloudflare Pages）
  D1_DATABASE_ID、ACCESS_TEAM、ACCESS_AUD、PICK2_HIDE、ROT_SHOW、VID_SHOW、US_SHOW、DIV_SHOW、SPRITE_EDIT（變數）→ 填進 cf_pages/ 的 YOUR_…（見 fill_cf_pages）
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
    # 依登入者隱藏選股專區II（2026-11-11 使用者）：GitHub 變數 PICK2_HIDE＝Email 名單（逗號分開）；沒設＝誰都看得到
    me = cf / "functions" / "internal" / "api" / "me.js"
    if me.exists():
        hide = (env("PICK2_HIDE") or "").strip()
        show = (env("ROT_SHOW") or "").strip()   # 2026-11-30 使用者：產業輪動暫時只給名單裡的帳號看；沒設＝誰都看得到
        dv = (env("DIV_SHOW") or "").strip()     # 2026-12-07 使用者：個股頁配股配息只給名單裡的帳號；規則同 VID_SHOW
        us = (env("US_SHOW") or "").strip()      # 2026-12-07 使用者：選股專區II 的美股只給名單裡的帳號；規則同 VID_SHOW
        vid = (env("VID_SHOW") or "").strip()    # 2026-12-07 使用者：比較圖錄影只給名單裡的帳號；沒設＝誰都看不到，* ＝所有登入的人
        me.write_text(me.read_text(encoding="utf-8").replace("YOUR_PICK2_HIDE", hide.replace("'", "")).replace("YOUR_ROT_SHOW", show.replace("'", ""))
                      .replace("YOUR_VID_SHOW", vid.replace("'", "")).replace("YOUR_US_SHOW", us.replace("'", ""))
                      .replace("YOUR_DIV_SHOW", dv.replace("'", ""))
                      .replace("YOUR_ZPB_SHOW", (env("ZPB_SHOW") or "").strip().replace("'", "")), encoding="utf-8")
    # 2026-12-29 使用者：小精靈台詞線上修改的名單（SPRITE_EDIT；沒設＝退回 DIV_SHOW 名單，見 spritelines.js）
    sp = cf / "functions" / "internal" / "api" / "spritelines.js"
    if sp.exists():
        sp.write_text(sp.read_text(encoding="utf-8").replace("YOUR_SPRITE_EDIT", (env("SPRITE_EDIT") or "").strip().replace("'", ""))
                      .replace("YOUR_DIV_SHOW", (env("DIV_SHOW") or "").strip().replace("'", "")), encoding="utf-8")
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
        # 嵌入官網用的第二個專案（2026-11-16）：變數 PAGES_EMBED＝專案名；沒設＝<PAGES_PROJECT>-embed；設 off＝不做
        emb = (env("PAGES_EMBED") or "").strip() or f"{proj}-embed"
        if emb.lower() == "off":
            emb = ""
        put(ROOT / "web/deploy.json", {"project": proj, "embed": emb}, f"上架到 Cloudflare Pages：{proj}" + (f"＋嵌入用 {emb}" if emb else ""))
        mw0 = ROOT / "cf_pages" / "functions" / "_middleware.js"
        if emb and mw0.exists():
            mw0.write_text(mw0.read_text(encoding="utf-8").replace("YOUR_EMBED_PROJECT", emb), encoding="utf-8")
        if env("GITHUB_ENV"):
            with open(env("GITHUB_ENV"), "a", encoding="utf-8") as f:
                f.write("FLOW_DEPLOY=1\n")
        fill_cf_pages(proj)
else:
    print("  沒有 CLOUDFLARE_API_TOKEN：不上架")
