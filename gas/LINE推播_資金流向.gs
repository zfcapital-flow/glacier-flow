/**
 * 資金流向 × 藏鋒選股 — LINE 推播接收端
 *
 * 兩個入口都是 doPost：
 *   ① 本機 daily.py 送來的訊息    {"secret": "...", "text": "..."}  → 推播到 LINE_TO
 *   ② LINE 平台的 webhook 事件     {"events": [...]}                → 只記錄 ID、回覆 ID
 *      （把這支的網址填進這個 channel 的 Webhook URL，Bot 加進群組後才拿得到群組 ID）
 *
 * token 只放在 Google 這邊（指令碼屬性），不寫進本機專案。
 *
 * ── 設定（專案設定 → 指令碼屬性）──────────────────────────────
 *   LINE_ACCESS_TOKEN  這個 channel 的 Channel access token（long-lived）
 *   LINE_TO            收訊者 ID。可以填多個，用半形逗號分隔：
 *                        U 開頭＝個人 userId（Basic settings 的「Your user ID」）
 *                        C 開頭＝群組 groupId（見下面「取得群組 ID」）
 *   PUSH_SECRET        自訂一串英數字；本機 data/_line/config.json 的 secret 要一樣
 *
 * ── 取得群組 ID ──────────────────────────────────────────────
 *   1. Bot 加進群組（channel 要允許加入群組，見 LINE Official Account Manager）
 *   2. Bot 被邀進群組時會自動回覆群組 ID；之後在群組傳一句「ID」也會回覆（C 開頭、33 碼）
 *   3. 把它加進 LINE_TO（逗號分隔）。也可以在編輯器執行 showIds() 看最近一次記錄。
 *
 * ── 部署 ─────────────────────────────────────────────────────
 *   改程式後：部署 → 管理部署作業 → 編輯既有部署 → 新版本（網址才不會變）。
 *   執行身分：我　／　誰可以存取：所有人
 *
 * ── 額度 ─────────────────────────────────────────────────────
 *   推播到群組，每則訊息算「群組人數」則。每天 2 則 × 10 人 × 22 天 = 440 則／月，
 *   免費方案（200 則）不夠，請在 LINE Official Account Manager 確認方案與用量。
 */

var MAX_TEXT = 4800;          // LINE 單則文字上限 5000 字，留一點餘裕
var KEYWORD = ['ID', 'id', 'Id', '推播ID', '推播id'];   // 在聊天室傳這個字，Bot 回覆 ID

function doPost(e) {
  try {
    var body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    if (body && body.events) return handleEvents_(body.events);   // LINE webhook
    return handlePush_(body);                                    // 本機推播
  } catch (err) {
    return json_({ ok: false, error: String(err) });
  }
}

// ── ① 本機推播 ────────────────────────────────────────────────
function handlePush_(body) {
  var props = PropertiesService.getScriptProperties();
  var token = props.getProperty('LINE_ACCESS_TOKEN');
  var to = props.getProperty('LINE_TO');
  var secret = props.getProperty('PUSH_SECRET');
  if (!token || !to || !secret) {
    return json_({ ok: false, error: '指令碼屬性不齊（LINE_ACCESS_TOKEN / LINE_TO / PUSH_SECRET）' });
  }
  if (!body.secret || body.secret !== secret) {
    return json_({ ok: false, error: 'secret 不符' });
  }
  var text = String(body.text || '').trim();
  if (!text) return json_({ ok: false, error: '訊息是空的' });
  if (text.length > MAX_TEXT) text = text.slice(0, MAX_TEXT - 1) + '…';

  var targets = to.split(',').map(function (s) { return s.trim(); }).filter(String);
  var failed = [];
  targets.forEach(function (t) {
    var r = push_(token, t, text);
    if (!r.ok) failed.push(t.slice(0, 6) + '…：' + r.error);
  });
  if (failed.length) return json_({ ok: false, error: failed.join('；') });
  return json_({ ok: true, sent: targets.length });
}

function push_(token, to, text) {
  var res = UrlFetchApp.fetch('https://api.line.me/v2/bot/message/push', {
    method: 'post',
    contentType: 'application/json',
    headers: { Authorization: 'Bearer ' + token },
    payload: JSON.stringify({ to: to, messages: [{ type: 'text', text: text }] }),
    muteHttpExceptions: true
  });
  var code = res.getResponseCode();
  if (code === 200) return { ok: true };
  return { ok: false, error: 'LINE ' + code + '：' + res.getContentText().slice(0, 200) };
}

// ── ② LINE webhook ────────────────────────────────────────────
// 只做兩件事：記下最近看到的 userId／groupId／roomId；Bot 被邀進聊天室、或有人傳關鍵字時，
// 回覆那個聊天室的 ID。不處理檔案、不處理一般文字，也不做任何寫入 Drive 的動作。
// 每個事件與回覆結果都寫進「執行作業」的記錄，方便查「為什麼沒回」。
function handleEvents_(events) {
  var props = PropertiesService.getScriptProperties();
  var token = props.getProperty('LINE_ACCESS_TOKEN');
  Logger.log('收到 ' + events.length + ' 個事件');
  events.forEach(function (ev) {
    var src = ev.source || {};
    Logger.log('事件 type=' + ev.type + '　來源=' + (src.type || '?') +
      '　message=' + (ev.message ? ev.message.type : '-') +
      (ev.message && ev.message.type === 'text' ? '「' + String(ev.message.text).slice(0, 20) + '」' : ''));
    if (src.groupId) props.setProperty('LAST_GROUP_ID', src.groupId);
    if (src.roomId) props.setProperty('LAST_ROOM_ID', src.roomId);
    if (src.userId) props.setProperty('LAST_USER_ID', src.userId);
    if (!ev.replyToken || !token) return;

    var isJoin = ev.type === 'join';
    var isKeyword = ev.type === 'message' && ev.message && ev.message.type === 'text' &&
                    KEYWORD.indexOf(String(ev.message.text || '').trim()) >= 0;
    if (!isJoin && !isKeyword) return;

    var id = src.groupId || src.roomId || src.userId || '';
    var kind = src.groupId ? '群組' : (src.roomId ? '多人聊天室' : '你的 userId');
    var res = UrlFetchApp.fetch('https://api.line.me/v2/bot/message/reply', {
      method: 'post',
      contentType: 'application/json',
      headers: { Authorization: 'Bearer ' + token },
      payload: JSON.stringify({
        replyToken: ev.replyToken,
        messages: [{ type: 'text', text: kind + ' ID：' + NL_() + id }]
      }),
      muteHttpExceptions: true
    });
    Logger.log('回覆 → HTTP ' + res.getResponseCode() + ' ' + res.getContentText().slice(0, 150));
  });
  return json_({ ok: true });
}

function NL_() { return String.fromCharCode(10); }

function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

// ── 編輯器手動執行 ────────────────────────────────────────────

/** 確認三個屬性都設了（不會印出內容）。 */
function checkSetup() {
  var p = PropertiesService.getScriptProperties();
  ['LINE_ACCESS_TOKEN', 'LINE_TO', 'PUSH_SECRET'].forEach(function (k) {
    var v = p.getProperty(k);
    Logger.log(k + '：' + (v ? '已設定（' + v.length + ' 字）' : '【未設定】'));
  });
  var to = p.getProperty('LINE_TO');
  if (to) Logger.log('收訊者數量：' + to.split(',').filter(function (s) { return s.trim(); }).length);
}

/** 送一則測試訊息到 LINE_TO 的每一個收訊者。 */
function testPush() {
  var p = PropertiesService.getScriptProperties();
  var token = p.getProperty('LINE_ACCESS_TOKEN');
  p.getProperty('LINE_TO').split(',').forEach(function (t) {
    t = t.trim();
    if (!t) return;
    Logger.log(t.slice(0, 6) + '… → ' +
      JSON.stringify(push_(token, t, '【測試】資金流向 × 藏鋒選股 推播接收端設定成功。')));
  });
}

/** 看最近一次 webhook 記到的 ID（Bot 加進群組後，在群組講句話就會記下來）。 */
function showIds() {
  var p = PropertiesService.getScriptProperties();
  ['LAST_GROUP_ID', 'LAST_ROOM_ID', 'LAST_USER_ID'].forEach(function (k) {
    Logger.log(k + '：' + (p.getProperty(k) || '（沒有）'));
  });
}
