// 只替實際嵌入的資訊系統傳遞會員清單；不接受來自其他視窗的訊息。
(function () {
  'use strict';
  var origin = 'https://zf-flow-company-embed.pages.dev';
  var cfg = window.ZFF_WATCHLIST_CONFIG;
  var queue = Promise.resolve();
  window.addEventListener('message', function (ev) {
    if (ev.origin !== origin || !ev.data || ev.data.channel !== 'zff-watchlists-v1') return;
    var frame = Array.from(document.querySelectorAll('iframe')).find(function (f) {
      try { return new URL(f.src).origin === origin && f.contentWindow === ev.source; } catch (_) { return false; }
    });
    if (!frame) return;
    var d = ev.data;
    if (d.action !== 'load' && d.action !== 'save') return;
    queue = queue.catch(function () {}).then(function () {
      var options = {credentials: 'same-origin', cache: 'no-store', headers: {'X-WP-Nonce': cfg.nonce}};
      if (d.action === 'save') {
        options.method = 'POST';
        options.headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify({revision: d.revision, request: d.request, prefs: d.prefs});
        options.keepalive = options.body.length < 50000;
      }
      return fetch(cfg.url, options).then(function (r) {
        return r.json().then(function (body) {
          ev.source.postMessage({channel: 'zff-watchlists-v1', request: d.request, status: r.status, doc: body}, origin);
        });
      }).catch(function () {
        ev.source.postMessage({channel: 'zff-watchlists-v1', request: d.request, status: 503}, origin);
      });
    });
  });
})();
