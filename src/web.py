# -*- coding: utf-8 -*-
"""把單一成品 HTML 拆成可託管的靜態站。

為什麼要拆：
  自建版把資料全部內嵌成單一檔案，是因為 `file://` 不准跨檔讀取——雙擊就能開、
  複製給誰都不會壞。但要放上網給同事看，單檔有兩個問題：

    1. 每天都得重傳整份 16.35 MB，其中 16.18 MB 是昨天就已經傳過的資料。
    2. Cloudflare Pages 單檔上限 25 MiB。2026-10-08 量到 16.35 MB、
       每個交易日長約 263 KB，**大約 40 個交易日後就會撞上**。

  拆開之後（2026-10-08 實測）：

    骨架 index.html      0.17 MB   每天都換（裡面列著日檔清單）
    d/core.js            0.52 MB   每天都換（dates、hist、groups…）
    d/tdcc.js            2.53 MB   每週換一次
    d/<date>.js          0.26 MB   **只有新的那天要傳**

  每日上傳量 16.35 MB → 約 0.95 MB，而且沒有任何一個檔案會接近 25 MiB。

怎麼拆：
  用**同步 `<script src>`**，不是 fetch。同步 script 保證在主程式之前依序執行完，
  所以 BUNDLE 在主程式跑到第一行時就已經組好了——template.html 裡除了
  `var BUNDLE = window.BUNDLE || …` 那一行以外，**其餘程式碼完全不用改**。
  改用 fetch 的話整個初始化要改成非同步，那是沒必要的風險。

  50 支 script 看起來很多，但 HTTP/2 會並行下載，而且沒變的日檔會直接吃瀏覽器快取。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import build

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_SUB = "d"


def _js(path: Path, expr: str) -> int:
    """寫一支賦值用的 .js，回傳位元組數。"""
    path.write_text(expr, encoding="utf-8")
    return len(expr.encode("utf-8"))


def render_web(bundle: dict, out_dir: Path = WEB_DIR) -> dict:
    """把 bundle 拆成 index.html + d/*.js，回傳各部分大小。"""
    d_dir = out_dir / DATA_SUB
    # 舊的日檔如果不清掉會越積越多（資料視窗往前滾，最舊那天會被淘汰），
    # 部署時那些殭屍檔還是會被一起上傳。
    if d_dir.exists():
        shutil.rmtree(d_dir)
    d_dir.mkdir(parents=True, exist_ok=True)

    days = bundle.get("days") or {}
    tdcc = bundle.get("tdcc") or {}
    core = {k: v for k, v in bundle.items() if k not in ("days", "tdcc")}

    def dump(o) -> str:
        return json.dumps(o, ensure_ascii=False, separators=(",", ":"))

    sizes = {}
    # core 先建立 BUNDLE，之後每支日檔往裡面塞一天。順序由 index.html 保證。
    sizes["core"] = _js(d_dir / "core.js",
                        "var BUNDLE=" + dump(core) + ";BUNDLE.days={};BUNDLE.tdcc={};\n")
    sizes["tdcc"] = _js(d_dir / "tdcc.js", "BUNDLE.tdcc=" + dump(tdcc) + ";\n")

    dates = bundle.get("dates") or []
    sizes["days"] = 0
    for d in dates:
        sizes["days"] += _js(d_dir / (d + ".js"),
                             "BUNDLE.days[" + dump(d) + "]=" + dump(days.get(d, {})) + ";\n")

    # 骨架：把 __DATA_SCRIPTS__ 換成依序載入的 script 標籤，__DATA__ 留空物件
    # （那一行永遠不會被 parse，但留著讓單檔版與網頁版共用同一份 template）。
    tpl = build.TEMPLATE_PATH.read_text(encoding="utf-8")
    tpl = tpl.replace("__CHART_JS__", build.CHART_PATH.read_text(encoding="utf-8"))
    tpl = tpl.replace("__PANEL_JS__", build.PANEL_PATH.read_text(encoding="utf-8"))
    tags = ['<script src="%s/core.js"></script>' % DATA_SUB,
            '<script src="%s/tdcc.js"></script>' % DATA_SUB]
    tags += ['<script src="%s/%s.js"></script>' % (DATA_SUB, d) for d in dates]
    latest = dates[-1] if dates else ""
    html = (tpl.replace("__DATE__", latest)
               .replace("__DATA_SCRIPTS__", "\n".join(tags))
               .replace("__DATA__", "{}"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    sizes["shell"] = len(html.encode("utf-8"))
    sizes["dates"] = len(dates)
    return sizes
