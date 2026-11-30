# -*- coding: utf-8 -*-
"""資訊更新（對外版）：重大新聞＋政策專區，接著把英文標題翻成中文。
由 GitHub Actions（.github/workflows/news.yml）每 2 小時跑一次（2026-11-30 從每小時改來），只抓資料、存回倉庫，不建置、不上架；
網站上的新聞在下一次每日建置（08:00／17:50／21:40）時一起更新。
為什麼要每小時抓：Seeking Alpha 的 RSS 只留最新幾則，約 1 小時就換一輪，沒抓到就拿不回來。

標題翻譯要有 Gemini 金鑰（專案外 ../_credentials/gemini_translate.json；雲端由 Secret GEMINI_API_KEY 寫出），沒有就略過。
"""
from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))


def say(m: str) -> None:
    print(f"[{datetime.now():%m-%d %H:%M}] {m}", flush=True)


def run(script: str) -> None:
    """原本這兩支是在 src/ 底下執行的（相對路徑），照舊用子行程、工作目錄 src/。"""
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", "-u", str(SRC / script)], cwd=str(SRC), timeout=1500)
        if r.returncode:
            say(f"{script} 結束代碼 {r.returncode}")
    except Exception as e:                                     # noqa: BLE001
        say(f"{script} 失敗：{e}")


def main(argv=None) -> int:
    now = datetime.now()
    run("news_kw.py")                                          # 交接版：只留重大新聞＋政策專區（美股訊號、報告清單不提供）
    # 英文標題翻譯（2026-11-07）：新聞、政策、機構報告抓完之後，把還沒翻的英文標題翻成中文；失敗就下一輪再補
    try:
        import title_translate
        title_translate.main([])
    except Exception as e:                                     # noqa: BLE001
        say(f"標題翻譯失敗：{e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
