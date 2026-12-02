const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../src/member_watchlists.js'), 'utf8');
function device(initial = {}, blocked = false) {
  const data = {...initial}, posts = [], events = {}, timers = new Map(); let seq = 0;
  class Storage {
    getItem(k) { return data[k] ?? null; }
    setItem(k, v) { data[k] = String(v); }
    removeItem(k) { delete data[k]; }
  }
  const context = {Storage, localStorage: new Storage(), parent: {postMessage(d) { posts.push(structuredClone(d)); }},
    document: {addEventListener() {}, getElementById() { return null; }},
    setTimeout(fn, ms) { timers.set(++seq, {fn, ms}); return seq; }, clearTimeout(i) { timers.delete(i); },
    setInterval() { return 1; }, clearInterval() {}, confirm() { return true; },
    addEventListener(k, fn) { events[k] = fn; }};
  if (blocked) Object.defineProperty(context, 'localStorage', {get() { throw new Error('裝置儲存停用'); }});
  context.window = context; vm.createContext(context); vm.runInContext(source, context);
  return {context, posts, data,
    tick(ms) { const found = [...timers].find(([, v]) => v.ms === ms); assert.ok(found, '計時器存在'); timers.delete(found[0]); found[1].fn(); },
    receive(doc, status = 200, request = 'load-test') { events.message({source: context.parent, origin: 'https://www.glaciercapital.com.tw', data: {channel: 'zff-watchlists-v1', status, request, doc}}); },
    forge() { events.message({source: {}, origin: 'https://evil.invalid', data: {channel: 'zff-watchlists-v1', status: 200, doc: {owner: 'x', revision: 0, prefs: {}}}}); }};
}
const doc = (owner = 'account-A', revision = 0, prefs = {}) => ({owner, revision, prefs});
test('會員身分確定前不顯示裝置清單，也不能寫入', () => {
  const d = device({glacier_fav_lists: '裝置私有資料'});
  assert.equal(d.context.localStorage.getItem('glacier_fav_lists'), null);
  assert.throws(() => d.context.localStorage.setItem('glacier_fav_lists', '{}'));
  d.forge(); assert.equal(d.context.MemberWatchlists.ready(), false);
  d.receive(doc()); assert.equal(d.context.localStorage.getItem('glacier_fav_lists'), null);
  assert.equal(d.data.glacier_fav_lists, '裝置私有資料');
});
test('儲存須有確認，失去確認時沿用同一請求重試', () => {
  const d = device(); d.receive(doc());
  d.context.localStorage.setItem('glacier_fav_lists', '{"lists":[]}'); d.tick(650);
  const first = d.posts.at(-1); d.tick(12000); d.tick(5000);
  assert.deepEqual(d.posts.at(-1), first);
  d.receive(doc('account-A', 1, first.prefs), 200, first.request);
  assert.equal(JSON.parse(d.data['zff-watchlists:account-A']).dirty, false);
});
test('等待確認時繼續編輯，確認後補存後續變更', () => {
  const d = device(); d.receive(doc());
  d.context.localStorage.setItem('glacier_fav_open', '0'); d.tick(650); const first = d.posts.at(-1);
  d.context.localStorage.setItem('glacier_fav_open', '1');
  d.receive(doc('account-A', 1, first.prefs), 200, first.request); d.tick(50);
  assert.equal(d.posts.at(-1).prefs.glacier_fav_open, '1'); assert.equal(d.posts.at(-1).revision, 1);
});
test('其他裝置已修改時暫停儲存，不自動覆蓋', () => {
  const d = device(); d.receive(doc()); d.context.localStorage.setItem('glacier_fav_open', '0'); d.tick(650);
  d.receive(doc('account-A', 1, {glacier_fav_open: '1'}), 409, d.posts.at(-1).request);
  assert.match(d.context.MemberWatchlists.controls(), /其他裝置已有更新/);
  const n = d.posts.length; d.context.localStorage.setItem('glacier_fav_open', '1'); d.tick(650); assert.equal(d.posts.length, n);
});
test('換帳號不帶入上一位的清單', () => {
  const d = device(); d.receive(doc('account-A', 1, {glacier_fav_lists: 'A的清單'}));
  d.receive(doc('account-B', 0)); assert.equal(d.context.localStorage.getItem('glacier_fav_lists'), null);
  d.receive(doc('account-A', 1, {glacier_fav_lists: 'A的清單'})); assert.equal(d.context.localStorage.getItem('glacier_fav_lists'), 'A的清單');
});
test('重新載入保留待存草稿，遇到新版顯示衝突', () => {
  const d = device({'zff-watchlists:account-A': JSON.stringify({revision: 1, dirty: true, prefs: {glacier_fav_lists: '尚未存完'}})});
  d.receive(doc('account-A', 2, {glacier_fav_lists: '另一台的版本'}));
  assert.equal(d.context.localStorage.getItem('glacier_fav_lists'), '尚未存完');
  assert.match(d.context.MemberWatchlists.controls(), /其他裝置已有更新/);
});
test('登入失效後清空顯示並禁止繼續修改', () => {
  const d = device(); d.receive(doc('account-A', 1, {glacier_fav_lists: 'A'})); d.receive(null, 403);
  assert.equal(d.context.MemberWatchlists.ready(), false);
  assert.equal(d.context.localStorage.getItem('glacier_fav_lists'), null);
  assert.throws(() => d.context.localStorage.setItem('glacier_fav_lists', 'B'));
});
test('瀏覽器禁止 iframe 裝置儲存時仍能使用帳號清單', () => {
  const d = device({}, true); d.receive(doc('account-A', 1, {glacier_fav_lists: '帳號清單'}));
  assert.equal(d.context.MemberWatchlists.storage.getItem('glacier_fav_lists'), '帳號清單');
  d.context.MemberWatchlists.storage.setItem('glacier_fav_open', '0'); d.tick(650);
  assert.equal(d.posts.at(-1).prefs.glacier_fav_open, '0');
});
