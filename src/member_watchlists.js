// 官網會員清單。裝置舊清單不會自動歸給下一位登入的人。
var MemberWatchlists = (function () {
  'use strict';
  if (window.parent === window) return null;
  var parents = ['https://www.glaciercapital.com.tw', 'https://glaciercapital.com.tw'];
  var ls = null, proto = Storage.prototype;
  try { ls = window.localStorage; } catch (_) {}
  var get = proto.getItem, set = proto.setItem, remove = proto.removeItem;
  var matches = function (k) { return /^glacier_fav(?:_lists|_open|_sort|_rn|_obs)?$/.test(k); };
  var legacy = {}, prefs = {}, owner = '', revision = 0, from = '', ready = false;
  var pending = null, dirty = false, conflict = null, timer, timeout;
  var state = '正在讀取帳號清單';
  ['glacier_fav', 'glacier_fav_lists', 'glacier_fav_open', 'glacier_fav_sort', 'glacier_fav_rn', 'glacier_fav_obs'].forEach(function (k) {
    try { var v = ls && get.call(ls, k); if (v != null) legacy[k] = v; } catch (_) {}
  });
  function id() { return 'wl-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2); }
  function copy(o) { return JSON.parse(JSON.stringify(o)); }
  function cache() {
    if (!owner || !ls) return;
    try { set.call(ls, 'zff-watchlists:' + owner, JSON.stringify({revision: revision, prefs: prefs, dirty: dirty})); } catch (_) {}
  }
  function repaint() {
    if (typeof view !== 'undefined' && view === 'fav' && typeof renderFav === 'function') renderFav();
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
    if (!ready || conflict) return;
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
      if (!ready) throw new Error('帳號清單尚未載入');
      prefs[k] = String(v); changed(); return;
    }
    return set.call(this, k, v);
  };
  proto.removeItem = function (k) {
    if (this === ls && matches(k)) {
      if (!ready) throw new Error('帳號清單尚未載入');
      delete prefs[k]; changed(); return;
    }
    return remove.call(this, k);
  };
  function adopt(doc) {
    prefs = copy(doc.prefs || {}); revision = doc.revision; dirty = false; pending = null; conflict = null;
    if (typeof favSort !== 'undefined') { try { favSort = JSON.parse(prefs.glacier_fav_sort || 'null') || {k: '', d: -1}; } catch (_) {} }
    if (typeof FAV_RN !== 'undefined') FAV_RN = +prefs.glacier_fav_rn || 20;
    cache(); status('已儲存至帳號'); repaint();
  }
  window.addEventListener('message', function (ev) {
    var d = ev.data;
    if (ev.source !== window.parent || parents.indexOf(ev.origin) < 0 || !d || d.channel !== 'zff-watchlists-v1') return;
    from = ev.origin;
    if (d.status === 401 || d.status === 403) {
      cache(); clearTimeout(timer); clearTimeout(timeout);
      ready = false; prefs = {}; pending = null; dirty = false; conflict = null;
      status('請重新登入官網後整理頁面'); repaint(); return;
    }
    if (d.status !== 200 && d.status !== 409) {
      status('連線暫時中斷，將自動重試');
      clearTimeout(timer); timer = setTimeout(pending ? flush : load, 5000); return;
    }
    var doc = d.doc;
    if (!doc || typeof doc.owner !== 'string' || !Number.isInteger(doc.revision) || !doc.prefs || typeof doc.prefs !== 'object') return;
    if (owner && owner !== doc.owner) {
      ready = false; prefs = {}; owner = ''; pending = null; dirty = false; conflict = null;
    }
    if (ready && doc.owner === owner && doc.revision < revision) return;
    if (!ready) {
      owner = doc.owner; ready = true;
      var saved;
      try { saved = ls && JSON.parse(get.call(ls, 'zff-watchlists:' + owner)); } catch (_) {}
      adopt(doc);
      if (saved && saved.dirty && saved.prefs) {
        prefs = saved.prefs; dirty = true;
        if (saved.revision !== revision && JSON.stringify(saved.prefs) !== JSON.stringify(doc.prefs)) {
          conflict = doc; status('其他裝置已有更新');
        } else { status('正在補存這台的變更'); timer = setTimeout(flush, 50); }
        cache(); repaint();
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
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-member-watchlists]'); if (!b) return;
    var action = b.getAttribute('data-member-watchlists');
    if (action === 'retry') { if (ready) flush(); else load(); }
    if (action === 'import' && ready && confirm('將這台裝置原有的自選清單匯入目前登入的帳號？')) {
      var old = legacy.glacier_fav_lists;
      if (!old && legacy.glacier_fav) {
        try { old = JSON.stringify({cur: 0, lists: [{n: '裝置清單', ids: JSON.parse(legacy.glacier_fav)}]}); } catch (_) { return; }
      }
      if (old) { prefs.glacier_fav_lists = prefFavMerge(prefs.glacier_fav_lists, old); changed(); repaint(); }
    }
    if (action === 'remote' && conflict && confirm('改用帳號最新清單？這台尚未儲存的版本會保留在此裝置的備份。')) {
      try { if (ls) set.call(ls, 'zff-watchlists-backup:' + owner, JSON.stringify(prefs)); } catch (_) { return; }
      adopt(conflict);
    }
    if (action === 'local' && conflict && confirm('以這台的清單取代帳號目前版本？')) {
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
        if (!ready) throw new Error('帳號清單尚未載入');
        prefs[k] = String(v); changed();
      }
    },
    ready: function () { return ready; },
    controls: function () {
      return '<div class="favsync" style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:12px 0">' +
        '<span id="member-watchlist-state" role="status">' + state + '</span>' +
        (ready && (legacy.glacier_fav_lists || legacy.glacier_fav) ? '<button data-member-watchlists="import">匯入這台裝置的清單</button>' : '') +
        (conflict ? '<button data-member-watchlists="remote">使用帳號最新清單</button><button data-member-watchlists="local">保留這台的清單</button>' : '<button data-member-watchlists="retry">重新同步</button>') + '</div>';
    }
  };
})();
