/**
 * ═══════════════════════════════════════════════════════════════
 *  產業輪動觀測表 — 自動填入「本波起點」日期
 * ═══════════════════════════════════════════════════════════════
 *  資料來源：藏鋒選股站的公開月檔（GitHub Pages，免金鑰）
 *    https://glaciercapitaltw-tech.github.io/glacier/data/months/YYYY-MM.json
 *  每筆格式：{ d: 日期, id: 股號, t: 'vcp'|'sx'|'vol', s: 強勢, h: 新高, r: 20日漲幅 }
 *
 *  ── 2026-10-08 改版：視窗內最早 → 本波起點 ──────────────────
 *  舊規則是「最近 WINDOW 個交易日內該類型最早一次進榜」。那條規則的本意是
 *  「有進榜的，後面即使有進榜也不要更新」，但它對**在榜超過 WINDOW 天**的股票
 *  產生了相反的效果：填進去的其實是「視窗邊界」，而視窗每天往前滑一天，
 *  於是那個日期**每天跟著跳一天**。
 *
 *  2026-10-08 實測（WINDOW=40，視窗起點 2026-08-12）：
 *    健策、奇鋐、創意、富致、萬潤、華新 六檔不同族群的股票全部填 2026-08-12，
 *    因為那天剛好是視窗第一天。但奇鋐在那之前已經連續在榜 93 天、
 *    創意 103 天、健策 90 天——它們根本不是 8/12 進來的。
 *    往回模擬六個交易日，健策填的日期是
 *      08-05 → 08-06 → 08-07 → 08-10 → 08-11 → 08-12
 *    每天跳一天。真正在視窗內進榜的 AMAX-KY 則穩穩停在 08-27。
 *
 *  新規則：把進榜紀錄切成「波」，填**最近一波的起點**。
 *    間隔 WAVE_GAP 個交易日以上沒進榜 → 算新的一波。
 *    WAVE_GAP = 20，**抄自選股站自己的 NEW_STOCK_LOOKBACK**，不要另外訂一個：
 *    判斷「是不是同一波」跟選股站判斷「算不算新進榜」是同一件事。
 *    最近一波的最後一天落在 WINDOW 內才填，否則留空（＝已經不在榜上）。
 *
 *  這樣日期才真的穩定：只要還在同一波，不論過多久都是同一個日期。
 *
 *  **同類型各自計算**：VCP 只看 VCP、三線只看三線、量大強漲只看量大強漲，不混成聯集。
 *
 *  ── Sheet 結構 ─────────────────────────────────────────────
 *  一個分頁裡可以疊很多個族群區塊：
 *    族群標題列（合併儲存格）
 *    表頭列：量大強漲 | 強勢新高 | 三線開花 | 股票代號 | 企業名稱 | 產業類別
 *    股票列 × N
 *  **只有 D 欄是股票代號的列才會被寫入 A~C**，標題列、表頭列、空白列一律不碰。
 *  D/E/F（股號、名稱、產業類別）由使用者維護，本程式永遠不寫
 *  （唯一例外是手動執行的 addStocksToBlock_，見檔尾）。
 *
 *  **成分由 Sheet 決定，不寫在程式裡。** 「誰算這個族群」是投資判斷。
 *
 *  ── 底色 ───────────────────────────────────────────────────
 *  量大強漲＝橘；強勢新高／三線開花中先出現的＝青、後出現的不上色（2026-10-11）；
 *  日期等於「最新交易日」的改用 TODAY 色。詳見 rotRowBg_。
 *  改版後黃色的意思更乾淨了：**本波今天才開始**（以前是「近 40 天內第一次」）。
 *  「當天」用月檔最新台股交易日，不用系統日——週末 Trigger 照跑時才不會提早褪色。
 *
 *  安裝：
 *    1. 貼上本檔（整份覆蓋）→ 儲存
 *    2. 先執行 listRotationSheets()  ← 新增，列出所有分頁與區塊，確認結構
 *    3. 再執行 previewRotation()（唯讀，只印不寫）
 *    4. 確認無誤 → updateRotationTables()
 *    5. 每日自動 → setupRotationTrigger()
 * ═══════════════════════════════════════════════════════════════
 */

const ROT_SHEET_ID = '1TV1xX-65fS7vAHwPhcHT_PiAkRGKAfHPzXjUpFDG_L4';
const GLACIER_BASE = 'https://glaciercapitaltw-tech.github.io/glacier';

// 還算「在榜上」的視窗：最近一波的最後一天要落在這裡面才填日期。
const WINDOW = 40;

// 隔多少個交易日沒進榜算新的一波。**抄自選股站的 NEW_STOCK_LOOKBACK，不要改。**
const WAVE_GAP = 20;

// 月檔抓取：**由新到舊，確定不需要更早就停**。
//
// 新規則要往回找到「這一波真正的起點」，而一波可能長達一年
// （2026-10-08 實測：景碩的 VCP 波從 2025-11-07 起算、連續 179 天）。
// 抓不夠就會重蹈覆轍——起點被截在抓得到的最早那天，數字一樣會漂。
//
// 但固定抓一年＝14 支月檔，是舊版（5 支）的三倍，**有撞上 GAS 6 分鐘上限的風險**。
// 所以改成逐月往回抓，每抓一支就檢查「還需不需要更早的」，全部確定了就停。
//
// 判準：**在榜中**的每一筆（股票×類型），它在已抓範圍內最早一次命中的位置
// 要距離範圍起點至少 WAVE_GAP 個交易日——那表示它前面確實有 20 天空窗，
// 這一波的起點就是它，再往回抓也不會變。已經不在榜上的不用管，那些填空白。
//
// 2026-10-08 實測（Sheet 上 76 檔、在榜 124 筆）：4 個月就零誤差，
// 3 個月只錯 1 筆（健策 真 07-23 / 得 08-03）。所以平常只會抓 4~5 支。
const HISTORY_MONTHS = 14;   // 上限
const MIN_MONTHS = 4;        // 至少抓這麼多；少於 3 個月湊不滿 WINDOW 的 40 個交易日

const ROT_COL = { VOL: 1, VCP: 2, SX: 3, ID: 4, NAME: 5 };  // A~E
const TW_CODE = /^[0-9]{4}$/;   // 台股普通股代號，用來把美股排除在交易日曆外
// 判斷「這一列是不是股票列」：D 欄是英數代號（6488、INTC、GLW）才算。
const STOCK_ID = /^[0-9A-Za-z][0-9A-Za-z.\-]{0,9}$/;

// 不在榜上時填空白。空格本身就代表「沒有」，而且讓日期更跳出來。
const NONE = '';

// 2026-10-11 使用者改色：
//   量大強漲固定橘色；強勢新高／三線開花「先出現的那個」上青色，後出現的不上色；
//   本波今天才開始的仍蓋黃色。兩欄同一天開始 → 兩格都青。只有一欄有日期 → 那一欄青。
//   原本 B/C 各自固定綠／藍，看不出哪個訊號先來；改成比先後才看得出輪動順序。
const ROT_BG = {
  TODAY: '#ffe599',   // 黃：本波今天才開始（優先於其他顏色）
  // 橘／青照使用者的參考分頁「藏鋒 投資流程 › 產業輪動觀測表」實際用色（2026-10-11 讀出）
  VOL:   '#ff9900',   // 橘：量大強漲
  FIRST: '#00ffff',   // 青：強勢新高／三線開花中先出現的
  EMPTY: '#f3f3f3',   // 沒有日期，或 B/C 中後出現的那個
};
const ROT_DATE = /^\d{4}-\d{2}-\d{2}$/;

// ── 抓資料 ────────────────────────────────────────────────────
function rotFetch_(url) {
  const res = UrlFetchApp.fetch(url, { muteHttpExceptions: true,
    headers: { 'User-Agent': 'glacier-rotation-table/2.0' } });
  if (res.getResponseCode() !== 200) {
    throw new Error('取不到 ' + url + '（HTTP ' + res.getResponseCode() + '）');
  }
  return JSON.parse(res.getContentText());
}

// 最近 HISTORY_MONTHS 個月的 'YYYY-MM'（由舊到新）。
// **刻意不讀 index.json**：那支含站上全部股票的中繼資料，好幾 MB，
// 而我們只需要月份清單——直接由日期推算即可。
function rotMonths_() {
  const out = [];
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - (HISTORY_MONTHS - 1));
  for (let i = 0; i < HISTORY_MONTHS; i++) {
    out.push(Utilities.formatDate(d, 'GMT+8', 'yyyy-MM'));
    d.setMonth(d.getMonth() + 1);
  }
  return out;
}

/**
 * 只保留 Sheet 上列到的股票。
 * 回傳 { dates: [由舊到新的台股交易日], hits: { 股號: { vcp:{idx:true}, sx:{}, vol:{} } } }
 */
function rotLoad_(wanted) {
  const all = rotMonths_().slice().reverse();        // 由新到舊
  const dateSet = {}, raw = {}, used = [];

  // 把目前累積的資料整理成 { dates, hits }
  function compile() {
    const dates = Object.keys(dateSet).sort();
    const idx = {};
    dates.forEach(function (d, i) { idx[d] = i; });
    const hits = {};
    Object.keys(raw).forEach(function (id) {
      const o = { vcp: [], sx: [], vol: [] };
      Object.keys(raw[id]).sort().forEach(function (d) {
        const i = idx[d], c = raw[id][d];
        if (i === undefined) return;   // 美股在台股休市日的紀錄：不在台股日曆上，略過
        if (c.vcp) o.vcp.push(i);
        if (c.sx)  o.sx.push(i);
        if (c.vol) o.vol.push(i);
      });
      hits[id] = o;
    });
    return { dates: dates, hits: hits };
  }

  // 還需不需要更早的月份？只看**在榜中**的那些。
  //
  // 要檢查的是**本波起點**前面有沒有 WAVE_GAP 天空窗，
  // **不是「整段歷史最早一次」**——後者多半屬於早就結束的舊波。
  // 用錯的話判準永遠不會成立：2026-10-08 實測，Sheet 上有 28 筆
  // 在 2025-11-03（資料第一天）就有紀錄，但它們的本波其實晚得多，
  // 於是每次都抓滿上限。改看本波起點後 5 個月就收斂。
  function resolved(d) {
    if (d.dates.length < WINDOW) return false;       // 連視窗都湊不滿
    const onBoardFrom = d.dates.length - WINDOW;
    let ok = true;
    Object.keys(d.hits).forEach(function (id) {
      ['vcp', 'sx', 'vol'].forEach(function (t) {
        const l = d.hits[id][t];
        if (!l.length) return;
        let first = l[0], last = l[0];
        for (let k = 1; k < l.length; k++) {
          if (l[k] - last >= WAVE_GAP) first = l[k];
          last = l[k];
        }
        if (last < onBoardFrom) return;              // 不在榜上，填空白，不必解析
        if (first < WAVE_GAP) ok = false;            // 本波起點太靠邊，可能被截
      });
    });
    return ok;
  }

  for (let k = 0; k < all.length; k++) {
    const m = all[k];
    const t0 = new Date().getTime();
    let rows;
    try {
      rows = rotFetch_(GLACIER_BASE + '/data/months/' + m + '.json');
    } catch (e) {
      Logger.log('  ' + m + ' 取不到，略過（' + e + '）');   // 未來月份尚未產生屬正常
      continue;
    }
    rows.forEach(function (r) {
      // 交易日曆：必須是「全部台股交易日」，視窗的 40 天才是真的 40 個交易日。
      //  - 不能只收我們這幾檔出現的日子，否則視窗會變成「40 個有出現的日子」。
      //  - 也不能把美股日期算進來。月檔同時含台股與美股，兩邊行事曆不同；
      //    2026-09-30 實測：不過濾會多出 15 天台股休市、美股有開的日子。
      if (TW_CODE.test(r.id)) dateSet[r.d] = true;
      const id = r.id;
      if (!wanted[id]) return;
      const b = raw[id] || (raw[id] = {});
      const cur = b[r.d] || (b[r.d] = { vcp: false, sx: false, vol: false });
      if (r.t === 'sx') cur.sx = true;
      else if (r.t === 'vol') cur.vol = true;
      else cur.vcp = true;          // vcp：強勢或新高，站上合併成同一類型
    });
    used.push(m);
    Logger.log('  ' + m + '：' + rows.length + ' 筆，' +
               ((new Date().getTime() - t0) / 1000).toFixed(1) + ' 秒');
    if (used.length >= MIN_MONTHS && resolved(compile())) break;
  }

  const d = compile();
  used.sort();
  Logger.log('  實際抓了 ' + used.length + ' 個月（上限 ' + HISTORY_MONTHS + '）：' +
             used[0] + ' ~ ' + used[used.length - 1] +
             (resolved(d) ? '' : '　⚠ 仍有波起點可能被截，考慮加大 HISTORY_MONTHS'));
  return { dates: d.dates, hits: d.hits, months: used };
}

/**
 * 最近一波的起點日期；這一波已經結束（最後一天掉出 WINDOW）則回 NONE。
 *
 * list 是**由小到大排好**的交易日索引。間隔 >= WAVE_GAP 就切成新的一波。
 * 只看最後一波——早就結束的舊波不該拿來標現在的狀態。
 */
function rotWaveStart_(list, dates) {
  if (!list || !list.length) return NONE;
  let first = list[0], last = list[0];
  for (let k = 1; k < list.length; k++) {
    if (list[k] - last >= WAVE_GAP) { first = list[k]; }   // 開新的一波
    last = list[k];
  }
  // 這一波還算不算在榜上
  if (last < dates.length - WINDOW) return NONE;
  return dates[first];
}

/**
 * 一列 A~C 的底色。r = [量大強漲, 強勢新高, 三線開花] 的日期字串。
 *   A：有日期 → 橘
 *   B/C：有日期的裡面最早的那個（同一天就都算）→ 青，其餘 → 不上色
 *   任何一格日期＝最新交易日 → 黃（蓋過上面）
 * 日期都是 'YYYY-MM-DD'，字串比大小就是比先後。
 */
function rotRowBg_(r, latest) {
  const ok = function (v) { return ROT_DATE.test(v); };
  const bg = [ok(r[0]) ? ROT_BG.VOL : ROT_BG.EMPTY, ROT_BG.EMPTY, ROT_BG.EMPTY];
  const bc = [r[1], r[2]].filter(ok).sort();
  if (bc.length) {
    if (r[1] === bc[0]) bg[1] = ROT_BG.FIRST;
    if (r[2] === bc[0]) bg[2] = ROT_BG.FIRST;
  }
  r.forEach(function (v, j) { if (v === latest) bg[j] = ROT_BG.TODAY; });
  return bg;
}

/**
 * 把股票列切成「連續的段」：[{ start: 起始列號, ids: [股號…] }, …]
 * 只收 D 欄符合 STOCK_ID 的列；標題列、表頭列、空白列會把段切開，
 * 寫入時一段一段寫，段與段之間的列完全不會被碰到。
 *
 * 2026-10-04 踩過的坑：舊版假設「第 3 列以後全是股票」整片寫入，
 * 結果第二個區塊之後的族群標題被清空、表頭被蓋成空白並刷成灰底。
 */
function rotRuns_(sh) {
  const lastRow = sh.getLastRow();
  if (lastRow < 1) return [];
  const col = sh.getRange(1, ROT_COL.ID, lastRow, 1).getValues();
  const runs = [];
  let cur = null;
  col.forEach(function (r, k) {
    const id = String(r[0] === null ? '' : r[0]).trim();
    if (STOCK_ID.test(id)) {
      if (!cur) { cur = { start: k + 1, ids: [] }; runs.push(cur); }
      cur.ids.push(id);
    } else {
      cur = null;                      // 非股票列：結束目前這一段
    }
  });
  return runs;
}

// ── 主流程 ────────────────────────────────────────────────────
function rotRun_(dryRun) {
  const ss = SpreadsheetApp.openById(ROT_SHEET_ID);
  const sheets = ss.getSheets();

  const wanted = {}, plan = [];
  sheets.forEach(function (sh) {
    const runs = rotRuns_(sh);
    if (!runs.length) return;
    runs.forEach(function (run) {
      run.ids.forEach(function (id) { wanted[id] = true; });
    });
    plan.push({ sheet: sh, runs: runs });
  });
  if (!plan.length) { Logger.log('沒有任何分頁有股號'); return; }

  const data = rotLoad_(wanted);
  if (data.dates.length < WINDOW) {
    throw new Error('交易日只有 ' + data.dates.length + ' 天，不足 WINDOW=' + WINDOW +
                    '，請加大 HISTORY_MONTHS');
  }
  const latest = data.dates[data.dates.length - 1];   // 「當天」＝最新台股交易日
  const winStart = data.dates[data.dates.length - WINDOW];
  Logger.log('月檔 ' + data.months[0] + ' ~ ' + data.months[data.months.length - 1] +
             '　交易日 ' + data.dates.length + ' 天');
  Logger.log('在榜視窗 ' + WINDOW + ' 天：' + winStart + ' ~ ' + latest +
             '　切波間隔 ' + WAVE_GAP + ' 天　（' + latest + ' 的格子上 TODAY 色，Log 標 ★）');

  plan.forEach(function (p) {
    const n = p.runs.reduce(function (s, r) { return s + r.ids.length; }, 0);
    Logger.log('── ' + p.sheet.getName() + '（' + n + ' 檔，' + p.runs.length + ' 段）');

    p.runs.forEach(function (run) {
      const out = run.ids.map(function (id) {
        const h = data.hits[id] || { vcp: [], sx: [], vol: [] };
        return [rotWaveStart_(h.vol, data.dates),
                rotWaveStart_(h.vcp, data.dates),
                rotWaveStart_(h.sx,  data.dates)];
      });
      const bgs = out.map(function (r) { return rotRowBg_(r, latest); });
      out.forEach(function (r, k) {
        const shown = r.map(function (v) { return v === latest ? v + '★' : v; });
        Logger.log('   列' + (run.start + k) + '  ' + run.ids[k] + '\t' + shown.join('\t'));
      });
      if (dryRun) return;
      const rng = p.sheet.getRange(run.start, ROT_COL.VOL, out.length, 3);
      // **先設成純文字再寫值。** 不設的話 Sheets 會把 '2026-07-02' 自動解析成日期物件，
      // 而該格若沒有日期格式就顯示序列號（46205）。2026-09-30 實測：從範本複製的列
      // 繼承了格式所以正常，使用者新增的列（雷科 6207）整列變數字。
      rng.setNumberFormat('@');
      rng.setValues(out);
      rng.setBackgrounds(bgs);       // 整段重算，昨天的 TODAY 色自動退回欄位色
    });
  });

  if (dryRun) { Logger.log('（dryRun，未寫入 Sheet）'); return; }
  const stamp = Utilities.formatDate(new Date(), 'GMT+8', 'yyyy-MM-dd HH:mm');
  Logger.log('完成，已更新 ' + plan.length + ' 個分頁　' + stamp);
}

function previewRotation()      { rotRun_(true);  }   // 唯讀，只印不寫
function updateRotationTables() { rotRun_(false); }

// ═══════════════════════════════════════════════════════════════
//  診斷：列出所有分頁與每個區塊
// ═══════════════════════════════════════════════════════════════
/**
 * 透過 Drive 連接器讀這份 Sheet 時只回得到 8 個分頁，而且「6150 撼訊」
 * 「8358 金居」「8431 匯鑽科」三個分頁裝的都是一模一樣的陶瓷基板內容
 * ——那是舊版 GAS 寫進個股日誌頁的殘骸（成因已在 rotRuns_ 修掉）。
 * 連接器的讀取並不完整，所以需要一支在 Sheet 裡面跑的清單工具。
 *
 * 唯讀，不改任何東西。執行後看 Logger。
 */
function listRotationSheets() {
  const ss = SpreadsheetApp.openById(ROT_SHEET_ID);
  const sheets = ss.getSheets();
  Logger.log('共 ' + sheets.length + ' 個分頁');
  sheets.forEach(function (sh, i) {
    const runs = rotRuns_(sh);
    const n = runs.reduce(function (s, r) { return s + r.ids.length; }, 0);
    Logger.log('[' + (i + 1) + '] 「' + sh.getName() + '」　' +
               sh.getLastRow() + ' 列　股票 ' + n + ' 檔　' + runs.length + ' 段');
    runs.forEach(function (run) {
      // 區塊標題通常在段起點往上第 2 列（標題列 + 表頭列）
      const titleRow = Math.max(1, run.start - 2);
      const title = String(sh.getRange(titleRow, 1).getValue() || '').trim();
      Logger.log('      列' + run.start + '~' + (run.start + run.ids.length - 1) +
                 '　標題「' + title + '」　' + run.ids.join(' '));
    });
  });
}

// ═══════════════════════════════════════════════════════════════
//  一次性：把股票加進某個區塊
// ═══════════════════════════════════════════════════════════════
/**
 * 在指定分頁的指定區塊**最後一檔之後**插入新列，只寫 D/E 兩欄。
 * A~C 留空，下次 updateRotationTables() 會自動填。
 *
 * 先跑 listRotationSheets() 確認分頁名與區塊標題，再改下面的參數執行。
 * 插入用 insertRowsAfter，所以同一分頁下面的其他區塊會整段往下移，不會被蓋掉。
 */
function addCeramicStocks() {
  // ↓↓↓ 跑完 listRotationSheets() 之後把這兩個值改成正確的 ↓↓↓
  const SHEET_NAME = '6150 撼訊';      // 裝著陶瓷基板區塊的分頁
  const BLOCK_TITLE = '陶瓷基板';       // 區塊標題
  const ADD = [['6271', '同欣電'], ['6127', '九豪']];
  // ↑↑↑

  const ss = SpreadsheetApp.openById(ROT_SHEET_ID);
  const sh = ss.getSheetByName(SHEET_NAME);
  if (!sh) throw new Error('找不到分頁「' + SHEET_NAME + '」，先跑 listRotationSheets()');

  const runs = rotRuns_(sh);
  let target = null;
  runs.forEach(function (run) {
    const title = String(sh.getRange(Math.max(1, run.start - 2), 1).getValue() || '').trim();
    if (title.indexOf(BLOCK_TITLE) >= 0) target = run;
  });
  if (!target) throw new Error('分頁「' + SHEET_NAME + '」裡找不到標題含「' + BLOCK_TITLE + '」的區塊');

  // 已經在裡面的就不重複加
  const have = {};
  target.ids.forEach(function (id) { have[id] = true; });
  const todo = ADD.filter(function (x) { return !have[x[0]]; });
  if (!todo.length) { Logger.log('都已經在裡面了，沒有要加的'); return; }

  const after = target.start + target.ids.length - 1;   // 這個區塊的最後一列
  sh.insertRowsAfter(after, todo.length);
  const rng = sh.getRange(after + 1, ROT_COL.ID, todo.length, 2);
  rng.setNumberFormat('@');                              // 股號維持文字，不要變數字
  rng.setValues(todo);
  Logger.log('已在「' + SHEET_NAME + '」的「' + BLOCK_TITLE + '」區塊第 ' + (after + 1) +
             ' 列起插入 ' + todo.length + ' 檔：' +
             todo.map(function (x) { return x[0] + ' ' + x[1]; }).join('、'));
  Logger.log('A~C 日期留空，執行 updateRotationTables() 後會自動填上。');
}

// ═══════════════════════════════════════════════════════════════
//  一次性：在輪動總表最後面新增一個族群區塊
// ═══════════════════════════════════════════════════════════════
/**
 * 建立「標題列 ＋ 表頭列 ＋ 股票列」一整個區塊，只填 D/E 兩欄。
 * A~C 留空，下次 updateRotationTables() 會自動填上日期。
 *
 * **格式用複製的，不是自己寫死。** 從現有區塊的標題列／表頭列／股票列
 * copyTo(formatOnly)，這樣底色、字體、框線、欄寬一定跟其他區塊一致——
 * 照目測把顏色硬刻進程式，之後使用者改了樣式就只有這一塊對不上。
 * 合併儲存格 copyTo 不會帶過去，要自己 merge。
 *
 * 跑完記得執行 updateRotationTables() 把日期補上。
 */
function addGroupBlock() {
  // ↓↓↓ 要新增的族群 ↓↓↓
  const SHEET_NAME = '輪動總表';
  const TITLE = '廠務設施工程';
  const MEMBERS = [
    ['2404', '漢唐'], ['5536', '聖暉*'], ['6196', '帆宣'], ['6691', '洋基工程'],
    ['6667', '信紘科'], ['3402', '漢科'], ['6613', '朋億*'], ['7703', '銳澤'],
    ['2464', '盟立'], ['6139', '亞翔'],
  ];
  // ↑↑↑

  const ss = SpreadsheetApp.openById(ROT_SHEET_ID);
  const sh = ss.getSheetByName(SHEET_NAME);
  if (!sh) throw new Error('找不到分頁「' + SHEET_NAME + '」，先跑 listRotationSheets()');

  const runs = rotRuns_(sh);
  if (!runs.length) throw new Error('「' + SHEET_NAME + '」裡找不到任何股票列，無法取得格式範本');

  // 已經有同名區塊就不要再建一個
  let dup = false;
  runs.forEach(function (run) {
    const t = String(sh.getRange(Math.max(1, run.start - 2), 1).getValue() || '').trim();
    if (t.indexOf(TITLE) >= 0) dup = true;
  });
  if (dup) { Logger.log('「' + TITLE + '」已經存在，沒有新增。'); return; }

  const ref = runs[0];                     // 拿第一個區塊當格式範本
  const refTitle = ref.start - 2, refHead = ref.start - 1, refRow = ref.start;
  if (refTitle < 1) throw new Error('第一個區塊上方沒有標題列與表頭列，無法取格式');

  const n = MEMBERS.length;
  const start = sh.getLastRow() + 1;       // 接在最後面
  sh.insertRowsAfter(sh.getLastRow(), n + 2);

  // 1) 標題列：複製格式 → 合併 → 寫字
  sh.getRange(refTitle, 1, 1, 6).copyTo(sh.getRange(start, 1, 1, 6),
    SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);
  sh.getRange(start, 1, 1, 6).merge().setValue(TITLE);

  // 2) 表頭列：格式與文字都照抄，不要自己打，欄序錯了整個區塊就寫到錯的欄
  sh.getRange(refHead, 1, 1, 6).copyTo(sh.getRange(start + 1, 1, 1, 6),
    SpreadsheetApp.CopyPasteType.PASTE_NORMAL, false);

  // 3) 股票列：先鋪格式，再只寫 D/E
  sh.getRange(refRow, 1, 1, 6).copyTo(sh.getRange(start + 2, 1, n, 6),
    SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);
  sh.getRange(start + 2, 1, n, 3).clearContent();                 // A~C 留給 GAS
  const de = sh.getRange(start + 2, ROT_COL.ID, n, 2);
  de.setNumberFormat('@');                                        // 股號維持文字
  de.setValues(MEMBERS);
  sh.getRange(start + 2, 6, n, 1).clearContent();                 // F 產業類別由使用者自己填

  Logger.log('已新增「' + TITLE + '」：標題列 ' + start + '、表頭列 ' + (start + 1) +
             '、股票列 ' + (start + 2) + '~' + (start + 1 + n) + '（' + n + ' 檔）');
  Logger.log('A~C 留空。執行 updateRotationTables() 後會自動填上日期。');
  Logger.log('F 欄（產業類別）留空，要的話自己補。');
}

// ═══════════════════════════════════════════════════════════════
//  一次性：把「被動元件」拆成子族群區塊（2026-10-11）
// ═══════════════════════════════════════════════════════════════
/**
 * 把輪動總表裡的「被動元件」區塊，原地換成 6 個「被動元件｜<子族群>」區塊。
 * 分類是使用者 2026-10-11 定的（MLCC／電容／電阻／電感／保護元件／石英／高頻元件），
 * 並新增 6284 佳邦、3221 台嘉碩、8182 加高、6174 安碁、8289 泰藝。
 *
 * 防呆：
 *  - 舊區塊裡有任何一檔沒被分到子族群 → 整個中止，不會默默把股票弄丟。
 *  - 已經有「被動元件｜」開頭的區塊 → 視為拆過了，不重做。
 *  - 舊區塊 F 欄（產業類別）是使用者手寫的，依股號搬到新位置；新加入的股票 F 留空。
 *  - 格式一律從舊區塊 copyTo，不寫死顏色（理由同 addGroupBlock）。
 * 順序：先在舊區塊下方插入新區塊、寫好，最後才刪舊區塊——中途出錯舊資料還在。
 *
 * 先跑 previewSplitPassive() 看計畫，再跑 splitPassiveBlock()，
 * 最後 updateRotationTables() 把 A~C 日期補上。
 */
const PASSIVE_SPLIT = {
  SHEET_NAME: '輪動總表',
  OLD_TITLE: '被動元件',
  PREFIX: '被動元件｜',
  // 2026-10-11 補齊。使用者：「選股系統是我們自定義的，這邊可以廣義一點」——
  // 所以分類**不受選股站的「藏鋒 · 被動元件」限制**，產品屬於這類就收。
  // 代號大多對過選股站 index.json；標 ※ 的在 index.json 查不到（從未進過選股站），
  // 代號憑記憶，使用者要自己確認。從未進榜的股票 A~C 本來就會一直空白，不影響其他列。
  // F 欄描述（第 3 個元素）只在 F 是空白時才寫，使用者自己寫過的一律保留。
  GROUPS: [
    ['MLCC', [
      ['2327', '國巨', 'MLCC、晶片電阻與鉭電容'],
      ['2492', '華新科', 'MLCC 與晶片電阻'],
      ['3026', '禾伸堂', 'MLCC 與電子零件代理'],
      ['6173', '信昌電', '陶瓷電容'],
    ]],
    ['電容', [
      ['2472', '立隆電', '鋁質電解電容'],
      ['2375', '凱美', '鋁質電解電容與固態電容'],
      ['6449', '鈺邦', '導電高分子固態電容'],
      ['8042', '金山電', '鋁質電解電容'],
      ['6175', '立敦', '鋁質電解電容與化成箔'],
    ]],
    ['電阻', [
      ['6834', '天二科技', '電流感測與高功率晶片電阻'],
      ['2478', '大毅', '晶片電阻與電流感測電阻'],
      ['3624', '光頡', '薄膜晶片電阻'],
      ['6127', '九豪', '電阻用陶瓷基板'],
      ['2437', '旺詮', '晶片電阻'],                          // ※代號未核對
    ]],
    ['電感', [
      ['3357', '臺慶科', '高頻與功率電感'],
      ['6862', '三集瑞-KY', '一體成型功率電感'],
      ['8121', '越峰', '鐵氧體磁芯材料'],
      ['3236', '千如', '晶片電感'],
      ['6155', '鈞寶', '電感與磁性元件'],
      ['3068', '美磊', '電感與 EMI 磁性元件'],                // ※代號未核對
    ]],
    // 廣義的「保護」：連 ESD 保護 IC（晶焱）一起放，看的是同一個題材
    ['保護元件', [
      ['6642', '富致', 'PPTC 過電流保護元件'],
      ['2428', '興勤', '熱敏電阻與突波吸收器'],
      ['6284', '佳邦', 'ESD／突波保護與天線元件'],
      ['6224', '聚鼎', 'PPTC 過電流保護元件'],
      ['6559', '君耀-KY', 'TVS 突波保護元件'],               // ※代號未核對
      ['6411', '晶焱', 'ESD 保護 IC'],
    ]],
    ['石英／高頻元件', [
      ['3042', '晶技', '石英振盪器與頻率控制元件'],
      ['2484', '希華', '石英晶體與振盪器'],
      ['3152', '璟德', 'LTCC 高頻濾波器與天線'],
      ['3221', '台嘉碩', '石英元件與 SAW 濾波器'],
      ['8182', '加高', '石英晶體與振盪器'],
      ['6174', '安碁', '石英晶體與振盪器'],
      ['8289', '泰藝', '高階石英振盪器（TCXO／OCXO）'],
    ]],
  ],
};

// 主動元件（2026-10-11 新增）。骨幹是選股站自己的「藏鋒 · 功率半導體」分類 14 檔，
// 再補 6573 虹揚-KY、6435 大中、6651 全宇昕、6719 力智、3016 嘉晶、2342 茂矽，
// 射頻四檔（穩懋／宏捷科／全新／立積）選股站歸在太空經濟、類比半導體，這裡另立一類。
// 依使用者「廣義一點」再補通嘉、偉詮電、世界（功率代工大宗）、元隆（※代號未經選股站核對）。
const ACTIVE_GROUPS = {
  PREFIX: '主動元件｜',
  GROUPS: [
    ['二極體／整流', [
      ['2481', '強茂', '整流二極體與 MOSFET'],
      ['5425', '台半', '整流二極體與功率元件'],
      ['3675', '德微', '保護二極體與 TVS'],
      ['8255', '朋程', '車用整流二極體'],
      ['6573', '虹揚-KY', '二極體與整流元件'],
    ]],
    ['MOSFET', [
      ['8261', '富鼎', '功率 MOSFET 設計'],
      ['5299', '杰力', '功率 MOSFET 設計'],
      ['3317', '尼克森', '功率 MOSFET 設計'],
      ['6435', '大中', '功率 MOSFET 設計'],
      ['6651', '全宇昕', '功率 MOSFET 設計'],
    ]],
    ['電源管理 IC', [
      ['6138', '茂達', '電源管理與馬達驅動 IC'],
      ['8081', '致新', '電源管理 IC'],
      ['6415', '矽力*-KY', '電源管理 IC'],
      ['6719', '力智', '電源管理 IC'],
      ['3588', '通嘉', 'PWM 電源控制 IC'],
      ['2436', '偉詮電', '電源與充電控制 IC'],
    ]],
    ['功率代工與封裝', [
      ['5347', '世界', '特殊製程與功率元件晶圓代工'],
      ['3707', '漢磊', '功率元件與 SiC／GaN 代工'],
      ['3016', '嘉晶', '矽與化合物磊晶片'],
      ['2342', '茂矽', '功率元件晶圓代工'],
      ['6287', '元隆', '功率元件晶圓代工'],                  // ※代號未核對
      ['6525', '捷敏-KY', '功率元件封測'],
      ['5285', '界霖', '功率元件導線架與封裝'],
      ['2351', '順德', '導線架'],
    ]],
    ['射頻元件', [
      ['3105', '穩懋', '砷化鎵射頻晶圓代工'],
      ['8086', '宏捷科', '砷化鎵 PA 晶圓代工'],
      ['2455', '全新', '化合物半導體磊晶片'],
      ['4968', '立積', '射頻前端 IC'],
    ]],
  ],
};

// 先進封裝設備（2026-10-12 新增，從 5443 均豪的族群性出發）。
// 核心是 G2C+ 聯盟（均豪／均華／志聖），F 欄標「G2C+ 聯盟｜」讓三家一眼可辨；
// 其餘是選股站「藏鋒 · 後段封裝設備」的成員。代號全部對過 index.json。
// 均豪的 AOI 檢測線（由田、牧德、晶彩科、倍利科）刻意不放，等觀察到同步再拆。
// 均豪、志聖、鈦昇也在 FOPLP 區塊裡——重複列是故意的，兩個區塊看的題材不同。
const EXTRA_GROUPS = {
  PREFIX: '',
  GROUPS: [
    ['先進封裝設備', [
      ['5443', '均豪', 'G2C+ 聯盟｜研磨拋光與 AOI 設備'],
      ['6640', '均華', 'G2C+ 聯盟｜晶片挑揀與黏晶設備'],
      ['2467', '志聖', 'G2C+ 聯盟｜熱製程與壓膜設備'],
      ['6187', '萬潤', '點膠與封裝自動化設備'],
      ['3131', '弘塑', '濕製程設備'],
      ['3583', '辛耘', '濕製程設備與再生晶圓'],
      ['8027', '鈦昇', '雷射與電漿設備'],
      ['7734', '印能科技', '高壓除泡與烤箱設備'],
    ]],
    // 2026-10-12 從 1597 直得出發：線性傳動同業 → 關節減速機／齒輪 → 驅動 → 自動化外圍。
    // 下游整機（和碩、原相、達明、所羅門…）刻意不放，要看「零件 vs 整機誰先動」再另建。
    ['機器人傳動元件', [
      ['1597', '直得', '線性滑軌與機器人致動器'],
      ['2049', '上銀', '線性滑軌、滾珠螺桿與機器人'],
      ['4540', '全球傳動', '線性滑軌與滾珠螺桿'],
      ['4583', '台灣精銳', '精密行星減速機'],
      ['4571', '鈞興-KY', '精密齒輪與傳動元件'],
      ['1536', '和大', '齒輪與傳動系統'],
      ['4576', '大銀微系統', '直驅馬達與精密定位平台'],
      ['1590', '亞德客-KY', '氣動元件'],
      ['8374', '羅昇', '自動化元件與系統整合'],
    ]],
  ],
};

// [股號, 名稱, 描述] → D/E 兩欄要的 [股號, 名稱]
function rotDE_(members) { return members.map(function (s) { return [s[0], s[1]]; }); }

function previewSplitPassive() { splitPassive_(true);  }
function splitPassiveBlock()   { splitPassive_(false); }

function splitPassive_(dryRun) {
  const C = PASSIVE_SPLIT;
  const ss = SpreadsheetApp.openById(ROT_SHEET_ID);
  const sh = ss.getSheetByName(C.SHEET_NAME);
  if (!sh) throw new Error('找不到分頁「' + C.SHEET_NAME + '」');

  const titleOf = function (run) {
    return String(sh.getRange(Math.max(1, run.start - 2), 1).getValue() || '').trim();
  };
  const runs = rotRuns_(sh);
  if (runs.some(function (r) { return titleOf(r).indexOf(C.PREFIX) === 0; })) {
    Logger.log('已經有「' + C.PREFIX + '」開頭的區塊，視為拆過了，沒有動作。'); return;
  }
  // 用「完全相等」找，避免把別的含「被動元件」字樣的區塊當成目標
  const t = runs.filter(function (r) { return titleOf(r) === C.OLD_TITLE; })[0];
  if (!t) throw new Error('「' + C.SHEET_NAME + '」裡找不到標題為「' + C.OLD_TITLE + '」的區塊');

  const n = t.ids.length;
  const titleRow = t.start - 2, headRow = t.start - 1, lastRow = t.start + n - 1;
  if (titleRow < 1) throw new Error('區塊上方沒有標題列與表頭列');

  // 舊 F 欄依股號保留
  const oldF = {};
  sh.getRange(t.start, 6, n, 1).getValues().forEach(function (r, k) { oldF[t.ids[k]] = r[0]; });

  // 每一檔舊股票都要有歸屬
  const placed = {};
  C.GROUPS.forEach(function (g) { g[1].forEach(function (s) { placed[s[0]] = g[0]; }); });
  const lost = t.ids.filter(function (id) { return !placed[id]; });
  if (lost.length) throw new Error('這些股票沒有被分到子族群，已中止：' + lost.join('、'));

  Logger.log('舊區塊：列 ' + titleRow + '~' + lastRow + '（' + n + ' 檔）');
  C.GROUPS.forEach(function (g) {
    Logger.log('  ' + C.PREFIX + g[0] + '：' + g[1].map(function (s) {
      return s[0] + s[1] + (oldF.hasOwnProperty(s[0]) ? '' : '（新）');
    }).join('、'));
  });
  if (dryRun) { Logger.log('（dryRun，未改動 Sheet）'); return; }

  const total = C.GROUPS.reduce(function (s, g) { return s + 2 + g[1].length; }, 0);
  sh.insertRowsAfter(lastRow, total);       // 先建新的，舊的還在上面當格式範本

  let row = lastRow + 1;
  C.GROUPS.forEach(function (g) {
    const members = g[1], m = members.length;
    // 標題列
    sh.getRange(titleRow, 1, 1, 6).copyTo(sh.getRange(row, 1, 1, 6),
      SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);
    sh.getRange(row, 1, 1, 6).merge().setValue(C.PREFIX + g[0]);
    // 表頭列：格式＋文字整列照抄
    sh.getRange(headRow, 1, 1, 6).copyTo(sh.getRange(row + 1, 1, 1, 6),
      SpreadsheetApp.CopyPasteType.PASTE_NORMAL, false);
    // 股票列
    sh.getRange(t.start, 1, 1, 6).copyTo(sh.getRange(row + 2, 1, m, 6),
      SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);
    sh.getRange(row + 2, 1, m, 3).clearContent();            // A~C 留給 updateRotationTables
    const de = sh.getRange(row + 2, ROT_COL.ID, m, 2);
    de.setNumberFormat('@');
    de.setValues(rotDE_(members));
    // F：舊區塊有寫就沿用（使用者寫的優先），否則用預設描述
    sh.getRange(row + 2, 6, m, 1).setValues(members.map(function (s) {
      return [String(oldF[s[0]] || '').trim() ? oldF[s[0]] : (s[2] || '')];
    }));
    row += 2 + m;
  });

  sh.deleteRows(titleRow, lastRow - titleRow + 1);          // 全部寫好才刪舊區塊
  Logger.log('完成：已拆成 ' + C.GROUPS.length + ' 個區塊。接著執行 updateRotationTables() 補日期。');
}

// ═══════════════════════════════════════════════════════════════
//  一次性：同步被動元件／主動元件子族群（2026-10-11）
// ═══════════════════════════════════════════════════════════════
/**
 * 讓輪動總表裡的子族群區塊跟 PASSIVE_SPLIT、ACTIVE_GROUPS、EXTRA_GROUPS 一致：
 *  - 還有舊的「被動元件」大區塊 → 先呼叫 splitPassive_ 拆開。
 *  - 子族群區塊已存在 → 只把缺的股票插在該區塊最後一檔之後（不刪、不重排）。
 *  - 子族群區塊不存在 → 接在分頁最後面新建一整塊。
 * 可以重複執行：已經在裡面的股票不會重複加。
 * 寫 D/E；F（產業類別）只補空白格（rotFillF_），使用者寫過的不動；A~C 留給 updateRotationTables。
 * 格式一律 copyTo 現有區塊。
 *
 * 為什麼要這支而不是直接改 splitPassive_：使用者可能已經跑過拆分，
 * 那時 splitPassive_ 會判定「已拆過」直接跳出，新補的股票就永遠進不去。
 */
function previewSyncGroups() { syncGroups_(true);  }
function syncGroupBlocks()   { syncGroups_(false); }

function syncGroups_(dryRun) {
  const ss = SpreadsheetApp.openById(ROT_SHEET_ID);
  const sh = ss.getSheetByName(PASSIVE_SPLIT.SHEET_NAME);
  if (!sh) throw new Error('找不到分頁「' + PASSIVE_SPLIT.SHEET_NAME + '」');
  const titleOf = function (run) {
    return String(sh.getRange(Math.max(1, run.start - 2), 1).getValue() || '').trim();
  };

  // 1) 舊的被動元件大區塊還在 → 先拆
  if (rotRuns_(sh).some(function (r) { return titleOf(r) === PASSIVE_SPLIT.OLD_TITLE; })) {
    Logger.log('偵測到舊的「' + PASSIVE_SPLIT.OLD_TITLE + '」區塊，先拆分');
    splitPassive_(dryRun);
    if (dryRun) Logger.log('（dryRun：拆分後才會再補缺的股票，以下比對以拆分前為準）');
  }

  const blocks = [];
  [PASSIVE_SPLIT, ACTIVE_GROUPS, EXTRA_GROUPS].forEach(function (C) {
    C.GROUPS.forEach(function (g) { blocks.push({ title: C.PREFIX + g[0], members: g[1] }); });
  });

  blocks.forEach(function (b) {
    const runs = rotRuns_(sh);                       // 每次重抓：前一塊插列後列號會變
    if (!runs.length) throw new Error('分頁裡沒有任何股票列，無法取得格式範本');
    const run = runs.filter(function (r) { return titleOf(r) === b.title; })[0];

    if (run) {
      const have = {};
      run.ids.forEach(function (id) { have[id] = true; });
      const todo = b.members.filter(function (s) { return !have[s[0]]; });
      if (!todo.length) { Logger.log('  ' + b.title + '：完整'); return; }
      Logger.log('  ' + b.title + '：補 ' + todo.map(function (s) { return s[0] + s[1]; }).join('、'));
      if (dryRun) return;
      const after = run.start + run.ids.length - 1;
      sh.insertRowsAfter(after, todo.length);
      sh.getRange(run.start, 1, 1, 6).copyTo(sh.getRange(after + 1, 1, todo.length, 6),
        SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);
      sh.getRange(after + 1, 1, todo.length, 3).clearContent();
      sh.getRange(after + 1, 6, todo.length, 1).clearContent();
      const de = sh.getRange(after + 1, ROT_COL.ID, todo.length, 2);
      de.setNumberFormat('@');
      de.setValues(rotDE_(todo));
      return;
    }

    // 不存在：接在最後面新建
    Logger.log('  ' + b.title + '：新建（' + b.members.map(function (s) { return s[0] + s[1]; }).join('、') + '）');
    if (dryRun) return;
    const ref = runs[0];
    const refTitle = ref.start - 2, refHead = ref.start - 1, refRow = ref.start;
    if (refTitle < 1) throw new Error('第一個區塊上方沒有標題列與表頭列，無法取格式');
    const m = b.members.length;
    const start = sh.getLastRow() + 1;
    sh.insertRowsAfter(sh.getLastRow(), m + 2);
    sh.getRange(refTitle, 1, 1, 6).copyTo(sh.getRange(start, 1, 1, 6),
      SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);
    sh.getRange(start, 1, 1, 6).merge().setValue(b.title);
    sh.getRange(refHead, 1, 1, 6).copyTo(sh.getRange(start + 1, 1, 1, 6),
      SpreadsheetApp.CopyPasteType.PASTE_NORMAL, false);
    sh.getRange(refRow, 1, 1, 6).copyTo(sh.getRange(start + 2, 1, m, 6),
      SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);
    sh.getRange(start + 2, 1, m, 3).clearContent();
    sh.getRange(start + 2, 6, m, 1).clearContent();
    const de = sh.getRange(start + 2, ROT_COL.ID, m, 2);
    de.setNumberFormat('@');
    de.setValues(rotDE_(b.members));
  });

  rotFillF_(sh, blocks, titleOf, dryRun);

  Logger.log(dryRun ? '（dryRun，未改動 Sheet）'
                    : '完成。接著執行 updateRotationTables() 補上 A~C 日期與顏色。');
}

/**
 * 子族群區塊裡 F 欄（產業類別）還是空白的，補上預設描述。
 * **只補空白格**——使用者已經寫過的一律不動。可重複執行。
 */
function rotFillF_(sh, blocks, titleOf, dryRun) {
  const runs = rotRuns_(sh);
  let n = 0;
  blocks.forEach(function (b) {
    const run = runs.filter(function (r) { return titleOf(r) === b.title; })[0];
    if (!run) return;
    const desc = {};
    b.members.forEach(function (s) { desc[s[0]] = s[2] || ''; });
    const rng = sh.getRange(run.start, 6, run.ids.length, 1);
    const cur = rng.getValues();
    let changed = false;
    run.ids.forEach(function (id, k) {
      if (!String(cur[k][0] || '').trim() && desc[id]) { cur[k][0] = desc[id]; changed = true; n++; }
    });
    if (changed && !dryRun) rng.setValues(cur);
  });
  Logger.log('F 欄（產業類別）' + (dryRun ? '將補 ' : '補了 ') + n +
             ' 格空白；已有內容的格子不動。' +
             (dryRun ? '（還沒建立的區塊要等實際執行後才會補）' : ''));
}

// ── Trigger ───────────────────────────────────────────────────
// 選股站約 16:00 更新，排在 18:00 留足緩衝
function setupRotationTrigger() {
  if (ScriptApp.getProjectTriggers().some(function (t) {
        return t.getHandlerFunction() === 'updateRotationTables'; })) {
    Logger.log('Trigger 已存在'); return;
  }
  ScriptApp.newTrigger('updateRotationTables').timeBased().atHour(18).everyDays(1).create();
  Logger.log('✅ 已建立每日 18:00 updateRotationTables Trigger');
}

function removeRotationTrigger() {
  ScriptApp.getProjectTriggers()
    .filter(function (t) { return t.getHandlerFunction() === 'updateRotationTables'; })
    .forEach(function (t) { ScriptApp.deleteTrigger(t); });
  Logger.log('Trigger 已移除');
}
