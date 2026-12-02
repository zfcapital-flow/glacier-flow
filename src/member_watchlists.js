// 官網會員設定。裝置舊資料不會自動歸給下一位登入的人。
// 2026-12-02 使用者：自選清單以外，畫線、指標篩選的我的條件、各種顯示設定也都跟著官網帳號。
//   私人資料（自選清單、畫線、我的條件）：帳號確認前不顯示、不能改；確認後立刻換成帳號那份。
//   顯示設定（K 線樣式、分頁開合等）：開頁時先用這台上次登入那位的快取，帳號確認後若是別人就丟掉；
//   別台改過的顯示設定，下次打開才套用（很多設定在開頁時就讀進來了）。
var MemberWatchlists = (function () {
  'use strict';
  if (window.parent === window) return null;
  var parents = ['https://www.glaciercapital.com.tw', 'https://glaciercapital.com.tw'];
  var ls = null, proto = Storage.prototype;
  try { ls = window.localStorage; } catch (_) {}
  var get = proto.getItem, set = proto.setItem, remove = proto.removeItem;
  var SKIP = /^glacier_(picks|rt_|custom_groups|sync_|kd_)/;   // 共用資料暫存、盤中提醒紀錄、同步記號、K 線資料快取：不跟帳號
  var matches = function (k) { return typeof k === 'string' && /^glacier_[0-9A-Za-z_.:-]{1,80}$/.test(k) && !SKIP.test(k); };
  var PRIV = /^glacier_(fav(?:_lists|_open|_sort|_rn|_obs)?|lines|zp2?_mine)$/;
  var priv = function (k) { return PRIV.test(k); };
  var LAST = 'zff-watchlists-last';
  var legacy = {}, prefs = {}, owner = '', revision = 0, from = '', ready = false;
  var pending = null, dirty = false, conflict = null, timer, timeout, early = {}, last = '', stopped = false;
  var state = '正在讀取帳號設定';
  try {
    if (ls) for (var i = 0; i < ls.length; i++) { var k0 = ls.key(i); if (matches(k0)) legacy[k0] = get.call(ls, k0); }
  } catch (_) {}
  // 開頁先帶這台上次登入那位的顯示設定（私人資料不帶，等帳號確認）
  try {
    last = (ls && get.call(ls, LAST)) || '';
    var c0 = last && JSON.parse(get.call(ls, 'zff-watchlists:' + last) || 'null');
    if (c0 && c0.prefs) Object.keys(c0.prefs).forEach(function (k) { if (matches(k) && !priv(k)) prefs[k] = c0.prefs[k]; });
  } catch (_) {}
  function id() { return 'wl-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2); }
  function copy(o) { return JSON.parse(JSON.stringify(o)); }
  function cache() {
    if (!owner || !ls) return;
    try { set.call(ls, 'zff-watchlists:' + owner, JSON.stringify({revision: revision, prefs: prefs, dirty: dirty})); set.call(ls, LAST, owner); } catch (_) {}
  }
  function repaint() {
    if (typeof view === 'undefined') return;
    try {
      if (view === 'fav' && typeof renderFav === 'function') renderFav();
      else if ((view === 'pick' || view === 'pick2') && typeof renderPick === 'function') renderPick();
      else if (view === 'rot' && typeof renderRot === 'function') renderRot();
    } catch (_) {}
  }
  // 帳號那份換進來之後，開頁時就讀進變數的私人資料要跟著換
  function refresh() {
    try { if (typeof favSort !== 'undefined') favSort = JSON.parse(prefs.glacier_fav_sort || 'null') || {k: '', d: -1}; } catch (_) {}
    if (typeof FAV_RN !== 'undefined') FAV_RN = [1, 5, 10, 20].indexOf(+prefs.glacier_fav_rn) >= 0 ? +prefs.glacier_fav_rn : 20;
    if (typeof UL_MY !== 'undefined') { var ul = {}; try { ul = JSON.parse(prefs.glacier_lines || '{}') || {}; } catch (_) {} UL_MY = ul; }
    [['ZP1', 'glacier_zp_mine'], ['ZP2', 'glacier_zp2_mine']].forEach(function (z) {
      try {
        var Z = window[z[0]]; if (!Z) return;
        var m = JSON.parse(prefs[z[1]] || 'null') || {cur: 0, lists: []};
        if (typeof zpMigrate === 'function') (m.lists || []).forEach(function (L) { zpMigrate(L.c || []); });
        Z.mine = m;
      } catch (_) {}
    });
  }
  function status(s) {
    state = s;
    var el = document.getElementById('member-watchlist-state');
    if (el) el.textContent = s;
  }
  function send(d) {
    d.channel = 'zff-watchlists-v1';
    if (from) window.parent.postMessage(d, from);
    else parents.forEach(function (origin) { window.parent.postMessage(d, origin); });
  }
  function load() { send({action: 'load', request: id()}); }
  function flush() {
    clearTimeout(timer);
    if (!ready || conflict || stopped) return;
    if (!pending && dirty) pending = {action: 'save', request: id(), revision: revision, prefs: copy(prefs)};
    if (!pending) return;
    status('正在儲存');
    send(pending);
    clearTimeout(timeout);
    timeout = setTimeout(function () { status('等待連線，將自動重試'); timer = setTimeout(flush, 5000); }, 12000);
  }
  function changed() {
    dirty = true; cache(); status('尚有變更待儲存');
    if (!pending) { clearTimeout(timer); timer = setTimeout(flush, 650); }
  }
  proto.getItem = function (k) {
    if (this === ls && matches(k)) return Object.prototype.hasOwnProperty.call(prefs, k) ? prefs[k] : null;
    return get.call(this, k);
  };
  proto.setItem = function (k, v) {
    if (this === ls && matches(k)) {
      if (!ready) {
        if (priv(k)) throw new Error('帳號設定尚未載入');
        prefs[k] = early[k] = String(v); return;
      }
      prefs[k] = String(v); changed(); return;
    }
    return set.call(this, k, v);
  };
  proto.removeItem = function (k) {
    if (this === ls && matches(k)) {
      if (!ready) {
        if (priv(k)) throw new Error('帳號設定尚未載入');
        delete prefs[k]; early[k] = null; return;
      }
      delete prefs[k]; changed(); return;
    }
    return remove.call(this, k);
  };
  function adopt(doc) {
    prefs = copy(doc.prefs || {}); revision = doc.revision; dirty = false; pending = null; conflict = null;
    refresh(); cache(); status('已儲存至帳號'); repaint();
  }
  window.addEventListener('message', function (ev) {
    var d = ev.data;
    if (ev.source !== window.parent || parents.indexOf(ev.origin) < 0 || !d || d.channel !== 'zff-watchlists-v1') return;
    from = ev.origin;
    if (d.status === 401 || d.status === 403) {
      cache(); clearTimeout(timer); clearTimeout(timeout);
      ready = false; prefs = {}; pending = null; dirty = false; conflict = null; early = {};
      refresh(); status('請重新登入官網後整理頁面'); repaint(); return;
    }
    if (d.status === 400 || d.status === 413) {
      clearTimeout(timer); clearTimeout(timeout); pending = null; stopped = true;
      status(d.status === 413 ? '設定內容太多，無法存到帳號' : '設定格式不正確，無法存到帳號'); return;
    }
    if (d.status !== 200 && d.status !== 409) {
      status('連線暫時中斷，將自動重試');
      clearTimeout(timer); timer = setTimeout(pending ? flush : load, 5000); return;
    }
    var doc = d.doc;
    if (!doc || typeof doc.owner !== 'string' || !Number.isInteger(doc.revision) || !doc.prefs || typeof doc.prefs !== 'object') return;
    if (owner && owner !== doc.owner) {
      ready = false; prefs = {}; owner = ''; pending = null; dirty = false; conflict = null; early = {};
    }
    if (ready && doc.owner === owner && doc.revision < revision) return;
    if (!ready) {
      var keepEarly = doc.owner === last ? early : {};
      early = {};
      owner = doc.owner; ready = true;
      var saved;
      try { saved = ls && JSON.parse(get.call(ls, 'zff-watchlists:' + owner)); } catch (_) {}
      adopt(doc);
      if (saved && saved.dirty && saved.prefs) {
        prefs = saved.prefs; dirty = true;
        if (saved.revision !== revision && JSON.stringify(saved.prefs) !== JSON.stringify(doc.prefs)) {
          conflict = doc; status('其他裝置已有更新');
        } else { status('正在補存這台的變更'); timer = setTimeout(flush, 50); }
        refresh(); cache(); repaint();
      }
      // 這台原本的顯示設定，帳號裡還沒有的就帶上去（只限顯示設定；自選清單、畫線、我的條件要按「匯入這台裝置的資料」）
      Object.keys(legacy).forEach(function (k) { if (!priv(k) && k !== 'glacier_fav' && !(k in prefs) && !(k in keepEarly)) keepEarly[k] = legacy[k]; });
      // 帳號確認前在這台改的顯示設定（同一位才算）
      var ek = Object.keys(keepEarly);
      if (ek.length) {
        ek.forEach(function (k) { if (keepEarly[k] == null) delete prefs[k]; else prefs[k] = keepEarly[k]; });
        changed();
      }
      return;
    }
    if (pending && d.request === pending.request) {
      clearTimeout(timeout); clearTimeout(timer);
      if (d.status === 409) {
        conflict = doc; pending = null; status('其他裝置已有更新'); cache(); repaint(); return;
      }
      revision = doc.revision;
      dirty = JSON.stringify(prefs) !== JSON.stringify(pending.prefs);
      pending = null; cache(); status(dirty ? '尚有變更待儲存' : '已儲存至帳號');
      if (dirty) timer = setTimeout(flush, 50);
      return;
    }
    if (!dirty && !pending && !conflict) adopt(doc);
  });
  // 匯入這台裝置原本的資料：自選清單合併、畫線補上帳號沒有的個股、我的條件補上沒有的組、其他設定只補帳號沒有的
  function importLegacy() {
    var n = 0;
    var old = legacy.glacier_fav_lists;
    if (!old && legacy.glacier_fav) {
      try { old = JSON.stringify({cur: 0, lists: [{n: '裝置清單', ids: JSON.parse(legacy.glacier_fav)}]}); } catch (_) { old = null; }
    }
    if (old && typeof prefFavMerge === 'function') { prefs.glacier_fav_lists = prefFavMerge(prefs.glacier_fav_lists, old); n++; }
    if (legacy.glacier_lines) {
      try {
        var a = JSON.parse(prefs.glacier_lines || '{}') || {}, b = JSON.parse(legacy.glacier_lines) || {};
        Object.keys(b).forEach(function (s) { if (!(a[s] && a[s].length) && b[s] && b[s].length) { a[s] = b[s]; n++; } });
        prefs.glacier_lines = JSON.stringify(a);
      } catch (_) {}
    }
    ['glacier_zp_mine', 'glacier_zp2_mine'].forEach(function (k) {
      if (!legacy[k]) return;
      try {
        var a = JSON.parse(prefs[k] || 'null') || {cur: 0, lists: []}, b = JSON.parse(legacy[k]) || {lists: []};
        var seen = {}; (a.lists || []).forEach(function (L) { seen[JSON.stringify(L)] = 1; });
        (b.lists || []).forEach(function (L) { if (!seen[JSON.stringify(L)]) { a.lists.push(L); n++; } });
        prefs[k] = JSON.stringify(a);
      } catch (_) {}
    });
    Object.keys(legacy).forEach(function (k) { if (!priv(k) && k !== 'glacier_fav' && !(k in prefs)) { prefs[k] = legacy[k]; n++; } });
    if (n) { refresh(); changed(); repaint(); }
  }
  var hasLegacy = function () { return Object.keys(legacy).some(function (k) { return priv(k) || k === 'glacier_fav'; }); };
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-member-watchlists]'); if (!b) return;
    var action = b.getAttribute('data-member-watchlists');
    if (action === 'retry') { stopped = false; if (ready) flush(); else load(); }
    if (action === 'import' && ready && confirm('將這台裝置原有的自選清單、畫線、我的條件匯入目前登入的帳號？')) importLegacy();
    if (action === 'remote' && conflict && confirm('改用帳號最新的設定？這台尚未儲存的版本會保留在此裝置的備份。')) {
      try { if (ls) set.call(ls, 'zff-watchlists-backup:' + owner, JSON.stringify(prefs)); } catch (_) { return; }
      adopt(conflict);
    }
    if (action === 'local' && conflict && confirm('以這台的設定取代帳號目前版本？')) {
      revision = conflict.revision; conflict = null; pending = null; dirty = true; cache(); flush(); repaint();
    }
  });
  window.addEventListener('online', function () { if (ready) flush(); else load(); });
  window.addEventListener('focus', function () { if (!dirty && !pending) load(); });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') flush(); else if (!dirty && !pending) load();
  });
  window.addEventListener('pagehide', flush);
  var hello = setInterval(function () { if (ready) clearInterval(hello); else load(); }, 4000);
  setTimeout(load, 0);
  return {
    storage: {
      getItem: function (k) { return Object.prototype.hasOwnProperty.call(prefs, k) ? prefs[k] : null; },
      setItem: function (k, v) {
        if (!ready) throw new Error('帳號設定尚未載入');
        prefs[k] = String(v); changed();
      }
    },
    ready: function () { return ready; },
    controls: function () {
      return '<div class="favsync" style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:12px 0">' +
        '<span id="member-watchlist-state" role="status">' + state + '</span>' +
        (ready && hasLegacy() ? '<button data-member-watchlists="import">匯入這台裝置的資料</button>' : '') +
        (conflict ? '<button data-member-watchlists="remote">使用帳號最新設定</button><button data-member-watchlists="local">保留這台的設定</button>' : '<button data-member-watchlists="retry">重新同步</button>') + '</div>';
    }
  };
})();
