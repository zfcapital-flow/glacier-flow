/* 個股面板：短期（法人資金）＋ 中期（集保籌碼）
   兩層資料的頻率不同，面板上各自標明資料日：
     短期 = Tide 法人買賣超，日更
     中期 = 集保股權分散，週更（每週五結算）
   由 PANEL.open(id) 開啟；資料由 PANEL.bind() 注入。
*/
var PANEL = (function(){

  var byId = {}, day = null, ctx = {};

  function bind(o){ byId = o.byId || {}; day = o.day || {}; ctx = o; }

  function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  var DASH = '—';
  function n(v,d){ if(v==null) return DASH; d=(d==null?1:d); return (v>0?'+':'')+v.toFixed(d); }
  function plain(v,d){ if(v==null) return DASH; return v.toFixed(d==null?1:d); }
  function cm(v){ if(v==null) return DASH; return Math.round(v).toLocaleString(); }
  function sgn(v){ return v==null ? 'zero' : v>0 ? ctx.UP : v<0 ? ctx.DN : 'zero'; }

  // 金額單位自動切換。
  // 小型股用億當單位會把資訊壓掉：德淵（4720）成交金額 0.7 億、
  // 法人當日買賣超 0.04 億、投信「0.00 億」——0.00 可能是 0 也可能是 49 萬，
  // 兩位小數下完全分不出來。|值| < 1 億就改用萬。
  // **以每一個數字各自判斷**，不是整個面板統一：
  // 面板是「標籤＋數值」的排版，單位就寫在數字旁邊，不會誤讀；
  // 而表格要跨列比較，混用單位反而難讀，所以表格維持一律用億。
  var YI_MIN = 1;
  function amtUnit(v){ return (v != null && Math.abs(v) < YI_MIN) ? '萬' : '億'; }
  function amtVal(v, u){ return v == null ? null : (u === '萬' ? v * 10000 : v); }
  // 萬**不能一律取整數**：小型股的單日買賣超可能只有幾千元（0.3 萬），
  // 取整會全部變成「0 萬」——有柱子卻顯示 0，比用億還糟。
  // 依數量級決定小數位，保證看得到三位有效數字。
  function amtDec(x){
    x = Math.abs(x);
    return x >= 100 ? 0 : x >= 10 ? 1 : 2;
  }
  function fmtAmt(x, u){
    return u === '萬' ? x.toLocaleString('en-US', {minimumFractionDigits: amtDec(x),
                                                   maximumFractionDigits: amtDec(x)})
                      : x.toFixed(2);
  }
  // 有號、帶單位
  function amtN(v){
    if (v == null) return DASH + ' 億';
    var u = amtUnit(v), x = amtVal(v, u);
    return (x > 0 ? '+' : '') + fmtAmt(x, u) + ' ' + u;
  }
  // 無號（成交金額那種）
  function amtP(v){
    if (v == null) return DASH + ' 億';
    var u = amtUnit(v), x = amtVal(v, u);
    return (u === '萬' ? fmtAmt(x, u) : x.toFixed(1)) + ' ' + u;
  }

  function hint(html){
    // 欄位底下的一行白話。給那種「名字看起來很直觀、其實容易誤讀」的指標用——
    // 正因為看起來直觀，沒有人會想到要去查，所以必須主動寫在旁邊。
    return '<div class="phint">'+html+'</div>';
  }


  function row(label, value, note){
    return '<div class="prow"><span class="pk">'+label+'</span>'+
           '<span class="pv">'+value+(note ? ' <i class="pn">'+note+'</i>' : '')+'</span></div>';
  }

  /* 迷你走勢圖。series 為「新 -> 舊」，畫之前反轉成「舊 -> 新」。
     goodUp: true 表示數值上升是好事（大戶比例）；false 表示下降才是好事（股東人數）。
     顏色直接編碼語意，不是照數字正負上色。 */
  // ── 每日法人資金圖 ────────────────────────────────────────
  // 刻意不沿用 mini()：那支是為集保週資料寫的，用 lo..hi 縮放、沒有零軸。
  // 買賣超會跨越零，而「今天是買超還是賣超」正是這張圖唯一要回答的事，
  // 零軸壓掉等於把重點拿掉，所以另寫一支強制把 0 畫進值域。
  //   mode 'bar'  每日買賣超：逐日紅綠柱，看得出進出節奏
  //   mode 'line' 累計淨額：柱狀看不出「整體到底在進還是在出」，累計線才看得出
  // 每日資金圖的顯示範圍。0 = 全部；其餘為天數。
  // 放在模組層而非 open() 內，這樣用 ◀▶ 換日期時使用者選的範圍會保留。
  var _flowRange = 0, _flow = null;

  // 面板裡的圖用「面板實際寬度」當畫布寬（2026-10-26 使用者：每日資金圖右邊留一大片空白）。
  // 原本固定 540 寬再等比放大到 1300 多 px，右側刻度區和字都被放大 2.5 倍，看起來是一大塊空白。
  // 只在面板開著時生效；板塊展開等其他地方仍用 540（那邊的容器寬度不同）。
  var _pw = null;
  function plotW(){
    // 先在 #pmodal 裡放一個看不見、跟面板同樣式的探針量內容寬度（含捲軸），量不到才用視窗寬度估
    // （2026-10-27：只靠 innerWidth 估會差到兩成，畫布比實際寬、整張圖被縮小，字變得很小）
    var m = document.getElementById('pmodal');
    if (m){
      m.insertAdjacentHTML('beforeend', '<div class="pbg" id="pwprobe" style="visibility:hidden;overflow-y:scroll;z-index:-1"><div class="pcard"><div id="pwprobein"></div></div></div>');
      var pr = document.getElementById('pwprobe'), w0 = document.getElementById('pwprobein').clientWidth;
      pr.parentNode.removeChild(pr);
      if (w0 > 200) return Math.round(w0);
    }
    var iw = window.innerWidth || 1200;
    var card = Math.min(iw - 50, 1440), pad = iw <= 640 ? 36 : iw <= 900 ? 56 : 112;   // 50＝外框左右留白 32＋捲軸
    return Math.max(300, Math.round(card - pad));
  }
  function flowBoxHTML(){
    if (!_flow) return '';
    if (_pw) return flowZoomHTML();     // 個股面板：新版（可縮放的雙軸圖）
    return flowBox(_flow.vals, _flow.dates, _flowRange, 'fbtn', '每日資金', '法人每日買賣超');
  }

  // 每日資金圖（柱狀＋累計線＋區間按鈕）。
  // 原本寫死在個股面板裡，板塊展開也要用同一套——同一個畫面裡兩張長得一樣的圖
  // 行為卻不同，使用者會以為其中一張壞了。btnClass 讓兩邊的按鈕各綁各的，不互相觸發。
  function flowBox(vals, dates, range, btnClass, title, label){
    if (!vals || vals.length < 2) return '';
    var n = range > 0 ? Math.min(range, dates.length) : dates.length;
    var d = dates.slice(-n), v = vals.slice(-n);
    // 資料不連續就不畫累計線。Tide 版只有稀疏快照（例如 9/04 直接跳到 9/21），
    // 累計線會把不相鄰的點連起來，在視覺上製造不存在的連續性——中間三週法人
    // 就算大買也看不出來，而線還是畫得很順。柱狀圖沒這問題（缺的日子就是沒柱子）。
    // 門檻 7 天：正常連假最多跳 5 天（週五到下週三），超過必然是缺資料。
    var sparse = false;
    for (var q = 1; q < d.length; q++){
      if ((new Date(d[q]) - new Date(d[q-1])) / 86400000 > 7){ sparse = true; break; }
    }
    // 累計淨額在**所選區間內**重新累加，不是沿用全期的累計值。
    // 否則切到「近 20 日」會看到一條高高的平台（那是前面幾十天累積下來的），
    // 完全看不出這 20 天到底是淨流入還是淨流出。
    var c = [], acc = 0, seen = false;
    v.forEach(function (y){
      if (y != null){ acc += y; seen = true; }
      c.push(seen ? acc : null);
    });
    function btn(r, txt){
      return '<button class="' + btnClass + (range === r ? ' on' : '') + '" data-r="' + r + '">' + txt + '</button>';
    }
    // btnClass 傳 null＝不要自己的區間按鈕。
    // 板塊展開區把按鈕提到最上面統一控制三張圖，這裡再放一組會變成兩個控制同一件事。
    var ctl = btnClass
      ? '<span class="fbtns">' + btn(0, '全部') + btn(60, '60 日') + btn(20, '20 日') + '</span>'
      : '';
    // 個股面板（_pw 有值）改用跟集保／月營收同一套：上面大數字、下面有刻度與日期、滑上去跳浮動框（2026-10-27 使用者）。
    // 板塊展開那邊的容器寬度不同，維持舊圖。
    return '<div class="psub">' + esc(title) + ctl + '</div>' +
      flowChart(v, d, label, '最新一日', 'bar') +
      (sparse
        ? '<div class="pnote">這份資料的日期不連續（缺了中間的交易日），' +
          '累計淨額會把不相鄰的點連成一條線、造成假的連續感，所以不顯示。' +
          '自建版有完整每日資料，那邊看得到。</div>'
        : flowChart(c, d, '法人累計淨額', (range ? '近 ' + n + ' 日累計' : '區間累計'), 'line'));
  }

  // 每日資金（個股面板新版，2026-10-27 使用者）：跟月營收同一種雙軸圖——柱子＝每日法人買賣超（左軸）、
  // 橘線＝累計淨額（右軸，從畫面最左邊那天開始加）；預設看近 2 個月，可以像 K 棒一樣滾輪縮放、拖曳左右移動。
  // _fz＝目前畫面範圍 {n: 顯示幾天, end: 最後一天的索引+1}（索引對 _flow.dates）。
  // 2026-12-17 apan：法人、外資買賣超只看最近三個月（FZ_CAP＝60 個交易日），區間 1／2／3 個月；外資那張有自己的區間（_fzF）。
  var _fz = null, _fzF = null, FZ_DEF = 40, FZ_MIN = 10, FZ_CAP = 60, FZ_PL = 66, FZ_PR = 66;
  function fzUnit(arr){
    var mx = Math.max.apply(null, arr.filter(function(x){ return x != null; }).map(Math.abs).concat([0]));
    return mx >= YI_MIN ? ['億', 1] : mx >= 0.0001 ? ['萬', 10000] : ['元', 1e8];
  }
  function fzLab(y, U, st){
    var dec = 0, z = st * U[1];
    while (dec < 4 && Math.abs(z * Math.pow(10, dec) - Math.round(z * Math.pow(10, dec))) > 1e-6) dec++;
    return (y * U[1]).toLocaleString('en-US', {minimumFractionDigits: dec, maximumFractionDigits: dec}) + U[0];
  }
  // 法人買賣區的單位（2026-12-04 使用者：對外也要億張切換）。'y'＝億（預設）、'z'＝張，記在這台瀏覽器的 glacier_instu
  function instU(){ try { return localStorage.getItem('glacier_instu') === 'z' ? 'z' : 'y'; } catch (e) { return 'y'; } }
  // 張數：有號、千分位
  function lotsN(x){ return x == null ? '— 張' : (x > 0 ? '+' : '') + Math.round(x).toLocaleString('en-US') + ' 張'; }
  function lotsUnit(arr){
    var mx = Math.max.apply(null, arr.filter(function(x){ return x != null; }).map(Math.abs).concat([0]));
    return mx >= 10000 ? ['萬', 1e-4] : ['', 1];
  }
  // 這一串有沒有任何一天不是 0／沒資料（投信從沒買賣過的股票，畫一張平線沒有意義 → 整段都沒有就不畫、不列）
  function anyNZ(a){ return (a || []).some(function(x){ return x != null && Math.abs(x) > 1e-9; }); }
  // 一張雙軸圖：柱子＝每日買賣超（左軸）、橘線＝畫面區間累計（右軸），兩個軸的 0 在同一條線上。
  // v、d＝畫面範圍內的資料與日期；o＝{H 高度, sparse, name 浮動框標籤, unit(arr) 刻度單位, val(x) 數字文字}
  // 2026-12-04 從對內版搬來：合計圖和外資、投信分圖共用同一套畫法與縮放（單位都是億）。
  function fzDraw(v, d, o){
    var n = d.length, k, sparse = o.sparse;
    var c = [], acc = 0, seen = false;
    v.forEach(function(y){ if (y != null){ acc += y; seen = true; } c.push(seen ? acc : null); });
    var tot = null;
    for (k = c.length - 1; k >= 0; k--) if (c[k] != null){ tot = c[k]; break; }
    var W = _pw, H = o.H, PL = FZ_PL, PR = FZ_PR, PT = 44, PB = 30;   // PT 留給累計線尾巴的對話框
    var slot = (W - PL - PR) / n, X = function(k){ return PL + (k + .5) * slot; };
    var okv = v.filter(function(x){ return x != null; }), okc = sparse ? [] : c.filter(function(x){ return x != null; });
    var rng = function(a){ return [Math.max(0, Math.max.apply(null, a.concat([0]))), Math.max(0, -Math.min.apply(null, a.concat([0])))]; };
    var r1 = rng(okv), r2 = rng(okc);
    var share = function(r){ return r[0] + r[1] > 0 ? [r[0] / (r[0] + r[1]), r[1] / (r[0] + r[1])] : [0, 0]; };
    var s1 = share(r1), s2 = share(r2);
    var up = Math.max(s1[0], s2[0]), dn = Math.max(s1[1], s2[1]);
    if (!(up + dn > 0)){ up = 1; dn = 0; }
    var span = function(r){ var z = Math.max(up ? r[0] / up : 0, dn ? r[1] / dn : 0) * 1.1 || 1; return [-z * dn, z * up]; };
    var A1 = span(r1), A2 = span(r2);
    var Yf = function(A){ return function(y){ return PT + (A[1] - y) / (A[1] - A[0]) * (H - PT - PB); }; };
    var Y1 = Yf(A1), Y2 = Yf(A2), y0 = Y1(0);
    var U1 = o.unit(okv), U2 = o.unit(okc), st1 = niceTicks(A1[0], A1[1], 4)[2], st2 = niceTicks(A2[0], A2[1], 4)[2];
    var g = '', y;
    for (y = Math.ceil(A1[0] / st1) * st1; y <= A1[1] + 1e-9; y += st1){
      var z = Math.abs(y) < st1 / 1e6 ? 0 : y;
      g += '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + Y1(z).toFixed(1) + '" y2="' + Y1(z).toFixed(1) + '" class="ryg' + (z === 0 ? ' z0' : '') + '"/>' +
           '<text x="' + (PL - 8) + '" y="' + (Y1(z) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + fzLab(z, U1, st1) + '</text>';
    }
    if (!sparse) for (y = Math.ceil(A2[0] / st2) * st2; y <= A2[1] + 1e-9; y += st2){
      var z2 = Math.abs(y) < st2 / 1e6 ? 0 : y;
      g += '<text x="' + (W - PR + 8) + '" y="' + (Y2(z2) + 4).toFixed(1) + '" class="rya rvr">' + fzLab(z2, U2, st2) + '</text>';
    }
    var stepx = axStep(n, W - PL - PR);
    for (k = 0; k < n; k += stepx)
      if (n - 1 - k >= stepx * 0.8) g += '<text x="' + X(k).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + mmdd(d[k]) + '</text>';
    g += '<text x="' + X(n - 1).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + mmdd(d[n - 1]) + '</text>';
    var cur = d.indexOf(ctx.date);
    if (cur >= 0) g += '<line x1="' + X(cur).toFixed(1) + '" x2="' + X(cur).toFixed(1) + '" y1="' + PT + '" y2="' + (H - PB) + '" class="mcur" stroke-dasharray="4 3"/>';
    var bw = Math.max(1.5, slot * .62);
    v.forEach(function(y, k){
      if (y == null) return;
      var yy = Y1(y);
      g += '<rect class="fbar hcpt ' + (y >= 0 ? 'fpos' : 'fneg') + '" data-k="' + k + '" x="' + (X(k) - bw / 2).toFixed(1) + '" y="' + Math.min(yy, y0).toFixed(1) +
           '" width="' + bw.toFixed(1) + '" height="' + Math.max(1, Math.abs(yy - y0)).toFixed(1) + '" rx="' + Math.min(3, bw / 4).toFixed(1) + '"/>';
    });
    if (!sparse){
      var P = [], ks = [];
      c.forEach(function(y, k){ if (y != null){ P.push([X(k), Y2(y)]); ks.push(k); } });
      g += '<path d="' + smoothD(P) + '" fill="none" stroke="#e8822d" stroke-width="2.6" stroke-linejoin="round"/>' +
        P.map(function(pt, j){
          return '<circle class="fzd hcpt' + (j === P.length - 1 ? ' last' : '') + '" data-k="' + ks[j] + '" cx="' + pt[0].toFixed(1) + '" cy="' + pt[1].toFixed(1) + '" r="4"/>';
        }).join('');
      // 2026-11-05 使用者設計稿：線尾標畫面區間累計（橘色對話框「+1,649 萬」）
      if (P.length && tot != null) g += rvCall(P[P.length - 1][0], P[P.length - 1][1] - 4, o.val(tot), W, PL, PR).replace('class="rvcall"', 'class="rvcall fzc"');
    }
    var tip = function(k){
      var em = function(x){ return '<em class="' + (x == null ? '' : x >= 0 ? 'up' : 'dn') + '">' + o.val(x) + '</em>'; };
      return '<div class="ryth">' + esc(d[k]) + (k === cur ? '<span>所看日期</span>' : '') + '</div>' +
             '<div><span>' + o.name + '</span>' + em(v[k]) + '</div>' + (sparse ? '' : '<div><span>畫面區間累計</span>' + em(c[k]) + '</div>');
    };
    return hcChart(W, H, PT, PB, v.map(function(y, k){ return X(k); }), g, tip);
  }
  // 區間視窗：n＝顯示幾天，end＝最後一天的索引+1，st＝第一天的索引（都相對於最近 FZ_CAP 天）
  function fzWin(cur, N){
    if (!cur) cur = {n: Math.min(FZ_DEF, N), end: N};
    var n = Math.max(Math.min(cur.n, N), Math.min(FZ_MIN, N));
    var end = Math.min(Math.max(cur.end, n), N);
    return {n: n, end: end, st: end - n};
  }
  function fzSparse(dd){
    for (var k = 1; k < dd.length; k++) if ((new Date(dd[k]) - new Date(dd[k - 1])) / 864e5 > 7) return true;
    return false;
  }
  // 1／2／3 個月按鈕；資料不到的那一格不列。attr＝data 屬性名（fz 或 fzf）
  function fzTabs(cur, N, attr){
    return [[20, '1 個月'], [40, '2 個月'], [60, '3 個月']].filter(function(t){ return t[0] <= N; })
      .map(function(t){
        var on = cur.end === N && cur.n === t[0];
        return '<button class="tdtab fzt' + (on ? ' on' : '') + '" data-' + attr + '="' + t[0] + '">' + t[1] + '</button>';
      }).join('');
  }
  function flowZoomHTML(){
    var Z = instU() === 'z';
    var NF = _flow.dates.length, B0 = Math.max(0, NF - FZ_CAP);   // 只畫最近三個月
    var V = (Z ? _flow.valsZ : _flow.vals).slice(B0), D = _flow.dates.slice(B0), N = D.length, k;
    var UNIT = Z ? lotsUnit : fzUnit, VAL = Z ? lotsN : function(x){ return x == null ? '—' : amtN(x); };
    var w = fzWin(_fz, N), wf = fzWin(_fzF, N);
    _fz = {n: w.n, end: w.end}; _fzF = {n: wf.n, end: wf.end};
    var st = w.st, end = w.end;
    var v = V.slice(st, end), d = D.slice(st, end);
    var sparse = fzSparse(d);

    // 區間按鈕（跟集保的切換鈕同一個樣子）：1／2／3 個月，不再有「全部」
    var head = '<div class="psub fzhead"><span class="fzbtns">' + fzTabs(_fz, N, 'fz') + '</span></div>';

    // 外資（有自己的區間按鈕，可拖曳、滾輪縮放）、投信（跟著上面合計圖的區間）各自用自己的刻度
    var di = D.indexOf(ctx.date);
    var subs = [['外資', Z ? _flow.fgZ : _flow.fg, true], ['投信', Z ? _flow.itZ : _flow.it, false]].map(function(s){
      var S = (s[1] || []).slice(B0);
      if (!anyNZ(S)) return '';        // 整段都沒買賣（或還沒有資料）：不畫（看整段不看畫面範圍，縮放時版面才不會一下有一下沒有）
      var W2 = s[2] ? wf : w, sd = D.slice(W2.st, W2.end), sv = S.slice(W2.st, W2.end);
      var sp = s[2] ? fzSparse(sd) : sparse;
      var today = di >= 0 ? S[di] : null;
      var tabs = s[2] ? '<span class="fzbtns">' + fzTabs(_fzF, N, 'fzf') + '</span>' : '';
      return '<div class="fzsubh"><b>' + s[0] + '買賣超</b><span>' + (di >= 0 ? esc(mmdd(D[di])) : '') + '</span>' +
               '<em class="' + (today == null || today === 0 ? 'zero' : today > 0 ? 'up' : 'down') + '">' + VAL(today) + '</em>' + tabs + '</div>' +
             '<div class="fzwrap' + (s[2] ? ' fzwrapF' : '') + '">' + fzDraw(sv, sd, {H: 240, sparse: sp, name: s[0] + '買賣超', unit: UNIT, val: VAL}) + '</div>';
    }).join('');
    var hasSub = !!subs;

    return head +
      '<div class="rylg"><span><i class="fzlb"></i>每日法人買賣超（左軸，紅買綠賣）</span>' +
        (sparse ? '' : '<span><i style="background:#e8822d"></i>累計淨額（右軸，從畫面最左邊那天開始加）</span>') + '</div>' +
      '<div class="fzwrap">' + fzDraw(v, d, {H: 320, sparse: sparse, name: '法人買賣超', unit: UNIT, val: VAL}) + '</div>' +
      subs +
      '<div class="fzhint">滾輪放大縮小、按住拖曳左右移動<button class="zreset" data-fzreset title="回到預設：近 2 個月、最新一天在最右邊">⟲ 復原</button></div>' +
      helpBox(['柱子＝外資＋投信＋自營商當天合計買賣超（看左軸）：紅＝買超、綠＝賣超。',
        '橘線＝從畫面最左邊那天開始，把每天的買賣超加起來（看右軸）。線往上＝這段期間法人淨買進，往下＝淨賣出。']
        .concat(hasSub ? ['下面兩張是外資、投信各自的每日買賣超（' + (Z ? '張' : '億') + '），各用自己的刻度；外資那張可以另外選 1～3 個月，投信跟著上面的區間。橘線一樣是畫面區間累計。標題列的「億｜張」可以切換單位。'] : [])
        .concat(['兩個軸的 0 在同一條線上；縮放或拖曳後，累計會從新的最左邊那天重新算。金色虛線＝目前所看的日期。']));
  }
  // 產業別法人買賣超趨勢（2026-12-17 Allen 需求）：跟個股頁同一種雙軸圖（每日柱狀＋累計線），區間 1／2／3 個月、全部。
  // 產業頁沒有個股面板，畫布寬由呼叫端量好傳進來（W），畫完立刻還原 _pw。
  function secTrendInner(vals, dates, W, range){
    // range：天數（0＝全部），或 {f, t}＝自訂起訖日（含頭含尾，2026-12-17 Allen：做案例要能選任意區間）
    var N = dates.length, cus = range && typeof range === 'object', d, v, k;
    if (cus){
      var a = 0, z = N - 1;
      for (k = 0; k < N; k++){ if (dates[k] >= range.f){ a = k; break; } a = N; }
      for (k = N - 1; k >= 0; k--){ if (dates[k] <= range.t){ z = k; break; } z = -1; }
      d = a <= z ? dates.slice(a, z + 1) : []; v = a <= z ? vals.slice(a, z + 1) : [];
    } else {
      var n = range > 0 ? Math.min(range, N) : N;
      d = dates.slice(-n); v = vals.slice(-n);
    }
    var sparse = fzSparse(d);
    var tabs = [[20, '1 個月'], [40, '2 個月'], [60, '3 個月']].filter(function(t){ return t[0] <= N; }).concat([[0, '全部']])
      .map(function(t){ return '<button type="button" class="tdtab fzt' + (!cus && range === t[0] ? ' on' : '') + '" data-sfr="' + t[0] + '">' + t[1] + '</button>'; }).join('');
    var f0 = cus ? range.f : (d[0] || dates[0]), t0 = cus ? range.t : (d[d.length - 1] || dates[N - 1]);
    var dts = '<span class="sfdt' + (cus ? ' on' : '') + '"><input type="date" class="sfdi" data-sfd="f" value="' + f0 + '" min="' + dates[0] + '" max="' + dates[N - 1] + '" title="起始日">' +
      '<i>～</i><input type="date" class="sfdi" data-sfd="t" value="' + t0 + '" min="' + dates[0] + '" max="' + dates[N - 1] + '" title="結束日"></span>';
    var pw0 = _pw, svg;
    _pw = Math.max(320, W);
    try { svg = d.length >= 2 ? fzDraw(v, d, {H: 300, sparse: sparse, name: '法人買賣超', unit: fzUnit, val: function(x){ return x == null ? '—' : amtN(x); }}) : '<div class="pnote">這段期間少於兩個交易日，畫不出走勢圖。</div>'; }
    finally { _pw = pw0; }
    return '<div class="sfhd"><span class="fzbtns">' + tabs + '</span>' + dts + '</div>' +
      '<div class="rylg"><span><i class="fzlb"></i>每日法人買賣超（左軸，紅買綠賣）</span>' +
        (sparse ? '' : '<span><i style="background:#e8822d"></i>累計淨額（右軸，從畫面最左邊那天開始加）</span>') + '</div>' +
      '<div class="fzwrap sfwrap">' + svg + '</div>';
  }
  // 把 box 內的 .sftr 佔位畫成圖；name→{dates, vals} 由 get(name) 提供。切區間只重畫圖，不動整頁。
  function secTrendMount(root, get, ranges){
    [].forEach.call((root || document).querySelectorAll('.sftr[data-sn]'), function(el){
      var nm = el.getAttribute('data-sn'), body = el.querySelector('.sftrb'), S = get(nm);
      if (!body || !S || !S.vals || S.vals.filter(function(x){ return x != null; }).length < 2){ if (body) body.innerHTML = '<div class="pnote">歷史資料不足兩天，畫不出走勢圖。</div>'; return; }
      var draw = function(){
        var cs = getComputedStyle(el), W = el.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
        if (!(W > 0)) W = 900;
        if (ranges[nm] == null) ranges[nm] = 40;
        body.innerHTML = secTrendInner(S.vals, S.dates, Math.min(W, 1400), ranges[nm]);
        bindHC(body);
        [].forEach.call(body.querySelectorAll('[data-sfr]'), function(b){
          b.onclick = function(e){ e.stopPropagation(); ranges[nm] = parseInt(b.getAttribute('data-sfr'), 10) || 0; draw(); };
        });
        [].forEach.call(body.querySelectorAll('[data-sfd]'), function(inp){
          inp.onclick = function(e){ e.stopPropagation(); };
          inp.onchange = function(e){
            e.stopPropagation();
            var fi = body.querySelector('[data-sfd="f"]').value, ti = body.querySelector('[data-sfd="t"]').value;
            if (!fi || !ti) return;
            if (fi > ti){ var tmp = fi; fi = ti; ti = tmp; }   // 兩個日期填反了就對調
            ranges[nm] = {f: fi, t: ti}; draw();
          };
        });
      };
      draw();
    });
  }
  function fzRedraw(){
    var wrap = document.getElementById('flowwrap');
    if (!wrap) return;
    wrap.innerHTML = flowBoxHTML();
    bindHC();
    bindFlowBtns();
  }
  // 滾輪縮放、拖曳平移（共用：每日資金、集保走勢）。只綁一次在外框上，裡面的圖每次重畫。
  // o：svg＝圖的選擇器、st()／put(s)＝讀寫範圍 {n, end}、N()＝資料筆數、min＝最少顯示幾筆、
  //    W()／PL／PR＝畫布寬與左右留白、bars＝柱狀（每筆佔一格）或折線（點在格線上）、redraw()＝重畫
  function zoomBind(wrap, o){
    if (!wrap || wrap.__zb) return;
    wrap.__zb = true;
    var span = function(n){ return o.bars ? n : Math.max(1, n - 1); };
    wrap.addEventListener('wheel', function(e){
      var svg = e.target.closest && e.target.closest(o.svg), z = o.st();
      if (!svg || !z) return;
      e.preventDefault();
      var N = o.N(), n = z.n, s0 = z.end - n, r = svg.getBoundingClientRect(), W = o.W();
      var f = Math.max(0, Math.min(1, ((e.clientX - r.left) / r.width * W - o.PL) / (W - o.PL - o.PR)));
      var nn = Math.round(e.deltaY > 0 ? n * 1.15 + 1 : n / 1.15);
      nn = Math.max(Math.min(o.min, N), Math.min(N, nn));
      if (nn === n) return;
      var ns = Math.round(s0 + f * span(n) - f * span(nn));
      ns = Math.max(0, Math.min(N - nn, ns));
      o.put({n: nn, end: ns + nn});
      o.redraw();
    }, {passive: false});
    wrap.addEventListener('mousedown', function(e){
      var svg = e.target.closest && e.target.closest(o.svg), z = o.st();
      if (!svg || e.button !== 0 || !z) return;
      e.preventDefault();
      var x0 = e.clientX, e0 = z.end, n = z.n, N = o.N(), W = o.W();
      var r = svg.getBoundingClientRect(), px = r.width * (W - o.PL - o.PR) / W / span(n);   // 每一筆幾個螢幕 px
      wrap.classList.add('zdrag');
      var mv = function(ev){
        var ne = Math.max(n, Math.min(N, e0 - Math.round((ev.clientX - x0) / px)));
        if (ne !== o.st().end){ o.put({n: n, end: ne}); o.redraw(); }
      };
      var upf = function(){ window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', upf); wrap.classList.remove('zdrag'); };
      window.addEventListener('mousemove', mv);
      window.addEventListener('mouseup', upf);
    });
  }
  function bindFlowZoom(){
    var wrap = document.getElementById('flowwrap');
    if (!wrap || !_pw || !_flow) return;
    [].forEach.call(wrap.querySelectorAll('[data-fz]'), function(b){
      b.onclick = function(){ var t = +b.getAttribute('data-fz'), N = _flow.dates.length; _fz = {n: t || N, end: N}; fzRedraw(); };
    });
    [].forEach.call(wrap.querySelectorAll('[data-fzf]'), function(b){
      b.onclick = function(){ var t = +b.getAttribute('data-fzf'), N = Math.min(_flow.dates.length, FZ_CAP); _fzF = {n: t || N, end: N}; fzRedraw(); };
    });
    var fe = wrap.querySelector('[data-fzreset]');
    if (fe) fe.onclick = function(){ _fz = null; _fzF = null; fzRedraw(); };
    var fF = wrap.querySelector('.fzwrapF');   // 外資那張：自己的縮放與拖曳
    if (fF) zoomBind(fF, {svg: 'svg', st: function(){ return _fzF; }, put: function(z){ _fzF = z; },
      N: function(){ return Math.min(_flow.dates.length, FZ_CAP); }, min: FZ_MIN, W: function(){ return _pw; }, PL: FZ_PL, PR: FZ_PR, bars: true, redraw: fzRedraw});
    zoomBind(wrap, {svg: '.fzwrap:not(.fzwrapF) svg', st: function(){ return _fz; }, put: function(z){ _fz = z; },
      N: function(){ return _flow.dates.length; }, min: FZ_MIN, W: function(){ return _pw; }, PL: FZ_PL, PR: FZ_PR, bars: true, redraw: fzRedraw});
  }

  // 集保走勢（2026-10-27 使用者：跟每日資金同步——預設只看近 2 個月，可切區間、滾輪縮放、拖曳）
  // _td＝{t, d0}（d0＝不晚於所看日期的那一週）；_tz＝{n: 顯示幾週, end}，索引是「舊→新」排列。
  var _tdGeo = null, _td = null, _tz = null, TZ_DEF = 9, TZ_MIN = 4, TZ_W = 760, TZ_PL = 64, TZ_PR = 18;
  function tdZoomHTML(){
    var t = _td.t, d0 = _td.d0, L = t.dates.length - d0;
    if (!_tz) _tz = {n: Math.min(TZ_DEF, L), end: L};
    var n = Math.max(Math.min(_tz.n, L), Math.min(TZ_MIN, L)), end = Math.min(Math.max(_tz.end, n), L);
    _tz = {n: n, end: end};
    var a = d0 + (L - end), b = a + n;                // 新→舊陣列裡要取的那一段
    var pctF = function(x){ return x.toFixed(2) + '%'; };
    var ppF = function(x){ return (x > 0 ? '+' : '') + x.toFixed(2); };   // 2026-11-06 使用者選 A：比例的變化不帶 %、不寫百分點
    var hdF = function(x){ return (x > 0 ? '+' : '') + Math.round(x).toLocaleString() + ' 人'; };
    hdF.up = false;                                      // 股東人數減少＝籌碼集中，用紅色
    var dts = t.dates.slice(a, b);
    // 2026-10-29 使用者：三個做在同一張圖、各自有開關（選了「一張圖、左右兩個刻度」）。
    // 大戶比例（%）看左邊刻度、股東人數看右邊刻度；開關存在這台瀏覽器（glacier_tdshow）。
    var hdAx = function(x, ax){ return ax && x >= 10000 ? (x / 10000).toFixed(x >= 100000 ? 0 : 1) + ' 萬' : Math.round(x).toLocaleString() + (ax ? '' : ' 人'); };
    var lotsF = function(x, ax){ return ax && x >= 10000 ? (+(x / 10000).toFixed(x >= 1e6 ? 0 : 1)).toLocaleString() + ' 萬' : Math.round(x).toLocaleString() + (ax ? '' : ' 張'); };
    var lotsD = function(x){ return (x > 0 ? '+' : '') + Math.round(x).toLocaleString() + ' 張'; };
    lotsD.neutral = true;                                // 總張數變動是增資、減資、轉換，不分好壞，不上色
    // 2026-11-06 使用者：開關、圖例順序照下面表格——>400 張、>1000 張、總股東人數、集保總張數
    var TDS = [
      {k: 'p400', lab: '&gt;400 張持有比例', v: t.p400.slice(a, b), col: '#f08c1a', w: 2.4, ax: 'L', fmt: pctF, dfmt: ppF},
      {k: 'p1000', lab: '&gt;1000 張持有比例', v: t.p1000.slice(a, b), col: '#0b3a8f', w: 3.6, ax: 'L', fmt: pctF, dfmt: ppF},
      {k: 'holders', lab: '總股東人數', v: t.holders.slice(a, b), col: '#9a9a9a', w: 1.4, ax: 'R', fmt: hdAx, dfmt: hdF},
      {k: 'lots', lab: '集保總張數', v: (t.lots || []).slice(a, b), col: '#2a8fbd', w: 1.8, ax: 'R', fmt: lotsF, dfmt: lotsD}
    ];
    // 2026-12-23 使用者（只限名單內）：大戶持股圖改成參考圖樣式——總股東人數＝淺藍灰柱子（左軸「人數」從 0 起），>400 張金色線、>1000 張深藍線（右軸「持有率」從 0 起），點用白底圓點，不填色
    if (sdOK()){
      TDS.forEach(function(x){
        if (x.k === 'p400'){ x.ax = 'R'; x.col = '#B8A268'; x.w = 3; x.pr = 1; x.lab = '大股東持有率(&gt;400張)'; }
        if (x.k === 'p1000'){ x.ax = 'R'; x.col = '#1B3445'; x.w = 3; x.pr = 1; x.lab = '大股東持有率(&gt;1000張)'; }
        if (x.k === 'holders'){ x.col = '#B4C6CE'; x.ax = 'L'; x.bar = 1; x.fmt = function(v, ax){ return ax ? (v >= 1000 ? +(v / 1000).toFixed(1) + 'k' : Math.round(v)) : Math.round(v).toLocaleString() + ' 人'; }; }
      });
      TDS.forEach(function(x){ if (x.pr){ var pf = x.fmt; x.fmt = function(v, ax){ return ax ? Math.round(v) + '%' : pf(v); }; } });
      TDS.unshift(TDS.splice(2, 1)[0]);
    }
    var show = tdShow();
    var rtabs = [[9, '2 個月'], [13, '3 個月'], [26, '半年'], [0, '全部']].filter(function(r){ return !r[0] || r[0] < L; })
      .map(function(r){
        var rn = r[0] || L, on = end === L && n === rn;
        return '<button class="tdtab' + (on ? ' on' : '') + '" data-tz="' + r[0] + '">' + r[1] + '</button>';
      }).join('');
    return '<div class="tdtabs">' + TDS.map(function(x){
        return '<label class="tdsw"><input type="checkbox" data-tdshow="' + x.k + '"' + (show[x.k] ? ' checked' : '') + '><i style="background:' + x.col + '"></i>' +
          x.lab.replace('持有比例', '') + (x.ax === 'R' && !x.pr ? '<em>右軸</em>' : '') + '</label>'; }).join('') +
        labCtl('td', TDS.filter(function(x){ return show[x.k]; }).map(function(x){ return TDN[x.k]; }), '週', TD_OFF) +
        '<span>畫面 ' + n + ' 週（' + mmdd(dts[dts.length - 1]) + '～' + mmdd(dts[0]) + '）</span>' +
        '<span class="fzbtns tzbtns">' + rtabs + '</span></div>' +
      '<div class="tzwrap">' + tdCombo(TDS.filter(function(x){ return show[x.k]; }), dts) + '</div>' +
      // 2026-11-06 使用者：大戶持股也要圖＋表。欄＝畫面上那幾週（舊→新，跟圖一樣左到右），四個數列都列；跟著區間、縮放、拖曳一起變
      // 2026-11-06 使用者：表格由上到下 >400 張(%)、>1000 張(%)、總股東人數、集保總張數（同日第二次改），比例的格子不寫 %
      fnTbl(dts.slice().reverse().map(mmdd), ['p400', 'p1000', 'holders', 'lots'].map(function(kk){
        var x = TDS.filter(function(s){ return s.k === kk; })[0];
        return {n: sdOK() ? (kk === 'p400' ? '>400 張 %' : kk === 'p1000' ? '>1000 張 %' : kk === 'holders' ? '總股東人數' : '集保總張數') : kk === 'p400' ? '>400 張(%)' : kk === 'p1000' ? '>1000 張(%)' : x.lab, v: x.v.slice().reverse(), f: sdOK() ? (kk === 'lots' || kk === 'holders' ? 'hn' : 'p2') : kk === 'lots' || kk === 'holders' ? 'int' : 'num2', dqk: kk === 'lots' || kk === 'holders' ? 'rate' : 'diff2', dqn: kk === 'lots' || kk === 'holders' ? null : '週增減'};
      }), '週增率', TDS.some(function(x){ return show[x.k]; }) && _tdGeo && (_tdGeo.W - _tdGeo.PL - _tdGeo.PR) / dts.length >= 84 ? _tdGeo : null) +
      '<div class="fzhint">滾輪放大縮小、按住拖曳左右移動　·　滑鼠移到圖上看每週數字<button class="zreset" data-tzreset title="回到預設：近 2 個月、最新一週在最右邊">⟲ 復原</button></div>';
  }
  function tzRedraw(){
    var w = document.getElementById('tdwrap');
    if (!w || !_td) return;
    w.innerHTML = tdZoomHTML();
    bindHC();
    bindTdZoom();
  }
  function bindTdZoom(){
    var w = document.getElementById('tdwrap');
    if (!w || !_td) return;
    var L = function(){ return _td.t.dates.length - _td.d0; };
    [].forEach.call(w.querySelectorAll('[data-tz]'), function(b){
      b.onclick = function(){ var r = +b.getAttribute('data-tz'); _tz = {n: r || L(), end: L()}; tzRedraw(); };
    });
    var ls = w.querySelector('[data-tdlab]');
    if (ls) ls.onchange = function(){ try { localStorage.setItem('glacier_tdlab', ls.value); } catch (e) {} tzRedraw(); };
    var te = w.querySelector('[data-tzreset]');
    if (te) te.onclick = function(){ _tz = null; tzRedraw(); };
    var tw = w.querySelector('.fntbw'); if (tw) tw.scrollLeft = tw.scrollWidth;   // 表格比畫面寬（選「全部」）：先捲到最新一週
    zoomBind(w, {svg: '.tzwrap svg', st: function(){ return _tz; }, put: function(z){ _tz = z; }, N: L, min: TZ_MIN,
      W: function(){ return _pw || TZ_W; }, PL: (_tdGeo || {}).PL || TZ_PL, PR: (_tdGeo || {}).PR || TZ_PR, bars: true, redraw: tzRedraw});
  }

  // 兩條累計報酬疊在同一張圖（板塊 vs 大盤）。
  //
  // 刻意不畫成兩張並排：相對強弱是「差距」，兩張分開的圖要靠眼睛對齊刻度去比，
  // 而兩張圖的 y 軸範圍又不一樣，看起來誰強誰弱完全是假的。疊在一起才讀得出來。
  // 兩條都從區間起點歸零——問的是「這段期間誰走得比較好」，不是絕對點位。
  function dualLine(a, b, dates, labelA, labelB){
    if (!a || a.length < 2) return '';
    var all = a.concat(b).filter(function(x){ return x != null; });
    if (all.length < 2) return '';
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);
    if (lo > 0) lo = 0;                 // 一律把 0 畫進值域，否則看不出是賺是賠
    if (hi < 0) hi = 0;
    var sp = (hi - lo) || 1;
    // PR 比其他圖寬：線末端要寫「板塊 +81.07%」而不只是數字。
    // 兩條一樣粗細的線疊在一起，光看顏色記不住誰是誰——名稱必須貼在線上，
    // 不能只放在圖例或 hover 裡（使用者回報「不知道綠線是哪一條」）。
    var W = 540, H = 150, PL = 6, PR = 104, PT = 14, PB = 20;
    function X(k){ return PL + k * (W - PL - PR) / (a.length - 1); }
    function Y(y){ return H - PB - (y - lo) / sp * (H - PT - PB); }
    function path(v){
      var d = '', started = false;
      v.forEach(function(y, k){
        if (y == null) return;
        d += (started ? 'L' : 'M') + X(k).toFixed(1) + ' ' + Y(y).toFixed(1) + ' ';
        started = true;
      });
      return d;
    }
    var endA = a[a.length-1], endB = b[b.length-1];
    var col = (endA >= endB) ? 'var(--rise)' : 'var(--fall)';
    var g = '<line x1="'+PL+'" x2="'+(W-PR)+'" y1="'+Y(0).toFixed(1)+'" y2="'+Y(0).toFixed(1)+
            '" class="mgl"/>';
    // 大盤先畫（灰虛線，當底），板塊疊在上面
    g += '<path d="'+path(b)+'" fill="none" stroke="#9aa3b0" stroke-width="1.6" '+
         'stroke-dasharray="4 3"/>';
    g += '<path d="'+path(a)+'" fill="none" stroke="'+col+'" stroke-width="2" '+
         'stroke-linejoin="round" stroke-linecap="round"/>';
    g += '<circle cx="'+X(a.length-1).toFixed(1)+'" cy="'+Y(endA).toFixed(1)+'" r="4" fill="'+col+'"/>';
    // 兩條線收在相近水位時（例如板塊 +24.48% vs 大盤 +21.07%），
    // 線末標籤會直接疊在一起變成一團。差距不足 15px 就把兩個往反方向推開，
    // 推的是**標籤**不是線——線的位置是資料，不能動。
    var yA = Y(endA) + 4, yB = Y(endB) + 4;
    var gap = yA - yB;
    if (Math.abs(gap) < 18){
      var push = (18 - Math.abs(gap)) / 2;
      var dir = gap >= 0 ? 1 : -1;          // A 在下就把 A 再往下推
      yA += push * dir;
      yB -= push * dir;
    }
    g += '<text x="'+(X(a.length-1)+8).toFixed(1)+'" y="'+yA.toFixed(1)+
         '" class="dln" fill="'+col+'">'+esc(labelA)+' '+fmtPct(endA)+'</text>';
    g += '<text x="'+(X(b.length-1)+8).toFixed(1)+'" y="'+yB.toFixed(1)+
         '" class="dln" fill="#8b93a1">'+esc(labelB)+' '+fmtPct(endB)+'</text>';
    // 整欄感應帶，一次讀出兩條線的值
    for (var k = 0; k < a.length; k++){
      var x0 = k ? (X(k-1)+X(k))/2 : X(0) - 4;
      var x1 = (k < a.length-1) ? (X(k)+X(k+1))/2 : X(k) + 4;
      g += '<rect class="mhit" x="'+x0.toFixed(1)+'" y="'+PT+'" width="'+(x1-x0).toFixed(1)+
           '" height="'+(H-PT-PB)+'"><title>'+esc(dates[k])+'　'+labelA+' '+fmtPct(a[k])+
           '　'+labelB+' '+fmtPct(b[k])+'</title></rect>';
    }
    var diff = (endA == null || endB == null) ? null : endA - endB;
    return '<div class="mwrap">'+
      '<div class="mhd"><span class="mnm">'+
        '<span style="color:'+col+'">━ '+esc(labelA)+'</span>'+
        '<span style="color:#8b93a1;margin-left:9px">╌ '+esc(labelB)+'</span></span>'+
        '<span class="mdl '+(diff >= 0 ? 'up' : 'down')+'">'+
        (diff == null ? '—' : (diff > 0 ? '+' : '') + diff.toFixed(2))+
        '<i>區間領先</i></span></div>'+
      '<svg viewBox="0 0 '+W+' '+H+'">'+g+'</svg>'+
      '<div class="mft"><span>'+esc(dates[0])+'</span>'+
        '<span>兩條都從起點歸零</span>'+
        '<span>'+dates.length+' 天</span>'+
        '<span>'+esc(dates[dates.length-1])+'</span></div></div>';
  }
  function fmtPct(v){ return v == null ? '—' : (v > 0 ? '+' : '') + v.toFixed(2) + '%'; }

  // 堆疊柱狀：每天把幾個分項疊起來，看「總量」也看「組成」。
  //
  // 用在「族群內有幾檔、因為哪幾種條件進入選股系統」：
  // 柱子總高＝條件命中總次數（廣度×深度），分層顏色＝是哪些條件在推動。
  // 「八月全是強勢，九月開始出現三線開花與新高」這種演進，只有堆疊看得出來。
  //
  // **一檔命中多個條件會在多層各算一次**，所以單位是「次」不是「檔」。
  // 這是刻意的——使用者要看的正是「同一檔因為愈來愈多原因進入」。
  //
  // series: [{key,label,color,vals:[]}]，vals 由舊到新、與 dates 等長。
  function stackChart(series, dates, title, unit){
    if (!series.length || !dates || dates.length < 2) return '';
    var n = dates.length;
    var totals = [];
    for (var i = 0; i < n; i++){
      var t = 0;
      series.forEach(function(s){ t += (s.vals[i] || 0); });
      totals.push(t);
    }
    var hi = Math.max.apply(null, totals);
    if (!hi) return '';
    var W = 540, H = 150, PL = 6, PR = 74, PT = 14, PB = 20;
    var slot = (W - PL - PR) / n;
    var bw = Math.max(1.4, slot * 0.74);
    function X(k){ return PL + (k + 0.5) * slot; }
    function Y(v){ return H - PB - v / hi * (H - PT - PB); }

    var g = '<line x1="'+PL+'" x2="'+(W-PR)+'" y1="'+(H-PB)+'" y2="'+(H-PB)+'" class="mgl"/>'+
            '<line x1="'+PL+'" x2="'+(W-PR)+'" y1="'+Y(hi).toFixed(1)+'" y2="'+Y(hi).toFixed(1)+'" class="mgl"/>'+
            '<text x="'+(W-PR+4)+'" y="'+(Y(hi)+3).toFixed(1)+'" class="mlab">'+hi+'</text>';
    for (var k = 0; k < n; k++){
      var acc = 0;
      for (var j = 0; j < series.length; j++){
        var v = series[j].vals[k] || 0;
        if (!v) continue;
        var y1 = Y(acc), y2 = Y(acc + v);
        g += '<rect x="'+(X(k)-bw/2).toFixed(1)+'" y="'+y2.toFixed(1)+
             '" width="'+bw.toFixed(1)+'" height="'+(y1-y2).toFixed(1)+
             '" fill="'+series[j].color+'" opacity=".85"/>';
        acc += v;
      }
    }
    // 整欄感應帶：一次讀出當天的完整組成
    for (var q = 0; q < n; q++){
      var parts = series.filter(function(s){ return s.vals[q]; })
                        .map(function(s){ return s.label+' '+s.vals[q]; }).join('　');
      g += '<rect class="mhit" x="'+(X(q)-slot/2).toFixed(1)+'" y="'+PT+
           '" width="'+slot.toFixed(1)+'" height="'+(H-PT-PB)+'"><title>'+
           esc(dates[q])+'　合計 '+totals[q]+(unit||'')+(parts?'（'+esc(parts)+'）':'')+'</title></rect>';
    }
    var last = totals[n-1];
    g += '<text x="'+(X(n-1)+bw/2+6).toFixed(1)+'" y="'+(Y(last)+4).toFixed(1)+
         '" class="mnow" fill="var(--navy)">'+last+(unit||'')+'</text>';

    var legend = series.map(function(s){
      return '<span class="lgi"><i style="background:'+s.color+'"></i>'+esc(s.label)+'</span>';
    }).join('');
    return '<div class="mwrap">'+
      '<div class="mhd"><span class="mnm">'+esc(title)+'</span>'+
        '<span class="mlg">'+legend+'</span></div>'+
      '<svg viewBox="0 0 '+W+' '+H+'">'+g+'</svg>'+
      '<div class="mft"><span>'+esc(dates[0])+'</span>'+
        '<span>一檔命中多個條件會重複計入</span>'+
        '<span>'+n+' 天</span>'+
        '<span>'+esc(dates[n-1])+'</span></div></div>';
  }

  function flowChart(vals, dates, label, hint, mode){
    var v = [], dd = [], i;
    for (i = 0; i < vals.length; i++){
      if (vals[i] != null){ v.push(vals[i]); dd.push(dates[i]); }
    }
    if (v.length < 2) return '';
    var lo = Math.min.apply(null, v), hi = Math.max.apply(null, v);
    if (lo > 0) lo = 0;            // 強制含零軸
    if (hi < 0) hi = 0;
    var sp = (hi - lo) || 1;
    var W = _pw || 540, H = _pw ? 210 : 150, PL = 6, PR = 66, PT = 14, PB = 20;
    function X(k){ return PL + k * (W - PL - PR) / (v.length - 1); }
    function Y(y){ return H - PB - (y - lo) / sp * (H - PT - PB); }
    var y0 = Y(0);

    var last = v[v.length - 1];
    // **整張圖用同一個單位**，由全段最大絕對值決定——
    // 軸標籤與各點混用單位的話，柱子的高度比例會跟數字對不起來。
    // 這跟面板列的「逐個數字判斷」不同，因為圖上要比的是彼此的高低。
    var mx = Math.max.apply(null, v.map(function(y){ return Math.abs(y); }));
    // **三階單位：億 / 萬 / 元。**
    //
    // 原本只有億與萬兩階。小型股的單日買賣超常常只有幾千元，換算成萬是 0.4，
    // 而小數位是由「整張圖的最大值」決定的——最大值 100 萬時 amtDec(100)=0，
    // 於是 0.4 萬被取整成「0」。畫面上看到柱子卻寫著「0 萬」，
    // 使用者直接問「這個可能變成符合數值的單位嗎」。
    //
    // 補上「元」這一階之後，同一張圖的最大值 1,000,000 元、最小值 4,000 元，
    // 兩個都讀得出來。門檻取 1 萬：最大值不到 1 萬時整張圖改用元。
    var U, SC;
    if (mx >= YI_MIN){ U = '億'; SC = 1; }
    else if (mx >= 0.0001){ U = '萬'; SC = 10000; }   // 0.0001 億 ＝ 1 萬
    else { U = '元'; SC = 100000000; }
    // 小數位由**整張圖的最大值**決定，全圖一致——逐點各自決定的話，
    // 軸上會出現「1,200」旁邊是「0.35」，讀起來像兩種單位。
    var DEC = U === '億' ? 1 : U === '元' ? 0 : amtDec(mx * SC);
    var DECN = U === '億' ? 2 : U === '元' ? 0 : amtDec(mx * SC);
    function sepa(z, d){
      return z.toLocaleString('en-US', {minimumFractionDigits: d, maximumFractionDigits: d});
    }
    function fu(y){ return sepa(y * SC, DEC); }
    // **非零的值不能顯示成 0。** 四捨五入到 0 時自動補小數位，
    // 補到看得出來為止（最多四位）——顯示「0」會被讀成「今天沒有買賣」，
    // 那跟「買賣很小」是兩回事。
    function fuN(y){
      var z = y * SC, d = DECN;
      while (z !== 0 && Math.abs(z) < Math.pow(10, -d) / 2 && d < 4) d++;
      return (z > 0 ? '+' : '') + sepa(z, d);
    }
    var col = last >= 0 ? 'var(--rise)' : 'var(--fall)';
    var curIdx = dd.indexOf(ctx.date);        // 目前所看日期，用金色標出來
    var slot = (W - PL - PR) / (v.length - 1);

    // 右側標出最大／最小，否則只有零軸、看不出柱子代表多少錢。
    // 與最新值標籤太近就不畫，免得兩個數字疊在一起。
    var lastY = mode === 'bar' ? Y(last) : Y(last);
    var g = '';
    // 最高／最低的刻度標籤。
    // 要同時避開兩個東西：右側的最新值標籤（lastY），以及零軸的那個「0」。
    // 只避 lastY 的話，當最低值離零很近時（例如累計 0~1444 億的圖裡最低是 −36.9 億，
    // 只佔值域 2.5%），「−36.9」會壓在「0」上面變成一團看不懂的字。
    // 2026-10-04 使用者回報。
    function axLab(y, txt){
      // 門檻 18 個 viewBox 單位：標籤字級 12px、行盒約 15~16 單位，
      // 門檻必須大於文字本身的高度，否則「不重疊」只是剛好貼著。
      if (Math.abs(Y(y) - lastY) < 18) return '';
      if (Math.abs(Y(y) - y0) < 18) return '';
      return '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + Y(y).toFixed(1) +
             '" y2="' + Y(y).toFixed(1) + '" class="mgl"/>' +
             '<text x="' + (W - PR + 4) + '" y="' + (Y(y) + 3).toFixed(1) + '" class="mlab">' + txt + '</text>';
    }
    if (hi > 0) g += axLab(hi, fu(hi));
    if (lo < 0) g += axLab(lo, fu(lo));

    // 每個點都掛自己的日期與金額。只有形狀沒有數字等於看不懂——
    // 表格「入選」時間條當初也是為了同一個理由才逐格加 tooltip。
    function tip(k){
      return '<title>' + esc(dd[k]) + '　' + label + ' ' + fuN(v[k]) + ' ' + U + '</title>';
    }

    var body = '';
    if (mode === 'bar'){
      var bw = Math.max(1.6, slot * 0.66);
      body = v.map(function(y, k){
        var yy = Y(y), h = Math.abs(yy - y0);
        return '<rect x="' + (X(k) - bw / 2).toFixed(1) + '" y="' + Math.min(yy, y0).toFixed(1) +
               '" width="' + bw.toFixed(1) + '" height="' + Math.max(h, 1).toFixed(1) +
               '" fill="' + (y >= 0 ? 'var(--rise)' : 'var(--fall)') + '" opacity=".85">' +
               tip(k) + '</rect>';
      }).join('');
      // 柱子本身就是感應區，但接近零的那幾根只有 1px 高，等於指不到。
      // 補一排與繪圖區等高的透明感應帶，行為才跟折線模式一致。
      body += v.map(function(y, k){
        return '<rect class="mhit" x="' + (X(k) - slot / 2).toFixed(1) + '" y="' + PT +
               '" width="' + slot.toFixed(1) + '" height="' + (H - PT - PB).toFixed(1) +
               '">' + tip(k) + '</rect>';
      }).join('');
    } else {
      var d = v.map(function(y, k){
        return (k ? 'L' : 'M') + X(k).toFixed(1) + ' ' + Y(y).toFixed(1); }).join(' ');
      body = '<path d="' + d + ' L ' + X(v.length-1).toFixed(1) + ' ' + y0.toFixed(1) +
             ' L ' + X(0).toFixed(1) + ' ' + y0.toFixed(1) + ' Z" fill="' + col + '" opacity=".09"/>' +
             '<path d="' + d + '" fill="none" stroke="' + col + '" stroke-width="1.8" ' +
             'stroke-linejoin="round" stroke-linecap="round"/>';
      // 折線本身沒有可指的區域，補一排透明感應條才 hover 得到
      body += v.map(function(y, k){
        return '<rect x="' + (X(k) - slot / 2).toFixed(1) + '" y="' + PT +
               '" width="' + slot.toFixed(1) + '" height="' + (H - PT - PB).toFixed(1) +
               '" class="mhit">' + tip(k) + '</rect>';
      }).join('');
      body += '<circle cx="' + X(v.length-1).toFixed(1) + '" cy="' + Y(last).toFixed(1) +
              '" r="4" fill="' + col + '"/>';
    }

    // 目前所看日期：垂直金線 ＋ 頂端金點，與全站「金色＝所看當日」一致
    var curMark = '';
    if (curIdx >= 0){
      curMark = '<line x1="' + X(curIdx).toFixed(1) + '" x2="' + X(curIdx).toFixed(1) +
                '" y1="' + PT + '" y2="' + (H - PB) + '" class="mcur"/>' +
                '<circle cx="' + X(curIdx).toFixed(1) + '" cy="' + Y(v[curIdx]).toFixed(1) +
                '" r="3.2" class="mcurd"/>';
    }

    return '<div class="mwrap">' +
      '<div class="mhd"><span class="mnm">' + label + '</span>' +
        '<span class="mdl ' + (last >= 0 ? 'up' : 'down') + '">' + fuN(last) +
        ' ' + U + '<i>' + hint + '</i></span></div>' +
      '<svg viewBox="0 0 ' + W + ' ' + H + '">' + g +
        '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + y0.toFixed(1) +
        '" y2="' + y0.toFixed(1) + '" class="mzero"/>' +
        '<text x="' + (W - PR + 4) + '" y="' + (y0 + 3).toFixed(1) + '" class="mlab">0</text>' +
        body + curMark + '</svg>' +
      '<div class="mft"><span>' + esc(dd[0]) + '</span>' +
        '<span>' + (curIdx >= 0 ? '金線＝' + esc(ctx.date) : dd.length + ' 天') + '</span>' +
        '<span>' + dd.length + ' 天</span>' +
        '<span>' + esc(dd[dd.length - 1]) + '</span></div></div>';
  }

  // ── 可滑鼠讀值的圖（2026-10-26 使用者：集保／月營收改成大數字＋平滑走勢、滑上去看數字）──
  // hcChart 回傳 HTML 並把「每個點的 x、浮動框內容」登記到 _hc，面板畫好後 bindHC() 一次綁定。
  var _hc = [];
  function hcChart(W, H, PT, PB, xs, inner, tipOf){
    var i = _hc.length;
    _hc.push({W: W, xs: xs, tip: tipOf});
    return '<div class="hcwrap" data-hc="' + i + '"><svg viewBox="0 0 ' + W + ' ' + H + '" class="rysvg hcsvg">' + inner +
           '<line class="hchl" x1="0" x2="0" y1="' + PT + '" y2="' + (H - PB) + '" style="display:none"/></svg>' +
           '<div class="rytip hctip" style="display:none"></div></div>';
  }
  function bindHC(root){
    [].forEach.call((root || document).querySelectorAll(root ? '.hcwrap[data-hc]' : '#pmodal .hcwrap[data-hc]'), function(w){
      var c = _hc[+w.getAttribute('data-hc')];
      if (!c || w.__hcb) return;          // 切換區間只重畫每日資金那塊，其他圖已綁過
      w.__hcb = true;
      var svg = w.querySelector('svg'), tip = w.querySelector('.hctip'), hl = w.querySelector('.hchl'), cur = -1;
      function hide(){
        cur = -1; tip.style.display = 'none'; hl.style.display = 'none';
        [].forEach.call(svg.querySelectorAll('.hcpt.on'), function(e){ e.classList.remove('on'); });
      }
      function show(e){
        var r = svg.getBoundingClientRect();
        if (!r.width) return;
        var x = (e.clientX - r.left) / r.width * c.W, k = 0, bd = 1e9;
        c.xs.forEach(function(xx, j){ var d = Math.abs(xx - x); if (d < bd){ bd = d; k = j; } });
        if (k === cur) return;
        hide(); cur = k;
        hl.setAttribute('x1', c.xs[k]); hl.setAttribute('x2', c.xs[k]); hl.style.display = '';
        [].forEach.call(svg.querySelectorAll('.hcpt[data-k="' + k + '"]'), function(e){ e.classList.add('on'); });
        tip.innerHTML = c.tip(k); tip.style.display = '';
        // 2026-11-06 使用者：提示框會擋住圖上的數字 → 先改浮在圖上方外面；同日又說「頁面吃到了」（被上面的標題、圖例、置頂列切掉）
        // → 改放在這一期的旁邊（右邊放得下放右邊，不然放左邊）、圖的上緣，不蓋到正在看的這一期，也不跑出圖外
        var px = c.xs[k] / c.W * r.width, tw = tip.offsetWidth, gp = 16;
        tip.style.left = (px + gp + tw <= r.width ? px + gp : Math.max(0, px - gp - tw)) + 'px';
        tip.style.top = '4px';
      }
      svg.addEventListener('mousemove', show);
      svg.addEventListener('click', show);
      svg.addEventListener('mouseleave', hide);
    });
    // 集保走勢的分頁按鈕（>1000 張／>400 張／股東人數）
    [].forEach.call(document.querySelectorAll('#pmodal [data-tdshow]'), function(c){
      c.onchange = function(){
        var o = tdShow(); o[c.getAttribute('data-tdshow')] = c.checked;
        try { localStorage.setItem('glacier_tdshow', JSON.stringify(o)); } catch (e) {}
        tzRedraw();
      };
    });
  }
  // 單調三次曲線：平滑但不會衝過資料點（不會畫出不存在的高點、低點）
  function smoothD(P){
    var n = P.length, k;
    if (n < 3) return P.map(function(p, j){ return (j ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' ');
    var d = [], m = [];
    for (k = 0; k < n - 1; k++) d.push((P[k + 1][1] - P[k][1]) / (P[k + 1][0] - P[k][0]));
    m[0] = d[0]; m[n - 1] = d[n - 2];
    for (k = 1; k < n - 1; k++) m[k] = d[k - 1] * d[k] <= 0 ? 0 : (d[k - 1] + d[k]) / 2;
    for (k = 0; k < n - 1; k++){
      if (d[k] === 0){ m[k] = m[k + 1] = 0; continue; }
      var a = m[k] / d[k], b = m[k + 1] / d[k], q = a * a + b * b;
      if (q > 9){ var t = 3 / Math.sqrt(q); m[k] = t * a * d[k]; m[k + 1] = t * b * d[k]; }
    }
    var out = 'M' + P[0][0].toFixed(1) + ' ' + P[0][1].toFixed(1);
    for (k = 0; k < n - 1; k++){
      var h = (P[k + 1][0] - P[k][0]) / 3;
      out += ' C' + (P[k][0] + h).toFixed(1) + ' ' + (P[k][1] + m[k] * h).toFixed(1) + ' ' +
             (P[k + 1][0] - h).toFixed(1) + ' ' + (P[k + 1][1] - m[k + 1] * h).toFixed(1) + ' ' +
             P[k + 1][0].toFixed(1) + ' ' + P[k + 1][1].toFixed(1);
    }
    return out;
  }
  // 漂亮的刻度：回傳 [起, 迄, 間距]
  // 營收軸的字（2026-11-06 使用者：單位要跟著每家公司的營收大小換）：最大值不到 1 億改用萬，其他用億；小數位跟著刻度間隔走（0.5 億就寫 0.5 億）
  // 營收單位（2026-11-09 使用者：小公司月營收寫「0.58 億」不好讀）：整張圖最大值不到 REV_WAN 億，整張圖（軸、數值、表格、浮動框）一起改用萬（整數、千分位）
  var REV_WAN = 2;   // 門檻 2 億：季營收 2.9 億這種照樣寫億（寫成 29,000 萬反而難讀）
  function revUnit(mx){ return Math.abs(mx) < REV_WAN ? {u: '萬', m: 1e4, d: 0, f: 'revw'} : {u: '億', m: 1, d: 2, f: 'rev'}; }
  function revFmt(v, U){ return v == null ? '—' : (v * U.m).toLocaleString('en-US', {minimumFractionDigits: U.d, maximumFractionDigits: U.d}); }
  function revVLab(v, U){ return U.u === '萬' ? Math.round(v * 1e4).toLocaleString('en-US') : (v >= 100 ? Math.round(v).toLocaleString() : v.toFixed(v >= 10 ? 1 : 2)); }
  function revAxLab(v, mx, st, U){
    var m = U ? U.m : Math.abs(mx) < 1 ? 1e4 : 1, z = st * m, dec = 0;
    while (dec < 3 && Math.abs(z * Math.pow(10, dec) - Math.round(z * Math.pow(10, dec))) > 1e-6) dec++;
    return (Math.abs(v * m) < 1e-9 ? 0 : v * m).toLocaleString('en-US', {minimumFractionDigits: dec, maximumFractionDigits: dec}) + (m > 1 ? '萬' : '億');
  }
  // 點上數值（2026-11-06 使用者：基本資訊、融資融券都要跟大戶持股一樣——選要標哪一段、選哪些數據要標）
  // 每張圖一個 key，存 {n: 0 不標／5／10／99 畫面全部, off: {數列名: 1＝不標}}，記在這台瀏覽器
  var LAB_N = [[0, '不標'], [5, '近 5 '], [10, '近 10 '], [99, '畫面全部']];
  // 2026-11-06 使用者：基本資訊的圖（營收、月營收、利潤率、費用率、EPS）下面有表格了 → 圖上數值預設「不標」，滑鼠移過去看；
  // 這幾張換一組存檔名（lab2），之前選過的「近 5 期」不沿用，大家一律從不標開始，要標再自己選
  var LAB_QUIET = {rev: 1, revm: 1, mg: 1, ox: 1, eps: 1, td: 1,
                   roe: 1, roey: 1, cfs: 1, cfsy: 1, ocn: 1, ocny: 1, cpx: 1, cpxy: 1, dr: 1, dry: 1, clb: 1, clby: 1, clr: 1, clry: 1};   // 2026-11-10 使用者：新加的財務圖也預設不標數值（參考獲利能力）   // td＝大戶持股（2026-11-06 使用者：圖上百分比移除，下面有表格）
  function labKey(key){ return (LAB_QUIET[key] ? 'glacier_lab2_' : 'glacier_lab_') + key; }
  function labGet(key, offDef){
    var o = null; try { o = JSON.parse(localStorage.getItem(labKey(key)) || 'null'); } catch (e) {}
    return o && typeof o.n === 'number' ? {n: o.n, off: o.off || {}} : {n: LAB_QUIET[key] ? 0 : 5, off: JSON.parse(JSON.stringify(offDef || {}))};
  }
  function labCtl(key, names, unit, offDef){
    var o = labGet(key, offDef);
    return '<span class="labctl" data-labk="' + key + '"' + (offDef ? " data-labdef='" + esc(JSON.stringify(offDef)) + "'" : '') + '>數值 <select data-labn>' +
      LAB_N.map(function(x){ return '<option value="' + x[0] + '"' + (o.n === x[0] ? ' selected' : '') + '>' + (x[0] && x[0] < 99 ? x[1] + unit : x[1]) + '</option>'; }).join('') + '</select>' +
      (names.length > 1 && o.n ? names.map(function(nm){ return '<label><input type="checkbox" data-labs="' + esc(nm) + '"' + (o.off[nm] ? '' : ' checked') + '>' + esc(nm) + '</label>'; }).join('') : '') + '</span>';
  }
  // 第 k 點（共 N 點、點距 sp px）要不要標：在最近 n 點內、這個數列有勾；點太密就隔幾點標一個（標籤約 56px 寬）
  function labOn(o, nm, k, N, sp){
    if (!o.n || o.off[nm] || k < N - o.n) return false;
    return (N - 1 - k) % Math.max(1, Math.ceil(72 / (sp || 999))) === 0;
  }
  // 標籤：實心＝數列顏色底白字、空心＝白底數列顏色字；up＝標在點上方。L、R＝不要超出的左右邊
  function labTag(x, yy, txt, col, up, solid, L, R, byFix){
    var w = String(txt).length * 7.2 + 14, h = 19, bx = Math.max(L - 6, Math.min(R + 4 - w, x - w / 2)), by = byFix != null ? byFix : up ? yy - h - 9 : yy + 9;
    return '<g class="tdtag"><rect x="' + bx.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + w.toFixed(1) + '" height="' + h + '" rx="4" fill="' + (solid ? col : '#fff') + '" stroke="' + col + '" stroke-width="1"/>' +
      '<path d="M' + (x - 4).toFixed(1) + ' ' + (up ? by + h : by).toFixed(1) + 'L' + x.toFixed(1) + ' ' + (up ? by + h + 5 : by - 5).toFixed(1) + 'L' + (x + 4).toFixed(1) + ' ' + (up ? by + h : by).toFixed(1) + 'Z" fill="' + (solid ? col : '#fff') + '" stroke="' + col + '" stroke-width="1"/>' +
      '<text x="' + (bx + w / 2).toFixed(1) + '" y="' + (by + 13.5).toFixed(1) + '" text-anchor="middle" class="tdtagt" fill="' + (solid ? '#fff' : col) + '">' + txt + '</text></g>';
  }
  // 同一期好幾條線（2026-11-06 使用者：標籤疊在一起）：照高低排，最上面那個標在點上方，其他依序往下排、彼此至少隔 3px，不互相蓋住
  function labStack(x, pts, L, R){
    pts = pts.slice().sort(function(a, b){ return a.y - b.y; });
    var out = '', bottom = -1e9;
    pts.forEach(function(p, j){
      var top = j === 0 ? p.y - 28 : Math.max(p.y + 9, bottom + 3);
      if (j > 0 && top < bottom + 3) top = bottom + 3;
      out += labTag(x, p.y, p.txt, p.col, j === 0, true, L, R, top);
      bottom = top + 19;
    });
    return out;
  }
  // 柱子＋折線的圖：折線的框（預設在點上方）撞到柱子上的數字就改放點下方；下方也撞就把柱子的數字放進柱子裡（白字）。
  // 回傳 {bar: 柱子數字的 y（基線）, inBar: 是否放進柱子, up: 折線框在上方}
  function labBarLine(barTop, barOn, ly, lineOn){
    var r = {bar: barTop - 6, inBar: false, up: true};
    if (!barOn || !lineOn) return r;
    var ov = function(a1, a2, b1, b2){ return a1 < b2 && b1 < a2; }, B = [barTop - 19, barTop - 2];
    if (!ov(ly - 28, ly - 9, B[0], B[1])) return r;
    r.up = false;
    if (ov(ly + 9, ly + 28, B[0], B[1])){ r.inBar = true; r.bar = barTop + 15; }
    return r;
  }
  // 改了設定：大戶持股、融資餘額只重畫那一塊；基本資訊的圖重開這一檔的個股頁、捲回原位
  document.addEventListener('change', function(e){
    var c = e.target.closest && e.target.closest('[data-labk]');
    if (!c) return;
    var key = c.getAttribute('data-labk'), def = null;
    try { def = JSON.parse(c.getAttribute('data-labdef') || 'null'); } catch (er) {}
    var o = labGet(key, def);
    if (e.target.hasAttribute('data-labn')) o.n = +e.target.value;
    if (e.target.hasAttribute('data-labs')){ var nm = e.target.getAttribute('data-labs'); if (e.target.checked) delete o.off[nm]; else o.off[nm] = 1; }
    try { localStorage.setItem(labKey(key), JSON.stringify(o)); } catch (er) {}
    if (key === 'td') return tzRedraw();
    if (key === 'mgt'){ var w = document.getElementById('mgwrap'); if (w && _mgId){ w.innerHTML = mgTrendHTML(_mgId); bindHC(); } return; }
    var bg = document.getElementById('pbg'), y = bg ? bg.scrollTop : 0;
    if (window._phId) open(window._phId, false);
    var b2 = document.getElementById('pbg'); if (b2) b2.scrollTop = y;
  });
  function niceTicks(lo, hi, cnt){
    if (!(hi > lo)){ hi = lo + 1; lo = lo - 1; }
    var raw = (hi - lo) / (cnt || 4), e = Math.pow(10, Math.floor(Math.log10(raw))), st = e * 10;
    [1, 2, 2.5, 5, 10].some(function(f){ if (f * e >= raw){ st = f * e; return true; } return false; });
    return [Math.floor(lo / st + 1e-9) * st, Math.ceil(hi / st - 1e-9) * st, st];
  }
  function mmdd(d){ return +d.slice(5, 7) + '/' + +d.slice(8, 10); }
  function tdShow(){
    var o = null; try { o = JSON.parse(localStorage.getItem('glacier_tdshow') || 'null'); } catch (e) {}
    // 2026-11-06 使用者：預設只開 >400 張、>1000 張（總張數、股東人數要看自己勾）
    return o && typeof o === 'object' ? {lots: o.lots === true, p1000: o.p1000 !== false, p400: o.p400 !== false, holders: o.holders !== false} : {lots: false, p1000: true, p400: true, holders: true};
  }
  // 點上標數值（2026-11-06 使用者：預設顯示數值，可以選要標哪一段——太早的沒意義）：0＝不標、N＝最近 N 週、99＝畫面全部；記在這台瀏覽器
  var TDN = {lots: '集保總張數', p1000: '>1000 張', p400: '>400 張', holders: '總股東人數'}, TD_OFF = {'集保總張數': 1, '總股東人數': 1};   // 預設只標兩條比例線
  // 集保三合一（2026-10-29）：S＝[{k, lab, v(新→舊), col, ax:'L'|'R', fmt, dfmt}]，dates 新→舊。左軸＝大戶比例、右軸＝股東人數。
  // 日期軸標籤數：照圖寬決定（手機窄，每個標籤約 48px），避免標籤互相蓋住（2026-12-19）
  function axStep(n, span){ return Math.max(Math.max(1, Math.round((n - 1) / 6)), Math.ceil(n / Math.max(2, Math.floor(span / 48)))); }
  function tdCombo(S, dates){
    if (!S.length) return '<div class="pempty">三個都關掉了，勾上面的開關看走勢。</div>';
    var n = dates.length, dd = dates.slice().reverse();
    var ser = S.map(function(x){ return {x: x, v: x.v.slice().reverse()}; });
    var W = _pw || 760, H = 250, PT = 26, PB = 30, hasL = S.some(function(x){ return x.ax === 'L'; });
    // 右軸（2026-11-06 加集保總張數）：每一條右軸的線各自一套刻度（張、人單位不同），刻度並排在右邊、字用那條線的顏色
    var RK = [];
    S.forEach(function(x){ if (x.ax === 'R'){ var a0 = x.pr ? 'P' : x.k; if (RK.indexOf(a0) < 0) RK.push(a0); } });
    var PL = FN_PL, PR = RK.length ? 14 + 58 * RK.length : 18;
    var X = function(k){ return PL + (k + .5) * (W - PL - PR) / Math.max(1, n); };
    _tdGeo = {W: W, PL: PL, PR: PR};
    var axOf = function(x){ return x.ax === 'L' ? 'L' : x.pr ? 'P' : x.k; };
    var tick = function(key){
      var all = [];
      ser.forEach(function(s){ if (axOf(s.x) === key) s.v.forEach(function(y){ if (y != null) all.push(y); }); });
      if (!all.length) return null;
      var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), pad = (hi - lo) * 0.12 || Math.abs(hi) * 0.01 || 1;
      if (sdOK() && (key === 'L' || key === 'P')) return niceTicks(0, hi * 1.05, 4);   // 人數、持有率都從 0 起
      return niceTicks(lo - pad, hi + pad, 4);
    };
    var TK = {L: tick('L')};
    RK.forEach(function(k){ TK[k] = tick(k); });
    var Y = function(key, y){ var tk = TK[key]; return H - PB - (y - tk[0]) / (tk[1] - tk[0]) * (H - PT - PB); };
    var BB = H - PB;
    var g = '', y, i;
    var base = TK.L ? 'L' : RK[0], tb = TK[base];
    for (y = tb[0]; y <= tb[1] + tb[2] / 2; y += tb[2])
      g += '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + Y(base, y).toFixed(1) + '" y2="' + Y(base, y).toFixed(1) + '" class="ryg"/>';
    ['L'].concat(RK).forEach(function(key, j){
      var tk = TK[key]; if (!tk) return;
      var sx = S.filter(function(x){ return axOf(x) === key; })[0], xa = key === 'L' ? PL - 8 : W - PR + 8 + 58 * (j - 1);
      for (y = tk[0]; y <= tk[1] + tk[2] / 2; y += tk[2])
        g += '<text x="' + xa + '" y="' + (Y(key, y) + 4).toFixed(1) + '" class="rya"' + (key === 'L' || sdOK() ? '' : ' style="fill:' + sx.col + '"') + ' text-anchor="' + (key === 'L' ? 'end' : 'start') + '">' + sx.fmt(y, true) + '</text>';
    });
    if (sdOK()){
      if (TK.L) g += '<text x="' + (PL - 8) + '" y="' + (PT - 10) + '" class="rya" text-anchor="end">人數</text>';
      if (TK.P) g += '<text x="' + (W - PR + 8) + '" y="' + (PT - 10) + '" class="rya" text-anchor="start">持有率</text>';
    }
    var step = axStep(n, W - PL - PR);
    for (i = 0; i < n; i += step) if (n - 1 - i >= step * 0.8)
      g += '<text x="' + X(i).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + mmdd(dd[i]) + '</text>';
    g += '<text x="' + X(n - 1).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + mmdd(dd[n - 1]) + '</text>';
    // 線下色塊（2026-11-05 使用者設計稿）：大戶比例兩條各自往下填自己的顏色（上深下淺），股東人數那條虛線不填；先畫色塊、線疊在上面
    ser.forEach(function(s){
      if (s.x.ax === 'R' || sdOK()) return;
      var P = [];
      s.v.forEach(function(y, k){ if (y != null) P.push([X(k), Y(axOf(s.x), y)]); });
      if (P.length < 2) return;
      var gid = 'tdfill' + s.x.k;
      g += '<defs><linearGradient id="' + gid + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="' + s.x.col + '" stop-opacity=".22"/><stop offset="1" stop-color="' + s.x.col + '" stop-opacity=".02"/></linearGradient></defs>' +
        '<path d="' + smoothD(P) + ' L' + P[P.length - 1][0].toFixed(1) + ' ' + (H - PB) + ' L' + P[0][0].toFixed(1) + ' ' + (H - PB) + ' Z" fill="url(#' + gid + ')" stroke="none"/>';
    });
    // 2026-12-23 使用者（Eddie）：總股東人數改柱狀圖、透明度提高 30%（不透明度 .7），先畫在最底，折線疊在上面
    var bw = Math.max(3, Math.min(sdOK() ? 44 : 28, (W - PL - PR) / Math.max(1, n) * (sdOK() ? 0.72 : 0.6)));
    ser.forEach(function(s){
      if (s.x.k !== 'holders') return;
      s.v.forEach(function(y, k){
        if (y == null) return;
        var yy = Y(axOf(s.x), y);
        g += '<rect x="' + (X(k) - bw / 2).toFixed(1) + '" y="' + yy.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(0, BB - yy).toFixed(1) + '" fill="' + s.x.col + '"' + (sdOK() ? ' stroke="#9FB3BD" stroke-width=".8"' : ' fill-opacity=".7"') + '/>';
      });
    });
    ser.forEach(function(s){
      var P = [];
      s.v.forEach(function(y, k){ if (y != null) P.push([X(k), Y(axOf(s.x), y)]); });
      if (s.x.k === 'holders') return;
      if (P.length > 1) g += '<path d="' + smoothD(P) + '" fill="none" stroke="' + s.x.col + '" stroke-width="' + (s.x.w || 2.2) + '" stroke-linejoin="round"' + (s.x.ax === 'R' && !s.x.pr ? ' stroke-dasharray="6 3"' : '') + '/>';
      s.v.forEach(function(y, k){
        if (y != null) g += '<circle class="hcpt' + (k === n - 1 ? ' last' : '') + '" data-k="' + k + '" cx="' + X(k).toFixed(1) + '" cy="' + Y(axOf(s.x), y).toFixed(1) + '" r="' + (sdOK() ? 4.5 : s.x.w ? (s.x.w * 0.6 + 2).toFixed(1) : 3.5) + '" fill="' + (sdOK() ? '#fff' : s.x.col) + '"' + (sdOK() ? ' stroke="' + s.x.col + '" stroke-width="2.5"' : '') + '/>';
      });
    });
    // 點上的數值（2026-11-06 使用者參考圖）：有勾的數列標最近 N 週（labGet('td')）；同一週比例線最高那條標在點上方、其他標下方，右軸的線用空心框
    var LO = labGet('td', TD_OFF), sp = n > 1 ? (W - PL - PR) / (n - 1) : 999;
    for (var kk = n - 1; kk >= 0 && !sdOK(); kk--){
      g += labStack(X(kk), ser.filter(function(s){ return s.x.ax === 'L' && s.v[kk] != null && labOn(LO, TDN[s.x.k], kk, n, sp); })
        .map(function(s){ return {y: Y('L', s.v[kk]), txt: s.x.fmt(s.v[kk]), col: s.x.col}; }), PL, W - PR);
      ser.forEach(function(s){
        if (s.x.ax !== 'R' || s.v[kk] == null || !labOn(LO, TDN[s.x.k], kk, n, sp)) return;
        var yy = Y(axOf(s.x), s.v[kk]);
        var up = yy > PT + 30;
        // 2026-12-23 使用者（只限名單內）：兩條持有率線靠得近時，數值標籤擠在一起——高的那條標在點上方、低的那條標在點下方
        if (sdOK() && s.x.pr){ var ysk = ser.filter(function(r){ return r.x.pr && r.v[kk] != null; }).map(function(r){ return Y(axOf(r.x), r.v[kk]); }); up = yy <= Math.min.apply(null, ysk); }
        g += labTag(X(kk), yy, s.x.fmt(s.v[kk]), s.x.col, up, false, PL, W - PR);
      });
    }
    return hcChart(W, H, PT, PB, dd.map(function(d, k){ return X(k); }), g, function(k){
      return '<div class="ryth">' + esc(dd[k]) + '</div>' + ser.map(function(s){
        var v = s.v[k], pv = k ? s.v[k - 1] : null, ch = (v != null && pv != null) ? v - pv : null;
        return '<div class="r3"><span><i class="tddot" style="background:' + s.x.col + '"></i>' + s.x.lab + '</span><b>' + (v == null ? '—' : s.x.fmt(v)) + '</b>' +
          (ch == null ? '' : '<em class="' + (ch === 0 || s.x.dfmt.neutral ? '' : (ch > 0) === (s.x.dfmt.up !== false) ? 'up' : 'dn') + '">' + s.x.dfmt(ch) + '</em>') + '</div>';
      }).join('');
    });
  }
  // 集保走勢圖：series／dates 是新→舊（跟 t.p1000 一樣），畫的時候反過來
  function tdChart(series, dates, label, fmt, dfmt, col, gid){
    var v = [], dd = [], i;
    for (i = series.length - 1; i >= 0; i--) if (series[i] != null){ v.push(series[i]); dd.push(dates[i]); }
    if (v.length < 2) return '<div class="pempty">資料不足兩週，還畫不出走勢。</div>';
    var lo = Math.min.apply(null, v), hi = Math.max.apply(null, v), pad = (hi - lo) * 0.12 || Math.abs(hi) * 0.01 || 1;
    var tk = niceTicks(lo - pad, hi + pad, 4);
    var W = _pw || 760, H = 230, PL = 64, PR = 18, PT = 14, PB = 30;   // 照面板實際寬度畫，不等比放大（2026-10-27）
    var X = function(k){ return PL + k * (W - PL - PR) / (v.length - 1); };
    var Y = function(y){ return H - PB - (y - tk[0]) / (tk[1] - tk[0]) * (H - PT - PB); };
    var g = '';
    for (var y = tk[0]; y <= tk[1] + tk[2] / 2; y += tk[2])
      g += '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" class="ryg"/>' +
           '<text x="' + (PL - 8) + '" y="' + (Y(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + fmt(y, true) + '</text>';
    var step = axStep(v.length, W - PL - PR);
    for (i = 0; i < v.length; i += step)
      if (v.length - 1 - i >= step * 0.8)                  // 最後一天下面另外標（靠右對齊），這裡不重複
        g += '<text x="' + X(i).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + mmdd(dd[i]) + '</text>';
    g += '<text x="' + X(v.length - 1).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="end">' + mmdd(dd[v.length - 1]) + '</text>';
    var P = v.map(function(y, k){ return [X(k), Y(y)]; }), line = smoothD(P);
    var area = line + ' L' + X(v.length - 1).toFixed(1) + ' ' + (H - PB) + ' L' + X(0).toFixed(1) + ' ' + (H - PB) + ' Z';
    var inner = '<defs><linearGradient id="' + gid + '" x1="0" y1="0" x2="0" y2="1">' +
        '<stop offset="0" style="stop-color:' + col + ';stop-opacity:.28"/><stop offset="1" style="stop-color:' + col + ';stop-opacity:0"/></linearGradient></defs>' + g +
      '<path d="' + area + '" fill="url(#' + gid + ')"/>' +
      '<path d="' + line + '" fill="none" stroke="' + col + '" stroke-width="2.4" stroke-linejoin="round"/>' +
      v.map(function(y, k){
        return '<circle class="hcpt' + (k === v.length - 1 ? ' last' : '') + '" data-k="' + k + '" cx="' + X(k).toFixed(1) + '" cy="' + Y(y).toFixed(1) + '" r="4" fill="' + col + '"/>';
      }).join('');
    return hcChart(W, H, PT, PB, v.map(function(y, k){ return X(k); }), inner, function(k){
      var ch = k ? v[k] - v[k - 1] : null;
      return '<div class="ryth">' + esc(dd[k]) + '</div>' +
             '<div><span>' + label + '</span><b>' + fmt(v[k]) + '</b></div>' +
             (ch == null ? '' : '<div><span>較前一週</span><em class="' + (ch === 0 ? '' : (ch > 0) === (dfmt.up !== false) ? 'up' : 'dn') + '">' + dfmt(ch) + '</em></div>');
    });
  }

  // unit：頁尾顯示的單位（集保是「週」、融資融券是「天」）。
  // 每個點加 <title>，與每日資金圖一致——同一個面板裡兩種行為會讓人以為壞了。
  function mini(series, dates, label, hint, goodUp, fmt, unit){
    unit = unit || '週';
    var v = [], dd = [], i;
    for (i = series.length - 1; i >= 0; i--){
      if (series[i] != null){ v.push(series[i]); dd.push(dates[i]); }
    }
    if (v.length < 2) return '';
    var lo = Math.min.apply(null, v), hi = Math.max.apply(null, v), sp = (hi - lo) || 1;
    var W = _pw || 540, H = _pw ? 170 : 132, PL = 6, PR = 62, PT = 12, PB = 18;
    function X(k){ return PL + k * (W - PL - PR) / (v.length - 1); }
    function Y(y){ return H - PB - (y - lo) / sp * (H - PT - PB); }

    var rising = v[v.length-1] >= v[0];
    var good = goodUp ? rising : !rising;
    // 依方向上色（漲紅跌綠），不再依「好壞」。原本融資下降算 good 畫成綠色，
    // 碰巧跟紅漲綠跌一致；直接看方向就不用繞 goodUp 一圈。
    var col = rising ? 'var(--rise)' : 'var(--fall)';

    var d = v.map(function(y,k){ return (k?'L':'M') + X(k).toFixed(1) + ' ' + Y(y).toFixed(1); }).join(' ');
    var area = d + ' L ' + X(v.length-1).toFixed(1) + ' ' + (H-PB) + ' L ' + X(0).toFixed(1) + ' ' + (H-PB) + ' Z';

    var lastX = X(v.length-1), lastY = Y(v[v.length-1]);

    // 最高/最低水平參考線，右側標值。
    // 最新值自己已經標在點旁邊（.mnow），若參考線標籤落得太近就不畫，
    // 否則兩個數字會疊在一起（最新值剛好是最高或最低時必定發生）。
    var g = '<line x1="'+PL+'" x2="'+(W-PR)+'" y1="'+Y(hi).toFixed(1)+'" y2="'+Y(hi).toFixed(1)+'" class="mgl"/>'+
            '<line x1="'+PL+'" x2="'+(W-PR)+'" y1="'+Y(lo).toFixed(1)+'" y2="'+Y(lo).toFixed(1)+'" class="mgl"/>';
    if (Math.abs(Y(hi) - lastY) > 11){
      g += '<text x="'+(W-PR+4)+'" y="'+(Y(hi)+3).toFixed(1)+'" class="mlab">'+fmt(hi)+'</text>';
    }
    if (Math.abs(Y(lo) - lastY) > 11){
      g += '<text x="'+(W-PR+4)+'" y="'+(Y(lo)+3).toFixed(1)+'" class="mlab">'+fmt(lo)+'</text>';
    }
    // 整欄都能觸發的透明感應帶。
    // 原本 <title> 只掛在半徑 2.1px 的圓點上，游標得正好壓在那個點才有讀數，
    // 實際上要對準 26 個小點幾乎是不可能的（使用者回報「一定要移到線圖上」）。
    // 每個資料點給一條與繪圖區等高的矩形，水平覆蓋到與鄰點的中線——
    // 這樣滑過圖的任何高度都讀得到，而且永遠有且只有一個點被選中。
    // flowChart 的折線模式本來就是這樣做的，這裡補上，兩張圖行為才一致。
    var hit = v.map(function(y,k){
      var x0 = k ? (X(k-1)+X(k))/2 : X(0) - 4;
      var x1 = (k < v.length-1) ? (X(k)+X(k+1))/2 : X(k) + 4;
      return '<rect class="mhit" x="'+x0.toFixed(1)+'" y="'+PT+'" width="'+(x1-x0).toFixed(1)+
             '" height="'+(H-PT-PB)+'">'+
             '<title>'+esc(dd[k])+'　'+label+' '+fmt(y)+'</title></rect>';
    }).join('');

    var dots = v.map(function(y,k){
      var last = (k === v.length-1);
      return '<circle cx="'+X(k).toFixed(1)+'" cy="'+Y(y).toFixed(1)+'" r="'+(last?4:2.1)+
             '" fill="'+col+'" opacity="'+(last?1:.45)+'">'+
             '<title>'+esc(dd[k])+'　'+label+' '+fmt(y)+'</title></circle>'; }).join('') +
      '<text x="'+(lastX+7).toFixed(1)+'" y="'+(lastY+4).toFixed(1)+'" class="mnow" fill="'+col+'">'+
      fmt(v[v.length-1])+'</text>';

    var delta = v[v.length-1] - v[0];
    return '<div class="mwrap">'+
      '<div class="mhd"><span class="mnm">'+label+'</span>'+
        '<span class="mdl '+(good?'up':'down')+'">'+(delta>0?'+':'')+fmt(delta, true)+
        '<i>'+hint+'</i></span></div>'+
      '<svg viewBox="0 0 '+W+' '+H+'">'+g+
        '<path d="'+area+'" fill="'+col+'" opacity=".09"/>'+
        '<path d="'+d+'" fill="none" stroke="'+col+'" stroke-width="1.8" '+
        'stroke-linejoin="round" stroke-linecap="round"/>'+dots+hit+'</svg>'+
      '<div class="mft"><span>'+esc(dd[0])+'</span>'+
        '<span>'+esc(dd[Math.floor((dd.length-1)/2)])+'</span>'+
        '<span>'+dd.length+' '+unit+'</span>'+
        '<span>'+esc(dd[dd.length-1])+'</span></div></div>';
  }

  function bindFlowBtns(){
    bindFlowZoom();
    [].forEach.call(document.querySelectorAll('.fbtn'), function (b){
      b.onclick = function (){
        _flowRange = parseInt(b.getAttribute('data-r'), 10) || 0;
        var wrap = document.getElementById('flowwrap');
        if (!wrap) return;
        wrap.innerHTML = flowBoxHTML();
        bindHC();            // 新版每日資金圖的浮動框
        bindFlowBtns();      // 新按鈕要重綁
        bindHover();         // 新圖表的滑過即時顯示也要重綁
      };
    });
  }

  // 滑過柱子／折線即時把該日數值寫進圖表標頭。
  // 每個點本來就有 SVG 原生 <title>，但那要停留約一秒才跳出，使用者會以為沒有。
  function bindHover(){
    [].forEach.call(document.querySelectorAll('.mwrap'), function (w){
      var dl = w.querySelector('.mdl');
      if (!dl || w.__hb) return;
      var base = dl.innerHTML;
      w.__hb = true;
      w.addEventListener('mouseover', function (e){
        var el = e.target;
        var t = el && el.getElementsByTagName ? el.getElementsByTagName('title')[0] : null;
        if (t) dl.textContent = t.textContent;
      });
      w.addEventListener('mouseleave', function (){ dl.innerHTML = base; });
    });
  }

  // 融資餘額走勢。原本這一區只有當日數字，但「1,153 張」單看沒有意義——
  // 要知道是增是減、增了多久。三大籌碼支柱裡法人與集保都有圖，只有這裡沒有。
  // 用 mini() 而非 flowChart：融資餘額恆為正且變動幅度小，
  // flowChart 會強制把 0 畫進值域，整條線會被壓成頂部一條平線，看不出變化。
  // 融資餘額走勢（2026-11-05 使用者設計稿）：一張卡，右上 1個月／3個月／全部，綠線＋線下色塊，右上角「區間變化」，線尾標最新張數。
  // _mgR＝看幾天（0＝全部），每次開面板回到全部
  var _mgR = 0, _mgId = null;
  function mgTrendHTML(id){
    _mgId = id;
    if (!ctx.dayStock || !ctx.dates || ctx.dates.length < 3) return '';
    var ds = ctx.dates.slice().sort(), v = [], dd = [];
    ds.forEach(function(dt){ var y = ctx.dayStock(dt, id); if (y && y.mg != null){ v.push(y.mg); dd.push(dt); } });
    if (v.length < 3) return '';
    if (_mgR && v.length > _mgR){ v = v.slice(-_mgR); dd = dd.slice(-_mgR); }
    var N = v.length, W = _pw || 760, H = 250, PL = 58, PR = 70, PT = 16, PB = 30;
    var lo = Math.min.apply(null, v), hi = Math.max.apply(null, v), tk = niceTicks(lo - (hi - lo) * .1, hi + (hi - lo) * .1 || hi + 1, 4);
    var X = function(k){ return PL + k * (W - PL - PR) / Math.max(1, N - 1); }, Y = function(y){ return H - PB - (y - tk[0]) / (tk[1] - tk[0]) * (H - PT - PB); };
    var g = '', y;
    for (y = tk[0]; y <= tk[1] + tk[2] / 2; y += tk[2])
      g += '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" class="ryg"/><text x="' + (PL - 8) + '" y="' + (Y(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + cm(y) + '</text>';
    g += '<text x="' + PL + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="start">' + esc(dd[0]) + '</text>' +
         '<text x="' + ((PL + W - PR) / 2).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + N + ' 天</text>' +
         '<text x="' + (W - PR) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="end">' + esc(dd[N - 1]) + '</text>';
    var P = v.map(function(y, k){ return [X(k), Y(y)]; }), chg = v[N - 1] - v[0], col = '#1E9E5A';
    g += '<defs><linearGradient id="mgfill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="' + col + '" stop-opacity=".22"/><stop offset="1" stop-color="' + col + '" stop-opacity=".02"/></linearGradient></defs>' +
      '<path d="' + smoothD(P) + ' L' + P[N - 1][0].toFixed(1) + ' ' + (H - PB) + ' L' + P[0][0].toFixed(1) + ' ' + (H - PB) + ' Z" fill="url(#mgfill)"/>' +
      '<path d="' + smoothD(P) + '" fill="none" stroke="' + col + '" stroke-width="2.2" stroke-linejoin="round"/>' +
      P.map(function(pt, k){ return '<circle class="hcpt' + (k === N - 1 ? ' last' : '') + '" data-k="' + k + '" cx="' + pt[0].toFixed(1) + '" cy="' + pt[1].toFixed(1) + '" r="4" fill="' + col + '"/>'; }).join('');
    // 點上數值（2026-11-06 使用者）：「數值」選單決定標哪一段；選「不標」時才照舊在線尾標最新張數（綠色對話框）
    var LOt = labGet('mgt'), spm = N > 1 ? (W - PL - PR) / (N - 1) : 999;
    if (LOt.n){
      P.forEach(function(pt, k){ if (labOn(LOt, '融資餘額', k, N, spm)) g += labTag(pt[0], pt[1], cm(v[k]), col, true, true, PL, W - PR); });
    } else {
      var lt = cm(v[N - 1]), bw = lt.length * 9 + 20, bx = Math.min(W - bw - 2, P[N - 1][0] + 10), by = P[N - 1][1] - 30;
      g += '<g class="mgcall"><rect x="' + bx.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + bw + '" height="24" rx="6"/><text x="' + (bx + bw / 2).toFixed(1) + '" y="' + (by + 16.5).toFixed(1) + '" text-anchor="middle">' + lt + '</text></g>';
    }
    var tabs = [[20, '1 個月'], [60, '3 個月'], [0, '全部']].map(function(r){ return '<button class="tdtab' + (_mgR === r[0] ? ' on' : '') + '" data-mgz="' + r[0] + '">' + r[1] + '</button>'; }).join('');
    return '<div class="pisub mgtrend"><div class="pisubh"><i class="pisico mgico"></i>融資餘額走勢<span class="fzbtns">' + tabs + '</span></div>' +
      '<div class="mgtop"><span class="mgunit">融資餘額（張）</span>' + labCtl('mgt', ['融資餘額'], '天') + '<span class="mgchg">區間變化 <b class="' + (chg > 0 ? 'up' : chg < 0 ? 'down' : '') + '">' + (chg > 0 ? '+' : '') + cm(chg) + '</b></span></div>' +
      hcChart(W, H, PT, PB, P.map(function(pt){ return pt[0]; }), g, function(k){
        var pv = k ? v[k - 1] : null, d1 = pv == null ? null : v[k] - pv;
        // 2026-11-06 使用者：「較前一日」放在數字右邊（同一行）
        return '<div class="ryth">' + esc(dd[k]) + '</div><div class="r4"><span>融資餘額</span><b>' + cm(v[k]) + ' 張</b>' +
          (d1 == null ? '' : '<span class="tqk">較前一日</span><em class="' + (d1 > 0 ? 'up' : d1 < 0 ? 'dn' : '') + '">' + (d1 > 0 ? '+' : '') + cm(d1) + '</em>') + '</div>';
      }) + '</div>';
  }
  document.addEventListener('click', function(e){
    var b = e.target.closest && e.target.closest('[data-mgz]');
    if (!b) return;
    _mgR = +b.getAttribute('data-mgz');
    var w = document.getElementById('mgwrap');
    if (w && _mgId){ w.innerHTML = mgTrendHTML(_mgId); bindHC(); }
  });
  function marginChart(id){
    if (!ctx.dayStock || !ctx.dates || ctx.dates.length < 3) return '';
    var ds = ctx.dates.slice().sort().reverse();      // mini() 吃「新到舊」
    var v = [], dd = [];
    ds.forEach(function (dt){
      var y = ctx.dayStock(dt, id);
      v.push(y && y.mg != null ? y.mg : null);
      dd.push(dt);
    });
    if (v.filter(function (a){ return a != null; }).length < 3) return '';
    // goodUp=false：融資減少才是好事（散戶槓桿退場），與本區塊的顏色邏輯一致
    return mini(v, dd, '融資餘額', '區間變化', false, function (y){ return cm(y); }, '天');
  }

  function close(){
    noteSave();                                   // 個股筆記還沒存的先送出（內容在函式裡先取好，畫面清掉也照樣存）
    if (window._kLiveT){ clearInterval(window._kLiveT); window._kLiveT = null; }   // K 線盤中即時停掉
    kVolKill();
    _pw = null;
    closeViewer();
    var m = document.getElementById('pmodal');
    if (m) m.innerHTML = '';
    document.body.style.overflow = '';
  }

  // 快速跳轉列（2026-10-28 使用者）：個股頁很長，上方放一排「K 線／法人資金／集保…」，點了捲到那一段；捲動時黏在頂端。
  // 段落直接從畫面上的 .psech 標題抓（有哪段就列哪段，K 線、分點這些本機才有的段落線上版自動不列）。
  // 交接版（HANDOVER，2026-11-09 使用者給同事的內容）：個股頁不提供的區塊，畫好之後整段拿掉（跳轉鈕也就不會出現）
  var HV_HIDE = {'藏鋒 AI 報告': 1, '券商報告': 1, '獲利預期': 1, '買賣訊號': 1, '選股條件歷史': 1, '產業輪動觀測': 1, '同業損益基期比較': 1, '個股筆記': 1, '主力分點': 1};   // 主力分點：2026-11-09 使用者決定交接版不附分點資料
  function hvTrim(card){
    if (!(typeof HANDOVER !== 'undefined' && HANDOVER)) return;
    [].forEach.call(card.querySelectorAll('.psec > .psech[data-nav]'), function(h){
      if (HV_HIDE[h.getAttribute('data-nav')]){ var s = h.parentNode; if (s.parentNode) s.parentNode.removeChild(s); }
    });
  }
  function pNav(){
    var card = document.getElementById('pcard'), bg = document.getElementById('pbg');
    if (!card || !bg) return;
    hvTrim(card);
    var old = document.getElementById('pnav'); if (old) old.parentNode.removeChild(old);
    var panes = card.querySelectorAll('.pvpane').length > 0;
    // .pgrp＝幾段合成一顆跳轉鈕（歷史損益數據、產業輪動觀測），鈕指到第一段
    var inGrp = function(h){ var g = h.closest('.pgrp'); return g && g.querySelector('.psec > .psech') !== h; };
    var hs = [].slice.call(card.querySelectorAll('.psec > .psech')).filter(function(h){ return !h.closest('.pvpane.off') && !h.closest('.fngrp.off') && !inGrp(h) && !h.closest('[data-pane="note"]'); });   // 筆記頁只有一段，不用跳轉鈕；基本資訊只列目前那一組
    if (hs.length < 3 && !panes) return;
    var lab = function(h){ var g = h.closest('.pgrp'), t = ''; if (g) return g.getAttribute('data-nav'); if (h.getAttribute('data-nav')) return h.getAttribute('data-nav'); [].forEach.call(h.childNodes, function(n){ if (n.nodeType === 3) t += n.textContent; }); return t.replace(/^.*·\s*/, '').trim(); };
    var nav = document.createElement('div');
    nav.className = 'pnavbar' + (panes ? ' two' : ''); nav.id = 'pnav';   // 2026-11-10 使用者：分頁（基本資訊…）一行、下面一條線、組別選單＋段落鈕另一行
    // 2026-11-02 使用者：基本面改名「基本資訊」放最前面；同日再改順序 基本資訊、選股時機、企業價值、資金心理
    // 2026-11-03 使用者：資金心理後面加「個股筆記」
    nav.innerHTML = (panes ? '<span class="pvsw">' + [['basic', '基本資訊'], ['time', '選股時機'], ['val', '企業價值'], ['fund', '資金心理'], ['note', '個股筆記']].filter(function(v){ return !_US || card.querySelector('[data-pane="' + v[0] + '"]'); }).filter(function(v){ return !(typeof HANDOVER !== 'undefined' && HANDOVER) || /^(basic|val|fund)$/.test(v[0]); }).map(function(v){
        return '<button class="pvbtn' + (pView() === v[0] ? ' on' : '') + '" data-pv="' + v[0] + '">' + v[1] + '</button>'; }).join('') + '</span>' : '') +
      (panes ? '<div class="pnr2" id="pnr2">' : '') +
      (function(){
        var gs = pView() === 'basic' ? [].slice.call(card.querySelectorAll('[data-pane="basic"] .fngrp')) : [];
        if (gs.length < 2) return '';
        var cur = (card.querySelector('[data-pane="basic"] .fngrp:not(.off)') || gs[0]).getAttribute('data-grp');
        return '<span class="fngsel"><select id="fngsel" title="切換要看哪一組">' + gs.map(function(g){ var n = g.getAttribute('data-grp'); return '<option' + (n === cur ? ' selected' : '') + '>' + esc(n) + '</option>'; }).join('') + '</select></span>';
      })() +
      hs.map(function(h, k){ return '<button data-pn="' + k + '">' + esc(lab(h) || ('第 ' + (k + 1) + ' 段')) + '</button>'; }).join('') +
      '<button class="pntop" data-pn="top" title="回到最上面">↑ 頂端</button>' + (panes ? '</div>' : '');
    var head = card.querySelector('.phead');
    // 2026-11-03 使用者：代號／股名／收盤價／漲跌／星號＋這一排跳轉鈕要永久置頂 → 兩個一起包進 .pstick 黏在頂端
    var stick = document.getElementById('pstick');
    if (head && !stick){
      stick = document.createElement('div'); stick.className = 'pstick'; stick.id = 'pstick';
      head.parentNode.insertBefore(stick, head); stick.appendChild(head);
    }
    var pinfo = document.getElementById('pinfo');
    if (stick && pinfo && pinfo.parentNode !== stick) stick.insertBefore(pinfo, head ? head.nextSibling : null);
    stick ? stick.appendChild(nav) : card.insertBefore(nav, card.firstChild);
    var gsel = document.getElementById('fngsel');
    if (gsel) gsel.onchange = function(){
      var v = gsel.value;
      try { localStorage.setItem('glacier_fngrp', v); } catch (e) {}
      [].forEach.call(card.querySelectorAll('[data-pane="basic"] .fngrp'), function(g){ g.classList.toggle('off', g.getAttribute('data-grp') !== v); });
      bg.scrollTo({top: 0});
      pNav();
    };
    [].forEach.call(nav.querySelectorAll('[data-pv]'), function(b){
      b.onclick = function(){
        var v = b.getAttribute('data-pv');
        _pvOv = null;
        try { localStorage.setItem('glacier_pview', v); } catch (e) {}
        [].forEach.call(card.querySelectorAll('.pvpane'), function(p){ p.classList.toggle('off', p.getAttribute('data-pane') !== v); });
        bg.scrollTo({top: 0});
        pNav();
        if (v === 'note') noteLoad();
      };
    });
    // 2026-11-06 使用者：基本資訊上面的按鈕（營收、利潤率、費用率、EPS）不要往下捲，改成「換頁」：一次只顯示一段，點哪顆就換成哪段。
    // 記得上次看哪段（_bSec＝按鈕上的字），換股票、重開個股頁照舊；其他分頁維持往下捲
    // 同日使用者又改回：基本資訊也要整頁上下捲動、按鈕往下跳（所有個股頁都能捲）→ 換頁模式關掉（isB 恆為 false，程式留著）
    var isB = false;
    var bShow = function(k){
      hs.forEach(function(h, j){ var s = h.closest('.psec'); if (s) s.style.display = j === k ? '' : 'none'; });
      [].forEach.call(nav.querySelectorAll('[data-pn]'), function(o){ o.classList.toggle('on', o.getAttribute('data-pn') === String(k)); });
      _bSec = lab(hs[k]);
    };
    if (isB){
      var bk = 0; hs.forEach(function(h, j){ if (lab(h) === _bSec) bk = j; });
      bShow(bk);
    } else {
      [].forEach.call(card.querySelectorAll('[data-pane="basic"] .psec'), function(s){ s.style.display = ''; });
    }
    [].forEach.call(nav.querySelectorAll('[data-pn]'), function(b){
      b.onclick = function(){
        var k = b.getAttribute('data-pn');
        _pjSeq++;                                                 // 使用者自己點了跳轉：剛打開時排好的「晚一點再對一次」取消
        if (k === 'top'){ bg.scrollTo({top: 0, behavior: 'smooth'}); return; }
        if (isB){ bShow(+k); bg.scrollTo({top: 0}); return; }
        var h = hs[+k], y = h.getBoundingClientRect().top - bg.getBoundingClientRect().top + bg.scrollTop - (stick || nav).offsetHeight - 8;
        bg.scrollTo({top: Math.max(0, y), behavior: 'smooth'});
      };
    });
    // 捲動時把目前所在的那一段亮起來，並讓它在跳轉列裡看得到（手機上跳轉列會左右滑）
    var bts = [].slice.call(nav.querySelectorAll('[data-pn]')), cur = -2;
    var mark = function(){
      if (isB) return;                                          // 基本資訊是換頁，亮哪顆由 bShow 決定
      var lim = nav.getBoundingClientRect().bottom + 24, k = -1;
      hs.forEach(function(h, j){ if (h.getBoundingClientRect().top <= lim) k = j; });
      if (k === cur) return;
      cur = k;
      bts.forEach(function(b, j){ b.classList.toggle('on', j === k); });
      var sc = document.getElementById('pnr2') || nav;   // 兩行時第二行自己左右捲
      if (k >= 0 && bts[k].scrollIntoView) { var nl = sc.scrollLeft, bl = bts[k].offsetLeft - (sc === nav ? 0 : sc.offsetLeft); if (bl < nl || bl + bts[k].offsetWidth > nl + sc.clientWidth) sc.scrollLeft = bl - 8; }
    };
    if (bg._pnavScroll) bg.removeEventListener('scroll', bg._pnavScroll);
    bg._pnavScroll = mark; bg.addEventListener('scroll', mark, {passive: true}); mark();
  }

  // 同業損益基期比較（2026-10-31 同事同事）：同一個產業別的全年或近四季損益，只吃財報數字（月營收補的不算）。
  // 橘底＝同組最低 3 檔（營收、毛利率、營益率、淨利率）；營運槓桿簡易指標（毛利率 ÷ 營益率）標最高 3 檔。
  // 2026-11-06 使用者：時間段只留 當季／近四季／近一年，放標題列右上角（取代子產業名稱）；記在這台電腦
  var PEER_OPT = [['Q1', '當季'], ['T4', '近四季'], ['Y1', '近一年']], _peerLab = '';
  function peerY(){ var v = null; try { v = localStorage.getItem('glacier_peer_y'); } catch (e) {} return v === 'Q1' || v === 'Y1' ? v : 'T4'; }
  function peerSeg(){ var y = peerY(); return '<span class="fnseg ppseg">' + PEER_OPT.map(function(o){ return '<button class="' + (o[0] === y ? 'on' : '') + '" data-ppy="' + o[0] + '">' + o[1] + '</button>'; }).join('') + '</span>'; }
  // 自訂族群（2026-11-07 使用者）：子產業分得不夠細時，自己組族群。跟產業輪動頁的「自訂族群」是同一份（loadCustom／saveCustom），
  // 一個族群一份成員，裡面每一檔打開個股頁都看到同一張表；一檔可以在好幾個族群裡。
  // 每一檔「現在看哪一組」記在這台電腦（glacier_peer_src＝{股號: 族群名稱}，''＝子產業）；沒選過的、有自訂族群就先看自訂的
  var _ppEdit = false, _ppAt = 'peer', _ppMsg = '', _rotX = null, _ppNew = false;   // _ppAt：正在哪一區編輯（peer／rot），同一時間只開一個編輯列；_ppNew：正在輸入新族群名稱
  function cgAll(){ return typeof loadCustom === 'function' ? loadCustom() : []; }
  function cgOf(id){ return cgAll().filter(function(g){ return (g.members || []).some(function(m){ return m[0] === id; }); }); }
  function peerSrcAll(){ try { return JSON.parse(localStorage.getItem('glacier_peer_src') || '{}') || {}; } catch (e) { return {}; } }
  function peerSrc(id){
    var A = peerSrcAll(), G = cgOf(id);
    if (Object.prototype.hasOwnProperty.call(A, id)){ if (A[id] === '' || G.some(function(g){ return g.name === A[id]; })) return A[id]; }
    return G.length ? G[0].name : '';
  }
  function peerSrcSet(id, name){ var A = peerSrcAll(); A[id] = name; try { localStorage.setItem('glacier_peer_src', JSON.stringify(A)); } catch (e) {} }
  // 現在看的自訂族群的成員（看子產業時＝null）
  function peerMine(id){ var s = peerSrc(id); if (!s) return null; var g = cgAll().filter(function(x){ return x.name === s; })[0]; return g ? g.members.map(function(m){ return m[0]; }) : null; }
  // 改「現在看的那個族群」的成員（大家共用）；成員裡拿掉了自己 → 這一檔改看子產業
  function cgSetMembers(name, ids){
    var list = cgAll(), g = list.filter(function(x){ return x.name === name; })[0];
    if (!g) return;
    g.members = ids.map(function(i){ return [i, stockName(i)]; });
    if (typeof saveCustom === 'function') saveCustom(list);
  }
  function peerMineSet(id, L){ var s = peerSrc(id); if (s && L) cgSetMembers(s, L); }
  function cgCreate(id, name){
    var list = cgAll(), n = name, k = 2;
    while (list.some(function(x){ return x.name === n; })) n = name + '（' + (k++) + '）';
    list.push({name: n, members: [[id, stockName(id)]]});
    if (typeof saveCustom === 'function') saveCustom(list);
    peerSrcSet(id, n);
    return n;
  }
  // 改名（2026-11-07 使用者：每個都叫一樣的名字會亂）：同名就加（2）；每一檔記的「現在看哪一組」跟著換名字
  function cgRename(old, name){
    name = String(name || '').trim();
    if (!name || name === old) return old;
    var list = cgAll(), g = list.filter(function(x){ return x.name === old; })[0];
    if (!g) return old;
    var n = name, k = 2;
    while (list.some(function(x){ return x !== g && x.name === n; })) n = name + '（' + (k++) + '）';
    g.name = n;
    if (typeof saveCustom === 'function') saveCustom(list);
    var A = peerSrcAll(); Object.keys(A).forEach(function(s){ if (A[s] === old) A[s] = n; });
    try { localStorage.setItem('glacier_peer_src', JSON.stringify(A)); } catch (e) {}
    return n;
  }
  var _ppRen = false;
  function cgDelete(name){ var list = cgAll().filter(function(x){ return x.name !== name; }); if (typeof saveCustom === 'function') saveCustom(list); }
  // 比較對象切換列（同業損益表、產業輪動觀測都放一條，兩邊同步）：子產業｜自訂族群…｜＋ 新增自訂族群
  function peerSrcBar(id, at){
    var s = peerSrc(id), sec = secOfStock(id), G = cgOf(id);
    return '<div class="ppsrc"><span class="ppsrcl">比較對象</span>' +
      '<button class="ppsrcb' + (s === '' ? ' on' : '') + '" data-ppsrc="">子產業' + (sec && sec !== '未分類' ? '：' + esc(sec) : '') + '</button>' +
      G.map(function(g){ return '<button class="ppsrcb cg' + (s === g.name ? ' on' : '') + '" data-ppsrc="' + esc(g.name) + '">自訂：' + esc(g.name) + '（' + g.members.length + '）</button>'; }).join('') +
      (_ppNew === at ? '<span class="ppnew"><input class="ppedin" id="ppnewin" placeholder="新族群名稱" maxlength="20"><button class="pkmb" data-ppnewgo="1">建立</button><button class="pkmb" data-ppnew="1">取消</button></span>'
              : '<button class="ppsrcb add" data-ppnew="1" title="建立一個新的自訂族群，先放這一檔，再加入要比的公司">＋ 新增自訂族群</button>') +
      '</div>';
  }
  function peerDefault(id){
    var hd = (typeof BUNDLE !== 'undefined' && BUNDLE.hidden) || {};
    var sec = secOfStock(id); if (!sec || sec === '未分類') sec = (hd[id] || [])[2] || '';
    var mem = (parMembers()[sec] || []).filter(function(i){ return inUniverse(i); });
    if (mem.indexOf(id) < 0) mem.push(id);
    return mem;
  }
  // ── 右側快速切換清單（2026-12-22 使用者：像 TradingView 右邊的清單，左邊形態圖、右邊自選清單／同族群，點一檔就切換）──
  // 自選清單沿用自選頁那一份（favStore，順序＝自選頁拖曳調好的順序）；同族群沿用同業比較那一組（子產業或自訂族群）。
  // 寬螢幕並排；窄螢幕收成抽屜（右邊「清單」鈕）。選的分頁、清單記在這台瀏覽器。
  var _sdScroll = 0, _sdList = -1;
  // 對外版先只給名單帳號（GitHub 變數 US_SHOW，同美股那三個帳號；見 template 的 US_OK）：側欄與量價整張版面一起開關；本機預覽一律顯示
  function sdOK(){ return typeof US_OK === 'undefined' || !!US_OK; }
  function sdTabGet(id){
    var t = ''; try { t = localStorage.getItem('glacier_sd_tab') || ''; } catch (e) {}
    return t === 'peer' ? 'peer' : 'fav';
  }
  function sdQ(i){
    var lq = phLiveQ(i), y = byId[i] || {};
    return lq ? {p: lq.p, c: lq.chg, nm: y.name} : {p: y.price, c: y.chg, nm: y.name};
  }
  // ── 自選清單板塊（2026-12-24 使用者：像 TradingView，一張清單分成幾個可折疊的板塊）──
  // 存法：同一張清單 L 多一個 bl＝[{n: 名稱, ids: [...], off: 折疊}]、col＝{股號: 顏色編號}；L.ids 仍是全部股票（板塊順序接起來），
  // 舊版、自選頁、官網會員同步都只認 ids，所以舊資料沒有 bl 就自動變成單一板塊，新資料舊版也讀得到。
  var SD_COL = ['#E0524E', '#E8903C', '#D9B93A', '#4FA36B', '#3E8FC4', '#7A64C8', '#B0668F'];
  var _sdSub = null, _sdSubFor = '', _sdHi = '', _sdQ = false, _sdAct = 0, _sdRen = -1, _sdAddBl = 0, _sdDrag = null, _sdFoldT = 0;
  function sdListK(o, id){
    var k = _sdList;
    if (!(k >= 0 && k < o.lists.length)){
      k = o.cur;
      if (id) for (var j = 0; j < o.lists.length; j++) if (o.lists[j].ids.indexOf(id) >= 0){ k = j; break; }
    }
    return k;
  }
  function sdBl(o, k){
    var L = o.lists[k], inL = {}, seen = {}, lost = [];
    L.ids.forEach(function(i){ inL[i] = 1; });
    var bl = (Array.isArray(L.bl) ? L.bl : []).filter(function(b){ return b && Array.isArray(b.ids); }).map(function(b){
      return {n: String(b.n || '板塊'), off: !!b.off, ids: b.ids.filter(function(i){ if (!inL[i] || seen[i]) return false; seen[i] = 1; return true; })};
    });
    L.ids.forEach(function(i){ if (!seen[i]){ seen[i] = 1; lost.push(i); } });
    if (!bl.length) bl = [{n: '板塊 1', off: false, ids: []}];
    if (lost.length) bl[0].ids = lost.concat(bl[0].ids);
    L.bl = bl;
    return bl;
  }
  function sdSave(o, k){
    var L = o.lists[k];
    if (Array.isArray(L.bl)) L.ids = [].concat.apply([], L.bl.map(function(b){ return b.ids; }));
    favPut(o);
    if (typeof view !== 'undefined' && view === 'fav' && typeof renderFav === 'function') renderFav();
  }
  function sdChg(ids){
    var s = 0, c = 0;
    ids.forEach(function(i){ var v = sdQ(i).c; if (v != null){ s += v; c++; } });
    return c ? s / c : null;
  }
  function sdSecOf(i){
    var sec = secOfStock(i);
    if (!sec || sec === '未分類'){ var hd = (typeof BUNDLE !== 'undefined' && BUNDLE.hidden) || {}; sec = (hd[i] || [])[2] || ''; }
    return sec;
  }
  function sdSecs(){ return (D.sectors || []).map(function(s){ return s.name; }); }
  function sdMembers(sec){
    var mem = ((parMembers()[sec]) || []).filter(function(i){ return inUniverse(i); });
    mem.sort(function(a, b){ var qa = sdQ(a).c, qb = sdQ(b).c; return (qb == null ? -1e9 : qb) - (qa == null ? -1e9 : qa); });
    return mem;
  }
  function sdRow(i, id, L, tab){
    var q = sdQ(i), cl = L && L.col && L.col[i] ? SD_COL[L.col[i] - 1] : '', inl = L ? L.ids.indexOf(i) >= 0 : false;
    return '<div class="psr' + (i === id ? ' on' : '') + (i === _sdHi ? ' hi' : '') + (tab === 'peer' ? ' pspr' : '') + '" draggable="' + (tab === 'fav' ? 'true' : 'false') + '" data-psid="' + esc(i) + '" title="' + esc((q.nm || stockName(i)) + ' ' + i) + '">' +
      (cl ? '<span class="pscol" style="background:' + cl + '"></span>' : '') +
      '<span class="psn"><b>' + esc(q.nm || stockName(i)) + '</b><i>' + esc(i) + '</i></span>' +
      '<span class="psp">' + (q.p == null ? DASH : esc(q.p)) + '</span><span class="psg ' + sgn(q.c) + '">' + (q.c == null ? DASH : n(q.c, 2) + '%') + '</span>' +
      (tab === 'fav' ? '<button class="psrx" data-sdrx="' + esc(i) + '" title="從清單移除">&#10005;</button>' :
        '<button class="psad' + (inl ? ' on' : '') + '" data-sdadd="' + esc(i) + '" title="' + (inl ? '已在自選清單，點選可調整板塊' : '加入自選清單') + '">' + (inl ? '&#10003;' : '+') + '</button>') + '</div>';
  }
  function sdFavBody(id, o, k){
    var bl = sdBl(o, k), L = o.lists[k];
    return bl.map(function(b, bi){
      var av = sdChg(b.ids);
      var hd = '<div class="psb" draggable="true" data-bi="' + bi + '"><span class="psbar">' + (b.off ? '&#9656;' : '&#9662;') + '</span>' +
        (_sdRen === bi ? '<input class="psbin" id="psbin" value="' + esc(b.n) + '" maxlength="20">' : '<span class="psbn" title="雙擊改名">' + esc(b.n) + '</span><button class="psbe" data-sdbe="' + bi + '" title="改名">&#9998;</button>') +
        '<span class="psbc">' + b.ids.length + ' 檔' + (av == null ? '' : '　<em class="' + sgn(av) + '">' + n(av, 2) + '%</em>') + '</span>' +
        '<button class="psba" data-sdba="' + bi + '" title="加入股票到這個板塊">+</button>' +
        (bl.length > 1 ? '<button class="psbd" data-sdbd="' + bi + '" title="刪除這個板塊">&#10005;</button>' : '') + '</div>';
      var body = b.off ? '' : '<div class="psbb" data-bi="' + bi + '">' + (b.ids.length ? b.ids.map(function(i){ return sdRow(i, id, L, 'fav'); }).join('') : '<div class="psbempty">拖曳股票放到這裡</div>') + '</div>';
      return '<div class="psbw" data-bw="' + bi + '">' + hd + body + '</div>';
    }).join('') + '<button class="psbnew" data-sdbnew="1">+ 新增板塊</button>';
  }
  function sdInner(id){
    var tab = sdTabGet(id), o = favStore(), k = sdListK(o, id), head, body, sub;
    if (tab === 'peer'){
      var sec = _sdSub || sdSecOf(id), mem = sdMembers(sec), L = o.lists[k];
      if (!_sdSub && mem.indexOf(id) < 0 && sec) mem.push(id);
      var cnt = function(s){ return ((parMembers()[s]) || []).filter(function(i){ return inUniverse(i); }).length; };
      sub = '<div class="pssub"><input class="pssec" id="pssec" list="pssdl" value="' + esc(sec ? sec + '（' + mem.length + '）' : '') + '" placeholder="選擇子產業" title="選擇子產業（可輸入文字搜尋）" autocomplete="off">' +
        '<datalist id="pssdl">' + sdSecs().map(function(s){ return '<option value="' + esc(s + '（' + cnt(s) + '）') + '"></option>'; }).join('') + '</datalist></div>';
      body = '<div class="pshd"><span>股票</span><span>最新價</span><span>今日漲跌</span><span></span></div>' +
        '<div class="psl" id="psl">' + (mem.length ? mem.map(function(i){ return sdRow(i, id, L, 'peer'); }).join('') : '<div class="psempty">沒有同族群的股票</div>') + '</div>';
    } else {
      sub = '<div class="pssub"><select id="pssel" title="切換自選清單">' + o.lists.map(function(L, j){ return '<option value="' + j + '"' + (j === k ? ' selected' : '') + '>' + esc(L.n) + '（' + L.ids.length + '）</option>'; }).join('') + '</select>' +
        '<button class="psall" data-sdall="1" title="全部折疊／展開">&#8693;</button></div>';
      body = '<div class="pshd"><span>股票</span><span>最新價</span><span>今日漲跌</span></div><div class="psl" id="psl">' + sdFavBody(id, o, k) + '</div>';
    }
    head = '<div class="pstabs"><button data-sdt="fav"' + (tab === 'fav' ? ' class="on"' : '') + '>自選清單</button><button data-sdt="peer"' + (tab === 'peer' ? ' class="on"' : '') + '>子產業</button>' +
      '<button class="pssb" data-sdsrch="1" title="搜尋股票、子產業" aria-label="搜尋"><svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="8.5" cy="8.5" r="5.5"/><path d="M13 13l4.5 4.5"/></svg></button>' +
      '<button class="psfold" data-sdfold="1" title="收合右邊的清單（要再開，按上面標題列的「展開清單」）">收合</button><button class="psx" data-sdclose="1" title="收起">&#10005;</button></div>';
    var sq = tab === 'peer' && _sdQ ? '<div class="pssq"><input id="pssqi" placeholder="股票名稱、股號或子產業" autocomplete="off"><div class="pssres" id="pssres"></div></div>' : '';
    return head + sq + sub + body;
  }
  function sdHTML(id){
    if (_sdSubFor !== id){ _sdSubFor = id; _sdSub = null; _sdHi = ''; _sdQ = false; _sdRen = -1; }
    return '<aside class="pside" id="pside">' + sdInner(id) + '</aside>';
  }
  function sdPaint(id){
    var a = document.getElementById('pside'); if (!a) return;
    var l0 = document.getElementById('psl');
    if (l0 && l0.scrollTop) _sdScroll = l0.scrollTop;
    a.innerHTML = sdInner(id);
    var cur = a.querySelector('.psr.hi') || a.querySelector('.psr.on'), l = document.getElementById('psl');
    if (l){ if (_sdScroll) l.scrollTop = _sdScroll; if (cur && (cur.offsetTop < l.scrollTop || cur.offsetTop + cur.offsetHeight > l.scrollTop + l.clientHeight)) l.scrollTop = Math.max(0, cur.offsetTop - l.clientHeight / 2); }
    var ri = document.getElementById('psbin'); if (ri){ ri.focus(); ri.select(); }
    var qi = document.getElementById('pssqi'); if (qi){ qi.focus(); sdSearchPaint(id); }
  }
  // ── 搜尋（子產業分頁）：同時找股票與子產業；點一列或按 Enter 直接切到那個子產業 ──
  function sdUni(){
    var ds = BUNDLE.dates, c = (BUNDLE.days[ds[ds.length - 1]] || {}).stocks || {}, hd = BUNDLE.hidden || {}, out = Object.keys(c);
    Object.keys(hd).forEach(function(i){ if (!c[i]) out.push(i); });
    return out;
  }
  function sdNorm(t){ return String(t || '').toUpperCase().replace(/臺/g, '台').replace(/[ *＊]/g, ''); }
  function sdFind(v, lim){
    var q = sdNorm(v); if (!q) return [];
    var U = sdUni(), out = [];
    if (/^[0-9A-Z]+$/.test(q)){
      var ex = U.filter(function(i){ return i === v.trim().toUpperCase(); }), pf = U.filter(function(i){ return i.indexOf(q) === 0 && ex.indexOf(i) < 0; }).sort();
      out = ex.concat(pf);
    }
    var nm = U.map(function(i){ return [i, sdNorm(stockName(i))]; });
    var a1 = nm.filter(function(x){ return x[1] === q; }), a2 = nm.filter(function(x){ return x[1].indexOf(q) === 0 && x[1] !== q; }), a3 = nm.filter(function(x){ return x[1].indexOf(q) > 0; });
    a1.concat(a2, a3).forEach(function(x){ if (out.indexOf(x[0]) < 0) out.push(x[0]); });
    return out.slice(0, lim || 30);
  }
  var _sdRes = [];
  function sdSearchPaint(id){
    var box = document.getElementById('pssres'), inp = document.getElementById('pssqi'); if (!box || !inp) return;
    var v = inp.value, o = favStore(), L = o.lists[sdListK(o, id)], res = [];
    if (sdNorm(v)){
      var q = sdNorm(v);
      sdSecs().filter(function(s){ return sdNorm(s).indexOf(q) >= 0; }).slice(0, 8).forEach(function(s){ res.push({t: 'sec', sec: s}); });
      sdFind(v, 20).forEach(function(i){ res.push({t: 'stk', id: i}); });
    }
    _sdRes = res;
    if (_sdAct >= res.length) _sdAct = 0;
    box.innerHTML = res.map(function(r, j){
      if (r.t === 'sec') return '<div class="pssri' + (j === _sdAct ? ' act' : '') + '" data-sdgo="' + j + '"><span class="pssrn"><b>' + esc(r.sec) + '</b><i>子產業</i></span><span class="pssrc">' + ((parMembers()[r.sec]) || []).filter(function(i){ return inUniverse(i); }).length + ' 檔</span></div>';
      var qq = sdQ(r.id), sec = sdSecOf(r.id), inl = L.ids.indexOf(r.id) >= 0;
      return '<div class="pssri' + (j === _sdAct ? ' act' : '') + '" data-sdgo="' + j + '"><span class="pssrn"><b>' + esc(stockName(r.id)) + ' <u>' + esc(r.id) + '</u></b><i>' + (sec ? '子產業：' + esc(sec) + ' &rsaquo;' : '尚未分類') + '</i></span>' +
        '<span class="psg ' + sgn(qq.c) + '">' + (qq.c == null ? DASH : n(qq.c, 2) + '%') + '</span><button class="psad' + (inl ? ' on' : '') + '" data-sdadd="' + esc(r.id) + '" title="' + (inl ? '已在自選清單，點選可調整板塊' : '加入自選清單') + '">' + (inl ? '&#10003;' : '+') + '</button></div>';
    }).join('');
    var act = box.querySelector('.pssri.act'); if (act && act.scrollIntoView) act.scrollIntoView({block: 'nearest'});
  }
  function sdGo(j, id){
    var r = _sdRes[j]; if (!r) return;
    var sec = r.t === 'sec' ? r.sec : sdSecOf(r.id);
    if (!sec) return;
    _sdSub = sec; _sdHi = r.t === 'stk' ? r.id : ''; _sdQ = false; _sdScroll = 0;
    try { localStorage.setItem('glacier_sd_tab', 'peer'); } catch (er) {}
    sdPaint(id);
  }
  // ── 把股票加進哪個板塊的小選單（子產業分頁的「＋」）──
  function sdMenuClose(){ var m = document.getElementById('psmenu'); if (m) m.remove(); var c = document.getElementById('psctx'); if (c) c.remove(); }
  function sdMenu(btn, sid, id){
    sdMenuClose();
    var m = document.createElement('div'); m.id = 'psmenu'; m.className = 'psmenu';
    var paint = function(){
      var o = favStore(), k = sdListK(o, id), bl = sdBl(o, k);
      m.innerHTML = '<div class="psmh">加入「' + esc(o.lists[k].n) + '」的板塊</div>' + bl.map(function(b, bi){
        var on = b.ids.indexOf(sid) >= 0;
        return '<button class="psmi' + (on ? ' on' : '') + '" data-mb="' + bi + '"><span>' + (on ? '&#10003;' : '') + '</span>' + esc(b.n) + '<i>' + b.ids.length + '</i></button>';
      }).join('') + '<button class="psmi psmnew" data-mnew="1"><span>+</span>新增板塊</button>';
    };
    paint();
    document.body.appendChild(m);
    var r = btn.getBoundingClientRect(), w = 230;
    m.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.right - w)) + 'px';
    m.style.top = Math.min(window.innerHeight - m.offsetHeight - 8, r.bottom + 4) + 'px';
    m.onclick = function(e){
      e.stopPropagation();
      var t = e.target.closest ? e.target.closest('[data-mb],[data-mnew]') : null; if (!t) return;
      var o = favStore(), k = sdListK(o, id), bl = sdBl(o, k);
      if (t.hasAttribute('data-mnew')){
        var nm = window.prompt('新板塊的名稱', '板塊 ' + (bl.length + 1)); if (nm == null) return;
        bl.push({n: nm.trim().slice(0, 20) || '板塊 ' + (bl.length + 1), off: false, ids: [sid]});
      } else {
        var b = bl[+t.getAttribute('data-mb')], p = b.ids.indexOf(sid);
        if (p >= 0) b.ids.splice(p, 1); else b.ids.push(sid);
      }
      sdSave(o, k); paint(); sdPaint(id);
    };
  }
  // ── 加入股票視窗（自選清單分頁）：選板塊、輸入股號或名稱，每筆一個「＋」，加入變勾、勾勾再點就移除；Enter 加第一筆，↑↓ 選其他列 ──
  function sdAddClose(){ var m = document.getElementById('psadd'); if (m) m.remove(); }
  function sdAddOpen(id, bi){
    sdAddClose(); sdMenuClose();
    var o0 = favStore(), k0 = sdListK(o0, id), bl0 = sdBl(o0, k0);
    _sdAddBl = bi >= 0 && bi < bl0.length ? bi : 0;
    var m = document.createElement('div'); m.id = 'psadd'; m.className = 'psaddbg';
    m.innerHTML = '<div class="psaddbox" role="dialog" aria-label="加入股票"><div class="psaddh"><b>加入股票</b><button class="psaddx" data-ax="1" aria-label="關閉">&#10005;</button></div>' +
      '<div class="psaddr"><span>加到板塊</span><select id="psaddbl">' + bl0.map(function(b, j){ return '<option value="' + j + '"' + (j === _sdAddBl ? ' selected' : '') + '>' + esc(b.n) + '</option>'; }).join('') + '</select></div>' +
      '<input id="psaddq" placeholder="輸入股號或名稱" autocomplete="off" title="Enter 加入第一筆，上下鍵選其他列，可連續加入"><div class="psaddl" id="psaddl"></div></div>';
    document.body.appendChild(m);
    var act = 0, res = [];
    var paint = function(){
      var inp = document.getElementById('psaddq'), o = favStore(), k = sdListK(o, id), L = o.lists[k];
      res = sdFind(inp.value, 30);
      if (act >= res.length) act = 0;
      document.getElementById('psaddl').innerHTML = res.map(function(i, j){
        var q = sdQ(i), inl = L.ids.indexOf(i) >= 0;
        return '<div class="psari' + (j === act ? ' act' : '') + '" data-ai="' + j + '"><span class="psarn"><b>' + esc(stockName(i)) + '</b><i>' + esc(i) + '</i></span><span class="psg ' + sgn(q.c) + '">' + (q.c == null ? DASH : n(q.c, 2) + '%') + '</span>' +
          '<button class="psad' + (inl ? ' on' : '') + '" data-aadd="' + j + '" title="' + (inl ? '點選從清單移除' : '加入') + '">' + (inl ? '&#10003;' : '+') + '</button></div>';
      }).join('');
      var ac = document.querySelector('#psaddl .psari.act'); if (ac && ac.scrollIntoView) ac.scrollIntoView({block: 'nearest'});
    };
    var toggle = function(sid, forceAdd){
      var o = favStore(), k = sdListK(o, id), bl = sdBl(o, k), L = o.lists[k], at = -1;
      bl.forEach(function(b, j){ if (b.ids.indexOf(sid) >= 0) at = j; });
      if (at >= 0){
        if (forceAdd) return false;
        bl[at].ids.splice(bl[at].ids.indexOf(sid), 1);
      } else {
        var b = bl[Math.min(_sdAddBl, bl.length - 1)]; b.ids.push(sid);
      }
      sdSave(o, k); sdPaint(id);
      return true;
    };
    var inp = document.getElementById('psaddq');
    inp.oninput = function(){ act = 0; paint(); };
    inp.onkeydown = function(e){
      if (e.key === 'Escape'){ e.preventDefault(); e.stopPropagation(); sdAddClose(); return; }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp'){ e.preventDefault(); e.stopPropagation(); if (res.length) act = (act + (e.key === 'ArrowDown' ? 1 : res.length - 1)) % res.length; paint(); return; }
      if (e.key === 'Enter'){
        e.preventDefault(); e.stopPropagation();
        var sid = res[act]; if (!sid) return;
        if (toggle(sid, true)){ inp.value = ''; act = 0; }
        paint(); inp.focus();
      }
    };
    m.onclick = function(e){
      var t = e.target;
      if (t === m || (t.closest && t.closest('[data-ax]'))){ sdAddClose(); return; }
      var b = t.closest ? t.closest('[data-aadd]') : null;
      if (b){ toggle(res[+b.getAttribute('data-aadd')], false); paint(); inp.focus(); }
    };
    m.onchange = function(e){ if (e.target && e.target.id === 'psaddbl') _sdAddBl = +e.target.value; };
    paint(); inp.focus();
  }
  // ── 右鍵選單（自選清單的股票）：標記顏色、加到另一個清單、加入比較圖、從清單移除 ──
  function sdCtx(row, ev, id){
    sdMenuClose();
    var sid = row.getAttribute('data-psid'), o = favStore(), k = sdListK(o, id), L = o.lists[k];
    var m = document.createElement('div'); m.id = 'psctx'; m.className = 'psmenu psctx';
    var cur = L.col && L.col[sid] || 0;
    m.innerHTML = '<div class="psmh">' + esc(stockName(sid)) + ' ' + esc(sid) + '</div><div class="psctxc">' +
      SD_COL.map(function(c, j){ return '<button class="psctxs' + (cur === j + 1 ? ' on' : '') + '" data-cc="' + (j + 1) + '" style="background:' + c + '" title="標記顏色" aria-label="標記顏色"></button>'; }).join('') + '</div>' +
      (o.lists.length > 1 ? '<div class="psmh psmh2">加到另一個清單</div>' + o.lists.map(function(X, j){
        return j === k ? '' : '<button class="psmi' + (X.ids.indexOf(sid) >= 0 ? ' on' : '') + '" data-cl="' + j + '"><span>' + (X.ids.indexOf(sid) >= 0 ? '&#10003;' : '') + '</span>' + esc(X.n) + '</button>';
      }).join('') : '') +
      '<button class="psmi psmcmp" data-cmp="1"><span></span>加入比較圖</button><button class="psmi psmrm" data-rm="1"><span></span>從清單移除</button>';
    document.body.appendChild(m);
    m.style.left = Math.max(8, Math.min(window.innerWidth - 230 - 8, ev.clientX)) + 'px';
    m.style.top = Math.max(8, Math.min(window.innerHeight - m.offsetHeight - 8, ev.clientY)) + 'px';
    m.onclick = function(e){
      e.stopPropagation();
      var t = e.target.closest ? e.target.closest('button') : null; if (!t) return;
      var o2 = favStore(), k2 = sdListK(o2, id), L2 = o2.lists[k2]; sdBl(o2, k2);
      if (t.hasAttribute('data-cc')){
        var c = +t.getAttribute('data-cc'); L2.col = L2.col || {};
        if (L2.col[sid] === c) delete L2.col[sid]; else L2.col[sid] = c;
        sdSave(o2, k2); sdMenuClose(); sdPaint(id); return;
      }
      if (t.hasAttribute('data-cl')){
        var X = o2.lists[+t.getAttribute('data-cl')], p = X.ids.indexOf(sid);
        if (p >= 0) X.ids.splice(p, 1); else X.ids.unshift(sid);
        sdSave(o2, k2); sdMenuClose(); sdPaint(id); return;
      }
      if (t.hasAttribute('data-cmp')){ sdMenuClose(); if (typeof cmpOpenStock === 'function') cmpOpenStock(sid, window.KDM && KDM[sid] === 'otc' ? 'otc' : 'tx'); return; }
      if (t.hasAttribute('data-rm')){ sdRemove(sid, id); sdMenuClose(); }
    };
  }
  function sdRemove(sid, id){
    var o = favStore(), k = sdListK(o, id), bl = sdBl(o, k);
    bl.forEach(function(b){ var p = b.ids.indexOf(sid); if (p >= 0) b.ids.splice(p, 1); });
    sdSave(o, k); sdPaint(id);
  }
  // ── 拖拉：股票（板塊內排序、拖到別的板塊；拖到板塊標題＝放最後）、板塊本身 ──
  function sdDragClear(){ [].forEach.call(document.querySelectorAll('#pside .dtop,#pside .dbot,#pside .dinto'), function(x){ x.classList.remove('dtop', 'dbot', 'dinto'); }); }
  function sdDrop(id, tgt, before){
    var d = _sdDrag; if (!d) return;
    var o = favStore(), k = sdListK(o, id), bl = sdBl(o, k);
    if (d.t === 'b'){
      var mv = bl.splice(d.bi, 1)[0], at = tgt.bi > d.bi ? tgt.bi - 1 : tgt.bi;
      if (!before) at++;
      bl.splice(Math.max(0, Math.min(bl.length, at)), 0, mv);
    } else {
      var fb = bl[d.bi]; if (!fb) return;
      var p = fb.ids.indexOf(d.id); if (p < 0) return;
      fb.ids.splice(p, 1);
      var tb = bl[tgt.bi];
      if (tgt.id){
        var q = tb.ids.indexOf(tgt.id); if (q < 0) q = tb.ids.length - 1;
        tb.ids.splice(before ? q : q + 1, 0, d.id);
      } else tb.ids.push(d.id);
    }
    sdSave(o, k); sdPaint(id);
  }
  function sdBind(id){
    var card = document.getElementById('pcard'), a = document.getElementById('pside'), f = document.getElementById('psfab');
    if (!card || !a) return;
    sdPaint(id);
    // 2026-12-23 Eddie（08a3b423）：寬螢幕也能把右邊清單「收合清單」，圖放大；收起後右邊出現「清單」鈕可再展開（記在這台瀏覽器）
    // 2026-12-23 Eddie（6c2cd0a9）：「收合清單」鈕放在最上面標題列右邊（✕ 旁），展開的清單從標題列下面開始、跟量價型態並排
    try { card.classList.toggle('sdoff', localStorage.getItem('glacier_sd_off') === '1'); } catch (er) {}
    var fh = document.getElementById('psfoldh');
    // 2026-12-23 使用者：「展開清單」鈕複製「↑ 頂端」的膠囊樣式，靠在它右邊（沒有頂端鈕時留在標題列）
    // 2026-12-23 使用者：藏鋒資本 LOGO、關閉、收合清單固定在視窗右上角（寬螢幕時放進 #pright，窄螢幕放回原位）
    var pr = document.getElementById('pright');
    if (!pr){ pr = document.createElement('div'); pr.id = 'pright'; pr.className = 'pright'; pr.innerHTML = '<div class="prtop"></div>'; card.appendChild(pr); }
    var sdPR = function(){
      var pr = document.getElementById('pright'); if (!pr) return;
      var hd = document.querySelector('#pstick .phead'), nv = document.getElementById('pnav'), tp = pr.querySelector('.prtop');
      // 只在標題列（.phead）和 #pright 裡找：圖上的浮水印也叫 phbrand，不能抓到它（縮放視窗來回跨過 1200 時曾因此冒出兩個 LOGO）
      var pick = function(sel){ return (hd && hd.querySelector(sel)) || (tp && tp.querySelector(sel)) || (nv && nv.querySelector(sel)) || pr.querySelector(sel); };
      var br = pick('.phbrand'), sp = pick('.phsep'), cl = pick('.pclose'), fb = pick('.psfoldh');
      if (!hd || !br || !sp || !cl || !tp) return;
      // 2026-12-23 使用者：「展開／收合清單」鈕右邊切齊量價型態藍色 BAR → 一律放在頁籤列最右邊（頁籤列右緣＝藍條右緣）
      if (window.innerWidth >= 1200){ tp.appendChild(br); tp.appendChild(sp); tp.appendChild(cl); }
      else { hd.appendChild(br); hd.appendChild(sp); hd.appendChild(cl); }
      // bb7545aa Eddie：寬螢幕「收合／展開清單」鈕移到最右邊（右側清單上方、右緣對齊清單），窄螢幕維持放在頁籤列
      if (fb){ if (window.innerWidth >= 1200) pr.appendChild(fb); else if (nv) nv.appendChild(fb); fb.style.top = ''; }
      // 2026-12-26 Duke：寬視窗（90% 縮放這類）頁籤併進最上列時，鈕對齊下方藍色「量價型態」工具列；頁籤在第二列時維持原位
      var tb = nv && nv.getBoundingClientRect(), bb = br.getBoundingClientRect();
      card.classList.toggle('psmerge', window.innerWidth >= 1200 && !!tb && tb.width > 0 && tb.top < bb.bottom - 10);
    };
    var tp0 = document.querySelector('#pnav .pntop'); if (fh) fh.classList.add('pnfoldh');
    sdPR(); setTimeout(sdPR, 300); setTimeout(sdPR, 1200); window.addEventListener('resize', sdPR);
    try { var nv0 = document.getElementById('pnav'); if (nv0 && window.ResizeObserver) new ResizeObserver(sdPR).observe(nv0); } catch (er) {}
    // 2026-12-23 使用者：所屬產業可折疊，折疊鈕放在星號旁邊（記在這台瀏覽器）
    var fw = document.querySelector('#pcard .pfavw'), pib = document.getElementById('pifold');
    if (fw && !pib){
      pib = document.createElement('button'); pib.type = 'button'; pib.id = 'pifold'; pib.className = 'pifold'; pib.title = '收起／展開所屬產業';
      fw.parentNode.insertBefore(pib, fw.nextSibling);
    }
    if (pib){
      var piSet = function(off){ card.classList.toggle('pioff', off); pib.textContent = off ? '所屬產業 ▾' : '所屬產業 ▴'; };
      // 2026-12-23 使用者：所屬產業預設收起；展開後產業內容放在按鈕後方（同一列）
      var pin = document.getElementById('pinfo'); if (pin) pib.parentNode.insertBefore(pin, pib.nextSibling);
      try { piSet(localStorage.getItem('glacier_pi_on') !== '1'); } catch (er) { piSet(true); }
      pib.onclick = function(e){
        e.stopPropagation(); var off = !card.classList.contains('pioff'); piSet(off);
        try { localStorage.setItem('glacier_pi_on', off ? '0' : '1'); } catch (er) {}
        try { window.dispatchEvent(new Event('resize')); } catch (er) {}
        sdPsh();
      };
    }
    // 2026-12-23 使用者：右邊清單的表頭對齊左邊「量價型態」那條藍條——側欄從頂端表頭的下緣開始（高度隨所屬產業展開／收起、視窗寬度變）
    var sdPsh = function(){ var st = document.getElementById('pstick'); if (st) card.style.setProperty('--psh', st.offsetHeight + 'px'); };
    sdPsh(); setTimeout(sdPsh, 300);
    window.addEventListener('resize', sdPsh);
    try { var stk = document.getElementById('pstick'); if (stk && window.ResizeObserver) new ResizeObserver(sdPsh).observe(stk); } catch (er) {}
    var sdNarrow = function(){ return window.innerWidth < 1200; };
    var sdFit = function(){ if (fh) fh.textContent = sdNarrow() ? '自選清單' : card.classList.contains('sdoff') ? '展開清單' : '收合清單'; };   // 2026-12-23 使用者：展開、收合都在頂端右邊同一顆鈕   // 2026-12-23 Eddie（9aee7117）：頂端右側的鈕，窄螢幕叫「自選清單」開抽屜   // 2026-12-23 使用者：側欄對齊整張卡片頂端（跟股名同高），收合鈕在側欄標題條上，收起後才在最上面標題列出現「展開清單」
    sdFit();
    var sdFold = function(){ var off = !card.classList.contains('sdoff'); card.classList.toggle('sdoff', off); try { localStorage.setItem('glacier_sd_off', off ? '1' : '0'); } catch (er) {} sdFit(); };
    if (fh) fh.onclick = function(e){ if (sdNarrow()){ e.stopPropagation(); card.classList.toggle('sdopen'); } else sdFold(); };
    if (f) f.onclick = function(e){ e.stopPropagation(); card.classList.toggle('sdopen'); };
    if (!window._sdMenuBound){
      window._sdMenuBound = 1;
      document.addEventListener('click', function(e){ if (!(e.target.closest && e.target.closest('#psmenu,#psctx,[data-sdadd]'))) sdMenuClose(); });
      window.addEventListener('scroll', sdMenuClose, true);
    }
    var sdRenGo = function(ok){
      var inp = document.getElementById('psbin'); if (!inp || _sdRen < 0) return;
      var bi = _sdRen, v = inp.value.trim().slice(0, 20); _sdRen = -1;
      if (ok && v){ var o = favStore(), k = sdListK(o, id), bl = sdBl(o, k); if (bl[bi]){ bl[bi].n = v; sdSave(o, k); } }
      sdPaint(id);
    };
    a.onclick = function(e){
      var t = e.target.closest ? e.target.closest('[data-sdt],[data-psid],[data-sdclose],[data-sdfold],[data-sdsrch],[data-sdadd],[data-sdrx],[data-sdbe],[data-sdba],[data-sdbd],[data-sdbnew],[data-sdall],[data-sdgo],.psb') : null;
      if (!t) return;
      if (t.hasAttribute('data-sdfold')){ sdFold(); return; }
      if (t.hasAttribute('data-sdclose')){ card.classList.remove('sdopen'); return; }
      if (t.hasAttribute('data-sdt')){ try { localStorage.setItem('glacier_sd_tab', t.getAttribute('data-sdt')); } catch (er) {} _sdScroll = 0; _sdQ = false; _sdRen = -1; sdPaint(id); return; }
      if (t.hasAttribute('data-sdsrch')){
        if (sdTabGet(id) === 'fav'){ sdAddOpen(id, _sdAddBl); return; }
        _sdQ = !_sdQ; sdPaint(id); return;
      }
      if (t.hasAttribute('data-sdgo')){ sdGo(+t.getAttribute('data-sdgo'), id); return; }
      if (t.hasAttribute('data-sdadd')){ e.stopPropagation(); sdMenu(t, t.getAttribute('data-sdadd'), id); return; }
      if (t.hasAttribute('data-sdrx')){ e.stopPropagation(); sdRemove(t.getAttribute('data-sdrx'), id); return; }
      if (t.hasAttribute('data-sdbe')){ _sdRen = +t.getAttribute('data-sdbe'); sdPaint(id); return; }
      if (t.hasAttribute('data-sdba')){ sdAddOpen(id, +t.getAttribute('data-sdba')); return; }
      if (t.hasAttribute('data-sdbd')){
        var bi = +t.getAttribute('data-sdbd'), o = favStore(), k = sdListK(o, id), bl = sdBl(o, k);
        if (bl.length <= 1) return;
        if (bl[bi].ids.length && !window.confirm('刪除板塊「' + bl[bi].n + '」？裡面 ' + bl[bi].ids.length + ' 檔會一併從這張清單移除。')) return;
        bl.splice(bi, 1); sdSave(o, k); sdPaint(id); return;
      }
      if (t.hasAttribute('data-sdbnew')){
        var o2 = favStore(), k2 = sdListK(o2, id), bl2 = sdBl(o2, k2), l = document.getElementById('psl'), keep = l ? l.scrollTop : 0;
        bl2.push({n: '板塊 ' + (bl2.length + 1), off: false, ids: []});
        sdSave(o2, k2); _sdScroll = keep; sdPaint(id); return;
      }
      if (t.hasAttribute('data-sdall')){
        var o3 = favStore(), k3 = sdListK(o3, id), bl3 = sdBl(o3, k3), off = !bl3.every(function(b){ return b.off; });
        bl3.forEach(function(b){ b.off = off; }); sdSave(o3, k3); sdPaint(id); return;
      }
      if (t.classList.contains('psb')){
        if (e.target.closest && e.target.closest('input')) return;
        var bi2 = +t.getAttribute('data-bi');
        if (e.detail > 1) return;
        clearTimeout(_sdFoldT);
        _sdFoldT = setTimeout(function(){
          var o4 = favStore(), k4 = sdListK(o4, id), bl4 = sdBl(o4, k4);
          if (bl4[bi2]){ bl4[bi2].off = !bl4[bi2].off; sdSave(o4, k4); sdPaint(id); }
        }, 230);
        return;
      }
      var to = t.getAttribute('data-psid'), l2 = document.getElementById('psl');
      if (l2) _sdScroll = l2.scrollTop;
      if (to && to !== id) open(to, false);
    };
    a.ondblclick = function(e){
      var n0 = e.target.closest ? e.target.closest('.psbn') : null; if (!n0) return;
      var h = n0.closest('.psb'); if (!h) return;
      clearTimeout(_sdFoldT);
      _sdRen = +h.getAttribute('data-bi'); sdPaint(id);
    };
    a.onchange = function(e){
      if (!e.target) return;
      if (e.target.id === 'pssel'){ _sdList = +e.target.value; _sdScroll = 0; sdPaint(id); return; }
      if (e.target.id === 'pssec'){
        var v = e.target.value.replace(/（\d+）$/, '').trim();
        if (sdSecs().indexOf(v) >= 0){ _sdSub = v; _sdHi = ''; _sdScroll = 0; sdPaint(id); }
        else sdPaint(id);
      }
    };
    a.onfocusin = function(e){ if (e.target && e.target.id === 'pssec'){ e.target.placeholder = e.target.value; e.target.value = ''; } };
    a.onfocusout = function(e){
      if (!e.target) return;
      if (e.target.id === 'pssec' && !e.target.value) e.target.value = e.target.placeholder || '';
      if (e.target.id === 'psbin') sdRenGo(true);
    };
    a.oninput = function(e){ if (e.target && e.target.id === 'pssqi'){ _sdAct = 0; sdSearchPaint(id); } };
    a.onkeydown = function(e){
      var t = e.target;
      if (t && t.id === 'psbin'){
        if (e.key === 'Enter'){ e.preventDefault(); sdRenGo(true); } else if (e.key === 'Escape'){ e.preventDefault(); e.stopPropagation(); sdRenGo(false); }
        return;
      }
      if (t && t.id === 'pssqi'){
        if (e.key === 'Escape'){ e.preventDefault(); e.stopPropagation(); _sdQ = false; sdPaint(id); return; }
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp'){ e.preventDefault(); if (_sdRes.length) _sdAct = (_sdAct + (e.key === 'ArrowDown' ? 1 : _sdRes.length - 1)) % _sdRes.length; sdSearchPaint(id); return; }
        if (e.key === 'Enter'){ e.preventDefault(); sdGo(_sdAct, id); }
      }
    };
    a.oncontextmenu = function(e){
      var row = e.target.closest ? e.target.closest('.psr') : null;
      if (!row || sdTabGet(id) !== 'fav') return;
      e.preventDefault(); sdCtx(row, e, id);
    };
    a.ondragstart = function(e){
      var row = e.target.closest ? e.target.closest('.psr') : null, hd = e.target.closest ? e.target.closest('.psb') : null, w;
      if (row && sdTabGet(id) === 'fav'){ w = row.closest('.psbw'); _sdDrag = {t: 's', id: row.getAttribute('data-psid'), bi: +w.getAttribute('data-bw')}; }
      else if (hd){ _sdDrag = {t: 'b', bi: +hd.getAttribute('data-bi')}; }
      else return;
      try { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', 'sd'); } catch (er) {}
    };
    var sdTarget = function(e){
      var d = _sdDrag; if (!d) return null;
      var w = e.target.closest ? e.target.closest('.psbw') : null; if (!w) return null;
      var bi = +w.getAttribute('data-bw');
      if (d.t === 'b'){
        var r = w.getBoundingClientRect();
        return {el: w, tgt: {bi: bi}, before: e.clientY < r.top + r.height / 2};
      }
      var row = e.target.closest('.psr');
      if (row){ var rr = row.getBoundingClientRect(); return {el: row, tgt: {bi: bi, id: row.getAttribute('data-psid')}, before: e.clientY < rr.top + rr.height / 2}; }
      return {el: w.querySelector('.psb'), tgt: {bi: bi}, into: true, before: false};
    };
    a.ondragover = function(e){
      var T = sdTarget(e); if (!T) return;
      e.preventDefault(); sdDragClear();
      if (T.into) w0(T.el); else T.el.classList.add(T.before ? 'dtop' : 'dbot');
      function w0(el){ if (el) el.classList.add('dinto'); }
    };
    a.ondrop = function(e){
      var T = sdTarget(e); if (!T) return;
      e.preventDefault(); sdDragClear(); sdDrop(id, T.tgt, T.before); _sdDrag = null;
    };
    a.ondragend = function(){ sdDragClear(); _sdDrag = null; };
  }
  // ↑ ↓ 切換到清單裡的上一檔、下一檔（清單看得到時）
  function sdStep(d){
    var a = document.getElementById('pside'), cur = a && a.querySelector('.psr.on');
    if (!cur || !a.offsetParent || a.getBoundingClientRect().right > window.innerWidth + 2 || a.getBoundingClientRect().left >= window.innerWidth - 2) return false;
    var rows = [].slice.call(a.querySelectorAll('#psl .psr[data-psid]')), at = rows.indexOf(cur), nx = rows[at + d];
    if (!nx) return false;
    var l = document.getElementById('psl'); if (l) _sdScroll = l.scrollTop;
    open(nx.getAttribute('data-psid'), false);
    return true;
  }
  // 輸入股號或名稱 → 股號（有財報資料的才收：沒財報放進來也是空列）
  function peerFind(q){
    var PV = ((typeof BUNDLE !== 'undefined' && BUNDLE.fin) || {}).pv || {}, ids = Object.keys(PV);
    q = String(q || '').trim(); if (!q) return null;
    if (PV[q]) return q;
    var hit = ids.filter(function(i){ return stockName(i) === q; })[0] || ids.filter(function(i){ return stockName(i).indexOf(q) >= 0; })[0];
    return hit || null;
  }
  function peerEditBar(id, at){
    if (!_ppEdit || (at || 'peer') !== _ppAt) return '';
    if (_ppRen) return '<div class="ppedbar"><span class="ppsrcl">族群名稱</span><input class="ppedin" id="pprenin" value="' + esc(peerSrc(id)) + '" maxlength="20">' +
      '<button class="pkmb" data-pprengo="1">確定</button><button class="pkmb" data-ppren="1">取消</button></div>';
    return '<div class="ppedbar"><input class="ppedin" id="ppedin" placeholder="輸入股號或名稱" maxlength="12">' +
      '<button class="pkmb" data-ppadd="1">加入</button>' +
      '<button class="pkmb" data-ppclr="1" title="族群只留這一檔，再自己加要比的公司">清空</button>' +
      '<button class="pkmb" data-ppren="1" title="幫這個自訂族群改名字">改名</button>' +
      '<button class="pkmb" data-pprst="1" title="整個族群刪掉（族群裡每一檔都不再有這一組）">刪除這個族群</button>' +
      (_ppMsg ? '<span class="ppedmsg">' + esc(_ppMsg) + '</span>' : '') +
      '<button class="pkmb ppeddone" data-ppedit="' + _ppAt + '">完成</button></div>';
  }
  function peerInner(id){
    var F = (typeof BUNDLE !== 'undefined' && BUNDLE.fin) || {}, PY = F.py || [], PV = F.pv || {};
    if (!PV[id] || typeof parMembers !== 'function') return '';
    var mem = (peerMine(id) || peerDefault(id)).slice();
    if (mem.indexOf(id) < 0) mem.unshift(id);
    // 2026-11-06 使用者：前面的年份藏起來，只留 當季／近四季／近一年（近一年＝最近一個完整年度，PY 倒數第二個）
    var py = peerY(), q1 = py === 'Q1', k = py === 'Y1' ? PY.length - 2 : PY.length - 1, S = F.s || {}, FQ = F.q || [], qi = -1;
    if (q1){
      var me0 = S[id] || [];
      for (var qq = FQ.length - 1; qq >= 0; qq--) if ((me0[0] || [])[qq] != null && !(me0[7] || [])[qq]){ qi = qq; break; }   // 這檔最新一季有財報（不是月營收補的）
    }
    var rows = mem.map(function(i){
      var r;
      if (q1){
        var s = S[i]; if (!s || qi < 0 || (s[7] || [])[qi] || s[1] == null || s[1][qi] == null) return null;
        r = [s[1][qi], s[3] ? s[3][qi] : null, s[5] ? s[5][qi] : null, s[6] ? s[6][qi] : null];
      } else r = (PV[i] || [])[k];
      if (!r) return null;
      // 2026-11-05 使用者：營益率是負的也照算（負值用紅字），不要寫「—」
      // 2026-11-06 使用者：毛利率、營益率只要有一個是負的，毛利率／營益率就不算（負值不能當除數或被除數）
      return {id: i, v: [r[0], r[1], r[2], r[3], r[1] != null && r[1] >= 0 && r[2] > 0 ? r[1] / r[2] * 100 : null]};
    }).filter(Boolean).sort(function(a, b){ return a.v[0] - b.v[0]; });
    _peerLab = '';
    if (!rows.length) return peerSrcBar(id, 'peer') + peerEditBar(id, 'peer') + '<div class="pempty">這一期沒有財報資料。</div>';
    var nHl = rows.length >= 6 ? 3 : rows.length >= 3 ? 1 : 0, hl = [[], [], [], [], []];
    [0, 1, 2, 3, 4].forEach(function(c){
      hl[c] = rows.filter(function(r){ return r.v[c] != null && (c !== 4 || r.v[c] > 0); }).sort(function(a, b){ return c === 4 ? b.v[c] - a.v[c] : a.v[c] - b.v[c]; })
        .slice(0, nHl).map(function(r){ return r.id; });
    });
    var cell = function(r, c){
      // 2026-11-05 使用者：負值用紅字表示就好，不寫負號
      var v = r.v[c], av = v == null ? null : Math.abs(v), t = v == null ? '<span class="zero">—</span>' : c === 0 ? av.toLocaleString('en-US', {maximumFractionDigits: 1}) : c === 4 ? av.toFixed(0) + '%' : av.toFixed(1) + '%';
      var cl = (hl[c].indexOf(r.id) >= 0 ? 'pphl' : '') + (v != null && v < 0 ? ' ppneg' : '');
      return '<td' + (cl ? ' class="' + cl.trim() + '"' : '') + '>' + t + '</td>';
    };
    _peerLab = q1 ? (qi >= 0 ? FQ[qi] : '') : py === 'Y1' ? String(PY[k] || '') + ' 全年' : (F.pt || '');
    // 2026-11-06 使用者：表頭只留一列——代號、名稱、營收、毛利率、營益率、淨利率、營運槓桿簡易指標（定義放說明）
    // 自選模式：最右邊多一欄「移除」（這一檔自己不能移除）；名單裡沒財報的公司不會出現在表格
    var pE = _ppEdit && _ppAt === 'peer';
    return peerSrcBar(id, 'peer') + peerEditBar(id, 'peer') + '<div class="ppwrap"><table class="pptb"><thead><tr><th>股號</th><th>名稱</th><th>營收（億）</th><th>毛利率</th><th>營益率</th><th>淨利率</th><th>營運槓桿簡易指標</th>' + (pE ? '<th>移除</th>' : '') + '</tr></thead><tbody>' +
      rows.map(function(r){
        return '<tr' + (r.id === id ? ' class="ppme"' : '') + ' data-peer="' + esc(r.id) + '"><td>' + esc(r.id) + '</td><td>' + esc(stockName(r.id)) + '</td>' + [0, 1, 2, 3, 4].map(function(c){ return cell(r, c); }).join('') +
          (pE ? '<td>' + (r.id === id ? '' : '<button class="pprm" data-pprm="' + esc(r.id) + '" title="從表格移除">✕</button>') + '</td>' : '') + '</tr>';
      }).join('') + '</tbody></table></div>';
  }
  function peerEdBtn(id, at){ at = at || 'peer'; if (!peerSrc(id)) return ''; return '<button class="ppedbtn' + (_ppEdit && _ppAt === at ? ' on' : '') + '" data-ppedit="' + at + '" title="加入或移除「' + esc(peerSrc(id)) + '」的成員（族群裡每一檔都會跟著變；跟著帳號存在網站）">編輯自訂族群</button>'; }
  function peerHTML(id){
    _ppEdit = false; _ppMsg = ''; _ppNew = false; _ppRen = false;
    var h = peerInner(id);
    if (!h) return '';
    // 2026-11-05 使用者：一個區塊＋圖示（同其他段）；2026-11-06 右上角改成時間段切換（原本寫子產業名稱），旁邊小字寫是哪一段
    return '<div class="psec fnsec" data-fk="peer"><div class="psech" data-nav="同業損益基期比較"><b class="fnt"><i class="fnico"></i>同業損益基期比較</b><span class="fnhr"><span class="pplab">' + esc(_peerLab) + '</span><span class="ppedslot">' + peerEdBtn(id, 'peer') + '</span>' + peerSeg() + '</span></div>' +
      '<div class="ppeer">' + h + '</div>' +
      helpBox(['同一個子產業，依營收由小到大排；點一列開那一檔。',
        '「比較對象」可以切換子產業或自訂族群。子產業分得不夠細時，按「＋ 新增自訂族群」自己組一組；「編輯自訂族群」可以加入、移除成員、改名或刪除。一個族群的成員大家共用（族群裡每一檔打開都看到同一張表），跟產業輪動頁的自訂族群是同一份，跟著帳號存在網站。',
        '只用財報數字：近一季＝這一檔最新一季的單季財報（同組各家比同一季），近四季＝最近四季財報加總，不用月營收補。淨利率用母公司淨利。',
        '橘底＝營收、毛利率、營益率、淨利率是同組最低 3 檔；營運槓桿簡易指標是最高 3 檔。',
        '營運槓桿簡易指標＝毛利率 ÷ 營益率：愈高代表營業費用佔比愈大，營收成長時利潤放大愈多。營益率是負的照算（紅字），但不列入最高 3 檔。', '紅字＝負值（不另外寫負號）；寫「—」的是財報沒有那個數字。']) + '</div>';
  }
  function peerRefresh(id){
    var card = document.getElementById('pcard'); if (!card) return;
    [].forEach.call(card.querySelectorAll('.ppeer'), function(b){ b.innerHTML = peerInner(id); });
    [].forEach.call(card.querySelectorAll('.ppedslot'), function(b){ b.innerHTML = peerEdBtn(id, 'peer'); });
    if (_rotX) [].forEach.call(card.querySelectorAll('.fnsec[data-fk="rot"]'), function(b){ b.outerHTML = rotHTML(id, _rotX); });
    [].forEach.call(card.querySelectorAll('.pplab'), function(b){ b.textContent = _peerLab; });
  }
  function bindPeer(id){
    var card = document.getElementById('pcard');
    if (card) card.addEventListener('keydown', function(e){
      if (e.key === 'Enter' && e.target && e.target.id === 'ppedin'){ e.preventDefault(); var b = e.target.closest('.ppedbar').querySelector('[data-ppadd]'); if (b) b.click(); }
      if (e.key === 'Enter' && e.target && e.target.id === 'pprenin'){ e.preventDefault(); var g2 = e.target.closest('.ppedbar').querySelector('[data-pprengo]'); if (g2) g2.click(); }
      if (e.key === 'Enter' && e.target && e.target.id === 'ppnewin'){ e.preventDefault(); var c = e.target.closest('.ppnew').querySelector('[data-ppnewgo]'); if (c) c.click(); }
    });
    if (card) card.addEventListener('click', function(e){
      // 2026-11-05 使用者：產業輪動觀測（族群卡）裡點其他公司那一列，跳到那一檔的個股頁
      var rr = e.target.closest && e.target.closest('.protcard tr.stk[data-sid]');
      if (rr){ if (rr.getAttribute('data-sid') !== id) open(rr.getAttribute('data-sid')); return; }
      var rn = e.target.closest && e.target.closest('[data-ppren],[data-pprengo]');
      if (rn){
        e.stopPropagation();
        if (rn.hasAttribute('data-pprengo')){ var ri = document.getElementById('pprenin'); if (ri){ peerSrcSet(id, cgRename(peerSrc(id), ri.value)); } _ppRen = false; }
        else _ppRen = !_ppRen;
        peerRefresh(id);
        var rf = document.getElementById(_ppRen ? 'pprenin' : 'ppedin'); if (rf){ rf.focus(); if (_ppRen) rf.select(); }
        return;
      }
      var sb = e.target.closest && e.target.closest('[data-ppsrc],[data-ppnew],[data-ppnewgo]');
      if (sb){
        e.stopPropagation(); _ppMsg = '';
        if (sb.hasAttribute('data-ppsrc')){ peerSrcSet(id, sb.getAttribute('data-ppsrc')); _ppEdit = false; _ppNew = false; }
        else if (sb.hasAttribute('data-ppnew')){ var na = sb.closest('.fnsec[data-fk="rot"]') ? 'rot' : 'peer'; _ppNew = _ppNew === na ? false : na; }
        else {
          var nin = document.getElementById('ppnewin'), nm = nin ? nin.value.trim() : '';
          if (nm){ cgCreate(id, nm); _ppNew = false; _ppEdit = true; _ppAt = sb.closest('.fnsec[data-fk="rot"]') ? 'rot' : 'peer'; }
        }
        peerRefresh(id);
        var fi = document.getElementById(_ppNew ? 'ppnewin' : 'ppedin'); if (fi) fi.focus();
        return;
      }
      var ed = e.target.closest && e.target.closest('[data-ppedit],[data-ppadd],[data-pprm],[data-pprst],[data-ppclr]');
      if (ed){
        e.stopPropagation();
        var cur = (peerMine(id) || [id]).slice();
        _ppMsg = '';
        if (ed.hasAttribute('data-ppedit')){ var at = ed.getAttribute('data-ppedit') === 'rot' ? 'rot' : 'peer'; _ppEdit = !(_ppEdit && _ppAt === at); _ppAt = at; _ppRen = false; }
        else if (ed.hasAttribute('data-pprst')){
          var gn = peerSrc(id);
          if (gn && confirm('刪除自訂族群「' + gn + '」？族群裡每一檔都不會再有這一組。')){ cgDelete(gn); _ppEdit = false; }
        }
        else if (ed.hasAttribute('data-ppclr')) peerMineSet(id, [id]);
        else if (ed.hasAttribute('data-pprm')){ var x = ed.getAttribute('data-pprm'); peerMineSet(id, cur.filter(function(i){ return i !== x; })); }
        else {
          var inp = document.getElementById('ppedin'), q = inp ? inp.value : '', hit = peerFind(q);
          if (!hit) _ppMsg = '找不到「' + q.trim() + '」（或沒有財報資料）';
          else if (cur.indexOf(hit) >= 0) _ppMsg = stockName(hit) + ' 已經在表格裡';
          else { cur.push(hit); peerMineSet(id, cur); }
        }
        peerRefresh(id);
        if (_ppEdit){ var ni = document.getElementById('ppedin'); if (ni) ni.focus(); }
        return;
      }
      var t = e.target.closest && e.target.closest('[data-ppy],[data-peer]');
      if (!t) return;
      if (_ppEdit && _ppAt === 'peer' && t.hasAttribute('data-peer')) return;   // 自選模式點列不跳頁，免得按移除時誤開
      if (t.hasAttribute('data-ppy')){
        try { localStorage.setItem('glacier_peer_y', t.getAttribute('data-ppy')); } catch (er) {}
        [].forEach.call(card.querySelectorAll('.ppeer'), function(b){ b.innerHTML = peerInner(id); });
        [].forEach.call(card.querySelectorAll('.ppseg button'), function(b){ b.classList.toggle('on', b.getAttribute('data-ppy') === peerY()); });
        [].forEach.call(card.querySelectorAll('.pplab'), function(b){ b.textContent = _peerLab; });
      } else if (t.getAttribute('data-peer') !== id) open(t.getAttribute('data-peer'));
    });
  }
  // 產業輪動觀測（2026-10-31 同事同事）：這一檔所屬產業別今天的狀況，點名稱到產業輪動看完整名單
  function rotHTML(id, x){
    _rotX = x;
    var secs = (x.sectors || []).slice(), mine = peerMine(id), G = cgOf(id);
    if ((!secs.length && !G.length) || typeof parMembers !== 'function' || typeof sigDays !== 'function') return '';
    var PM = parMembers(), ds = sigDays(), H = ds.map(hitsOn), hT = hitsOn(curDate), hY = ds.length > 1 ? hitsOn(ds[ds.length - 2]) : {}, PS = pickState(curDate);
    // 這檔的狀態用今日訊號那幾條的名字（2026-11-04）：新進／回鍋 N 天／舊榜／消失 N 天
    var me = PS.fresh[id] ? '新進' : PS.back[id] != null ? '回鍋 ' + PS.back[id] + ' 天' : PS.old && PS.old[id] != null ? '舊榜・連續 ' + PS.old[id] + ' 天'
           : PS.miss && PS.miss[id] ? '消失 ' + PS.miss[id][0] + ' 天' : hT[id] ? '在榜' : '不在榜';
    // 2026-11-04 使用者：下面已經放了產業輪動的族群卡，最上面那張摘要表（子產業／在榜／較昨天／新進／回鍋／近 10 天）拿掉
    // 2026-11-05 使用者：一個明顯的區塊＋圖示；今天沒上榜的股票（表格裡淡色那幾列、上面「今天不在榜」那串名字）預設收起來，箭頭開合
    var rE = _ppEdit && _ppAt === 'rot';
    return '<div class="psec fnsec" data-fk="rot"><div class="psech" data-nav="產業輪動觀測"><b class="fnt"><i class="fnico"></i>產業輪動觀測</b><span class="fnhr"><span>這檔：' + esc(me) + '</span>' + peerEdBtn(id, 'rot') + '</span></div>' +
      peerSrcBar(id, 'rot') + peerEditBar(id, 'rot') +
      (rE ? '<div class="pprotls">' + (mine || peerDefault(id)).map(function(i){
          return '<span class="pprotk">' + esc(stockName(i)) + ' <i>' + esc(i) + '</i>' + (i === id ? '' : '<button class="pprm" data-pprm="' + esc(i) + '" title="移除">✕</button>') + '</span>'; }).join('') + '</div>' : '') +
      // 2026-11-07 使用者：自選同業（跟同業損益表同一份名單）放最上面一張，比較圖也照這份
      (typeof egrpCard !== 'function' ? '' : G.map(function(g, k){
        return '<div class="protcard cg">' + egrpCard({name: g.name, members: g.members}, 900 + k, ds, true).html.replace('data-sid="' + esc(id) + '">', 'data-sid="' + esc(id) + '" data-me="1">') + '</div>'; }).join('')) +
      // 2026-11-04 使用者：把該產業在產業輪動頁的那張卡（命中條件、今天不在榜、近 10 天表格、比較圖）直接拉進來；這一檔那列換底色
      (typeof egrpCard !== 'function' ? '' : secs.map(function(s, k){
        var mem = (PM[s] || []).map(function(i){ return [i, stockName(i)]; });
        if (!mem.length) return '';
        // 沒上榜的收合（箭頭鈕）在 egrpCard 裡，產業輪動頁同一套
        return '<div class="protcard">' + egrpCard({name: s, members: mem}, 1000 + k, ds, true).html.replace('data-sid="' + esc(id) + '">', 'data-sid="' + esc(id) + '" data-me="1">') + '</div>';
      }).join('')) + '</div>';
  }
  // 買賣訊號（2026-10-31 同事同事）：BUNDLE.trend 每天的狀況 bit（trend_tags.py），列這檔最近出現過的
  // 配股配息（2026-12-07 使用者：示意圖確認後動工）。資料 BUNDLE.div（dividend.py）：
  // 上：近 12 個月現金股利／殖利率（÷ 最新收盤）／下次除權息（預告表有才有金額）；左下每年現金股利；右下最近 8 次＋填息天數
  // 填息＝除息日起第幾個交易日收盤回到除息前收盤（當天＝1）；負數＝還沒填、已過幾個交易日；null＝那時還沒有收盤資料（2024-10 以前）
  function divHTML(id){
    var B = typeof BUNDLE !== 'undefined' && BUNDLE.div;
    if (!B || (typeof DIV_OK !== 'undefined' && !DIV_OK)) return '';   // 對外版 2026-12-07：先只給名單帳號（見 template 的 DIV_OK）
    var E = (B.E || {})[id] || [], U = (B.U || {})[id], Y = (B.Y || {})[id] || [], c = (B.c || {})[id];
    if (!E.length && !U) return '';
    var ymd = function(d){ return d.slice(0, 4) + '/' + d.slice(5, 7) + '/' + d.slice(8, 10); };
    var f2 = function(v){ return (+v).toFixed(2); };
    var px = function(v){ return (+v).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2}); };
    var dv = function(v){ return (+v).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2}); };   // 2026-12-07 使用者：配息金額一律小數兩位（3.9996→4.00、0.068→0.07）
    var t0 = new Date(B.asof + 'T00:00:00'); t0.setDate(t0.getDate() - 365);
    var cut = t0.getFullYear() + '-' + ('0' + (t0.getMonth() + 1)).slice(-2) + '-' + ('0' + t0.getDate()).slice(-2);
    var y12 = E.filter(function(r){ return r[0] > cut && r[1] > 0; });
    var cash12 = y12.reduce(function(s, r){ return s + r[1]; }, 0);
    var nf = y12.length, freq = {1: '年配', 2: '半年配', 4: '季配', 12: '月配'}[nf] || (nf ? '一年 ' + nf + ' 次' : '近 12 個月沒有配息');
    var kc = function(k, v, sub, cl){ return '<div class="dvk"><div class="dvkl">' + k + '</div><b' + (cl ? ' class="' + cl + '"' : '') + '>' + v + '</b><div class="dvks">' + sub + '</div></div>'; };
    var nx;
    if (U){
      var ref = U[1] != null && c ? (c - U[1]) / (1 + (U[2] || 0) / 10) : null;
      nx = kc('下次除權息', ymd(U[0]).slice(5) + ' <small>' + (U[2] > 0 ? (U[1] > 0 ? '除權息' : '除權') : '除息') + '</small>',
        (U[1] == null ? '現金股利待公告' : (U[1] > 0 ? '現金 ' + dv(U[1]) + ' 元' : '')) + (U[2] > 0 ? (U[1] > 0 ? '・' : '') + '配股 ' + dv(U[2]) + ' 元' : '') +
        (ref ? '・參考價試算 ' + px(ref) : ''));
    } else nx = kc('下次除權息', '還沒公告', '交易所預告表沒有這檔', 'dim');
    var yr = +B.asof.slice(0, 4), ys = {}, ymax = 0;
    Y.forEach(function(r){ ys[r[0]] = r[1]; ymax = Math.max(ymax, r[1]); });
    var bars = '';
    for (var y = yr - 5; y <= yr; y++){
      var v = ys[y];
      bars += '<div class="dvbar"><div class="dvbv">' + (v ? f2(v) : '—') + '</div><div class="dvbb" style="height:' + (v && ymax ? Math.max(2, v / ymax * 110) : 0).toFixed(0) + 'px"></div>' +
        '<div class="dvbl">' + y + (y === yr ? '<small>（到今天）</small>' : '') + '</div></div>';
    }
    var kind = function(r){ return r[1] > 0 && r[2] > 0 ? '現金＋配股' : r[2] > 0 ? '配股' : '現金'; };
    var fill = function(f){ return f == null ? '<span class="dim">—</span>' : f === 1 ? '<span class="dvok">當天填息</span>' : f > 0 ? '<span class="dvok">' + f + ' 天</span>' : '<span class="dvno">還沒填息（已 ' + (-f) + ' 天）</span>'; };
    var rows = E.slice(-8).reverse().map(function(r){
      return '<tr><td class="l">' + ymd(r[0]) + '</td><td class="l">' + kind(r) + '</td><td>' + (r[1] > 0 ? dv(r[1]) : '<span class="dim">0</span>') + '</td><td>' + (r[2] > 0 ? dv(r[2]) : '<span class="dim">0</span>') + '</td>' +
        '<td>' + (r[3] ? px(r[3]) : '—') + '</td><td>' + (r[3] && r[1] > 0 ? f2(r[1] / r[3] * 100) + '%' : '—') + '</td><td>' + fill(r[4]) + '</td></tr>';
    }).join('');
    return '<div class="psec fnsec" data-fk="div"><div class="psech" data-nav="配股配息"><b class="fnt"><i class="fnico"></i>配股配息</b><span>資料到 ' + ymd(B.asof) + '</span></div>' +
      '<div class="dvkpi">' + kc('近 12 個月現金股利', y12.length ? f2(cash12) + ' <small>元</small>' : '0 <small>元</small>', y12.length ? nf + ' 次・' + freq : freq) +
        kc('殖利率', c && cash12 ? f2(cash12 / c * 100) + '%' : '—', c ? '近 12 個月股利 ÷ 收盤 ' + px(c) : '沒有收盤資料', 'hl') + nx + '</div>' +
      (E.length ? '<div class="dvgrid"><div><div class="dpst">每年現金股利（元）</div><div class="dvbars">' + bars + '</div></div>' +
        '<div><div class="dpst">最近 ' + Math.min(8, E.length) + ' 次</div><div class="dvtw"><table class="pbr pctb dvtb"><thead><tr><th class="l">除權息日</th><th class="l">類型</th><th>現金股利</th><th>股票股利</th><th>除息前收盤</th><th>單次殖利率</th><th>填息</th></tr></thead><tbody>' + rows + '</tbody></table></div></div></div>' : '') +
      '</div>';
  }
  function sigHTML(id){
    var T = (typeof BUNDLE !== 'undefined' && BUNDLE.trend) || null;
    if (!T) return '';
    // 回後買、盤整突破 2026-11-02 使用者拿掉
    var BT = [[128, '量價背離', 'vpd']];   // 破5日線、破前低 2026-11-02 使用者刪除
    var ds = Object.keys(T).sort().filter(function(d){ return d <= ctx.date; }).slice(-60), rows = [];
    ds.slice().reverse().forEach(function(d){
      var v = T[d][id] || 0, hit = BT.filter(function(b){ return v & b[0]; });
      if (!hit.length) return;
      var y = ctx.dayStock ? ctx.dayStock(d, id) : null;
      rows.push('<tr><td>' + esc(d) + '</td><td class="l">' + hit.map(function(b){ return '<em class="netr ev ' + b[2] + '">' + b[1] + '</em>'; }).join('') + '</td>' +
        '<td>' + (y && y.price != null ? y.price : DASH) + '</td><td class="' + (y ? sgn(y.chg) : '') + '">' + (y ? n(y.chg, 2) + '%' : DASH) + '</td></tr>');
    });
    return '<div class="psec"><div class="psech">買賣訊號<span>近 ' + ds.length + ' 個交易日</span></div>' +
      (rows.length ? '<div class="ppwrap ppsig"><table class="pptb"><thead><tr><th>日期</th><th class="l">訊號</th><th>收盤</th><th>漲跌</th></tr></thead><tbody>' + rows.join('') + '</tbody></table></div>'
                   : '<div class="pempty">這段期間沒有訊號。</div>') +
      helpBox(['量價背離：量增價漲之後第一次量縮、最高價也沒過昨天高點。', '只是標記，不做預測。']) + '</div>';
  }

  // 企業重訊（2026-10-30 使用者）：公開資訊觀測站最新 5 則（mops_news.py，每天更新）；2026-10-31 使用者：點標題像報告一樣跳視窗看全文
  function newsHTML(id){
    var N = (typeof BUNDLE !== 'undefined' && BUNDLE.news) ? BUNDLE.news[id] : null;
    // 2026-11-05 使用者設計稿：一個區塊＋喇叭圖示；每則左邊日期方塊（月/日＋時間）、右邊箭頭；最新一則整列淡金底標出來（不加「最新」字樣）
    var hd = '<div class="psech" data-nav="企業重訊"><b class="fnt"><i class="fnico"></i>企業重訊</b><span>公開資訊觀測站' + (N && N.length ? '　最新 ' + N.length + ' 則' : '') + '</span></div>';
    if (!N || !N.length) return '<div class="psec fnsec" data-fk="mops">' + hd + '<div class="pempty">近 4 個月沒有重大訊息。</div></div>';
    return '<div class="psec fnsec" data-fk="mops">' + hd + '<div class="pnwl">' +
      N.map(function(r, i){
        return '<button class="pnews pnw2' + (i === 0 ? ' new' : '') + '" data-nid="' + esc(id) + '" data-ni="' + i + '"><span class="pnd"><b>' + r[0].slice(5, 7) + '/' + r[0].slice(8, 10) + '</b><i>' + esc(r[1]) + '</i></span>' +
          '<b class="pnt">' + esc(r[2]) + '</b><span class="pnchev">\u203A</span></button>';
      }).join('') + '</div></div>';
  }
  // 個股新聞（2026-11-02 使用者：最新資訊裡屬於這檔的新聞，放在資金心理）：BUNDLE.infonews（news_kw.py），
  // 比對方式跟最新資訊頁一樣——長的股名先比、比到就從標題拿掉（「聯發科」不會再算到「聯發」），比不到才看題材對照 INFO_ALIAS
  var _sn = [];
  // 個股新聞嵌在頁面裡看（2026-11-07 使用者）：只有允許被別的網站嵌入的新聞網站才行（實測：科技新報、經濟日報、鉅亨網可以；
  // 工商時報、Seeking Alpha、MoneyDJ、中央社自己禁止 → 照舊開新分頁）
  var NEWS_EMBED = /^https:\/\/([a-z0-9-]+\.)*(technews\.tw|money\.udn\.com|news\.cnyes\.com)\//i;
  function stockNewsHTML(id){
    var R = (typeof BUNDLE !== 'undefined' && BUNDLE.infonews) || [];
    var N = typeof infoNames === 'function' ? infoNames() : [], AL = typeof INFO_ALIAS !== 'undefined' ? INFO_ALIAS : [];
    var hits = function(t){
      var h = [];
      for (var i = 0; i < N.length; i++) if (t.indexOf(N[i][0]) >= 0){ h.push(N[i][1]); t = t.split(N[i][0]).join(' '); }
      if (!h.length) for (var a = 0; a < AL.length; a++) if (t.replace(/\s/g, '').toUpperCase().indexOf(AL[a][0]) >= 0) return AL[a][1];
      return h;
    };
    var seen = {};
    _sn = R.filter(function(r){
      // 2026-11-03 起三家 RSS 的新聞第 9 欄是 news_kw.py 認到的公司代號（全台股名單＋誤認名單），直接用；舊格式才在這裡比股名
      if (!(r[8] === id || (r.length >= 11 ? (r[9] || []).indexOf(id) >= 0 : hits(String(r[3] || '')).indexOf(id) >= 0))) return false;
      var k = String(r[3]).replace(/[\s　「」『』，,、。！!？?:：|｜-]/g, '').slice(0, 18);
      return seen[k] ? false : (seen[k] = 1);
    }).sort(function(a, b){ return (a[0] + a[1]) < (b[0] + b[1]) ? 1 : -1; }).slice(0, 15);
    var md = function(d){ return (+d.slice(5, 7)) + '/' + (+d.slice(8, 10)); };
    // 法說會（2026-12-14 使用者：行事曆也放在個股新聞裡）：這一檔即將召開與最近開過的場次，來源公開資訊觀測站（conf_slides.py）
    var cf = [];
    if (typeof BUNDLE !== 'undefined' && BUNDLE.confcal && typeof curDate !== 'undefined'){
      var c0 = Date.parse(curDate + 'T00:00:00Z');
      BUNDLE.confcal.forEach(function(r){
        if (r[0] !== id) return;
        var d = r[2].slice(0, 4) + '-' + r[2].slice(4, 6) + '-' + r[2].slice(6, 8), ms = Date.parse(d + 'T00:00:00Z');
        if (ms < c0 - 30 * 86400000 || ms > c0 + 90 * 86400000) return;
        cf.push({d: d, t: r[3], pl: r[4], u: r[5] && r[5].indexOf(r[2]) >= 0 ? 'https://mopsov.twse.com.tw/nas/STR/' + r[5] : 'https://mops.twse.com.tw/mops/web/t100sb02_1', up: ms >= c0});
      });
      cf.sort(function(a, b){ return a.up !== b.up ? (a.up ? -1 : 1) : (a.up ? (a.d < b.d ? -1 : 1) : (a.d < b.d ? 1 : -1)); });
    }
    var cfH = cf.map(function(c){
      return '<a class="pnews pcf" href="' + esc(c.u) + '" target="_blank" rel="noopener noreferrer"><i>' + md(c.d) + ' ' + esc(c.t || '') + '　<span class="pcftag">法說會' + (c.up ? '・即將召開' : '・已召開') + '</span></i><b>法人說明會　' + esc(c.pl || '') + '</b></a>';
    }).join('');
    return '<div class="psec fnsec" data-fk="snews"><div class="psech" data-nav="個股新聞"><b class="fnt"><i class="fnico"></i>個股新聞</b><span>' + (_sn.length || cf.length ? '最新 ' + (_sn.length + cf.length) + ' 則' : '') + '</span></div>' + cfH +
      (!_sn.length ? (cf.length ? '' : '<div class="pempty">' + '最新資訊' + '裡沒有這一檔的新聞。</div>') : _sn.map(function(r, i){
        var t = '<i>' + md(r[0]) + ' ' + esc(r[1] || '') + '　' + esc(r[2] || '') + '</i><b>' + esc(r[3]) + '</b>';
        return r[8] ? '<button class="pnews" data-sni="' + i + '">' + t + '</button>'
             : NEWS_EMBED.test(r[5] || '') ? '<button class="pnews" data-snu="' + i + '" title="在頁面裡看（右上角可以改開新分頁）">' + t + '</button>'
             : '<a class="pnews" href="' + esc(r[5]) + '" target="_blank" rel="noopener">' + t + '</a>';
      }).join('')) + '</div>';
  }
  // 個股頁看哪一面（2026-10-29）：記在這台電腦的瀏覽器，預設資金心理（K 線、法人在這面）
  // 2026-11-02 使用者：加「基本面」（月營收、季營收、利潤率、費用率、EPS），放企業價值前面
  // 2026-11-02 使用者：從哪一頁點進來，就直接跳到個股頁對應的那一段（大戶排行→大戶持股…）。
  // open(id, 段落標題或分頁)；沒給就問 template 的 pJumpDefault()（看目前在哪一頁）；false＝不跳（面板內切日期）。
  // 跳轉只換這一次看的分頁（_pvOv），不改記在瀏覽器的偏好
  var PSEC_PANE = {'選股條件歷史': 'time', '產業輪動觀測': 'time', '同業損益基期比較': 'time',
    '量價型態': 'fund', '買賣訊號': 'fund', '條件符合紀錄': 'fund', '法人買賣': 'fund', '大戶持股': 'fund', '融資融券': 'fund', '主力分點': 'fund', '個股新聞': 'fund', '配股配息': 'fund',
    '營收': 'basic', '月營收': 'basic', '季營收': 'basic', '利潤率': 'basic', '費用率': 'basic', 'EPS': 'basic',
    '資本報酬': 'basic', '現金流量表': 'basic', '盈餘品質': 'basic', '資本支出': 'basic', '資產負債結構': 'basic', '負債比': 'basic', '合約負債': 'basic',   // 2026-11-10
    '藏鋒 AI 報告': 'val', '券商報告': 'val', '獲利預期': 'val', '財報法說': 'val', '企業重訊': 'val', '個股筆記': 'note'};
  var _pvOv = null;
  // 現在開著的是美股個股頁（2026-12-07 使用者：美股個股頁照台股版型）
  var _US = false;
  function pView(){ if (_pvOv) return _pvOv; var v = null; try { v = localStorage.getItem('glacier_pview'); } catch (e) {} if (typeof HANDOVER !== 'undefined' && HANDOVER && (v === 'time' || v === 'note')) v = 'fund'; return v === 'val' || v === 'time' || v === 'basic' || v === 'note' ? v : 'fund'; }
  // ── 個股筆記（2026-11-03 使用者：資金心理後面加一頁，跟著帳號存）──
  // 線上版 /internal/api/notes（cf_pages/functions/internal/api/notes.js，用 Access 登入的 Email 分人）；
  // 本機版 realtime.py /notes（記在使用者本人的帳號下，所以電腦和手機看到同一份）。打字停 2 秒、離開輸入框、關掉面板都會存。
  var NOTE = {id: null, saved: '', busy: false, again: false, t: null, loaded: false};
  function noteApi(){ return (typeof HANDOVER !== 'undefined' && HANDOVER) ? null : typeof UL_API === 'string' ? UL_API.replace(/lines$/, 'notes') : null; }   // 對外版：沒有個股筆記
  function noteHTML(){
    // 2026-11-05 使用者：一個區塊＋圖示，框是白色
    if (!noteApi()) return '<div class="psec fnsec" data-fk="note"><div class="psech" data-nav="個股筆記"><b class="fnt"><i class="fnico"></i>個股筆記</b></div><div class="pempty">這個版本不能存筆記（要登入網站版或用電腦上的本機版）。</div></div>';
    return '<div class="psec fnsec" data-fk="note"><div class="psech" data-nav="個股筆記"><b class="fnt"><i class="fnico"></i>個股筆記</b><span class="pnotest" id="pnotest"></span></div>' +
      '<textarea class="pnote" id="pnote" disabled></textarea></div>';   // 2026-11-04 使用者：框裡不要任何提示字，純空白
  }
  function noteSt(t){ var s = document.getElementById('pnotest'); if (s) s.textContent = t; }
  function noteLoad(){
    var ta = document.getElementById('pnote'), id = NOTE.id;
    if (!ta || !noteApi() || NOTE.loaded) return;
    NOTE.loaded = true;
    noteSt('讀取中…');
    fetch(noteApi() + '?sid=' + encodeURIComponent(id), {cache: 'no-store'}).then(function(r){ return r.json().then(function(j){ if (!r.ok) throw new Error(j.err || r.status); return j; }); })
      .then(function(j){
        if (NOTE.id !== id) return;
        NOTE.saved = j.text || ''; ta.value = NOTE.saved; ta.disabled = false;
        noteSt(j.at ? '上次儲存 ' + j.at : '');
      }).catch(function(e){ if (NOTE.id === id){ NOTE.loaded = false; noteSt('讀不到筆記（' + e.message + '），切到別頁再回來重試'); } });
  }
  function noteSave(){
    var ta = document.getElementById('pnote'), id = NOTE.id;
    clearTimeout(NOTE.t);
    if (!ta || ta.disabled || ta.value === NOTE.saved) return;
    if (NOTE.busy){ NOTE.again = true; return; }
    var text = ta.value;
    NOTE.busy = true; noteSt('儲存中…');
    fetch(noteApi(), {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({sid: id, text: text})})
      .then(function(r){ return r.json().then(function(j){ if (!r.ok) throw new Error(j.err || r.status); return j; }); })
      .then(function(j){ if (NOTE.id === id){ NOTE.saved = text; noteSt('已儲存 ' + (j.at || '')); } })
      .catch(function(e){ if (NOTE.id === id) noteSt('沒有存成功（' + e.message + '），內容還在，等一下會再試'); NOTE.t = setTimeout(noteSave, 5000); })
      .then(function(){ NOTE.busy = false; if (NOTE.again){ NOTE.again = false; noteSave(); } });
  }
  function noteBind(id){
    NOTE.id = id; NOTE.saved = ''; NOTE.loaded = false; NOTE.again = false; clearTimeout(NOTE.t);
    var ta = document.getElementById('pnote');
    if (!ta) return;
    ta.oninput = function(){ clearTimeout(NOTE.t); noteSt('還沒儲存'); NOTE.t = setTimeout(noteSave, 2000); };
    ta.onblur = noteSave;
    if (pView() === 'note') noteLoad();
  }
  // 歷史預估修正（獲利預期下半段，2026-11-06）：_fc＝{v: 修正紀錄（新→舊）, y: 年度, f: all|eps|rev, open: {第幾列: 1}, n: 列幾筆}
  // 一筆紀錄 r：[日期, …, 營收修正前[], 營收修正後[], 營收變動[], EPS 修正前[], EPS 修正後[], EPS 變動[]]（變動是比例，0.05＝5%）
  var _fc = null;
  function fcRows(){
    var Y = _fc.y, out = [];
    _fc.v.forEach(function(r){
      var it = [];
      // 2026-11-06 使用者：營收在前（上）、EPS 在後（下）；年度不寫 E（2028 就好）
      [['營收', 2, 3, 4, 'rev'], ['EPS', 5, 6, 7, 'eps']].forEach(function(k){
        if (_fc.f !== 'all' && _fc.f !== k[4]) return;
        (r[k[3]] || []).forEach(function(c, j){
          if (j === 0 || c == null || Math.abs(c) < 0.0005) return;
          it.push({y: String(Y[j]), k: k[0], a: r[k[1]][j], b: r[k[2]][j], c: c});
        });
      });
      if (it.length) out.push({d: r[0], it: it, r: r});
    });
    return out;
  }
  // 展開的明細（2026-11-06 使用者：照上面預估表的樣子——欄是年份、列是 營收 修正前／修正後／變動、EPS 同樣三列；
  // 這次有修正的年份那一格淡灰藍底標出來；沒有數字的年份寫 —）。只看營收／EPS 時只列那三列
  // 2026-11-06 使用者：拆成三組（修正前／修正後／變動），每組各自一個底色；修正後、變動用粗體；年份跟上面預估表一樣寫 A／E
  function fcDetailHTML(r, nf){
    var Y = _fc.y, z = '<span class="zero">—</span>';
    var h = '<table class="fcdt fcdt2 fcdt3 tsno"><thead><tr><th class="l"></th>' + Y.map(function(y, j){ return '<th>' + y + (j === 0 ? 'A' : 'E') + '</th>'; }).join('') + '</tr></thead><tbody>';
    var K = [['營收', 2, 3, 4, 'rev'], ['EPS', 5, 6, 7, 'eps']].filter(function(k){ return _fc.f === 'all' || _fc.f === k[4]; });
    var hit = function(k, j){ var c = (r[k[3]] || [])[j]; return j > 0 && c != null && Math.abs(c) >= 0.0005; };
    // 同日使用者：排列照原本（營收 修正前／修正後／變動，再來 EPS 三列），底色照三種（修正前／修正後／變動）各自一色
    K.forEach(function(k, ki){
      [['修正前', 1, 'g0'], ['修正後', 2, 'g1'], ['變動', 3, 'g2']].forEach(function(G, gi){
        h += '<tr class="' + G[2] + (gi === 0 && ki > 0 ? ' fcgs' : '') + '"><td class="l">' + k[0] + '　' + G[0] + '</td>' + Y.map(function(y, j){
          if (!hit(k, j)) return '<td>' + z + '</td>';
          var v = (r[k[G[1]]] || [])[j];
          if (G[1] === 3) return '<td><span class="' + (v > 0 ? 'up' : 'down') + '">' + (v > 0 ? '+' : '') + (v * 100).toFixed(1) + '%</span></td>';
          return '<td>' + (v == null ? z : nf(v)) + '</td>';
        }).join('') + '</tr>';
      });
    });
    return h + '</tbody></table>';
  }
  // 2026-11-06 使用者：所有修正共用一張表；同日再改——修正日期放在表格上面，每一天做成一個方塊（日期＋全面上修／下修＋修了哪幾項），
  // 點哪個方塊，下面的表格就換成那一天的修正前後（預設最新一筆）；方塊裡修了哪幾項同日拿掉（下面表格看得到）
  function fcListHTML(){
    var L = fcRows(), nf = function(v){ return v == null ? '—' : (+v).toLocaleString('en-US', {maximumFractionDigits: 2}); };
    var one = _fc.f !== 'all';      // 只看 EPS／只看營收時，只寫年份（2028），不重複寫項目
    if (!(_fc.sel >= 0) || _fc.sel >= L.length) _fc.sel = 0;
    var S = L[_fc.sel];
    var dirOf = function(x){ var up = x.it.every(function(i){ return i.c > 0; }), dn = x.it.every(function(i){ return i.c < 0; });
      return up ? ['up', '全面上修'] : dn ? ['down', '全面下修'] : ['mix', '上修與下修']; };
    return '<div class="fchd"><b>歷史預估修正</b><span class="fcflt">' + [['all', '全部項目'], ['rev', '營收'], ['eps', 'EPS']].map(function(o){
        return '<button class="' + (_fc.f === o[0] ? 'on' : '') + '" data-fcf="' + o[0] + '">' + o[1] + '</button>'; }).join('') + '</span>' +
        '<span class="fcsort">依修正日期排序，點方塊看那一天</span></div>' +
      (L.length ? '<div class="fctiles">' + L.slice(0, _fc.n).map(function(x, k){
          var d = dirOf(x);
          return '<button class="fctile ' + d[0] + (k === _fc.sel ? ' on' : '') + '" type="button" data-fcs="' + k + '">' +
            '<b>' + esc(x.d) + '</b><span class="fctd">' + d[1] + '</span></button>';
        }).join('') +
        (L.length > _fc.n ? '<button class="fctile fcmore3" type="button" data-fcmore="1">更多<br>（還有 ' + (L.length - _fc.n) + ' 筆）</button>' : '') + '</div>' : '<div class="pempty">這個項目沒有修正紀錄。</div>') +
      (S ? '<div class="fcbox fcone">' + fcDetailHTML(S.r, nf) + '</div>' : '');
  }
  var _pjSeq = 0, _bSec = null;   // _bSec：基本資訊目前顯示哪一段（按鈕上的字），換股票沿用
  function pJump(t){
    var card = document.getElementById('pcard'), bg = document.getElementById('pbg'), nav = document.getElementById('pnav');
    if (!card || !bg) return;
    var h = [].slice.call(card.querySelectorAll('.psec > .psech, .pgrp')).filter(function(e){
      if (e.closest('.pvpane.off')) return false;
      if (e.classList.contains('pgrp')) return e.getAttribute('data-nav') === t;
      if (e.getAttribute('data-nav')) return e.getAttribute('data-nav') === t;   // 標題改成圖示＋粗體字之後（2026-11-05）認 data-nav
      var s = ''; [].forEach.call(e.childNodes, function(n){ if (n.nodeType === 3) s += n.textContent; });
      return s.trim().indexOf(t) === 0;
    })[0];
    if (!h) return;
    var stk = document.getElementById('pstick') || nav;          // 2026-11-03 置頂的是整個 .pstick（股名列＋跳轉列）
    var y = h.getBoundingClientRect().top - bg.getBoundingClientRect().top + bg.scrollTop - (stk ? stk.offsetHeight : 0) - 8;
    bg.scrollTo({top: Math.max(0, y)});
  }
  // 基本資訊的財報各段（營收、利潤率、費用率、EPS、資本報酬、現金流量、資本支出、合約負債、資產負債結構、負債比）。
  // 原本寫在 open() 裡，2026-12-07 抽出來讓美股個股頁共用（_US 時讀 BUNDLE.usobs.fin，格式跟 BUNDLE.fin 一樣，金額單位億美元）
  var US_FSRC = '資料來源：美國證管會 SEC EDGAR 公開財報（10-Q 季報、10-K 年報）。';
  function fnU(){ return _US ? '億美元' : '億'; }
  function finParts(id, RV, revMSub, revMBody, revYrHTML){
    // BUNDLE.fin（selfbuilt._fin／eps.py，觀測站綜合損益表彙總表）：s[id]＝[EPS, 營收億, 營收年增, 毛利率, 營業費用率, 營益率, 淨利率, 月營收補的, 近四季 EPS]
    // 2026-11-04 使用者：營收 年／季／月、利潤率 年／季、費用率 年／季、EPS 年／季／近四季 可以切換。
    // 四種圖收成吃「一組期別」C 的函式：C.N 幾期、C.lab 橫軸字、C.tt 提示框標題、C.X 位置，加上各數列（年度＝FN.a 的年初累計）
    var FN = (typeof BUNDLE !== 'undefined' && (_US ? (BUNDLE.usobs || {}).fin : BUNDLE.fin)) || {}, fr = FN.s && FN.s[id], finHTML = '', revCard = '', mgHTML = '', oxHTML = '';
    var W2 = _pw || 760;
    var XN = function(N){ return function(k, PL, PR){ return PL + (k + .5) * (W2 - PL - PR) / N; }; };
    var pc1 = function(v){ return v == null ? '—' : (v >= 0 ? '+' : '') + v.toFixed(1) + '%'; };
    var eS = function(v){ return v == null ? '—' : v.toFixed(2); };
    var fHas = function(a){ return !!a && a.some(function(v){ return v != null; }); };
    // 2026-11-06 使用者：最後幾期還沒有財報（季別是跟著月營收排到最新一季）→ 利潤率、費用率的圖不要延伸到那幾期，橫軸只畫到最後一期有數字的
    var fnTrim = function(C, arrs){
      var last = -1;
      arrs.forEach(function(a){ (a || []).forEach(function(v, k){ if (v != null && k > last) last = k; }); });
      if (last < 0 || last >= C.N - 1) return C;
      var o = {}; for (var k in C) o[k] = C[k];
      o.N = last + 1; o.X = XN(last + 1);
      ['EP', 'QR', 'QY', 'QF', 'GM', 'OX', 'OM', 'NM', 'ROE', 'ROA', 'OCF', 'OCN', 'DR', 'CA', 'NCA', 'CL', 'NCL', 'EQ', 'CPX', 'CLB', 'ICF', 'FNC', 'FCF', 'NCF', 'CPA', 'CLR'].forEach(function(k){ if (Array.isArray(o[k])) o[k] = o[k].slice(0, o.N); });
      if (o.cur >= o.N) o.cur = o.N - 1;
      return o;
    };
    // ① EPS：單一數列的柱狀圖，從 0 起算（EPS 有正有負，0 是有意義的基準），紅＝獲利、綠＝虧損（台股慣例）
    var epsChart = function(C){
      C = fnTrim(C, [C.EP]);
      // 2026-11-06 使用者：加年增率折線（右軸，%），跟月營收那張一樣；年增＝跟 lag 期前（季＝去年同季、年＝前一年）比，前期虧損或沒資料就不算
      var EP = C.EP, N = C.N, H = 250, PL = FN_PL, PR = 56, PT = 28, PB = 30, ok = EP.filter(function(v){ return v != null; });
      if (!ok.length) return '';
      var YY = EP.map(function(v, k){ var b = k >= C.lag ? EP[k - C.lag] : null; return v != null && b != null && b > 0 ? (v / b - 1) * 100 : null; });
      var okY = YY.filter(function(v){ return v != null; }), tr = okY.length ? niceTicks(Math.min.apply(null, okY.concat([0])), Math.max.apply(null, okY.concat([0])), 4) : null;
      var YR = function(v){ return H - PB - (v - tr[0]) / (tr[1] - tr[0]) * (H - PT - PB); };
      var t = niceTicks(Math.min.apply(null, ok.concat([0])), Math.max.apply(null, ok.concat([0])), 4);
      var Y = function(v){ return H - PB - (v - t[0]) / (t[1] - t[0]) * (H - PT - PB); };
      var bw = (W2 - PL - PR) / N, rbw = Math.min(bw * .6, 40), g = '', gE = '', gL = '', y, mx = Math.max.apply(null, ok), LOe = labGet('eps'), ELp = {};
      for (y = t[0]; y <= t[1] + t[2] / 2; y += t[2])
        g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" class="ryg"/>' +
             '<text x="' + (PL - 8) + '" y="' + (Y(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + (+y.toFixed(2)) + '</text>';
      g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + Y(0).toFixed(1) + '" y2="' + Y(0).toFixed(1) + '" class="rv0"/>';
      if (tr) for (y = tr[0]; y <= tr[1] + tr[2] / 2; y += tr[2])
        g += '<text x="' + (W2 - PR + 8) + '" y="' + (YR(y) + 4).toFixed(1) + '" class="rya rvr">' + (+y.toFixed(1)) + '%</text>';
      EP.forEach(function(v, k){
        var x = C.X(k, PL, PR);
        if (window.innerWidth <= 700 ? (N - 1 - k) % 3 === 0 : (bw >= 26 || (N - 1 - k) % 2 === 0)) g += '<text x="' + x.toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + esc(C.lab(k)) + '</text>';
        if (v == null) return;
        var y0 = Y(0), y1 = Y(v), top = Math.min(y0, y1), h = Math.max(2, Math.abs(y1 - y0));
        gE += '<rect class="fneb hcpt ' + (v >= 0 ? 'fnpos' : 'fnneg') + (k === C.cur ? ' cur' : '') + '" data-k="' + k + '" x="' + (x - rbw / 2).toFixed(1) + '" y="' + top.toFixed(1) +
             '" width="' + rbw.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="3"/>';
        var bl = v >= 0 ? labBarLine(top, labOn(LOe, 'EPS', k, N, bw), YY[k] != null && tr ? YR(YY[k]) : 0, YY[k] != null && !!tr && labOn(LOe, '年增率', k, N, bw)) : {bar: top + h + 14, up: true, inBar: false};
        ELp[k] = bl.up;
        if (labOn(LOe, 'EPS', k, N, bw))   // 2026-11-06：原本固定標最新、最高、虧損的 → 改成「數值」選單決定標哪一段
          gE += '<text x="' + x.toFixed(1) + '" y="' + bl.bar.toFixed(1) + '" class="rvv' + (k === C.cur ? ' cur' : '') + (bl.inBar ? ' inb' : '') + '" text-anchor="middle">' + v.toFixed(2) + '</text>';
      });
      if (tr){
        var P = [];
        YY.forEach(function(v, k){ if (v != null) P.push([C.X(k, PL, PR), YR(v)]); });
        if (P.length > 1) gL += '<path d="' + smoothD(P) + '" fill="none" stroke="#C9A048" stroke-width="2.4" stroke-linejoin="round"/>';
        YY.forEach(function(v, k){ if (v != null) gL += '<circle class="rvd hcpt" data-k="' + k + '" cx="' + C.X(k, PL, PR).toFixed(1) + '" cy="' + YR(v).toFixed(1) + '" r="3.5"/>'; });
        YY.forEach(function(v, k){ if (v != null && labOn(LOe, '年增率', k, N, bw)) gL += labTag(C.X(k, PL, PR), YR(v), (v > 0 ? '+' : '') + v.toFixed(1) + '%', '#C9A048', ELp[k] !== false, true, PL, W2 - PR); });
      }
      // 圖例開關（2026-11-06 使用者：同月營收，點 EPS／年增率開關那一組；年、季、近四季三張共用同一份選擇）
      var eH = tgHidden('epsv');
      if (eH['EPS'] && eH['年增率']) eH = {};
      var eG = function(k, inner){ return '<g data-s="' + k + '"' + (eH[k] ? ' style="display:none"' : '') + '>' + inner + '</g>'; };
      _tg.epsv = {hide: eH, keys: tr ? ['EPS', '年增率'] : ['EPS'], redraw: function(b){
        [].forEach.call(b.parentNode.nextElementSibling.querySelectorAll('[data-s]'), function(e){ e.style.display = eH[e.getAttribute('data-s')] ? 'none' : ''; });
      }};
      return '<div class="rylg">' + tgBtn('epsv', 'EPS', eH, '<i class="rvlb fnepslb"></i>' + C.epsName + '（左軸，' + (_US ? '美元' : '元') + '）') + (tr ? tgBtn('epsv', '年增率', eH, '<i class="rvll"></i>年增率（右軸，%）') : '') +
          labCtl('eps', tr ? ['EPS', '年增率'] : ['EPS'], '期') + '</div>' + hcChart(W2, H, PT, PB, EP.map(function(v, k){ return C.X(k, PL, PR); }), g + eG('EPS', gE) + eG('年增率', gL), function(k){
        var e4 = k >= C.lag ? EP[k - C.lag] : null;
        return '<div class="ryth">' + esc(C.tt(k)) + '</div><div><span>' + C.epsName + '</span><b>' + eS(EP[k]) + (_US ? ' 美元' : ' 元') + '</b></div>' +
               '<div><span>' + C.lagName + '</span><b>' + (e4 == null ? '—' : eS(e4) + (_US ? ' 美元' : ' 元')) + '</b></div>' +   // 2026-11-06 使用者：跟上面那行一樣（粗體＋元）
               (C.lag === 4 ? '<div><span>季增率</span>' + (function(){ var a = EP[k], b = k ? EP[k - 1] : null, d = a != null && b > 0 ? (a / b - 1) * 100 : null;
                 return '<em class="' + (d == null ? '' : d >= 0 ? 'up' : 'dn') + '">' + pc1(d) + '</em>'; })() + '</div>' : '') +
               '<div><span>年增率</span><em class="' + (YY[k] == null ? '' : YY[k] >= 0 ? 'up' : 'dn') + '">' + pc1(YY[k]) + '</em></div>' +
               (C.QF && C.QF[k] ? '<div class="fnnote">財報還沒公布</div>' : '');
      }) + fnTbl(EP.map(function(v, k){ return C.lab(k); }), [{n: C.epsName === 'EPS' ? 'EPS（' + (_US ? '美元' : '元') + '）' : '近四季EPS(' + (_US ? '美元' : '元') + ')', v: EP, f: 'eps', dqk: 'rate1'}, {n: '年增率', v: YY, f: 'pctc', dqk: 'none'}], C.lag === 4 ? '季增率' : null, {W: W2, PL: PL, PR: PR});
    };
    // ② 營收：跟月營收同一種圖（2026-10-26 使用者選的：柱＝營收、折線＝年增）；用月營收補的柱子用斜線
    var revChart = function(C){
      var QR = C.QR, QY = C.QY, QF = C.QF || [], N = C.N;
      var H = 274, PL = FN_PL, PR = 56, PT = 44, PB = 30, ok = QR.filter(function(v){ return v != null; });
      if (!ok.length) return '';
      var mx = Math.max.apply(null, ok), mn = Math.min.apply(null, ok), fl0 = mn - (mx - mn) * .15, RU = revUnit(mx);
      if (!(mx > fl0)) fl0 = 0;
      var tl = niceTicks(Math.max(0, fl0), mx, 4), okY = QY.filter(function(v){ return v != null; });
      var tr = niceTicks(Math.min.apply(null, okY.concat([0])), Math.max.apply(null, okY.concat([0])), 4);
      var YL = function(v){ return H - PB - (v - tl[0]) / (tl[1] - tl[0]) * (H - PT - PB); };
      var YR = function(v){ return H - PB - (v - tr[0]) / (tr[1] - tr[0]) * (H - PT - PB); };
      var bw = (W2 - PL - PR) / N, rbw = Math.min(bw * .6, 40), g = '', y, LOr = labGet('rev'), RLp = {};
      for (y = tl[0]; y <= tl[1] + tl[2] / 2; y += tl[2])
        g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + YL(y).toFixed(1) + '" y2="' + YL(y).toFixed(1) + '" class="ryg"/>' +
             '<text x="' + (PL - 8) + '" y="' + (YL(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + revAxLab(y, tl[1], tl[2], RU) + '</text>';
      for (y = tr[0]; y <= tr[1] + tr[2] / 2; y += tr[2])
        g += '<text x="' + (W2 - PR + 8) + '" y="' + (YR(y) + 4).toFixed(1) + '" class="rya rvr">' + (+y.toFixed(1)) + '%</text>';
      g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + YR(0).toFixed(1) + '" y2="' + YR(0).toFixed(1) + '" class="rv0"/>';
      QR.forEach(function(v, k){
        var x = C.X(k, PL, PR);
        if (window.innerWidth <= 700 ? (N - 1 - k) % 3 === 0 : (bw >= 26 || (N - 1 - k) % 2 === 0)) g += '<text x="' + x.toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + esc(C.lab(k)) + '</text>';
        if (v == null) return;
        var top = YL(Math.max(v, tl[0])), cls = k === N - 1 ? ' cur' : '';
        g += '<rect class="rvb hcpt' + cls + (QF[k] ? ' fnfill' : '') + '" data-k="' + k + '" x="' + (x - rbw / 2).toFixed(1) + '" y="' + top.toFixed(1) +
             '" width="' + rbw.toFixed(1) + '" height="' + Math.max(2, H - PB - top).toFixed(1) + '" rx="3"/>';
        // 最新一期的對話框 2026-11-06 拿掉（同月營收：會被年增率的線擋住）；改由「數值」選單標
        var bl = labBarLine(top, labOn(LOr, '營收', k, N, bw), QY[k] != null ? YR(QY[k]) : 0, QY[k] != null && labOn(LOr, '年增率', k, N, bw));
        RLp[k] = bl.up;
        if (labOn(LOr, '營收', k, N, bw)) g += '<text x="' + x.toFixed(1) + '" y="' + bl.bar.toFixed(1) + '" class="rvv' + (bl.inBar ? ' inb' : '') + '" text-anchor="middle">' + revVLab(v, RU) + '</text>';
      });
      var P = [];
      QY.forEach(function(v, k){ if (v != null) P.push([C.X(k, PL, PR), YR(v)]); });
      if (P.length > 1) g += '<path d="' + smoothD(P) + '" fill="none" stroke="#C9A048" stroke-width="2.4" stroke-linejoin="round"/>';
      QY.forEach(function(v, k){ if (v != null) g += '<circle class="rvd hcpt" data-k="' + k + '" cx="' + C.X(k, PL, PR).toFixed(1) + '" cy="' + YR(v).toFixed(1) + '" r="3.5"/>'; });
      QY.forEach(function(v, k){ if (v != null && labOn(LOr, '年增率', k, N, bw)) g += labTag(C.X(k, PL, PR), YR(v), (v > 0 ? '+' : '') + v.toFixed(1) + '%', '#C9A048', RLp[k] !== false, true, PL, W2 - PR); });
      return '<div class="rylg"><span><i class="rvlb"></i>' + C.revName + '（左軸，' + RU.u + (_US ? '美元' : '元') + '）</span><span><i class="rvll"></i>年增率（右軸，%）</span>' +
             (QF.indexOf(1) >= 0 ? '<span><i class="fnfilllb"></i>' + C.fillLeg + '</span>' : '') + labCtl('rev', ['營收', '年增率'], '期') + '</div>' +
        hcChart(W2, H, PT, PB, QR.map(function(v, k){ return C.X(k, PL, PR); }), g, function(k){
          return '<div class="ryth">' + esc(C.tt(k)) + (QF[k] ? C.fillTT : '') + '</div>' +
                 '<div><span>營收</span><b>' + (QR[k] == null ? '—' : revFmt(QR[k], RU) + ' ' + RU.u + (_US ? '美元' : '')) + '</b></div>' +
                 (C.lag === 4 ? '<div><span>季增率</span>' + (function(){ var a = QR[k], b = k ? QR[k - 1] : null, d = a != null && b > 0 ? (a / b - 1) * 100 : null;
                   return '<em class="' + (d == null ? '' : d >= 0 ? 'up' : 'dn') + '">' + pc1(d) + '</em>'; })() + '</div>' : '') +
                 '<div><span>年增率</span><em class="' + (QY[k] == null ? '' : QY[k] >= 0 ? 'up' : 'dn') + '">' + pc1(QY[k]) + '</em></div>';
        }) + fnTbl(QR.map(function(v, k){ return C.lab(k); }), [{n: C.revName + '（' + RU.u + '）', v: QR, f: RU.f, dqk: 'rate1'}, {n: '年增率', v: QY, f: 'pctc', dqk: 'none'}], C.lag === 4 ? '季增率' : null, {W: W2, PL: PL, PR: PR});
    };
    // ③ 利潤率：毛利率／營益率／淨利率三條線，同一個 % 軸。線尾的名字＋數值 2026-11-06 使用者拿掉（上面有圖例、滑鼠移上去有數字）
    // tg＝圖例開關記在哪個名字（季 mg、年 mgy，各記各的）
    var mgChart = function(C, tg){
      var S = [['毛利率', C.GM, '#2563a8'], ['營益率', C.OM, '#e8822d'], ['淨利率', C.NM, '#8e5bd0']].filter(function(s){ return fHas(s[1]); });
      if (!S.length) return '';
      C = fnTrim(C, S.map(function(s){ return s[1]; }));
      S = [['毛利率', C.GM, '#2563a8'], ['營益率', C.OM, '#e8822d'], ['淨利率', C.NM, '#8e5bd0']].filter(function(s){ return fHas(s[1]); });
      var N = C.N, H = 240, PL = FN_PL, PR = 20, PT = 16, PB = 30;
      var mgH = tgHidden(tg);
      if (S.every(function(s){ return mgH[s[0]]; })) mgH = {};
      // 2026-10-31 使用者：跟歷年單月營收一樣，點名字開關那條線；畫圖收成函式，% 軸跟著留下來的線縮放
      var mgDraw = function(hide){
        var V = S.filter(function(s){ return !hide[s[0]]; }), all = [];
        V.forEach(function(s){ s[1].forEach(function(v){ if (v != null) all.push(v); }); });
        var t = niceTicks(Math.min.apply(null, all.concat([0])), Math.max.apply(null, all), 4);
        var Y = function(v){ return H - PB - (v - t[0]) / (t[1] - t[0]) * (H - PT - PB); };
        var bw = (W2 - PL - PR) / N, g = '', y;
        for (y = t[0]; y <= t[1] + t[2] / 2; y += t[2])
          g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" class="ryg"/>' +
               '<text x="' + (PL - 8) + '" y="' + (Y(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + (+y.toFixed(1)) + '%</text>';
        if (t[0] < 0) g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + Y(0).toFixed(1) + '" y2="' + Y(0).toFixed(1) + '" class="rv0"/>';
        for (var k = 0; k < N; k++)
          if (window.innerWidth <= 700 ? (N - 1 - k) % 3 === 0 : (bw >= 26 || (N - 1 - k) % 2 === 0)) g += '<text x="' + C.X(k, PL, PR).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + esc(C.lab(k)) + '</text>';
        V.forEach(function(s){
          var P = [];
          s[1].forEach(function(v, k){ if (v != null) P.push([C.X(k, PL, PR), Y(v)]); });
          if (P.length > 1) g += '<path d="' + smoothD(P) + '" fill="none" stroke="' + s[2] + '" stroke-width="2" stroke-linejoin="round"/>';
          s[1].forEach(function(v, k){ if (v != null) g += '<circle class="hcpt" data-k="' + k + '" cx="' + C.X(k, PL, PR).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="4" fill="' + s[2] + '" stroke="var(--surface)" stroke-width="2"/>'; });
        });
        // 點上數值（2026-11-06）：同一期最高那條標上方、其他標下方
        var LOg = labGet('mg');
        for (var kk = 0; kk < N; kk++){
          g += labStack(C.X(kk, PL, PR), V.filter(function(s){ return s[1][kk] != null && labOn(LOg, s[0], kk, N, bw); })
            .map(function(s){ return {y: Y(s[1][kk]), txt: s[1][kk].toFixed(1) + '%', col: s[2]}; }), PL, W2 - PR);
        }
        return g;
      };
      _tg[tg] = {hide: mgH, keys: S.map(function(s){ return s[0]; }), redraw: function(b){ b.parentNode.nextElementSibling.querySelector('.hcin').innerHTML = mgDraw(mgH); }};
      var xs = []; for (var k = 0; k < N; k++) xs.push(C.X(k, PL, PR));
      return '<div class="rylg">' + S.map(function(s){ return tgBtn(tg, s[0], mgH, '<i style="background:' + s[2] + '"></i>' + s[0]); }).join('') + labCtl('mg', S.map(function(s){ return s[0]; }), '期') + '</div>' +
        hcChart(W2, H, PT, PB, xs, '<g class="hcin">' + mgDraw(mgH) + '</g>', function(k){
          return '<div class="ryth">' + esc(C.tt(k)) + '</div>' +
            // 營業費用率 2026-11-05 使用者拿掉（下面費用率那張圖就有）
            S.filter(function(s){ return !mgH[s[0]]; }).map(function(s){ return '<div class="r4"><span><i class="fndot" style="background:' + s[2] + '"></i>' + s[0] + '</span><b>' + (s[1][k] == null ? '—' : s[1][k].toFixed(1) + '%') + '</b>' + tipCmp(C.lag === 1 ? '年增減' : '季增減', s[1][k], k ? s[1][k - 1] : null) + '</div>'; }).join('');
        }) + fnTbl(xs.map(function(x, k){ return C.lab(k); }), S.map(function(s){ return {n: s[0], v: s[1], f: 'pct'}; }), C.lag === 1 ? '年增減' : '季增減', {W: W2, PL: PL, PR: PR});
    };
    // 營業費用率（2026-11-02 使用者：基本面分頁要有費用率；推銷／管理／研發三項拆開要 XBRL，使用者決定先不拆）
    var oxChart = function(C){
      if (!fHas(C.OX)) return '';
      C = fnTrim(C, [C.OX]);
      var OX = C.OX, N = C.N;
      var H = 200, PL = FN_PL, PR = 20, PT = 16, PB = 30, ok = OX.filter(function(v){ return v != null; }), col = '#5f6b7a';
      var t = niceTicks(Math.min.apply(null, ok.concat([0])), Math.max.apply(null, ok), 4);
      var Y = function(v){ return H - PB - (v - t[0]) / (t[1] - t[0]) * (H - PT - PB); };
      var bw = (W2 - PL - PR) / N, g = '', y, P = [], xs = [];
      for (y = t[0]; y <= t[1] + t[2] / 2; y += t[2])
        g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" class="ryg"/>' +
             '<text x="' + (PL - 8) + '" y="' + (Y(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + (+y.toFixed(1)) + '%</text>';
      for (var k = 0; k < N; k++){
        xs.push(C.X(k, PL, PR));
        if (window.innerWidth <= 700 ? (N - 1 - k) % 3 === 0 : (bw >= 26 || (N - 1 - k) % 2 === 0)) g += '<text x="' + C.X(k, PL, PR).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + esc(C.lab(k)) + '</text>';
      }
      OX.forEach(function(v, k){ if (v != null) P.push([C.X(k, PL, PR), Y(v)]); });
      if (P.length > 1) g += '<path d="' + smoothD(P) + '" fill="none" stroke="' + col + '" stroke-width="2" stroke-linejoin="round"/>';
      OX.forEach(function(v, k){ if (v != null) g += '<circle class="hcpt" data-k="' + k + '" cx="' + C.X(k, PL, PR).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="4" fill="' + col + '" stroke="var(--surface)" stroke-width="2"/>'; });
      var LOx = labGet('ox');
      OX.forEach(function(v, k){ if (v != null && labOn(LOx, '營業費用率', k, N, bw)) g += labTag(C.X(k, PL, PR), Y(v), v.toFixed(1) + '%', col, true, true, PL, W2 - PR); });
      return '<div class="rylg">' + labCtl('ox', ['營業費用率'], '期') + '</div>' + hcChart(W2, H, PT, PB, xs, g, function(k){
        return '<div class="ryth">' + esc(C.tt(k)) + '</div><div class="r4"><span>營業費用率</span><b>' + (OX[k] == null ? '—' : OX[k].toFixed(1) + '%') + '</b>' + tipCmp(C.lag === 1 ? '年增減' : '季增減', OX[k], k ? OX[k - 1] : null) + '</div>';
      }) + fnTbl(xs.map(function(x, k){ return C.lab(k); }), [{n: '營業費用率', v: OX, f: 'pct'}], C.lag === 1 ? '年增減' : '季增減', {W: W2, PL: PL, PR: PR});
    };

    // ── 資本報酬、現金流量、財務體質（2026-11-10 使用者）：三種圖，畫法、表格、浮動框都跟利潤率那幾張一樣 ──
    // lnChart：幾條 % 線（defs＝[[名稱, C 的欄位, 顏色]]），tg＝圖例開關、數值標籤記在哪個名字
    // defs＝[[名稱, C 的欄位, 顏色, r]]；r＝這條畫在右邊的 % 軸（2026-11-10 資本支出：金額三條在左軸、資本支出% 在右軸，一張圖一張表）
    var lnChart = function(C, tg, defs, u){   // u＝'億' 時左軸畫金額（可正可負、軸不帶 %），沒給＝百分比
      var isM = u === '億';
      var S0 = defs.filter(function(d){ return fHas(C[d[1]]); });
      if (!S0.length) return '';
      C = fnTrim(C, S0.map(function(d){ return C[d[1]]; }));
      var S = S0.map(function(d){ return [d[0], C[d[1]], d[2], !!d[3]]; });
      var pc = function(s){ return !isM || s[3]; };
      var fv = function(s, v){ return pc(s) ? nfx(v, 1) + '%' : nfx(v, 1); };
      var hasR = S.some(function(s){ return s[3]; });
      var N = C.N, H = 240, PL = FN_PL, PR = hasR ? 60 : 20, PT = 30, PB = 30, hid = tgHidden(tg);   // PT 30：最高點上方的數值標籤不會被切掉
      if (S.every(function(s){ return hid[s[0]]; })) hid = {};
      var ax = function(V){
        var all = [];
        V.forEach(function(s){ s[1].forEach(function(v){ if (v != null) all.push(v); }); });
        if (!all.length) return null;
        var lo0 = Math.min.apply(null, all.concat([0])), hi0 = Math.max.apply(null, all.concat([0]));
        var t = niceTicks(lo0 < 0 ? lo0 - (hi0 - lo0) * 0.12 : lo0, hi0 + (hi0 - lo0) * 0.08, 4);   // 上下多留一點：最高點不貼頂線、負值的標籤不壓到下面的季別
        return {t: t, Y: function(v){ return H - PB - (v - t[0]) / (t[1] - t[0]) * (H - PT - PB); }};
      };
      var draw = function(hide){
        var V = S.filter(function(s){ return !hide[s[0]]; }), A = ax(V.filter(function(s){ return !s[3]; })), B = ax(V.filter(function(s){ return s[3]; }));
        var YY = function(s){ return (s[3] ? B : A).Y; };
        var bw = (W2 - PL - PR) / N, g = '', y;
        if (A) for (y = A.t[0]; y <= A.t[1] + A.t[2] / 2; y += A.t[2])
          g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + A.Y(y).toFixed(1) + '" y2="' + A.Y(y).toFixed(1) + '" class="ryg"/>' +
               '<text x="' + (PL - 8) + '" y="' + (A.Y(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + (isM ? (+y.toFixed(0)).toLocaleString('en-US') : (+y.toFixed(1)) + '%') + '</text>';
        if (B) for (y = B.t[0]; y <= B.t[1] + B.t[2] / 2; y += B.t[2]){
          if (!A) g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + B.Y(y).toFixed(1) + '" y2="' + B.Y(y).toFixed(1) + '" class="ryg"/>';
          g += '<text x="' + (W2 - PR + 8) + '" y="' + (B.Y(y) + 4).toFixed(1) + '" class="rya rvr">' + (+y.toFixed(0)) + '%</text>';
        }
        if (A && A.t[0] < 0) g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + A.Y(0).toFixed(1) + '" y2="' + A.Y(0).toFixed(1) + '" class="rv0"/>';
        for (var k = 0; k < N; k++)
          if (window.innerWidth <= 700 ? (N - 1 - k) % 3 === 0 : (bw >= 26 || (N - 1 - k) % 2 === 0)) g += '<text x="' + C.X(k, PL, PR).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + esc(C.lab(k)) + '</text>';
        V.forEach(function(s){
          var P = [], Y = YY(s);
          s[1].forEach(function(v, k){ if (v != null) P.push([C.X(k, PL, PR), Y(v)]); });
          if (P.length > 1) g += '<path d="' + smoothD(P) + '" fill="none" stroke="' + s[2] + '" stroke-width="2" stroke-linejoin="round"' + (s[3] ? ' stroke-dasharray="6 4"' : '') + '/>';
          s[1].forEach(function(v, k){ if (v != null) g += '<circle class="hcpt" data-k="' + k + '" cx="' + C.X(k, PL, PR).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="4" fill="' + s[2] + '" stroke="var(--surface)" stroke-width="2"/>'; });
        });
        var LO = labGet(tg);
        for (var kk = 0; kk < N; kk++)
          g += labStack(C.X(kk, PL, PR), V.filter(function(s){ return s[1][kk] != null && labOn(LO, s[0], kk, N, bw); })
            .map(function(s){ return {y: YY(s)(s[1][kk]), txt: fv(s, s[1][kk]), col: s[2]}; }), PL, W2 - PR);
        return g;
      };
      _tg[tg] = {hide: hid, keys: S.map(function(s){ return s[0]; }), redraw: function(b){ b.parentNode.nextElementSibling.querySelector('.hcin').innerHTML = draw(hid); }};
      var xs = []; for (var k = 0; k < N; k++) xs.push(C.X(k, PL, PR));
      var dq = C.lag === 1 ? '年增減' : '季增減';
      return '<div class="rylg">' + (S.length > 1 ? S.map(function(s){ return tgBtn(tg, s[0], hid, '<i style="background:' + s[2] + '"></i>' + s[0] + (s[3] ? '（右軸）' : '')); }).join('') : '') + labCtl(tg, S.map(function(s){ return s[0]; }), '期') + '</div>' +
        hcChart(W2, H, PT, PB, xs, '<g class="hcin">' + draw(hid) + '</g>', function(k){
          return '<div class="ryth">' + esc(C.tt(k)) + '</div>' + S.filter(function(s){ return !hid[s[0]]; }).map(function(s){
            return '<div class="r4"><span><i class="fndot" style="background:' + s[2] + '"></i>' + s[0] + '</span><b>' + (s[1][k] == null ? '—' : fv(s, s[1][k]) + (pc(s) ? '' : ' 億')) + '</b>' +
              (pc(s) && !isM ? tipCmp(dq, s[1][k], k ? s[1][k - 1] : null) : '') + '</div>'; }).join('');
        }) + fnTbl(xs.map(function(x, k){ return C.lab(k); }), S.map(function(s){ return pc(s) ? {n: s[0], v: s[1], f: 'pct', dqk: isM ? 'none' : undefined} : {n: s[0], v: s[1], f: s[0] === '資本支出' ? 'revred' : 'rev', dqk: 'none'}; }), isM ? null : dq, {W: W2, PL: PL, PR: PR});
    };
    // brChart：有正有負的柱狀圖（億），紅＝流入、綠＝流出（台股慣例），從 0 起算
    var brChart = function(C, tg, name, key){
      if (!fHas(C[key])) return '';
      C = fnTrim(C, [C[key]]);
      var V = C[key], N = C.N, H = 240, PL = FN_PL, PR = 20, PT = 32, PB = 30, ok = V.filter(function(v){ return v != null; });
      var t = niceTicks(Math.min.apply(null, ok.concat([0])), Math.max.apply(null, ok.concat([0])), 4);
      var Y = function(v){ return H - PB - (v - t[0]) / (t[1] - t[0]) * (H - PT - PB); };
      var bw = (W2 - PL - PR) / N, rbw = Math.min(bw * .6, 40), g = '', y, xs = [], LO = labGet(tg);
      for (y = t[0]; y <= t[1] + t[2] / 2; y += t[2])
        g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" class="ryg"/>' +
             '<text x="' + (PL - 8) + '" y="' + (Y(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + (+y.toFixed(1)).toLocaleString('en-US') + '</text>';
      g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + Y(0).toFixed(1) + '" y2="' + Y(0).toFixed(1) + '" class="rv0"/>';
      V.forEach(function(v, k){
        var x = C.X(k, PL, PR); xs.push(x);
        if (window.innerWidth <= 700 ? (N - 1 - k) % 3 === 0 : (bw >= 26 || (N - 1 - k) % 2 === 0)) g += '<text x="' + x.toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + esc(C.lab(k)) + '</text>';
        if (v == null) return;
        var y0 = Y(0), y1 = Y(v), top = Math.min(y0, y1), h = Math.max(2, Math.abs(y1 - y0));
        g += '<rect class="fneb hcpt ' + (v >= 0 ? 'fnpos' : 'fnneg') + '" data-k="' + k + '" x="' + (x - rbw / 2).toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + rbw.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="3"/>';
        if (labOn(LO, name, k, N, bw)) g += '<text x="' + x.toFixed(1) + '" y="' + (v >= 0 ? top - 6 : top + h + 14).toFixed(1) + '" class="rvv" text-anchor="middle">' + nfx(v, 1) + '</text>';
      });
      var dq = C.lag === 1 ? '年增率' : '季增率';
      return '<div class="rylg">' + labCtl(tg, [name], '期') + '</div>' + hcChart(W2, H, PT, PB, xs, g, function(k){
        return '<div class="ryth">' + esc(C.tt(k)) + '</div><div class="r4"><span>' + name + '</span><b>' + (V[k] == null ? '—' : nfx(V[k], 2) + ' 億') + '</b></div>';
      }) + fnTbl(xs.map(function(x, k){ return C.lab(k); }), [{n: name, v: V, f: 'rev', dqk: 'none'}], null, {W: W2, PL: PL, PR: PR});   // 單位（億）寫在標題右邊，列名欄放不下
    };
    // stChart：資產負債結構——每一期兩根並排的堆疊柱：左＝資產（流動、非流動），右＝負債＋權益（流動負債、非流動負債、權益），單位億
    var stChart = function(C){
      var A = [['流動資產', 'CA', '#2563a8'], ['非流動資產', 'NCA', '#8fb3dc']], B = [['流動負債', 'CL', '#d9534f'], ['非流動負債', 'NCL', '#f0a39f'], ['權益', 'EQ', '#c9a048']];
      if (!fHas(C.CA) || !fHas(C.CL)) return '';
      C = fnTrim(C, [C.CA]);
      var N = C.N, H = 250, PL = FN_PL, PR = 20, PT = 16, PB = 30, mx = 0, xs = [];
      for (var k = 0; k < N; k++){
        var sa = (C.CA[k] || 0) + (C.NCA[k] || 0), sb = (C.CL[k] || 0) + (C.NCL[k] || 0) + (C.EQ[k] || 0);
        mx = Math.max(mx, sa, sb);
      }
      var t = niceTicks(0, mx || 1, 4), Y = function(v){ return H - PB - (v - t[0]) / (t[1] - t[0]) * (H - PT - PB); };
      var bw = (W2 - PL - PR) / N, cw = Math.min(bw * .34, 22), g = '', y;
      for (y = t[0]; y <= t[1] + t[2] / 2; y += t[2])
        g += '<line x1="' + PL + '" x2="' + (W2 - PR) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" class="ryg"/>' +
             '<text x="' + (PL - 8) + '" y="' + (Y(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + (+y.toFixed(0)).toLocaleString('en-US') + '</text>';
      var stack = function(defs, k, x){
        var acc = 0, o = '';
        defs.forEach(function(d){
          var v = C[d[1]][k];
          if (v == null || v <= 0) return;
          o += '<rect x="' + x.toFixed(1) + '" y="' + Y(acc + v).toFixed(1) + '" width="' + cw.toFixed(1) + '" height="' + Math.max(1, Y(acc) - Y(acc + v)).toFixed(1) + '" fill="' + d[2] + '"/>';
          acc += v;
        });
        return o;
      };
      for (k = 0; k < N; k++){
        var x = C.X(k, PL, PR); xs.push(x);
        if (window.innerWidth <= 700 ? (N - 1 - k) % 3 === 0 : (bw >= 26 || (N - 1 - k) % 2 === 0)) g += '<text x="' + x.toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + esc(C.lab(k)) + '</text>';
        if (C.CA[k] == null && C.CL[k] == null) continue;
        g += '<g class="hcpt" data-k="' + k + '">' + stack(A, k, x - cw - 1) + stack(B, k, x + 1) + '</g>';
      }
      var all = A.concat(B), f2 = function(v){ return v == null ? '—' : nfx(v, 1) + ' 億'; };
      return '<div class="rylg">' + all.map(function(d){ return '<span class="rybtn"><i style="background:' + d[2] + '"></i>' + d[0] + '</span>'; }).join('') + '</div>' +
        hcChart(W2, H, PT, PB, xs, g, function(k){
          var sa = (C.CA[k] || 0) + (C.NCA[k] || 0);
          // 2026-11-10 使用者：資產＝負債＋權益 → 非流動資產下面一條分隔線；名稱、數值、百分比三欄對齊
          // 2026-11-11 使用者：資產、負債＋權益分成兩塊不同底色
          return '<div class="ryth">' + esc(C.tt(k)) + '</div><table class="stt"><tbody class="sta">' + all.map(function(d, j){
            var v = C[d[1]][k];
            return (j === 2 ? '</tbody><tbody class="stsp"><tr><td colspan="3"></td></tr></tbody><tbody class="stl">' : '') + '<tr><td><span class="sttn"><i class="fndot" style="background:' + d[2] + '"></i>' + d[0] + '</span></td><td class="sv">' + f2(v) + '</td><td class="sp"><span>' + (v != null && sa > 0 ? nfx(v / sa * 100, 1) + '%' : '—') + '</span></td></tr>';
          }).join('') + '</tbody></table>';
        }) + fnTbl(xs.map(function(x, k){ return C.lab(k); }), (function(){
          // 2026-11-10 使用者：表格分「資產」一欄、「負債權益」一欄，各加總計；百分比（佔總資產）預設隱藏，按左上角的鈕才出現
          var TA = C.CA.map(function(v, k){ return v == null && C.NCA[k] == null ? null : (v || 0) + (C.NCA[k] || 0); });
          var TL = C.CL.map(function(v, k){ return v == null && C.NCL[k] == null && C.EQ[k] == null ? null : (v || 0) + (C.NCL[k] || 0) + (C.EQ[k] || 0); });
          var sh = function(V){ return V.map(function(v, k){ return v == null || !TA[k] ? null : v / TA[k] * 100; }); };
          var row = function(n, V){ return {n: n, v: V, f: 'int', dqk: 'share', sh: sh(V), dqn: '　佔總資產'}; };
          return [row('流動資產', C.CA), row('非流動資產', C.NCA), {n: '資產總計', v: TA, f: 'int', dqk: 'none', cls: 'fnsum'},
                  row('流動負債', C.CL), row('非流動負債', C.NCL), row('權益', C.EQ), {n: '負債＋權益', v: TL, f: 'int', dqk: 'none', cls: 'fnsum'}];
        })(), '佔比', {W: W2, PL: PL, PR: PR});
    };

    // 季：觀測站單季（本季累計 − 上季累計）
    var CQ = null, CY = null, CT = null, CRY = null;
    if (fr && FN.q){
      var FQ = FN.q, ql = function(q){ return q.slice(2, 4) + 'Q' + q[5]; };
      CQ = {N: FQ.length, X: XN(FQ.length), lab: function(k){ return ql(FQ[k]); }, tt: function(k){ return FQ[k]; },
            EP: fr[0], QR: fr[1], QY: fr[2], GM: fr[3], OX: fr[4], OM: fr[5], NM: fr[6], QF: fr[7] || [],
            lag: 4, lagName: '去年同季', epsName: 'EPS', revName: '季營收', fillLeg: '財報未出，用月營收加總', fillTT: '（月營收加總）'};
      // 2026-11-10：資本報酬、現金流量、財務體質（selfbuilt 第 10～19 欄）
      ['ROE', 'ROA', 'OCF', 'OCN', 'DR', 'CA', 'NCA', 'CL', 'NCL', 'EQ', 'CPX', 'CLB', 'ICF', 'FNC', 'FCF', 'NCF', 'CPA', 'CLR'].forEach(function(nm, j){ CQ[nm] = fr[9 + j] || []; });
      CQ.cur = -1;
      for (var k0 = CQ.N - 1; k0 >= 0; k0--) if (CQ.EP[k0] != null){ CQ.cur = k0; break; }
      // 近四季：每一季往回加總四季的 EPS（selfbuilt 第 9 欄）
      if (fHas(fr[8])){
        CT = {N: CQ.N, X: CQ.X, lab: CQ.lab, tt: function(k){ return FQ[k] + ' 往回四季'; }, EP: fr[8], lag: 4, lagName: '一年前', epsName: '近四季 EPS', cur: -1};
        for (k0 = CT.N - 1; k0 >= 0; k0--) if (CT.EP[k0] != null){ CT.cur = k0; break; }
      }
    }
    // 年：該年最後一季的年初累計；當年還沒結束＝前 N 季
    var FA = FN.a && FN.a[id], YA = FN.ya || [];
    if (FA && YA.length){
      var fcol = function(j){ return FA.map(function(r){ return r ? r[j] : null; }); };
      var fyl = function(k){ var r = FA[k]; return YA[k] + (r && r[7] < 4 ? ' 前 ' + r[7] + ' 季' : ''); };
      CY = {N: YA.length, X: XN(YA.length), lab: fyl, tt: fyl, EP: fcol(0), GM: fcol(3), OX: fcol(4), OM: fcol(5), NM: fcol(6), lag: 1, lagName: '前一年', epsName: 'EPS'};
      ['ROE', 'ROA', 'OCF', 'OCN', 'DR', 'CA', 'NCA', 'CL', 'NCL', 'EQ', 'CPX', 'CLB', 'ICF', 'FNC', 'FCF', 'NCF', 'CPA', 'CLR'].forEach(function(nm, j){ CY[nm] = fcol(8 + j); });
      CY.cur = -1;
      for (k0 = CY.N - 1; k0 >= 0; k0--) if (CY.EP[k0] != null){ CY.cur = k0; break; }
    }
    // 年營收：用月營收加總（每月都有，比財報早），今年＝1～N 月累計、年增跟去年同樣幾個月比
    var RYa = RV.y && RV.y[id];
    if (RYa){
      var rvYs = Object.keys(RYa).sort(), rvS = [], rvG = [], rvF = [], rvN = [];
      rvYs.forEach(function(y, k){
        var m = RYa[y], n = 0, s = 0, p = 0, pm = k ? RYa[rvYs[k - 1]] : null, pok = !!pm;
        m.forEach(function(v, j){ if (v == null) return; n = j + 1; s += v; if (pm && pm[j] != null) p += pm[j]; else pok = false; });
        rvS.push(n ? +s.toFixed(2) : null); rvN.push(n); rvF.push(n && n < 12 ? 1 : 0);
        rvG.push(n && pok && p > 0 ? +((s / p - 1) * 100).toFixed(1) : null);
      });
      var rvL = function(k){ return rvYs[k] + (rvN[k] && rvN[k] < 12 ? ' 1～' + rvN[k] + ' 月' : ''); };
      if (fHas(rvS)) CRY = {N: rvYs.length, X: XN(rvYs.length), lab: rvL, tt: rvL, QR: rvS, QY: rvG, QF: rvF, revName: '年營收', fillLeg: '今年還沒過完，累計到最新月份', fillTT: '（累計）'};
    }

    if (_US && CY) CRY = {N: CY.N, X: CY.X, lab: CY.lab, tt: CY.tt, QR: FA.map(function(r){ return r ? r[1] : null; }), QY: FA.map(function(r){ return r ? r[2] : null; }), QF: [], revName: '年營收', fillLeg: '', fillTT: ''};
    var qSub = CQ ? esc(CQ.lab(CQ.N - 1)) : '';
    var revQ = CQ ? revChart(CQ) : '', revY = CRY ? revChart(CRY) : '';
    revCard = fnCard('rev', {nav: '營收', y: '年度營收與年增率', q: '季度營收與年增率', m: '月營收與年增率', h: '歷年單月營收'}, [
      {v: 'y', lab: '年', sub: '月營收加總', body: revY && revY + helpBox(['每年的營收＝那一年 12 個月的月營收加總；今年還沒過完的是累計到最新月份（柱子是斜線），年增率跟去年同樣幾個月比。'])},
      {v: 'q', lab: '季', sub: qSub, body: revQ && revQ + helpBox(['季營收用財報的營業收入；最新一季財報還沒出來時，先用三個月的月營收加總（柱子是斜線）。', '資料來源：公開資訊觀測站 綜合損益表彙總表、每月營業收入。'])},
      {v: 'm', lab: '月', sub: revMSub, body: revMBody},
      {v: 'h', lab: '歷年', sub: '每一年一條線', body: revYrHTML}], 'm');
    if (_US) revCard = fnCard('rev', {nav: '營收', y: '年度營收與年增率', q: '季度營收與年增率'}, [
      {v: 'y', lab: '年', sub: '會計年度', body: revY && revY + helpBox(['每年的營收＝年報（10-K）的全年營收，年別＝會計年度大部分落在哪一年；金額單位億美元。', US_FSRC])},
      {v: 'q', lab: '季', sub: qSub, body: revQ && revQ + helpBox(['季營收用季報（10-Q）；第四季＝全年減前三季。季別＝那一季大部分落在哪個日曆季（例：9 月底結束的那一季算 Q3）；金額單位億美元。', US_FSRC])}], 'q');
    var mgHelp = ['毛利率＝營業毛利 ÷ 營收；營益率＝營業利益 ÷ 營收；淨利率＝歸屬母公司淨利 ÷ 營收。點上面的名字可以開關那條線。', '金融業沒有毛利、營益，只畫得出淨利率。'];
    var mgY = CY ? mgChart(CY, 'mgy') : '', mgQ = CQ ? mgChart(CQ, 'mg') : '';
    mgHTML = fnCard('mg', {nav: '利潤率', t: '利潤率走勢'}, [
      {v: 'y', lab: '年', sub: '全年', body: mgY && mgY + helpBox(mgHelp.concat(['年＝全年累計數字算的；今年還沒過完的是前幾季累計。']))},
      {v: 'q', lab: '季', sub: '單季', body: mgQ && mgQ + helpBox(mgHelp)}], 'q');
    var oxY = CY ? oxChart(CY) : '', oxQ = CQ ? oxChart(CQ) : '';
    oxHTML = fnCard('ox', {nav: '費用率', t: '費用率走勢'}, [
      {v: 'y', lab: '年', sub: '全年', body: oxY && oxY + helpBox(['營業費用率＝營業費用 ÷ 營收（推銷、管理、研發三項合計）。年＝全年累計，今年還沒過完的是前幾季累計。'])},
      {v: 'q', lab: '季', sub: '單季', body: oxQ && oxQ + helpBox(['營業費用率＝營業費用 ÷ 營收（推銷、管理、研發三項合計）。'])}], 'q');
    if (CQ){
      var li = CQ.cur, EP = CQ.EP;
      // 2026-11-06 使用者：EPS 上面的「最新一季／近四季 EPS」、「年度 EPS」那排、每張圖上的「每季 EPS（元）」小標都拿掉，只留圖
      var epsQ = epsChart(CQ) || '<div class="pempty">還沒有 EPS 資料。</div>', epsY = CY ? epsChart(CY) : '', epsT = CT ? epsChart(CT) : '';
      var epsSrc = _US ? US_FSRC : '資料來源：公開資訊觀測站 綜合損益表彙總表。';
      finHTML = fnCard('eps', {nav: 'EPS', t: 'EPS 每股盈餘'}, [
        {v: 'y', lab: '年', sub: '', body: epsY && epsY + helpBox(['年度 EPS＝全年累計的基本每股盈餘；今年還沒過完的是前幾季累計。', epsSrc])},
        {v: 'q', lab: '季', sub: '', body: epsQ +
          helpBox(['EPS＝基本每股盈餘，單季＝這一季累計減上一季累計（財報公布的是年初累計）；年度 EPS 是全年累計，當年還沒結束的寫「前 N 季」。', epsSrc])},
        {v: 't', lab: '近四季', sub: '', body: epsT && epsT +
          helpBox(['近四季 EPS＝這一季往回加總四季的 EPS（本季年初累計＋去年全年－去年同期累計），每一季都滾動算一次。', epsSrc])}], 'q',
        esc(li >= 0 ? CQ.lab(li) : CQ.lab(CQ.N - 1)) + (_US ? '　EPS 為稀釋每股盈餘（美元）' : '　財報：Q1 5/15、Q2 8/14、Q3 11/14、Q4 隔年 3/31 前'));
    }

    // ── 資本報酬、現金流量、財務體質的卡片（2026-11-10 使用者）──
    var fsrc = _US ? US_FSRC : '資料來源：公開資訊觀測站 綜合損益表、資產負債表、現金流量表彙總表。';
    var fq2 = function(f){ return CQ ? f(CQ) : ''; }, fy2 = function(f){ return CY ? f(CY) : ''; };
    var roeH = ['ROE（股東權益報酬率）＝歸屬母公司淨利 ÷ 平均歸屬母公司權益；ROA（資產報酬率）＝本期淨利 ÷ 平均總資產。', '都換算成一年：單季 × 4、前 N 季 × 4 ÷ N；平均＝期初、期末兩個餘額的平均。', fsrc];
    var roeHTML = fnCard('roe', {nav: '資本報酬', t: 'ROE／ROA'}, [
      {v: 'y', lab: '年', sub: '全年', body: (function(b){ return b && b + helpBox(roeH); })(fy2(function(C){ return lnChart(C, 'roey', [['ROE', 'ROE', '#c9a048'], ['ROA', 'ROA', '#2563a8']]); }))},
      {v: 'q', lab: '季', sub: '單季年化', body: (function(b){ return b && b + helpBox(roeH); })(fq2(function(C){ return lnChart(C, 'roe', [['ROE', 'ROE', '#c9a048'], ['ROA', 'ROA', '#2563a8']]); }))}], 'q');
    // 2026-11-10 使用者（同事意見＋參考圖）：現金流量表一張圖五條線
    var CFS = [['營業現金流', 'OCF', '#e0b03a'], ['投資現金流', 'ICF', '#3b82c4'], ['融資現金流', 'FNC', '#d9534f'], ['淨現金流', 'NCF', '#a08a3c']];   // 2026-11-10 使用者更正：不要自由現金流
    var ocfH = ['營業、投資、融資現金流＝現金流量表的三大活動（營業活動、投資活動、籌資活動）淨現金流入（流出）；財報公布的是年初累計，單季＝這季累計減上季累計。',
                '淨現金流＝營業＋投資＋融資現金流（不含匯率影響）。點上面的名字可以開關那條線。', fsrc];
    var ocfHTML = fnCard('ocf', {nav: '現金流量表', t: '現金流量表'}, [
      {v: 'y', lab: '年', sub: '全年（' + fnU() + '）', body: (function(b){ return b && b + helpBox(ocfH); })(fy2(function(C){ return lnChart(C, 'cfsy', CFS, '億'); }))},
      {v: 'q', lab: '季', sub: '單季（' + fnU() + '）', body: (function(b){ return b && b + helpBox(ocfH); })(fq2(function(C){ return lnChart(C, 'cfs', CFS, '億'); }))}], 'q');
    var ocnH = ['盈餘品質＝營業現金流 ÷ 本期淨利。長期在 100% 上下代表帳上的獲利有收到現金；明顯偏低要留意應收帳款、存貨。', '淨利是負的那一期不算。單季波動大，看年比較準。', fsrc];
    var ocnHTML = fnCard('ocn', {nav: '盈餘品質', t: '盈餘品質'}, [
      {v: 'y', lab: '年', sub: '全年', body: (function(b){ return b && b + helpBox(ocnH); })(fy2(function(C){ return lnChart(C, 'ocny', [['盈餘品質', 'OCN', '#2a8c6e']]); }))},
      {v: 'q', lab: '季', sub: '單季', body: (function(b){ return b && b + helpBox(ocnH); })(fq2(function(C){ return lnChart(C, 'ocn', [['盈餘品質', 'OCN', '#2a8c6e']]); }))}], 'y');
    var xsrc = _US ? US_FSRC : '資料來源：公開資訊觀測站 財務報告 XBRL（每週更新一次）。';
    // 2026-11-10 使用者：資本支出這段＝營業現金流、資本支出、自由現金流（金額一張圖）＋資本支出%（下面一張圖）
    var CPS = [['營業現金流', 'OCF', '#e0b03a'], ['資本支出', 'CPA', '#7a5cc4'], ['自由現金流', 'FCF', '#3a9a4a']];
    var cpxH = ['資本支出＝取得不動產、廠房及設備（蓋廠、買設備）；自由現金流＝營業現金流 − 資本支出，是本業賺的現金扣掉擴產之後還剩多少。金額看左軸（億）。',
                '資本支出%（虛線，看右軸）＝資本支出 ÷ 營業現金流；超過 100% 表示要靠借錢或現金存量來擴產。營業現金流是負的那一期不算。',
                '財報公布的是年初累計，單季＝這季累計減上季累計。', xsrc];
    var cpx2 = function(C, a){ return lnChart(C, a, CPS.concat([['資本支出%', 'CPX', '#d0679d', 1]]), '億'); };   // 2026-11-10 使用者：兩張圖整合成一張
    var cpxHTML = fnCard('cpx', {nav: '資本支出', t: '資本支出'}, [
      {v: 'y', lab: '年', sub: '全年（' + fnU() + '）', body: (function(b){ return b && b + helpBox(cpxH); })(fy2(function(C){ return cpx2(C, 'cpxy'); }))},
      {v: 'q', lab: '季', sub: '單季（' + fnU() + '）', body: (function(b){ return b && b + helpBox(cpxH); })(fq2(function(C){ return cpx2(C, 'cpx'); }))}], 'q');
    // 2026-11-10 使用者：合約負債＝金額（上圖）＋合約負債佔營收 %（下圖）
    var clbH = ['合約負債＝客戶先付、公司還沒交貨的錢（預收貨款、工程預收款），季底餘額，流動加非流動。增加通常代表訂單變多。',
                '合約負債金額看左軸（億）；合約負債佔營收（虛線，看右軸）＝合約負債 ÷ 營收（季＝單季營收、年＝全年營收，今年還沒過完的是前幾季累計）。比例越高，代表手上已收錢、還沒認列的訂單相對越多。',
                '財報裡沒有單獨列這個科目的公司不畫。', xsrc];
    // 2026-11-10 使用者：合約負債金額（左軸）＋合約負債佔營收 %（右軸，虛線）一張圖一張表，同資本支出
    var clb2 = function(C, a){
      if (!(C.CLB && C.CLB.some(function(v){ return v; }))) return '';
      return lnChart(C, a, [['合約負債', 'CLB', '#c97b2a'], ['佔營收', 'CLR', '#7a5cc4', 1]], '億');
    };
    var clbHTML = fnCard('clb', {nav: '合約負債', t: '合約負債'}, [
      {v: 'y', lab: '年', sub: '年底（' + fnU() + '）', body: (function(b){ return b && b + helpBox(clbH); })(fy2(function(C){ return clb2(C, 'clby'); }))},
      {v: 'q', lab: '季', sub: '季底（' + fnU() + '）', body: (function(b){ return b && b + helpBox(clbH); })(fq2(function(C){ return clb2(C, 'clb'); }))}], 'q');
    var stH = ['左邊的柱子是資產（流動、非流動），右邊是資產的來源（流動負債、非流動負債、權益），兩根一樣高。滑鼠移上去看各項佔總資產幾 %。', '銀行、保險的資產負債表不分流動、非流動，這張圖不畫。', fsrc];
    var stHTML = fnCard('bst', {nav: '資產負債結構', t: '資產負債結構'}, [
      {v: 'y', lab: '年', sub: '年底（' + fnU() + '）', body: (function(b){ return b && b + helpBox(stH); })(fy2(stChart))},
      {v: 'q', lab: '季', sub: '季底（' + fnU() + '）', body: (function(b){ return b && b + helpBox(stH); })(fq2(stChart))}], 'q');
    var drH = ['負債比＝負債總計 ÷ 資產總計（季底餘額）。', '銀行、保險本來就是用負債（存款、保單）在經營，負債比九成以上是常態，不能跟一般公司比。', fsrc];
    var drHTML = fnCard('dr', {nav: '負債比', t: '負債比'}, [
      {v: 'y', lab: '年', sub: '年底', body: (function(b){ return b && b + helpBox(drH); })(fy2(function(C){ return lnChart(C, 'dry', [['負債比', 'DR', '#d9534f']]); }))},
      {v: 'q', lab: '季', sub: '季底', body: (function(b){ return b && b + helpBox(drH); })(fq2(function(C){ return lnChart(C, 'dr', [['負債比', 'DR', '#d9534f']]); }))}], 'q');
    return {revCard: revCard, mgHTML: mgHTML, oxHTML: oxHTML, finHTML: finHTML, roeHTML: roeHTML, ocfHTML: ocfHTML, ocnHTML: ocnHTML, cpxHTML: cpxHTML, clbHTML: clbHTML, stHTML: stHTML, drHTML: drHTML};
  }

  function open(id, jump){
    _US = false;
    if (jump !== false){
      _pvOv = null;
      if (jump === undefined && typeof pJumpDefault === 'function') jump = pJumpDefault();
      if (jump) _pvOv = PSEC_PANE[jump] || (/^(basic|time|val|fund)$/.test(jump) ? jump : null);
    }
    _pw = plotW();
    _tz = null; _td = null;   // 集保走勢範圍：每次開面板回到預設（近 2 個月）
    _fz = null; _fzF = null;  // 每日資金縮放範圍：每次開面板回到預設（近 2 個月）
    _mgR = 0;                 // 融資餘額走勢：每次開面板回到「全部」
    _hc = [];                 // 每次開面板重新編號（每日資金、集保、月營收的圖都登記在這裡）
    var x = byId[id];
    if (!x) return;
    var t = (ctx.tdcc || {})[id];
    var a = (x.n5 == null || x.n20 == null) ? null : (x.n5/5 - x.n20/20);
    var cat = a == null ? null : ctx.catOf(x.n5, a);

    // 產業位置（2026-10-27 使用者）：每個產業別前面加大類「⑬ 傳統化工與消費 › 工具機整機」，點了跳到產業輪動看那一組；
    // 沒有歸在任何細產業的，直接寫出來（細產業那一區只有 MoneyDJ 細產業成員才有，不寫會以為不見了）
    var chH = ctx.chainHTML ? ctx.chainHTML(id) : '';
    // 2026-11-05 使用者設計稿：「產業類別」後面 大產業、子產業各一顆膠囊（前面小圖示），點了一樣跳到產業輪動那一組
    var IC_SUP = '<svg viewBox="0 0 16 16" class="pico"><path d="M8 2 14 5 8 8 2 5Z M2 8 8 11 14 8 M2 11 8 14 14 11"/></svg>';
    var IC_SUB = '<svg viewBox="0 0 16 16" class="pico"><rect x="2" y="3" width="12" height="8" rx="1.2"/><path d="M6 14h4M8 11v3"/></svg>';
    var chips = (x.sectors || []).map(function(s){
      var sup = (typeof supOf === 'function' ? supOf(s) : '').replace(/^[\u2460-\u2473]\s*/, '');
      return (sup && sup !== '其他' ? '<button class="pchip psecx" data-secjump="'+esc(s)+'" title="到產業觀測看這一組">'+IC_SUP+esc(sup)+'</button>' : '')+
             '<button class="pchip psecx" data-secjump="'+esc(s)+'" title="到產業觀測看這一組">'+IC_SUB+esc(s)+'</button>'; }).join('') +
      ((x.sectors || []).length && ctx.chainHTML && !chH ? '<span class="pnochain">沒有歸在任何細產業</span>' : '') +
      (typeof alsoGroupsHTML === 'function' ? alsoGroupsHTML(id, x.sectors || []) : '');   // 也屬於（2026-10-28）
    var tags = ctx.tagsOf ? ctx.tagsOf(x) : '';

    // 收盤價、今日漲跌（2026-11-02 使用者：不要放在法人那區，移到股名後面）。順序照 2026-10-14：先價位、再漲跌
    // 2026-11-02 晚使用者：前面寫「收盤價」「今日漲跌」，彼此再留多一點空白
    // 盤中（今天收盤資料還沒進來）：換成即時報價（2026-11-04 使用者：盤中觀測點訊號進來，上面要是現在的漲跌），每 5 秒更新（phLiveTick）
    var lq = phLiveQ(id);
    window._phId = id;
    var headPx = lq
      ? '<span class="phpx"><i>' + (rtMarket() ? '即時' : '收盤價') + '</i><b id="phpxv">' + lq.p + '</b></span><span class="phchg ' + sgn(lq.chg) + '" id="phchg"><i>' + (rtMarket() ? '盤中漲跌' : '今日漲跌') + '</i><b id="phchgv">' + n(lq.chg, 2) + '%</b></span>'
      : (x.price == null ? '' : '<span class="phpx"><i>收盤價</i>'+x.price+'</span>') +
        (x.chg == null ? '' : '<span class="phchg '+sgn(x.chg)+'"><i>今日漲跌</i>'+n(x.chg,2)+'%</span>');
    var short =
      row('法人當日買賣超', '<b class="'+sgn(x.n1)+'">'+amtN(x.n1)+'</b>',
          x.fpct==null ? '' : '佔成交金額 '+n(x.fpct,1)+'%') +
      // 成交金額是所有買賣超數字的分母。沒有它，10 億買超在台積電和在中小型股
      // 看起來一模一樣，但意義天差地遠——這欄是為了讓上面那行讀得出輕重。
      // 2026-11-02 使用者：只顯示金額，不要「法人主導／明顯參與／影響有限」這種判斷
      (x.amt==null ? '' : row('成交金額', '<b>'+amtP(x.amt)+'</b>')) +
      row('近 5 日買賣超', '<b class="'+sgn(x.n5)+'">'+amtN(x.n5)+'</b>') +
      row('近 20 日累計', '<b class="'+sgn(x.n20)+'">'+amtN(x.n20)+'</b>') +
      // 「買盤加速」2026-11-02 晚使用者要求刪除；2026-11-03 改名「力道變化」加回來，一定附結論（賣壓減輕／買得更多…），
      // 不再只寫一個正數讓人以為在買。定義放在滑鼠提示（2026-11-02 使用者：定義寫在說明、滑鼠停留顯示）
      (a == null || typeof CHART === 'undefined' ? '' :
        row('<span class="ptip" title="近 5 日每天平均 − 近 20 日每天平均。往上＝轉強（買得更多，或賣得變少），不代表法人在買">力道變化</span>',
            '<b class="'+sgn(a)+'">'+CHART.flowWord(x.n5, x.n20)+'</b>', CHART.flowAvg(x.n5, x.n20))) +
      row('連續買賣', x.streak==null ? DASH :
          '<b class="'+sgn(x.streak)+'">'+(x.streak>0?'連買 ':'連賣 ')+Math.abs(x.streak)+' 天</b>');
      // 「外資持股比率」「潮汐象限」2026-10-14 拿掉：前者自建版沒有資料來源、永遠是「—」；
      // 後者跟上面「買盤加速」是同一組數字換個說法，泡泡圖上也看得到。


    // 每日法人買賣超與累計淨額。資料來自 ctx.dayStock(日期, 股號)，
    // 也就是入選紀錄表用的同一份，不另外取數，避免兩處數字對不起來。
    var flowBox = '';
    _flow = null;
    if (ctx.dayStock && ctx.dates && ctx.dates.length >= 2){
      var fd = ctx.dates.slice().sort(), fv = [], ff = [], ft = [], fvZ = [], ffZ = [], ftZ = [], anyF = false;
      fd.forEach(function(dt){
        var y = ctx.dayStock(dt, id);
        if (y && y.n1 != null){ fv.push(y.n1); anyF = true; }
        else fv.push(null);
        // f1／t1 是張；×當天收盤價換成億（1 張＝1000 股，÷1e8 → 張×價÷1e5），跟 selfbuilt.flow() 的算法一樣
        ff.push(y && y.f1 != null && y.price ? y.f1 * y.price / 1e5 : null);
        ft.push(y && y.t1 != null && y.price ? y.t1 * y.price / 1e5 : null);
        fvZ.push(y && y.v1 != null ? y.v1 : null); ffZ.push(y && y.f1 != null ? y.f1 : null); ftZ.push(y && y.t1 != null ? y.t1 : null);   // 張
      });
      if (anyF){
        _flow = { dates: fd, vals: fv, fg: ff, it: ft, valsZ: fvZ, fgZ: ffZ, itZ: ftZ };
        // 整塊包在 #flowwrap 裡，切換範圍時直接換 innerHTML，
        // 不用靠子節點索引去拼接 DOM——那種寫法一改版面就壞。
        flowBox = '<div id="flowwrap">' + flowBoxHTML() + '</div>';
      }
    }

    // 自建版獨有：法人分項。Tide 公開資料只有三大法人合計，拆不開。
    //
    // **自營商拿掉了**（2026-10-12）。它的買賣超大半是權證與可轉債的避險部位，
    // 跟著發行量走、不是看多看空，跟外資投信不是同一種訊號。
    // 代價：外資＋投信 不等於「近 5 日買賣超」，差額就是自營——
    // 所以那一行要標出來，不然看到數字兜不攏會以為算錯。
    if (x.fg5 != null){
      var gap = (x.n5 == null || x.it5 == null) ? null : x.n5 - x.fg5 - x.it5;
      short +=
        '<div class="psub">近 5 日拆解</div>' +
        row('　外資', '<b class="'+sgn(x.fg5)+'">'+amtN(x.fg5)+'</b>') +
        row('　投信', '<b class="'+sgn(x.it5)+'">'+amtN(x.it5)+'</b>',
            gap == null ? '' : '另有自營商 '+amtN(gap)+'，未列');
    }

    // 法人買賣四格摘要（2026-11-05 使用者：照選股條件歷史那張白卡，細線分隔）＋法人動向與結構（力道變化、連續買賣、近 5 日拆解）
    var sc = function(lab, val, cls, sub, own){ return '<div><span>' + lab + '</span><b class="' + (cls || '') + '">' + val + '</b>' + (sub ? '<em' + (own ? ' class="ownoff"' : '') + '>' + sub + '</em>' : '') + (own || '') + '</div>'; };
    // 外資、投信拆分（2026-12-04 使用者：對內、對外都開放，從對內版搬來）：每格大數字下面加兩行，單位同樣是億。
    // 數字跟著所看日期：當日／近 5／近 20 個交易日（半天份沒資料的那天跳過不算 0）。有這兩行時，原本的小字藏起來（CSS .ownoff）。
    var fiw = function(arr, nd){
      var di = _flow ? _flow.dates.indexOf(ctx.date) : -1;
      if (di < 0 || !arr) return null;
      var s = 0, got = 0;
      for (var k = Math.max(0, di - nd + 1); k <= di; k++) if (arr[k] != null){ s += arr[k]; got++; }
      return got ? s : null;
    };
    var IZ = instU() === 'z', uN = IZ ? lotsN : amtN;
    var fiLine = function(nd){
      if (!_flow || !_flow.fg) return '';
      var FG = IZ ? _flow.fgZ : _flow.fg, IT = IZ ? _flow.itZ : _flow.it;
      var f = fiw(FG, nd), t = fiw(IT, nd);
      if (f == null && t == null) return '';
      var one = function(lab, v, all){ return anyNZ(all) ? '<em class="fisplit">' + lab + ' <i class="' + sgn(v) + '">' + (v == null ? '—' : uN(v)) + '</i></em>' : ''; };
      return one('外資', f, FG) + one('投信', t, IT);
    };
    // 張模式：三大法人當日＝v1（張）、近 5／20 日＝每日張數加總（同一個窗）；第四格換成交量（張）
    var s1 = IZ ? x.v1 : x.n1, s5 = IZ ? (_flow ? fiw(_flow.valsZ, 5) : null) : x.n5, s20 = IZ ? (_flow ? fiw(_flow.valsZ, 20) : null) : x.n20;
    var instSum = '<div class="sumcard">' +
      sc('法人當日買賣超', uN(s1), sgn(s1), IZ ? (x.v1 == null || !x.vol ? '' : '佔成交量 ' + n(Math.abs(x.v1) / x.vol * 100, 1) + '%') : (x.fpct == null ? '' : '佔成交金額 ' + n(x.fpct, 1) + '%'), fiLine(1)) +
      sc('近 5 日買賣超', uN(s5), sgn(s5), '近 5 個交易日', fiLine(5)) +
      sc('近 20 日累計', uN(s20), sgn(s20), '近 20 個交易日', fiLine(20)) +
      (IZ ? (x.vol == null ? '' : sc('成交量', Math.round(x.vol).toLocaleString('en-US') + ' 張', '', '')) : (x.amt == null ? '' : sc('成交金額', amtP(x.amt), '', ''))) + '</div>';
    var fw = (a == null || typeof CHART === 'undefined') ? null : CHART.flowWord(x.n5, x.n20);
    var pill = function(txt, s){ return '<b class="pipill ' + (s || '') + '">' + txt + '</b>'; };
    // 近 5 日拆解：億＝selfbuilt 的 fg5／it5；張＝每日張數加總（同一個窗）
    var f5u = IZ ? (_flow ? fiw(_flow.fgZ, 5) : null) : x.fg5, t5u = IZ ? (_flow ? fiw(_flow.itZ, 5) : null) : x.it5, n5u = IZ ? s5 : x.n5;
    var gap2 = (f5u == null || n5u == null || t5u == null) ? null : n5u - f5u - t5u;
    var avgTxt = function(){
      if (!IZ) return CHART.flowAvg(x.n5, x.n20);
      var w = function(v){ return (v >= 0 ? '買 ' : '賣 ') + Math.round(Math.abs(v)).toLocaleString('en-US') + ' 張'; };
      return s5 == null || s20 == null ? '' : '每天平均：近 5 日' + w(s5 / 5) + '，近 20 日' + w(s20 / 20);
    };
    var instStruct = '<div class="pisub"><div class="pisubh"><i class="pisico"></i>法人動向與結構</div><div class="pistr">' +
      '<div class="pistc"><span class="ptip" title="近 5 日每天平均 − 近 20 日每天平均。往上＝轉強（買得更多，或賣得變少），不代表法人在買">力道變化 ⓘ</span>' + (fw ? pill(fw, sgn(a)) : '<b class="pipill">—</b>') +
        (fw ? '<em>' + avgTxt() + '</em>' : '') + '</div>' +
      '<div class="pistc"><span>連續買賣</span>' + (x.streak == null ? '<b class="pipill">—</b>' : pill((x.streak > 0 ? '連買 ' : '連賣 ') + Math.abs(x.streak) + ' 天', sgn(x.streak))) + '</div>' +
      (x.fg5 == null ? '' : '<div class="pistx"><div class="pistxh">近 5 日買賣超拆解</div>' +
        '<div class="pistxr"><span>外資</span><b class="' + sgn(f5u) + '">' + uN(f5u) + '</b></div>' +
        '<div class="pistxr"><span>投信</span><b class="' + sgn(t5u) + '">' + uN(t5u) + '</b></div>' +
        // 自營商 2026-11-05 使用者要加回來（＝近 5 日合計 − 外資 − 投信；多半是權證、可轉債避險，不是看多看空）
        (gap2 == null ? '' : '<div class="pistxr" title="近 5 日合計扣掉外資、投信；自營商多半是權證、可轉債的避險部位"><span>自營商</span><b class="' + sgn(gap2) + '">' + uN(gap2) + '</b></div>') + '</div>') +
      '</div></div>';

    // 自建版獨有：融資融券（散戶籌碼）
    var marg = '';
    // 2026-11-02 使用者：「個股的融資餘額不見了」——當天融資約 21:00 才公布，之前 x.mg 是空的、整段被藏起來。
    // 改成往前找最近一天有融資的資料，標題日期寫那一天
    var mgX = x, mgD = ctx.date;
    if (x.mg == null && ctx.dates && ctx.dayStock){
      var dsm = ctx.dates.slice().sort();
      for (var mi = dsm.indexOf(ctx.date) - 1; mi >= 0 && mi >= dsm.indexOf(ctx.date) - 5; mi--){
        var ym = ctx.dayStock(dsm[mi], id);
        if (ym && ym.mg != null){ mgX = ym; mgD = dsm[mi]; break; }
      }
    }
    if (mgX.mg != null){
      // 2026-10-16 使用者：融資改看「每日」變化（原本是近 5 日）；
      // 融券餘額、券資比拿掉——自己不會看，留著只是多讀兩行。
      var d1 = null;
      if (ctx.dates && ctx.dayStock){
        var dsorted = ctx.dates.slice().sort(), di = dsorted.indexOf(mgD);
        var yp = di > 0 ? ctx.dayStock(dsorted[di - 1], id) : null;
        if (yp && yp.mg != null) d1 = mgX.mg - yp.mg;
      }
      marg =
        '<div class="psec fnsec" data-fk="marg">'+
          '<div class="psech" data-nav="融資融券"><b class="fnt"><i class="fnico"></i>融資融券</b><span>'+esc(mgD)+'　日更</span></div>'+
          // 2026-11-05 使用者設計稿：三張卡（融資餘額、維持率、追繳線狀態）＋下面一張融資餘額走勢
          (function(){
            // 推估維持率（2026-10-31 同事同事）：見 margin_cost.py；官方沒有個股融資成本，全部是推估
            // 2026-11-04 使用者：「推估維持率」改叫「維持率」；融資戶損益不顯示
            var M = typeof mgAt === 'function' ? mgAt(ctx.date) : ((typeof BUNDLE !== 'undefined' && BUNDLE.fin) || {}).mgc, r = M && M.s && M.s[id];   // 跟著所看日期（2026-11-07）
            var card = function(cls, ico, lab, val, side){ return '<div class="mgcard ' + cls + '"><div class="mgch"><i class="mgci ' + ico + '"></i>' + lab + '</div><div class="mgcv">' + val + (side ? '<span class="mgcs">' + side + '</span>' : '') + '</div></div>'; };
            return '<div class="mgcards">' +
              card('', 'stack', '融資餘額', '<b>' + cm(mgX.mg) + '</b><small>張</small>', d1 == null ? '' : '<em class="mgpill ' + sgn(-d1) + '">較前一日 ' + n(d1, 0) + '</em>') +
              (r ? card('', 'bar', '維持率', '<b>' + r[1].toFixed(0) + '%</b>', esc(M.d) + ' 收盤') +
                   card('gold', 'mgwarn', '追繳線狀態', r[2] > 0 ? '<b class="mgsafe">再跌 ' + r[2].toFixed(0) + '%</b>' : '<b class="down">已低於 130%</b>', '追繳線 130%') : '') +
              '</div>';
          })() +
          '<div id="mgwrap">' + mgTrendHTML(id) + '</div>' +
          helpBox(['融資是散戶槓桿：<b>融資增加＝散戶追多</b>。', '實務上融資暴增常伴隨一波急殺。', '下方走勢圖看的是這段期間的變化。',
            '維持率、距追繳：官方沒有公布每檔的融資成本，這裡逐日重播融資買進與賣出算平均成本，再校正到加總等於官方融資金額；融資成數 60%、追繳線 130%。實際追繳看每個人買進的價位。'])+
        '</div>';
    }

    // 集保要挑「不晚於所看日期」的那一週，否則翻歷史日期會看到未來的籌碼
    var d0 = -1;
    if (t && t.dates){
      for (var q = 0; q < t.dates.length; q++){
        if (t.dates[q] <= ctx.date){ d0 = q; break; }
      }
    }

    var mid;
    if (t && t.dates && t.dates.length && d0 >= 0){
      // 2026-10-26 使用者：視覺改成像參考截圖——上面大數字（本週比例、週變動、資料日期），下面一張平滑走勢、滑上去看每週數字
      // 走勢圖（含區間切換、縮放）在 tdZoomHTML()
      var kpi = function(lab, val, chg, cls){
        return '<div><span>' + lab + '</span><b>' + val + '</b>' +
               (chg == null ? '<em class="zero">較上週 —</em>' : '<em class="' + cls + '">較上週 ' + chg + '</em>') + '</div>';
      };
      _td = {t: t, d0: d0};
      mid =
        // 2026-11-05 使用者：四格摘要照選股條件歷史那種（一張白卡、細線分隔）；11-06 最左邊加集保總張數（五格）；同日使用者：五格摘要拿掉（先藏起來，下面圖表和表格就有這些數字）
        '<div class="tdkpi sumcard" style="display:none">' +
          kpi('集保總張數', cm(t.lots[d0]), t.lots[d0] == null || t.lots[d0 + 1] == null ? null : (t.lots[d0] - t.lots[d0 + 1] > 0 ? '+' : '') + cm(t.lots[d0] - t.lots[d0 + 1]) + ' 張', 'zero') +
          kpi('&gt;1000 張持有比例', plain(t.p1000[d0], 2) + '%', t.p1000_chg[d0] == null ? null : n(t.p1000_chg[d0], 2), sgn(t.p1000_chg[d0])) +
          kpi('&gt;400 張持有比例', plain(t.p400[d0], 2) + '%', t.p400_chg[d0] == null ? null : n(t.p400_chg[d0], 2), sgn(t.p400_chg[d0])) +
          kpi('總股東人數', cm(t.holders[d0]), t.hchg[d0] == null ? null : (t.hchg[d0] > 0 ? '+' : '') + cm(t.hchg[d0]) + ' 人', sgn(-t.hchg[d0])) +
          '<div><span>資料日期</span><b class="sm">' + esc(t.dates[d0]) + '</b><em class="zero">&nbsp;</em></div>' +
        '</div>' +
        '<div id="tdwrap">' + tdZoomHTML() + '</div>' +
        helpBox(['大戶比例<b>往上</b>＝大戶在加碼；股東人數<b>往下</b>＝籌碼往少數人集中。',
          '「較上週」的比例變化是兩個比例相減：例如 40.00% → 42.00% 是 +2.00。',
          '大戶與 400 張以上同步加碼、股東人數下降，是最乾淨的集中訊號。',
          '<b>&gt;400 張漲、&gt;1000 張不動</b>＝進場的是 400～1000 張的中實戶，真正的大戶沒跟，這種抬轎通常比大戶進場弱。']);
    } else if (t && t.dates && t.dates.length && d0 < 0){
      mid = '<div class="pempty">這檔最早的集保資料是 '+esc(t.dates[t.dates.length-1])+
            '，晚於所看日期 '+esc(ctx.date)+'。<br>不顯示，以免用到當時還不存在的資訊。</div>';
    } else {
      // **這句以前是錯的。** 原文寫「只匯入了『神秘金字塔』Sheet 的 N 檔」，
      // 把全部 N 檔都算成 Sheet 來的；實際上 2026-10-12 的 1,565 檔裡
      // 只有 132 檔來自那份 Sheet，其餘 1,433 檔是 tdcc_fetch.py 從
      // twsthr 網站抓的。使用者看到那句話會以為沒抓到是 Sheet 沒收錄。
      //
      // 真正的原因是抓取範圍：targets() 只抓**藏鋒選股聯集**
      // （曾經被選股站選到過的股票），不是全台股。排行榜開放全市場之後，
      // 畫面上看得到 1,826 檔，但其中 351 檔從沒進過選股站，所以沒有集保。
      mid = '<div class="pempty">這檔還沒有集保資料。<br>'+
            '集保只對<b>曾經被藏鋒選股選到過的股票</b>抓取（目前 '+
            Object.keys(ctx.tdcc||{}).length+' 檔），這檔還沒進過榜。<br>'+
            '不是資料缺漏，是抓取範圍的設計。</div>';
    }

    // 入選紀錄：以「選股站完整歷史」為主，有 Tide 快照的日子才補上資金數字。
    // 這兩份資料的涵蓋範圍不同，不能混為一談，所以沒有資金的日子明確顯示 —。
    var hist = '';
    var H = ctx.hist;
    if (H && H.picks){
      var mine = H.picks[id] || [];
      // 新進／回鍋／消失只看強勢、新高、三線開花（2026-11-02 深夜使用者：量大強漲不算進入系統）；表格照樣列全部入選日
      var core = mine.filter(function(pr){ return !pr[1] || (pr[1] & 7); });
      var pickDates = mine.map(function(pr){ return H.dates[pr[0]]; });
      var maskOf = {};
      mine.forEach(function(pr){ maskOf[H.dates[pr[0]]] = pr[1]; });

      // 入選日 ∪ 有 Tide 快照的日子
      var all = pickDates.slice();
      (ctx.dates || []).forEach(function(dt){ if (all.indexOf(dt) < 0) all.push(dt); });
      all.sort();
      all.reverse();

      var first = pickDates.length ? pickDates[0] : null;
      var last  = pickDates.length ? pickDates[pickDates.length - 1] : null;

      // 新進、回鍋、消失（定義同 template.html pickState：強勢／新高／三線開花三擇一才算進入系統，量大強漲不算（2026-11-02 深夜使用者），
      // 回看 20 個交易日；資料開頭 20 天回看不足不標）。回鍋 N 天＝中間消失了 N 天又回來；消失 N 天＝最後一次入選後已經 N 天沒進來（20 天內才標）
      var evOf = {}, evK = {}, lastFresh = null, lastBack = null, prevI = null, pickI = [];
      core.forEach(function(pr){
        var gap = prevI == null ? null : pr[0] - prevI - 1, dt = H.dates[pr[0]];
        if (gap == null ? pr[0] >= 20 : gap >= 20){ evOf[dt] = '<span class="ptag t-new">新進</span>'; evK[dt] = ' fresh'; lastFresh = dt; }
        else if (gap >= 1){ evOf[dt] = '<span class="ptag t-back">回鍋 ' + gap + ' 天</span>'; evK[dt] = ' back'; lastBack = dt; }
        prevI = pr[0]; pickI.push(pr[0]);
      });
      var goneOf = function(dt){
        var di = H.dates.indexOf(dt), p = -1;
        if (di < 0) return '';
        for (var k = 0; k < pickI.length && pickI[k] < di; k++) p = pickI[k];
        var g = p < 0 ? 0 : di - p;
        return g >= 1 && g <= 20 ? '<span class="ptag t-gone">消失 ' + g + ' 天</span>' : '';
      };

      // 2026-11-06 使用者：表格裡的選股條件用兩個字的簡稱（三花、量漲），滑鼠停著看全文
      var BITS = [[1,'強勢','t-strong','強勢'],[2,'新高','t-newhigh','新高'],
                  [4,'三花','t-sx','三線開花'],[8,'量漲','t-vol','量大強漲']];
      var body = all.map(function(dt){
        var m = maskOf[dt] || 0;
        var y = ctx.dayStock ? ctx.dayStock(dt, id) : null;
        var tg = BITS.filter(function(b){ return m & b[0]; })
                     .map(function(b){ return '<span class="ptag '+b[2]+'" title="'+b[3]+'">'+b[1]+'</span>'; }).join('');
        var flow = y
          ? '<td>'+(y.price==null?DASH:y.price)+'</td>'+
            '<td class="'+sgn(y.chg)+'">'+n(y.chg,2)+'%</td>'+
            '<td class="'+sgn(y.n1)+'">'+n(y.n1,2)+'</td>'+
            '<td class="'+sgn(y.n5)+'">'+n(y.n5,2)+'</td>'+
            '<td class="'+sgn(y.n20)+'">'+n(y.n20,2)+'</td>'
          : '<td colspan="5" class="zero nof">無資金資料</td>';
        return '<tr class="'+(m?'picked':'')+(evK[dt]||'')+(dt===ctx.date?' cur':'')+'"'+
               (y ? ' data-d="'+dt+'"' : '')+'>'+
          '<td>'+esc(dt)+'</td>'+ flow +
          '<td style="text-align:left">'+(evOf[dt] || '')+(tg || goneOf(dt) || '<span class="zero">'+DASH+'</span>')+'</td></tr>';
      }).join('');

      // 2026-11-06 使用者：摘要只留三格——最近新進（左）、最後入選（中）、目前入選狀態（右：新進／回鍋／舊榜／消失＋今天命中的條件）
      var PSn = typeof pickState === 'function' ? pickState(ctx.date) : null, stNow = '';
      if (PSn){
        stNow = PSn.fresh[id] ? '<span class="ptag t-new">新進</span>'
              : PSn.back[id] != null ? '<span class="ptag t-back">回鍋 ' + PSn.back[id] + ' 天</span>'
              : PSn.old && PSn.old[id] != null ? '<span class="ptag t-old">舊榜</span>'
              : PSn.miss && PSn.miss[id] ? '<span class="ptag t-gone">消失 ' + PSn.miss[id][0] + ' 天</span>' : '';
      }
      var mNow = maskOf[ctx.date] || 0, tgNow = BITS.filter(function(b){ return mNow & b[0]; }).map(function(b){ return '<span class="ptag '+b[2]+'" title="'+b[3]+'">'+b[1]+'</span>'; }).join('');
      var summary = pickDates.length
        ? '<div class="phsum ph3">'+
            '<div><span>最近新進</span><b>'+esc(lastFresh || DASH)+'</b></div>'+
            '<div><span>最後入選</span><b>'+esc(last)+'</b></div>'+
            '<div><span>目前入選狀態</span><b class="phst">'+((stNow + tgNow) || '<span class="zero">未入選</span>')+'</b></div>'+
          '</div>'
        : '<div class="pempty">在收錄範圍內，這檔從未被選股系統選到。</div>';

      hist =
        // 2026-11-05 使用者設計稿：淡米色底的一張卡、標題前金色直條，上面五格摘要（首次入選…最近回鍋）細線分隔
        '<div class="psec fnsec phsec" data-fk="hist">'+
          '<div class="psech" data-nav="選股條件歷史"><b class="fnt"><i class="fnico"></i>選股條件歷史</b><span>選股站 '+esc(H.months[0])+'～'+esc(H.months[H.months.length-1])+'</span></div>'+
          summary +
          (pickDates.length || (ctx.dates||[]).length ?
          '<div class="phwrap"><table class="phist"><thead><tr><th>日期</th><th>收盤</th><th>漲跌</th>'+
          '<th>法人 1 日</th><th>法人 5 日</th><th>法人 20 日</th>'+
          '<th style="text-align:left">藏鋒</th></tr></thead><tbody>'+body+'</tbody></table></div>' : '')+
          helpBox(['金色底＝那天新進、藍色底＝那天回鍋，日期加粗＝那天有入選；金框＝目前所看日期。',
            '強勢、新高、三線開花、量大強漲符合任一個就算進入系統。新進＝前 20 個交易日都沒進入過；回鍋 N 天＝中間消失 N 天又回來；消失 N 天＝最後一次進入後已經 N 天沒進來。',
            '<b>入選紀錄來自選股站的完整歷史</b>，但資金數字只有本工具存過資料的日子才有。',
            '其餘顯示「無資金資料」：那是我們沒存，不是當天沒有資金流動。',
            '有資金數字的列可點擊切換日期。'])+
        '</div>';
    }

    // 條件符合紀錄（2026-12-05 使用者）：照選股條件歷史那張卡的樣子，條件換成使用者自己在指標篩選存的組合（template zpStockHist）
    var zph = '';
    var ZH = null;   // 2026-12-23 Eddie（4507abac）：移除「條件符合紀錄」功能（個股頁不再顯示這一段和分頁）
    if (ZH){
      var zHelp = helpBox(['用你在「指標篩選」存成「我的條件」的每一組，逐日重算這一檔；條件只存在這台電腦的瀏覽器。',
        '技術面用最近 300 個交易日的股價計算；籌碼面用本站每天存下的資料。',
        '基本面條件沒有過去每一天的財報，不列入計算；欄名旁的 ⓘ 會寫略過幾項。',
        '上面的組名可以點選要顯示哪幾組（預設前 3 組），摘要和表格只看顯示中的組；選擇記在這台電腦的瀏覽器。', '金框＝目前所看日期，日期加粗＝那天至少有一組符合；點任一列可以切換日期。']);
      var zHead = '<div class="psech" data-nav="條件符合紀錄"><b class="fnt"><i class="fnico"></i>條件符合紀錄</b><span>我的條件</span></div>';
      if (!ZH.lists.length){
        zph = '<div class="psec fnsec phsec" data-fk="zph">' + zHead + '<div class="pempty">還沒有存任何「我的條件」。</div>' + zHelp + '</div>';
      } else if (ZH.wait){
        zph = '<div class="psec fnsec phsec zphwait" data-fk="zph">' + zHead + '<div class="pempty">技術面資料載入中…</div></div>';
      } else {
        // 2026-12-05 使用者：組數多時加勾選，只顯示勾的那幾組（預設前 3 組；記組名在這台瀏覽器 glacier_zph_sel）
        var zSel = null;
        try { zSel = JSON.parse(localStorage.getItem('glacier_zph_sel') || 'null'); } catch (e) {}
        var zNames = ZH.lists.map(function(L){ return L.n; });
        var zOn = ZH.lists.map(function(L, k){ return zSel ? zSel.indexOf(L.n) >= 0 : k < 3; });
        var zShow = ZH.lists.map(function(L, k){ return k; }).filter(function(k){ return zOn[k]; });
        var zPick = ZH.lists.length > 1 ? '<div class="zphsel">' + ZH.lists.map(function(L, k){
            return '<button class="' + (zOn[k] ? 'on' : '') + '" data-zphs="' + k + '" title="' + (zOn[k] ? '點一下隱藏這組' : '點一下顯示這組') + '">' + esc(L.n) + '</button>';
          }).join('') + '</div>' : '';
        window._zphNames = zNames; window._zphOn = zOn;
        var zds = (ctx.dates || []).slice().sort().reverse(), anyOf = function(dt){ var o = ZH.ok[dt] || []; return zShow.some(function(k){ return o[k] === true; }); };
        var zLast = null, zStart = null;
        for (var zi = 0; zi < zds.length; zi++) if (anyOf(zds[zi])){ zLast = zds[zi]; break; }
        if (zLast){ zStart = zLast; for (var zj = zds.indexOf(zLast) + 1; zj < zds.length && anyOf(zds[zj]); zj++) zStart = zds[zj]; }
        var zNow = zShow.filter(function(k){ return (ZH.ok[ctx.date] || [])[k] === true; }).map(function(k){ return ZH.lists[k].n; });
        var zth = zShow.map(function(k){ var L = ZH.lists[k];
          var tip = !L.c.length ? '這組只有基本面條件，無法逐日回看' : L.skip ? '略過 ' + L.skip + ' 項基本面條件' : '';
          return '<th style="text-align:center"' + (tip ? ' title="' + esc(tip) + '"' : '') + '>' + esc(L.n) + (tip ? ' ⓘ' : '') + '</th>';
        }).join('');
        var zbody = zds.map(function(dt){
          var y = ctx.dayStock ? ctx.dayStock(dt, id) : null, o = ZH.ok[dt] || [];
          var flow = y
            ? '<td>' + (y.price == null ? DASH : y.price) + '</td><td class="' + sgn(y.chg) + '">' + n(y.chg, 2) + '%</td>' +
              '<td class="' + sgn(y.n1) + '">' + n(y.n1, 2) + '</td><td class="' + sgn(y.n5) + '">' + n(y.n5, 2) + '</td><td class="' + sgn(y.n20) + '">' + n(y.n20, 2) + '</td>'
            : '<td colspan="5" class="zero nof">無資料</td>';
          return '<tr class="' + (anyOf(dt) ? 'picked' : '') + (dt === ctx.date ? ' cur' : '') + '"' + (y ? ' data-d="' + dt + '"' : '') + '>' +
            '<td>' + esc(dt) + '</td>' + flow +
            zShow.map(function(k){ return '<td style="text-align:center">' + (o[k] === true ? '<span class="zpok">符合</span>' : '<span class="zero">' + DASH + '</span>') + '</td>'; }).join('') + '</tr>';
        }).join('');
        zph = '<div class="psec fnsec phsec" data-fk="zph">' + zHead + zPick +
          '<div class="phsum ph3">' +
            '<div><span>最近開始符合</span><b>' + esc(zStart || DASH) + '</b></div>' +
            '<div><span>最後符合</span><b>' + esc(zLast || DASH) + '</b></div>' +
            '<div><span>所看日期</span><b class="phst">' + (zNow.length ? zNow.map(function(s){ return '<span class="zpok">' + esc(s) + '</span>'; }).join(' ') : '<span class="zero">不符合</span>') + '</b></div>' +
          '</div>' +
          '<div class="phwrap"><table class="phist"><thead><tr><th>日期</th><th>收盤</th><th>漲跌</th><th>法人 1 日</th><th>法人 5 日</th><th>法人 20 日</th>' + zth + '</tr></thead><tbody>' + zbody + '</tbody></table></div>' +
          zHelp + '</div>';
      }
    }

    var tdate = (t && t.dates && d0 >= 0) ? t.dates[d0] : null;

    // 月營收（接到單）：近 13 個月營收柱狀＋每月年增。2026-10-17 本機試做。
    // 柱子高度＝營收（億），柱子下面是年增率，紅＝成長、綠＝衰退（台股慣例）。
    var RV = (typeof BUNDLE !== 'undefined' && BUNDLE.rev) || {};
    var rv = RV.s && RV.s[id];
    // 主力分點（2026-10-20 本機試做）：富邦主力進出前 15 名＋我們自己算的短沖分點。
    // 指標算法對齊「籌碼K線」App（使用者截圖驗證過）：
    //   籌碼集中＝買方前 15 名買超合計 − 賣方前 15 名賣超合計；集中度＝籌碼集中 ÷ 成交量
    //   短沖主力買超佔比＝被標「短沖」的分點買超合計 ÷ 成交量
    // 「短沖」＝大買 ≥ 8 次、5 天內賣掉一半以上的比率 ≥ 70%（branch_flip.py）。門檻暫定。
    var BRB = (typeof BUNDLE !== 'undefined' && BUNDLE.branch) || {};
    // 跟著面板的日期：顯示那天（沒有就往前找最近一天）的分點
    var brr = (typeof branchLatest === 'function') ? branchLatest(id, ctx.date) : null, brHTML = '';
    if (brr){
      var bd = brr[0], bb = brr[1] || [], bs = brr[2] || [], FL = BRB.f || {};
      // 兩級（2026-10-20 回補 60 天後訂）：短沖率 ≥70%＝短沖；60～70%＝偏短沖（凱基-台北、凱基-站前在這級）。
      // 全體分點平均短沖率約 39%（樣本是大漲股，本來就偏高），所以 60% 已經明顯高於一般。
      var lvl = function(nm){ var f = FL[nm]; if (!f || f[2] < 8 || f[1] == null) return 0; return f[1] >= 0.7 ? 2 : f[1] >= 0.6 ? 1 : 0; };
      var isShort = function(nm){ return lvl(nm) > 0; };
      var tip = function(nm){ var f = FL[nm]; return f ? '大買 ' + f[2] + ' 次｜隔日沖率 ' + Math.round(f[0] * 100) + '%｜5 天內短沖率 ' + (f[1] == null ? '—' : Math.round(f[1] * 100) + '%') : '樣本不足'; };
      // 那一天的成交量（張）：日檔緊湊陣列第 23 欄（template 的 expand 也是 vol:a[23]）
      var dayArr = ((BUNDLE.days || {})[bd] || {}).stocks;
      var vol = (dayArr && dayArr[id] && dayArr[id][23]) || (bd === ctx.date ? x.vol : null);
      var sumB = bb.reduce(function(a, r){ return a + (r[3] || 0); }, 0);
      var sumS = bs.reduce(function(a, r){ return a + (r[3] || 0); }, 0);
      var conc = sumB - sumS, cr = vol ? conc / vol * 100 : null;
      var shortB = bb.filter(function(r){ return isShort(r[0]); }).reduce(function(a, r){ return a + (r[3] || 0); }, 0);
      var shortPct = vol ? shortB / vol * 100 : null;
      var k5 = ((BRB.k || {})[bd] || {})[id], c5 = k5 ? k5[1] : null;
      var chip = (typeof chipInfo === 'function') ? chipInfo(id, bd) : null;
      var dir = cr == null ? '—' : cr >= 20 ? '大買' : cr >= 5 ? '買超' : cr > -5 ? '中立' : cr > -20 ? '賣超' : '大賣';
      var dcls = cr == null ? '' : cr >= 5 ? 'up' : cr <= -5 ? 'down' : '';
      var tbl = function(rows, side){
        return '<table class="pbr"><thead><tr><th class="l">' + (side === 'b' ? '買方 Top15' : '賣方 Top15') + '</th><th>' +
          (side === 'b' ? '買超' : '賣超') + '（張）</th></tr></thead><tbody>' + rows.map(function(r){
            var lv = lvl(r[0]);
            return '<tr' + (lv ? ' class="short"' : '') + ' title="' + esc(tip(r[0])) + '"><td class="l">' +
              (lv === 2 ? '<em class="pbrtag">短沖</em>' : lv === 1 ? '<em class="pbrtag lean">偏短沖</em>' : '') +
              esc(r[0]) + '</td><td class="' + (side === 'b' ? 'up' : 'down') + '">' +
              (r[3] == null ? '—' : r[3].toLocaleString('en-US')) + '</td></tr>';
          }).join('') + '</tbody></table>';
      };
      brHTML =
        '<div class="psec fnsec" data-fk="br">'+
          '<div class="psech" data-nav="主力分點"><b class="fnt"><i class="fnico"></i>主力分點</b><span>' + esc(bd) + '　富邦主力進出前 15 名</span></div>'+
          '<div class="pbrtop sumcard">'+   // 2026-11-05 使用者：五格摘要照選股條件歷史那種
            '<div class="pbrdir ' + dcls + '"><span>主力動向</span><b>' + dir + '</b></div>'+
            '<div><span>籌碼集中</span><b class="' + (conc >= 0 ? 'up' : 'down') + '">' + (conc >= 0 ? '+' : '') + conc.toLocaleString('en-US') + ' 張</b></div>'+
            '<div><span>1 日集中度</span><b>' + (cr == null ? '—' : cr.toFixed(1) + '%') + '</b></div>'+
            '<div title="最近 5 個交易日合計（只替 1 日集中度達 10% 的股票查）"><span>5 日集中度</span><b>' + (c5 == null ? '—' : c5.toFixed(1) + '%') + '</b></div>'+
            '<div><span>成交量</span><b>' + (vol ? Math.round(vol).toLocaleString('en-US') + ' 張' : '—') + '</b></div>'+
          '</div>'+
          (shortB > 0 && shortPct != null
            ? '<div class="pbrwarn"><b>提醒！</b>短沖主力 買超佔比 <i>' + shortPct.toFixed(1) + '%</i>　這些分點常在買進後 1～5 天內賣出</div>' : '')+
          (chip ? '<div class="pbrchip"><b>單日籌碼集中</b>當天主力集中買超，集中度 ' + chip.c1.toFixed(1) + '%' +
            (function(){ var so = typeof chipSolo === 'function' ? chipSolo(id, bd) : null;
              return so ? '　<span class="nesolo">單一分點</span> ' + esc(so.name) + ' 一家佔買超前 15 名的 ' + so.pct.toFixed(0) + '%' : ''; })() + '</div>' : '')+
          '<div class="pbrgrid">' + tbl(bb, 'b') + tbl(bs, 's') + '</div>'+
          (bd !== ctx.date ? '<div class="pnote">這檔最近一次有分點資料是 ' + esc(bd) + '。</div>' : '') +
          helpBox(['<b>單日籌碼集中</b>＝當天集中度 ≥ 10%（集中度＝買超前 15 名合計 − 賣超前 15 名合計，佔當天成交量）。',
            '<b>短沖</b>＝近 60 天大買後 5 天內賣掉一半以上的比率 ≥ 70%；<b>偏短沖</b>＝60～70%（大買至少 8 次才判斷）。一般分點平均約 39%。'])+
        '</div>';
    }
    // 法人預估（2026-10-25 本機試做）：對內版 PEG優化版／波段投資清單的營收、EPS，加上上下修紀錄（最近 3 次）
    var FC = (typeof BUNDLE !== 'undefined' && BUNDLE.fcst) || {}, fe = (FC.e || {})[id], fv = (FC.v || {})[id] || [];
    var fcHTML = '';
    if (fe){
      var FY = FC.y || [], ly = function(j){ return j === 0 ? FY[j] + 'A' : FY[j] + 'E'; };
      var yoy = function(a, j){ return (j > 0 && a[j] != null && a[j - 1]) ? (a[j] / a[j - 1] - 1) * 100 : null; };
      var pc = function(v){ return v == null ? '<span class="zero">—</span>' : '<span class="' + (v >= 0 ? 'up' : 'down') + '">' + (v >= 0 ? '+' : '') + v.toFixed(1) + '%</span>'; };
      // 2026-10-25 使用者：沒有預估的年份也要佔一欄（顯示 —），2025A 才會固定在最左邊、每檔欄位對齊
      var cols = FY.map(function(y, j){ return j; });
      var fmt = function(v, d){ return v == null ? '<span class="zero">—</span>' : (+v).toLocaleString('en-US', {maximumFractionDigits: d}); };
      fcHTML = '<div class="psec fnsec" data-fk="fc"><div class="psech" data-nav="獲利預期"><b class="fnt"><i class="fnico"></i>獲利預期</b>' + (typeof fcstTagHTML === 'function' ? fcstTagHTML(id, ctx.date) : '') + '</div>' +
        '<div class="inner"><table class="fctb"><thead><tr><th></th>' + cols.map(function(j){ return '<th>' + ly(j) + '</th>'; }).join('') + '</tr></thead><tbody>' +
        '<tr><td class="l">營收</td>' + cols.map(function(j){ return '<td>' + fmt(fe.rev[j], 1) + '</td>'; }).join('') + '</tr>' +
        '<tr><td class="l">YoY</td>' + cols.map(function(j){ return '<td class="yy">' + pc(yoy(fe.rev, j)) + '</td>'; }).join('') + '</tr>' +
        '<tr><td class="l">EPS</td>' + cols.map(function(j){ return '<td><b>' + fmt(fe.eps[j], 2) + '</b></td>'; }).join('') + '</tr>' +
        '<tr><td class="l">YoY</td>' + cols.map(function(j){ return '<td class="yy">' + pc(fe.eps[j - 1] > 0 ? yoy(fe.eps, j) : null) + '</td>'; }).join('') + '</tr>' +
        '</tbody></table></div>' +
        // 2026-11-06 使用者範例「歷史預估修正」：全部項目／EPS／營收切換、每個修正日期一列（幾項修正、修了哪些、全面上修／全面下修／上修與下修），
        // 點日期展開「年度｜項目｜修正前｜修正後｜變動」；預設只展開最新一筆（2026-11-06 使用者）、列 4 筆，「查看更多歷史紀錄」一次多 4 筆（原本條列＋載入更多歷史換掉）
        (fv.length
          ? (function(){ _fc = {v: fv.filter(function(r){ return r[0] <= ctx.date; }), y: FC.y || [], f: 'all', open: {0: 1}, n: 8, sel: 0, pk: null}; return '<div class="fch2" id="fcrv">' + fcListHTML() + '</div>'; })()
          : '<div class="pempty">還沒有上下修紀錄。</div>') +
        (typeof helpBox === 'function' ? helpBox(['營收單位億元、EPS 單位元' + (FC.fetched ? '，' + esc(FC.fetched.slice(5, 16)) + ' 更新' : '') + '。',
          '歷史預估修正只收修正 5% 以上的；點日期看修正前後的數字，上面可以只看 EPS 或只看營收。',
          '名字旁的「獲利上修／獲利下修」標籤從修正那天起掛 14 天；EPS 有上有下時標「獲利修正」。']) : '') +
        '</div>';
    }
    // 2026-11-04 使用者：營收可以切 年／季／月 → 月營收不再自己一段，標題列的字和圖拆開給下面的「營收」段用
    var revMSub = '', revMBody = '', revYrHTML = '';
    if (rv){
      var vs = rv[0], ys = rv[1], hiN = rv[2], fl = rv[3] || '';
      // 新月份還在公布中、這檔還沒公布（rv[4]=1）：月份標籤用上個月結尾那組（2026-11-04）
      var RM = (rv[4] && RV.mp) || RV.m;
      // 柱子**不從 0 起算**（使用者 2026-10-17：從 0 起算一坨看不出高低）。
      // 底線放在最低月份再往下 15% 的全距，最低那根約 13% 高、最高那根滿格；
      // 每根上面直接寫營收數字，最高的那根上金色，不會因為放大差異而誤讀。
      var okv = vs.filter(function(v){ return v != null; });
      var mx = Math.max.apply(null, okv.concat([0.01])), mn = Math.min.apply(null, okv.concat([mx])), RU = revUnit(mx);
      var floor = mn - (mx - mn) * 0.15;
      if (!(mx > floor)) floor = 0;
      var lastV = vs[vs.length - 1], lastY = ys[ys.length - 1];
      var prevV = vs[vs.length - 2];
      var mom = (lastV != null && prevV) ? (lastV / prevV - 1) * 100 : null;
      var mlab = function(m){ return +m.slice(5) + '月'; };
      var pctS = function(v){ return v == null ? '—' : (v >= 0 ? '+' : '') + v.toFixed(1) + '%'; };
      var tags = [];
      if (fl.indexOf('h') >= 0) tags.push(hiN >= 36 ? '近 3 年最高' : hiN + ' 個月來最高');   // 2026-12-01 使用者：對外版不出現「新高」字眼
      if (fl.indexOf('a') >= 0) tags.push('年增加速');
      if (fl.indexOf('t') >= 0) tags.push('年增轉正');
      revMSub = esc(RM[RM.length - 1]) + '　每月 10 日前公布';
      revMBody =
          '<div class="prvtop">'+
            '<div><span>' + mlab(RM[RM.length - 1]) + '營收</span><b>' + (lastV == null ? '—' : revFmt(lastV, RU) + ' ' + RU.u) + '</b></div>'+
            '<div><span>年增率</span><b class="' + (lastY >= 0 ? 'up' : 'down') + '">' + pctS(lastY) + '</b></div>'+
            '<div><span>月增率</span><b class="' + (mom >= 0 ? 'up' : 'down') + '">' + pctS(mom) + '</b></div>'+
            (tags.length ? '<div class="prvtags">' + tags.map(function(x){ return '<i>' + x + '</i>'; }).join('') + '</div>' : '')+
          '</div>'+
          (function(){
            // 2026-10-26 使用者：改成像參考截圖的雙軸圖——柱子＝營收（左軸，億），折線＝年增率（右軸，%）
            // 柱子仍不從 0 起算（2026-10-17：從 0 起算一坨看不出高低），左軸刻度照實標，不會誤讀。
            // 2026-11-05 使用者設計稿：柱子淺藍、最新一期深藍＋上方對話框「7.36 億」，年增率金色線＋空心點（最高那根不再上金色）
            var W = _pw || 760, H = 290, PL = FN_PL, PR = 56, PT = 44, PB = 30, N = vs.length, bw = (W - PL - PR) / N;
            var tl = niceTicks(Math.max(0, floor), mx, 4), okY = ys.filter(function(y){ return y != null; });
            var tr = niceTicks(Math.min.apply(null, okY.concat([0])), Math.max.apply(null, okY.concat([0])), 4);
            var X = function(k){ return PL + (k + .5) * bw; };
            var YL = function(v){ return H - PB - (v - tl[0]) / (tl[1] - tl[0]) * (H - PT - PB); };
            var YR = function(v){ return H - PB - (v - tr[0]) / (tr[1] - tr[0]) * (H - PT - PB); };
            var g = '', gR = '', gY = '', y, LOm = labGet('revm'), MLp = {};
            for (y = tl[0]; y <= tl[1] + tl[2] / 2; y += tl[2]){
              g += '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + YL(y).toFixed(1) + '" y2="' + YL(y).toFixed(1) + '" class="ryg"/>';
              gR += '<text x="' + (PL - 8) + '" y="' + (YL(y) + 4).toFixed(1) + '" class="rya" text-anchor="end">' + revAxLab(y, tl[1], tl[2], RU) + '</text>';
            }
            for (y = tr[0]; y <= tr[1] + tr[2] / 2; y += tr[2])
              gY += '<text x="' + (W - PR + 8) + '" y="' + (YR(y) + 4).toFixed(1) + '" class="rya rvr">' + (+y.toFixed(1)) + '%</text>';
            gY += '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + YR(0).toFixed(1) + '" y2="' + YR(0).toFixed(1) + '" class="rv0"/>';
            // 手機窄畫面（2026-10-28 使用者：月份字重疊）：每格不到 36px 就拿掉「月」字，不到 26px 再隔一個月標一次（最新一個月一定標）
            var narrow = bw < 36, sparse = bw < 26;
            vs.forEach(function(v, k){
              var yrLab = k === 0 || RM[k].slice(5) === '01';
              if (!sparse || (N - 1 - k) % 2 === 0)
                g += '<text x="' + X(k).toFixed(1) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' +
                     (yrLab ? RM[k].slice(2, 4) + '/' + (+RM[k].slice(5)) : narrow ? String(+RM[k].slice(5)) : mlab(RM[k])) + '</text>';
              if (v == null) return;
              var top = YL(Math.max(v, tl[0])), cls = k === N - 1 ? ' cur' : '';
              var rbw = Math.min(bw * .64, 44);                        // 寬畫面上柱子不要粗成一塊
              gR += '<rect class="rvb hcpt' + cls + '" data-k="' + k + '" x="' + (X(k) - rbw / 2).toFixed(1) + '" y="' + top.toFixed(1) +
                   '" width="' + rbw.toFixed(1) + '" height="' + Math.max(2, H - PB - top).toFixed(1) + '" rx="3"/>';
              // 最新一期上方的對話框（209 億）2026-11-06 使用者拿掉：會被年增率的線擋住；改由「數值」選單標
              var bl = labBarLine(top, labOn(LOm, '營收', k, N, bw), ys[k] != null ? YR(ys[k]) : 0, ys[k] != null && labOn(LOm, '年增率', k, N, bw));
              MLp[k] = bl.up;
              if (labOn(LOm, '營收', k, N, bw)) gR += '<text x="' + X(k).toFixed(1) + '" y="' + bl.bar.toFixed(1) + '" class="rvv' + (bl.inBar ? ' inb' : '') + '" text-anchor="middle">' + revVLab(v, RU) + '</text>';
            });
            var P = [];
            ys.forEach(function(y, k){ if (y != null) P.push([X(k), YR(y)]); });
            gY += '<path d="' + smoothD(P) + '" fill="none" stroke="#C9A048" stroke-width="2.4" stroke-linejoin="round"/>';
            ys.forEach(function(y, k){
              if (y != null) gY += '<circle class="rvd hcpt" data-k="' + k + '" cx="' + X(k).toFixed(1) + '" cy="' + YR(y).toFixed(1) + '" r="3.5"/>';
            });
            ys.forEach(function(y, k){ if (y != null && labOn(LOm, '年增率', k, N, bw)) gY += labTag(X(k), YR(y), (y > 0 ? '+' : '') + y.toFixed(1) + '%', '#C9A048', MLp[k] !== false, true, PL, W - PR); });
            // 2026-10-31 使用者：跟歷年單月營收一樣，點名字開關；左右兩軸各自獨立，藏掉一組不用重畫
            var mvH = tgHidden('mv');
            if (mvH['營收'] && mvH['年增率']) mvH = {};
            var mvG = function(k, inner){ return '<g data-s="' + k + '"' + (mvH[k] ? ' style="display:none"' : '') + '>' + inner + '</g>'; };
            _tg.mv = {hide: mvH, keys: ['營收', '年增率'], redraw: function(b){
              [].forEach.call(b.parentNode.nextElementSibling.querySelectorAll('[data-s]'), function(e){ e.style.display = mvH[e.getAttribute('data-s')] ? 'none' : ''; });
            }};
            return '<div class="rylg">' + tgBtn('mv', '營收', mvH, '<i class="rvlb"></i>月營收（左軸，' + RU.u + '元）') + tgBtn('mv', '年增率', mvH, '<i class="rvll"></i>年增率（右軸，%）') + labCtl('revm', ['營收', '年增率'], '個月') + '</div>' +
              hcChart(W, H, PT, PB, vs.map(function(v, k){ return X(k); }), g + mvG('營收', gR) + mvG('年增率', gY), function(k){
                var v = vs[k], pv = k ? vs[k - 1] : null, mm = (v != null && pv) ? (v / pv - 1) * 100 : null, yy = ys[k];
                var em = function(x){ return '<em class="' + (x == null ? '' : x >= 0 ? 'up' : 'dn') + '">' + pctS(x) + '</em>'; };
                return '<div class="ryth">' + esc(RM[k]) + '</div>' +
                       (mvH['營收'] ? '' : '<div><span>營收</span><b>' + (v == null ? '—' : revFmt(v, RU) + ' ' + RU.u) + '</b></div>') +
                       (mvH['年增率'] ? '' : '<div><span>年增率</span>' + em(yy) + '</div>') + (mvH['營收'] ? '' : '<div><span>月增率</span>' + em(mm) + '</div>');
              }) +
              fnTbl(RM.slice(0, N).map(function(m){ return m.slice(2, 4) + '/' + (+m.slice(5)); }), [
                {n: '營收（' + RU.u + '）', v: vs, f: RU.f, dqk: 'rate1'}, {n: '年增率', v: ys, f: 'pctc', dqk: 'none'}], '月增率', {W: W, PL: PL, PR: PR});
          })() +
          helpBox(['柱子＝每月營收（左軸，' + RU.u + '）；最新一個月是深藍色，上面標出金額。', '柱子高度從最低月份附近起算、把差異放大，看左軸的數字才是實際營收。',
            '金色線＝年增率（右軸）：在虛線 0% 以上＝比去年同月多。']);
    }

    // 歷年單月營收（2026-10-25 使用者：每一年一條線、橫軸 1～12 月，像「緯穎 - 歷年單月營收」那張圖；先只開 3017）
    var RY = RV.y && RV.y[id];
    if (RY && revMBody){
      var yrs = Object.keys(RY).sort();
      var COLS = ['#a3b833', '#6c9ef8', '#e0457b', '#3cb371', '#e8a33d'];   // 舊→新，最新一年用金橘色
      var W = _pw || 760, H = 270, PL = FN_PL, PT = 14, PB = 30, PR = (W - PL) / 13;
      var X = function(k){ return PL + (k + .5) * (W - PL - PR) / 12; };
      var lines = yrs.map(function(y, yi){
        return {y: y, c: COLS[COLS.length - yrs.length + yi] || COLS[yi % COLS.length], sum: RY[y].reduce(function(a, v){ return a + (v || 0); }, 0),
                n: RY[y].filter(function(v){ return v != null; }).length};
      });
      var RYU = revUnit(Math.max.apply(null, [0].concat.apply([0], lines.map(function(l){ return RY[l.y].filter(function(v){ return v != null; }); }))));   // 整張圖同一個單位（不隨開關年份變）
      var ryHide = ryHidden();
      if (lines.every(function(l){ return ryHide[l.y]; })) ryHide = {};
      // 2026-10-31 使用者：要能選看哪幾年 → 畫圖收成函式，點年份就重畫，縱軸跟著留下來的年份縮放
      var ryDraw = function(hide){
        var vis = lines.filter(function(l){ return !hide[l.y]; }), allv = [];
        vis.forEach(function(l){ RY[l.y].forEach(function(v){ if (v != null) allv.push(v); }); });
        var top = Math.max.apply(null, allv) || 1;
        var tk = niceTicks(0, top, 5), stepU = tk[2], ymax = tk[1];   // 2026-11-06：刻度間隔可以是 0.5 億、2,000 萬（原本最小 1 億，小公司只有 0～3 億四格）
        var Y = function(v){ return H - PB - v / ymax * (H - PT - PB); };
        var g = '';
        for (var t = 0; t <= ymax + 1e-9; t += stepU){
          g += '<line x1="' + PL + '" x2="' + (W - PR) + '" y1="' + Y(t) + '" y2="' + Y(t) + '" class="ryg"/>' +
               '<text x="' + (PL - 8) + '" y="' + (Y(t) + 4) + '" class="rya" text-anchor="end">' + revAxLab(t, ymax, stepU, RYU) + '</text>';
        }
        for (var k = 0; k < 12; k++){
          g += '<line x1="' + X(k) + '" x2="' + X(k) + '" y1="' + PT + '" y2="' + (H - PB) + '" class="ryg v"/>' +
               '<text x="' + X(k) + '" y="' + (H - PB + 18) + '" class="rya" text-anchor="middle">' + (k + 1) + '月</text>';
        }
        g += '<line class="ryhl" x1="0" x2="0" y1="' + PT + '" y2="' + (H - PB) + '" style="display:none"/>';
        vis.forEach(function(l){
          var pts = [], c = l.c;
          RY[l.y].forEach(function(v, k){
            if (v == null){ if (pts.length > 1) g += '<polyline points="' + pts.join(' ') + '" fill="none" stroke="' + c + '" stroke-width="2.4"/>'; pts = []; return; }
            pts.push(X(k).toFixed(1) + ',' + Y(v).toFixed(1));
          });
          if (pts.length > 1) g += '<polyline points="' + pts.join(' ') + '" fill="none" stroke="' + c + '" stroke-width="2.4"/>';
          // 每個點放一個看不見的大圓，滑上去看數字
          RY[l.y].forEach(function(v, k){
            if (v == null) return;
            g += '<circle cx="' + X(k) + '" cy="' + Y(v) + '" r="3" fill="' + c + '" data-k="' + k + '"/>';
          });
        });
        return g;
      };
      // 2026-11-06 使用者：歷年單月營收併進營收那張卡，當第四個切換「年｜季｜月｜歷年」（revYrHTML 只放內容，外框由 fnCard 包）
      revYrHTML =
        '<div class="rylg">' + lines.slice().reverse().map(function(l){
          return '<button class="rybtn' + (ryHide[l.y] ? ' off' : '') + '" data-ry="' + l.y + '" title="點一下開關這一年"><i style="background:' + l.c + '"></i>' + l.y + ' 年</button>'; }).join('') + '</div>' +
        // 滑鼠移到哪個月（整條直欄都算）就跳出那個月各年的營收＋年增（2026-10-25 使用者要求）
        '<div class="rywrap" id="rywrap"><svg viewBox="0 0 ' + W + ' ' + H + '" class="rysvg">' + ryDraw(ryHide) + '</svg><div class="rytip" style="display:none"></div></div>' +
        fnTbl(['1月', '2月', '3月', '4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月', '合計'],
          lines.slice().reverse().map(function(l){ return {n: l.y + (l.n < 12 ? '（累計）' : ''), v: RY[l.y].slice(0, 12).concat([l.sum]), f: RYU.f}; }), null, {W: W, PL: PL, PR: 0}) +
        helpBox(['橫軸是月份，每一條線是一年；線越往上＝那個月營收越高。最新一年用金橘色。點上面的年份可以開關那一條線。']);
      _ry = {W: W, PL: PL, PR: PR, X: X, lines: lines, RY: RY, draw: ryDraw, hide: ryHide, U: RYU};
    } else {
      _ry = null;
    }

    // 季 EPS／季營收／利潤率（2026-10-29 使用者：個股頁「價值面」要 EPS、季度 EPS 與營收，毛利率、營益率一併處理）。
    // 基本資訊的財報各段（2026-12-07 抽成 finParts，美股個股頁共用）
    var FP = finParts(id, RV, revMSub, revMBody, revYrHTML), revCard = FP.revCard, mgHTML = FP.mgHTML, oxHTML = FP.oxHTML, finHTML = FP.finHTML, roeHTML = FP.roeHTML, ocfHTML = FP.ocfHTML, ocnHTML = FP.ocnHTML, cpxHTML = FP.cpxHTML, clbHTML = FP.clbHTML, stHTML = FP.stHTML, drHTML = FP.drHTML;

    // 藏鋒報告：雲端硬碟「藏鋒重點企業 > 代號 > 1.資訊摘要」的檔案（drive_reports.py）。
    // 只放連結，點了在新分頁開雲端硬碟——看得到內容的還是只有原本有權限的人。
    // 研究報告排最前；集保週報每週一份，只列最新一份。
    var repAll = (typeof BUNDLE !== 'undefined' && BUNDLE.reports && BUNDLE.reports[id]) || [];
    // 財報法說（2026-10-31 同事同事）：法說會摘要、季度摘要獨立一段；企業摘要、集保週報仍不列
    var talks = repAll.filter(function(r){ return /法說會摘要|季度摘要/.test(String(r.n || '')); }).map(function(r){
      var nm = String(r.n || ''), q = nm.match(/^(\d{4}(?:Q[1-4]|H[12]))_/);
      return {per: q ? q[1] : (r.m || ''), k: nm.indexOf('季度摘要') >= 0 ? '季度摘要' : '法說會摘要', nm: nm, fid: r.id || '',
              u: r.u || ('https://drive.google.com/open?id=' + encodeURIComponent(r.id || ''))};
    }).sort(function(a, b){ return a.per < b.per ? 1 : a.per > b.per ? -1 : 0; });
    // 最新一場法說會的原始簡報（2026-11-02 使用者）：觀測站 mopsov 的中文版，直接連過去（新分頁），見 conf_slides.py
    var cs = (typeof BUNDLE !== 'undefined' && BUNDLE.conf && BUNDLE.conf[id]) || null;
    // 2026-11-06 使用者：PDF 改成站內預覽框（data-slide＝檔名，由我們的伺服器轉一手）；PPT 瀏覽器預覽不了，照舊開新分頁
    var slideHTML = !cs ? '' : '<a class="prepi" href="https://mopsov.twse.com.tw/nas/STR/' + esc(id + cs[0]) + 'M001.' + esc(cs[1]) + '" target="_blank" rel="noopener"' +
      (cs[1] === 'pdf' ? ' data-slide="' + esc(id + cs[0]) + 'M001.pdf" data-fnm="' + esc(id + ' ' + (ctx.byId[id] ? ctx.byId[id].name : '') + ' 法說會簡報 ' + cs[0].slice(0, 4) + '/' + cs[0].slice(4, 6) + '/' + cs[0].slice(6)) + '"' : '') + ' title="公開資訊觀測站上的原始檔' + (cs[1] === 'pdf' ? '' : '（' + esc(cs[1]) + '，會下載）') + '">' +
      '<b>法說會簡報</b><span>' + esc(cs[0].slice(0, 4) + '/' + cs[0].slice(4, 6) + '/' + cs[0].slice(6)) + '</span><i>開啟</i></a>';
    var talkHTML = !talks.length && !slideHTML ? '' : '<div class="psec fnsec" data-fk="talk"><div class="psech" data-nav="財報法說"><b class="fnt"><i class="fnico"></i>財報法說</b></div><div class="prep">' + slideHTML + talks.map(function(z){
      return '<a class="prepi" href="' + esc(z.u) + '" target="_blank" rel="noopener"' + (z.fid ? ' data-fid="' + esc(z.fid) + '" data-fnm="' + esc(z.nm) + '"' : '') + '>' +
        '<b>' + esc(z.k) + '</b><span>' + esc(z.per) + '</span><i>開啟</i></a>';
    }).join('') + '</div></div>';
    var reps = repAll;
    // 使用者 2026-10-16：只列「報告」（個股研究報告、波段投資／賠率分析報告），
    // 企業摘要、法說會摘要、集保週報不列。GAS 清單照舊全收，要放回來改這一行就好。
    reps = reps.filter(function(r){ return String(r.n || '').indexOf('報告') >= 0; });
    var repHTML = '';
    if (reps.length){
      var KIND = [['個股研究報告', '個股研究報告'], ['研究報告', '個股研究報告'],
                  ['波段投資分析報告', '波段投資分析報告'], ['波段賠率分析報告', '波段賠率分析報告'],
                  ['法說會摘要', '法說會摘要'], ['季度摘要', '季度摘要'],
                  ['企業摘要', '企業摘要'], ['集保週報', '集保週報']];
      var ORDER = ['個股研究報告', '波段投資分析報告', '波段賠率分析報告', '法說會摘要', '季度摘要', '企業摘要', '集保週報'];
      var items = reps.map(function(r){
        var nm = String(r.n || ''), k = null;
        for (var i = 0; i < KIND.length; i++) if (nm.indexOf(KIND[i][0]) >= 0){ k = KIND[i][1]; break; }
        var q = nm.match(/^(\d{4}Q[1-4])_/), d8 = nm.match(/_(\d{4})(\d{2})(\d{2})\.\w+$/);
        var per = q ? q[1] : d8 ? d8[1] + '-' + d8[2] + '-' + d8[3] : '';
        // 唯讀版 GAS 只給檔案 ID（id）；open?id= 對 PDF、圖片、Google 文件都能開
        var url = r.u || ('https://drive.google.com/open?id=' + encodeURIComponent(r.id || ''));
        return {k: k || nm.replace(/\.\w+$/, ''), per: per, sortKey: per || r.m || '', m: r.m || '', u: url, w: r.w || 0,
                fid: r.id || '', nm: nm,
                rank: k ? ORDER.indexOf(k) : 99};
      }).sort(function(a, b){ return a.rank - b.rank || (a.sortKey < b.sortKey ? 1 : a.sortKey > b.sortKey ? -1 : 0); });
      // GAS 只留最新一份集保週報、總份數記在 w；舊格式（每份都列）就自己數
      var wk = items.filter(function(z){ return z.k === '集保週報'; });
      var nWeekly = (wk[0] && wk[0].w) || wk.length, seenW = false;
      items = items.filter(function(z){ if (z.k !== '集保週報') return true; if (seenW) return false; seenW = true; return true; });
      // 2026-11-05 使用者：企業價值各段一樣做成區塊＋圖示
      repHTML =
        '<div class="psec fnsec" data-fk="rep"><div class="psech" data-nav="藏鋒 AI 報告"><b class="fnt"><i class="fnico"></i>藏鋒 AI 報告</b></div>'+
          '<div class="prep">' + items.map(function(z){
            // 點了在網站裡開預覽（不跳頁）；href 留著，按住 Ctrl 點或右鍵一樣能用新分頁開
            return '<a class="prepi" href="' + esc(z.u) + '" target="_blank" rel="noopener"' +
              (z.fid ? ' data-fid="' + esc(z.fid) + '" data-fnm="' + esc(z.nm) + '"' : '') + '>' +
              '<b>' + esc(z.k) + '</b>' +
              '<span>' + esc(z.per || ('更新 ' + z.m)) +
                (z.k === '集保週報' && nWeekly > 1 ? '（最新，共 ' + nWeekly + ' 份）' : '') + '</span>' +
              '<i>開啟</i></a>';
          }).join('') + '</div>'+
        '</div>';
    }

    // 券商報告（LINE 機器人收的報告，2026-10-24 本機試做，B 方案）：見 broker_reports.py。
    // 上面四格算近 30 天；看多／中立／看空與目標價中位數「每家券商只算最新一份」，不讓同一家發兩份就算兩票。
    // 距今收用面板日期的收盤價。比面板日期新的報告不列（切到舊日期時看到的是當時已經出的報告）。
    var bkHTML = '';
    var BKALL = ((typeof BUNDLE !== 'undefined' && BUNDLE.broker && BUNDLE.broker.s) || {})[id] || [];
    BKALL = BKALL.filter(function(r){ return r[0] <= ctx.date; });
    if (BKALL.length){
      var rec = (typeof brokerRecent === 'function') ? brokerRecent(id, ctx.date) : [];
      var seenB = {}, bull = 0, neu = 0, bear = 0, tps = [];
      rec.forEach(function(r){
        if (seenB[r[1]]) return;
        seenB[r[1]] = 1;
        if (r[2] === '買進') bull++; else if (r[2] === '中立') neu++; else if (r[2] === '賣出') bear++;
        if (r[5]) tps.push(r[5]);
      });
      tps.sort(function(a, b){ return a - b; });
      var med = tps.length ? (tps.length % 2 ? tps[(tps.length - 1) / 2] : (tps[tps.length / 2 - 1] + tps[tps.length / 2]) / 2) : null;
      var up = (med != null && x.price) ? (med / x.price - 1) * 100 : null;
      var tpS = function(v){ return v == null ? '—' : v >= 100 ? Math.round(v).toLocaleString() : (+v.toFixed(2)).toString(); };
      var md2 = function(d){ return d.slice(5, 7) + '/' + d.slice(8); };
      // 2026-11-06 使用者：下半段照企業重訊的樣子——左邊日期方塊（月/日＋年）、金色細線、右邊券商＋評等＋目標價＋摘要，最新一份整列淡金底
      var bkRow = function(r, hide, first){
        var dir = (typeof brokerDir === 'function') ? brokerDir(r) : 0;
        var tags = '';
        if (r[4] === '調升') tags += '<em class="bu">評等調升</em>';
        else if (r[4] === '調降') tags += '<em class="bd">評等調降</em>';
        else if (r[4] === '首次') tags += '<em class="bn">首次</em>';
        if (r[5] && r[6] && r[5] !== r[6]) tags += r[5] > r[6] ? '<em class="bu">目標價調升</em>' : '<em class="bd">目標價調降</em>';
        var rt = brkRating(r);
        return '<div class="pbkr pbk2' + (first ? ' new' : '') + '"' + (hide ? ' data-bkold style="display:none"' : '') + '>' +
          '<span class="pnd"><b>' + md2(r[0]) + '</b><i>' + r[0].slice(0, 4) + '</i></span>' +
          '<div class="pbkc"><div class="pbkh"><span class="b">' + esc(r[1]) + '</span>' +
            '<span class="rt"><span class="rv">' + esc(rt) + '</span>' + tags +
            '<span class="tp">' + (r[5] ? '目標價 ' + (r[6] && r[6] !== r[5] ? '<s>' + tpS(r[6]) + ' → </s>' : '') + '<b>' + tpS(r[5]) + '</b>' : '無目標價') + '</span></span></div>' +
            (r[7] ? '<div class="sm">' + esc(r[7]) + '</div>' : '') + '</div>' +
          (r[8] ? '<a class="pdf pbkpdf" href="https://drive.google.com/open?id=' + encodeURIComponent(r[8]) + '" target="_blank" rel="noopener" data-fid="' +
                  esc(r[8]) + '" data-fnm="' + esc(r[0] + ' ' + r[1] + ' ' + x.name) + '" title="開券商報告原文（PDF）">原文</a>' : '<span></span>') +   // 2026-11-09 使用者：PDF 改叫「原文」；下面要加「AI摘要」（連另一份 AI 摘要文件，使用者之後給連結）
        '</div>';
      };
      // 近 30 天全列；沒有的話列最近 3 份當參考。其餘收在「看更早的報告」裡。
      var nShow = rec.length || Math.min(3, BKALL.length);
      bkHTML =
        '<div class="psec fnsec" data-fk="bk"><div class="psech" data-nav="券商報告"><b class="fnt"><i class="fnico"></i>券商報告</b><span>近 30 天' + (BUNDLE.broker.asof ? '　資料 ' + esc(mdN(BUNDLE.broker.asof)) : '') + '</span></div>'+
          '<div class="pbkst sumcard">'+   // 五格摘要同選股條件歷史那種白卡
            '<div><span>報告數</span><b>' + rec.length + ' 份</b></div>'+
            '<div><span title="每家券商只算最新一份">看多／中立／看空</span><b>' + bull + '／' + neu + '／' + bear + '</b></div>'+
            '<div><span>目標價中位數</span><b>' + (med == null ? '—' : tpS(med)) + '</b></div>'+
            '<div><span>今日收盤價</span><b>' + (x.price ? tpS(x.price) : '—') + '</b></div>'+
            '<div><span title="目標價中位數比今日收盤價高（低）多少">上漲空間</span><b class="' + (up == null ? '' : up >= 0 ? 'up' : 'down') + '">' +
              (up == null ? '—' : (up >= 0 ? '+' : '') + Math.round(up) + '%') + '</b></div>'+
          '</div>'+
          (rec.length ? '' : '<div class="pempty">近 30 天沒有新報告，下面是最近幾份。</div>')+
          '<div class="pbkl">' + BKALL.map(function(r, k){ return bkRow(r, k >= nShow, k === 0); }).join('') + '</div>'+
          (BKALL.length > nShow ? '<button class="pbkmore" id="pbkmore">看更早的報告（共 ' + BKALL.length + ' 份）▾</button>' : '')+
          helpBox(['每份一行：日期、券商、評等（紅＝調升、綠＝調降）、目標價（前值 → 新值），下面一行是摘要。', '點 PDF 在網站裡看原檔。',
            '看多／中立／看空和目標價中位數，每家券商只算最新一份。',
            '同一家券商同一天重複的只留一份；目標價明顯抓錯的（報告時股價跟實際收盤對不上）不顯示也不算中位數。'])+
        '</div>';
    }

    noteSave();                                   // 面板直接換到另一檔：上一檔的筆記先存
    var _sl0 = document.getElementById('psl'); if (_sl0) _sdScroll = _sl0.scrollTop;   // 側欄清單捲動位置，換股票後接回去
    // 2026-11-05 使用者：個股頁由上而下 股名／價格列 → 產業類別｜訊號 → 分頁按鈕（pNav 把這一列放進置頂區、跳轉列前面）
    // 訊號：2026-10-27 使用者（6538 大戶 +2.55 卻沒標籤）：大戶／獲利上下修／報告調升降／趨勢這些跟在不在榜無關，一律顯示
    var pinfo = (function(){
      var ev = (typeof trendTagHTML === 'function' ? trendTagHTML(x.id, ctx.date) : '') +
               (typeof eventTagsHTML === 'function' ? eventTagsHTML(x.id, ctx.date) : '');
      var HO_ = typeof HANDOVER !== 'undefined' && HANDOVER;   // 對外版（2026-11-10 使用者）：不顯示選股站的條件標籤和「20 日 %」
      var sig = (x.hit && !HO_ ? tags : '') + ev + (x.hit && !HO_ && x.r20!=null ? '<span class="pr20 '+sgn(x.r20)+'">20 日 '+n(x.r20,2)+'%</span>' : '');
      if (!chips && !sig) return '';
      return '<div class="pinfo" id="pinfo">' + (chips ? '<span class="pilab">所屬產業</span>' + chips : '') +
        (sig ? (chips ? '<i class="pisep"></i>' : '') + sig : '') + '</div>';   // 「訊號」小標 2026-11-06 使用者拿掉，只留標籤
    })();
    document.getElementById('pmodal').innerHTML =
      // 2026-11-07 使用者：個股頁裡換日期會閃——重畫同一檔（jump===false）不要再跑一次淡入動畫
      '<div class="pbg" id="pbg"><div class="pcard' + (sdOK() ? ' psd' : '') + (jump === false ? ' noanim' : '') + '" id="pcard"><div class="pmain" id="pmain">'+
        '<div class="phead">'+
          '<div class="phl"><i class="phbar"></i><span class="pcode">'+esc(x.id)+'</span> <span class="pname">'+esc(x.name)+'</span>'+headPx+
            // 自選清單星號（2026-10-26）；2026-11-05 使用者：按星星要能決定進哪一張 → 點開選單勾選，在任何一張裡就是 ★
            (typeof favMenuRows === 'function'
              ? '<span class="pfavw"><button class="pfav" id="pfav" title="加入自選清單（可選哪一張）">☆</button><div class="pfavm" id="pfavm" hidden></div></span>'
              : '')+'<button class="psfoldh" id="psfoldh" title="收起／展開右邊的清單">收合清單</button></div>'+
          '<div class="phbrand" aria-hidden="true"><i class="phbm"></i><span class="phbt"><b>藏鋒資本</b><em>GLACIER CAPITAL</em></span></div><i class="phsep"></i>'+
          '<button class="pclose" id="pclose" title="關閉">&#10005;</button>'+
        '</div>'+
        pinfo +
        // 瘦身隱藏股（2026-10-20）：說明為什麼它不在任何族群裡
        ((typeof BUNDLE !== 'undefined' && BUNDLE.hidden && BUNDLE.hidden[x.id])
          ? '<div class="pnote">未納入產業分類，不列入族群統計。參考分類：' +
            esc(BUNDLE.hidden[x.id][1] || '—') + (BUNDLE.hidden[x.id][2] ? '｜' + esc(BUNDLE.hidden[x.id][2]) : '') + '</div>'
          : '') +

        // 選股時機／企業價值／資金心理（2026-10-29 使用者：個股頁最上面先分類，不然太亂；2026-10-31 同事同事定三分頁與順序）。
        // 選股時機：選股條件歷史、產業輪動觀測、同業損益基期比較
        // 企業價值：藏鋒報告、券商報告、獲利預期、財報法說、企業重訊、歷史損益數據、同業損益基期比較
        // 資金心理：量價型態、買賣訊號、法人買賣、大戶持股、融資融券、主力分點
        // 沒選到的那一面不拿掉、只藏起來（.pvpane.off 仍佔版面寬度），K 線、圖表量寬度才不會變 0。
        '<div class="pvpane' + (pView() === 'time' ? '' : ' off') + '" data-pane="time">' +
          hist + '<div class="pgrp" data-nav="產業輪動觀測">' + rotHTML(id, x) + chH + '</div>' + peerHTML(id) +
        '</div>' +
        '<div class="pvpane' + (pView() === 'fund' ? '' : ' off') + '" data-pane="fund">' +
        // K 線（2026-10-25 本機試做）：只有 BUNDLE.kline 有 base 才畫（上線版不帶）
        ((typeof BUNDLE !== 'undefined' && BUNDLE.kline && BUNDLE.kline.base)
          // 手機（2026-10-30）：畫線／刻度／比較／均線收進「圖表設定」按鈕（電腦上這顆按鈕不顯示，設定照常攤開）
          // 2026-11-05 使用者設計稿：區塊＋圖示；畫線、吸附、匯出入那排放到標題右邊
          ? '<div class="psec fnsec" data-fk="kline"><div class="psech" data-nav="量價型態"><b class="fnt"><i class="fnico"></i>量價型態<button class="pkset" onclick="this.closest(&quot;.psec&quot;).classList.toggle(&quot;kopen&quot;)">⚙ 圖表設定</button></b>' +
              '<div class="ulbar" id="ulbar"></div></div><div class="ulhint" id="ulhint"></div><div class="ullist" id="ullist"></div>' +
              '<div class="pkma" id="pkma"></div><div class="pklg" id="pklg"></div><div class="pkbox" id="pkchart"><div class="pempty">K 線載入中…</div></div>' +
              helpBox([
                '<b>畫線</b>：按「畫線」，點第一點後線會跟著滑鼠，再點第二點定下來（可斜可平，要點在 K 棒範圍內；「水平線」點一下就畫好，之後按住線上下拖可以移動、點一下可以改數字）。<b>畫好的線點一下</b>（或點上面的線名）會跳出編輯框，可以直接改兩個端點的日期與價格或刪除。',
                '線段沒畫到今天的，系統順著同一個斜率延伸（虛線）來判斷今天。',
                '勾「磁鐵」時，點的位置靠近 K 棒的開高低收會自動吸過去。',
                '畫的線只有你自己看得到：登入官網會員時跟著帳號存，換電腦、換瀏覽器登入同一個帳號就看得到；沒登入時只存在這台瀏覽器。',
                '<b>工具</b>：「測量」在圖上點兩點，看漲跌幅、幾根 K 棒、幾天；「基準100」把畫面最左邊那一根當 100，看漲了幾 %；「比較」輸入代號或名稱（最多 5 檔）把別檔疊上來比報酬率，會自動切成基準100（這時均線先藏起來）。',
                '<b>刻度</b>：在右邊價格軸上的最新價（那個有顏色的框）按滑鼠右鍵，可以換成價格、百分比、基準100。',
                '<b>K 棒高度</b>：滑鼠放在右邊價格軸上滾輪；只改 K 棒高度，時間軸不動。拉高後在 K 棒區按住上下拖曳，可以把 K 棒拖回畫面；按右下角「⟲ 復原」回到剛打開的樣子。',
                '<b>「量」「乖」鈕</b>（標題列）：關掉就把成交量卡、季線乖離卡收起來，剩下的卡自動撐滿。',
                ((typeof HANDOVER !== 'undefined' && HANDOVER) ? null : '成交量下面四排色塊＝那天選股站選到的條件：綠＝強勢、金＝新高、紫＝三線開花、橘＝量大強漲。'),   // 對外版不提選股站
                '價格沒有還原權息，除權息日會有缺口。']) + '</div>'
          : '') +
        // 買賣訊號那段 2026-11-04 使用者刪除（sigHTML 留著不呼叫）
        // 2026-11-05 使用者設計稿：深藍標題列（日期切換在右邊）→ 四格摘要 → 法人動向與結構 → 法人買賣超趨勢
        '<div class="psec fnsec pinst" data-fk="inst">'+
          '<div class="psech pinsth" data-nav="法人買賣"><b class="fnt"><i class="fnico"></i>法人買賣</b>'+
            '<span class="pinstu" title="法人買賣這一區的單位">' + [['y', '億'], ['z', '張']].map(function(o){ return '<button data-instu="' + o[0] + '"' + (instU() === o[0] ? ' class="on"' : '') + '>' + o[1] + '</button>'; }).join('') + '</span>'+
            '<span class="pdate">'+
              '<button class="pnav" id="pnext" title="後一個交易日（較新）">&#9664;</button>'+
              esc(ctx.date)+'　日更'+
              '<button class="pnav" id="pprev" title="前一個交易日（較舊）">&#9654;</button>'+
            '</span></div>'+
          instSum + instStruct + (flowBox ? '<div class="pisub"><div class="pisubh"><i class="pisico"></i>法人買賣超趨勢</div>' + flowBox + '</div>' : '') +
        '</div>'+
        '<div class="psec fnsec" data-fk="tdcc">'+
          '<div class="psech" data-nav="大戶持股"><b class="fnt"><i class="fnico"></i>大戶持股</b><span>'+(tdate ? esc(tdate)+'　週更' : '無資料')+'</span></div>'+
          mid+
        '</div>'+
        marg+
        // 網頁版分點資料還在背景下載（2026-11-04）：先放一個「載入中」，下載完 template 會重開這一頁
        (brHTML || (window.BR_PENDING ? '<div class="psec pbrwait" data-brid="' + esc(id) + '"><div class="psech">主力分點<span>載入中…</span></div></div>' : ''))+
        zph +                                                // 條件符合紀錄（2026-12-05 使用者）
        stockNewsHTML(id) +                                  // 個股新聞（2026-11-02 使用者：放資金心理）
        '</div>' +
        // 基本面（2026-11-02 使用者）：月營收 → 季營收 → 利潤率 → 費用率 → EPS，原本在企業價值「歷史損益數據」那段
        '<div class="pvpane' + (pView() === 'basic' ? '' : ' off') + '" data-pane="basic">' +
          // 2026-11-10 使用者：分三組，跳轉列左邊的選單切換（獲利能力／現金流量／財務體質），一次只顯示一組
          // 2026-12-07 使用者：配股配息從資金心理搬到基本資訊的「獲利能力」最後面
          ((revCard + mgHTML + oxHTML + finHTML) ? fnGrpHTML([['獲利能力', revCard + mgHTML + oxHTML + finHTML + roeHTML + divHTML(id)], ['現金流量', ocfHTML + ocnHTML + cpxHTML], ['財務體質', stHTML + drHTML + clbHTML]]) : '<div class="pempty">這一檔還沒有基本資訊。</div>') +
        '</div>' +
        '<div class="pvpane' + (pView() === 'val' ? '' : ' off') + '" data-pane="val">' +
          // 2026-10-29 使用者選「先觀點再事實」，2026-10-31 同事同事定順序；2026-11-02 損益數字搬到基本面
          ((repHTML + bkHTML + fcHTML + talkHTML + newsHTML(id)) || '<div class="pempty">這一檔還沒有企業價值資料。</div>') +   // 同業損益基期比較 2026-11-06 使用者從企業價值拿掉（選股時機那份留著）
        '</div>' +
        // 個股筆記（2026-11-03 使用者：放在資金心理後面，跟著帳號存）
        '<div class="pvpane' + (pView() === 'note' ? '' : ' off') + '" data-pane="note">' + noteHTML() + '</div>' +
        // 2026-11-10 使用者：資料來源統一放在頁面最下面
        '<div class="psrcall"><b>資料來源</b>公開資訊觀測站（每月營業收入、綜合損益表／資產負債表／現金流量表彙總表、財務報告 XBRL、重大訊息、法說會）、' +
          '證交所、櫃買中心（股價、三大法人、融資融券）、集保結算所（股權分散）、期交所</div>' +
      '</div>' + (sdOK() ? sdHTML(id) : '') + '</div></div>';

    document.body.style.overflow = 'hidden';
    document.getElementById('pclose').onclick = close;
    var pfv = document.getElementById('pfav'), pfm = document.getElementById('pfavm');
    if (pfv && pfm){
      var favPaint = function(){
        var R = favMenuRows(x.id), inN = R.filter(function(r){ return r.on; }).map(function(r){ return r.n; });
        pfv.classList.toggle('on', inN.length > 0); pfv.textContent = inN.length ? '★' : '☆';
        pfv.title = inN.length ? '已在「' + inN.join('、') + '」（點開可改）' : '加入自選清單（可選哪一張）';
        pfm.innerHTML = '<div class="pfavmh">加入自選清單</div>' + R.map(function(r){
          return '<label><input type="checkbox" data-fk="' + r.k + '"' + (r.on ? ' checked' : '') + '>' + esc(r.n) + '</label>';
        }).join('') +
          // 2026-11-05 使用者：這裡也能直接新增一張清單，建好就把這檔放進去
          (typeof favStore === 'function' && favStore().lists.length < (typeof FAV_MAX === 'number' ? FAV_MAX : 10) ? '<button class="pfavnew" type="button">＋ 新增自選清單</button>' : '');
        [].forEach.call(pfm.querySelectorAll('[data-fk]'), function(c){
          c.onchange = function(){ var k = c.getAttribute('data-fk'); favToggleIn(x.id, k === 'pk' ? 'pk' : +k); favPaint(); };
        });
        var nb = pfm.querySelector('.pfavnew');
        if (nb) nb.onclick = function(){
          var o = favStore(), n0 = '清單 ' + (o.lists.length + 1), nm = window.prompt('新清單的名稱', n0);
          if (nm == null) return;
          nm = nm.trim().slice(0, 20) || n0;
          o.lists.push({n: nm, ids: [x.id]});
          favPut(o);
          if (typeof view !== 'undefined' && view === 'fav' && typeof renderFav === 'function') renderFav();
          favPaint();
        };
      };
      favPaint();
      pfv.onclick = function(ev){ ev.stopPropagation(); pfm.hidden = !pfm.hidden; if (!pfm.hidden) favPaint(); };
      pfm.onclick = function(ev){ ev.stopPropagation(); };
      document.getElementById('pcard').addEventListener('click', function(){ pfm.hidden = true; });
    }

    // 範圍按鈕：只重畫「每日資金」那一區，不動整個面板，
    // 這樣捲動位置與其他區塊的狀態都不會被重置。
    bindFlowBtns();

    bindHover();
    bindReports();
    bindPeer(id);
    bindRevYearly();
    bindHC();
    bindTdZoom();
    pNav();
    sdBind(id);
    noteBind(id);
    if (typeof BUNDLE !== 'undefined' && BUNDLE.kline && BUNDLE.kline.base) kShow(id);
    // 跳到指定段落：K 線是非同步畫的，畫完上面高度會變，晚一點再對一次（使用者已經自己捲了就不動）
    if (jump && !/^(basic|time|val|fund|note)$/.test(jump)){
      // 2026-11-06 使用者：剛打開就點上面的跳轉鈕，過一下又被拉回原本那段（1.6 秒那次沒管使用者有沒有動）→ 點過跳轉鈕或自己捲過就不再對
      var bg0 = document.getElementById('pbg'), seq = ++_pjSeq, yJ;
      // 2026-11-16：第一次開個股頁 K 線畫得比較慢，瀏覽器的捲動錨點會自己改 scrollTop，被當成使用者捲過就不再對 → 關掉錨點、多對一次
      if (bg0) bg0.style.overflowAnchor = 'none';
      pJump(jump); yJ = bg0 ? bg0.scrollTop : 0;
      var again = function(){ var b = document.getElementById('pbg'); if (b !== bg0 || _pjSeq !== seq || Math.abs(b.scrollTop - yJ) > 2) return; pJump(jump); yJ = b.scrollTop; };
      setTimeout(again, 700);
      setTimeout(again, 1600);   // K 線、分點這些晚一點才畫好，畫完頁面變長再對一次
      setTimeout(again, 2800);
    }
    // 歷史預估修正（2026-11-06）：切項目、展開／收合某一天、全部展開、查看更多——都只重畫這一塊
    var fcb = document.getElementById('fcrv');
    if (fcb) fcb.onclick = function(e){
      var b = e.target.closest && e.target.closest('[data-fcp],[data-fcs],[data-fcf],[data-fco],[data-fcall],[data-fcmore]');
      if (!b || !_fc) return;
      if (b.hasAttribute('data-fcs')){ _fc.sel = +b.getAttribute('data-fcs'); }
      else if (b.hasAttribute('data-fcf')){ _fc.f = b.getAttribute('data-fcf'); _fc.sel = 0; _fc.pk = null; }
      else if (b.hasAttribute('data-fco')){ var k = +b.getAttribute('data-fco'); if (_fc.open[k]) delete _fc.open[k]; else _fc.open[k] = 1; }
      else if (b.hasAttribute('data-fcall')){ var L = fcRows(), all = L.every(function(x, k){ return _fc.open[k]; }); _fc.open = {}; if (!all) L.forEach(function(x, k){ _fc.open[k] = 1; }); }
      else _fc.n += 8;   // 方塊一次多 8 個
      fcb.innerHTML = fcListHTML();
    };
    var bkm = document.getElementById('pbkmore');
    if (bkm) bkm.onclick = function(){
      [].forEach.call(document.querySelectorAll('#pmodal [data-bkold]'), function(e){ e.style.display = ''; });
      bkm.parentNode.removeChild(bkm);
    };

    // 面板內切換日期：不關面板、停在同一檔股票，方便逐日看同一檔的變化
    var di = (ctx.dates || []).indexOf(ctx.date);
    var pv = document.getElementById('pprev'), nx = document.getElementById('pnext');
    if (pv && nx){
      pv.disabled = (di <= 0);
      nx.disabled = (di < 0 || di >= (ctx.dates || []).length - 1);
      // 2026-11-07 使用者：換日期不要跳走 → 記住按的是哪一區（法人買賣），重畫後停回同一個位置
      pv.onclick = function(e){ e.stopPropagation(); window._goNav = '法人買賣'; if (di > 0) ctx.goDate(ctx.dates[di-1], id); };
      // 條件符合紀錄：點組名切換顯示（記組名）、重畫，停回這一區
      [].forEach.call(document.querySelectorAll('#pmodal [data-zphs]'), function(b){
        b.onclick = function(e){ e.stopPropagation(); var k = +b.getAttribute('data-zphs'), on = (window._zphOn || []).slice(), nm = window._zphNames || [];
          on[k] = !on[k];
          try { localStorage.setItem('glacier_zph_sel', JSON.stringify(nm.filter(function(x, i){ return on[i]; }))); } catch (e2) {}
          window._goNav = '條件符合紀錄'; ctx.goDate(ctx.date, id); };
      });
      // 億｜張 切換：記住、重畫，停回法人買賣這一區
      [].forEach.call(document.querySelectorAll('#pmodal [data-instu]'), function(b){
        b.onclick = function(e){ e.stopPropagation(); var u = b.getAttribute('data-instu'); if (u === instU()) return;
          try { localStorage.setItem('glacier_instu', u); } catch (e2) {}
          window._goNav = '法人買賣'; ctx.goDate(ctx.date, id); };
      });
      nx.onclick = function(e){ e.stopPropagation(); window._goNav = '法人買賣';
        if (di >= 0 && di < ctx.dates.length-1) ctx.goDate(ctx.dates[di+1], id); };
    }
    document.getElementById('pbg').onclick = function(e){ if (e.target.id === 'pbg') close(); };
    Array.prototype.forEach.call(document.querySelectorAll('.phist tbody tr[data-d]'), function(tr){
      tr.onclick = function(){
        var dt = tr.getAttribute('data-d');
        if (dt !== ctx.date && ctx.goDate) ctx.goDate(dt, id);   // 切日期並保持面板開著
      };
    });
  }


  // ── 美股個股頁（2026-12-07 使用者：格式完全照台股個股頁，沒有的東西先拿掉）──
  // 標題列、所屬產業、分頁、跳轉列、量價型態（同一套 K 線）都跟台股一樣；
  // 美股沒有法人、大戶、融資、新聞：「資金心理」只有量價型態、同子產業公司（漲跌幅表現 2026-12-07 使用者拿掉，台股沒有）；
  // 「基本資訊」用 SEC 財報（usfin.py → BUNDLE.usobs.fin），跟台股共用 finParts。
  // 資料：BUNDLE.usobs（產業觀測同一份），成交量單位千股。
  function kU(){ return _US ? '千股' : '張'; }
  function kNm(id){
    if (_US) return ((typeof BUNDLE !== 'undefined' && BUNDLE.usobs && BUNDLE.usobs.nm) || {})[id] || '';
    return stockName(id);
  }
  function usPeerIds(id){
    var U = BUNDLE.usobs, g = U.ind[id] || '其他';
    return Object.keys(U.s).filter(function(x){ return (U.ind[x] || '其他') === g; });
  }
  function usPeerSec(id){ return BUNDLE.usobs.ind[id] || '其他'; }
  function usPeerZ(id){
    var U = BUNDLE.usobs, i = usIdx();
    return {stocks: usPeerIds(id).map(function(x){ return {id: x, name: U.nm[x] || x, chg: usRet(U.s[x][3], i, 1)}; })};
  }
  function openUS(sym){
    var U = typeof BUNDLE !== 'undefined' && BUNDLE.usobs;
    if (!U || !U.s[sym]) return;
    _US = true;
    _pvOv = null;
    if (kMode === 'T') kMode = 'D';
    _pw = plotW();
    _hc = [];
    window._phId = null;
    var S = U.s[sym], i = usIdx(), c = S[3], d = U.d, ind = U.ind[sym] || '', sec = US_SECN[U.sec[sym]] || '';
    // K 線資料：照 kline.py 的格式 [日期, 開, 高, 低, 收, 量] 放進 KD，量價型態直接共用
    var rows = [];
    for (var k = 0; k <= i; k++) if (c[k] != null && S[0][k] != null) rows.push([d[k], S[0][k], S[1][k], S[2][k], c[k], S[4][k] || 0]);
    window.KD = window.KD || {};
    KD[sym] = rows;
    var r1 = usRet(c, i, 1);
    var headPx = '<span class="phpx"><i>收盤價</i>' + uspPx(c[i]) + '</span>' +
      (r1 == null ? '' : '<span class="phchg ' + sgn(r1) + '"><i>今日漲跌</i>' + n(r1, 2) + '%</span>');
    var IC_SUP = '<svg viewBox="0 0 16 16" class="pico"><path d="M8 2 14 5 8 8 2 5Z M2 8 8 11 14 8 M2 11 8 14 14 11"/></svg>';
    var IC_SUB = '<svg viewBox="0 0 16 16" class="pico"><rect x="2" y="3" width="12" height="8" rx="1.2"/><path d="M6 14h4M8 11v3"/></svg>';
    var chips = (sec ? '<span class="pchip psecx">' + IC_SUP + esc(sec) + '</span>' : '') +
      '<span class="pchip psecx" title="' + esc((U.ind0 || {})[sym] || '') + '">' + IC_SUB + esc(ind || '未分類') + '</span>';
    var ixs = US_IXN.filter(function(x){ return (U.mb[sym] || '').indexOf(x[0]) >= 0; }).map(function(x){ return '<span class="uspix">' + x[1] + '</span>'; }).join('');
    var pinfo = '<div class="pinfo" id="pinfo"><span class="pilab">所屬產業</span>' + chips + (ixs ? '<i class="pisep"></i>' + ixs : '') + '</div>';

    // 基本資訊（2026-12-07 使用者：SEC 財報，照台股分三組）；沒有財報的公司（例：用 IFRS 的外國公司）只有資金心理
    var FP = finParts(sym, {}, '', '', '');
    var hasFin = !!(FP.revCard + FP.mgHTML + FP.oxHTML + FP.finHTML);
    var basic = hasFin ? fnGrpHTML([['獲利能力', FP.revCard + FP.mgHTML + FP.oxHTML + FP.finHTML + FP.roeHTML], ['現金流量', FP.ocfHTML + FP.ocnHTML + FP.cpxHTML], ['財務體質', FP.stHTML + FP.drHTML + FP.clbHTML]]) : '';
    var pv = hasFin && pView() === 'basic' ? 'basic' : 'fund';
    _pvOv = pv;
    var peers = usPeerIds(sym);
    var pc = function(v){ return '<td class="' + sgn(v) + '">' + (v == null ? '—' : n(v, 2) + '%') + '</td>'; };
    var pr = peers.map(function(x){ var cc = U.s[x][3]; return {id: x, nm: U.nm[x] || x, c: cc[i], r1: usRet(cc, i, 1), r5: usRet(cc, i, 5), r20: usRet(cc, i, 20), ry: usYtd(cc, i)}; })
      .sort(function(x, y){ return (y.r20 == null ? -1e9 : y.r20) - (x.r20 == null ? -1e9 : x.r20); });
    var ptb = '<table class="pbr pctb usptb uspeer"><thead><tr><th class="l">代號</th><th class="l">公司</th><th>收盤</th><th>當日</th><th>5日</th><th>20日</th><th>年初至今</th></tr></thead><tbody>' +
      pr.map(function(x){ return '<tr' + (x.id === sym ? ' class="on"' : ' data-usp="' + esc(x.id) + '"') + '><td class="l"><b>' + esc(x.id) + '</b></td><td class="l">' + esc(x.nm) + '</td><td>' + uspPx(x.c) + '</td>' + pc(x.r1) + pc(x.r5) + pc(x.r20) + pc(x.ry) + '</tr>'; }).join('') + '</tbody></table>';

    document.getElementById('pmodal').innerHTML =
      '<div class="pbg" id="pbg"><div class="pcard pus" id="pcard">' +
        '<div class="phead"><div class="phl"><i class="phbar"></i><span class="pcode">' + esc(sym) + '</span> <span class="pname">' + esc(U.nm[sym] || '') + '</span>' + headPx + '</div>' +
          '<div class="phbrand" aria-hidden="true"><i class="phbm"></i><span class="phbt"><b>藏鋒資本</b><em>GLACIER CAPITAL</em></span></div><i class="phsep"></i>' +
          '<button class="pclose" id="pclose" title="關閉">&#10005;</button></div>' +
        pinfo +
        (hasFin ? '<div class="pvpane' + (pv === 'basic' ? '' : ' off') + '" data-pane="basic">' + basic + '</div>' : '') +
        '<div class="pvpane' + (pv === 'fund' ? '' : ' off') + '" data-pane="fund">' +
          '<div class="psec fnsec" data-fk="kline"><div class="psech" data-nav="量價型態"><b class="fnt"><i class="fnico"></i>量價型態<button class="pkset" onclick="this.closest(&quot;.psec&quot;).classList.toggle(&quot;kopen&quot;)">⚙ 圖表設定</button></b>' +
            '<div class="ulbar" id="ulbar"></div></div><div class="ulhint" id="ulhint"></div><div class="ullist" id="ullist"></div>' +
            '<div class="pkma" id="pkma"></div><div class="pklg" id="pklg"></div><div class="pkbox" id="pkchart"><div class="pempty">K 線載入中…</div></div>' +
            helpBox([
              '<b>畫線</b>：按「畫線」，點第一點後線會跟著滑鼠，再點第二點定下來；「水平線」點一下就畫好。<b>畫好的線點一下</b>可以改端點或刪除。',
              '勾「磁鐵」時，點的位置靠近 K 棒的開高低收會自動吸過去。',
              '<b>工具</b>：「測量」在圖上點兩點，看漲跌幅、幾根 K 棒、幾天；「基準100」把畫面最左邊那一根當 100，看漲了幾 %。',
              '<b>K 棒高度</b>：滑鼠放在右邊價格軸上滾輪；按右下角「⟲ 復原」回到剛打開的樣子。',
              '成交量單位是千股；日期是美國交易日。']) + '</div>' +
          '<div class="psec fnsec" data-fk="uspeer"><div class="psech" data-nav="同子產業公司"><b class="fnt"><i class="fnico"></i>同子產業公司</b><span>' + esc(ind || '未分類') + '・' + peers.length + ' 檔（依 20 日漲跌排序）</span></div>' +
            '<div class="dvtw">' + ptb + '</div></div>' +
        '</div>' +
        '<div class="psrcall"><b>資料來源</b>美國證管會 SEC EDGAR（10-Q 季報、10-K 年報）、美股日線資料庫（股價、成交量、產業分類）、State Street（道瓊 DIA 持股）、維基百科（標普 500 成分股）、Nasdaq（那斯達克 100、費半成分股）</div>' +
      '</div></div>';
    document.body.style.overflow = 'hidden';
    document.getElementById('pclose').onclick = close;
    var bg = document.getElementById('pbg');
    bg.onclick = function(e){
      if (e.target.id === 'pbg'){ close(); return; }
      var t = e.target.closest && e.target.closest('[data-usp]');
      if (t){ openUS(t.getAttribute('data-usp')); bg.scrollTo({top: 0}); }
    };
    bindHover();
    bindHC();
    pNav();
    kShow(sym);
  }

  // ── K 線（2026-10-25 本機試做）──
  // 使用者：「我想要看你的頸線，這樣就不用特別跑出去其他頁面」。
  // 資料：output/k/<代號>.js（kline.py），用 <script> 載（file:// 也能用）；圖：lightweight-charts 4.1.3（第一次用才從 CDN 載）。
  var KLIB = 'https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js';
  // 個股頁標題的即時報價（2026-11-04）：盤中、看的是最新一天時才用；盯盤股走 RT.q、其他走全市場掃描（template elOne）
  function phLiveQ(id){
    // rtView：停在「今天」那一格才用即時（2026-11-05）。同日使用者：收盤後、晚上收盤資料進來前也要是今天（11/05）的價格 → 盤中或手上有今天的報價就用
    if (typeof rtView !== 'function' || !rtView() || typeof elOne !== 'function' || !((typeof rtMarket === 'function' && rtMarket()) || (typeof rtHasToday === 'function' && rtHasToday()))) return null;
    var q = elOne(id);
    return q && q.p != null && q.chg != null ? q : null;
  }
  setInterval(function(){
    var v = document.getElementById('phpxv'), c = document.getElementById('phchgv'), box = document.getElementById('phchg');
    if (!v || !c || !window._phId) return;
    var q = phLiveQ(window._phId);
    if (!q) return;
    v.textContent = q.p; c.textContent = n(q.chg, 2) + '%';
    box.className = 'phchg ' + sgn(q.chg);
  }, 5000);
  var _kq = null, _kChart = null, _kRO = null;
  var KMA_COL = ['#e8a33d', '#2563a8', '#8e5bd0'];
  // 2026-11-04 使用者：前三條預設 8／21／55（仍預設不開）；記憶再換一次名字，舊的 5／20／60 不沿用
  // 2026-11-06 使用者：第四條 120 拿掉（不開也不顯示），只留 8／21／55；之前記的四條取前三條（開關、天數照舊）
  var KMA_DEF = function(){ return [{n: 8, on: false}, {n: 21, on: false}, {n: 55, on: false}]; };
  var kMA = (function(){
    try { var v = JSON.parse(localStorage.getItem('glacier_kma3') || 'null'); if (v && v.length >= 3) return v.slice(0, 3); } catch (e) {}
    return KMA_DEF();
  })();
  function kSaveMA(){ try { localStorage.setItem('glacier_kma3', JSON.stringify(kMA)); } catch (e) {} }
  function kLib(cb, fail){
    if (window.LightweightCharts) return cb();
    if (_kq){ _kq.push([cb, fail]); return; }
    _kq = [[cb, fail]];
    var s = document.createElement('script');
    s.src = KLIB;
    s.onload = function(){ var q = _kq; _kq = null; q.forEach(function(f){ f[0](); }); };
    s.onerror = function(){ var q = _kq; _kq = null; q.forEach(function(f){ f[1]('K 線元件載入失敗（要連網路）'); }); };
    document.head.appendChild(s);
  }
  // 2026-11-22 使用者：比較也能打名稱。回傳符合的 [[代號, 名稱]]：代號相同 > 名稱相同 > 名稱開頭 > 名稱包含
  var _cmpIdx = null;
  function cmpFind(v, exact){   // exact：只認名稱相同，可以少打 -KY、-創 字尾（整理舊名單用，不能猜）
    var norm = function(t){ return String(t || '').toUpperCase().replace(/臺/g, '台').replace(/[\s*＊]/g, ''); };
    if (!_cmpIdx){
      var o = {}, hb = BUNDLE.hidden || {};
      Object.keys(hb).forEach(function(i){ o[i] = hb[i][0]; });
      BUNDLE.dates.forEach(function(d){ var st = (BUNDLE.days[d] || {}).stocks || {}; Object.keys(st).forEach(function(i){ if (st[i] && st[i][0]) o[i] = st[i][0]; }); });
      _cmpIdx = Object.keys(o).map(function(i){ return [i, String(o[i]), norm(o[i])]; });
    }
    var q = norm(v);
    if (!q) return [];
    if (/^([0-9]{4,6}[A-Z]?|TAIEX|TPEX|TXF)$/.test(q)) return [[q, '']];   // 三個指數代號也放行（有沒有日K 由 kData 判斷）
    var tests = [function(n){ return n === q; }, function(n){ return n.replace(/-(KY|創)$/, '') === q; }, function(n){ return n.indexOf(q) === 0; }, function(n){ return n.indexOf(q) >= 0; }];
    for (var i = 0; i < (exact ? 2 : tests.length); i++){
      var hit = _cmpIdx.filter(function(x){ return tests[i](x[2]); });
      if (hit.length) return hit;
    }
    return [];
  }
  // 以前打名稱會原樣存成代號（有名牌、沒有線）：名稱完全相同且只有一檔才換成代號，隱藏狀態跟著換；認不出來的原樣留著，不替使用者刪
  function cmpFixSaved(){
    var out = [], hide = kCmpHide.slice(), changed = false;
    kCmp.forEach(function(c){
      var f = cmpFind(c, true), to = f.length === 1 ? f[0][0] : c;
      if (to !== c){
        changed = true;
        var h = hide.indexOf(c);
        if (h >= 0){ hide.splice(h, 1); if (kCmp.indexOf(to) < 0 && hide.indexOf(to) < 0) hide.push(to); }
      }
      if (out.indexOf(to) < 0) out.push(to);
    });
    if (!changed) return;
    kCmp = out; kCmpHide = hide;
    kSaveCmp(); kSaveHide();
  }
  function kData(id, cb){
    window.KD = window.KD || {};
    if (KD[id]) return cb(KD[id]);
    var s = document.createElement('script');
    s.src = BUNDLE.kline.base + encodeURIComponent(id) + '.js';
    s.onload = function(){ cb(KD[id] || null); };
    s.onerror = function(){ cb(null); };
    document.head.appendChild(s);
  }
  function kShow(id){
    // 2026-11-06 使用者：每次打開都從「價格」刻度開始（百分比／基準100 只在這次看的時候有效，不帶到下一次）
    kScale = 'price';
    if (_kRO){ _kRO.disconnect(); _kRO = null; }
    if (_kChart){ try { _kChart.remove(); } catch (e) {} _kChart = null; }
    kVolKill();
    var box = document.getElementById('pkchart');
    if (box) kFsBtn(box);
    var msg = function(t){ var b = document.getElementById('pkchart'); if (b) b.innerHTML = '<div class="pempty">' + t + '</div>'; };
    kData(id, function(rows){
      if (!rows || rows.length < 5) return msg('這一檔沒有日K資料。');
      kLib(function(){
        if (document.getElementById('pkchart') !== box) return;   // 等待期間面板換了股票
        kDraw(box, rows, id);
      }, msg);
    });
  }
  // 日K／週K、K棒拉高倍數（2026-10-25 使用者：價格在小區間時 K 棒太扁，要能調；也要能看週K）
  var kMode = (function(){ try { var m = localStorage.getItem('glacier_kmode'); return m === 'W' || m === 'M' ? m : 'D'; } catch (e) { return 'D'; } })();
  // 測量／基準100／報酬率比較（2026-10-26 使用者：畫圖常用的幾個工具）
  // 2026-10-27 使用者錄影示範 TradingView：比較加進來後價格軸用「百分比」（最左邊那根＝0%），可切基準100；比較線可隱藏／移除
  var _kMeasOn = false;
  var kTriOn = true;   // 三盤訊號開關（2026-11-04），預設開，記在這台瀏覽器
  // 均量線（2026-11-06 使用者）：摘要卡中間「近 N 日均量」的 N 可以改，量的圖上畫同一條均量線，可以開關；記在這台電腦
  var kVma = (function(){ try { var o = JSON.parse(localStorage.getItem('glacier_kvma') || 'null'); if (o && o.n >= 2) return {n: Math.min(240, Math.round(o.n)), on: o.on !== false}; } catch (e) {} return {n: 20, on: true}; })();
  var kPickOn = (function(){ try { return localStorage.getItem('glacier_kpick') !== '0'; } catch (e) { return true; } })();   // 交接版：量價型態不含選股條件色帶   // 選股條件色帶開關（2026-11-06 使用者，同三盤）
  try { kTriOn = localStorage.getItem('glacier_ktri') !== '0'; } catch (e) {}
  var kScale = (function(){ try { var v = localStorage.getItem('glacier_kscale'); return v === 'pct' || v === 'idx' ? v : 'price'; } catch (e) { return 'price'; } })();
  // 2026-12-23 Eddie（4f139989、490e2da1、f7980884）：量價型態下面的色帶＝選一組「我的條件」，裡面每個條件組（沒分組就每個指標）過去每天有沒有符合；
  // 深色＝當日新進（前一個交易日不符合），淺色＝持續符合。上面工具列「我的條件」可開關，旁邊下拉選哪一組
  var _kzpC = null;
  function kZpLi(){ var v = -1; try { v = parseInt(localStorage.getItem('glacier_kzp_l'), 10); } catch (e) {} return isNaN(v) ? -1 : v; }
  function kZpBand(id){
    // 2026-12-24 使用者：量價型態下面的條件色帶是禁忌內容，只有使用者本人的帳號看得到（FEAT_OK＝名單明確列出的那一個帳號；問不到身分一律不顯示）
    if (typeof FEAT_OK !== 'undefined' && !FEAT_OK && !(typeof ZPB_OK !== 'undefined' && ZPB_OK) && !(typeof US_OK !== 'undefined' && US_OK)) return null;   // 2026-12-26 使用者：美股名單（US_SHOW）三人也開放
    if (!(typeof HANDOVER !== 'undefined' && HANDOVER) || !ctx.zpBand || !ctx.zpLists) return null;
    var names = []; try { names = ctx.zpLists(); } catch (e) { return null; }
    if (!names.length) return null;
    var li = kZpLi(), ck = id + '|' + li + '|' + (typeof ZP2 !== 'undefined' && ZP2.mine ? JSON.stringify(ZP2.mine.lists) : ''), B = null;
    if (_kzpC && _kzpC.k === ck) B = _kzpC.v;
    else { try { B = ctx.zpBand(id, li); } catch (e) { B = null; } if (B && !B.wait) _kzpC = {k: ck, v: B}; }   // 逐日重算很重，同一檔同一組條件只算一次
    if (!B || B.wait) B = {li: li >= 0 && li < names.length ? li : 0, rows: []};
    return {names: names, li: B.li, rows: B.rows.slice(0, 8), dates: B.dates || null, wait: !!B.wait};
  }
  function kSaveScale(){ try { localStorage.setItem('glacier_kscale', kScale); } catch (e) {} }
  var kCmpHide = (function(){ try { var v = JSON.parse(localStorage.getItem('glacier_kcmphide') || '[]'); return Array.isArray(v) ? v : []; } catch (e) { return []; } })();
  function kSaveHide(){ try { localStorage.setItem('glacier_kcmphide', JSON.stringify(kCmpHide)); } catch (e) {} }
  var kCmp = (function(){ try { var v = JSON.parse(localStorage.getItem('glacier_kcmp') || '[]'); return Array.isArray(v) ? v : []; } catch (e) { return []; } })();
  function kSaveCmp(){ try { localStorage.setItem('glacier_kcmp', JSON.stringify(kCmp)); } catch (e) {} }
  var KCMP_COL = ['#2563a8', '#8e5bd0', '#e8a33d', '#3cb371', '#d14a8b'];
  // 比大盤（2026-11-06 使用者）：上市股比加權、上櫃股比櫃買（KDM＝kline.py 記的市場別，沒記到當上市）。
  // 同日稍晚改成跳出比較圖視窗（同產業輪動，template 的 cmpOpenStock），不再疊在 K 線上
  var kZoom = 1, kPan = 0;     // kPan：K 棒拉高後上下拖曳的價格位移（2026-10-25 使用者：拉高後要能把 K 棒拖回畫面）
  // monthly＝true 合成月K（2026-11-05 使用者設計稿：日K／週K／月K／分時）：同一個月的日K 併成一根，第 7 欄＝這根最後一天
  function kWeekly(rows, monthly){
    var out = [], key = null;
    rows.forEach(function(r){
      var dt = new Date(r[0] + 'T00:00:00Z'), dw = (dt.getUTCDay() + 6) % 7;     // 週一＝0
      var k = monthly ? r[0].slice(0, 7) : new Date(dt.getTime() - dw * 864e5).toISOString().slice(0, 10);
      if (k !== key){ out.push([r[0], r[1], r[2], r[3], r[4], r[5], r[0]]); key = k; return; }
      var w = out[out.length - 1];
      w[2] = Math.max(w[2], r[2]); w[3] = Math.min(w[3], r[3]); w[4] = r[4]; w[5] += r[5]; w[6] = r[0];
    });
    return out;
  }
  // ── 價、量分成上下兩張圖（2026-11-03 使用者：價格跟量雖然分開，右邊的軸也要獨立）──
  // lightweight-charts 4 一張圖只有一條右軸，所以量另外開一張圖放在 K 線正下方（#pkvol），兩張的左右捲動／縮放、十字線互相同步；
  // 右軸寬度固定（KAXW），上下兩張的時間才對得齊。上面那張不畫時間軸，時間看下面那張。
  var _kVol = null, KAXW = 76, KTOP = 0.62, KH0 = 560;   // KTOP：整體高度裡價格那張佔幾成（2026-11-04 0.72→0.66：下面的條件色帶要大一點）；KH0＝一般畫面的總高（2026-11-06 使用者：開選股條件會把量壓扁 → 440→560、KTOP 0.66→0.62）

  // 量價型態優化（2026-12-07 使用者 8 項）：
  // 價量分隔線可上下拖（比例記在這台瀏覽器）；畫面大小一變（視窗、瀏覽器縮放比例、全螢幕）就重排高度；
  // 全螢幕鈕改成標題「量價型態」後面的圖示，K 線圖上點兩下也能切換。
  // 成交量隱藏（2026-12-26 Eddie d5cbe5db）：工具列「成交量」勾選，記在這台瀏覽器；隱藏時價格圖吃滿高度、時間軸改畫在價格圖下面
  function kVOff(){ try { return localStorage.getItem('glacier_kvoff') === '1'; } catch (e) { return false; } }
  // 2026-12-26 Duke：「乖」＝季線乖離卡顯示／隱藏（記在瀏覽器）；「量」＝成交量卡＋成交量圖。卡片收起時卡裡的均量、均線設定跟著收起
  function kBOff(){ try { return localStorage.getItem('glacier_kboff') === '1'; } catch (e) { return false; } }
  function kSumCls(){ return (kVOff() ? ' vh' : '') + (kBOff() ? ' bh' : ''); }
  function kSumApply(){ var g = document.querySelector('#pklg .pklg3'); if (g){ g.classList.toggle('vh', kVOff()); g.classList.toggle('bh', kBOff()); } }
  function kTop(){ try { var v = +localStorage.getItem('glacier_ktop'); if (v >= 0.3 && v <= 0.85) return v; } catch (e) {} return KTOP; }
  var _kRelay = null;
  function kRelayAll(){ if (_kRelay && document.getElementById('pkchart')) _kRelay(); }
  // 圖的總高：一般畫面＝整段量價型態（含下面的成交量、圖例）剛好放進視窗；全螢幕＝吃滿螢幕
  // 價格圖左下角的品牌標示（2026-12-15 使用者）：價格軸下方已留空白帶，K 棒不會壓到；box 被清掉重畫時補回
  function kBrand(box){ if (box && !box.querySelector('.pkbrand')) box.insertAdjacentHTML('beforeend', '<div class="phbrand pkbrand" aria-hidden="true"><i class="phbm"></i><span class="phbt"><b>藏鋒資本</b><em>GLACIER CAPITAL</em></span></div>'); }
  // 2026-12-23 使用者（只限名單內、寬螢幕）：量價型態的工具位子重排——分時／日K／週K／月K 進深藍標題列；趨勢線、水平線、測量、磁鐵、清除 變成圖左邊的直排工具列；
  // 「時機」下拉、「三盤」勾選搬到圖下面的圖例列；原本那排工具列就空了，整排拿掉
  function sdKeepMx(lg){ var h = document.getElementById('pkmx'); if (h && lg){ [].forEach.call(lg.querySelectorAll('.pkxval'), function(x){ x.parentNode.removeChild(x); }); [].forEach.call(lg.querySelectorAll('.pkxv, .pkxm'), function(x){ h.appendChild(x); }); } }
  function sdPlaceMx(lg){
    // 2026-12-23 使用者：均線／均量的「設定」跟「數值」合成一個——勾選、天數、算出來的數值在同一顆膠囊裡，不再設定一排、數值另一排
    var h = document.getElementById('pkmx'); if (!h || !lg) return;
    var cs = lg.querySelectorAll('.pkc'), v = h.querySelector('.pkxv'), m = h.querySelector('.pkxm');
    var p2 = cs[1] && cs[1].querySelector('.pkcs'), p3 = cs[2] && cs[2].querySelector('.pkcs');
    if (v && p2){
      var vi = p2.querySelector('.pklgi'), vb = vi && vi.querySelector('b'), vw = v.querySelector('.pkvmw');
      if (vw && vb){ var q = document.createElement('b'); q.className = 'pkxval'; q.textContent = vb.textContent; vw.appendChild(q); }
      if (vi) p2.removeChild(vi);
      p2.insertBefore(v, p2.firstChild);
    }
    if (m && p3){
      var vals = [].map.call(p3.querySelectorAll('.pklgi b'), function(b){ return b.textContent; });
      [].forEach.call(m.querySelectorAll('.pkxc'), function(c, k){ var q = document.createElement('b'); q.className = 'pkxval'; q.textContent = vals[k] || '—'; c.appendChild(q); });
      p3.innerHTML = ''; p3.appendChild(m);
    }
  }
  function sdWideOK(){ return sdOK() && window.innerWidth >= 1100; }
  function sdRailWrap(box){ return; }   // 2026-12-23 使用者：畫線工具圖示搬回量價型態藍 BAR（不再有左側直排）
  function sdWide(mb, full){
    if (!sdWideOK() || !mb) return;
    var sec = mb.closest ? mb.closest('.psec') : null, bar = sec && sec.querySelector('.psech'), ub = document.getElementById('ulbar');
    var old = bar && bar.querySelector('.pkmodesbar'); if (old) old.parentNode.removeChild(old);
    var md = mb.querySelector('.pkmodes');
    if (bar && md){ md.classList.add('pkmodesbar'); bar.insertBefore(md, ub || null); }
    var rail = document.getElementById('pkrtools'); if (rail) rail.innerHTML = '';
    if (!full) return;
    var SV = function(d){ return '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + d + '</svg>'; };
    if (ub) [].forEach.call(ub.querySelectorAll('.ulb, [data-kt="vol"], [data-kt="bias"], [data-kt="meas"], [data-kt="bench"], .ulsnl, .ulclr'), function(e){
      if (e.classList.contains('ulb')){ var hl = e.getAttribute('data-ult') === 'hl'; e.title = hl ? '水平線：點一下畫一條那個價位的水平線' : '趨勢線：點第一點、再點第二點'; e.setAttribute('aria-label', hl ? '水平線' : '趨勢線'); e.innerHTML = hl ? SV('<path d="M3 12h18"/><circle cx="6" cy="12" r="1.6"/><circle cx="18" cy="12" r="1.6"/>') : SV('<path d="M4 19L20 5"/><circle cx="4.5" cy="18.5" r="1.8"/><circle cx="19.5" cy="5.5" r="1.8"/>'); }
      else if (e.getAttribute('data-kt') === 'vol'){ e.setAttribute('aria-label', '成交量圖顯示／隱藏'); e.title = '成交量：點一下隱藏／顯示（成交量卡、成交量圖一起收）'; e.textContent = '量'; }
      else if (e.getAttribute('data-kt') === 'bias'){ e.setAttribute('aria-label', '季線乖離卡顯示／隱藏'); e.title = '季線乖離：點一下隱藏／顯示（季線乖離卡、均線設定一起收）'; e.textContent = '乖'; }
      else if (e.getAttribute('data-kt') === 'meas'){ e.title = '測量：在 K 線圖上拖一個框看漲跌幅、天數、成交量'; e.setAttribute('aria-label', '測量'); e.innerHTML = SV('<rect x="2.5" y="8" width="19" height="8" rx="1.5" transform="rotate(-35 12 12)"/><path d="M8 11.5l1.6 1.2M11 9.4l1.6 1.2M14 7.3l1.6 1.2" transform="rotate(0)"/>'); }
      else if (e.classList.contains('ulsnl')){ var ck = e.querySelector('input'); e.innerHTML = ''; if (ck) e.appendChild(ck); e.insertAdjacentHTML('beforeend', SV('<path d="M5 3v8a7 7 0 0 0 14 0V3h-4v8a3 3 0 0 1-6 0V3z"/><path d="M5 7h4M15 7h4"/>')); e.title = '磁鐵：靠近 K 棒的開高低收時吸到那個價'; e.setAttribute('aria-label', '磁鐵'); }
      else if (e.getAttribute('data-kt') === 'bench'){ e.setAttribute('aria-label', '大盤族群比較'); e.innerHTML = SV('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'); }
      else if (e.classList.contains('ulclr')){ e.title = '清除這檔全部線圖'; e.setAttribute('aria-label', '清除'); }
    });
    var lg = document.getElementById('pkvleg'), sel = document.getElementById('pkzpl'), tri = mb.querySelector('.pktril');
    if (lg){
      var pv = lg.querySelector('.pkvtri'), pk = lg.querySelector('.pkvpk');
      if (tri) lg.insertBefore(tri, pv || null);
      if (sel){ var sw = document.createElement('span'); sw.className = 'pkvsel'; var cp = document.createElement('span'); cp.className = 'pkvcap'; cp.textContent = '我的條件'; sw.appendChild(cp); sw.appendChild(sel); lg.insertBefore(sw, pk || lg.firstChild); }
    }
    mb.classList.add('pkmaw');
  }
  function kFitH(box, kSec){
    var lgE = document.getElementById('pkvleg'), lgH = lgE ? lgE.offsetHeight : 40;
    var off = kSec ? box.getBoundingClientRect().top - kSec.getBoundingClientRect().top + kSec.scrollTop : 0;
    if (kSec && document.fullscreenElement === kSec) return Math.max(240, Math.round(window.innerHeight - off - 28 - 11 - lgH));
    var st = document.getElementById('pstick');
    return Math.round(Math.min(1600, Math.max(260, window.innerHeight - (st ? st.offsetHeight : 0) - off - 11 - lgH - 24)));
  }
  function kIsFull(sec){ return !!sec && document.fullscreenElement === sec; }
  function kFsToggle(sec){
    if (!sec || !sec.requestFullscreen) return;
    if (kIsFull(sec)) document.exitFullscreen(); else sec.requestFullscreen().catch(function(){});
  }
  var KFS_IN = '<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  var KFS_OUT = '<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="M6 2v4H2M10 2v4h4M14 10h-4v4M2 10h4v4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  function kFsIco(){
    var b = document.querySelector('.pkfsb');
    if (!b) return;
    var on = kIsFull(b.closest('.psec'));
    b.innerHTML = on ? KFS_OUT : KFS_IN;
    b.title = on ? '離開全螢幕（Esc）' : '全螢幕（在 K 線圖或成交量上點兩下也可以）';
    b.setAttribute('aria-label', b.title);
  }
  function kAxW(c){ try { return c ? c.priceScale('right').width() : KAXW; } catch (e) { return KAXW; } }
  function kFsBtn(box){
    var sec = box && box.closest('.psec'), fnt = sec && sec.querySelector('.psech');
    if (!fnt) return;
    // 2026-12-23 使用者（Eddie 7bf7b9aa）：全螢幕圖示移到標題列最右邊
    if (sec.requestFullscreen && !fnt.querySelector('.pkfsb')){
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'pkfsb';
      b.onclick = function(e){ e.stopPropagation(); kFsToggle(sec); };
      fnt.appendChild(b);
    }
    kFsIco();
    box.ondblclick = function(e){
      if (_ulMode || _kMeasOn || !sec.requestFullscreen || (e.target.closest && e.target.closest('button,input,select,.uled'))) return;
      var ed = box.querySelector('.uled');
      if (ed && ed.style.display !== 'none') return;
      if (e.clientX - box.getBoundingClientRect().left >= box.clientWidth - kAxW(_kChart)) return;
      e.preventDefault();
      kFsToggle(sec);
    };
    box.onmousemove = function(e){ box.classList.toggle('pkax', e.clientX - box.getBoundingClientRect().left >= box.clientWidth - kAxW(_kChart)); };
    box.onmouseleave = function(){ box.classList.remove('pkax'); };
  }
  (function(){
    var t = 0;
    window.addEventListener('resize', function(){ clearTimeout(t); t = setTimeout(kRelayAll, 60); });
    var was = null;
    // 2026-12-07 使用者：離開全螢幕後畫面要停在量價型態（股價＋成交量），不要跳回別的地方
    var back = function(sec){
      if (!sec || document.fullscreenElement || !document.body.contains(sec)) return;
      var bg = document.getElementById('pbg'), st = document.getElementById('pstick');
      if (!bg) return;
      bg.scrollTop += sec.getBoundingClientRect().top - (st ? st.getBoundingClientRect().bottom : bg.getBoundingClientRect().top);
    };
    document.addEventListener('fullscreenchange', function(){
      var fe = document.fullscreenElement, sec = was;
      was = fe && fe.querySelector && fe.querySelector('#pkchart') ? fe : null;
      kFsIco(); kRelayAll();
      requestAnimationFrame(function(){ kRelayAll(); back(sec); });
      setTimeout(function(){ kRelayAll(); back(sec); }, 300);
    });
  })();
  function kVolKill(){
    if (_kVol){ try { _kVol.remove(); } catch (e) {} _kVol = null; }
    var o = document.getElementById('pkvol'); if (o) o.parentNode.removeChild(o);
    o = document.getElementById('pkdrag'); if (o) o.parentNode.removeChild(o);
    o = document.getElementById('pkvleg');
    if (o){ var hb = o.querySelector('details.hbox'); if (hb) o.parentNode.insertBefore(hb, o); o.parentNode.removeChild(o); }   // 「說明」先放回原位再拆圖例
  }
  function kVolMake(box, h, LC, txt, grd, ts){
    kVolKill();
    var el = document.createElement('div');
    el.id = 'pkvol'; el.className = 'pkvolbox'; el.style.height = h + 'px';
    var sp = document.createElement('div');
    sp.id = 'pkdrag'; sp.className = 'pkdrag'; sp.title = '上下拖曳：調整股價、成交量的高度比例（點兩下回到預設）';
    box.parentNode.insertBefore(sp, box.nextSibling);
    box.parentNode.insertBefore(el, sp.nextSibling);
    sp.onpointerdown = function(e){
      if (e.button !== 0) return;
      e.preventDefault();
      var y0 = e.clientY, a0 = box.clientHeight, tot = box.clientHeight + el.clientHeight, raf = 0;
      sp.classList.add('on');
      try { sp.setPointerCapture(e.pointerId); } catch (er) {}
      sp.onpointermove = function(ev){
        var r = Math.min(0.85, Math.max(0.3, (a0 + ev.clientY - y0) / tot));
        try { localStorage.setItem('glacier_ktop', r.toFixed(3)); } catch (er) {}
        if (!raf) raf = requestAnimationFrame(function(){ raf = 0; kRelayAll(); });
      };
      sp.onpointerup = sp.onpointercancel = function(){ sp.classList.remove('on'); sp.onpointermove = null; };
    };
    sp.ondblclick = function(){ try { localStorage.removeItem('glacier_ktop'); } catch (er) {} kRelayAll(); };
    el.addEventListener('mousemove', function(e){
      var rc = el.getBoundingClientRect(), tx = e.clientY - rc.top >= el.clientHeight - 30, ax = e.clientX - rc.left >= el.clientWidth - kAxW(_kVol);
      el.classList.toggle('pkax', ax && !tx); el.classList.toggle('pktx', tx);
    });
    el.addEventListener('mouseleave', function(){ el.classList.remove('pkax', 'pktx'); });
    // 2026-12-15 使用者：成交量那張圖點兩下也要全螢幕（規則同股價圖：畫線、測量模式、按鈕／輸入框、右邊價格軸上都不算）
    el.addEventListener('dblclick', function(e){
      var sec2 = box.closest('.psec');
      if (!sec2 || _ulMode || _kMeasOn || !sec2.requestFullscreen || (e.target.closest && e.target.closest('button,input,select,.uled'))) return;
      if (e.clientX - el.getBoundingClientRect().left >= el.clientWidth - kAxW(_kVol)) return;
      e.preventDefault();
      kFsToggle(sec2);
    });
    _kVol = LC.createChart(el, {
      width: box.clientWidth, height: h,
      layout: {background: {type: 'solid', color: 'transparent'}, textColor: txt, fontSize: 12},
      grid: {vertLines: {color: grd}, horzLines: {color: grd}},
      rightPriceScale: {borderVisible: false, minimumWidth: KAXW, scaleMargins: {top: 0.1, bottom: 0.02}},
      timeScale: ts, crosshair: {mode: 0}, localization: {dateFormat: 'yyyy/MM/dd'}
    });
    return {el: el, ch: _kVol};
  }
  // 時間的 key：日K 是 'YYYY-MM-DD'（十字線回來的可能是 {year, month, day}），分時是秒數
  function kTk(t){ return t && typeof t === 'object' ? t.year + '-' + ('0' + t.month).slice(-2) + '-' + ('0' + t.day).slice(-2) : t; }
  // a、b 兩張圖同步：左右範圍互相跟、十字線互相跟（va／vb＝某個時間點要把十字線放在哪個值）
  function kSync(a, b, sa, sb, va, vb){
    var lock = false, cl = false, last = a;
    a.timeScale().subscribeVisibleLogicalRangeChange(function(r){ if (lock || !r) return; last = a; lock = true; try { b.timeScale().setVisibleLogicalRange(r); } catch (e) {} lock = false; });
    b.timeScale().subscribeVisibleLogicalRangeChange(function(r){ if (lock || !r) return; last = b; lock = true; try { a.timeScale().setVisibleLogicalRange(r); } catch (e) {} lock = false; });
    // 2026-12-10 同事回報（2233 等多檔，對內版先修）：K 棒和量左右對不上——兩張圖的左右捲動位置分開了（資料沒缺日）。
    // 觸發的操作還沒重現出來；保險：每 0.3 秒比一次兩張圖看到的範圍，連續兩次不一樣，就照最後被操作的那張把另一張拉回來
    var ea = a.chartElement && a.chartElement(), eb = b.chartElement && b.chartElement(), miss = 0;
    var heal = setInterval(function(){
      if (!ea || !eb || !document.body.contains(ea) || !document.body.contains(eb)){ clearInterval(heal); return; }
      try {
        var ra = a.timeScale().getVisibleLogicalRange(), rb = b.timeScale().getVisibleLogicalRange();
        if (!ra || !rb || (Math.abs(ra.from - rb.from) < 0.01 && Math.abs(ra.to - rb.to) < 0.01)){ miss = 0; return; }
        if (++miss < 2) return;
        miss = 0;
        var src = last === b ? b : a, dst = src === a ? b : a;
        lock = true; dst.timeScale().setVisibleLogicalRange(src === a ? ra : rb); lock = false;
      } catch (e) { lock = false; clearInterval(heal); }
    }, 300);
    var follow = function(src, dst, sd, vd){
      src.subscribeCrosshairMove(function(p){
        if (cl) return;
        cl = true;
        try { var v = p && p.time != null ? vd(kTk(p.time)) : null; if (v != null) dst.setCrosshairPosition(v, p.time, sd); else dst.clearCrosshairPosition(); } catch (e) {}
        cl = false;
      });
    };
    follow(a, b, sb, vb); follow(b, a, sa, va);
  }
  // ── 分時走勢（2026-11-03 使用者：K 線旁邊加「分時」，像看盤軟體那張：價格、昨收、每分鐘量；均價線使用者說不用）──
  // 資料＝報價程式每分鐘的紀錄 /ts（本機版：全市場 20日均量 ≥100 張＋盯盤股；網站版：只有盯盤股，而且只有你和 apan）。
  // 每點 [開盤後第幾分鐘, 價, 累積量(張), 當日最高]；均價＝累計（價 × 這分鐘的量）÷ 累積量。盤中每 10 秒重抓一次。
  // 時間軸用「假的 UTC」：今天 09:00＋分鐘，當成 UTC 秒數，顯示時也用 UTC 時分，不受電腦時區影響。
  function kDrawT(box, rowsD, id){
    if (window._kLiveT){ clearInterval(window._kLiveT); window._kLiveT = null; }
    var LC = window.LightweightCharts, css = getComputedStyle(document.documentElement);
    var txt = (css.getPropertyValue('--text-mid') || '#555').trim(), grd = (css.getPropertyValue('--border') || '#eee').trim();
    var mb = document.getElementById('pkma'), lg = document.getElementById('pklg');
    sdRailWrap(box);
    ['ulbar', 'ulhint', 'ullist'].forEach(function(k){ var e = document.getElementById(k); if (e) e.innerHTML = ''; });   // 分時不能畫線
    if (mb){
      // 2026-11-09 使用者：分時移到最左邊（分時｜日K｜週K｜月K）
      mb.innerHTML = '<span class="pkfsnm"><i></i>' + esc(id) + ' ' + esc(stockName(id)) + '</span>' + '<span class="pkseg pkmodes">' + [['T', '分時'], ['D', '日K'], ['W', '週K'], ['M', '月K']].map(function(o){   // 2026-11-05 使用者設計稿：日K、週K、月K、分時
        return '<button class="pkmb' + (kMode === o[0] ? ' on' : '') + '" data-km="' + o[0] + '">' + o[1] + '</button>'; }).join('') + '</span>' +
        '<span class="pktlg"><i style="background:#0c2443"></i>成交價<i class="dash"></i>平盤<i class="dash up"></i>漲停<i class="dash dn"></i>跌停</span>';   // 均價線 2026-11-03 使用者說不用
      [].forEach.call(mb.querySelectorAll('[data-km]'), function(b){
        b.onclick = function(){
          kMode = b.getAttribute('data-km');
          if (kMode !== 'T'){ try { localStorage.setItem('glacier_kmode', kMode); } catch (e) {} }
          kZoom = 1; kPan = 0; kDraw(box, rowsD, id);
        };
      });
    }
    if (mb){ mb.classList.remove('pkmaw'); sdWide(mb, false); }
    var url = (typeof RT_URL === 'string' && !(typeof NO_LIVE !== 'undefined' && NO_LIVE)) ? RT_URL.replace('/q?ids=', '/ts?ids=') + encodeURIComponent(id) + (typeof dq === 'function' ? dq('&') : '') : null;   // dq：看頁首那天（2026-11-07）
    if (!url){ box.innerHTML = '<div class="pempty">分時走勢要有盤中報價（電腦上的本機版，或有開盤中即時的帳號）。</div>'; if (lg) lg.innerHTML = ''; return; }
    box.innerHTML = '<div class="pempty">分時走勢載入中…</div>';
    var ch = null, ps, av, vs, ref = null, lim = null, day = null, pts = [];
    // 漲跌停價（2026-11-03 使用者：要知道今天還有多少空間）：從平盤價（前一個交易日收盤）±10%，漲停往下、跌停往上取到升降單位（同 realtime._limits）
    var tick = function(p){ return p < 10 ? 0.01 : p < 50 ? 0.05 : p < 100 ? 0.1 : p < 500 ? 0.5 : p < 1000 ? 1 : 5; };
    var limits = function(y){
      if (!y) return null;
      var up = y * 1.1, dn = y * 0.9, tu = tick(up), td = tick(dn);
      return {u: +(Math.floor(up / tu + 1e-6) * tu).toFixed(2), w: +(Math.ceil(dn / td - 1e-6) * td).toFixed(2)};
    };
    var hm = function(t){ var d = new Date(t * 1000), p = function(x){ return (x < 10 ? '0' : '') + x; }; return p(d.getUTCHours()) + ':' + p(d.getUTCMinutes()); };
    var leg = function(k){
      if (!lg) return;
      if (k == null || !pts[k]) k = pts.length - 1;
      var x = pts[k]; if (!x) { lg.innerHTML = ''; return; }
      var chg = ref ? (x.p / ref - 1) * 100 : null, cl = chg == null ? '' : chg >= 0 ? 'up' : 'down';
      lg.innerHTML = '<b>' + day.replace(/-/g, '/') + ' ' + hm(x.t) + '</b>　價 <b class="' + cl + '">' + x.p + '</b>' +
        (chg == null ? '' : '<span class="' + cl + '">（' + (chg >= 0 ? '+' : '') + chg.toFixed(2) + '%）</span>') +
        '　這分鐘 ' + x.dv.toLocaleString('en-US') + ' 張　累計 ' + x.v.toLocaleString('en-US') + ' 張' +
        (ref ? '　平盤 ' + ref : '') +
        // 還有多少空間：用現在（最後一點）的價格算，不跟著滑鼠變
        (lim && pts.length ? (function(){
          var p = pts[pts.length - 1].p, ru = (lim.u / p - 1) * 100, rd = (lim.w / p - 1) * 100;
          return '　<span class="pklimu">漲停 ' + lim.u + '（還有 ' + (ru <= 0.001 ? '0%，已漲停' : '+' + ru.toFixed(2) + '%') + '）</span>' +
                 '　<span class="pklimd">跌停 ' + lim.w + '（' + (rd >= -0.001 ? '已跌停' : rd.toFixed(2) + '%') + '）</span>';
        })() : '');
    };
    var build = function(j){
      var S = (j && j.ts && j.ts[id]) || [];
      if (_kChart !== ch && ch) return;                                     // 已經切走了
      if (S.length < 2){ if (!ch) box.innerHTML = '<div class="pempty">這一檔今天還沒有分時紀錄（本機版有全市場 20 日均量 100 張以上的股票；網站版只有盯盤範圍的股票）。</div>'; return; }
      day = j.d;
      var dd = day.split('-'), base = Date.UTC(+dd[0], +dd[1] - 1, +dd[2], 9, 0) / 1000;
      var prevRow = rowsD.filter(function(r){ return r[0] < day; }).pop();
      ref = prevRow ? prevRow[4] : null;
      lim = limits(ref);
      var amt = 0, pv = 0, pp = null;
      pts = S.filter(function(r){ return r[0] >= 0 && r[0] <= 270 && r[1]; }).map(function(r){
        var dv = Math.max(0, (r[2] || 0) - pv);
        if (r[2] >= pv){ amt += r[1] * dv; pv = r[2] || pv; }
        var o = {t: base + r[0] * 60, p: r[1], v: pv, dv: dv, a: pv ? amt / pv : null, up: pp == null || r[1] >= pp};
        pp = r[1];
        return o;
      });
      if (!ch){
        box.innerHTML = '';
        var kSec = box.closest('.psec');
        var kH = function(){ return kFitH(box, kSec); };
        var kHs = function(){ var t = kH(), a = Math.round(t * kTop()); return [a, t - a]; };   // 價格、量各一張圖（右軸各自獨立）
        var tsOpt = {borderVisible: false, timeVisible: true, secondsVisible: false, fixLeftEdge: true, fixRightEdge: true, tickMarkFormatter: function(t){ return hm(t); }};
        box.style.height = kHs()[0] + 'px';
        kBrand(box);
        ch = LC.createChart(box, {
          width: box.clientWidth, height: kHs()[0],
          layout: {background: {type: 'solid', color: 'transparent'}, textColor: txt, fontSize: 12},
          grid: {vertLines: {color: grd}, horzLines: {color: grd}},
          rightPriceScale: {borderVisible: false, minimumWidth: KAXW, scaleMargins: {top: 0.08, bottom: 0.14}},
          timeScale: Object.assign({}, tsOpt, {visible: false}),
          localization: {timeFormatter: function(t){ return hm(t); }},
          crosshair: {mode: 0}, handleScroll: false, handleScale: false
        });
        _kChart = ch;
        var VB = kVolMake(box, kHs()[1], LC, txt, grd, tsOpt), vch = VB.ch;
        vch.applyOptions({localization: {timeFormatter: function(t){ return hm(t); }}, handleScroll: false, handleScale: false});
        ps = ch.addLineSeries({color: '#0c2443', lineWidth: 2, priceLineVisible: false, lastValueVisible: true});
        vs = vch.addHistogramSeries({priceFormat: {type: 'volume'}, lastValueVisible: false, priceLineVisible: false});
        kSync(ch, vch, ps, vs, function(t){ for (var i = 0; i < pts.length; i++) if (pts[i].t === t) return pts[i].p; return null; },
                             function(t){ for (var i = 0; i < pts.length; i++) if (pts[i].t === t) return pts[i].dv; return null; });
        if (ref) ps.createPriceLine({price: ref, color: '#8a8a8a', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '平盤'});
        // 漲停、跌停線：圖照當天實際走勢縮放，漲跌停不在畫面範圍內時線看不到，上方文字一定寫得出還有多少空間
        if (lim){
          ps.createPriceLine({price: lim.u, color: '#d33f3f', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '漲停'});
          ps.createPriceLine({price: lim.w, color: '#159d54', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '跌停'});
        }
        _kRelay = function(){
          if (_kChart !== ch) return;
          var hs = kHs();
          box.style.height = hs[0] + 'px'; VB.el.style.height = hs[1] + 'px';
          ch.applyOptions({width: box.clientWidth, height: hs[0]}); vch.applyOptions({width: box.clientWidth, height: hs[1]});
        };
        requestAnimationFrame(kRelayAll);
        var legMove = function(pm){
          var t = pm && pm.time, k = -1;
          if (t != null) for (var i = 0; i < pts.length; i++) if (pts[i].t === t){ k = i; break; }
          leg(k >= 0 ? k : null);
        };
        ch.subscribeCrosshairMove(legMove);
        vch.subscribeCrosshairMove(legMove);
        _kRO = new ResizeObserver(function(){ if (_kChart === ch && box.clientWidth){ ch.applyOptions({width: box.clientWidth}); if (_kVol) _kVol.applyOptions({width: box.clientWidth}); } });
        _kRO.observe(box);
      }
      var lastM = Math.round((pts[pts.length - 1].t - base) / 60), blank = [];
      for (var m = lastM + 1; m <= 270; m++) blank.push({time: base + m * 60});     // 後面還沒到的時間留白，整個盤中 09:00～13:30 都畫得出來
      ps.setData(pts.map(function(x){ return {time: x.t, value: x.p}; }).concat(blank));
      vs.setData(pts.map(function(x){ return {time: x.t, value: x.dv, color: x.up ? 'rgba(224,57,62,.55)' : 'rgba(20,160,106,.55)'}; }).concat(blank));   // 量那張也留白到 13:30，上下時間才對齊
      ch.timeScale().fitContent();
      if (_kVol) _kVol.timeScale().fitContent();
      leg(null);
    };
    var load = function(){
      fetch(url, {cache: 'no-store'}).then(function(r){ return r.ok ? r.json() : null; }).then(function(j){
        if (document.getElementById('pkchart') !== box || kMode !== 'T') return;
        if (!j){ if (!ch) box.innerHTML = '<div class="pempty">讀不到分時資料。</div>'; return; }
        build(j);
      }).catch(function(){ if (!ch) box.innerHTML = '<div class="pempty">讀不到分時資料（報價程式沒開？）。</div>'; });
    };
    load();
    if (typeof rtMarket === 'function' && rtMarket()) window._kLiveT = setInterval(load, 10000);
  }
  function kDraw(box, rowsD, id){
    sdRailWrap(box);
    if (_kRO){ _kRO.disconnect(); _kRO = null; }
    if (_kChart){ try { _kChart.remove(); } catch (e) {} _kChart = null; }
    kVolKill();
    if (kMode === 'T') return kDrawT(box, rowsD, id);
    box.innerHTML = '';
    var W = kMode === 'W' || kMode === 'M', MO = kMode === 'M', rows = W ? kWeekly(rowsD, MO) : rowsD;   // W＝合成的K（週K 或月K），MO＝月K
    var wOf = {};                                               // 日期 → 第幾根（週K：那天所在的週）
    if (W){ var wi0 = 0; rowsD.forEach(function(r){ while (wi0 < rows.length - 1 && r[0] > rows[wi0][6]) wi0++; wOf[r[0]] = wi0; }); }
    else rows.forEach(function(r, i){ wOf[r[0]] = i; });
    var zb = kZpBand(id), pkOK = !(typeof HANDOVER !== 'undefined' && HANDOVER) || !!(zb && zb.rows.length), pkOn = function(){ return kPickOn && pkOK; };
    var LC = window.LightweightCharts;
    var css = getComputedStyle(document.documentElement);
    var txt = (css.getPropertyValue('--text-mid') || '#555').trim(), grd = (css.getPropertyValue('--border') || '#eee').trim();
    // 全螢幕（2026-11-03 使用者）：整段量價型態（工具列＋圖）放大到整個螢幕，圖的高度吃滿剩下的空間
    var kSec = box.closest('.psec');
    var kH = function(){ return kFitH(box, kSec); };
    // 2026-12-26 Duke：「量」開關不影響「我的條件」色帶——成交量隱藏但色帶還開著時，量那張只留色帶（量柱藏起來、縮成色帶那麼高），時間軸仍在最下面
    var kBandOnly = function(){ return kVOff() && pkOn(); };
    var kHs = function(){ var t = kH(), bo = kBandOnly(), a = kVOff() && !bo ? t : bo ? t - Math.min(Math.round(t * 0.4), 40 + 14 * Math.max(1, (zb && zb.rows.length) || 1)) : Math.round(t * kTop()); return [a, t - a]; };   // [價格那張, 量那張] 的高度；成交量隱藏時價格圖吃滿
    box.style.height = kHs()[0] + 'px';
    kBrand(box);
    var ch = LC.createChart(box, {
      width: box.clientWidth, height: kHs()[0],
      layout: {background: {type: 'solid', color: 'transparent'}, textColor: txt, fontSize: 12},
      grid: {vertLines: {color: grd}, horzLines: {color: grd}},
      rightPriceScale: {borderVisible: false, minimumWidth: KAXW, scaleMargins: {top: 0.08, bottom: 0.14}},
      timeScale: {borderVisible: false, rightOffset: 4, barSpacing: W ? 10 : 7, visible: false},   // 時間軸畫在下面量那張
      crosshair: {mode: 0},
      handleScale: {axisPressedMouseMove: {time: true, price: false}},   // 價格軸拖拉由我們處理（box._kDown）
      localization: {dateFormat: 'yyyy/MM/dd'}
    });
    _kChart = ch;
    var VB = kVolMake(box, kHs()[1], LC, txt, grd, {borderVisible: false, rightOffset: 4, barSpacing: W ? 10 : 7}), vch = VB.ch;
    vch.applyOptions({handleScale: {axisPressedMouseMove: {time: true, price: false}}});   // 量軸拖拉也由我們處理（VB.el._kDown）
    var UP = '#e0393e', DN = '#14a06a';
    var C = rows.map(function(r){ return r[4]; }), L = rows.length - 1;
    // K 棒拉高：價格範圍只看 K 棒（均線、頸線、手畫線不撐大範圍），再依倍數以最新收盤為中心收窄
    var noScale = function(){ return null; };
    var candleScale = function(orig){
      var r = orig();
      if (!r || (kZoom === 1 && !kPan)) return r;
      var mn = r.priceRange.minValue, mx = r.priceRange.maxValue;
      var c0 = kZoom === 1 ? (mn + mx) / 2 : C[L];
      var half = kZoom === 1 ? (mx - mn) / 2 : Math.max(mx - c0, c0 - mn) / kZoom;
      return {priceRange: {minValue: c0 + kPan - half, maxValue: c0 + kPan + half}, margins: r.margins};
    };
    // 價格軸的小數位數（2026-11-06 使用者：不用到小數點後兩位）：照台股升降單位，最新價才不會被四捨五入——
    // 500 元以上（跳 1、5 元）整數；50～500 元（跳 0.1、0.5）一位；50 元以下（跳 0.01、0.05）兩位
    var pxNow = C[L] || 0, pxDec = pxNow >= 500 ? 0 : pxNow >= 50 ? 1 : 2;
    var cs = ch.addCandlestickSeries({upColor: UP, downColor: DN, wickUpColor: UP, wickDownColor: DN, borderVisible: false,
                                      priceLineVisible: false, autoscaleInfoProvider: candleScale,
                                      priceFormat: {type: 'price', precision: pxDec, minMove: Math.pow(10, -pxDec)}});
    var kApply = function(){
      cs.applyOptions({autoscaleInfoProvider: function(o){ return candleScale(o); }});
      ch.priceScale('right').applyOptions({autoScale: true});
    };
    var kSetZoom = function(z){
      if (!z || Math.abs(z - 1) < 0.02) kPan = 0;                 // 回到自動就連上下位移一起清掉
      kZoom = Math.abs(z - 1) < 0.02 ? 1 : Math.min(40, Math.max(0.2, z));   // 2026-12-29 Eddie（88499e07）：上下伸縮幅度加大（0.5～8 倍 → 0.2～40 倍）
      kApply();
      var zv = document.getElementById('pkzv'); if (zv) zv.textContent = kZoom === 1 ? '自動' : kZoom.toFixed(1) + ' 倍';
    };
    // 滑鼠在右邊價格軸上滾輪：只拉長／壓扁 K 棒，時間軸不動（2026-10-25 使用者錄影：原本滾輪會連 X 軸一起縮放）。
    // 在 box 的捕獲階段先攔下來，圖表元件自己的滾輪處理就收不到；滑鼠在 K 棒區時照舊縮放時間軸。
    // 2026-11-04 使用者：K 棒上滾輪要橫向縮放。價量拆兩張圖後上面那張的時間軸是隱藏的，timeScale().width() 拿不到 K 棒區寬度，
    // 整張都被當成價格軸 → 改用「圖寬 − 右軸寬」判斷
    var kPaneW = function(){ return box.clientWidth - ch.priceScale('right').width(); };
    if (box._kWheel) box.removeEventListener('wheel', box._kWheel, true);
    // 2026-12-07 使用者：K 棒區滾輪縮放時最新一根不動（畫面右緣固定），只往左多看／少看歷史；左右滑（觸控板）照舊交給元件捲動
    var kZoomT = function(dy){
      var tsx = ch.timeScale(), r = tsx.getVisibleLogicalRange();
      if (!r) return;
      var span = r.to - r.from, ns = Math.min(rows.length + 40, Math.max(12, span * (dy < 0 ? 1 / 1.12 : 1.12)));
      tsx.setVisibleLogicalRange({from: r.to - ns, to: r.to});
    };
    // 2026-12-23 Eddie（4843fe93、f54bca45）：滑鼠在 K 線或成交量圖上，只有「量價型態」那條深色標題框出現在畫面裡（沒被上面的標題列蓋住）時，滾輪才固定窗格、縮放圖；
    // 標題框沒出現（頁面捲到圖的中段）就照一般上下捲頁
    var kWheelOK = function(){
      if (kIsFull(kSec)) return true;
      var h = kSec && kSec.querySelector('.psech'), st = document.getElementById('pstick');
      if (!h) return true;
      var r = h.getBoundingClientRect(), top = st ? st.getBoundingClientRect().bottom : 0, vh = window.innerHeight || document.documentElement.clientHeight;
      if (r.top >= top - 4 && r.top < vh - 40) return true;
      // 2026-12-23 Eddie（20880b43）：展開右側清單時主欄變窄、標題列換行，K 線被擠到畫面下方，一捲動標題框就被蓋住 → 滾輪不縮放（要收合清單才正常）。
      // 只要 K 線圖本身的上緣在畫面裡（沒被標題列蓋住、也沒掉到畫面外），就算看得到圖，滾輪照樣縮放
      var kb = document.getElementById('pkchart');
      if (!kb) return false;
      var a = kb.getBoundingClientRect();
      return a.top >= top - 4 && a.top < vh - 40;
    };
    box._kWheel = function(e){
      if (!kWheelOK()){ e.stopPropagation(); return; }
      var x = e.clientX - box.getBoundingClientRect().left;
      if (x < kPaneW()){
        if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
        e.preventDefault(); e.stopPropagation();
        kZoomT(e.deltaY);
        return;
      }
      e.preventDefault(); e.stopPropagation();
      kSetZoom(kZoom * (e.deltaY < 0 ? 1.3 : 1 / 1.3));
    };
    box.addEventListener('wheel', box._kWheel, {capture: true, passive: false});
    // 在 K 棒區按住拖曳：左右照舊捲時間軸（圖表元件自己處理），上下＝把價格範圍往上／往下移（我們處理）。
    // 畫線模式時不拖，讓點擊留給畫線。
    if (box._kDown) box.removeEventListener('mousedown', box._kDown, true);
    box._kDown = function(e){
      if (_ulMode || e.button !== 0) return;
      var rc = box.getBoundingClientRect();
      // 2026-11-06 使用者：價格軸拖拉放大後再拖 K 棒會跳回去（元件自己縮放時會關掉自動範圍，我們的上下位移一套用又打開）
      // → 價格軸上的拖拉也自己處理，跟滾輪同一套倍數（往上拖＝拉長、往下拖＝壓扁）；元件的價格軸拖拉關掉（handleScale）
      if (e.clientX - rc.left >= kPaneW()){
        e.preventDefault(); e.stopPropagation();
        var ya = e.clientY, za = kZoom;
        var mva = function(ev){ kSetZoom(za * Math.exp((ya - ev.clientY) / 70)); };
        var upa = function(){ window.removeEventListener('mousemove', mva); window.removeEventListener('mouseup', upa); };
        window.addEventListener('mousemove', mva);
        window.addEventListener('mouseup', upa);
        return;
      }
      var y0 = e.clientY, raf = 0;
      var mv = function(ev){
        var dy = ev.clientY - y0;
        if (!dy) return;
        var p0 = cs.coordinateToPrice(0), p1 = cs.coordinateToPrice(100);
        if (p0 == null || p1 == null) return;
        kPan += dy * (p0 - p1) / 100;                                     // 往下拖＝看更高的價格（K 棒往下移）
        y0 = ev.clientY;
        if (!raf) raf = requestAnimationFrame(function(){ raf = 0; kApply(); });
      };
      var up = function(){ window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up); };
      window.addEventListener('mousemove', mv);
      window.addEventListener('mouseup', up);
    };
    box.addEventListener('mousedown', box._kDown, true);
    cs.setData(rows.map(function(r){ return {time: r[0], open: r[1], high: r[2], low: r[3], close: r[4]}; }));
    // 成交量（2026-11-03 起在下面那張圖，有自己的右軸）；下面 26% 留給選股條件色帶
    // 量的右軸滾輪＝量柱拉長／壓扁（2026-11-04 使用者，跟價格軸一樣）；量區照舊交給元件橫向縮放
    var vZoom = 1;
    var volScale = function(orig){
      var r = orig();
      if (!r || vZoom === 1) return r;
      return {priceRange: {minValue: r.priceRange.minValue, maxValue: r.priceRange.maxValue / vZoom}, margins: r.margins};
    };
    var vs = vch.addHistogramSeries({priceFormat: {type: 'volume'}, lastValueVisible: false, priceLineVisible: false, autoscaleInfoProvider: volScale});
    vch.priceScale('right').applyOptions({scaleMargins: {top: 0.08, bottom: pkOn() ? 0.42 : 0.04}});   // 下面 42% 留給四排條件色帶（色帶關掉時量柱吃滿）
    var vSetZoom = function(z){
      vZoom = Math.abs(z - 1) < 0.02 ? 1 : Math.min(10, Math.max(0.5, z));
      vs.applyOptions({autoscaleInfoProvider: function(o){ return volScale(o); }});
      vch.priceScale('right').applyOptions({autoScale: true});
    };
    if (VB.el._kWheel) VB.el.removeEventListener('wheel', VB.el._kWheel, true);
    VB.el._kWheel = function(e){
      if (!kWheelOK()){ e.stopPropagation(); return; }
      if (e.clientX - VB.el.getBoundingClientRect().left < VB.el.clientWidth - vch.priceScale('right').width()){
        if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
        e.preventDefault(); e.stopPropagation();
        kZoomT(e.deltaY);
        return;
      }
      e.preventDefault(); e.stopPropagation();
      vSetZoom(vZoom * (e.deltaY < 0 ? 1.12 : 1 / 1.12));
    };
    VB.el.addEventListener('wheel', VB.el._kWheel, {capture: true, passive: false});
    // 量的右軸拖拉（2026-11-06 使用者：全螢幕拖量軸會跟選股條件色帶疊在一起）：同滾輪，只把量柱拉長／壓扁，最低點固定在 0
    if (VB.el._kDown) VB.el.removeEventListener('mousedown', VB.el._kDown, true);
    VB.el._kDown = function(e){
      if (e.button !== 0 || e.clientX - VB.el.getBoundingClientRect().left < VB.el.clientWidth - vch.priceScale('right').width()) return;
      e.preventDefault(); e.stopPropagation();
      var ya = e.clientY, za = vZoom;
      var mva = function(ev){ vSetZoom(za * Math.exp((ya - ev.clientY) / 120)); };
      var upa = function(){ window.removeEventListener('mousemove', mva); window.removeEventListener('mouseup', upa); };
      window.addEventListener('mousemove', mva);
      window.addEventListener('mouseup', upa);
    };
    VB.el.addEventListener('mousedown', VB.el._kDown, true);
    vs.setData(rows.map(function(r){ return {time: r[0], value: r[5], color: r[4] >= r[1] ? 'rgba(224,57,62,.45)' : 'rgba(20,160,106,.45)'}; }));
    var vmaS = vch.addLineSeries({color: '#B8862F', lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, visible: kVma.on,
                                  autoscaleInfoProvider: function(o){ return volScale(o); }});
    var vmaSet = function(){
      var out = [], s = 0, n = kVma.n;
      rows.forEach(function(r, k){ s += r[5] || 0; if (k >= n) s -= rows[k - n][5] || 0; if (k >= n - 1) out.push({time: r[0], value: s / n}); });
      vmaS.setData(out); vmaS.applyOptions({visible: kVma.on});
    };
    vmaSet();
    var kSep = function(){};                                     // 價量分隔線：兩張圖本來就分開了，不用再疊線
    var closeAt = {}, volAt = {};
    rows.forEach(function(r){ closeAt[r[0]] = r[4]; volAt[r[0]] = r[5]; });
    kSync(ch, vch, cs, vs, function(t){ return closeAt[t]; }, function(t){ return volAt[t]; });
    // 選股條件色帶（2026-11-02 使用者，參考他 TradingView 上的「強勢、新高、三線選股」指標）：成交量下面四排，
    // 那天選股站有選到就塗那個條件的顏色（強勢 綠、新高 金、三線開花 紫、量大強漲 橘，同網站標籤色），只用顏色不寫字。
    // 資料＝BUNDLE.hist.picks（選股站完整歷史，bit 1 強勢 2 新高 4 三線開花 8 量大強漲；0＝舊資料沒分條件，當強勢）。週K：那週有任一天就塗
    var pkS = [];
    (function(){
      var H = (typeof BUNDLE !== 'undefined' && BUNDLE.hist) || {}, pk = (H.picks || {})[id] || [], ds = H.dates || [];
      var css2 = getComputedStyle(document.documentElement);
      var TG = [[1, '--tag-strong', '#1C8C4E'], [2, '--tag-newhigh', '#C29437'], [4, '--tag-sx', '#7A55B0'], [8, '--tag-vol', '#D06A1E']];
      var on = TG.map(function(){ return {}; }), onNew = TG.map(function(){ return {}; });
      if (zb){   // 對外版：色帶＝選的那組我的條件裡每個條件組（指標）的歷史符合紀錄
        TG = zb.rows.map(function(r){ return [0, '--zpband', r.c]; });
        on = TG.map(function(){ return {}; }); onNew = TG.map(function(){ return {}; });
        var BD = zb.dates || BUNDLE.dates || [];
        BD.forEach(function(d, di){
          var k = wOf[d]; if (k == null) return;
          zb.rows.forEach(function(r, q){ if (r.ok[d]){ on[q][k] = 1; if (!(di > 0 && r.ok[BD[di - 1]])) onNew[q][k] = 1; } });
        });
        pk = [];
      }
      pk.forEach(function(pr){
        var k = wOf[ds[pr[0]]], b = pr[1] || 1;
        if (k == null) return;
        TG.forEach(function(t, j){ if (b & t[0]) on[j][k] = 1; });
      });
      TG.forEach(function(t, j){
        // 2026-11-04 使用者：色帶不夠清楚 → 每排高 8%（原本 5%），從 60% 往下排
        var col = (css2.getPropertyValue(t[1]) || t[2]).trim(), sid = 'pick' + j, stp = zb ? Math.min(0.1, 0.38 / Math.max(1, TG.length)) : 0.1, top = 0.6 + j * stp;
        var sr = vch.addHistogramSeries({priceScaleId: sid, color: col, lastValueVisible: false, priceLineVisible: false, base: 0, visible: pkOn(),
                                         autoscaleInfoProvider: function(){ return {priceRange: {minValue: 0, maxValue: 1}}; }});
        vch.priceScale(sid).applyOptions({scaleMargins: {top: top, bottom: Math.max(0, 1 - top - (zb ? stp * 0.8 : 0.08))}});
        sr.setData(rows.map(function(r, i){ return on[j][i] ? (zb && !onNew[j][i] ? {time: r[0], value: 1, color: col + '66'} : {time: r[0], value: 1}) : {time: r[0]}; }));
        pkS.push(sr);
      });
      // 圖例（2026-11-04 使用者：K 棒圖下方標清楚哪個顏色對應哪個條件）：成交量下面一行，色帶照由上到下的順序排，三盤記號也一起列
      var triIco = function(up){
        var c = up ? 'rgba(242,54,70,.7)' : 'rgba(23,167,97,.7)';
        return '<svg class="pkvarr" viewBox="0 0 12 12" width="12" height="12"><path fill="' + c + '" d="' + (up ? 'M6 1L11.5 11H0.5Z' : 'M6 11L11.5 1H0.5Z') + '"/></svg>';
      };
      var lg = document.createElement('div');
      lg.id = 'pkvleg'; lg.className = 'pkvleg';
      lg.innerHTML = ((typeof HANDOVER !== 'undefined' && HANDOVER) ? (zb ? '<span class="pkvpk"' + (pkOn() ? '' : ' style="display:none"') + '><span class="pkvlt" title="選的那組「我的條件」裡，每個條件組（沒分組就是每個指標）這一檔過去每天有沒有符合；深色＝當日新進，淺色＝持續符合；約 2025-11-04（滿 250 個交易日）起，長天期條件才用完整天數計算；更早的日子僅供參考">' + esc(zb.names[zb.li] || '我的條件') + '（由上到下，深色＝當日新進）</span>' + zb.rows.map(function(r){ return '<span class="pkvli"><i style="background:' + r.c + '"></i>' + esc(r.n) + '</span>'; }).join('') + '</span>' : '') : '<span class="pkvpk"' + (kPickOn ? '' : ' style="display:none"') + '><span class="pkvlt">選股條件色帶（由上到下）</span>' +
        [['--tag-strong', '強勢'], ['--tag-newhigh', '新高'], ['--tag-sx', '三線開花'], ['--tag-vol', '量大強漲']].map(function(c){
          return '<span class="pkvli"><i style="background:var(' + c[0] + ')"></i>' + c[1] + '</span>'; }).join('') + '</span>') +
        // 2026-11-05 使用者：圖例的記號要跟 K 棒上的一樣；同日稍晚改成兩邊都用三角形（圖上是 triDraw 畫的）
        '<span class="pkvtri"' + (kTriOn ? '' : ' style="display:none"') + '><span class="pkvli">' + triIco(1) + '帶量三盤過</span>' +
        '<span class="pkvli">' + triIco(0) + '三盤破</span></span>';
      VB.el.parentNode.insertBefore(lg, VB.el.nextSibling);
      // 2026-11-06 使用者：「說明」搬到這一排最右邊（跟色帶圖例對齊、靠右）；打開時說明內容換到下一行、整排寬
      var hb = kSec && kSec.querySelector('details.hbox'); if (hb) lg.appendChild(hb);
      if (hb && zb && zb.rows.length && !hb.querySelector('.zbhelp')){ var hu = hb.querySelector('ul'); if (hu) hu.insertAdjacentHTML('beforeend', '<li class="zbhelp"><b>條件色帶</b>：成交量下面的色塊，是選的那組「我的條件」裡每個條件組（沒分組就是每個指標），這一檔過去每天有沒有符合；深色＝當日新進，淺色＝持續符合。</li><li class="zbhelp">約 2025-11-04 起，長天期條件才用完整天數計算，更早的日子僅供參考。</li>'); }
    })();
    // 均線：天數可改、可關（2026-10-25 使用者：不一定是 5/20/60，也要能選擇開不開）。週K時單位是「週」
    var maS = [];
    var maData = function(n){
      var d = [], s = 0;
      for (var i = 0; i < C.length; i++){
        s += C[i]; if (i >= n) s -= C[i - n];
        if (i >= n - 1) d.push({time: rows[i][0], value: +(s / n).toFixed(2)});
      }
      return d;
    };
    var maDraw = function(){
      maS.forEach(function(x){ ch.removeSeries(x); }); maS = [];
      kMA.forEach(function(m, k){
        if (!m.on) return;
        var sr = ch.addLineSeries({color: KMA_COL[k], lineWidth: 1, lastValueVisible: false, priceLineVisible: false,
                                   crosshairMarkerVisible: false, autoscaleInfoProvider: noScale, visible: kScale === 'price'});
        sr.setData(maData(m.n)); maS.push(sr);
      });
    };
    maDraw();
    var mb = document.getElementById('pkma');
    if (mb){
      var unit = MO ? '月' : W ? '週' : '日';
      // 上一次畫的測量、比較已經搬到標題列（#ulmid）：先清掉，不然同一個 id 有兩個，下面綁事件會綁到舊的那個
      var um0 = document.getElementById('ulmid'); if (um0) um0.innerHTML = '';
      mb.innerHTML =
        // 2026-11-05 使用者設計稿：日K、週K、月K、分時；2026-11-06 全螢幕時最前面多「代號 股名」（.pkfsnm，平常藏著）
        '<span class="pkfsnm"><i></i>' + esc(id) + ' ' + esc(kNm(id)) + '</span>' +
        '<span class="pkseg pkmodes">' + [['T', '分時'], ['D', '日K'], ['W', '週K'], ['M', '月K']].map(function(o){
          return '<button class="pkmb' + (kMode === o[0] ? ' on' : '') + '" data-km="' + o[0] + '"' + (o[0] === 'T' ? ' title="今天的分時走勢：成交價、昨收、每分鐘量"' : '') + '>' + o[1] + '</button>'; }).join('') + '</span>' +
        // K棒高度按鈕拿掉（2026-10-27 使用者：直接在圖上調就好）：右邊價格軸滾輪調高度、K 棒區上下拖曳、右下角「復原」還原
        // 2026-11-05 使用者設計稿：測量、比較放標題列（kDraw 畫完、畫線工具列出來後搬過去）；這一列＝K 棒種類｜均線＋設定｜刻度
        '<span class="pkseg pktools"><button class="pkmb ulx' + (_kMeasOn ? ' on' : '') + '" data-kt="meas" title="測量：按下去後在 K 線圖上按住滑鼠拖一個框，看這段的漲跌幅、幾根 K 棒、幾天、成交量；再按一次關掉">📏 測量</button>' +
          '<button class="pkmb ulx" data-kt="bench" title="跳出比較圖：這一檔跟族群平均、大盤（上市股比加權指數、上櫃股比櫃買指數）比漲幅，可以切分時／近 5、10、20 日">📊 大盤族群比較</button></span>' +   // 2026-11-09 使用者：「比大盤」改名
        '<span class="pkseg pkcmp"><span class="pkmal">比較</span><input class="pkcmpi" id="pkcmpi" placeholder="代號或名稱，例 2330、台積電" maxlength="20">' +
          '<button class="pkmb" id="pkcmpadd">加入</button><span class="pkcmpmsg" id="pkcmpmsg" role="status" style="flex-basis:100%;color:#B4232A"></span><span id="pkcmpl"></span>' +
          '<span class="pkcmph">把別檔的走勢疊到同一張圖比漲幅（最多 5 檔），加入後刻度會自動換成百分比</span></span>' +
        // 均線：「☑ 均線」總開關＋四條色標（點色標單獨開關），天數、三盤、基準100 收進「設定」下拉
        '<span class="pkseg pkmarow"><label class="pkmal pkmall" title="全部均線一起開／關"><input type="checkbox" id="pkmaall"' + (kMA.some(function(m){ return m.on; }) ? ' checked' : '') + '>均線</label>' + kMA.map(function(m, k){
          return '<label class="pkmac' + (m.on ? '' : ' off') + '" title="點一下開／關這條均線"><input type="checkbox" data-k="' + k + '"' + (m.on ? ' checked' : '') + '>' +
            '<i style="background:' + KMA_COL[k] + '"></i><b data-kn="' + k + '">MA' + m.n + '</b></label>';
        }).join('') +
          '<span class="kdd pkset2"><button class="kddb pkmb" type="button" title="均線天數">設定 ▾</button><div class="kddm">' +
            '<div class="kddh">均線天數（' + unit + '）</div>' + kMA.map(function(m, k){
              return '<label class="kddr"><i style="background:' + KMA_COL[k] + '"></i><input type="number" min="2" max="240" step="1" value="' + m.n + '" data-n="' + k + '"> ' + unit + '</label>'; }).join('') +
            // 2026-12-24 Eddie（862d29da）：拿掉均線列最右邊的「還原」鈕
          '</div></span>' +
          // 2026-11-06 使用者：三盤、基準100 從「設定」下拉搬出來放一般畫面（三盤＝均線旁邊的勾選、基準100＝刻度第三顆）
          // 2026-11-06 使用者：均量線開關＋天數從摘要卡搬到這裡（三盤前面）；摘要卡只留「近 N 日均量」的數字
          '<span class="pkvmw"><label class="pkmal pkmall" title="量的圖上畫均量線"><input type="checkbox" id="pkvmon"' + (kVma.on ? ' checked' : '') + '><s class="pkvms"></s>均量</label>' +
            '<input class="pkvman" id="pkvman" type="number" min="2" max="240" step="1" value="' + kVma.n + '" title="均量天數：摘要卡的「近 N 日均量」和量圖上的均量線一起換"><span class="pkvmu">' + unit + '</span></span>' +
          ((typeof HANDOVER !== 'undefined' && HANDOVER) ? (zb ? '<label class="pkmal pkmall" title="量下面的色帶：選一組我的條件，看這一檔過去每天符合了哪些條件組"><input type="checkbox" id="pkpick"' + (kPickOn ? ' checked' : '') + '>我的條件</label>' + (zb.names.length ? '<select id="pkzpl" class="pkzpl" title="選哪一組我的條件">' + zb.names.map(function(nm, q){ return '<option value="' + q + '"' + (q === zb.li && !(sdOK() && !kPickOn) ? ' selected' : '') + '>' + esc(nm) + '</option>'; }).join('') + (sdOK() ? '<option value="-1"' + (kPickOn ? '' : ' selected') + '>不顯示</option>' : '') + '</select>' : '') : '') : '<label class="pkmal pkmall" title="量下面的選股條件色帶（強勢、新高、三線開花、量大強漲）"><input type="checkbox" id="pkpick"' + (kPickOn ? ' checked' : '') + '>選股條件</label>') +   // 對外版不提選股站
          '<label class="pkmal pkmall pktril" title="帶量三盤過（紅▲）／三盤破（綠▼），條件照藏鋒乖離指標"><input type="checkbox" id="pktri"' + (kTriOn ? ' checked' : '') + '>三盤</label></span>' +
        (sdOK() ? '<span class="pkseg pkscale"><span class="pkmal">刻度</span>' + [['price', '價格', '一般的股價'], ['pct', '百分比', '畫面最左邊那根＝0%，看漲跌了幾 %（比較股票時用）'], ['idx', '基準100', '畫面最左邊那根＝100，看漲了幾 %']].map(function(o){
            return '<button class="pkmb' + (kScale === o[0] ? ' on' : '') + '" data-ks="' + o[0] + '" title="' + o[2] + '">' + o[1] + '</button>'; }).join('') + '</span>' : '') +
        '';   // 2026-12-23 使用者（Eddie 4365e960）：「刻度」三顆鈕拿掉，改成對價格軸上的最新價（黃框）按右鍵換刻度（見 ksMenu）；「恢復 5／20／60」鈕 2026-11-04 使用者拿掉
      // 2026-12-23 使用者：均線（含天數）、均量搬到摘要卡下面——一顆膠囊同時「勾選＝顯示」＋「改天數」；均量在成交量卡下方、均線在季線乖離卡下方
      var mx0 = document.getElementById('pkmx'); if (mx0) mx0.parentNode.removeChild(mx0);
      var mx = null, mlg = document.getElementById('pklg');
      if (sdOK() && mlg){
        // 2026-12-23 使用者（第二次調整）：均量線、均線的設定放在「成交量」「季線乖離」卡片內容的下方，不放額外的位置；
        // 先收在看不見的暫存區 #pkmx，摘要卡每次重畫完（sdPlaceMx）再放進卡片裡
        mx = document.createElement('div'); mx.id = 'pkmx'; mx.className = 'pkmxh';
        var c2 = document.createElement('div'), c3 = document.createElement('div');
        c2.className = 'pkxv'; c3.className = 'pkxm';
        var vw = mb.querySelector('.pkvmw'); if (vw) c2.appendChild(vw);
        var all0 = document.getElementById('pkmaall'); if (all0 && all0.parentNode) c3.appendChild(all0.parentNode);
        [].forEach.call(mb.querySelectorAll('.pkmac'), function(lb){
          var k = lb.querySelector('input[data-k]').getAttribute('data-k'), w = document.createElement('span'); w.className = 'pkxc';
          var inp = mb.querySelector('input[data-n="' + k + '"]'), u = document.createElement('span'); u.className = 'pkxu'; u.textContent = unit;
          w.appendChild(lb); if (inp) w.appendChild(inp); w.appendChild(u); c3.appendChild(w);
        });
        var rst0 = document.getElementById('pkmarst'); if (rst0) c3.appendChild(rst0);
        var dd0 = mb.querySelector('.pkset2'); if (dd0) dd0.parentNode.removeChild(dd0);
        mx.appendChild(c2); mx.appendChild(c3);
        mlg.parentNode.insertBefore(mx, mlg.nextSibling);
      }
      var mqa = function(sel){ return sdOK() ? document.querySelectorAll('#pkmx ' + sel + ', #pklg ' + sel) : mb.querySelectorAll(sel); };
      [].forEach.call(mb.querySelectorAll('[data-km]'), function(b){
        b.onclick = function(){
          kMode = b.getAttribute('data-km'); try { localStorage.setItem('glacier_kmode', kMode); } catch (e) {}
          kZoom = 1; kPan = 0; kDraw(box, rowsD, id);
        };
      });
      [].forEach.call(mb.querySelectorAll('[data-kz]'), function(b){
        b.onclick = function(){ var f = +b.getAttribute('data-kz'); kSetZoom(f ? kZoom * f : 1); };
      });
      // 回到最新（2026-10-27 使用者）：放在圖的右下角、價格軸正下方那一格；價格縮放、上下位移、時間軸捲動一起還原成剛打開的樣子
      // 2026-12-07 使用者：復原只管價格與時間軸，成交量改由量區的「量復原」單獨還原
      var hbo = box.querySelector('.pkhome');
      if (hbo) hbo.parentNode.removeChild(hbo);
      var hb = document.createElement('button');
      hb.className = 'pkhome'; hb.innerHTML = '⟲ 復原'; hb.title = 'K 棒高度、上下拖曳、左右捲動還原，回到最近的 K 棒（成交量用量區的「量復原」）';
      hb.onmousedown = function(e){ e.stopPropagation(); };
      hb.onclick = function(e){
        e.stopPropagation();
        kSetZoom(1);
        try { ch.priceScale('right').applyOptions({autoScale: true}); } catch (er) {}
        ch.timeScale().setVisibleLogicalRange({from: rows.length - (MO ? 36 : W ? 60 : 130), to: rows.length + 3});
      };
      box.appendChild(hb);
      // 2026-11-30 使用者：置中鈕（圖示）。時間段維持現在看的範圍不動，只把股價、成交量重新放回圖的中間（價格、量的上下縮放與拖曳還原成自動）
      var cfo = box.querySelector('.pkfit');
      if (cfo) cfo.parentNode.removeChild(cfo);
      var cf = document.createElement('button');
      cf.className = 'pkhome pkfit'; cf.title = '股價、成交量移回圖的中間（時間段不變）'; cf.setAttribute('aria-label', cf.title);
      cf.innerHTML = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M2 8h12" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M8 1.5v4M6 3.8l2 1.9 2-1.9M8 14.5v-4M6 12.2l2-1.9 2 1.9" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
      cf.onmousedown = function(e){ e.stopPropagation(); };
      cf.onclick = function(e){
        e.stopPropagation();
        kSetZoom(1); vSetZoom(1);
        try { ch.priceScale('right').applyOptions({autoScale: true}); } catch (er) {}
        try { vch.priceScale('right').applyOptions({autoScale: true}); } catch (er) {}
      };
      box.appendChild(cf);
      // 成交量復原（2026-12-07 使用者）：量區右下角，量柱高度回到自動
      var vr = document.createElement('button');
      vr.className = 'pkhome pkvrst'; vr.innerHTML = '⟲ 量復原'; vr.title = '成交量復原：量柱高度回到自動'; vr.setAttribute('aria-label', vr.title);
      vr.onmousedown = function(e){ e.stopPropagation(); };
      vr.onclick = function(e){
        e.stopPropagation();
        vSetZoom(1);
        try { vch.priceScale('right').applyOptions({autoScale: true}); } catch (er) {}
      };
      VB.el.appendChild(vr);
      _kRelay = function(){
        if (_kChart !== ch) return;
        var hs = kHs();
        box.style.height = hs[0] + 'px'; VB.el.style.height = hs[1] + 'px';
        ch.applyOptions({width: box.clientWidth, height: hs[0]});
        if (hs[1] > 0) vch.applyOptions({width: box.clientWidth, height: hs[1]});
      };
      var vApply = function(){
        var off = kVOff(), bo = kBandOnly(), sp0 = document.getElementById('pkdrag');
        VB.el.style.display = off && !bo ? 'none' : ''; if (sp0) sp0.style.display = off ? 'none' : '';
        try { vr.style.display = off ? 'none' : ''; } catch (er) {}
        // 2026-12-26 Eddie（1adb31c6）：單獨開「我的條件」（量關掉）時，色帶跟上面價格圖之間加一條分隔線
        try {
          var sepL = VB.el.querySelector('.pkbandsep');
          if (!sepL){ sepL = document.createElement('div'); sepL.className = 'pkbandsep'; sepL.style.cssText = 'position:absolute;left:0;right:0;top:0;height:3px;background:#6f7d90;z-index:3;pointer-events:none'; VB.el.appendChild(sepL); }
          sepL.style.display = bo ? '' : 'none';
        } catch (er) {}
        try { vch.priceScale('right').applyOptions({textColor: off ? 'rgba(0,0,0,0)' : txt, ticksVisible: !off}); } catch (er) {}   // 只剩色帶時，右軸的量刻度數字不要出現
        try { vs.applyOptions({visible: !off}); vmaS.applyOptions({visible: !off && kVma.on}); } catch (er) {}
        // 色帶獨佔量那張時，每排重新分配高度（整張都給色帶）；回到有成交量時換回原本在下面 40% 的排法
        pkS.forEach(function(sr, j){
          var n = Math.max(1, pkS.length), stp = bo ? Math.min(0.2, 0.9 / n) : (zb ? Math.min(0.1, 0.38 / n) : 0.1), top = (bo ? 0.05 : 0.6) + j * stp;
          try { vch.priceScale('pick' + j).applyOptions({scaleMargins: {top: top, bottom: Math.max(0, 1 - top - (bo ? stp * 0.85 : zb ? stp * 0.8 : 0.08))}}); } catch (er) {}
        });
        ch.applyOptions({timeScale: {visible: off && !bo}});
        var kbr = document.querySelector('.pkbrand'); if (kbr && kbr.parentNode) kbr.parentNode.classList.toggle('kvoff', off && !bo);   // 2026-12-26 Duke：成交量隱藏時時間軸移到價格圖底部，LOGO 要抬高避開
        kSumApply();
        _kRelay();
        if (!off) try { vch.timeScale().setVisibleLogicalRange(ch.timeScale().getVisibleLogicalRange()); } catch (er) {}
      };
      window.pkVolApply = vApply;
      if (kVOff()) vApply();
      window.pkBandApply = function(){ if (kVOff()) vApply(); };   // 「我的條件」開關／下拉改變時，量關著也要重排色帶
      if (window.pkWrapFix) pkWrapFix();
      var maAll = document.getElementById('pkmaall');
      [].forEach.call(mqa('input[data-k]'), function(cb){
        cb.onchange = function(){ kMA[+cb.getAttribute('data-k')].on = cb.checked; kSaveMA(); maDraw(); show(L); if (maAll) maAll.checked = kMA.some(function(m){ return m.on; }); cb.parentNode.classList.toggle('off', !cb.checked); };
      });
      if (maAll) maAll.onchange = function(){
        kMA.forEach(function(m){ m.on = maAll.checked; });
        [].forEach.call(mqa('input[data-k]'), function(cb){ cb.checked = maAll.checked; cb.parentNode.classList.toggle('off', !maAll.checked); });
        kSaveMA(); maDraw(); show(L);
      };
      var maRst = document.getElementById('pkmarst');
      if (maRst) maRst.onclick = function(){
        var D = KMA_DEF();
        kMA.forEach(function(m, k){
          m.n = D[k].n;
          var inp = mqa('input[data-n="' + k + '"]')[0]; if (inp) inp.value = m.n;
          var kn = mqa('[data-kn="' + k + '"]')[0]; if (kn) kn.textContent = 'MA' + m.n;
        });
        kSaveMA(); maDraw(); show(L);
      };
      [].forEach.call(mqa('input[data-n]'), function(inp){
        inp.onchange = function(){
          var v = Math.round(+inp.value);
          if (!(v >= 2 && v <= 240)){ inp.value = kMA[+inp.getAttribute('data-n')].n; return; }
          kMA[+inp.getAttribute('data-n')].n = v; kSaveMA(); maDraw(); show(L);
          var kn = mqa('[data-kn="' + inp.getAttribute('data-n') + '"]')[0]; if (kn) kn.textContent = 'MA' + v;
        };
      });
    }
    // 頸線（自動）：一律用日K算，週K時畫在那天所在的週。
    // 2026-10-28 改成最近一個「已確認」波段高點的最高價（ZigZag 2%，跟下面標的頭、盤中觀測、趨勢標籤同一套）；
    // 那根K的實體上緣～最高價畫成淡色帶（使用者：頸線應該是個區間；判斷只看最高價那條線）。原本是前 60 天最高收盤。
    var LD = rowsD.length - 1, hi = -1, hkD = -1, hlo = null;
    (function(){
      var md = null, xh = rowsD.length ? rowsD[0][2] : 0, xhi = 0, xl = rowsD.length ? rowsD[0][3] : 0, xli = 0, ex = 0, exi = 0;
      for (var i = 1; i <= LD; i++){
        var h = rowsD[i][2], l = rowsD[i][3];
        if (md === null){
          if (h > xh){ xh = h; xhi = i; }
          if (l < xl){ xl = l; xli = i; }
          if (xhi > xli && xh >= xl * 1.02){ md = 'up'; ex = xh; exi = xhi; }
          else if (xli > xhi && xl <= xh * 0.98){ hkD = xhi; md = 'dn'; ex = xl; exi = xli; }
        } else if (md === 'up'){
          if (h > ex){ ex = h; exi = i; } else if (l <= ex * 0.98){ hkD = exi; md = 'dn'; ex = l; exi = i; }
        } else {
          if (l < ex){ ex = l; exi = i; } else if (h >= ex * 1.02){ md = 'up'; ex = h; exi = i; }
        }
      }
      if (hkD >= 0){ hi = rowsD[hkD][2]; hlo = Math.max(rowsD[hkD][1], rowsD[hkD][4]); }
    })();
    var hasUp = (typeof ulGet === 'function') && ulGet(id).some(function(x){ return x.t === 'nu'; });
    // 2026-11-03 使用者：拿掉自動頸線，K 線上只留自己畫的線（算法留著，要恢復把 AUTO_NECK 改 true）
    var AUTO_NECK = false;
    if (AUTO_NECK && hkD >= 0 && !hasUp){
      var k0 = wOf[rowsD[hkD][0]];
      var pts = k0 === L ? [{time: rows[L][0], value: hi}] : [{time: rows[k0][0], value: hi}, {time: rows[L][0], value: hi}];
      if (hlo != null && hlo < hi && LC.LineStyle != null && ch.addBaselineSeries){
        // 色帶：baseline 系列以實體上緣為基準，把基準到頸線之間塗淡色
        var nkb = ch.addBaselineSeries({baseValue: {type: 'price', price: hlo}, lineWidth: 1,
          topLineColor: 'rgba(12,36,67,0)', topFillColor1: 'rgba(12,36,67,.12)', topFillColor2: 'rgba(12,36,67,.12)',
          bottomLineColor: 'rgba(0,0,0,0)', bottomFillColor1: 'rgba(0,0,0,0)', bottomFillColor2: 'rgba(0,0,0,0)',
          lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: noScale});
        nkb.setData(pts);
      }
      var nk = ch.addLineSeries({color: '#0c2443', lineWidth: 2, lineStyle: 2, lastValueVisible: true, priceLineVisible: false,
                                 crosshairMarkerVisible: false, title: '頸線', autoscaleInfoProvider: noScale});
      nk.setData(pts);
    }
    // 頭／底（2026-10-27 改成跟 trend_tags.py 同一套 ZigZag：從高點往下掉超過 2% 那個高點才算頭、往上彈超過 2% 那個低點才算底）
    var mk = [], TH = 0.02, zmode = null, zh = rows.length ? rows[0][2] : 0, zhi = 0, zl = rows.length ? rows[0][3] : 0, zli = 0, zx = 0, zxi = 0;
    // 2026-10-27 使用者：箭頭一堆反而亂，K 線保持乾淨——只標最近兩個頭、兩個底（趨勢判斷用的那四個點），幫忙看頸線
    var zH = [], zL = [];
    var mkH = function(k){ zH.push(k); };
    var mkL = function(k){ zL.push(k); };
    for (var i = 1; i < rows.length; i++){
      var h = rows[i][2], l = rows[i][3];
      if (zmode === null){
        if (h > zh){ zh = h; zhi = i; }
        if (l < zl){ zl = l; zli = i; }
        if (zhi > zli && zh >= zl * (1 + TH)){ mkL(zli); zmode = 'up'; zx = zh; zxi = zhi; }
        else if (zli > zhi && zl <= zh * (1 - TH)){ mkH(zhi); zmode = 'dn'; zx = zl; zxi = zli; }
      } else if (zmode === 'up'){
        if (h > zx){ zx = h; zxi = i; }
        else if (l <= zx * (1 - TH)){ mkH(zxi); zmode = 'dn'; zx = l; zxi = i; }
      } else {
        if (l < zx){ zx = l; zxi = i; }
        else if (h >= zx * (1 + TH)){ mkL(zxi); zmode = 'up'; zx = h; zxi = i; }
      }
    }
    // 2026-11-05 使用者：波段高低點的箭頭（↓↑）整個拿掉（zH／zL 照樣算，頸線、趨勢判斷還要用）
    // 在榜日的紫色小球 2026-10-27 使用者要求拿掉
    // 三盤訊號（2026-11-04 使用者給的 TradingView「藏鋒 乖離指標」，照它的條件）：
    //   帶量三盤過＝收盤高過前兩根最高價、收紅 K、量大於前兩根 → K 棒上方紅色向上；三盤破＝收盤低於前兩根最低價 → K 棒上方綠色向下（顏色照指標）
    // 2026-11-05 使用者：三盤過／三盤破統一用三角形。圖表元件（4.1.3）的標記只有箭頭、圓點、方塊 → 自己在圖上疊一層 SVG 畫三角形，
    // 位置跟著 K 棒（最高價上方；同一根已經有波段高點的箭頭＋價格就再往上讓開），拖拉、縮放、價格軸變動時重畫（每 0.25 秒對一次，同畫線那層）
    var tri = [];
    for (var ti = 2; ti < rows.length; ti++){
      var a0 = rows[ti], a1 = rows[ti - 1], a2 = rows[ti - 2];
      if (a0[4] > Math.max(a1[2], a2[2]) && a0[4] > a0[1] && a0[5] > Math.max(a1[5], a2[5])) tri.push({time: a0[0], hi: a0[2], up: true});
      else if (a0[4] < Math.min(a1[3], a2[3])) tri.push({time: a0[0], hi: a0[2], up: false});
    }
    var hiMk = {};
    mk.forEach(function(m){ if (m.position === 'aboveBar') hiMk[m.time] = 1; });
    var tsvg = box.querySelector('svg.kttri');
    if (tsvg) tsvg.parentNode.removeChild(tsvg);
    tsvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    tsvg.setAttribute('class', 'kttri');
    box.appendChild(tsvg);
    var triKey = '';
    var triDraw = function(){
      if (!kTriOn){ if (triKey !== 'off'){ tsvg.innerHTML = ''; triKey = 'off'; } return; }
      var tsc = ch.timeScale(), paneW = box.clientWidth - (cs.priceScale().width() || 0);
      var x1 = tsc.timeToCoordinate(rows[rows.length - 1][0]), x0 = rows.length > 1 ? tsc.timeToCoordinate(rows[rows.length - 2][0]) : null;
      var sp = x1 != null && x0 != null ? Math.abs(x1 - x0) : 8, s = Math.max(3.5, Math.min(7, sp * 0.42));
      var out = [];
      tri.forEach(function(m){
        var x = tsc.timeToCoordinate(m.time), y = cs.priceToCoordinate(m.hi);
        if (x == null || y == null || x < 0 || x > paneW) return;
        var yy = y - 7 - s - (hiMk[m.time] ? 34 : 0);
        out.push('<path d="' + (m.up ? 'M' + x.toFixed(1) + ' ' + (yy - s).toFixed(1) + 'L' + (x + s).toFixed(1) + ' ' + (yy + s * .8).toFixed(1) + 'L' + (x - s).toFixed(1) + ' ' + (yy + s * .8).toFixed(1)
          : 'M' + x.toFixed(1) + ' ' + (yy + s).toFixed(1) + 'L' + (x + s).toFixed(1) + ' ' + (yy - s * .8).toFixed(1) + 'L' + (x - s).toFixed(1) + ' ' + (yy - s * .8).toFixed(1)) +
          'Z" fill="' + (m.up ? 'rgba(242,54,70,.7)' : 'rgba(23,167,97,.7)') + '"/>');
      });
      var k = out.join('');
      if (k !== triKey){ tsvg.innerHTML = k; triKey = k; }
    };
    var mkSet = function(){
      cs.setMarkers(mk.slice().sort(function(a, b){ return a.time < b.time ? -1 : a.time > b.time ? 1 : 0; }));
      triKey = ''; triDraw();
    };
    ch.timeScale().subscribeVisibleLogicalRangeChange(function(){ triDraw(); });
    var triT = setInterval(function(){ if (!document.body.contains(tsvg)){ clearInterval(triT); return; } triDraw(); }, 250);
    mkSet();
    ch.timeScale().setVisibleLogicalRange({from: rows.length - (MO ? 36 : W ? 60 : 130), to: rows.length + 3});
    // 上方圖例：滑鼠在哪一根就顯示那根的開高低收量（沒指著就顯示最後一根）
    var lg = document.getElementById('pklg'), byT = {};
    rows.forEach(function(r, i){ byT[r[0]] = i; });
    // 55 日季乖離率（2026-11-04 使用者的 TradingView 指標）：(收盤 − 55 日均線) ÷ 55 日均線；正乖離綠、負乖離紅（照指標配色）
    // 2026-11-06 使用者：天數跟著第三條均線（預設 55，使用者在「設定」改幾天就跟著改）；週K／月K 時單位是週／月
    var biasN = function(){ return (kMA[2] && kMA[2].n) || 55; }, biasU = MO ? '月' : W ? '週' : '日';
    var biasAt = function(i, close){
      var N = biasN();
      if (i < N - 1) return null;
      var s = close; for (var bj = i - N + 1; bj < i; bj++) s += C[bj];
      var m = s / N; return m ? (close - m) / m * 100 : null;
    };
    // 2026-11-05 使用者：這一行標示清楚一點 → 每一項「灰色小字名稱＋粗體數字」分開排；「季乖離」寫全「季線乖離（55 日）」
    var lgi = function(lab, val, sty){ return '<span class="pklgi"><i>' + lab + '</i><b' + (sty || '') + '>' + val + '</b></span>'; };
    var show = function(i, hover){
      if (!lg) return;
      if (i === L && kLive && !hover) i = 'live';             // 沒指著任何一根：盤中顯示今天正在長的那根；指著最後一根（昨天）就顯示昨天
      var lv = i === 'live';
      var r = lv ? kLive.r : rows[i], pr = lv ? (kLive.w ? (rows[L - 1] || [])[4] : rows[L][4]) : (i ? rows[i - 1][4] : null);
      if (lv && !kLive.w && kLive.r[0] === rows[L][0]) pr = L ? rows[L - 1][4] : null;
      if (lv && !kLive.w && kLive.y) pr = kLive.y;                 // 今天那根：漲跌跟上面的盤中漲跌同一個基準
      var chg = pr ? (r[4] / pr - 1) * 100 : null;
      var cl = chg == null ? '' : chg >= 0 ? 'up' : 'down';
      // 2026-11-05 使用者設計稿：一張摘要卡——左邊 盤中徽章＋日期、大字價格＋漲跌膠囊（▲ +0.30 (+1.21%)）；右邊細線後 開高低昨收、成交量、季乖離
      // 2026-11-05 使用者：大字 11、昨收 11.05 看起來對不上 → 同一列的價格用一樣的小數位數（開高低收昨收裡最多的那個，最多 2 位），11 寫成 11.00
      var decOf = function(v){ var s = String(v), k = s.indexOf('.'); return k < 0 ? 0 : Math.min(2, s.length - k - 1); };
      var PD = Math.max.apply(null, [r[1], r[2], r[3], r[4]].filter(function(v){ return v != null; }).map(decOf).concat([0]));
      var fp = function(v){ return v == null ? '—' : (+v).toFixed(PD); };
      var dif = pr ? r[4] - pr : null, dd = function(v){ return Math.abs(v).toFixed(Math.max(PD, pr ? decOf(+(+pr).toFixed(2)) : 0)); };
      // 2026-11-06 使用者設計稿：第一排 日期・收盤（盤中時間）＋大字價格｜今日漲跌＋膠囊｜技術指標 季線乖離（N 跟著第三條均線）膠囊（「均線：開」開關同日使用者拿掉）；
      // 第二排一張淺色內卡：開｜高｜低｜成交量，後面「均線」小標＋各條均線值（沒開均線就只有開高低量）
      var bias = lv ? (kLive.w ? null : biasAt(kLive.r[0] === rows[L][0] ? L : L + 1, r[4])) : biasAt(i, r[4]);
      var st = lv ? (typeof rtMarket === 'function' && rtMarket() ? '盤中 ' + kLive.t : '收盤') : '';
      var dTxt = MO ? r[0].slice(0, 7).replace('-', '/') + ' 月' : W ? '週 ' + mdN(r[0]) + '～' + mdN(r[6]) : r[0].replace(/-/g, '/') + (sdOK() ? ' (' + '日一二三四五六'.charAt(new Date(r[0] + 'T00:00:00').getDay()) + ')' : ' 週' + '日一二三四五六'.charAt(new Date(r[0] + 'T00:00:00').getDay()));   // 2026-11-06 使用者：日期後面加禮拜幾
      // 2026-11-06 使用者：改三等份——左＝價格（收盤、漲跌、開高低）｜中＝成交量（＋近 N 日均量，N 可改、量圖上同一條均量線可開關）｜右＝季線乖離（＋三條均線的值）
      var cc = lv ? (kLive.w ? C.slice(0, L) : C).concat([r[4]]) : C.slice(0, i + 1);
      var vv = (lv ? (kLive.w ? rows.slice(0, L) : rows).concat([r]) : rows.slice(0, i + 1)).map(function(x){ return x[5] || 0; });
      var va = null; if (vv.length >= kVma.n){ va = 0; for (var q = vv.length - kVma.n; q < vv.length; q++) va += vv[q]; va /= kVma.n; }
      var vf = function(v){ return v == null ? '—' : Math.round(v).toLocaleString('en-US') + ' ' + kU(); };
      var volCmp = function(cur, base, cls){
        if (!base || cur == null) return '';
        var dv = cur - base, pc = dv / base * 100;
        return '<span class="pklgch ' + (dv >= 0 ? 'up' : 'down') + cls + '">' + (dv >= 0 ? '▲ +' : '▼ -') + Math.round(Math.abs(dv)).toLocaleString('en-US') + '（' + (pc >= 0 ? '+' : '') + pc.toFixed(1) + '%）</span>';
      };
      var mas = kMA.map(function(m, k){
        var s = null; if (cc.length >= m.n){ s = 0; for (var j = cc.length - m.n; j < cc.length; j++) s += cc[j]; s /= m.n; }
        // 2026-11-06 使用者：均線價格寫整數；低價股（100 元以下，例如 8.65、7.69）寫到小數點後一位
        return '<span class="pklgi"><s class="pklgms" style="background:' + KMA_COL[k] + '"></s><i>MA' + m.n + '</i><b>' + (s == null ? '—' : s.toFixed(s >= 100 ? 0 : 1)) + '</b></span>';
      }).join('');
      // 2026-12-26 Eddie（c5ba437c）：日期前面加股票代號＋名稱（取自個股頁標題）
      var pcN = document.querySelector('#pmodal .phl .pcode'), pnN = document.querySelector('#pmodal .phl .pname');
      var idTxt = '<b class="pklgid">' + esc(pcN ? pcN.textContent : String(id)) + (pnN && pnN.textContent ? ' ' + esc(pnN.textContent) : '') + '</b>';
      sdKeepMx(lg);
      lg.innerHTML = '<div class="pklg3' + kSumCls() + '">' +
        '<div class="pkc"><div class="pkch">' + idTxt + '<b class="pklgd">' + dTxt + '</b>' + (st ? '<span class="pklgst' + (st !== '收盤' ? ' live' : '') + '">・' + st + '</span>' : '') + '</div>' +
          '<div class="pkcv"><b class="pklgpx">' + fp(r[4]) + '</b>' +
            (chg == null ? '' : '<span class="pklgch ' + cl + '">' + (chg >= 0 ? '▲ +' : '▼ -') + dd(dif) + '（' + (chg >= 0 ? '+' : '') + chg.toFixed(2) + '%）</span>') + '</div>' +
          '<div class="pkcs">' + [lgi('開', fp(r[1])), lgi('高', fp(r[2])), lgi('低', fp(r[3]))].join('<i class="pklgs2"></i>') + '</div></div>' +
        '<div class="pkc"><div class="pkch"><span class="pkck">成交量</span></div>' +
          '<div class="pkcv"><b class="pklgpx">' + Math.round(r[5]).toLocaleString('en-US') + '</b><span class="pkcu">' + kU() + '</span>' +
            // 2026-11-06 使用者：兩個比較——大字後面跟前一根（昨日）比，下面那排跟「近 N 日均量」比
            volCmp(vv[vv.length - 1], vv.length >= 2 ? vv[vv.length - 2] : null, '') + '</div>' +
          '<div class="pkcs"><span class="pklgi"><i>近 ' + kVma.n + ' ' + biasU + '均量</i><b>' + vf(va) + '</b></span>' + volCmp(vv[vv.length - 1], va, ' sm') + '</div></div>' +
        '<div class="pkc"><div class="pkch"><span class="pkck">季線乖離（' + biasN() + ' ' + biasU + '）</span></div>' +
          '<div class="pkcv"><b class="pklgpx" style="color:' + (bias == null ? 'var(--text-dim)' : bias >= 0 ? '#1E9E5A' : '#E35252') + '">' + (bias == null ? '—' : bias.toFixed(2) + '%') + '</b></div>' +
          '<div class="pkcs">' + mas + '</div></div>' +
      '</div>';
      sdPlaceMx(lg);
      lgFix();
    };
    // 2026-11-06 使用者：滑鼠移動時左、中兩格寬度一直跳 → 寬度固定：只會變寬不會變窄（記住這檔看過最寬的），一打開就先用最寬的幾根量好
    var lgW = [0, 0];
    var lgFix = function(){
      var g = lg && lg.firstChild;
      if (!g || !g.children || g.children.length < 3 || window.innerWidth <= 900) return;
      for (var k = 0; k < 2; k++) lgW[k] = Math.max(lgW[k], Math.ceil(g.children[k].scrollWidth));
      if (!lgW[0] || !lgW[1]) return;                          // 還沒顯示在畫面上（量不到寬度）就先照內容排
      g.style.gridTemplateColumns = lgW[0] + 'px ' + lgW[1] + 'px minmax(0,1fr)';
    };
    var lgWarm = function(){
      if (!rows.length) return;
      var pick = function(f){ var b = -1, bv = -Infinity; rows.forEach(function(r, i){ var v = f(r, i); if (v != null && v > bv){ bv = v; b = i; } }); return b; };
      [pick(function(r){ return r[4]; }), pick(function(r){ return r[5]; }),
       pick(function(r, i){ return i ? Math.abs(r[4] - rows[i - 1][4]) : null; }),
       pick(function(r, i){ return i ? Math.abs((r[5] || 0) - (rows[i - 1][5] || 0)) : null; }),
       pick(function(r){ return -r[4]; })].forEach(function(i){ if (i >= 0) show(i, true); });
    };
    // 均量天數、均量線開關（工具列「均量」那格，2026-11-06 從摘要卡搬過來）
    var vmOn = document.getElementById('pkvmon'), vmN = document.getElementById('pkvman');
    var vmSave = function(){ try { localStorage.setItem('glacier_kvma', JSON.stringify(kVma)); } catch (er) {} vmaSet(); lgW = [0, 0]; lgWarm(); show(L); };
    if (vmOn) vmOn.onchange = function(){ kVma.on = vmOn.checked; vmSave(); };
    if (vmN){
      vmN.onchange = function(){ var n = Math.round(+vmN.value); if (!(n >= 2 && n <= 240)){ vmN.value = kVma.n; return; } kVma.n = n; vmSave(); };
      vmN.onkeydown = function(e){ if (e.key === 'Enter') vmN.blur(); };
    }

    // 均線價格（2026-11-06 使用者）：有開的均線，第二排列出這根 K 棒當下的均線值（盤中那根用現價算）；百分比／基準100 時均線藏起來，這排也不列
    var maRow = function(cc){
      if (kScale !== 'price') return '';
      var out = kMA.map(function(m, k){
        if (!m.on || cc.length < m.n) return '';
        var s = 0; for (var j = cc.length - m.n; j < cc.length; j++) s += cc[j];
        return '<span class="pklgi"><s class="pklgms" style="background:' + KMA_COL[k] + '"></s><i>MA' + m.n + '</i><b>' + (s / m.n).toFixed(2) + '</b></span>';
      }).join('');
      return out;
    };
    var kLive = null;
    lgWarm();
    show(L);
    var legMove = function(pm){
      var t = pm && pm.time;
      if (t && typeof t === 'object') t = t.year + '-' + ('0' + t.month).slice(-2) + '-' + ('0' + t.day).slice(-2);
      if (kLive && t === kLive.r[0]) return show('live');
      if (t != null && byT[t] != null) return show(byT[t], true);
      show(L);
    };
    ch.subscribeCrosshairMove(legMove);
    vch.subscribeCrosshairMove(legMove);              // 滑鼠在量那張圖上，上方的開高低收也跟著換日期
    // ── 盤中即時 K 棒（2026-11-03 使用者選 A）──
    // 盤中（今天的收盤資料還沒進來）每 5 秒拿這一檔的即時報價，畫「今天正在長的那根」與量，均線最後一點用現價重算。
    // 週K＝這一週那根跟著變。報價：盯盤範圍的直接用 RT.q，其他的跟報價程式要這一檔（本機版全市場都有；網站版只有盯盤股票）。
    // 只更新圖，不改 rows（畫線、測量照舊只看已收盤的 K 棒）；收盤資料進來後重新整理就是正式那根。
    // 2026-11-05 使用者：收盤了、11/05 的 K 棒還沒畫上去 → 收盤後到晚上收盤資料進來前，也用今天的收盤報價畫一根（畫好就不再重抓）
    var kLiveTick = function(){
      if (_US) return;
      if (typeof rtMarket !== 'function' || typeof rtView !== 'function' || !rtView() || !document.getElementById('pkchart')) return;
      if (!rtMarket() && (kLive || typeof rtHasToday !== 'function' || !rtHasToday())) return;
      var q = (typeof RT !== 'undefined' && RT.q && RT.q[id]) || null;
      if (q && q.p) return kLiveApply(q);
      if (typeof RT_URL !== 'string' || (typeof NO_LIVE !== 'undefined' && NO_LIVE)) return;
      fetch(RT_URL + id, {cache: 'no-store'}).then(function(r){ return r.ok ? r.json() : null; })
        .then(function(j){ var x = j && j.q && j.q[id]; if (x && x.p && _kChart === ch) kLiveApply(x); }).catch(function(){});
    };
    var kLiveApply = function(q){
      var today = rtToday(), last = rows[L], o = q.o || q.p, h = Math.max(q.h || q.p, q.p), l = Math.min(q.l || q.p, q.p), v = q.v || 0, bar;
      if (q.d && q.d.replace(/-/g, '') !== today.replace(/-/g, '')) return;      // 報價不是今天的（休市日）就不畫
      if (W){
        var mon = function(s){ if (MO) return s.slice(0, 7); var d = new Date(s + 'T00:00:00Z'); return new Date(d.getTime() - ((d.getUTCDay() + 6) % 7) * 864e5).toISOString().slice(0, 10); };   // 月K：同一個月就併進最後一根
        bar = mon(last[0]) === mon(today) && last[6] < today
          ? [last[0], last[1], Math.max(last[2], h), Math.min(last[3], l), q.p, last[5] + v, today]
          : [today, o, h, l, q.p, v, today];
      } else {
        if (last[0] >= today) return;                                       // 今天的收盤資料已經在了
        bar = [today, o, h, l, q.p, v];
      }
      // y＝今天的昨收（報價帶的；沒帶就用現價和漲跌反推）：日 K 晚上才補齊，盤中最後一根可能是好幾天前，不能拿它算今天的漲跌
      var qy = q.y != null ? +q.y : (q.chg != null ? q.p / (1 + q.chg / 100) : null);
      kLive = {r: bar, w: W && bar[0] === last[0], t: (q.t || '').slice(0, 5), y: qy};
      cs.update({time: bar[0], open: bar[1], high: bar[2], low: bar[3], close: bar[4]});
      vs.update({time: bar[0], value: bar[5], color: bar[4] >= bar[1] ? 'rgba(224,57,62,.45)' : 'rgba(20,160,106,.45)'});
      // 均線最後一點：用前 n-1 根收盤＋現價
      var CC = kLive.w ? C.slice(0, L).concat([bar[4]]) : C.concat([bar[4]]);
      kMA.filter(function(m){ return m.on; }).forEach(function(m, k){
        var sr = maS[k];
        if (!sr || CC.length < m.n) return;
        var s = 0; for (var i = CC.length - m.n; i < CC.length; i++) s += CC[i];
        sr.update({time: bar[0], value: +(s / m.n).toFixed(2)});
      });
      show(L);
    };
    if (window._kLiveT) clearInterval(window._kLiveT);
    window._kLiveT = setInterval(kLiveTick, 5000);
    setTimeout(kLiveTick, 300);
    // ── 基準100／報酬率比較 ──
    // lightweight-charts 的價格軸模式 3＝IndexedTo100：每條線都以畫面最左邊那一根＝100，拖曳、縮放時自動重算
    var applyIdx = function(){
      var on = kScale !== 'price';
      // lightweight-charts 價格軸模式：0 一般、2 百分比（最左邊那根＝0%）、3 基準100（最左邊那根＝100）
      ch.priceScale('right').applyOptions({mode: kScale === 'pct' ? 2 : kScale === 'idx' ? 3 : 0});
      // 百分比／基準100 時每條線各自以自己最左邊那一點起算，均線、自動頸線會跟 K 棒錯開 → 先藏起來
      maS.forEach(function(x){ x.applyOptions({visible: !on}); });
      if (typeof nk !== 'undefined' && nk) nk.applyOptions({visible: !on});
      if (typeof nkb !== 'undefined' && nkb) nkb.applyOptions({visible: !on});
      // 比較線：價格模式下跟 K 棒擺在同一個價格軸沒有意義 → 藏起來（清單留著，切回百分比就出現）
      cmpSer.forEach(function(x){ x.sr.applyOptions({visible: on && kCmpHide.indexOf(x.c) < 0}); });
      if (mb) [].forEach.call(mb.querySelectorAll('[data-ks]'), function(b){ b.classList.toggle('on', b.getAttribute('data-ks') === kScale); });
      var cl = document.getElementById('pkcmpl'); if (cl) cl.classList.toggle('off', !on);
    };
    var cmpSer = [];
    var drawCmp = function(){
      cmpSer.forEach(function(x){ try { ch.removeSeries(x.sr); } catch (e) {} }); cmpSer = [];
      var cl = document.getElementById('pkcmpl');
      if (cl) cl.innerHTML = kCmp.map(function(c, k){
        var hid = kCmpHide.indexOf(c) >= 0;
        return '<span class="pkcmpc' + (hid ? ' hid' : '') + '" style="border-color:' + KCMP_COL[k % KCMP_COL.length] + ';color:' + KCMP_COL[k % KCMP_COL.length] + '">' +
               esc(c + (function(){ var n = typeof stockName === 'function' && stockName(c); return n && n !== c ? ' ' + n : ''; })()) +
               '<button data-cmpeye="' + k + '" title="' + (hid ? '顯示' : '隱藏') + '這條線">' + (hid ? '◌' : '◉') + '</button>' +
               '<button data-cmprm="' + k + '" title="移除">✕</button></span>';
      }).join('');
      if (cl) [].forEach.call(cl.querySelectorAll('[data-cmprm]'), function(b){
        b.onclick = function(){ kCmp.splice(+b.getAttribute('data-cmprm'), 1); kSaveCmp(); drawCmp(); applyIdx(); };
      });
      if (cl) [].forEach.call(cl.querySelectorAll('[data-cmpeye]'), function(b){
        b.onclick = function(){
          var c = kCmp[+b.getAttribute('data-cmpeye')], j = kCmpHide.indexOf(c);
          if (j >= 0) kCmpHide.splice(j, 1); else kCmpHide.push(c);
          kSaveHide(); drawCmp();
        };
      });
      kCmp.forEach(function(c, k){
        kData(c, function(rws){
          if (!rws || _kChart !== ch) return;
          var rr = W ? kWeekly(rws, MO) : rws, own = {};
          // 2026-12-10 同事回報（對內版 Radar 查出）：比較股有、這檔沒有的交易日會被加進 K 線那張的時間軸，成交量那張沒有，上下就錯開好幾天
          // （價格模式下比較線藏起來看不到，日期還在）→ 比較線只畫這檔自己有的日期
          // 週K／月K：兩檔同一週（月）的第一個交易日可能不同 → 用「哪一週（月）」對，畫在這檔那一根的日期上
          var pk = function(d){ if (!W) return d; if (MO) return d.slice(0, 7); var t = new Date(d + 'T00:00:00Z'); return new Date(t.getTime() - ((t.getUTCDay() + 6) % 7) * 864e5).toISOString().slice(0, 10); };
          rows.forEach(function(r){ own[pk(r[0])] = r[0]; });
          var sr = ch.addLineSeries({color: KCMP_COL[k % KCMP_COL.length], lineWidth: 2, priceLineVisible: false, lastValueVisible: true,
                                     title: c, crosshairMarkerVisible: false});
          sr.setData(rr.filter(function(r){ return own[pk(r[0])]; }).map(function(r){ return {time: own[pk(r[0])], value: r[4]}; }));
          cmpSer.push({c: c, sr: sr});
          applyIdx();
        });
      });
      applyIdx();
    };
    cmpFixSaved();
    drawCmp();
    var ci = document.getElementById('pkcmpi'), ca = document.getElementById('pkcmpadd');
    var cmpMsg = function(t){ var e = document.getElementById('pkcmpmsg'); if (e) e.textContent = t; };
    var addCmp = function(){
      var v = (ci.value || '').trim();
      cmpMsg('');
      if (!v) return;
      var f = cmpFind(v);
      if (!f.length) return cmpMsg('找不到「' + v + '」');
      if (f.length > 1) return cmpMsg('符合的有 ' + f.length + ' 檔：' + f.slice(0, 5).map(function(x){ return x[0] + ' ' + x[1]; }).join('、') + (f.length > 5 ? '…' : ''));
      var c = f[0][0];
      if (c === id) return cmpMsg('這就是目前這一檔');
      // 先確定有股價才存，不然只會多一個名牌、圖上沒有線
      kData(c, function(rws){
        if (_kChart !== ch) return;
        if (!rws || !rws.length) return cmpMsg('找不到「' + v + '」的股價');
        if (kCmp.indexOf(c) < 0){ if (kCmp.length >= 5) kCmp.shift(); kCmp.push(c); kSaveCmp(); }
        var j = kCmpHide.indexOf(c); if (j >= 0){ kCmpHide.splice(j, 1); kSaveHide(); }
        if (kScale === 'price'){ kScale = 'pct'; kSaveScale(); }      // 加比較＝自動換成百分比（同 TradingView）
        ci.value = ''; drawCmp();
      });
    };
    if (ca) ca.onclick = addCmp;
    if (ci) ci.onkeydown = function(e){ if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229) addCmp(); };

    // ── 測量（2026-10-27 改成 TradingView 那樣）：按住滑鼠拖一個框，放開就定住；也可以點一下、移動、再點一下。
    // 框裡顯示：漲跌（元、%）、幾根K棒、幾天、這段的成交量。漲紅框、跌綠框（台股習慣，TradingView 是藍／紅）。
    // 不存檔：再拖一次就換新的，按「測量」關掉就清掉。測量中圖不會被拖著跑（滑鼠按下先被這裡接走）。
    var NSM = 'http://www.w3.org/2000/svg', msvg = document.createElementNS(NSM, 'svg');
    msvg.setAttribute('class', 'ulsvg'); box.appendChild(msvg);
    var m1 = null, m2 = null, mHover = null, mDrag = false, mDown = null, tsM = ch.timeScale();
    var mSn = null;   // 測量時滑鼠附近能吸的價位（金色圓圈）
    var mPt = function(x, y){
      // 2026-11-06 使用者：測量也吃磁鐵（跟趨勢線、水平線同一套：離開高低收 12 像素內就吸過去）
      var sn = _ulSnap && box._snapAt ? box._snapAt(x, y) : null;
      if (sn) return {i: Math.max(0, Math.min(rows.length - 1, sn.ki)), p: sn.p, x: sn.x, y: sn.y};
      var lg = tsM.coordinateToLogical(x), p = cs.coordinateToPrice(y);
      if (lg == null || p == null) return null;
      var i = Math.max(0, Math.min(rows.length - 1, Math.round(lg)));
      return {i: i, p: p, x: x, y: y};
    };
    var mEl = function(tag, at){ var e = document.createElementNS(NSM, tag); at.forEach(function(k){ e.setAttribute(k[0], k[1]); }); msvg.appendChild(e); return e; };
    var tw = function(t, fs){ var w = 0; for (var k = 0; k < t.length; k++) w += t.charCodeAt(k) > 255 ? fs : fs * .56; return w; };
    var mDraw = function(){
      while (msvg.firstChild) msvg.removeChild(msvg.firstChild);
      if (_kMeasOn && mSn){
        mEl('circle', [['cx', mSn.x], ['cy', mSn.y], ['r', 7], ['fill', 'rgba(176,151,101,.25)'], ['stroke', '#9a7a3f'], ['stroke-width', 2]]);
        var st = mEl('text', [['x', mSn.x + 11], ['y', mSn.y - 9], ['font-size', 12], ['font-weight', 700], ['fill', '#7a5a1e'], ['paint-order', 'stroke'], ['stroke', '#fff'], ['stroke-width', 3]]);
        st.textContent = mSn.lab + ' ' + mSn.p;
      }
      var a = m1, b = m2 || mHover;
      if (!_kMeasOn || !a || !b) return;
      var up = b.p >= a.p, col = up ? '#e0393e' : '#14a06a';
      var x = Math.min(a.x, b.x), y = Math.min(a.y, b.y), w = Math.abs(b.x - a.x), h = Math.abs(b.y - a.y);
      mEl('rect', [['x', x], ['y', y], ['width', w], ['height', h], ['fill', col], ['fill-opacity', .14], ['stroke', col], ['stroke-width', 1]]);
      // 框中間的十字箭頭（看得出方向）
      var cx = x + w / 2, cy = y + h / 2;
      mEl('line', [['x1', cx], ['y1', a.y], ['x2', cx], ['y2', b.y], ['stroke', col], ['stroke-width', 1.2]]);
      mEl('line', [['x1', a.x], ['y1', cy], ['x2', b.x], ['y2', cy], ['stroke', col], ['stroke-width', 1.2]]);
      var i1 = Math.min(a.i, b.i), i2 = Math.max(a.i, b.i);
      var dp = b.p - a.p, pct = dp / a.p * 100, nb = i2 - i1;
      var nd = Math.round((new Date(rows[i2][0] + 'T00:00:00') - new Date(rows[i1][0] + 'T00:00:00')) / 864e5);
      var vol = 0; for (var k = i1 + 1; k <= i2; k++) vol += rows[k][5] || 0;   // 起點那根不算（跟 TradingView 一樣算「之後」的量）
      var vs = vol >= 1e4 ? (vol / 1e4).toFixed(vol >= 1e5 ? 0 : 1) + ' 萬' + kU() : Math.round(vol).toLocaleString('en-US') + ' ' + kU();
      // 百分比／基準100 時價格軸不是股價 → 只顯示 %
      var idxMode = kScale !== 'price';
      var l1 = (idxMode ? '' : (dp >= 0 ? '+' : '') + dp.toFixed(2) + '（') + (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%' + (idxMode ? '' : '）');
      var l2 = nb + ' 根' + (W ? '週 K' : 'K 棒') + '・' + nd + ' 天';
      var l3 = '成交量 ' + vs;
      var FS = 12.5, bw = Math.max(tw(l1, 13.5), tw(l2, FS), tw(l3, FS)) + 18, bh = 58;
      var bx = Math.max(2, Math.min(box.clientWidth - 60 - bw, cx - bw / 2));
      var by = up ? y - bh - 6 : y + h + 6;
      if (by < 2) by = y + h + 6; if (by + bh > box.clientHeight - 2) by = Math.max(2, y - bh - 6);
      mEl('rect', [['x', bx], ['y', by], ['width', bw], ['height', bh], ['rx', 5], ['fill', col]]);
      [[l1, 13.5, 700, 18], [l2, FS, 400, 35], [l3, FS, 400, 51]].forEach(function(t){
        mEl('text', [['x', bx + bw / 2], ['y', by + t[3]], ['text-anchor', 'middle'], ['font-size', t[1]], ['font-weight', t[2]], ['fill', '#fff']]).textContent = t[0];
      });
    };
    var mXY = function(e){ var r = box.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    var mOnDown = function(e){
      if (!_kMeasOn || e.button !== 0) return;
      if (e.target && e.target.closest && e.target.closest('button,input,select,a')) return;   // 右下角「復原」等按鈕照常能按
      var q = mXY(e);
      if (q[0] > box.clientWidth - 60) return;                 // 價格軸那一條留給縮放
      e.stopPropagation(); e.preventDefault();                 // 不讓圖跟著拖
      var P = mPt(q[0], q[1]); if (!P) return;
      if (m1 && !m2 && !mDrag){ m2 = P; mDraw(); return; }     // 點兩下模式的第二點
      m1 = P; m2 = null; mHover = null; mDrag = true; mDown = q; mDraw();
    };
    var mOnMove = function(e){
      if (!_kMeasOn) return;
      var q = mXY(e);
      mSn = _ulSnap && box._snapAt && q[0] < box.clientWidth - 60 ? box._snapAt(q[0], q[1]) : null;
      if (m1 && !m2) mHover = mPt(q[0], q[1]);
      mDraw();
    };
    var mOnUp = function(e){
      if (!_kMeasOn || !mDrag) return;
      mDrag = false;
      var q = mXY(e);
      if (Math.abs(q[0] - mDown[0]) + Math.abs(q[1] - mDown[1]) > 6){ m2 = mPt(q[0], q[1]); mDraw(); }   // 有拖＝定住；沒拖＝等第二下
    };
    box.addEventListener('pointerdown', mOnDown, true); box.addEventListener('mousedown', mOnDown, true);
    box.addEventListener('pointermove', mOnMove, true);
    window.addEventListener('pointerup', mOnUp, true);
    if (mb) [].forEach.call(mb.querySelectorAll('[data-kt]'), function(b){
      b.onclick = function(){
        var t = b.getAttribute('data-kt');
        if (t === 'meas'){
          _kMeasOn = !_kMeasOn; m1 = m2 = mHover = mSn = null; mDrag = false; mDraw();
          b.classList.toggle('on', _kMeasOn); box.classList.toggle('drawing', _kMeasOn);
        }
        if (t === 'bench' && typeof cmpOpenStock === 'function') cmpOpenStock(id, window.KDM && KDM[id] === 'otc' ? 'otc' : 'tx');
      };
    });
    var pickCb = document.getElementById('pkpick');
    if (pickCb) pickCb.onchange = function(){
      kPickOn = pickCb.checked; try { localStorage.setItem('glacier_kpick', kPickOn ? '1' : '0'); } catch (e) {}
      pkS.forEach(function(s){ s.applyOptions({visible: pkOn()}); });
      vch.priceScale('right').applyOptions({scaleMargins: {top: 0.08, bottom: pkOn() ? 0.42 : 0.04}});
      if (kVOff() && window.pkVolApply){ window.pkVolApply(); }   // 量關著：色帶開／關，量那張跟著出現／消失
      var pl = document.querySelector('#pkvleg .pkvpk'); if (pl) pl.style.display = pkOn() ? '' : 'none';
    };
    var zplSel = document.getElementById('pkzpl');
    if (zplSel) zplSel.onchange = function(){
      // 2026-12-23 使用者：選單加「不顯示」——選了就把量下面的色帶收掉，成交量圖下面直接接日期
      if (zplSel.value === '-1'){ if (pickCb){ pickCb.checked = false; pickCb.onchange(); } return; }
      if (!kPickOn){ kPickOn = true; try { localStorage.setItem('glacier_kpick', '1'); } catch (e) {} }
      try { localStorage.setItem('glacier_kzp_l', zplSel.value); } catch (e) {} kDraw(box, rowsD, id);
    };
    // 2026-12-26 Eddie（b2a5b54e）：點「我的條件」膠囊＝隱藏／顯示量下面的色帶（跟勾選框、下拉「不顯示」同步）
    var capSync = function(){
      var cap = document.querySelector('#pkvleg .pkvcap'); if (!cap) return;
      cap.style.opacity = kPickOn ? '' : '.5'; cap.style.cursor = 'pointer'; cap.style.userSelect = 'none';
      cap.title = kPickOn ? '點一下隱藏量下面的條件色帶' : '點一下顯示量下面的條件色帶';
      if (zplSel){ var hasOff = !!zplSel.querySelector('option[value="-1"]'); zplSel.value = (!kPickOn && hasOff) ? '-1' : String(kZpLi() >= 0 ? kZpLi() : 0); }
    };
    // 2026-12-26 Eddie（b2a5b54e）：點「我的條件」膠囊＝隱藏／顯示量下面的色帶（跟勾選框、下拉「不顯示」同步）
    if (pickCb){
      var pkvlg = document.getElementById('pkvleg');
      if (pkvlg) pkvlg.onclick = function(e){
        var t = e.target; if (!(t && t.closest && t.closest('.pkvcap'))) return;
        pickCb.checked = !kPickOn; pickCb.onchange(); capSync();
      };
      capSync();
    }
    var triCb = document.getElementById('pktri');
    if (triCb) triCb.onchange = function(){
      kTriOn = triCb.checked; try { localStorage.setItem('glacier_ktri', kTriOn ? '1' : '0'); } catch (e) {}
      mkSet();
      var tl = document.querySelector('#pkvleg .pkvtri'); if (tl) tl.style.display = kTriOn ? '' : 'none';
    };
    // 刻度（2026-12-23 使用者 Eddie 4365e960）：對價格軸上的最新價標籤（黃框）按右鍵，選價格／百分比／基準100
    var ksSet = function(k){ kScale = k; kSaveScale(); applyIdx(); m1 = m2 = mHover = null; mDraw(); show(L); };
    var ksClose = function(){ var o = document.getElementById('pkksmenu'); if (o) o.remove(); document.removeEventListener('mousedown', ksOut, true); document.removeEventListener('keydown', ksKey, true); window.removeEventListener('blur', ksClose); };
    var ksOut = function(e){ var o = document.getElementById('pkksmenu'); if (!o || !o.contains(e.target)) ksClose(); };
    var ksKey = function(e){ if (e.key === 'Escape') ksClose(); };
    if (mb) [].forEach.call(mb.querySelectorAll('[data-ks]'), function(b){ b.onclick = function(){ ksSet(b.getAttribute('data-ks')); [].forEach.call(mb.querySelectorAll('[data-ks]'), function(x){ x.classList.toggle('on', x === b); }); }; });
    var ksOpts = [['price', '價格', '一般的股價'], ['pct', '百分比', '畫面最左邊那根＝0%，看漲跌了幾 %（比較股票時用）'], ['idx', '基準100', '畫面最左邊那根＝100，看漲了幾 %']];
    var ksMenu = function(e){
      var r = box.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      var px = kLive ? kLive.r[4] : C[L], yy = cs.priceToCoordinate(px);
      // 2026-12-23 使用者：名單內的人，價格軸任何位置按右鍵都能換刻度（原本要剛好按在最新價標籤上，按偏了會跳出瀏覽器的右鍵選單）
      if (x < box.clientWidth - ch.priceScale('right').width() || (!sdOK() && (yy == null || Math.abs(y - yy) > 12))) return;
      e.preventDefault(); e.stopPropagation(); ksClose();
      var m = document.createElement('div'); m.id = 'pkksmenu'; m.className = 'pkksmenu';
      m.innerHTML = '<div class="pkksh">刻度</div>' + ksOpts.map(function(o){ return '<button type="button" data-ks="' + o[0] + '" title="' + o[2] + '"' + (kScale === o[0] ? ' class="on"' : '') + '>' + o[1] + '</button>'; }).join('');
      document.body.appendChild(m);
      m.style.left = Math.max(4, Math.min(e.clientX, innerWidth - m.offsetWidth - 4)) + 'px';
      m.style.top = Math.max(4, Math.min(e.clientY, innerHeight - m.offsetHeight - 4)) + 'px';
      [].forEach.call(m.querySelectorAll('[data-ks]'), function(b){ b.onclick = function(){ ksClose(); ksSet(b.getAttribute('data-ks')); }; });
      document.addEventListener('mousedown', ksOut, true); document.addEventListener('keydown', ksKey, true); window.addEventListener('blur', ksClose);
    };
    if (box._kCtx) box.removeEventListener('contextmenu', box._kCtx, true);
    box._kCtx = ksMenu; box.addEventListener('contextmenu', ksMenu, true);

    ulSetup(ch, cs, rows, id, box, rowsD, W, wOf, noScale);
    (function(){
      var um = document.getElementById('ulmid');
      if (!um || !mb) return;
      var mt = mb.querySelector('.pktools'), cp = mb.querySelector('.pkcmp');
      if (mt) um.appendChild(mt);
      var msb = mt && mt.querySelector('[data-kt=meas]'), sl = document.querySelector('#ulbar .ulsnl');
      if (msb && sl) sl.parentNode.insertBefore(msb, sl);
      if (cp){
        var w = document.createElement('span');
        w.className = 'kdd cmpdd';
        w.innerHTML = '<button class="kddb ulx" type="button" title="比較：把別檔的走勢疊到同一張圖（最多 5 檔）' + (kCmp.length ? '，目前疊了 ' + kCmp.length + ' 檔' : '') + '">' + (sdOK() ? '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4"/></svg>' + (kCmp.length ? '<b class="kcn">' + kCmp.length + '</b>' : '') : '⇄ 比較' + (kCmp.length ? '（' + kCmp.length + '）' : '')) + '</button><div class="kddm"></div>';
        w.querySelector('.kddm').appendChild(cp);
        um.appendChild(w);
      }
      // 2026-11-30 使用者：比較旁邊加一顆書籤膠囊，點開列出同一個子產業的公司，點一下直接換成那一檔
      var psec = _US ? usPeerSec(id) : typeof secOfStock === 'function' ? secOfStock(id) : null;
      var pz = _US ? usPeerZ(id) : psec && (D.sectors || []).filter(function(z){ return z.name === psec; })[0];
      if (pz && pz.stocks && pz.stocks.length > 1){
        var pw = document.createElement('span');
        pw.className = 'kdd pkpeerdd';
        var pl = pz.stocks.slice().sort(function(a, b){ return (b.chg == null ? -999 : b.chg) - (a.chg == null ? -999 : a.chg); });
        pw.innerHTML = '<button class="kddb ulx pkpeerb" type="button" title="同子產業的公司（點一下換成那一檔）">' +
          '<svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><path d="M5 2.5h10a1 1 0 0 1 1 1V17.5l-6-3.6-6 3.6V3.5a1 1 0 0 1 1-1z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M7 7h6M7 10h6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg></button>' +
          '<div class="kddm pkpeerm"><div class="kddh">' + esc(psec) + '（' + pz.stocks.length + ' 檔）</div>' + pl.map(function(x){
            var c = x.chg, cs = c == null ? '' : (c > 0 ? 'up' : c < 0 ? 'down' : '');
            return '<button type="button" class="pkpeeri' + (x.id === id ? ' on' : '') + '" data-pkpeer="' + esc(x.id) + '"><b>' + esc(x.name || stockName(x.id)) + '</b><span>' + esc(x.id) + '</span>' +
              '<em class="' + cs + '">' + (c == null ? '—' : (c > 0 ? '+' : '') + (+c).toFixed(2) + '%') + '</em></button>';
          }).join('') + '</div>';
        um.appendChild(pw);
      }
    })();
    if (mb) sdWide(mb, true);
    kRelayAll();
    requestAnimationFrame(kRelayAll);
    if (window.ResizeObserver){
      _kRO = new ResizeObserver(function(){ if (_kChart && box.clientWidth){ _kChart.applyOptions({width: box.clientWidth}); if (_kVol) _kVol.applyOptions({width: box.clientWidth}); } });
      _kRO.observe(box);
    }
  }

  // 手畫線（2026-10-25）：存取在 template 的 ulGet/ulSet/ulVal…；這裡只管圖上怎麼畫、怎麼點
  // 2026-10-25 使用者錄影示範要的是 TradingView 那種：點第一點後線跟著滑鼠走，點第二點定下來；
  // 點可以落在最後一根 K 棒右邊的空白（未來），畫出來是「兩點之間的線段」。
  // 所以線不用 lightweight-charts 的 series 畫（series 沒辦法畫到沒有 K 棒的未來），改用蓋在圖上的 SVG，
  // 每次縮放／拖曳／滑鼠移動就把（第幾根K棒, 價格）換算成畫面座標重畫。
  // 一個點存成 [日期, 價格, 偏移]：日期＝最接近的那根日K，偏移＝往右多幾根（點在未來時 >0）。
  // 判斷突破用的「今天的線值」：線段沒畫到今天就順著同一個斜率延伸（圖上用虛線表示延伸的部分）。
  var _ulMode = null, _ulFirst = null, _ulSnap = false, _ulTimer = null;
  var _ulClip = null;   // 2026-12-07 使用者：Ctrl+C 複製的線（換別檔也能貼，日期要在那檔的 K 線範圍內）
  document.addEventListener('click', function(e){
    var pp = e.target.closest && e.target.closest('[data-pkpeer]');
    if (pp){
      [].forEach.call(document.querySelectorAll('.kdd.open'), function(x){ x.classList.remove('open'); });
      if (!pp.classList.contains('on')){ if (_US) openUS(pp.getAttribute('data-pkpeer')); else open(pp.getAttribute('data-pkpeer'), false); }
      return;
    }
    var b = e.target.closest && e.target.closest('.kddb'), opened = document.querySelectorAll('.kdd.open');
    if (b){
      var d = b.closest('.kdd'), was = d.classList.contains('open');
      [].forEach.call(opened, function(x){ x.classList.remove('open'); });
      if (!was){ d.classList.add('open'); kddFit(d); var inp = d.querySelector('.pkcmpi'); if (inp) setTimeout(function(){ inp.focus(); }, 0); }
      return;
    }
    if (!(e.target.closest && e.target.closest('.kddm'))) [].forEach.call(opened, function(x){ x.classList.remove('open'); });
  });
  // 2026-11-23 使用者：均線「設定」框在手機／平板右邊被切（框固定 557px 寬、從按鈕往右長）。
  // 打開時才量：超出外層可視範圍就往左挪、比可視範圍還寬就限寬換行；沒超出的下拉框（含電腦版）完全不動
  function kddFit(d){
    var m = d.querySelector('.kddm'); if (!m) return;
    m.style.transform = ''; m.style.maxWidth = '';
    var L = 8, R = window.innerWidth - 8, c = m.parentElement;
    while (c && c !== document.body && getComputedStyle(c).overflowX === 'visible') c = c.parentElement;
    if (c && c !== document.body){ var cr = c.getBoundingClientRect(); L = Math.max(L, cr.left + 4); R = Math.min(R, cr.right - 4); }
    if (R - L < 120) return;
    var r = m.getBoundingClientRect();
    if (r.width > R - L){ m.style.maxWidth = (R - L) + 'px'; r = m.getBoundingClientRect(); }
    var dx = r.right > R ? R - r.right : 0;
    if (r.left + dx < L) dx = L - r.left;
    if (dx) m.style.transform = 'translateX(' + Math.round(dx) + 'px)';
  }
  function ulSetup(ch, cs, rows, id, box, rowsD, W, wOf, noScale){
    if (typeof ulGet !== 'function') return;
    if (_ulTimer){ clearInterval(_ulTimer); _ulTimer = null; }
    var ix = {}; rowsD.forEach(function(r, i){ ix[r[0]] = i; });   // 線一律用日K的位置算
    var Lb = rowsD.length - 1, ts = ch.timeScale(), hover = null;
    var hint = function(t){ var h = document.getElementById('ulhint'); if (h) h.textContent = t || ''; };
    var NS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('class', 'ulsvg');
    box.appendChild(svg);
    var kOf = function(P){ var k = ix[P[0]]; return k == null ? null : k + (P[2] || 0); };
    var toLg = function(kd){                                    // 日K位置 → 圖上的 logical（週K 換成第幾週）
      if (!W) return kd;
      if (kd > Lb) return wOf[rowsD[Lb][0]] + (kd - Lb) / 5;
      var ki = Math.max(0, Math.floor(kd));
      return wOf[rowsD[ki][0]] + (kd - ki) / 5;
    };
    var valAt = function(L, kd){
      var ka = kOf(L.a), kb = kOf(L.b);
      if (ka == null || kb == null) return null;
      return ka === kb ? L.a[1] : L.a[1] + (L.b[1] - L.a[1]) / (kb - ka) * (kd - ka);
    };
    // logicalToCoordinate 對「有小數」或「超過最後一根」會回 0，自己用整數位置＋K棒間距推算
    var LgMax = rows.length - 1;
    var lgToX = function(lg){
      var base = Math.max(1, Math.min(LgMax, Math.floor(lg)));
      var x0 = ts.logicalToCoordinate(base), xp = ts.logicalToCoordinate(base - 1);
      return (x0 == null || xp == null) ? null : x0 + (lg - base) * (x0 - xp);
    };
    var xy = function(kd, p){
      var x = lgToX(toLg(kd)), y = cs.priceToCoordinate(p);
      return (x == null || y == null) ? null : [x, y];
    };
    var el = function(tag, at){ var e = document.createElementNS(NS, tag); for (var k in at) e.setAttribute(k, at[k]); svg.appendChild(e); return e; };
    var _ed = null;                                              // 編輯中：{i: 第幾條, L: 預覽中的線}
    var selI = -1;                                               // 選取中的線（剛畫好、剛貼上、點過的）：Ctrl+C／Delete 的對象
    var hlPL = [], hlSig = '';
    var hlAxis = function(){
      // 2026-11-06 使用者：鎖頭也搬到右邊價格軸（價格標籤旁邊的小字）
      var ps = ulRW(id).map(function(L, i){ var M = _ed && _ed.i === i ? _ed.L : L; return L.t === 'hl' ? [+M.a[1], M.lk ? 1 : 0] : null; })
        .concat(ulRO(id).map(function(L){ return L.t === 'hl' ? [+L.a[1], L.lk ? 1 : 0] : null; })).filter(function(v){ return v && v[0] > 0; });
      var sg = ps.map(function(v){ return v.join(':'); }).join(',');
      if (sg === hlSig) return;
      hlSig = sg;
      hlPL.forEach(function(x){ try { cs.removePriceLine(x); } catch (e) {} });
      hlPL = ps.map(function(v){ return cs.createPriceLine({price: v[0], color: UL_T.hl[1], lineWidth: 1, lineVisible: false, axisLabelVisible: true, title: v[1] ? '🔒' : ''}); });
    };
    var redraw = function(){
      while (svg.firstChild) svg.removeChild(svg.firstChild);
      hlAxis();
      // 共用線（2026-10-31）：不能改的人看到的是唯讀線，自己的線變淡、標「我的」，只有自己看得到
      var RO = ulRO(id), faint = RO.length ? .45 : 1;
      var drawOne = function(L, sel, pre, op){
        if (L.t === 'hl'){                                      // 水平線：整張圖寬（價格軸不畫），價位標在左邊
          var yh = cs.priceToCoordinate(L.a[1]), wh = box.clientWidth - (cs.priceScale().width() || 0), ch2 = UL_T.hl[1];
          if (yh == null) return;
          el('line', {x1: 0, y1: yh, x2: wh, y2: yh, stroke: ch2, 'stroke-width': sel ? 3 : 1.8, opacity: op});
          // 2026-11-06 使用者：水平線、趨勢線在圖上都不寫字，只畫線（價位看右邊價格軸、下面的線清單）
          return;
        }
        var ka = kOf(L.a), kb = kOf(L.b);
        if (ka == null || kb == null) return;
        var A = xy(ka, L.a[1]), B = xy(kb, L.b[1]), c = UL_T[L.t][1];
        if (!A || !B) return;
        el('line', {x1: A[0], y1: A[1], x2: B[0], y2: B[1], stroke: c, 'stroke-width': sel ? 3.2 : 2.2, opacity: op});
        // 2026-11-06 使用者：趨勢線不要自動延伸成射線，範圍就是點的那兩點（原本沒畫到今天的部分用虛線延伸）
        var end = kb >= ka ? B : A, pEnd = kb >= ka ? L.b[1] : L.a[1];
        el('circle', {cx: A[0], cy: A[1], r: sel ? 5.5 : 3.5, fill: '#fff', stroke: c, 'stroke-width': 1.6, opacity: op});
        el('circle', {cx: B[0], cy: B[1], r: sel ? 5.5 : 3.5, fill: '#fff', stroke: c, 'stroke-width': 1.6, opacity: op});
        var v = +pEnd;
        // 線尾不寫字（2026-11-06 使用者：畫線就好）
      };
      ulRW(id).forEach(function(L0, li){
        var sel = !!(_ed && _ed.i === li) || (!_ed && selI === li);
        drawOne(_ed && _ed.i === li ? _ed.L : L0, sel, RO.length ? '我的 ' : '', faint);
      });
      RO.forEach(function(L){ drawOne(L, false, '共用 ', 1); });
      // 2026-11-05 使用者：吸附看不出來 → 畫線模式下，滑鼠附近能吸的價位先畫金色圓圈＋「最高 2,320」，預覽線也吸過去（點下去就是那裡）
      var sn = _ulMode && hover && _ulSnap && snapAt ? snapAt(hover[0], hover[1]) : null;
      var to = sn ? [sn.x, sn.y] : hover;
      if (_ulMode && _ulFirst && to){                           // 第一點定了、還沒點第二點：線跟著滑鼠
        var P = xy(kOf(_ulFirst), _ulFirst[1]);
        if (P) el('line', {x1: P[0], y1: P[1], x2: to[0], y2: to[1], stroke: UL_T[_ulMode][1], 'stroke-width': 2, 'stroke-dasharray': '6 4'});
        if (P) el('circle', {cx: P[0], cy: P[1], r: 4, fill: '#fff', stroke: UL_T[_ulMode][1], 'stroke-width': 1.8});
      }
      if (sn){
        el('circle', {cx: sn.x, cy: sn.y, r: 7, fill: 'rgba(176,151,101,.25)', stroke: '#9a7a3f', 'stroke-width': 2});
        var tx = el('text', {x: sn.x + 11, y: sn.y - 9, 'font-size': 12, 'font-weight': 700, fill: '#7a5a1e', 'paint-order': 'stroke', stroke: '#fff', 'stroke-width': 3});
        tx.textContent = sn.lab + ' ' + sn.p;
      }
    };
    var list = function(){
      var Ls = ulRW(id), li = document.getElementById('ullist');
      if (!li) return;
      var by = (typeof UL_SH !== 'undefined' && UL_SH.by[id]) || null;
      li.innerHTML = ulRO(id).map(function(L){
        var v = valAt(L, Lb);
        return '<span style="background:' + UL_T[L.t][1] + '" title="共用線' + (by ? '，' + esc(by[1]) + ' 更新' : '') + '">共用 ' + UL_T[L.t][0] + ' 今天 ' + (v == null ? '' : v.toFixed(2)) + '</span>';
      }).join('') + Ls.map(function(L, k){
        var v = L.t === 'hl' ? +L.a[1] : +((kOf(L.b) >= kOf(L.a) ? L.b : L.a)[1]);
        return '<span style="background:' + UL_T[L.t][1] + '" data-uled="' + k + '" title="點一下編輯">' + UL_T[L.t][0] + ' ' + (v == null || v < 0 ? '' : v.toFixed(2)) +
               (L.t === 'hl' ? '<button data-ullk="' + k + '" title="' + (L.lk ? '已鎖定，點一下解鎖' : '點一下鎖定（不能拖動）') + '">' + (L.lk ? '🔒' : '🔓') + '</button>' : '') +
               '<button data-ulrm="' + k + '" title="刪掉這條">✕</button></span>';
      }).reverse().join('');   // 2026-11-06 使用者：最新畫的排最左邊
      [].forEach.call(li.querySelectorAll('[data-ulrm]'), function(b){
        b.onclick = function(ev){ ev.stopPropagation(); var a = ulRW(id); a.splice(+b.getAttribute('data-ulrm'), 1); ulSet(id, a); list(); redraw(); };
      });
      [].forEach.call(li.querySelectorAll('[data-ullk]'), function(b){
        b.onclick = function(ev){ ev.stopPropagation(); var a = ulRW(id), L = a[+b.getAttribute('data-ullk')]; if (!L) return;
          if (L.lk) delete L.lk; else L.lk = 1; ulSet(id, a); list(); redraw(); hint(L.lk ? '水平線已鎖定' : '水平線已解鎖'); };
      });
      [].forEach.call(li.querySelectorAll('[data-uled]'), function(b){
        b.onclick = function(){ if (typeof openEd === 'function') openEd(+b.getAttribute('data-uled')); };
      });
    };
    var bar = document.getElementById('ulbar');
    if (bar){
      var shEd = typeof UL_SH !== 'undefined' && UL_SH.edit;
      // 2026-11-03 使用者：線不分類型，只留一顆「畫線」（UL_TBAR）
      bar.innerHTML = (shEd ? '' : ulRO(id).length ? '<span class="ulshare" title="這檔以共用線為主；你畫的線只有自己看得到">這檔有共用線</span>' : '') +
        // 2026-11-06 使用者：畫線工具不收進下拉，直接放在藍色標題列（「還原上一版」拿掉）；
        // 同日再改順序：趨勢線｜水平線｜測量｜磁鐵｜🗑（清除這檔全部線圖）｜比大盤｜比較；測量由下面 kDraw 搬到磁鐵前面
        '<button class="ulx ulvol' + (kVOff() ? '' : ' on') + '" id="ulvol" data-kt="vol" title="成交量圖：點一下隱藏／顯示" aria-label="成交量圖顯示／隱藏">成交量</button>' +
        '<button class="ulx ulvol ulbias' + (kBOff() ? '' : ' on') + '" id="ulbias" data-kt="bias" title="季線乖離：點一下隱藏／顯示" aria-label="季線乖離卡顯示／隱藏">季線乖離</button>' +
        UL_TBAR.map(function(t){
        return '<button class="ulb' + (_ulMode === t ? ' on' : '') + '" data-ult="' + t + '" title="' + (t === 'hl' ? '在 K 線圖上點一下，畫一條那個價位的水平線（點完可以改數字）' : '點第一點、再點第二點畫一條線；再按一次結束') + '">' + UL_T[t][0] + '</button>';
      }).join('') +
        '<label class="ulx ulsnl" title="趨勢線、水平線、測量：滑鼠靠近 K 棒的開高低收（畫面上 12 像素內）會出現金色圓圈，點下去就吸到那個價"><input type="checkbox" id="ulsn"' + (_ulSnap ? ' checked' : '') + '>磁鐵</label>' +
        '<button class="ulx ulclr" id="ulclr" title="清除這檔全部線圖" aria-label="清除這檔全部線圖"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v6M14 11v6"/></svg></button>' +
        '<span id="ulmid"></span>';   // 匯出／匯入 2026-11-06 使用者拿掉（線改成跟著帳號存在雲端）
      [].forEach.call(bar.querySelectorAll('[data-ult]'), function(b){
        b.onclick = function(){
          var t = b.getAttribute('data-ult');
          _ulMode = _ulMode === t ? null : t; _ulFirst = null;
          [].forEach.call(bar.querySelectorAll('[data-ult]'), function(o){
            var on = o.getAttribute('data-ult') === _ulMode, c = UL_T[o.getAttribute('data-ult')][1];
            o.classList.toggle('on', on);
          });
          box.classList.toggle('drawing', !!_ulMode);
          hint(_ulMode ? (W ? '週K、月K 不能畫線，請切回日K畫（畫好的線週K、月K也看得到）' : _ulMode === 'hl' ? '水平線：在 K 線圖上點一下想要的價位' : '畫' + UL_T[_ulMode][0] + '：點第一點，線會跟著滑鼠，再點第二點（按同一顆鈕結束）') : '');
          redraw();
        };
      });
      var volB = document.getElementById('ulvol');
      if (volB) volB.onclick = function(){
        var off = !kVOff(); try { localStorage.setItem('glacier_kvoff', off ? '1' : '0'); } catch (er) {}
        volB.classList.toggle('on', !off); if (window.pkVolApply) window.pkVolApply();
      };
      var biasB = document.getElementById('ulbias');
      if (biasB) biasB.onclick = function(){
        var off = !kBOff(); try { localStorage.setItem('glacier_kboff', off ? '1' : '0'); } catch (er) {}
        biasB.classList.toggle('on', !off); kSumApply();
      };
      document.getElementById('ulsn').onchange = function(){ _ulSnap = this.checked; };
      document.getElementById('ulclr').onclick = function(){ if (ulRW(id).length && confirm(shEd ? '清除這一檔的全部共用線？所有人都會看不到' : '清除這一檔畫的全部線？')){ ulSet(id, []); list(); redraw(); } };
    }
    hint(_ulMode ? (W ? '週K、月K 不能畫線，請切回日K畫（畫好的線週K、月K也看得到）' : '畫' + UL_T[_ulMode][0] + '：點第一點，線會跟著滑鼠，再點第二點') : '');
    box.classList.toggle('drawing', !!_ulMode);
    // 滑鼠位置 → 日K位置（可以有小數、可以超過最後一根）
    // 新增一條線（點圖與輸入都用這個）：a、b ＝ [日期, 價格, 偏移]；回傳 false＝兩點太近
    var mkLine = function(t, a, b, lid){
      if (kOf(b) < kOf(a)){ var tmp = a; a = b; b = tmp; }
      var ka = kOf(a), kb = kOf(b);
      if (Math.abs(kb - ka) < 0.2) return null;
      var per = (b[1] - a[1]) / (kb - ka);
      return {t: t, a: a, b: b, per: +per.toFixed(6), ref: [rowsD[Lb][0], +(a[1] + per * (Lb - ka)).toFixed(4)], id: lid || Date.now()};
    };
    // 水平線：兩端點放在第一根和最後一根日K（同一個價），per＝0；判斷突破、跌破照一般的線（ulVal 每天都是這個價）
    var mkH = function(p, lid){ return {t: 'hl', a: [rowsD[0][0], +(+p).toFixed(2), 0], b: [rowsD[Lb][0], +(+p).toFixed(2), 0], per: 0, ref: [rowsD[Lb][0], +(+p).toFixed(2)], id: lid || Date.now()}; };
    var addLine = function(t, a, b){
      var L = mkLine(t, a, b);
      if (!L) return false;
      var arr = ulRW(id); arr.push(L); ulSet(id, arr);
      selI = arr.length - 1;
      hint('');   // 2026-11-06 使用者：畫完不要再跳「已畫 趨勢線（…）」那行
      list(); redraw();
      return true;
    };
    // 輸入的日期 → [最接近的那根日K（不晚於該日）, 價格, 偏移]；比最後一根還晚＝未來，用中間隔了幾個平日當偏移
    var ptOf = function(ds, price){
      if (!ds || !(price > 0)) return null;
      if (ds > rowsD[Lb][0]){
        var d0 = new Date(rowsD[Lb][0] + 'T00:00:00Z'), d1 = new Date(ds + 'T00:00:00Z'), n = 0;
        for (var t = new Date(d0.getTime() + 864e5); t <= d1; t = new Date(t.getTime() + 864e5)){ var w = t.getUTCDay(); if (w !== 0 && w !== 6) n++; }
        return [rowsD[Lb][0], +price, n];
      }
      for (var k = Lb; k >= 0; k--) if (rowsD[k][0] <= ds) return [rowsD[k][0], +price, 0];
      return null;
    };
    // 端點 → 日期（點在未來的，往後數平日換算成日期）
    var dateOf = function(P){
      if (!P[2] || P[2] < 0.5) return P[0];
      var t = new Date(P[0] + 'T00:00:00Z'), n = Math.round(P[2]);
      while (n > 0){ t = new Date(t.getTime() + 864e5); var w = t.getUTCDay(); if (w !== 0 && w !== 6) n--; }
      return t.toISOString().slice(0, 10);
    };
    var edBox = document.createElement('div');
    edBox.className = 'uled'; edBox.style.display = 'none';
    box.appendChild(edBox);
    var closeEd = function(){ _ed = null; selI = -1; edBox.style.display = 'none'; redraw(); };
    var openEd = function(i){
      var L = ulRW(id)[i];
      if (!L) return;
      _ed = {i: i, L: JSON.parse(JSON.stringify(L))};
      selI = i;
      var isH = L.t === 'hl';
      edBox.innerHTML = isH ? '<div class="uledh">編輯水平線<button class="uledx" data-a="x" title="關閉">✕</button></div>' +
        '<div class="uledr"><b>價格</b><input type="number" step="0.01" data-f="hp" value="' + L.a[1] + '"></div>' +
        '<label class="uledlk"><input type="checkbox" data-f="lk"' + (L.lk ? ' checked' : '') + '>🔒 鎖定（不能拖動）</label>' +
        '<div class="uledm" data-f="msg"></div>' +
        '<div class="uledb"><button data-a="del" class="uleddel">刪除</button><span></span><button data-a="x">取消</button><button data-a="ok" class="uledok">確認</button></div>' :
        '<div class="uledh">編輯線<button class="uledx" data-a="x" title="關閉">✕</button></div>' +
        '<div class="uledr"><b>#1</b><input type="date" data-f="ad" value="' + dateOf(L.a) + '"><input type="number" step="0.01" data-f="ap" value="' + L.a[1] + '"></div>' +
        '<div class="uledr"><b>#2</b><input type="date" data-f="bd" value="' + dateOf(L.b) + '"><input type="number" step="0.01" data-f="bp" value="' + L.b[1] + '"></div>' +
        '<div class="uledm" data-f="msg"></div>' +
        '<div class="uledb"><button data-a="del" class="uleddel">刪除</button><span></span><button data-a="x">取消</button><button data-a="ok" class="uledok">確認</button></div>';
      edBox.style.display = '';
      var q = function(f){ return edBox.querySelector('[data-f="' + f + '"]'); };
      var preview = function(){
        if (isH){
          var hp = parseFloat(q('hp').value), NH = hp > 0 ? mkH(hp, L.id) : null;
          if (NH && q('lk').checked) NH.lk = 1;
          q('msg').textContent = NH ? '' : '價格要大於 0';
          if (NH) _ed.L = NH;
          redraw();
          return NH;
        }
        var A = ptOf(q('ad').value, parseFloat(q('ap').value)), B = ptOf(q('bd').value, parseFloat(q('bp').value));
        var N = (A && B) ? mkLine('ln', A, B, L.id) : null;   // 2026-11-03 線不分類型，編輯後一律存成 ln
        q('msg').textContent = N ? '' : '兩個端點要有日期和價格，而且隔至少一根 K 棒';
        if (N) _ed.L = N;
        redraw();
        return N;
      };
      [].forEach.call(edBox.querySelectorAll('input,select'), function(e){ e.oninput = preview; e.onchange = preview; });
      [].forEach.call(edBox.querySelectorAll('button[data-a]'), function(b){
        b.onclick = function(ev){
          ev.stopPropagation();
          var a = b.getAttribute('data-a'), arr = ulRW(id);
          if (a === 'ok'){ var N = preview(); if (!N) return; arr[_ed.i] = N; _ed = null; edBox.style.display = 'none'; ulSet(id, arr); list(); redraw(); hint('已更新'); }
          else if (a === 'del'){ arr.splice(_ed.i, 1); _ed = null; selI = -1; edBox.style.display = 'none'; ulSet(id, arr); list(); redraw(); hint('已刪除'); }
          else closeEd();
        };
      });
      redraw();
    };
    // 點的位置離哪條線最近（像素）；線段＋延伸虛線都算
    var hitLine = function(px, py){
      var best = -1, bd = 8;
      ulRW(id).forEach(function(L, i){
        if (L.t === 'hl'){ var yh = cs.priceToCoordinate(L.a[1]); if (yh != null && Math.abs(yh - py) < bd){ bd = Math.abs(yh - py); best = i; } return; }
        var ka = kOf(L.a), kb = kOf(L.b);
        if (ka == null || kb == null) return;
        var A = xy(ka, L.a[1]), B = xy(kb, L.b[1]);   // 只算點的兩點之間（不延伸，2026-11-06）
        if (!A || !B) return;
        var dx = B[0] - A[0], dy = B[1] - A[1], l2 = dx * dx + dy * dy || 1;
        var t = Math.max(0, Math.min(1, ((px - A[0]) * dx + (py - A[1]) * dy) / l2));
        var d = Math.hypot(A[0] + t * dx - px, A[1] + t * dy - py);
        if (d < bd){ bd = d; best = i; }
      });
      return best;
    };
    var kdAt = function(x){
      var l0 = ts.coordinateToLogical(x);
      if (l0 == null) return null;
      l0 = Math.floor(l0);
      var x0 = ts.logicalToCoordinate(l0), x1 = ts.logicalToCoordinate(l0 + 1);
      return (x0 == null || x1 == null || x1 === x0) ? l0 : l0 + (x - x0) / (x1 - x0);
    };
    // 吸附（2026-11-05 改）：滑鼠離那根 K 棒的開／高／低／收在畫面上 12 像素內就吸（原本是價格差 1.2%，放大縮小手感不一樣）。
    // 只吸已收盤的日 K；點在最新一根右邊（未來的日子）不吸
    var SNAP_PX = 12;
    var snapAt = function(px, py){
      if (W) return null;                                       // 週K 不能畫線
      var kd = kdAt(px);
      if (kd == null || kd < -0.5 || kd > Lb + 0.5) return null;
      var ki = Math.max(0, Math.min(Lb, Math.round(kd))), r = rowsD[ki], best = null;
      [[r[1], '開盤'], [r[2], '最高'], [r[3], '最低'], [r[4], '收盤']].forEach(function(c){
        var y = cs.priceToCoordinate(c[0]);
        if (y == null) return;
        var d = Math.abs(y - py);
        if (best == null || d < best.d) best = {d: d, p: c[0], lab: c[1], y: y};
      });
      if (!best || best.d > SNAP_PX) return null;
      var X0 = xy(ki, best.p);
      return X0 ? {ki: ki, p: best.p, lab: best.lab, x: X0[0], y: X0[1]} : null;
    };
    box._snapAt = snapAt;
    ch.subscribeCrosshairMove(function(pm){
      hover = (pm && pm.point) ? [pm.point.x, pm.point.y] : null;
      if (_ulMode) redraw();
      else { var hh = hover && !_kMeasOn ? hlAt(hover[1]) : -1; box.setAttribute('data-hc', hh < 0 ? '' : ulRW(id)[hh].lk ? 'p' : 'ns'); }   // 滑到水平線上：游標變上下箭頭（可以拖）
    });
    // 水平線拖曳（2026-11-06 使用者：畫好之後要能再動）：在線上按住上下拖＝移動，放開就存（有開磁鐵就吸到開高低收）；沒拖＝點一下開編輯框。
    // 掛在外層的捕獲階段先接走，K 線的左右捲動、上下位移和圖表元件自己的點擊都收不到這一下
    var hlAt = function(py){
      var best = -1, bd = 7;
      ulRW(id).forEach(function(L, i){ if (L.t !== 'hl') return; var y = cs.priceToCoordinate(L.a[1]); if (y != null && Math.abs(y - py) < bd){ bd = Math.abs(y - py); best = i; } });
      return best;
    };
    var hpar = box.parentNode;
    if (hpar._ulGrab) hpar.removeEventListener('mousedown', hpar._ulGrab, true);
    hpar._ulGrab = function(e){
      if (_ulMode || _kMeasOn || e.button !== 0 || !box.contains(e.target) || (e.target.closest && e.target.closest('button,input,.uled'))) return;
      var rc = box.getBoundingClientRect(), px = e.clientX - rc.left, py = e.clientY - rc.top;
      if (px >= box.clientWidth - (cs.priceScale().width() || 0)) return;
      var i = hlAt(py);
      if (i < 0) return;
      e.preventDefault(); e.stopPropagation();
      var L0 = ulRW(id)[i], y0 = e.clientY, moved = false;
      if (L0.lk){ var upk = function(){ window.removeEventListener('mouseup', upk); openEd(i); }; window.addEventListener('mouseup', upk); return; }
      _ed = {i: i, L: JSON.parse(JSON.stringify(L0))};
      var mv = function(ev){
        if (Math.abs(ev.clientY - y0) > 3) moved = true;
        if (!moved) return;
        var yy = ev.clientY - rc.top, sn = _ulSnap ? snapAt(ev.clientX - rc.left, yy) : null, p = sn ? sn.p : cs.coordinateToPrice(yy);
        if (p == null || !(p > 0)) return;
        _ed.L = mkH(p, L0.id); redraw(); hint('水平線 ' + _ed.L.a[1]);
      };
      var up = function(){
        window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up);
        if (moved){ var arr = ulRW(id); arr[i] = _ed.L; _ed = null; ulSet(id, arr); list(); redraw(); hint('水平線移到 ' + arr[i].a[1]); }
        else { _ed = null; openEd(i); }
      };
      window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up);
    };
    hpar.addEventListener('mousedown', hpar._ulGrab, true);
    ch.subscribeClick(function(pm){
      if (_kMeasOn) return;                                     // 測量中：點擊留給測量
      if (!_ulMode && pm && pm.point){                          // 不在畫線模式：點到線就開編輯框
        var hi = hitLine(pm.point.x, pm.point.y);
        if (hi >= 0) openEd(hi);
        else if (selI >= 0 && !_ed){ selI = -1; redraw(); }
        return;
      }
      if (!_ulMode || !pm || !pm.point) return;
      if (W){ hint('週K、月K 不能畫線，請切回日K畫（畫好的線週K、月K也看得到）'); return; }
      var kd = kdAt(pm.point.x), p = cs.coordinateToPrice(pm.point.y);
      if (kd == null || p == null || kd < -0.5) return;
      // 2026-11-06 使用者：只能畫在 K 線圖上——最後一根右邊的空白、負的價格都不收
      if (kd > Lb + 0.5 || !(p > 0)){ hint('請點在 K 棒範圍內'); return; }
      var ki = Math.max(0, Math.min(Lb, Math.round(kd)));
      var sn2 = _ulSnap ? snapAt(pm.point.x, pm.point.y) : null;   // 吸附：跟滑鼠移動時看到的金色圓圈同一套
      if (sn2){ p = sn2.p; kd = sn2.ki; ki = sn2.ki; }
      var P = [rowsD[ki][0], +p.toFixed(2), +(kd - ki).toFixed(3)];
      if (_ulMode === 'hl'){                                   // 水平線：點一下就畫好（2026-11-06 使用者：不要馬上跳編輯框），畫完結束水平線模式；之後拖曳移動、點一下改數字
        var arrH = ulRW(id); arrH.push(mkH(P[1])); ulSet(id, arrH);
        selI = arrH.length - 1;
        _ulMode = null; box.classList.remove('drawing');
        [].forEach.call(document.querySelectorAll('#ulbar [data-ult], #pkrail [data-ult]'), function(o){ o.classList.remove('on'); });
        hint('已畫水平線 ' + P[1] + '：按住線上下拖可以移動，點一下可以改數字');
        list(); redraw();
        return;
      }
      if (!_ulFirst){
        _ulFirst = P;
        hint('第一點 ' + P[0].replace(/-/g, '/') + (P[2] > 0.5 ? ' 之後 ' + Math.round(P[2]) + ' 天' : '') + '　' + P[1] + '，移動滑鼠、點第二點');
        return;
      }
      if (!addLine(_ulMode, _ulFirst, P)){ hint('兩點太近了，再點一次第二點'); return; }
      _ulFirst = null;
    });
    ts.subscribeVisibleLogicalRangeChange(function(){ redraw(); });
    // 拖曳價格軸、K棒拉高沒有事件可聽 → 每 0.25 秒對一次（面板關掉就停）
    _ulTimer = setInterval(function(){ if (!document.body.contains(svg)){ clearInterval(_ulTimer); _ulTimer = null; return; } redraw(); }, 250);
    // 鍵盤快速編輯（2026-12-07 使用者）：選取中的線 Ctrl+C 複製、Ctrl+V 貼上（往上錯開一點）、Delete／Backspace 刪除；在輸入框裡打字時不攔
    if (document._ulKey) document.removeEventListener('keydown', document._ulKey);
    document._ulKey = function(e){
      if (!document.body.contains(svg)){ document.removeEventListener('keydown', document._ulKey); return; }
      var tg = e.target, tn = tg && tg.tagName;
      if (tn === 'INPUT' || tn === 'TEXTAREA' || tn === 'SELECT' || (tg && tg.isContentEditable)) return;
      var k = (e.key || '').toLowerCase(), mod = e.ctrlKey || e.metaKey, arr = ulRW(id), i = _ed ? _ed.i : selI;
      if (mod && k === 'v' && _ulClip){
        var src = JSON.parse(JSON.stringify(_ulClip)), p0 = cs.coordinateToPrice(0), p1 = cs.coordinateToPrice(24), d = (p0 != null && p1 != null) ? p0 - p1 : 0, N = null;
        if (!(d > 0)) d = 0;
        if (src.t === 'hl') N = mkH(+src.a[1] + d);
        else if (kOf(src.a) != null && kOf(src.b) != null){
          src.a[1] = +(+src.a[1] + d).toFixed(2); src.b[1] = +(+src.b[1] + d).toFixed(2);
          N = mkLine(src.t, src.a, src.b);
        }
        e.preventDefault();
        if (!N){ hint('這條線的日期不在這檔的 K 線範圍內，貼不上'); return; }
        _ed = null; edBox.style.display = 'none';
        arr.push(N); ulSet(id, arr); selI = arr.length - 1;
        list(); redraw(); hint('已貼上');
        return;
      }
      if (i < 0 || !arr[i]) return;
      if (mod && k === 'c'){
        if (window.getSelection && String(window.getSelection())) return;
        e.preventDefault();
        _ulClip = JSON.parse(JSON.stringify(arr[i]));
        hint('已複製這條線，按 Ctrl+V 貼上');
        return;
      }
      if (!mod && (e.key === 'Delete' || e.key === 'Backspace')){
        e.preventDefault();
        arr.splice(i, 1); _ed = null; selI = -1; edBox.style.display = 'none';
        ulSet(id, arr); list(); redraw(); hint('已刪除');
      }
    };
    document.addEventListener('keydown', document._ulKey);
    list(); redraw();
  }

  // 券商評等原文統一成中文（2026-10-25 使用者：Buy 跟買進是一樣的）。中文原文（增加持股、區間操作…）照原樣。
  var BRK_EN = {'buy': '買進', 'buy (1)': '買進', '買進(buy)': '買進', 'strong buy': '強力買進', 'trading buy': '短線買進',
                'overweight': '加碼', 'outperform': '優於大盤', 'neutral': '中立', '中立(neutral)': '中立', 'equal-weight': '中立',
                'hold': '持有', 'hold (3)': '持有', 'underweight': '減碼', 'underperform': '劣於大盤', 'sell': '賣出', 'no rating': '未評等'};
  function brkRating(r){
    var o = (r[3] || '').trim();
    if (!o || o.length > 12) return r[2] || '—';
    return BRK_EN[o.toLowerCase()] || (/^[A-Za-z]/.test(o) ? (r[2] || o) : o);
  }
  window.brkRating = brkRating;   // 2026-11-06：「最新資訊」分頁的券商報告表也用同一套（原本那邊直接顯示原文 BUY／Overweight）

  // 歷年單月營收：滑鼠移到某個月 → 直線＋那個月的點放大＋浮動框列出各年營收與年增
  var _ry = null;
  function ryHidden(){
    try {
      var o = {};
      (JSON.parse(localStorage.getItem('glacier_ry_hide') || '[]') || []).forEach(function(y){ o[y] = 1; });
      return o;
    } catch (e) { return {}; }
  }
  // 月營收、利潤率的圖例開關（2026-10-31 使用者）：跟歷年單月營收同一種按鈕，選擇記在這台電腦
  var _tg = {};
  function tgHidden(k){
    try {
      var o = {};
      (JSON.parse(localStorage.getItem('glacier_' + k + '_hide') || '[]') || []).forEach(function(y){ o[y] = 1; });
      return o;
    } catch (e) { return {}; }
  }
  // 基本資訊的期別切換（2026-11-04 使用者：營收 年／季／月、利潤率／費用率 年／季、EPS 年／季／近四季）：
  // 同一段放幾組圖、標題右邊切，只是切顯示不重畫；選哪個記在這台電腦。vs＝[{v, lab, sub, body}]，沒有 body 的那組不列
  // 營收圖最新一期上方的對話框（2026-11-05 使用者設計稿）
  function rvCall(x, top, txt, W, PL, PR){ var bw = txt.length * 8.6 + 22, bx = Math.max(PL, Math.min(W - PR - bw, x - bw / 2)), by = top - 40;
      return '<g class="rvcall"><rect x="' + bx.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="27" rx="7"/><path d="M' + (x - 6).toFixed(1) + ',' + (by + 26).toFixed(1) + ' L' + x.toFixed(1) + ',' + (by + 34).toFixed(1) + ' L' + (x + 6).toFixed(1) + ',' + (by + 26).toFixed(1) + 'Z"/>' +
        '<text x="' + (bx + bw / 2).toFixed(1) + '" y="' + (by + 18.5).toFixed(1) + '" text-anchor="middle">' + txt + '</text></g>'; }
  // 每張圖下面的數字表（2026-11-06 使用者：基本資訊每一張圖下面都要有那張圖的表格）。
  // labs＝每一期的欄名；rows＝[{n 列名, v 數字陣列, f 格式：rev 億／pct 百分比／pct2 兩位小數百分比／pctc 有正負色的百分比／eps 元／int 整數}]；最新一期（最右）底色淡一點標出來
  // dq＝要不要給「跟上一期比」的開關（2026-11-06 使用者：利潤率、費用率表格加一個圖示，按了每一列下面多一列 QoQ）：
  // dq＝列名（季＝QoQ、年＝YoY），差幾個百分點（pp）；開關記在這台電腦（glacier_fnqoq），利潤率、費用率、年、季一起開關
  // 浮動框裡「跟上一期比」（2026-11-06 使用者：浮動視窗加上季增率或年增率，套到大部分的圖）：
  // 季＝季增（QoQ）、年＝年增（YoY）；pp＝比例類（利潤率、費用率）寫差幾個百分點，其他寫成長率 %；前期 ≤0 不算成長率
  function tipChg(a, b, pp){
    if (a == null || b == null) return '';
    var d = pp ? a - b : (b > 0 ? (a / b - 1) * 100 : null);
    if (d == null || isNaN(d)) return '';
    return '<small class="tq ' + (d > 0 ? 'up' : d < 0 ? 'dn' : '') + '">' + (d > 0 ? '▲' : d < 0 ? '▼' : '') + Math.abs(d).toFixed(1) + (pp ? '' : '%') + '</small>';
  }
  var FN_PL = 108;   // 基本資訊、大戶持股的圖：左邊界＝下面表格的列名欄寬，每一期的欄才會對準圖上那一期
  // 浮動框的「季增／年增」那一列（2026-11-06 使用者：所有浮動框照 EPS 那種——名稱膠囊＋紅綠膠囊）；比例類寫差幾個百分點
  function tipCmp(lab, a, b){   // 2026-11-06 使用者：「季增率」放在數值右邊、寫 %（不寫百分點）
    var d = a != null && b != null ? a - b : null;
    return '<span class="tqk">' + lab + '</span><em class="' + (d == null || Math.abs(d) < 0.05 ? '' : d > 0 ? 'up' : 'dn') + '">' + (d == null ? '—' : (d > 0 ? '+' : '') + d.toFixed(1)) + '</em>';
  }
  function fnQoqOn(){ try { return localStorage.getItem('glacier_fnqoq') === '1'; } catch (e) { return false; } }
  // al＝{W, PL, PR}（2026-11-06 使用者：利潤率、費用率的表格欄位要跟上面圖的時間軸對齊）：左邊列名欄＝圖的左邊界、每一期一欄＝圖上每一期的寬度、右邊留圖的右邊界
  // 2026-11-10 使用者：數值兩位數以上（絕對值 ≥ 10）一律不要小數點；EPS 除外
  function nfx(v, d){ return Math.abs(v) >= 10 ? Math.round(v).toLocaleString('en-US') : v.toLocaleString('en-US', {minimumFractionDigits: d, maximumFractionDigits: d}); }
  function fnTbl(labs, rows, dq, al){
    var fm = function(v, f){
      if (v == null || isNaN(v)) return '<td>—</td>';
      if (f === 'p2') return '<td class="tdv">' + v.toFixed(2) + '%</td>';
      if (f === 'hn') return '<td class="tdv">' + Math.round(v).toLocaleString('en-US') + '</td>';
      var sg = function(x){ return x > 0 ? '+' : ''; }, cl = function(x){ return x > 0 ? 'up' : x < 0 ? 'down' : ''; };
      // 2026-11-10 使用者：負值用紅色、不顯示負號（金額、比例；季增減／年增減那種變化列照舊帶正負號）
      var ng = function(s){ return v < 0 ? '<td class="fnng">' + s.replace(/^-/, '') + '</td>' : '<td>' + s + '</td>'; };
      if (f === 'rev') return ng(nfx(v, 2));
      if (f === 'revred') return '<td class="fnng">' + nfx(Math.abs(v), 2) + '</td>';   // 2026-11-11 使用者：資本支出（錢流出去）整列紅字
      if (f === 'pct') return ng(nfx(v, 1) + '%');
      if (f === 'pct2') return ng(nfx(v, 2) + '%');
      if (f === 'int') return ng(Math.round(v).toLocaleString('en-US'));
      if (f === 'pctc') return '<td class="' + cl(v) + '">' + sg(v) + nfx(v, 1) + '%</td>';
      if (f === 'pctc2') return '<td class="' + cl(v) + '">' + sg(v) + nfx(v, 2) + '%</td>';
      if (f === 'pp') return '<td class="' + cl(v) + '">' + sg(v) + nfx(v, 1) + '</td>';
      if (f === 'pp2') return '<td class="' + cl(v) + '">' + sg(v) + nfx(v, 2) + '</td>';
      if (f === 'num2') return ng(nfx(v, 2));
      if (f === 'pp') return '<td class="' + (v > 0 ? 'up' : v < 0 ? 'down' : '') + '">' + (v > 0 ? '+' : '') + v.toFixed(1) + '</td>';   /* 2026-11-06 使用者選 A：比例的變化寫「季增減／年增減」，數字不帶 %（不寫 pp） */
      if (f === 'rev') return '<td>' + v.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2}) + '</td>';
      if (f === 'revw') return '<td>' + Math.round(v * 1e4).toLocaleString('en-US') + '</td>';   // 營收改用萬（revUnit）
      if (f === 'eps') return '<td>' + v.toFixed(2) + '</td>';
      if (f === 'int') return '<td>' + Math.round(v).toLocaleString('en-US') + '</td>';
      if (f === 'pct2') return '<td>' + v.toFixed(2) + '%</td>';
      if (f === 'num2') return '<td>' + v.toFixed(2) + '</td>';
      if (f === 'pctc2') return '<td class="' + (v > 0 ? 'up' : v < 0 ? 'down' : '') + '">' + (v > 0 ? '+' : '') + v.toFixed(2) + '%</td>';
      if (f === 'pp2') return '<td class="' + (v > 0 ? 'up' : v < 0 ? 'down' : '') + '">' + (v > 0 ? '+' : '') + v.toFixed(2) + '</td>';
      if (f === 'pctc') return '<td class="' + (v > 0 ? 'up' : v < 0 ? 'down' : '') + '">' + (v > 0 ? '+' : '') + v.toFixed(1) + '%</td>';
      return '<td>' + v.toFixed(1) + '%</td>';
    };
    rows = rows.filter(function(r){ return r.v && r.v.some(function(x){ return x != null; }); });
    if (!rows.length) return '';
    var qq = dq && fnQoqOn();
    var cg = '', pad = '';
    if (al){
      var pc = function(v){ return (v / al.W * 100).toFixed(3) + '%'; };
      cg = '<colgroup><col style="width:' + pc(al.PL) + '">' + labs.map(function(){ return '<col style="width:' + pc((al.W - al.PL - al.PR) / labs.length) + '">'; }).join('') + '<col style="width:' + pc(al.PR) + '"></colgroup>';
      pad = '<td class="fnpad"></td>';
    }
    return '<div class="fntbw"><table class="fntb tsno' + (labs.length > 14 && !al ? ' many' : '') + (al ? ' al' : '') + (qq ? ' qon' : '') + '">' + cg + '<thead><tr><th class="l">' +
        (dq ? '<button class="fnqb' + (qq ? ' on' : '') + '" type="button" data-fnqoq="1" title="每一列下面加一列「' + dq + '」：跟上一期比"><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/></svg>' + dq + '</button>' : '') + '</th>' +
        labs.map(function(l){ return '<th>' + esc(l) + '</th>'; }).join('') + (al ? '<th class="fnpad"></th>' : '') + '</tr></thead><tbody>' +
        rows.map(function(r){
          var h = '<tr' + (r.cls ? ' class="' + r.cls + '"' : '') + '><td class="l">' + esc(r.n) + '</td>' + labs.map(function(l, k){ return fm(r.v[k], r.f); }).join('') + pad + '</tr>';
          // dqk＝那一列跟上一期怎麼比：rate＝成長率 %（兩位小數，大戶的張數、人數）、diff2＝相差（兩位小數，大戶比例）、沒寫＝相差（一位小數，利潤率、費用率）
          if (dq && r.dqk !== 'none') h += '<tr class="fnqr"><td class="l">' + (r.dqn || dq) + '</td>' + labs.map(function(l, k){
            var a = r.v[k], b = k ? r.v[k - 1] : null;
            if (r.dqk === 'rate') return fm(a != null && b > 0 ? (a / b - 1) * 100 : null, 'pctc2');
            if (r.dqk === 'rate1') return fm(a != null && b > 0 ? (a / b - 1) * 100 : null, 'pctc');
            if (r.dqk === 'share') return fm(r.sh ? r.sh[k] : null, 'pct');   // 佔總資產 %（2026-11-10 資產負債結構）
            return fm(a != null && b != null ? a - b : null, r.dqk === 'diff2' ? 'pp2' : 'pp'); }).join('') + pad + '</tr>';
          return h;
        }).join('') +
      '</tbody></table></div>';
  }
  document.addEventListener('click', function(e){
    var b = e.target.closest && e.target.closest('[data-fnqoq]');
    if (!b) return;
    var on = !fnQoqOn();
    try { localStorage.setItem('glacier_fnqoq', on ? '1' : '0'); } catch (er) {}
    [].forEach.call(document.querySelectorAll('#pmodal [data-fnqoq]'), function(x){ x.classList.toggle('on', on); var tb = x.closest('table'); if (tb) tb.classList.toggle('qon', on); });
  });
  // 基本資訊分組（2026-11-10 使用者）：獲利能力／現金流量／財務體質，跳轉列左邊的選單切換，一次只顯示一組；選哪組記在這台電腦
  function fnGrpCur(names){
    var g = null;
    try { g = localStorage.getItem('glacier_fngrp'); } catch (e) {}
    return names.indexOf(g) >= 0 ? g : names[0];
  }
  function fnGrpHTML(gs){
    gs = gs.filter(function(g){ return g[1]; });
    var cur = fnGrpCur(gs.map(function(g){ return g[0]; }));
    return gs.map(function(g){ return '<div class="fngrp' + (g[0] === cur ? '' : ' off') + '" data-grp="' + esc(g[0]) + '">' + g[1] + '</div>'; }).join('');
  }
  function fnCard(k, title, vs, def, subAll, top){
    vs = vs.filter(function(x){ return x.body; });
    if (!vs.length) return '';
    var cur = null;
    try { cur = localStorage.getItem('glacier_fnv_' + k); } catch (e) {}
    if (!vs.some(function(x){ return x.v === cur; })) cur = vs.some(function(x){ return x.v === def; }) ? def : vs[0].v;
    var vis = function(x){ return x.v === cur ? '' : ' style="display:none"'; };
    // 2026-11-05 使用者：每一段（營收／利潤率／費用率／EPS）分隔明顯、標題前加圖示；營收的標題跟著年／季／月換（季度營收與年增率…）
    var T = typeof title === 'string' ? {nav: title, t: title} : title;
    var ttl = T.t ? esc(T.t) : vs.map(function(x){ return '<b data-fv="' + x.v + '"' + vis(x) + '>' + esc(T[x.v] || T.nav) + '</b>'; }).join('');
    return '<div class="psec fnsec" data-fk="' + k + '"><div class="psech" data-nav="' + esc(T.nav) + '"><b class="fnt"><i class="fnico"></i>' + ttl + '</b><span class="fnhr">' +
        (subAll ? '<span>' + subAll + '</span>' : vs.map(function(x){ return '<span data-fv="' + x.v + '"' + vis(x) + '>' + (x.sub || '') + '</span>'; }).join('')) +
        (vs.length > 1 ? '<span class="fnseg">' + vs.map(function(x){ return '<button class="' + (x.v === cur ? 'on' : '') + '" data-fv="' + x.v + '">' + x.lab + '</button>'; }).join('') + '</span>' : '') +
      '</span></div>' + (top || '') +
      vs.map(function(x){ return '<div class="fnv" data-fv="' + x.v + '"' + vis(x) + '>' + x.body + '</div>'; }).join('') + '</div>';
  }
  document.addEventListener('click', function(e){
    var b = e.target.closest && e.target.closest('.fnseg button[data-fv]');
    if (!b) return;
    var card = b.closest('[data-fk]'), v = b.getAttribute('data-fv');
    try { localStorage.setItem('glacier_fnv_' + card.getAttribute('data-fk'), v); } catch (er) {}
    [].forEach.call(card.querySelectorAll('[data-fv]'), function(x){
      if (x.tagName === 'BUTTON') x.classList.toggle('on', x.getAttribute('data-fv') === v);
      else x.style.display = x.getAttribute('data-fv') === v ? '' : 'none';
    });
  });
  function tgBtn(k, key, hide, inner){
    return '<button class="rybtn' + (hide[key] ? ' off' : '') + '" data-tg="' + k + '" data-tgk="' + esc(key) + '" title="點一下開關">' + inner + '</button>';
  }
  function bindTg(){
    [].forEach.call(document.querySelectorAll('#pmodal .rybtn[data-tg]'), function(b){
      b.onclick = function(){
        var t = b.getAttribute('data-tg'), y = b.getAttribute('data-tgk'), c = _tg[t];
        if (!c) return;
        if (!c.hide[y] && c.keys.filter(function(x){ return !c.hide[x]; }).length <= 1) return;   // 至少留一個
        if (c.hide[y]) delete c.hide[y]; else c.hide[y] = 1;
        b.classList.toggle('off', !!c.hide[y]);
        try { localStorage.setItem('glacier_' + t + '_hide', JSON.stringify(Object.keys(c.hide))); } catch (e) {}
        c.redraw(b);
      };
    });
  }
  function bindRevYearly(){
    bindTg();
    var w = document.getElementById('rywrap');
    if (!w || !_ry) return;
    var svg = w.querySelector('svg'), tip = w.querySelector('.rytip'), hd = _ry.hide;
    var cur = -1;
    [].forEach.call(document.querySelectorAll('#pmodal .rybtn[data-ry]'), function(b){
      b.onclick = function(){
        var y = b.getAttribute('data-ry');
        if (!hd[y] && _ry.lines.filter(function(l){ return !hd[l.y]; }).length <= 1) return;   // 至少留一年
        if (hd[y]) delete hd[y]; else hd[y] = 1;
        b.classList.toggle('off', !!hd[y]);
        try { localStorage.setItem('glacier_ry_hide', JSON.stringify(Object.keys(hd))); } catch (e) {}
        hide();
        svg.innerHTML = _ry.draw(hd);
      };
    });
    function hide(){
      var hl = svg.querySelector('.ryhl');
      cur = -1; tip.style.display = 'none'; hl.style.display = 'none';
      [].forEach.call(svg.querySelectorAll('circle.on'), function(c){ c.classList.remove('on'); c.setAttribute('r', 3); });
    }
    function show(e){
      var r = svg.getBoundingClientRect();
      if (!r.width) return;
      var x = (e.clientX - r.left) / r.width * _ry.W;
      var k = Math.floor((x - _ry.PL) / ((_ry.W - _ry.PL - _ry.PR) / 12));
      if (k < 0 || k > 11){ hide(); return; }
      if (k === cur) return;
      hide(); cur = k;
      var xx = _ry.X(k), hl = svg.querySelector('.ryhl');
      hl.setAttribute('x1', xx); hl.setAttribute('x2', xx); hl.style.display = '';
      [].forEach.call(svg.querySelectorAll('circle[data-k="' + k + '"]'), function(c){ c.classList.add('on'); c.setAttribute('r', 5.5); });
      var rows = _ry.lines.filter(function(l){ return !hd[l.y]; }).reverse().map(function(l){
        var v = _ry.RY[l.y][k];
        var prev = _ry.RY[String(+l.y - 1)], pv = prev ? prev[k] : null;
        var yoy = (v != null && pv) ? (v / pv - 1) * 100 : null;
        // 2026-11-05 使用者設計稿：年份＝線的顏色膠囊、年增＝▲紅底／▼綠底膠囊，沒有就寫「—」；最新一年那列用它的顏色淡淡打底
        return '<div class="ryr"' + (l === _ry.lines[_ry.lines.length - 1] ? ' style="background:' + l.c + '1f"' : '') + '><span class="ryy" style="background:' + l.c + '">' + l.y + '</span>' +
               '<b>' + (v == null ? '—' : revFmt(v, _ry.U) + ' ' + _ry.U.u) + '</b>' +
               (yoy == null ? '<em class="ryq">—</em>' : '<em class="ryq ' + (yoy >= 0 ? 'up' : 'dn') + '">' + (yoy >= 0 ? '▲ +' : '▼ ') + yoy.toFixed(1) + '%</em>') + '</div>';
      }).join('');
      tip.innerHTML = '<div class="ryth">' + (k + 1) + ' 月營收<span>年增率</span></div>' + rows;
      tip.style.display = '';
      var px = xx / _ry.W * r.width, tw = tip.offsetWidth;
      tip.style.left = (px + 14 + tw > r.width ? px - 14 - tw : px + 14) + 'px';
    }
    svg.addEventListener('mousemove', show);
    svg.addEventListener('click', show);
    svg.addEventListener('mouseleave', hide);
  }


  // 藏鋒報告的站內預覽：蓋在面板上面，用雲端硬碟的 /preview 嵌入。
  // 看得到內容的仍只有本來就有雲端硬碟權限、而且瀏覽器登入了該 Google 帳號的人；
  // 沒登入或沒權限時嵌入框會顯示 Google 的提示，所以右上角留「在雲端硬碟開啟」當退路。
  function bindReports(){
    [].forEach.call(document.querySelectorAll('#pmodal .prepi[data-fid], #pmodal .pbkpdf[data-fid]'), function(a){
      a.onclick = function(e){
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;   // 想開新分頁的照舊
        e.preventDefault(); e.stopPropagation();
        openViewer(a.getAttribute('data-fid'), a.getAttribute('data-fnm'), a.href);
      };
    });
    var sAPI = typeof UL_API === 'string' && UL_API ? UL_API.replace(/lines$/, 'slide') + '?f=' : null;   // 直接雙擊開的單檔版沒有伺服器 → 照舊開新分頁
    if (sAPI) [].forEach.call(document.querySelectorAll('#pmodal .prepi[data-slide]'), function(a){
      a.onclick = function(e){
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;
        e.preventDefault(); e.stopPropagation();
        openViewer(null, a.getAttribute('data-fnm'), a.href, sAPI + encodeURIComponent(a.getAttribute('data-slide')), '在觀測站開啟');
      };
    });
    [].forEach.call(document.querySelectorAll('#pmodal .pnews[data-nid]'), function(b){
      b.onclick = function(){ openNews(b.getAttribute('data-nid'), +b.getAttribute('data-ni')); };
    });
    // 個股新聞裡的重訊（有內文）：跟最新資訊頁一樣跳視窗看全文
    [].forEach.call(document.querySelectorAll('#pmodal .pnews[data-snu]'), function(b){
      b.onclick = function(){ var r = _sn[+b.getAttribute('data-snu')]; if (r) openViewer(null, r[3], r[5], r[5], '開新分頁看'); };
    });
    [].forEach.call(document.querySelectorAll('#pmodal .pnews[data-sni]'), function(b){
      b.onclick = function(){ var r = _sn[+b.getAttribute('data-sni')]; if (r) openText(r[3], (r[2] || '') + '　' + r[0] + ' ' + (r[1] || ''), r[7]); };
    });
  }
  // 重訊全文不放進首次載入（全部約 18 MB）：依代號前兩碼分檔（mops_news.export_full），點開才抓；
  // 網站版在 /newsfull/（selfbuilt 建置時從 data/_newsfull 複製進 web/newsfull/）。
  var _nf = {};
  function newsFull(id){
    var k = id.slice(0, 2);
    if (!_nf[k]) _nf[k] = fetch(((typeof BUNDLE !== 'undefined' && BUNDLE.internal_web) ? '/internal/newsfull/' : '/newsfull/') + k + '.json')
      .then(function(r){ if (!r.ok) throw new Error(r.status); return r.json(); })
      .catch(function(e){ delete _nf[k]; throw e; });
    return _nf[k];
  }
  function openNews(id, i){
    var r = ((typeof BUNDLE !== 'undefined' && BUNDLE.news) ? BUNDLE.news[id] || [] : [])[i];
    if (!r) return;
    closeViewer();
    var v = document.createElement('div');
    v.id = 'pview';
    v.innerHTML =
      '<div class="pvbox pvtxt">' +
        '<div class="pvhd"><b>' + esc(r[2]) + '</b><button class="pvx" title="關閉（Esc）">&#10005;</button></div>' +
        '<div class="pntxt"><div class="pnmeta">' + esc(r[0]) + ' ' + esc(r[1]) + '</div><pre>讀取中…</pre></div>' +
      '</div>';
    document.body.appendChild(v);
    v.querySelector('.pvx').onclick = closeViewer;
    v.onclick = function(e){ if (e.target === v) closeViewer(); };
    var pre = v.querySelector('pre'), key = function(x){ return String(x || '').replace(/\s/g, ''); };
    newsFull(id).then(function(j){
      var hit = (j[id] || []).filter(function(x){ return x[0] === r[0] && x[1] === r[1] && key(x[2]) === key(r[2]); })[0];
      pre.textContent = hit && hit[3] ? hit[3] : '這則沒有內文。';
    }).catch(function(){ pre.textContent = '全文暫時讀不到，請稍後再試。'; });
  }
  // 純文字視窗（2026-10-31 最新資訊頁的重訊內文，內文已在手上不用再抓）
  function openText(title, meta, text){
    closeViewer();
    var v = document.createElement('div');
    v.id = 'pview';
    v.innerHTML = '<div class="pvbox pvtxt"><div class="pvhd"><b>' + esc(title) + '</b><button class="pvx" title="關閉（Esc）">&#10005;</button></div>' +
      '<div class="pntxt"><div class="pnmeta">' + esc(meta) + '</div><pre></pre></div></div>';
    v.querySelector('pre').textContent = text || '這則沒有內文。';
    document.body.appendChild(v);
    v.querySelector('.pvx').onclick = closeViewer;
    v.onclick = function(e){ if (e.target === v) closeViewer(); };
  }
  function closeViewer(){
    var v = document.getElementById('pview');
    if (v) v.parentNode.removeChild(v);
  }
  // src／hl：不是雲端硬碟的檔（法說會簡報，2026-11-06）直接給嵌入網址和右上角連結的字
  function openViewer(fid, name, href, src, hl){
    // 2026-11-16 使用者：對外版一律用超連結開新分頁到原本的網站，不要內嵌
    if (typeof HANDOVER !== 'undefined' && HANDOVER){
      var u = href || src || (fid ? 'https://drive.google.com/open?id=' + encodeURIComponent(fid) : '');
      if (u) window.open(u, '_blank', 'noopener');
      return;
    }
    closeViewer();
    var v = document.createElement('div');
    v.id = 'pview';
    v.innerHTML =
      '<div class="pvbox">' +
        '<div class="pvhd"><b>' + esc(name || '') + '</b>' +
          '<a href="' + esc(href) + '" target="_blank" rel="noopener">' + esc(hl || '在雲端硬碟開啟') + '</a>' +
          '<button class="pvx" title="關閉（Esc）">&#10005;</button></div>' +
        '<iframe src="' + esc(src || 'https://drive.google.com/file/d/' + encodeURIComponent(fid) + '/preview') + '" allow="autoplay"></iframe>' +
      '</div>';
    document.body.appendChild(v);
    v.querySelector('.pvx').onclick = closeViewer;
    v.onclick = function(e){ if (e.target === v) closeViewer(); };
  }
  // 捕獲階段先攔 Esc：預覽開著時只關預覽，不要連個股面板一起關掉
  document.addEventListener('keydown', function(e){
    if (e.key === 'Escape' && document.getElementById('pview')){
      e.stopImmediatePropagation(); closeViewer();
    }
  }, true);

  document.addEventListener('keydown', function(e){
    // 上面還疊著比較圖（比大盤）、權值表這類視窗：這次 Esc 只關那個視窗（template 的處理），個股頁留著
    if (e.key === 'Escape'){
      if (e.defaultPrevented) return;
      var fm = document.getElementById('pfavm');
      if (fm && !fm.hidden){ fm.hidden = true; return; }                                      // 2026-11-07 使用者：Esc 一次只關最上面一層
      var dd = document.querySelectorAll('#pcard .kdd.open');
      if (dd.length){ [].forEach.call(dd, function(x){ x.classList.remove('open'); }); return; }
      if (['cmpmodal', 'iwmodal', 'mkmodal', 'twqmodal', 'rtcmodal', 'psadd'].some(function(id){ return document.getElementById(id); })) return;
      var pm = document.getElementById('psmenu') || document.getElementById('psctx');
      if (pm){ pm.remove(); return; }
      if (e.target && e.target.id && /^(psbin|pssqi)$/.test(e.target.id)) return;
      close(); return;
    }
    if (!document.querySelector('.pcard')) return;          // 面板沒開就不攔
    if (_US) return;
    if (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !e.ctrlKey && !e.metaKey && sdStep(e.key === 'ArrowDown' ? 1 : -1)){ e.preventDefault(); return; }
    var di = (ctx.dates || []).indexOf(ctx.date);
    if (di < 0 || !ctx.goDate) return;
    var cur = document.querySelector('.pcode');
    if (!cur) return;
    // 2026-11-07 使用者：← ＝較新、→ ＝較舊（跟頁首日期鈕同方向）
    if (e.key === 'ArrowRight' && di > 0){
      e.stopPropagation(); ctx.goDate(ctx.dates[di-1], cur.textContent);
    }
    if (e.key === 'ArrowLeft' && di < ctx.dates.length-1){
      e.stopPropagation(); ctx.goDate(ctx.dates[di+1], cur.textContent);
    }
  }, true);

  // flowBox / bindHover 開放給板塊展開用，不是給外部改狀態用。
  // 自選同業給比較圖用（template）：讀、寫名單；寫完個股頁兩區跟著重畫
  var peerApi = {find: peerFind,
    get: function(name){ var g = cgAll().filter(function(x){ return x.name === name; })[0]; return g ? g.members.map(function(m){ return m[0]; }) : null; },
    set: function(name, ids){ cgSetMembers(name, ids); if (window._phId) peerRefresh(window._phId); }};
  return {bind: bind, open: open, openUS: openUS, close: close, openViewer: openViewer, openText: openText, kData: kData, peer: peerApi,   // kData：族群比較圖（template）借用
          flowBox: flowBox, secTrendMount: secTrendMount, bindHover: bindHover, dualLine: dualLine, mini: mini,
          stackChart: stackChart};
})();
