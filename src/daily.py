#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日更新流程（兩個版本一起更新）
================================
1. Tide 版資料   — 抓 Tide 最新交易日
2. 自建版資料     — 抓證交所／櫃買最近缺的交易日
3. 集保增量      — 補「今天新出現、以前沒抓過」的股票
4. Tide 版成品   — output/資金流向選股對照.html
5. 自建版成品     — output/資金流向選股對照_自建.html

由 `每日更新.bat` 呼叫。**流程寫在這裡而不是寫在 .bat 裡**，因為 cmd.exe 讀 .bat
是用系統 ANSI 編碼（Big5）而非 UTF-8，中文寫進 .bat 會變亂碼並被當成指令執行。
.bat 只留純 ASCII，所有中文由 Python 印。

用法：
    python daily.py
    python daily.py --skip-tdcc        # 不補集保
    python daily.py                    # 預設：只更新自建版
    python daily.py --with-tide        # 自建版 ＋ Tide 版
    python daily.py --only-tide        # 只更新 Tide 版
    python daily.py --only-selfbuilt   # 只更新自建版（同預設）
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

# 排程只部署 release/ 裡已核准的版本；src/ 的修改要跑 release.py 才會上線（2026-10-16）
os.environ.setdefault("FLOW_RELEASE", "1")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build            # noqa: E402
import selfbuilt        # noqa: E402
import etf_pcf          # noqa: E402
import drive_reports    # noqa: E402
import futures          # noqa: E402
import line_push        # noqa: E402
import sheet_sync       # noqa: E402
import tdcc_fetch       # noqa: E402
import twse             # noqa: E402

TWSE_BACK = 7          # 自建版每次往前檢查幾個平日（已快取的會跳過）
ETF_BACK = 10          # 主動 ETF 往前檢查幾個交易日。已抓過的會跳過，
                       # 設 10 是為了補「某天流程沒跑」留下的洞。

# 上架設定檔。**存在才部署**，所以沒要分享的人完全不受影響，
# 也不必在排程或 .bat 上多掛參數——那種要記得加的旗標遲早會漏掉。
#   web/deploy.json  →  {"project": "glacier-flow"}
DEPLOY_CFG = Path(__file__).resolve().parent.parent / "web" / "deploy.json"


def deploy_cfg() -> dict | None:
    try:
        import json
        return json.loads(DEPLOY_CFG.read_text(encoding="utf-8"))
    except Exception:
        return None


def say(line: str) -> None:
    """印一行外部程式的輸出，**保證不會因為編碼炸掉**。

    Windows 排程跑出來的主控台是 cp950，而 wrangler 的輸出帶 emoji（✨ ✅ 🌎）。
    直接 print 會丟 UnicodeEncodeError——而且那個例外會從 deploy() 一路往上拋，
    把整個每日流程的最後一步變成失敗，即使檔案其實已經成功上傳了。
    實際踩過：上架完成，然後 'cp950' codec can't encode character '\u2728'。
    """
    enc = (getattr(sys.stdout, "encoding", None) or "utf-8")
    print(line.encode(enc, "replace").decode(enc, "replace"))


def deploy() -> None:
    """把 web/ 推上 Cloudflare Pages。

    **失敗不中斷整個流程。** 資料已經抓好、成品已經產好了，
    上傳失敗只是同事看到的還是昨天的版本——不該因此讓本機那份也沒更新。
    """
    import shutil
    import subprocess
    cfg = deploy_cfg() or {}
    proj = cfg.get("project")
    if not proj:
        print("  web/deploy.json 裡沒有 project，略過上架。")
        return
    exe = shutil.which("wrangler") or shutil.which("wrangler.cmd")
    if not exe:
        print("  找不到 wrangler，略過上架。安裝：npm install -g wrangler")
        return
    web = DEPLOY_CFG.parent
    print(f"  wrangler pages deploy → {proj}")
    try:
        r = subprocess.run([exe, "pages", "deploy", str(web), "--project-name", proj],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=900)
    except Exception as e:
        print(f"  [注意] 上架失敗（{e}），本機成品不受影響。")
        return
    tail = [x for x in (r.stdout or "").splitlines() if x.strip()][-3:]
    for x in tail:
        say("  " + x)
    if r.returncode != 0:
        err = [x for x in (r.stderr or "").splitlines() if x.strip()][-3:]
        for x in err:
            say("  " + x)
        print("  [注意] 上架失敗，本機成品不受影響。下次執行會再試。")


def rule(title: str) -> None:
    print("")
    print("=" * 56)
    print(f"  {title}")
    print("=" * 56)


def step(n: int, total: int, title: str) -> None:
    print("")
    print(f"--- {n}/{total} {title} " + "-" * max(0, 34 - len(title)))


def main(argv: list) -> int:
    # 2026-09-30 起預設只跑自建版。Tide 版剩下的獨有價值只有它自己的 110 個板塊分類，
    # 其餘全面落後：8 天稀疏快照（無法回補）對 62 天連續、沒有法人分項／融資融券／
    # 成交金額佔比、累計淨額因資料不連續已停用、而且依規格 §2 不可外流。
    # 資料正確性改由 twse.py --verify 的八項算術檢查把關，比「跟 Tide 對照」更直接。
    # **保留程式與快取不刪**：Tide 資料無法回補，現在刪掉就永遠拿不回那段歷史，
    # 留著至少讓「隨時可以重新開始抓」這個選項還在。
    only_tide = "--only-tide" in argv
    only_self = "--only-selfbuilt" in argv
    want_tide = "--with-tide" in argv
    do_tide = only_tide or (want_tide and not only_self)
    do_self = not only_tide
    do_tdcc = "--skip-tdcc" not in argv

    steps = []
    if do_tide:
        steps.append("tide_data")
    if do_self and sheet_sync.csv_url():
        steps.append("sheet")
    if do_self:
        steps.append("self_data")
    if do_tdcc:
        steps.append("tdcc")
    if do_self:
        steps.append("etf")
    if do_self:
        steps.append("fut")
    if do_tide:
        steps.append("tide_out")
    if do_self:
        steps.append("self_out")
    if do_self and deploy_cfg():
        steps.append("deploy")
    if do_self and line_push.load_config():
        steps.append("line")
    total = len(steps)
    t0 = time.time()

    rule("資金流向 × 藏鋒選股 — 每日更新")
    print("")
    print("  藏鋒選股約 16:00 更新、Tide 約 18:30 更新，")
    print("  證交所與櫃買的法人資料約 16:00~18:00 陸續出。")
    print("  Tide 版一律以 Tide 的日期為準，所以 18:30 前跑會拿到前一個交易日，")
    print("  這是正常的；自建版不受 Tide 影響，官方資料一出就抓得到。")

    n = 0
    try:
        if do_tide:
            n += 1; step(n, total, "Tide 版資料")
            build.main([])

        # 族群同步要排在成品之前，否則今天改的 Sheet 要等到明天才看得到。
        # **失敗不中斷**：抓不到就沿用現有名單，沒有理由因為 Google 掛了而不出成品。
        if do_self and sheet_sync.csv_url():
            n += 1; step(n, total, "我的族群（Google Sheet）")
            try:
                sheet_sync.sync()
            except Exception as e:
                print(f"  [注意] Sheet 同步失敗（{e}），沿用現有名單。")

        if do_self:
            n += 1; step(n, total, "自建版資料（證交所／櫃買）")
            print(f"  檢查最近 {TWSE_BACK} 個平日，已快取的會跳過。")
            print("")
            twse.main(["--back", str(TWSE_BACK)])

        if do_tdcc:
            n += 1; step(n, total, "集保增量")
            print("  集保是週更資料，這一步只補「今天新出現、以前沒抓過」的股票。")
            print("  沒有新股票時會直接跳過；要中斷按 Ctrl+C。")
            print("")
            # 雲端（GitHub Actions，FLOW_CLOUD=1）：norway 擋國外機房（實測 403），逐檔補抓只會一路失敗。
            # 新股票改由每週官方開放資料帶進來（從那一週開始累積，沒有 26 週歷史）。
            if os.environ.get("FLOW_CLOUD") == "1":
                print("  雲端執行：略過 norway 逐檔增量（國外機房會被擋），新股票由每週官方資料補上。")
            else:
                tdcc_fetch.main(["--gap=3"])
            # 週五晚上（21:30 那一次）順便試抓本週集保（使用者 2026-10-16 同意）。
            # 集保每週五結算。--weekly 先抓集保官方開放資料（全市場一次、幾秒，2026-10-17 起）；
            # 官方若還是上週，就只是把上週再覆蓋一次，週六 09:00 的每週更新會再抓。
            # 官方抓不到才退回 norway 逐檔（約 1~2 小時）。
            from datetime import datetime as _dt
            _now = _dt.now()
            if _now.weekday() == 4 and _now.hour >= 21:
                print("")
                print("  週五晚上：試抓本週集保（還沒出來就跳過，週六早上會再抓）。")
                try:
                    tdcc_fetch.main(["--weekly"])
                except SystemExit as e:
                    print(f"  [注意] 本週集保試抓沒有完成（{e}），週六早上會再抓。")

        # 主動 ETF 的 PCF。**排在成品之前**，不然今天的進出要等明天才看得到。
        # 失敗不中斷：抓不到就沿用既有的日檔，成品裡那一頁會停在前一天。
        if do_self:
            n += 1; step(n, total, "主動 ETF 持股")
            print("  統一投信 PCF，每個交易日收盤後揭露。只補缺的日子。")
            print("")
            try:
                etf_pcf.main(["--back", str(ETF_BACK)])
            except Exception as e:
                print(f"  [注意] 主動 ETF 抓取失敗（{e}），沿用既有資料。")

        # 股票期貨成交量（排行榜「成交量」頁右欄）。失敗不中斷。
        # 期交所的日行情收盤後約 15:00 就有，比法人資料早，不會是瓶頸。
        if do_self:
            n += 1; step(n, total, "股票期貨成交量")
            print("  期交所每日行情，只補缺的日子。")
            print("")
            try:
                futures.main(["--back", str(TWSE_BACK)])
            except Exception as e:
                print(f"  [注意] 股票期貨抓取失敗（{e}），沿用既有資料。")

        # 藏鋒報告索引（雲端硬碟 1.資訊摘要 的清單）。不佔步驟數；沒設定就略過，失敗沿用舊清單。
        if do_self:
            try:
                drive_reports.main([])
            except Exception as e:
                print(f"  [注意] 藏鋒報告索引失敗（{e}），沿用既有清單。")

        if do_tide:
            n += 1; step(n, total, "Tide 版成品")
            build.main(["--rebuild"])

        if do_self:
            n += 1; step(n, total, "自建版成品")
            selfbuilt.main([])

        # 上架給同事看。**沒設定就安靜跳過**——沒有要分享的人不該被這一步打擾。
        if do_self and deploy_cfg():
            n += 1; step(n, total, "上架")
            deploy()

        # LINE 推播。**排在上架之後**：訊息裡附網頁連結，推出去時頁面要是新的。
        # 沒設定（data/_line/config.json）就不會有這一步；失敗不中斷、下次會再試。
        if do_self and line_push.load_config():
            n += 1; step(n, total, "LINE 推播")
            try:
                line_push.main([])
            except Exception as e:                            # noqa: BLE001
                print(f"  [注意] LINE 推播失敗（{e}），不影響其他步驟。")

    except SystemExit as e:
        if e.code not in (0, None):
            rule("失敗")
            print("")
            print(f"  {e}")
            print("")
            print("  常見狀況：")
            print("    - 「Tide 沒有 YYYY-MM-DD 的資料」→ 週末／假日，或還沒到 18:30")
            print("    - 連線被重置 → 網路問題，直接重跑即可（已下載的有快取）")
            print("    - 單獨重跑某一版：--only-selfbuilt / --only-tide")
            return 1
        raise
    except KeyboardInterrupt:
        rule("已中斷")
        print("")
        print("  已下載的都有快取，重跑會接續，不會白做。")
        return 130

    rule("完成")
    print("")
    for f in (build.OUT_FILE, selfbuilt.OUT_FILE):
        p = build.OUT_DIR / f
        if p.exists():
            print(f"  {p.name:<34} {p.stat().st_size/1024/1024:5.1f} MB")
    print(f"\n  位置：{build.OUT_DIR}")
    print(f"  耗時：{time.time()-t0:.0f} 秒")
    print("")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
