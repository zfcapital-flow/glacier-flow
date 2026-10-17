/**
 * 資金流向工具：藏鋒重點企業的報告索引（唯讀版）
 *
 * 做什麼：
 *   掃「藏鋒投資資料庫 > 藏鋒重點企業」底下每個台股代號資料夾的「1.資訊摘要」，
 *   列出每個檔案的名稱、檔案 ID、最後修改日。本機的 src/drive_reports.py 每天來拿，
 *   網站個股面板顯示「藏鋒報告」連結（點了開雲端硬碟）。
 *
 * ── 為什麼是唯讀 ─────────────────────────────────────────────
 *   執行帳號（lindirkjoker）對藏鋒報告有「編輯者」權限。所以授權範圍刻意鎖在
 *   drive.readonly（見 appsscript.json）：就算程式被改，Google 也不允許它修改、刪除、搬移、分享任何檔案。
 *   清單不寫成雲端硬碟檔案，存在這個專案自己的「指令碼屬性」（IDX_0、IDX_1…分段，每段上限 9KB）。
 *   集保週報每週一份，只留最新一份（另記總份數），清單才不會一直長大。
 *
 * ── 設定（一次）────────────────────────────────────────────
 *   1. script.google.com → 新專案，整份貼上這個檔。
 *   2. 專案設定 → 勾「在編輯器中顯示『appsscript.json』資訊清單檔案」→ 回編輯器打開 appsscript.json，
 *      整份換成檔案最下面註解裡那段 JSON。
 *   3. 專案設定 → 指令碼屬性 → 新增 REPORT_SECRET，值＝本機 data/_reports/config.json 的 secret。
 *   4. 執行 建立報告索引（第一次會要求授權：應該只看到「查看雲端硬碟檔案」和「管理觸發條件」），
 *      看執行紀錄有幾家、幾個檔案。
 *   5. 執行 安裝報告索引排程（每天 14:00 自動重建一次）。
 *   6. 部署 → 新增部署作業 → 類型「網頁應用程式」→ 執行身分「我」、存取權「任何人」→ 部署，
 *      網址填到本機 data/_reports/config.json 的 url。
 *   之後改程式：部署 → 管理部署作業 → 編輯既有部署 → 新版本（網址才不會變）。
 *
 * ── appsscript.json（整份換成這段）─────────────────────────────
 *   {
 *     "timeZone": "Asia/Taipei",
 *     "exceptionLogging": "STACKDRIVER",
 *     "runtimeVersion": "V8",
 *     "oauthScopes": [
 *       "https://www.googleapis.com/auth/drive.readonly",
 *       "https://www.googleapis.com/auth/script.scriptapp"
 *     ],
 *     "webapp": { "executeAs": "USER_DEPLOYING", "access": "ANYONE_ANONYMOUS" }
 *   }
 */

var ROOT_ID = '1gvf5mxZoDkpU2VPDmOFE2MyfG2NmuotC';   // 藏鋒投資資料庫 > 藏鋒重點企業
var SUB_NAME = '1.資訊摘要';
var TW_CODE = /^\d{4,6}[A-Z]?$/;                       // 只收台股代號資料夾（美股資料夾略過）
var CHUNK = 2500;                                      // 每段字數；中文 3 bytes，2500 字 ≈ 7.5KB < 9KB 上限

/** 掃一次，存進指令碼屬性。編輯器手動執行或排程觸發。 */
function 建立報告索引() {
  var t0 = Date.now();
  var it = DriveApp.getFolderById(ROOT_ID).getFolders();
  var out = {}, nCo = 0, nFile = 0, noSub = [];
  while (it.hasNext()) {
    var f = it.next();
    var code = String(f.getName()).trim();
    if (!TW_CODE.test(code)) continue;
    var subs = f.getFoldersByName(SUB_NAME);
    if (!subs.hasNext()) { noSub.push(code); continue; }
    var files = subs.next().getFiles(), arr = [], weekly = [];
    while (files.hasNext()) {
      var x = files.next();
      if (x.isTrashed()) continue;
      var r = {
        n: x.getName(),
        id: x.getId(),
        m: Utilities.formatDate(x.getLastUpdated(), 'Asia/Taipei', 'yyyy-MM-dd')
      };
      if (r.n.indexOf('集保週報') >= 0) weekly.push(r); else arr.push(r);
    }
    if (weekly.length) {
      // 檔名結尾是 _YYYYMMDD，字串排序就是日期排序
      weekly.sort(function (a, b) { return a.n < b.n ? 1 : a.n > b.n ? -1 : 0; });
      weekly[0].w = weekly.length;
      arr.push(weekly[0]);
    }
    if (arr.length) { out[code] = arr; nCo++; nFile += arr.length; }
  }
  var body = JSON.stringify({
    ok: true,
    built: Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm'),
    stocks: out
  });
  save_(body);
  Logger.log('完成：' + nCo + ' 家、' + nFile + ' 筆（集保週報只算最新一份），' +
             Math.round(body.length / 1000) + ' 千字，' + Math.round((Date.now() - t0) / 1000) + ' 秒。' +
             (noSub.length ? '　沒有「' + SUB_NAME + '」的資料夾：' + noSub.join('、') : ''));
}

/** 本機來拿索引。POST {"secret": "..."}，回 JSON。 */
function doPost(e) {
  try {
    var body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    var secret = PropertiesService.getScriptProperties().getProperty('REPORT_SECRET');
    if (!secret) return json_({ ok: false, error: '指令碼屬性沒有 REPORT_SECRET' });
    if (!body.secret || body.secret !== secret) return json_({ ok: false, error: 'secret 不符' });
    var s = load_();
    if (!s) return json_({ ok: false, error: '還沒建過索引，先執行 建立報告索引' });
    return ContentService.createTextOutput(s).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return json_({ ok: false, error: String(err) });
  }
}

/** 每天 14:00 重建一次（本機 15:00 起開始更新網站，會拿到當天新放的報告）。重複執行不會重複建。 */
function 安裝報告索引排程() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === '建立報告索引') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('建立報告索引').timeBased().everyDays(1).atHour(14).inTimezone('Asia/Taipei').create();
  Logger.log('已設定：每天 14:00 建立報告索引。');
}

// ── 存取指令碼屬性（分段）────────────────────────────────────────

function save_(s) {
  var p = PropertiesService.getScriptProperties();
  var old = Number(p.getProperty('IDX_N') || 0);
  var o = {}, n = Math.ceil(s.length / CHUNK);
  for (var i = 0; i < n; i++) o['IDX_' + i] = s.slice(i * CHUNK, (i + 1) * CHUNK);
  o.IDX_N = String(n);
  p.setProperties(o);                                  // 不刪其他屬性（REPORT_SECRET 留著）
  for (var j = n; j < old; j++) p.deleteProperty('IDX_' + j);
}

function load_() {
  var p = PropertiesService.getScriptProperties();
  var n = Number(p.getProperty('IDX_N') || 0);
  if (!n) return null;
  var a = [];
  for (var i = 0; i < n; i++) a.push(p.getProperty('IDX_' + i) || '');
  return a.join('');
}

function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}
