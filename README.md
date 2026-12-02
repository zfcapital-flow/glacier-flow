# 藏鋒資訊整合系統（選股 × 資金流向）對外版

2026-11-09 版（取代同日早上的「交接版_1109」，以及 11/03、11/05 那兩版）。
這一版**只有盤前、盤後的資料，沒有盤中功能**，而且**只用 GitHub Actions ＋ Cloudflare**，不需要一直開著的電腦。
個人帳號、雲端資源的 ID 都換成了 `YOUR_…` 範本，要接自己的帳號才能上線。

## 這一版有什麼

| 主題 | 細項 |
|---|---|
| **最新資訊** | 重大新聞（Seeking Alpha、工商時報國際、科技新報三個 RSS，用關鍵字詞庫篩，見 `src/news_kw.py`）；政策專區（白宮、BIS 的標題與連結，見 `src/policy.py`） |
| **自選清單** | 自己的股票清單（登入後跟著帳號存在雲端，換電腦、手機都是同一份；不共用） |
| **大盤觀測** | 美股行情（道瓊、標普 500、那斯達克、費半的指數／ETF／期貨，每次建置抓一份，見 `src/us_quotes.py`）；加權、櫃買、道瓊、標普 500、那斯達克、費半；融資維持率（全市場、上市、上櫃）；站上均線比例（MMTH、S5TH、NDTH、費半 MMTH） |
| **盤後觀測** | 子產業、個股別：漲跌幅、法人買賣超、力道變化（近 5 日 vs 近 20 日）、法人連續買賣超天數；個股別另有大戶持股（集保週）、融資維持率 |
| **產業觀測** | 子產業的企業數與當日、5日、10日、20日漲跌（成分股平均；上方勾選要比的區間），大盤（加權指數）鎖在表格最上面；優於大盤的格子加底色、領先期數（勾選區間裡贏大盤幾期，可篩選）；上方依大產業分類篩選；子產業加星號置頂；展開看成分股（上市／上櫃、優於子產業和大盤才加底色、星號加入自選清單、點公司開量價型態）；點子產業名稱看同業損益基期比較（基本面、籌碼面數據可自己勾）；勾選看比較圖、匯出 Excel。所有人都看得到（2026-12-01 起；要再限定帳號，設 GitHub 變數 `ROT_SHOW`，見 `cf_pages/functions/internal/api/me.js`） |
| **選股專區** | 條件選股（基本面、籌碼面、技術面、其他指標，設門檻後列出符合的股票、可加入自選）；我的條件（最多 5 組，看近 20 個交易日符合數量、新增／退出／連續符合）。條件只存在各自的瀏覽器，不共用 |
| **個股頁** | **基本資訊**（左邊選單分三組）：<br>　獲利能力＝營收（年／季／月／歷年）、利潤率（含淨利率）、費用率、EPS、資本報酬（ROE／ROA）<br>　現金流量＝現金流量表（營業、投資、融資、淨現金流）、盈餘品質（營業現金流÷淨利）、資本支出%（資本支出÷營業現金流）<br>　財務體質＝資產負債結構、負債比、合約負債<br>**企業價值**：財報法說、企業重訊<br>**資金心理**：量價型態（K 線、均線、畫線、測量、比較，不含選股條件色帶）、法人買賣、大戶持股、融資融券、個股新聞 |

**沒有提供的**：台股訊號、美股訊號、法人資金流向、主動 ETF、隔日沖、盤中觀測與所有盤中即時功能；
最新資訊的藏鋒 AI 報告、券商報告、機構報告；大盤觀測的大盤健康度（選股站新馬舊馬）與即時報價；
個股頁的選股時機、獲利預期、主力分點、個股筆記、自選星號、K 線的選股條件色帶。

這些在 `src/template.html`、`src/panel.js` 用 `HANDOVER` 開關關掉（搜尋 `HANDOVER` 就看得到關了哪些）。

官網嵌入版的自選清單自 2026-12-02 起綁定官網會員帳號，透過官網私有 API 儲存，不需要 Cloudflare Access 名單。舊裝置清單保留，可按「匯入這台裝置的清單」轉入目前帳號。安裝、版本保護與回退方式見 [官網會員同步](wordpress/README.md)。

## 怎麼運作

```
GitHub Actions（排程、抓資料、建置）──wrangler──▶ Cloudflare Pages（網站、登入、畫線 API＋D1）
        │
        └─ 資料存回 GitHub 倉庫（data/ 會一直累積，下次從倉庫接著抓）
```

| 排程 | 時間（台灣） | 做什麼 |
|---|---|---|
| `.github/workflows/daily.yml` 每日更新 | 平日 08:00、15:30、17:30、21:10（Cloudflare 準時觸發，GitHub 排程當備援） | 抓證交所／櫃買資料 → 建置 → 上架 → 資料存回倉庫 |
| `.github/workflows/cron_worker.yml` 部署準時觸發 | 改 `cf_cron/` 時 | 部署 Cloudflare 定時程式，在上面四個時間準時呼叫每日更新 |
| `.github/workflows/weekly.yml` 每週集保 | 週六 09:00 | 集保官方開放資料 → 建置 → 上架 |
| `.github/workflows/news.yml` 重大新聞 | 台灣週一 00:10～週六 04:10 每 2 小時（偶數點 10 分） | 只抓重大新聞、政策專區，存回倉庫（不建置、不上架；網站在下一次每日更新時跟著更新） |
| `.github/workflows/rebuild.yml` 重建上架 | 推了 `src/`、`cf_pages/` 的修改就自動跑（也可手動） | 不抓資料，只重建、上架，約 3 分鐘（每日更新約 9 分鐘，其中 6 分鐘在抓資料） |

- 一天四次的理由（2026-11-30 對外版改成抓資料的主力、盡量提早）：收盤價、大盤／櫃買／期貨、三大法人總表約 15:00；個股法人上市約 16:15～17:45、上櫃稍晚；融資約 20:40～21:00；08:00 那次是盤前看美股收盤。GitHub 自己的排程每天晚 50～60 分鐘，所以由 Cloudflare 定時程式（`cf_cron/`）準時觸發，GitHub 排程同一時段看到準時那次成功過就跳過。對內版每天 19:00 從這個倉庫拉價量法人、融資、K 線（對內版 `src/shared_pull.py`）。
- 每次都是完整流程，已抓過的跳過、沒公布的下次補，所以少跑一次不會缺資料。
- 每日、每週與新聞工作在實際開始時取得預設分支最新版，避免排隊期間資料已更新卻仍從舊版抓取。資料由 `.github/scripts/save_data.py` 存回：只提交本輪指定的 `data/` 差異；每次推送競爭或網路失敗都重新抓遠端並合併，最多 4 次。合併不改工作目錄與原索引、不強制推送；真正重疊的資料衝突會停止並記錄快照，不覆蓋遠端資料。回歸測試：`python -m unittest discover -s .github/scripts -p test_save_data.py`。
- 重大新聞每 2 小時抓一次（2026-11-30 為了壓在 Actions 每月免費時數內，從每小時改來）：Seeking Alpha 的 RSS 只留最新 7 則，約 1 小時就換一輪，所以這個來源會漏掉一部分。
- 用量大約：每日更新一個月約 66 次、新聞約 720 次（每次約 1 分鐘）；Cloudflare 上架一個月約 70 次（免費方案上限 500）。

為什麼不全放 Cloudflare：建置要跑好幾分鐘的 Python（pandas 等），還要累積 `data/` 的歷史資料；
Cloudflare 的程式一次只能跑幾十秒、也沒有地方放這些檔案，所以抓資料與建置交給 GitHub Actions。

## 資料夾

```
src/            程式。畫面是 template.html＋chart.js＋panel.js，建置時把資料塞進去
  daily.py      每日更新：抓資料 → 建置 → 上架（沒設定上架就略過）
  weekly.py     每週集保
  info_refresh.py 重大新聞＋政策專區（news.yml 每 2 小時跑）
  selfbuilt.py  建置主程式：讀 data/ → 產出 output/資金流向選股對照_自建.html（單檔）＋ web/（上線用拆檔版）
  fast_render.py 只改畫面時的快速重畫（用上次建置留下的 data/_cache/last_bundle.json）
cf_pages/       Cloudflare Pages：wrangler 設定、畫線 API 的登入驗證（_middleware.js）、K 線畫線 API 與個人設定同步 API（D1）、法說簡報預覽
.github/        三個排程（見上）＋ write_config.py（把 Secrets 寫成設定檔）
data/           公開資料（見下）
```

## 第一次設定

倉庫：`zfcapital-flow/glacier-flow`（私人）。網站放在 **ZFC 的 Cloudflare 帳號**。

1. Cloudflare（ZFC 帳號）：Pages 專案**不用手動建**，第一次上架時會自己建（名稱照 `PAGES_PROJECT`）。
   要畫線存雲端才需要建一個 D1 資料庫（Workers & Pages → D1 → Create），表格第一次用到時自己建。
2. GitHub 倉庫 → Settings → Secrets and variables → Actions：

| 種類 | 名稱 | 內容 | 沒設會怎樣 |
|---|---|---|---|
| Secret | `CLOUDFLARE_API_TOKEN` | Cloudflare API Token（權限：Account → Cloudflare Pages: Edit、D1: Edit） | 只抓資料、建置，不上架 |
| Secret | `CLOUDFLARE_ACCOUNT_ID` | Cloudflare 帳號 ID（後台右側 Account ID） | 上架失敗 |
| Variable | `PAGES_PROJECT` | Pages 專案名稱，網址會是 `<名稱>.pages.dev` | 不上架 |
| Variable | `D1_DATABASE_ID` | 畫線用的 D1 資料庫 ID | 畫線只存在各自的瀏覽器 |
| Variable | `ACCESS_TEAM`、`ACCESS_AUD` | Cloudflare Access 團隊名稱（`<這個>.cloudflareaccess.com`）、應用程式的 AUD | 畫線 API 一律 404 |
| Secret | `GEMINI_API_KEY` | Google Gemini 金鑰（英文新聞標題翻中文）。**跟內部版共用公司帳號那一把**，向系統負責人拿；一天約 24 次請求，免費額度內 | 英文標題不翻譯（其他照常） |
| Secret | `LINE_URL`、`LINE_SECRET` | LINE 推播（對外版預設不用） | 不推播 |

3. **登入保護一定要在第一次上架前設好**：Cloudflare Zero Trust → Access → Applications → Add an application（Self-hosted），
   網域填 `<PAGES_PROJECT>.pages.dev` 和 `*.<PAGES_PROJECT>.pages.dev`，Policy 放可以看的人（外部人士可用 Email 名單＋一次性驗證碼）。
   建好後把團隊名稱、AUD 填進上表的 `ACCESS_TEAM`、`ACCESS_AUD`。
4. Actions 頁面啟用「每日更新」「每週集保」，手動跑一次「每日更新」（Run workflow）確認能上架。

本機要試跑：

```bash
pip install -r requirements.txt
python -X utf8 src/selfbuilt.py
```

建好後打開 `output/資金流向選股對照_自建.html`。建置會連到藏鋒選股站（公開的 GitHub Pages，`src/build.py` 的 `GLACIER`）抓最新名單當日期基準；
要換別的站，設環境變數 `GLACIER_SITE`。連不到時會改用 `data/_glacier/` 裡附的快取。

## 要換成自己帳號的地方（搜尋 `YOUR_`）

| 位置 | 要填的 |
|---|---|
| `cf_pages/wrangler.jsonc` | Pages 專案名稱、D1 資料庫 ID |
| `cf_pages/functions/_middleware.js` | Cloudflare Access 團隊網域、應用程式 AUD |
| `src/line_msg.py` | 網站網址（只有開 LINE 推播才用到） |
| `data/sheet_source.json` | 「我的族群」發布成 CSV 的網址 |

登入：網頁要不要登入才看得到，在 Cloudflare Access 後台設定（整個網域套一個 Access 應用）。
K 線畫線：每個人只看得到自己的線（登入後存在 D1，跟著帳號走；沒登入就只存在自己的瀏覽器）。個人設定（自選清單、觀測項目、產業觀測勾選、K 線設定、展開收合等，指標篩選的條件除外）也一樣跟著帳號同步（`/internal/api/myprefs`）。**沒有共用畫線、藏鋒精選、自訂族群、個股筆記這些多人共用的功能**。

## data/ 裡的資料

只放公開資料，而且**都要進倉庫**（雲端每次從倉庫開始，沒存的就沒有歷史）：

| 資料夾 | 內容 |
|---|---|
| `_twse` `_margin` `_margin_flow` `_fut` | 三大法人、收盤、融資融券、期貨（2026-06 起） |
| `_ohlc` | 開高低收（K 線、MMTH）＋`market.json`（上市／上櫃別），2024-10 起 |
| `_rev` `_eps` | 月營收、季財報，2021 年起 |
| `_bs` `_cf` | 資產負債表、現金流量表彙總表（`fin_more.py`，每日更新），2021 年起 |
| `_xb` | 資本支出、合約負債（`xbrl_more.py`，觀測站財報 XBRL，一季下載約 15 分鐘，每週集保時更新） |
| `_tdcc` | 集保（大戶持股） |
| `_news` | 企業重訊（公開資訊觀測站）；全文 `_newsfull` 每次建置重新產生，不進倉庫 |
| `_mediakw` | 重大新聞標題與連結、關鍵字詞庫、公司名誤認名單 |
| `_policy` | 政策專區標題與連結（不含內文） |
| `_mkt` | 大盤觀測（指數、融資維持率、美股），已算好的結果 |
| `_conf` | 法說會清單 |
| `_glacier` | 藏鋒選股站快取（建置用的日期基準） |
| `_idxw` `_mdj` `_tpex` `_dash` | 權值股比重、產業分類、產業鏈、建置用的分類設定 |
| `custom_class.json` 等 | 產業分類（人工維護） |

**沒有放的**：主力分點（`_branch`，資料來源是第三方網站，不轉給別人）、
券商報告、機構報告、法人預估、新聞全文、LINE 推播紀錄、共用畫線、盤中紀錄、建置快取。

集保：雲端機房連不到 norway（國外 IP 被擋），新上市的股票改由每週官方開放資料帶進來，從那一週開始累積。

## 注意

- 這套系統沒有投顧執照，內容是內部參考，不構成投資建議。
- 不要把這份程式或資料轉給公司以外的人。
