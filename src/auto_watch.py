# -*- coding: utf-8 -*-
"""盯著資料什麼時候出來，出來就自動跑每日更新並推播。

排程（Windows 工作排程器）每 5 分鐘叫一次，平日 14:50~18:50。每次只做三個輕量查詢，
該跑才跑：

    訊號  選股站有今天的紀錄（≥200 筆）＋證交所收盤價出齊  → 跑每日更新 → 推「訊號」
    資金  證交所上市法人（T86）出齊（≥800 檔）            → 跑每日更新 → 推「資金」

各只跑一次（記在 data/_line/watch.json），之後那天的後續呼叫幾秒就結束。
休市日沒有收盤價，什麼都不會發生。

為什麼是「查到才跑」而不是固定時間跑：選股站約 15:00~15:40、T86 約 16:30~17:45，
每天不一樣；固定在 17:50 跑，訊號就晚了兩小時才知道。

需要電腦開機、沒休眠。電腦關著的時候不會推播，開機後下一次排程會補上
（只要還在 14:50~18:50 的區間內）；超過區間就要手動跑一次每日更新。

  python src/auto_watch.py          # 檢查並視需要執行
  python src/auto_watch.py --dry    # 只印出現在的判斷，不跑
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = ROOT / "data" / "_line"
STATE = BASE / "watch.json"
LOCK = BASE / "watch.lock"
sys.path.insert(0, str(HERE))
import twse                                                    # noqa: E402

THRESH_SCREENER = 200      # 選股站當天紀錄筆數（近一個月每天約 300~1,100）
THRESH_STOCKS = 800        # 上市 4 碼個股檔數（完整約 1,090）


def n4(d: dict) -> int:
    return sum(1 for k in d if isinstance(k, str) and k.isdigit() and len(k) == 4)


def prices_ready(d: str) -> int:
    ymd = d.replace("-", "")
    return n4(twse.parse_mi(twse.get(twse.MI.format(d=ymd))))


def t86_ready(d: str) -> int:
    ymd = d.replace("-", "")
    return n4(twse.parse_t86(twse.get(twse.T86.format(d=ymd))))


def screener_rows(d: str) -> int:
    """選股站（github.io）的連線會**隨機被重設**（實測約一半的請求 WinError 10054，
    跟 User-Agent、TLS 設定無關），所以單次失敗不代表還沒出，要重試幾次。"""
    u = "https://glaciercapitaltw-tech.github.io/glacier/data/months/" + d[:7] + ".json"
    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 Chrome/130.0"})
    last = None
    for i in range(8):
        try:
            rows = json.load(urllib.request.urlopen(req, timeout=40))
            return sum(1 for x in rows if x.get("d") == d)
        except Exception as e:                                 # noqa: BLE001
            last = e
            time.sleep(1.5)
    raise last


def safe(fn, d):
    try:
        return fn(d)
    except Exception:                                          # noqa: BLE001
        return -1                                              # 查詢失敗＝當作還沒好


def python_exe() -> str:
    """排程用 pythonw 啟動時 sys.executable 是 pythonw.exe；子行程要有 stdout，改用 python.exe。"""
    exe = Path(sys.executable)
    if exe.name.lower().startswith("pythonw"):
        cand = exe.with_name("python.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


def run_daily(d: str) -> int:
    BASE.mkdir(parents=True, exist_ok=True)
    log = BASE / f"watch_{d}.log"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with log.open("a", encoding="utf-8") as f:
        f.write(f"\n===== {datetime.now():%H:%M:%S} 執行每日更新 =====\n")
        f.flush()
        p = subprocess.run([python_exe(), "-X", "utf8", "-u", str(HERE / "daily.py"), "--skip-tdcc"],
                           cwd=str(ROOT), stdout=f, stderr=subprocess.STDOUT,
                           creationflags=flags, timeout=1500)
    return p.returncode


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    dry = "--dry" in argv
    today = date.today()
    d = today.isoformat()
    if today.weekday() >= 5:
        return 0
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    cur = st.setdefault(d, {})
    if cur.get("sig") and cur.get("flow") and "--force" not in argv:
        return 0

    # 上一輪還在跑（每日更新約 100 秒）就別疊上去
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime < 900 and not dry:
        return 0

    px = safe(prices_ready, d)
    sc = safe(screener_rows, d) if not cur.get("sig") else THRESH_SCREENER
    t86 = safe(t86_ready, d) if not cur.get("flow") else THRESH_STOCKS
    ok_px = px >= THRESH_STOCKS
    want_sig = (not cur.get("sig")) and ok_px and sc >= THRESH_SCREENER
    want_flow = (not cur.get("flow")) and ok_px and t86 >= THRESH_STOCKS
    if "--force" in argv:                                     # 測試用：忽略「已跑過」
        want_sig = want_flow = True

    msg = (f"{datetime.now():%H:%M}  收盤價 {px}　選股站 {sc}　T86 {t86}　"
           f"→ 訊號{'要跑' if want_sig else '—'}　資金{'要跑' if want_flow else '—'}")
    print(msg)
    if dry or not (want_sig or want_flow):
        return 0

    BASE.mkdir(parents=True, exist_ok=True)
    LOCK.write_text(datetime.now().isoformat(), encoding="utf-8")
    try:
        rc = run_daily(d)
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass
    if rc == 0:
        now = datetime.now().strftime("%H:%M")
        if want_sig:
            cur["sig"] = now
        if want_flow:
            cur["flow"] = now
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  每日更新完成（{now}）")
    else:
        print(f"  每日更新失敗（代碼 {rc}），下一輪再試。log：data/_line/watch_{d}.log")
    return rc


if __name__ == "__main__":
    sys.exit(main())
