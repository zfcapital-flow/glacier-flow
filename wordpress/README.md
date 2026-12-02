# 官網會員個人自選清單

資訊系統仍由 GitHub Actions 建置並部署到 Cloudflare。嵌入官網時，自選清單改由官網登入工作階段識別會員，不依賴 Cloudflare Access 名單。

`member-watchlists.php` 與 `bridge.js` 由 `package_snippet.py 輸出路徑.json` 合成 Code Snippets 匯入檔，匯入後啟用。原有官網頁面及 iframe 不需更換。外層使用 WordPress REST nonce 和同源 cookie 存取 `/wp-json/zf-flow/v1/watchlists`；伺服器只取目前登入者，忽略用戶端傳入的會員編號。

每位會員資料存於官網資料庫 options（不自動載入），不寫入 GitHub、公開靜態檔或 Pages 建置資料。API 回應禁止快取。前端橋接只允許官網指定的 iframe 來源與視窗；帳號代碼是經官網 salt 雜湊的識別值，不包含電子信箱。

2026-12-02 起，資訊系統的個人設定全部跟著帳號：自選清單（`glacier_fav*`）、畫線（`glacier_lines`）、指標篩選的我的條件（`glacier_zp2_mine`），以及 K 線樣式、分頁開合等顯示設定（其他 `glacier_*`）。不跟帳號的只有 `glacier_picks`、`glacier_rt_*`、`glacier_custom_groups`、`glacier_sync_*`、`glacier_kd_*`。

- 私人資料（自選清單、畫線、我的條件）：官網載入成功後才顯示、才開放修改；這台裝置原有的要自行按「匯入這台裝置的資料」。共用裝置使用者須自行確認那份舊資料是否屬於自己。
- 顯示設定：開頁先用這台上次登入那位的快取，確認是別人就丟掉；這台原有、帳號還沒有的顯示設定會自動帶上去。別台改的顯示設定，下次打開才套用。
- 上限：每項設定 300,000 字元、總共 1,500,000 字元、最多 300 項；超過時畫面顯示原因並停止重試。

**更新順序：先換官網的程式碼片段，再上架資訊系統。** 舊片段只收 `glacier_fav*`，資訊系統先上架的話，存檔會被拒絕。

儲存採版本比較與原子寫入；網路失敗使用同一請求重試。兩台同時改動會顯示選項，讓使用者選用帳號最新版或明確保留這台的版本，不自動覆蓋。未確認的變更暫存於本機各帳號獨立的快取；選用帳號最新版時，原草稿另留本機備份。

驗證：`php wordpress/test-watchlists.php`；`node --test wordpress/test-client.cjs`。修改畫面另依根目錄 AGENTS.md 實際載入成品確認。

停用此程式碼片段可停止官網同步；官網資料仍保留。回退前端提交則恢復原裝置模式（保留原裝置清單不受影響）。
