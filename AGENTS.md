# 給 AI 編輯工具（Codex 等）的規則

先讀 README.md 了解架構。修改時遵守：

1. **回覆、註解、畫面文字一律繁體中文。** 用語全站統一：「今日漲跌」「20日均量」「力道變化」等，改之前先搜尋現有用法。
2. **JS 註解不可插在一行程式的中間**（例如 `var a = 1,   // 說明` 後面還接著別的宣告）。曾經因此整頁壞掉。
3. 改完 `src/template.html`、`panel.js`、`chart.js` 一定要實際載入頁面檢查：用 Playwright 開 `output/` 的成品，收集 `pageerror`，逐一點每個分頁、開一個個股頁，錯誤要是 0。
4. 只改畫面時用 `python -X utf8 src/fast_render.py` 快速重畫；資料或建置邏輯改了才跑 `src/selfbuilt.py`。
5. 不要把金鑰、Email、帳號 ID 寫進程式；用 `YOUR_…` 佔位，或放在 GitHub Secrets／Variables（由 `.github/scripts/write_config.py` 寫出）。
6. 頁面上不要加警語或操作提示小字，說明放在可展開的說明欄或滑鼠提示。
7. 新功能預設不推 LINE；`web/deploy.json`、`data/_line/config.json` 存在時 `daily.py` 才會上架、推播（雲端由 Secrets 決定）。
8. 這是對外版：`src/template.html`、`src/panel.js` 用 `HANDOVER` 開關只留 README 列的功能。要開放其他功能前，先確認對應資料可以給（主力分點、券商報告、法人預估等不提供）。
9. **只用 GitHub Actions ＋ Cloudflare。** 不要加回盤中即時、本機報價伺服器、Mac／Windows 排程，也不要做依登入者分流的 `/internal/` 內部版。
   新的資料來源要能在 GitHub 的機房（國外 IP）抓得到，抓下來的歷史要放在 `data/` 並進倉庫（檢查 `.gitignore`）。
10. 重大新聞、政策專區只由 `news.yml`（`info_refresh.py`）抓；`daily.py` 不要再抓，兩邊同時改同一份檔，存回倉庫時會衝突。
11. **對外版沒有多人共用的功能**：共用畫線、藏鋒精選、自訂族群、個股筆記、通知紀錄都不提供（2026-11-09 使用者）。畫線只有每個人自己的（`mylines.js`）。不要加回 `lines.js` 或任何「大家看同一份」的 API。
12. **畫面上不出現任何選股站的內容**（2026-11-10 使用者）：不寫「選股站」「藏鋒選股站」，也不寫強勢、新高、三線開花、量大強漲、新馬舊馬、入選等選股站用語。選股專區的技術面只寫「潛在強勢、股價漲幅、均線組合、成交量能：符合」。改完用 Playwright 掃一次所有分頁、個股頁、說明欄和滑鼠提示，確認沒有這些字。
13. **對外版沒有連報價程式，所以盤中（09:00–13:45）也可以開瀏覽器、跑 Playwright 實測、上架**（2026-12-26 使用者）。使用者說「上架」才推的規則不變。
