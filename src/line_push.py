# -*- coding: utf-8 -*-
"""把當天的訊息送到 LINE。

流程：selfbuilt.py 建置時把訊息寫到 data/_line/outbox/<日期>.json（line_msg.py 組字），
這支負責「送出去、記錄送過、不重送」。

── 送到哪裡 ───────────────────────────────────────
本機不存 LINE 的 token。訊息 POST 到一支自己的 Google Apps Script 網頁應用程式
（gas/LINE推播_資金流向.gs），由它拿存在「指令碼屬性」裡的 token 呼叫 LINE push。
這樣 token 只在 Google 那邊，專案資料夾、備份、同事複製都不會帶到它。

設定檔 data/_line/config.json（沒有這個檔＝不推播，每日流程照跑、不報錯）：
    {
      "url":    "https://script.google.com/macros/s/…/exec",
      "secret": "跟 GAS 指令碼屬性 PUSH_SECRET 一樣的字串",
      "single_message": false
    }
single_message：
    false（預設）  **兩則**：訊號（選股站出來就送）、資金（法人買賣超發布後才送）。
    true           合併成一則，等法人買賣超發布、資料完整才送。

── 規則 ───────────────────────────────────────────
  • 同一天「訊號」「資金」各只送一次，記在 data/_line/sent.json。
  • 送失敗不記錄，下次執行會再試。
  • 週末與休市日沒有新的交易日資料，outbox 日期不變，也就不會重送。

  python src/line_push.py            # 依規則送（該送才送）
  python src/line_push.py --dry      # 只印出會送什麼，不送
  python src/line_push.py --force    # 忽略「已送過」再送一次
  python src/line_push.py --test     # 送一則測試訊息（確認設定正確）
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "data" / "_line"
CONFIG = BASE / "config.json"
SENT = BASE / "sent.json"
OUTBOX = BASE / "outbox"


def say(m: str) -> None:
    try:
        print(m)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(m.encode(enc, "replace").decode(enc))


def load_config():
    if not CONFIG.exists():
        return None
    try:
        c = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception as e:                                     # noqa: BLE001
        say(f"  [注意] LINE 設定檔讀不了（{e}），略過推播。")
        return None
    if not c.get("url") or not c.get("secret"):
        say("  [注意] LINE 設定檔缺 url 或 secret，略過推播。")
        return None
    return c


def post(cfg: dict, text: str) -> dict:
    body = json.dumps({"secret": cfg["secret"], "text": text}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(cfg["url"], data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    # GAS 網頁應用程式：POST 後回 302，內容在轉址後的網址（urllib 預設會跟）。
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except Exception:                                          # noqa: BLE001
        return {"ok": False, "error": "回應不是 JSON：" + raw[:120]}


def latest_outbox():
    if not OUTBOX.exists():
        return None
    fs = sorted(OUTBOX.glob("2*.json"))
    return json.loads(fs[-1].read_text(encoding="utf-8")) if fs else None


def pending(msg: dict, sent_d: dict, cfg: dict, force: bool) -> list:
    """這一天還該送哪些訊息：[(種類, 文字)]。

    訊號（signal）：選股站出來就能送，不用等法人。
    資金（flow）　：要法人買賣超發布（complete）才送，不然內容是空的。
    single_message=true 時合併成一則，等完整才送。"""
    if "signal_text" not in msg:                      # 舊格式的 outbox
        kinds = [("all", msg["text"])] if msg.get("complete") else []
    elif cfg and cfg.get("single_message"):
        kinds = [("all", msg["text"])] if msg["complete"] else []
    else:
        kinds = [("signal", msg["signal_text"])]
        if msg["complete"]:
            kinds.append(("flow", msg["flow_text"]))
    done = set(sent_d)
    if "complete" in done or "all" in done:           # 舊紀錄／合併版＝兩種都送過
        done |= {"signal", "flow", "all"}
    return [(k, t) for k, t in kinds if force or k not in done]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    dry, force, test = "--dry" in argv, "--force" in argv, "--test" in argv
    cfg = load_config()

    if test:
        if not cfg:
            say("  沒有可用的 LINE 設定（data/_line/config.json）。")
            return 1
        r = post(cfg, "【測試】資金流向 × 藏鋒選股 推播設定成功。" + datetime.now().strftime(" %H:%M"))
        say(f"  測試送出：{r}")
        return 0 if r.get("ok") else 1

    msg = latest_outbox()
    if not msg:
        say("  沒有待送的訊息（outbox 是空的）。")
        return 0
    d = msg["date"]
    sent = json.loads(SENT.read_text(encoding="utf-8")) if SENT.exists() else {}
    todo = pending(msg, sent.get(d, {}), cfg, force)

    if dry:
        say(f"  [預覽] {d}　{'法人已發布' if msg['complete'] else '法人尚未發布'}　"
            f"已送過：{', '.join(sent.get(d, {})) or '無'}　現在會送：{', '.join(k for k, _ in todo) or '無'}" + chr(10))
        for k, t in (todo or [("（無）", "")]):
            say(f"──── {k} ────")
            say(t)
        return 0
    if not cfg:
        say("  LINE 推播未設定（沒有 data/_line/config.json），略過。")
        return 0
    if not todo:
        why = "法人買賣超尚未發布，資金那則等發布後再送" if not msg["complete"] else "今天都已經送過了"
        say(f"  {d}：沒有要送的（{why}）。")
        return 0

    rc = 0
    for kind, text in todo:
        r = post(cfg, text)
        if not r.get("ok"):
            say(f"  [失敗] LINE 推播（{kind}）：{r.get('error', r)}。下次執行會再試。")
            rc = 1
            break
        sent.setdefault(d, {})[kind] = datetime.now().strftime("%Y-%m-%d %H:%M")
        BASE.mkdir(parents=True, exist_ok=True)
        SENT.write_text(json.dumps(sent, ensure_ascii=False, indent=1), encoding="utf-8")
        say(f"  已推播 {d}（{kind}）。")
        time.sleep(1.5)                               # 兩則之間隔一下，順序才不會亂
    return rc


if __name__ == "__main__":
    sys.exit(main())
