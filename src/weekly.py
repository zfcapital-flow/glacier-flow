#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每週集保更新流程
================
集保每週五結算。先探測站上最新週次，只重抓落後的股票，再重建成品。

由 GitHub Actions（.github/workflows/weekly.yml）每週六 09:00 呼叫。

用法：
    python weekly.py
    python weekly.py --include-sheet   # 連 Sheet 來源的 132 檔也從網站更新
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build            # noqa: E402
import selfbuilt        # noqa: E402
import tdcc_fetch       # noqa: E402

from daily import deploy, rule, step   # noqa: E402


def main(argv: list) -> int:
    include_sheet = "--include-sheet" in argv
    t0 = time.time()

    rule("集保每週更新")
    print("")
    print("  集保（股權分散）每週五結算。")
    print("  先抓集保官方開放資料（全市場一次到位）；抓不到才退回 norway 逐檔更新。")

    try:
        step(1, 3, "更新集保")
        # 2026-12-05 全站維護：加 --all＝全市場。官方開放資料本來就是全市場一次下載，不多花時間；
        # 原本只收曾被選到的股票，台揚 2314 等 47 檔有交易卻一直沒有集保
        tdcc_fetch.main(["--weekly", "--all"] + (["--include-sheet"] if include_sheet else []))

        # **要重建的是自建版。**
        # 原本只有 build.main(["--rebuild"])，那重建的是 2026-09-30 就停更的
        # Tide 版——新抓的集保根本沒進到現在在用的成品裡。
        # 實務上晚上 19:00 的 daily 會補上，但「跑完週更卻看不到新集保」
        # 本身就是會讓人懷疑資料沒抓到的那種錯。
        # 上市櫃日期（2026-11-10：選股專區「上市櫃時間」），幾乎不會變，一週更新一次
        try:
            import listing
            listing.main([])
        except Exception as e:                                 # noqa: BLE001
            print(f"  [注意] 上市櫃日期失敗（{e}），沿用上一份。")

        # 資本支出、合約負債（2026-11-10）：觀測站 XBRL 一季要下載十幾分鐘，放每週跑；公布期間更新最新一季，其他時候沒事做
        try:
            import xbrl_more
            xbrl_more.main([])
        except Exception as e:                                 # noqa: BLE001
            print(f"  [注意] 資本支出／合約負債失敗（{e}），沿用上次的資料。")

        step(2, 3, "重建成品（自建版）")
        selfbuilt.main([])

        # 2026-10-17 補上：原本週更只重建本機成品、不上架，
        # 週六抓到的新集保要等週一晚上的 daily 才上得了網站。
        # deploy() 自己會處理「沒有 deploy.json 就略過」與失敗不中斷。
        step(3, 3, "上架")
        deploy()

    except SystemExit as e:
        if e.code not in (0, None):
            rule("失敗")
            print("")
            print(f"  {e}")
            return 1
        raise
    except KeyboardInterrupt:
        rule("已中斷")
        print("")
        print("  已抓到的每檔都存成獨立檔案，重跑會接續，不會白做。")
        return 130

    out = build.OUT_DIR / selfbuilt.OUT_FILE
    rule("完成")
    print("")
    print(f"  成品：{out}")
    if out.exists():
        print(f"  大小：{out.stat().st_size/1024/1024:.1f} MB")
    print(f"  耗時：{time.time()-t0:.0f} 秒")
    print("")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
