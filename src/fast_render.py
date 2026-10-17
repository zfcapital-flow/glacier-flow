# -*- coding: utf-8 -*-
"""只改了 template.html / chart.js / panel.js 時的快速預覽。

完整建置（selfbuilt.main）每次約 1 分鐘：要重抓藏鋒選股站、重算 54 天資料。
畫面調整不需要那些——直接拿上次建置留下的 data/_cache/last_bundle.json 重新套模板，幾秒完成。
**只更新本機 output/ 單檔版，不動 web/、不部署。** 資料若有更新，仍要跑一次完整建置。
"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build

t = time.time()
src = build.DATA_DIR / "_cache" / "last_bundle.json"
if not src.exists():
    sys.exit("[中止] 沒有 last_bundle.json，先跑一次完整建置（selfbuilt）。")
bundle = json.loads(src.read_text(encoding="utf-8"))
out = build.OUT_DIR / "資金流向選股對照_自建.html"
out.write_text(build.render(bundle), encoding="utf-8")
print(f"ok  {out.stat().st_size/1024/1024:.1f} MB  {time.time()-t:.1f}s")
