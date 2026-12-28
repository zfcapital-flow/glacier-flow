#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日更新流程（對外版）
======================
由 GitHub Actions（.github/workflows/daily.yml）一天跑三次：08:00 盤前、17:50 盤後、21:40 晚上。
1. 自建版資料   — 證交所／櫃買最近缺的交易日、開高低收、月營收、EPS、企業重訊、法說會清單
2. 集保         — 週五晚上試抓本週集保
3. 股票期貨、大盤觀測
4. 自建版成品   — output/資金流向選股對照_自建.html ＋ web/
5. 上架         — web/deploy.json 存在才推到 Cloudflare Pages

重大新聞、政策專區不在這裡抓：由每小時的 news.yml（info_refresh.py）負責，這裡建置時直接用它存好的那份。
本機要手動跑也可以：python -X utf8 src/daily.py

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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build            # noqa: E402
import selfbuilt        # noqa: E402
import futures          # noqa: E402
import line_push        # noqa: E402
import tdcc_fetch       # noqa: E402
import twse             # noqa: E402

TWSE_BACK = 7          # 自建版每次往前檢查幾個平日（已快取的會跳過）

# 上架設定檔。**存在才部署**，所以沒要分享的人完全不受影響，
# 也不必在排程上多掛參數——那種要記得加的旗標遲早會漏掉。雲端由 write_config.py 依 Secrets 寫出這個檔。
#   web/deploy.json  →  {"project": "YOUR_PAGES_PROJECT"}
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
    # wrangler 從 cwd 底下的 functions/ 打包畫線 API（cf_pages/functions/），所以 cwd 用 cf_pages/。
    # 只有 /internal/api/* 走 functions，其他都是靜態檔（不用每次開頁都跑一次 function）。
    fn_dir = web.parent / "cf_pages"
    (web / "_routes.json").write_text(
        '{"version":1,"include":["/internal/*"],"exclude":[]}', encoding="utf-8")
    # 第一次上架時 Pages 專案還不存在：先建（已經有就只是回一個錯誤，不影響）。
    # --force：新版 wrangler 會把新專案轉成 Workers，加了才是一般的 Pages 專案（2026-11-09 實測）。
    try:
        subprocess.run([exe, "pages", "project", "create", proj, "--production-branch", "main", "--force"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, cwd=str(fn_dir))
    except Exception:                                          # noqa: BLE001
        pass
    print(f"  wrangler pages deploy → {proj}")
    emb = cfg.get("embed")
    # 2026-12-15：嵌入版另開執行緒同時上傳（用自己的暫存複本，不跟主站共用 _routes.json／wrangler.jsonc／w44.html）
    import threading
    emb_t = None
    if emb:
        emb_t = threading.Thread(target=deploy_embed, args=(exe, web, fn_dir, proj, emb), daemon=True)
        emb_t.start()
    try:
        r = subprocess.run([exe, "pages", "deploy", str(web), "--project-name", proj],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=900, cwd=str(fn_dir))
    except Exception as e:
        print(f"  [注意] 上架失敗（{e}），本機成品不受影響。")
        if emb_t:
            emb_t.join()
        return
    tail = [x for x in (r.stdout or "").splitlines() if x.strip()][-3:]
    for x in tail:
        say("  " + x)
    if r.returncode != 0:
        err = [x for x in (r.stderr or "").splitlines() if x.strip()][-3:]
        for x in err:
            say("  " + x)
        print("  [注意] 上架失敗，本機成品不受影響。下次執行會再試。")
    if emb_t:
        emb_t.join()


def deploy_embed(exe: str, web: Path, fn_dir: Path, proj: str, emb: str) -> None:
    """嵌入官網用的第二個 Pages 專案（2026-11-16 使用者）：同一份 web/，不掛 Cloudflare Access。
    每個請求都要經過 functions/_middleware.js 檢查來源（只准官網嵌入），所以 _routes.json 改成全部進 functions；
    wrangler.jsonc 的 name 換成這個專案。
    2026-12-15：改在暫存複本上做（web／cf_pages 各複製一份），不動原檔，才能跟主站同時上傳。"""
    import subprocess
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="embed_"))
    try:
        web2, fn2 = tmp / "web", tmp / "cf_pages"
        # 嵌入版不放 w44（4/4 產業週報只給三個帳號；嵌入版沒有登入）；_routes.json 由下面重寫
        shutil.copytree(web, web2, ignore=shutil.ignore_patterns("w44.html"))
        shutil.copytree(fn_dir, fn2)
        (web2 / "_routes.json").write_text('{"version":1,"include":["/*"],"exclude":["/icon-*","/manifest.webmanifest"]}', encoding="utf-8")
        wj = fn2 / "wrangler.jsonc"
        wj.write_text(wj.read_text(encoding="utf-8").replace(f'"name": "{proj}"', f'"name": "{emb}"'), encoding="utf-8")
        subprocess.run([exe, "pages", "project", "create", emb, "--production-branch", "main", "--force"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, cwd=str(fn2))
        print(f"  wrangler pages deploy → {emb}（嵌入官網用）")
        r = subprocess.run([exe, "pages", "deploy", str(web2), "--project-name", emb],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, cwd=str(fn2))
        for x in [x for x in (r.stdout or "").splitlines() if x.strip()][-2:]:
            say("  " + x)
        if r.returncode != 0:
            for x in [x for x in (r.stderr or "").splitlines() if x.strip()][-3:]:
                say("  " + x)
            print("  [注意] 嵌入用網址上架失敗，主網站不受影響。")
    except Exception as e:                                     # noqa: BLE001
        print(f"  [注意] 嵌入用網址上架失敗（{e}），主網站不受影響。")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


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
    if do_self:
        steps.append("self_data")
    if do_tdcc:
        steps.append("tdcc")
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
    print("  證交所與櫃買：收盤約 15:40、三大法人約 17:45、融資約 21:00 公布。")
    print("  還沒公布的會跳過，下一輪再補。")

    n = 0
    try:
        if do_tide:
            n += 1; step(n, total, "Tide 版資料")
            build.main([])

        # 2026-11-29 使用者：「我的族群」Google Sheet 同步拿掉（對外版不提供自訂族群，畫面也沒在用）

        if do_self:
            n += 1; step(n, total, "自建版資料（證交所／櫃買）")
            print(f"  檢查最近 {TWSE_BACK} 個平日，已快取的會跳過。")
            print("")
            twse.main(["--back", str(TWSE_BACK)])
            # 2026-12-26：法人買賣超事後會被證交所／櫃買修正（研華近 5 日從 -6.41 億變 +11.02 億），
            # 已存的完整日子再核對，不同就覆蓋。修正時間不固定（12/8 隔 13 個交易日仍有差異），
            # 所以 21 點後那一輪核對最近 20 個交易日；其他輪只核對最近 5 個
            # （2026-12-28：20 天在雲端要約 13 分鐘，每輪都跑會讓更新晚 15 分鐘）。
            try:
                from datetime import datetime as _dtr
                twse.main(["--recheck-insti", "20" if _dtr.now().hour >= 21 else "5"])
            except Exception as e:                                   # noqa: BLE001
                print(f"  [注意] 法人複查失敗（{e}），沿用已存的。")
            # 2026-11-30：21 點後那一輪（21:40），最新一天的上市成交量再對一次（收盤後的鉅額交易晚上才併進總量，16 點多抓的會少）。
            # 跟對內版同一套（twse.refresh_vol），兩邊的成交量才一致
            from datetime import datetime as _dtv
            if _dtv.now().hour >= 21:
                try:
                    twse.refresh_vol(twse.available()[-1])
                except Exception as e:                                   # noqa: BLE001
                    print(f"  [注意] 成交量複查失敗（{e}），沿用下午抓的。")
            # 開高低收（K 線、大盤觀測「站上均線比例／MMTH」）。補最近 10 個平日、已抓過的跳過。
            # data/_ohlc 有進倉庫，雲端也有歷史，照常抓。
            try:
                import ohlc
                print("")
                print("  開高低收（K 線、站上均線比例、MMTH）：")
                ohlc.main(["--backfill", "10"])
            except Exception as e:                                   # noqa: BLE001
                print(f"  [注意] 開高低收抓取失敗（{e}），K 線與市場寬度會停在前一天。")
            # 月營收、EPS（個股頁「基本資訊」）：只補沒抓過的、重抓公布中的那一期，平常幾秒就跑完。
            # 企業重訊（個股頁「企業價值」）、法說會簡報清單（「財報法說」）。
            # 重大新聞、政策專區由每小時的 news.yml 負責，這裡不重複抓（兩邊同時改同一份檔，存回倉庫時會衝突）。
            # 資產負債表、現金流量表（2026-11-10：ROE／ROA、營業現金流、負債比、資產負債結構），公布期間跟 EPS 一樣
            for mod, what in (("revenue", "月營收"), ("eps", "EPS／季財報"), ("fin_more", "資產負債表／現金流量表"), ("mops_news", "企業重訊"),
                              ("conf_slides", "法說會簡報清單"),
                              # 2026-12-05 全站維護：除權息原本沒有排進每日流程，資料停在 11/11 → 技術面還原股價漏了之後的除權息
                              ("exright", "除權息（技術面還原股價）"),
                              # 2026-12-07 使用者：個股頁「配股配息」（證交所、櫃買除權息公告＋預告，存 data/_div）。見 dividend.py
                              ("dividend", "配股配息"),
                              ("gpx", "選股站股價（選股專區技術面）"),
                              ("usx", "美股股價（指標篩選美股）"),
                              # 2026-12-07 使用者：美股產業觀測＋企業基本頁的範圍（道瓊、標普 500、那斯達克 100、費半成分股）。見 usidx.py
                              ("usidx", "美股四大指數成分股"),
                              # 2026-12-07 使用者：美股個股頁「基本資訊」（SEC 公開財報；要 SEC_UA_EMAIL）。見 usfin.py
                              ("usfin", "美股財報")):
                try:
                    print("")
                    print(f"  {what}：")
                    __import__(mod).main([])
                except Exception as e:                                   # noqa: BLE001
                    print(f"  [注意] {what}抓取失敗（{e}），個股頁沿用上次的資料。")
            # 上市櫃日期、財報細項（資本支出、合約負債等）：2026-11-11 使用者移到平日、晚上冷門時間 → 另外由 xbrl.yml 凌晨 02:30 跑。
            # 這裡只在手動加 --xbrl 時跑（本機補資料用）
            if "--xbrl" in argv:
                for mod, what, args in (("listing", "上市櫃日期", []), ("xbrl_more", "財報細項（XBRL）", ["--recent"])):
                    try:
                        print("")
                        print(f"  {what}：")
                        __import__(mod).main(args)
                    except Exception as e:                               # noqa: BLE001
                        print(f"  [注意] {what}抓取失敗（{e}），沿用上次的資料。")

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
                    tdcc_fetch.main(["--weekly", "--all"])     # 全市場（見 weekly.py）
                except SystemExit as e:
                    print(f"  [注意] 本週集保試抓沒有完成（{e}），週六早上會再抓。")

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

        # 大盤觀測：指數季線、融資維持率、費半、MMTH／NDTH。不佔步驟數，失敗沿用舊資料。
        if do_self:
            try:
                import market_extra
                market_extra.daily()
            except Exception as e:
                print(f"  [注意] 市場儀表資料失敗（{e}），沿用既有資料。")
            # 大盤觀測美股那排（道瓊、標普、那斯達克、費半的指數／ETF／期貨＋走勢）：每次建置抓一份，抓不到沿用上一份
            try:
                import us_quotes
                us_quotes.update()
            except Exception as e:                                   # noqa: BLE001
                print(f"  [注意] 美股行情失敗（{e}），沿用上一份。")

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
