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

  function flowBoxHTML(){
    if (!_flow) return '';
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
      ? '<span class="fbtns">' + btn(0, '全部') + btn(60, '60日') + btn(20, '20日') + '</span>'
      : '';
    return '<div class="psub">' + esc(title) + ctl + '</div>' +
      flowChart(v, d, label, '最新一日', 'bar') +
      (sparse
        ? '<div class="pnote">這份資料的日期不連續（缺了中間的交易日），' +
          '累計淨額會把不相鄰的點連成一條線、造成假的連續感，所以不顯示。' +
          '自建版有完整每日資料，那邊看得到。</div>'
        : flowChart(c, d, '法人累計淨額', (range ? '近 ' + n + ' 日累計' : '區間累計'), 'line'));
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
        '<i>區間領先（百分點）</i></span></div>'+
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
    var W = 540, H = 150, PL = 6, PR = 66, PT = 14, PB = 20;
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
    var W = 540, H = 132, PL = 6, PR = 62, PT = 12, PB = 18;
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
    [].forEach.call(document.querySelectorAll('.fbtn'), function (b){
      b.onclick = function (){
        _flowRange = parseInt(b.getAttribute('data-r'), 10) || 0;
        var wrap = document.getElementById('flowwrap');
        if (!wrap) return;
        wrap.innerHTML = flowBoxHTML();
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
    closeViewer();
    var m = document.getElementById('pmodal');
    if (m) m.innerHTML = '';
    document.body.style.overflow = '';
  }

  function open(id){
    var x = byId[id];
    if (!x) return;
    var t = (ctx.tdcc || {})[id];
    var a = (x.n5 == null || x.n20 == null) ? null : (x.n5/5 - x.n20/20);
    var cat = a == null ? null : ctx.catOf(x.n5, a);

    var chips = (x.sectors || []).map(function(s){
      return '<span class="pchip">'+esc(s)+'</span>'; }).join('');
    var tags = ctx.tagsOf ? ctx.tagsOf(x) : '';

    var short =
      // 收盤價放前面、漲跌放後面：先知道價位，再看今天漲跌多少（使用者 2026-10-14 指定順序）。
      (x.price == null ? '' : row('收盤價', '<b>'+x.price+'</b>', '')) +
      row('當日漲跌', '<b class="'+sgn(x.chg)+'">'+n(x.chg,2)+'%</b>', '') +
      row('法人當日買賣超', '<b class="'+sgn(x.n1)+'">'+amtN(x.n1)+'</b>',
          x.fpct==null ? '' : '佔成交金額 '+n(x.fpct,1)+'%') +
      // 成交金額是所有買賣超數字的分母。沒有它，10 億買超在台積電和在中小型股
      // 看起來一模一樣，但意義天差地遠——這欄是為了讓上面那行讀得出輕重。
      (x.amt==null ? '' :
        row('成交金額', '<b>'+amtP(x.amt)+'</b>',
            x.fpct==null ? '' :
            (Math.abs(x.fpct) >= 10 ? '法人主導' :
             Math.abs(x.fpct) >= 3  ? '法人明顯參與' : '法人影響有限'))) +
      row('近 5 日買賣超', '<b class="'+sgn(x.n5)+'">'+amtN(x.n5)+'</b>') +
      row('近 20 日累計', '<b class="'+sgn(x.n20)+'">'+amtN(x.n20)+'</b>') +
      // **改名叫「買盤加速」。** 排行榜那邊同一個數字就叫這個名字，
      // 面板卻叫「力道」——同一個指標兩個名字，使用者沒辦法把兩頁對起來。
      // 而且「力道」聽起來像「買超金額大不大」，實際上量的是速度變化。
      row('買盤加速', '<b class="'+sgn(a)+'">'+amtN(a)+'/天</b>',
          '近5日均 減 近20日均') +
      (a == null ? '' :
        hint('近 5 日的每日平均買超，減掉近 20 日的每日平均。'
           + '<b>問的是「最近買得比過去三週更兇嗎」，不是「買了多少」</b>——'
           + '法人還在淨賣、但賣得比以前慢，這個數字一樣會是正的。'
           + (a > 0 ? '目前是正的：買盤在加速（或賣壓在減緩）。'
                    : a < 0 ? '目前是負的：買盤在減速（或賣壓在加重）。' : ''))) +
      row('連續買賣', x.streak==null ? DASH :
          '<b class="'+sgn(x.streak)+'">'+(x.streak>0?'連買 ':'連賣 ')+Math.abs(x.streak)+' 天</b>');
      // 「外資持股比率」「潮汐象限」2026-10-14 拿掉：前者自建版沒有資料來源、永遠是「—」；
      // 後者跟上面「買盤加速」是同一組數字換個說法，泡泡圖上也看得到。


    // 每日法人買賣超與累計淨額。資料來自 ctx.dayStock(日期, 股號)，
    // 也就是入選紀錄表用的同一份，不另外取數，避免兩處數字對不起來。
    var flowBox = '';
    _flow = null;
    if (ctx.dayStock && ctx.dates && ctx.dates.length >= 2){
      var fd = ctx.dates.slice().sort(), fv = [], anyF = false;
      fd.forEach(function(dt){
        var y = ctx.dayStock(dt, id);
        if (y && y.n1 != null){ fv.push(y.n1); anyF = true; }
        else fv.push(null);
      });
      if (anyF){
        _flow = { dates: fd, vals: fv };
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

    // 自建版獨有：融資融券（散戶籌碼）
    var marg = '';
    if (x.mg != null){
      // 2026-10-16 使用者：融資改看「每日」變化（原本是近 5 日）；
      // 融券餘額、券資比拿掉——自己不會看，留著只是多讀兩行。
      var d1 = null;
      if (ctx.dates && ctx.dayStock){
        var dsorted = ctx.dates.slice().sort(), di = dsorted.indexOf(ctx.date);
        var yp = di > 0 ? ctx.dayStock(dsorted[di - 1], id) : null;
        if (yp && yp.mg != null) d1 = x.mg - yp.mg;
      }
      marg =
        '<div class="psec">'+
          '<div class="psech">散戶籌碼 · 融資<span>'+esc(ctx.date)+'　日更</span></div>'+
          row('融資餘額', '<b>'+cm(x.mg)+'</b> 張',
              d1 == null ? '' :
                '<span class="'+sgn(-d1)+'">較前一日 '+n(d1,0)+'</span>') +
          '<div class="pnote">融資是散戶槓桿：<b>融資增加＝散戶追多</b>。'+
          '實務上融資暴增常伴隨一波急殺。下方走勢圖看的是這段期間的變化。</div>'+
          marginChart(id) +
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
      mid =
        row('&gt; 1000 張持有比例',
            '<b>'+plain(t.p1000[d0],2)+'%</b>',
            t.p1000_chg[d0]==null ? '' :
              '<span class="'+sgn(t.p1000_chg[d0])+'">週變化 '+n(t.p1000_chg[d0],2)+'</span>') +
        row('&gt; 400 張持有比例',
            '<b>'+plain(t.p400[d0],2)+'%</b>',
            t.p400_chg[d0]==null ? '' :
              '<span class="'+sgn(t.p400_chg[d0])+'">週變化 '+n(t.p400_chg[d0],2)+'</span>') +
        row('總股東人數', '<b>'+cm(t.holders[d0])+'</b> 人',
            t.hchg[d0]==null ? '' :
              '<span class="'+sgn(-t.hchg[d0])+'">週變化 '+n(t.hchg[d0],0)+'</span>') +
        row('集保總張數', cm(t.lots[d0]) + ' 張') +
        '<div class="mrow">'+
          mini(t.p1000.slice(d0), t.dates.slice(d0), '&gt; 1000 張持有比例',
               '上升＝大戶加碼', true,
               function(x){ return x.toFixed(2) + '%'; }) +
          mini(t.p400.slice(d0), t.dates.slice(d0), '&gt; 400 張持有比例',
               '上升＝中實戶以上加碼', true,
               function(x){ return x.toFixed(2) + '%'; }) +
          mini(t.holders.slice(d0), t.dates.slice(d0), '總股東人數',
               '下降＝籌碼集中', false,
               function(x, d){ return d ? Math.round(x).toLocaleString() + ' 人'
                                        : Math.round(x).toLocaleString(); }) +
        '</div>'+
        '<div class="pnote">三張圖的顏色是<b>語意</b>不是數字正負：綠色代表往「籌碼集中」的方向走。'+
        '三張都綠（大戶與 400 張以上同步加碼、股東人數下降）是最乾淨的集中訊號。'+
        '<br><b>&gt;400 張漲、&gt;1000 張不動</b>＝進場的是 400～1000 張的中實戶，'+
        '真正的大戶沒跟，這種抬轎通常比大戶進場弱。'+
        '兩者的差距就是中實戶那一段。</div>';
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

      var BITS = [[1,'強勢','t-strong'],[2,'新高','t-newhigh'],
                  [4,'三線開花','t-sx'],[8,'量大強漲','t-vol']];
      var body = all.map(function(dt){
        var m = maskOf[dt] || 0;
        var y = ctx.dayStock ? ctx.dayStock(dt, id) : null;
        var tg = BITS.filter(function(b){ return m & b[0]; })
                     .map(function(b){ return '<span class="ptag '+b[2]+'">'+b[1]+'</span>'; }).join('');
        var flow = y
          ? '<td>'+(y.price==null?DASH:y.price)+'</td>'+
            '<td class="'+sgn(y.chg)+'">'+n(y.chg,2)+'%</td>'+
            '<td class="'+sgn(y.n1)+'">'+n(y.n1,2)+'</td>'+
            '<td class="'+sgn(y.n5)+'">'+n(y.n5,2)+'</td>'+
            '<td class="'+sgn(y.n20)+'">'+n(y.n20,2)+'</td>'
          : '<td colspan="5" class="zero nof">無 Tide 快照</td>';
        return '<tr class="'+(m?'picked':'')+(dt===ctx.date?' cur':'')+'"'+
               (y ? ' data-d="'+dt+'"' : '')+'>'+
          '<td>'+esc(dt)+'</td>'+ flow +
          '<td style="text-align:left">'+(tg || '<span class="zero">'+DASH+'</span>')+'</td></tr>';
      }).join('');

      var summary = pickDates.length
        ? '<div class="phsum">'+
            '<div><span>首次入選</span><b>'+esc(first)+'</b></div>'+
            '<div><span>最近入選</span><b>'+esc(last)+'</b></div>'+
            '<div><span>入選天數</span><b>'+pickDates.length+'</b> 天</div>'+
          '</div>'
        : '<div class="pempty">在收錄範圍內，這檔從未被選股系統選到。</div>';

      hist =
        '<div class="psec">'+
          '<div class="psech">入選紀錄<span>選股站 '+esc(H.months[0])+' ~ '+esc(H.months[H.months.length-1])+'</span></div>'+
          summary +
          (pickDates.length || (ctx.dates||[]).length ?
          '<div class="phwrap"><table class="phist"><thead><tr><th>日期</th><th>收盤</th><th>漲跌</th>'+
          '<th>法人1日</th><th>法人5日</th><th>法人20日</th>'+
          '<th style="text-align:left">藏鋒</th></tr></thead><tbody>'+body+'</tbody></table></div>' : '')+
          '<div class="pnote">藍底＝該日入選，金框＝目前所看日期。'+
          '<b>入選紀錄來自選股站的完整歷史</b>，但資金數字只有本工具抓過 Tide 快照的日子才有，'+
          '其餘顯示「無 Tide 快照」——那是我們沒存，不是當天沒有資金流動。'+
          '有資金數字的列可點擊切換日期。</div>'+
        '</div>';
    }

    var tdate = (t && t.dates && d0 >= 0) ? t.dates[d0] : null;

    // 月營收（接到單）：近 13 個月營收柱狀＋每月年增。2026-10-17 本機試做。
    // 柱子高度＝營收（億），柱子下面是年增率，紅＝成長、綠＝衰退（台股慣例）。
    var RV = (typeof BUNDLE !== 'undefined' && BUNDLE.rev) || {};
    var rv = RV.s && RV.s[id];
    var revHTML = '';
    if (rv){
      var vs = rv[0], ys = rv[1], hiN = rv[2], fl = rv[3] || '';
      // 柱子**不從 0 起算**（使用者 2026-10-17：從 0 起算一坨看不出高低）。
      // 底線放在最低月份再往下 15% 的全距，最低那根約 13% 高、最高那根滿格；
      // 每根上面直接寫營收數字，最高的那根上金色，不會因為放大差異而誤讀。
      var okv = vs.filter(function(v){ return v != null; });
      var mx = Math.max.apply(null, okv.concat([0.01])), mn = Math.min.apply(null, okv.concat([mx]));
      var floor = mn - (mx - mn) * 0.15;
      if (!(mx > floor)) floor = 0;
      var lastV = vs[vs.length - 1], lastY = ys[ys.length - 1];
      var prevV = vs[vs.length - 2];
      var mom = (lastV != null && prevV) ? (lastV / prevV - 1) * 100 : null;
      var mlab = function(m){ return +m.slice(5) + '月'; };
      var pctS = function(v){ return v == null ? '—' : (v >= 0 ? '+' : '') + v.toFixed(1) + '%'; };
      var tags = [];
      if (fl.indexOf('h') >= 0) tags.push(hiN >= 36 ? '近 3 年新高' : '創 ' + hiN + ' 個月新高');
      if (fl.indexOf('a') >= 0) tags.push('年增加速');
      if (fl.indexOf('t') >= 0) tags.push('年增轉正');
      revHTML =
        '<div class="psec">'+
          '<div class="psech">月營收 · 接到單<span>' + esc(RV.m[RV.m.length - 1]) + '　每月 10 日前公布</span></div>'+
          '<div class="prvtop">'+
            '<div><span>' + mlab(RV.m[RV.m.length - 1]) + '營收</span><b>' + (lastV == null ? '—' : lastV.toFixed(2) + ' 億') + '</b></div>'+
            '<div><span>年增</span><b class="' + (lastY >= 0 ? 'up' : 'down') + '">' + pctS(lastY) + '</b></div>'+
            '<div><span>月增</span><b class="' + (mom >= 0 ? 'up' : 'down') + '">' + pctS(mom) + '</b></div>'+
            (tags.length ? '<div class="prvtags">' + tags.map(function(x){ return '<i>' + x + '</i>'; }).join('') + '</div>' : '')+
          '</div>'+
          '<div class="prvbars">' + vs.map(function(v, k){
            var h = v == null ? 0 : Math.max(3, (v - floor) / (mx - floor) * 100);
            var y = ys[k];
            return '<div class="prvb' + (k === vs.length - 1 ? ' cur' : '') + (v != null && v === mx ? ' top' : '') +
                     '" title="' + esc(RV.m[k]) + '　' +
                     (v == null ? '無資料' : v.toFixed(2) + ' 億　年增 ' + pctS(y)) + '">'+
                     '<div class="prvbar"><i style="height:' + h.toFixed(1) + '%"><b>' +
                       (v == null ? '' : v >= 100 ? Math.round(v) : v.toFixed(v >= 10 ? 1 : 2)) + '</b></i></div>'+
                     '<em class="' + (y == null ? '' : y >= 0 ? 'up' : 'down') + '">' + (y == null ? '—' : (y >= 0 ? '+' : '') + Math.round(y) + '%') + '</em>'+
                     '<s>' + (k === 0 || RV.m[k].slice(5) === '01' ? RV.m[k].slice(2, 4) + '/' + (+RV.m[k].slice(5)) : mlab(RV.m[k])) + '</s></div>';
          }).join('') + '</div>'+
          '<div class="pnote">柱子＝每月營收（億，數字寫在柱子上；最高的月份是金色），高度從最低月份附近起算、把差異放大。下面是年增率：紅＝比去年同月多、綠＝少。最右邊深色的是最新一個月。</div>'+
        '</div>';
    }

    // 藏鋒報告：雲端硬碟「藏鋒重點企業 > 代號 > 1.資訊摘要」的檔案（drive_reports.py）。
    // 只放連結，點了在新分頁開雲端硬碟——看得到內容的還是只有原本有權限的人。
    // 研究報告排最前；集保週報每週一份，只列最新一份。
    var reps = (typeof BUNDLE !== 'undefined' && BUNDLE.reports && BUNDLE.reports[id]) || [];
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
      repHTML =
        '<div class="psec">'+
          '<div class="psech">藏鋒報告<span>雲端硬碟 1.資訊摘要</span></div>'+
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

    document.getElementById('pmodal').innerHTML =
      '<div class="pbg" id="pbg"><div class="pcard" id="pcard">'+
        '<div class="phead">'+
          '<div><span class="pcode">'+esc(x.id)+'</span> <span class="pname">'+esc(x.name)+'</span></div>'+
          '<button class="pclose" id="pclose" title="關閉">&#10005;</button>'+
        '</div>'+
        (chips ? '<div class="pchips">'+chips+'</div>' : '') +
        (x.hit ? '<div class="ptags">'+tags+
           (x.r20!=null ? '<span class="pr20 '+sgn(x.r20)+'">20日 '+n(x.r20,2)+'%</span>' : '')+
         '</div>' : '') +
        repHTML +
        '<div class="psec">'+
          '<div class="psech">短期 · 法人資金'+
            '<span class="pdate">'+
              '<button class="pnav" id="pprev" title="前一個交易日">&#9664;</button>'+
              esc(ctx.date)+'　日更'+
              '<button class="pnav" id="pnext" title="後一個交易日">&#9654;</button>'+
            '</span></div>'+
          short + flowBox +
        '</div>'+
        '<div class="psec">'+
          '<div class="psech">中期 · 集保籌碼<span>'+(tdate ? esc(tdate)+'　週更' : '無資料')+'</span></div>'+
          mid+
        '</div>'+
        revHTML+
        marg+
        (ctx.chainHTML ? ctx.chainHTML(id) : '') +
        hist+
      '</div></div>';

    document.body.style.overflow = 'hidden';
    document.getElementById('pclose').onclick = close;

    // 範圍按鈕：只重畫「每日資金」那一區，不動整個面板，
    // 這樣捲動位置與其他區塊的狀態都不會被重置。
    bindFlowBtns();

    bindHover();
    bindReports();

    // 面板內切換日期：不關面板、停在同一檔股票，方便逐日看同一檔的變化
    var di = (ctx.dates || []).indexOf(ctx.date);
    var pv = document.getElementById('pprev'), nx = document.getElementById('pnext');
    if (pv && nx){
      pv.disabled = (di <= 0);
      nx.disabled = (di < 0 || di >= (ctx.dates || []).length - 1);
      pv.onclick = function(e){ e.stopPropagation(); if (di > 0) ctx.goDate(ctx.dates[di-1], id); };
      nx.onclick = function(e){ e.stopPropagation();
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


  // 藏鋒報告的站內預覽：蓋在面板上面，用雲端硬碟的 /preview 嵌入。
  // 看得到內容的仍只有本來就有雲端硬碟權限、而且瀏覽器登入了該 Google 帳號的人；
  // 沒登入或沒權限時嵌入框會顯示 Google 的提示，所以右上角留「在雲端硬碟開啟」當退路。
  function bindReports(){
    [].forEach.call(document.querySelectorAll('#pmodal .prepi[data-fid]'), function(a){
      a.onclick = function(e){
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;   // 想開新分頁的照舊
        e.preventDefault(); e.stopPropagation();
        openViewer(a.getAttribute('data-fid'), a.getAttribute('data-fnm'), a.href);
      };
    });
  }
  function closeViewer(){
    var v = document.getElementById('pview');
    if (v) v.parentNode.removeChild(v);
  }
  function openViewer(fid, name, href){
    closeViewer();
    var v = document.createElement('div');
    v.id = 'pview';
    v.innerHTML =
      '<div class="pvbox">' +
        '<div class="pvhd"><b>' + esc(name || '') + '</b>' +
          '<a href="' + esc(href) + '" target="_blank" rel="noopener">在雲端硬碟開啟</a>' +
          '<button class="pvx" title="關閉（Esc）">&#10005;</button></div>' +
        '<iframe src="https://drive.google.com/file/d/' + encodeURIComponent(fid) + '/preview" allow="autoplay"></iframe>' +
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
    if (e.key === 'Escape'){ close(); return; }
    if (!document.querySelector('.pcard')) return;          // 面板沒開就不攔
    if (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
    var di = (ctx.dates || []).indexOf(ctx.date);
    if (di < 0 || !ctx.goDate) return;
    var cur = document.querySelector('.pcode');
    if (!cur) return;
    if (e.key === 'ArrowLeft'  && di > 0){
      e.stopPropagation(); ctx.goDate(ctx.dates[di-1], cur.textContent);
    }
    if (e.key === 'ArrowRight' && di < ctx.dates.length-1){
      e.stopPropagation(); ctx.goDate(ctx.dates[di+1], cur.textContent);
    }
  }, true);

  // flowBox / bindHover 開放給板塊展開用，不是給外部改狀態用。
  return {bind: bind, open: open, close: close,
          flowBox: flowBox, bindHover: bindHover, dualLine: dualLine, mini: mini,
          stackChart: stackChart};
})();
