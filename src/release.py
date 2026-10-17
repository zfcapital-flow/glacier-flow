# -*- coding: utf-8 -*-
"""核准上線：把 src/ 工作中的畫面與 data/custom_class.json 複製進 release/，重建並部署。

使用者 2026-10-16：「先改本機端，最後再上線」。
- 平常的修改只動 src/（本機預覽用 fast_render.py 或 selfbuilt）。
- 每天 19:00 的排程（daily.py）設 FLOW_RELEASE=1，只會用 release/ 裡的版本，
  所以沒核准的修改不會被排程帶上線。
- 使用者說「上線」時跑這支：先備份舊的 release/，再複製、建置、部署。

用法：python release.py            # 複製＋建置＋部署
      python release.py --no-deploy  # 只複製、建置（不部署）
"""
import os
import shutil
import sys
import time
from pathlib import Path

os.environ["FLOW_RELEASE"] = "1"
SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
REL = ROOT / "release"
FILES = [(SRC / "template.html", "template.html"), (SRC / "chart.js", "chart.js"),
         (SRC / "panel.js", "panel.js"), (ROOT / "data" / "custom_class.json", "custom_class.json")]


def main(argv):
    stamp = time.strftime("%Y%m%d_%H%M")
    if REL.exists():
        bk = ROOT / "_backup" / f"release_{stamp}"
        shutil.copytree(REL, bk)
        print(f"舊的上線版備份到 {bk.relative_to(ROOT)}")
    REL.mkdir(exist_ok=True)
    for src, name in FILES:
        shutil.copy(src, REL / name)
        print(f"  {name}  ← {src.relative_to(ROOT)}")
    # LINE 訊號那則改用新版（今天誰進入系統），見 line_msg._use_v2()
    (REL / "line_version.txt").write_text("v2", encoding="utf-8")
    print("  line_version.txt  ← v2")
    sys.path.insert(0, str(SRC))
    import selfbuilt
    rc = None
    for i in range(3):                       # 選股站偶爾斷線，失敗就重試
        try:
            rc = selfbuilt.main([])
            break
        except SystemExit as e:
            rc = e.code
        except Exception as e:               # noqa: BLE001
            print(f"  建置失敗（{e}），20 秒後重試 {i + 1}/3")
            time.sleep(20)
    if rc not in (None, 0):
        print(f"[中止] 建置沒有成功（{rc}），沒有部署。")
        return 1
    if "--no-deploy" in argv:
        print("已建置上線版，未部署（--no-deploy）。")
        return 0
    import daily
    daily.deploy()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
