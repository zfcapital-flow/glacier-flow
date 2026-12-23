/* 泡泡圖：資金流向矩陣
   軸與公式完全照 Tide 的定義（已用四象限檔數 65/5/10/30 驗證吻合）
     X = net_5d_yi              近 5 日法人買賣超累積（億）
     Y = accel                  = net_5d_yi/5 - net_20d_yi/20（億/天）
                                 正 = 跟近 20 日比轉強（買得更多或賣得變少；2026-11-03 起畫面上叫「力道變化」）
     size = |net_20d_yi|        近 20 日累積資金規模
   四象限：
     右上 漲潮(加速流入) │ 右下 輪動(流入但放緩)
     左上 觀望(流出但放緩) │ 左下 退潮(加速流出)
*/

var CHART = (function(){

  var CAT = {
    // 資金流入／流出也吃漲跌配色——台股慣例紅＝進、綠＝出。
    // 不然表格的「法人買超 +12.3」是紅的、泡泡圖的「漲潮」是綠的，
    // 同一件事兩個顏色。
    // 2026-10-24 使用者：不用潮汐比喻（漲潮／輪動／觀望／退潮），直接寫象限的意思
    green:  {label:'加速流入', sub:'在流入，而且愈來愈快', color:'var(--rise)'},
    yellow: {label:'流入放緩', sub:'還在流入，但變慢了',   color:'var(--gold)'},
    gray:   {label:'流出放緩', sub:'還在流出，但變慢了',   color:'#8b93a1'},
    red:    {label:'加速流出', sub:'在流出，而且愈來愈快', color:'var(--fall)'}
  };
  var CAT_ORDER = ['green','yellow','gray','red'];

  function accelOf(d){
    if (d == null || d.n5 == null || d.n20 == null) return null;
    return d.n5/5 - d.n20/20;
  }
  // 滑鼠提示的「力道變化」（2026-11-03 使用者：近 20 日大賣、近 5 日小賣卻寫成「買盤加速」很不 OK）：
  // 不再用「買盤加速」這種名字，直接寫兩個每天平均＋一句結論。還在賣、只是賣得少，寫「賣壓減輕」，不會看起來像在買。
  // 2026-11-03 使用者：結論統一用泡泡圖的四個名稱（跟 catOf 同一個分法）；正負號反過來的另外加註
  function flowWord(n5, n20){
    var d5 = n5/5, d20 = n20/20, a = d5 - d20;
    if (n5 > 0) return a > 0 ? '加速流入' + (d20 < 0 ? '（由賣轉買）' : '') : '流入放緩';
    return a > 0 ? '流出放緩' : '加速流出' + (d20 > 0 ? '（由買轉賣）' : '');
  }
  function flowAvg(n5, n20){
    var w = function(v){ return (v >= 0 ? '買 ' : '賣 ') + Math.abs(v).toFixed(1) + ' 億'; };
    return '每天平均：近 5 日' + w(n5/5) + '，近 20 日' + w(n20/20);
  }
  function flowTip(n5, n20){
    if (n5 == null || n20 == null) return '';
    return flowAvg(n5, n20) + ' → <b>' + flowWord(n5, n20) + '</b>';
  }
  function catOf(n5, a){
    if (n5 > 0 && a > 0)  return 'green';
    if (n5 > 0 && a <= 0) return 'yellow';
    if (n5 <= 0 && a > 0) return 'gray';
    return 'red';
  }

  /* 對稱對數：0 附近近似線性，兩端壓縮，對應 Tide 的 1/2/5/10/20/50… 刻度 */
  function symlog(v){ return (v < 0 ? -1 : 1) * Math.log10(1 + Math.abs(v)); }

  // 刻度候選分三級：1/2/5 優先，其次 1.5/3/7，最後 4/6/8/9。
  // 縮放之後可視範圍變窄，才會輪到後面兩級補進來；全景時畫面距離不夠，
  // 後兩級會被擋掉，看到的還是原本的 1/2/5/10/20/50…。
  var LADDER_TIERS = [[1,2,5], [1.5,3,7], [4,6,8,9]];
  function ladderCands(){
    var out = [], t, k, m, v;
    for (t = 0; t < LADDER_TIERS.length; t++){
      var tier = [];
      for (k = -2; k <= 4; k++){
        for (m = 0; m < LADDER_TIERS[t].length; m++){
          v = LADDER_TIERS[t][m] * Math.pow(10, k);
          tier.push(Math.round(v * 1000) / 1000);
        }
      }
      tier.sort(function(a,b){ return a-b; });
      out.push(tier);
    }
    return out;
  }
  var CANDS = ladderCands();
  /* vLo,vHi：可視範圍的實際數值；pf：數值→畫面座標；gap：兩個刻度至少隔幾 px */
  function tickList(vLo, vHi, pf, gap){
    var kept = [0];
    CANDS.forEach(function(tier){
      tier.forEach(function(v){
        [v, -v].forEach(function(w){
          if (w > vHi || w < vLo) return;
          var p = pf(w);
          for (var i = 0; i < kept.length; i++){
            if (Math.abs(pf(kept[i]) - p) < gap) return;
          }
          kept.push(w);
        });
      });
    });
    return kept.sort(function(a,b){ return a-b; });
  }

  function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function n1(v){ return v==null ? '—' : (v>0?'+':'')+v.toFixed(1); }
  function n2(v){ return v==null ? '—' : (v>0?'+':'')+v.toFixed(2); }

  /* items: [{id,label,x,y,size,cat,ring,ringText,tip}] */
  // 每張圖（opts.keep 當名字）最後看的範圍與點選的象限：點泡泡展開成分股會整張重畫，
  // 2026-11-04 起放大到某個象限後點泡泡，重畫完要停在原本的位置（opts.restore），不要跳回全景
  var SAVED = {};
  function draw(host, items, opts){
    opts = opts || {};
    // 2026-11-21 使用者（對內／對外兩邊同一份）：手機上 1200 寬的座標縮到不到 400 寬，名字只剩約 4px →
    // 容器窄於 NARROW_W 就改用 560×600 的座標（泡泡位置、刻度、標籤避讓都照 W／H 算，字自然變大），泡泡半徑乘 RK 跟著縮；
    // 用容器實際寬度判斷，轉向或視窗大小改變時由下面的 ResizeObserver 重畫
    var W = 1200, H = 620, RK = 1, NARROW_W = 640;
    var PAD = {l:74, r:26, t:30, b:62};

    if (!items.length){
      host.innerHTML = '<div class="empty">目前條件下沒有可畫的資料。</div>';
      return;
    }

    var xs = items.map(function(d){ return d.x; }),
        ys = items.map(function(d){ return d.y; });
    var xMin = Math.min.apply(null, xs), xMax = Math.max.apply(null, xs);
    var yMin = Math.min.apply(null, ys), yMax = Math.max.apply(null, ys);
    // 保證 0 在畫面內，並留邊
    xMin = Math.min(xMin, 0); xMax = Math.max(xMax, 0);
    yMin = Math.min(yMin, 0); yMax = Math.max(yMax, 0);

    var sxMin = symlog(xMin), sxMax = symlog(xMax);
    var syMin = symlog(yMin), syMax = symlog(yMax);
    var xPad = (sxMax - sxMin) * 0.06 || 1, yPad = (syMax - syMin) * 0.10 || 1;
    sxMin -= xPad; sxMax += xPad; syMin -= yPad; syMax += yPad;

    // 縮放用：B 是全景範圍，V 是目前看到的範圍（都是 symlog 空間）。
    // 縮放是「改座標範圍重畫」，不是把整張 SVG 放大——泡泡半徑與文字大小
    // 維持不變，所以放大之後擠在一起的泡泡才會真的被拉開、標籤也會重新排。
    var B = {x0: sxMin, x1: sxMax, y0: syMin, y1: syMax};
    var V = {x0: B.x0, x1: B.x1, y0: B.y0, y1: B.y1};
    var PW, PH;
    function setDims(){
      var cw = host.clientWidth, nar = cw > 0 && cw < NARROW_W;
      W = nar ? 560 : 1200; H = nar ? 600 : 620; RK = nar ? Math.sqrt(W / 1200) : 1;
      PW = W - PAD.l - PAD.r; PH = H - PAD.t - PAD.b;
    }
    setDims();
    var MIN_FRAC = 0.04;                      // 最多放大 25 倍
    var curQ = null;                           // 目前點選的象限（上方四張卡片），null＝沒選
    var sv = opts.keep && opts.restore ? SAVED[opts.keep] : null;
    if (sv){
      V = {x0: Math.max(B.x0, sv.V.x0), x1: Math.min(B.x1, sv.V.x1), y0: Math.max(B.y0, sv.V.y0), y1: Math.min(B.y1, sv.V.y1)};
      if (!(V.x1 > V.x0 && V.y1 > V.y0)) V = {x0: B.x0, x1: B.x1, y0: B.y0, y1: B.y1};
      else curQ = sv.q;
    }
    function px(v){ return PAD.l + (symlog(v) - V.x0) / (V.x1 - V.x0) * PW; }
    function py(v){ return H - PAD.b - (symlog(v) - V.y0) / (V.y1 - V.y0) * PH; }
    function invS(u){ return (u < 0 ? -1 : 1) * (Math.pow(10, Math.abs(u)) - 1); }

    var maxSize = Math.max.apply(null, items.map(function(d){ return d.size || 0; })) || 1;
    var rMin = opts.rMin || 3.5, rMax = opts.rMax || 30;
    function rad(s){ return (rMin + (rMax - rMin) * Math.sqrt((s||0)/maxSize)) * RK; }

    function render(quick){
    var L = PAD.l, R = W - PAD.r, T = PAD.t, Bt = H - PAD.b;
    function clampv(v, a, b){ return Math.max(a, Math.min(b, v)); }
    var x0 = px(0), y0 = py(0), s = [];
    s.push('<defs><clipPath id="plotclip"><rect x="'+L+'" y="'+T+'" width="'+PW+'" height="'+PH+'"/></clipPath></defs>');

    // 象限底色
    function quad(xa,xb,ya,yb,c){
      xa = clampv(xa, L, R); xb = clampv(xb, L, R); ya = clampv(ya, T, Bt); yb = clampv(yb, T, Bt);
      if (xa === xb || ya === yb) return '';
      return '<rect x="'+Math.min(xa,xb)+'" y="'+Math.min(ya,yb)+'" width="'+Math.abs(xb-xa)+
             '" height="'+Math.abs(yb-ya)+'" fill="'+c+'" opacity=".045"/>';
    }
    s.push(quad(x0, W-PAD.r, PAD.t, y0, CAT.green.color));
    s.push(quad(x0, W-PAD.r, y0, H-PAD.b, CAT.yellow.color));
    s.push(quad(PAD.l, x0, PAD.t, y0, CAT.gray.color));
    s.push(quad(PAD.l, x0, y0, H-PAD.b, CAT.red.color));

    // 格線
    tickList(invS(V.x0), invS(V.x1), px, 42).forEach(function(v){
      var p = px(v);
      if (p < PAD.l-1 || p > W-PAD.r+1) return;
      s.push('<line x1="'+p+'" x2="'+p+'" y1="'+PAD.t+'" y2="'+(H-PAD.b)+'" class="gl"/>');
      s.push('<text x="'+p+'" y="'+(H-PAD.b+16)+'" class="ax" text-anchor="middle">'+
             (v>0?'+':'')+v+'</text>');
    });
    tickList(invS(V.y0), invS(V.y1), py, 30).forEach(function(v){
      var p = py(v);
      if (p < PAD.t-1 || p > H-PAD.b+1) return;
      s.push('<line x1="'+PAD.l+'" x2="'+(W-PAD.r)+'" y1="'+p+'" y2="'+p+'" class="gl"/>');
      s.push('<text x="'+(PAD.l-8)+'" y="'+(p+4)+'" class="ax" text-anchor="end">'+
             (v>0?'+':'')+v+'</text>');
    });

    // 零軸
    if (x0 >= L && x0 <= R) s.push('<line x1="'+x0+'" x2="'+x0+'" y1="'+PAD.t+'" y2="'+(H-PAD.b)+'" class="zl"/>');
    if (y0 >= T && y0 <= Bt) s.push('<line x1="'+PAD.l+'" x2="'+(W-PAD.r)+'" y1="'+y0+'" y2="'+y0+'" class="zl"/>');

    // 象限標籤
    var qboxes = [];      // 象限標籤的範圍：名字標籤不能壓上去（2026-10-28 使用者：鴻海、伺服器 ODM 蓋住「加速流入 ★」）
    function ql(t, x, y, anchor, c){
      var qw = 0; for (var qi = 0; qi < t.length; qi++) qw += t.charCodeAt(qi) > 255 ? 14.5 : 14.5 * 0.62;
      var qx0 = anchor === 'end' ? x - qw : x;
      qboxes.push([qx0 - 4, qx0 + qw + 4, y - 16, y + 5]);
      return '<text x="'+x+'" y="'+y+'" class="ql" text-anchor="'+anchor+'" fill="'+c+'">'+t+'</text>';
    }
    if (x0 < R && y0 > T)  s.push(ql('加速流入 ★', W-PAD.r-10, PAD.t+18, 'end',   CAT.green.color));
    if (x0 > L && y0 > T)  s.push(ql('流出放緩', PAD.l+10,   PAD.t+18, 'start', CAT.gray.color));
    if (x0 < R && y0 < Bt) s.push(ql('流入放緩', W-PAD.r-10, H-PAD.b-10, 'end',   CAT.yellow.color));
    if (x0 > L && y0 < Bt) s.push(ql('加速流出',   PAD.l+10,   H-PAD.b-10, 'start', CAT.red.color));

    // 軸名
    // 橫軸標題跟縱軸同一個寫法：箭頭＋中間講「量的是什麼」，置中放在繪圖區下方。
    // 原本是左右兩端各一句「← 近5日法人賣超」「近5日法人買超 →」，沒有中間那句，
    // 跟縱軸的「更偏買　比近20日平均　更偏賣」讀起來不對稱（使用者 2026-10-14 指出）。
    s.push('<text x="'+(PAD.l + PW/2)+'" y="'+(H-PAD.b+40)+'" class="axn axh" text-anchor="middle">← 更偏賣　　近 5 日法人買賣超累計（億）　　更偏買 →</text>');
    // **縱軸標題用中文直排（字正立），不要 rotate(-90)。**
    // 旋轉之後中文是躺著的——螢幕上量到 17×203，字全部側躺，很難讀。
    // writing-mode:vertical-rl + text-orientation:upright 才是中文的直排，
    // 字保持正立、由上往下讀。箭頭也要跟著改成 ↑↓，← → 直排會指錯方向。
    // 直排標題以繪圖區垂直中心為錨點（text-anchor:middle 在直排時就是上下置中）
    s.push('<text class="axn axv" x="18" y="'+(PAD.t + PH/2)+'" text-anchor="middle">↑ 轉強　　力道變化（跟近 20 日比）　　轉弱 ↓</text>');

    // 繪製順序（由下而上）：背景 → 其餘大到小 → **當天前 TOP_N 名**。
    //
    // 原本是單純「大的先畫、小的疊在上面」，為的是讓小泡泡點得到。
    // 代價是當天金額最大的那幾顆被壓在最底層，可能被一堆小泡泡蓋掉——
    // 而那幾顆正是最該被看到的。改成把前 TOP_N 名提到最上層（抄自 Tide 的作法），
    // 前 TOP_N 名之間仍維持大到小，所以其中較小的那幾顆照樣點得到。
    var TOP_N = 10;
    var real = items.filter(function(d){ return !d.bg; })
                    .sort(function(a,b){ return (b.size||0)-(a.size||0); });
    var rank = {};                                  // id -> 名次（0 起算）
    real.forEach(function(d, i){ rank[items.indexOf(d)] = i; });

    var sorted = items.slice().sort(function(a,b){
      if (!!a.bg !== !!b.bg) return a.bg ? -1 : 1;   // 背景永遠在最底層
      var ta = rank[items.indexOf(a)] < TOP_N, tb = rank[items.indexOf(b)] < TOP_N;
      if (ta !== tb) return ta ? 1 : -1;             // 前 TOP_N 名提到最上層
      return (b.size||0)-(a.size||0);
    });

    // 文字另外收一層，最後才畫。
    // 原本標籤跟著自己的 <g> 走，於是後畫的泡泡會蓋掉先畫泡泡的標籤——
    // 這是「大泡泡被蓋住」最實際的症狀（圓圈半透明看得到，標籤被蓋掉就真的看不到了）。
    // .bt / .bl 在 CSS 已經是 pointer-events:none，移出來不影響 hover。
    var labels = [];

    // 粗估文字寬度：中日韓字元約等於字級，ASCII 約 0.6 倍（粗體）。
    // 2026-10-28：原本用 11.5px 估，但 CSS 的 .bl 是 13px 粗體 → 每個標籤估窄了一截，防重疊漏掉（使用者回報標籤疊在一起）
    function textW(t, fs){
      var w = 0;
      for (var i = 0; i < t.length; i++) w += t.charCodeAt(i) > 255 ? fs : fs * 0.62;
      return w;
    }
    // 已放置的標籤框，用來擋重疊。依名次由前往後放，所以衝突時大的贏。
    // 一開始先放：四角的象限標籤、半徑 ≥ 10 的大泡泡（標籤不要蓋在大泡泡上，看不清楚）
    var placed = qboxes.slice();
    function fits(x0b, x1b, y0b, y1b){
      if (x0b < PAD.l || x1b > W - PAD.r) return false;   // 超出繪圖區就不畫
      for (var i = 0; i < placed.length; i++){
        var p = placed[i];
        if (x0b < p[1] && x1b > p[0] && y0b < p[3] && y1b > p[2]) return false;
      }
      placed.push([x0b, x1b, y0b, y1b]);
      return true;
    }

    s.push('<g clip-path="url(#plotclip)">');
    sorted.forEach(function(d){
      var idx = items.indexOf(d);
      var cx = px(d.x), cy = py(d.y), r = rad(d.size), c = CAT[d.cat].color;
      if (d.bg) r = Math.min(r, 4.5);
      if (cx < L - r - 6 || cx > R + r + 6 || cy < T - r - 6 || cy > Bt + r + 6) return;
      s.push('<g class="bub'+(d.bg?' bg':'')+'" data-i="'+idx+'">');
      s.push('<circle cx="'+cx+'" cy="'+cy+'" r="'+r+'" fill="'+c+'" fill-opacity="'+
             (d.bg?0.10:(d.ring?0.38:0.20))+'" stroke="'+c+'" stroke-width="1" stroke-opacity="'+
             (d.bg?'.28':'.85')+'"/>');
      if (d.ring && !d.bg){
        s.push('<circle cx="'+cx+'" cy="'+cy+'" r="'+(r+3.5)+'" fill="none" stroke="var(--gold)" stroke-width="2"/>');
      }
      s.push('</g>');
      if (d.ringText && !d.bg && r >= 11){
        labels.push('<text x="'+cx+'" y="'+(cy+4)+'" class="bt" text-anchor="middle">'+esc(d.ringText)+'</text>');
      }
    });

    s.push('</g>');

    // 標籤：每一顆都試著標，能不能標由「會不會疊到別人」決定，不由半徑決定。
    //
    // 原本的規則是 r >= 16 才標，小泡泡完全沒有名字，看不出那是誰。
    // 但只是把門檻放寬沒有用：2026-10-02 實測，那天前 10 名剛好都 r >= 21，
    // 本來就過得了舊門檻，改成「前 10 名一律標」一個新標籤都沒多出來，
    // 反而被防重疊擋掉 2 個（16 → 14）。真正的限制從來不是半徑，是空間。
    //
    // 所以改成：全部都送進來排，依金額由大到小放，放得下就放、疊到了就跳過。
    // 大的先放代表衝突時讓位的一定是比較不重要的那顆，而且標出來的保證讀得到
    // ——Tide 是每顆都標，但它沒有防重疊，標籤互相壓住的地方其實也讀不到。
    var bigs = [];                                   // 大泡泡的範圍（自己的標籤本來就排在泡泡外圍，不會撞到自己）
    if (!quick) real.forEach(function(d){
      var r0 = rad(d.size), bx = px(d.x), by = py(d.y);
      if (r0 >= 10 && !d.bg) bigs.push([bx - r0 * 0.8, bx + r0 * 0.8, by - r0 * 0.8, by + r0 * 0.8, d]);
    });
    real.forEach(function(d, i){
      if (quick || !d.label) return;          // 動畫影格不排名字，停下來才排（2026-10-24 平滑縮放）
      var r = rad(d.size);
      var cx = px(d.x), cy = py(d.y);
      if (cx < L || cx > R || cy < T || cy > Bt) return;
      var w = textW(String(d.label), 13) + 4, h = 15;

      // **八個方位 × 兩圈距離，不是只有上下。**
      //
      // 原本只試正上方、正下方，擠不下就放棄——右上角那一區（金融保險、
      // 塑膠工業、太空經濟、航運業、HVLP 高階銅箔…）泡泡全疊在一起，
      // 結果一半以上沒有名字，使用者看到的就是一團沒有標示的圈圈。
      //
      // 挪開的標籤要畫引線，否則「這個名字是指哪一顆」會猜錯——
      // 那比沒有標籤更糟。正上方／正下方不畫，它們本來就貼著泡泡。
      var cands = [];
      [0, 1].forEach(function(ring){
        var g = ring * 14;                     // 第二圈再往外推 14px
        cands.push({dx: 0,            dy: -(r + 9 + g),  a: 'middle', lead: ring > 0});
        cands.push({dx: 0,            dy: (r + 15 + g),  a: 'middle', lead: ring > 0});
        cands.push({dx: r + 7 + g,    dy: 4,             a: 'start',  lead: true});
        cands.push({dx: -(r + 7 + g), dy: 4,             a: 'end',    lead: true});
        cands.push({dx: r * 0.75 + 6 + g,    dy: -(r * 0.75 + 7 + g), a: 'start', lead: true});
        cands.push({dx: -(r * 0.75 + 6 + g), dy: -(r * 0.75 + 7 + g), a: 'end',   lead: true});
        cands.push({dx: r * 0.75 + 6 + g,    dy: (r * 0.75 + 11 + g), a: 'start', lead: true});
        cands.push({dx: -(r * 0.75 + 6 + g), dy: (r * 0.75 + 11 + g), a: 'end',   lead: true});
      });

      for (var ci = 0; ci < cands.length; ci++){
        var c0 = cands[ci];
        var tx = cx + c0.dx, ty = cy + c0.dy;
        var x0b = c0.a === 'middle' ? tx - w / 2 : c0.a === 'start' ? tx : tx - w;
        var x1b = x0b + w;
        var y0b = ty - h + 2, y1b = ty + 3;
        if (y0b < PAD.t || y1b > H - PAD.b) continue;   // 上下也要留在繪圖區內
        var hitBig = false;
        for (var bi = 0; bi < bigs.length; bi++){
          var bg0 = bigs[bi];
          if (bg0[4] !== d && x0b < bg0[1] && x1b > bg0[0] && y0b < bg0[3] && y1b > bg0[2]){ hitBig = true; break; }
        }
        if (hitBig) continue;
        if (!fits(x0b, x1b, y0b, y1b)) continue;
        if (c0.lead){
          // 引線：從泡泡邊緣拉到標籤靠泡泡的那一側，細且淡，不要搶過資料。
          var ex = c0.a === 'start' ? x0b - 3 : c0.a === 'end' ? x1b + 3 : tx;
          var ey = ty - 3;
          var len = Math.sqrt(c0.dx * c0.dx + c0.dy * c0.dy) || 1;
          labels.push('<line class="bll" x1="'+(cx + c0.dx / len * r)+'" y1="'+(cy + c0.dy / len * r)+
                      '" x2="'+ex+'" y2="'+ey+'"/>');
        }
        labels.push('<text x="'+tx+'" y="'+ty+'" class="bl" text-anchor="'+c0.a+'">'+
                    esc(d.label)+'</text>');
        break;
      }
    });
    s.push(labels.join(''));

    var zoomed = (V.x1 - V.x0) < (B.x1 - B.x0) - 1e-9 || (V.y1 - V.y0) < (B.y1 - B.y0) - 1e-9;
    host.innerHTML =
      '<div class="chartwrap'+(zoomed?' zoomed':'')+(quick?' moving':'')+'"><svg viewBox="0 0 '+W+' '+H+'" class="bubchart">'+s.join('')+'</svg>'+
      '<div class="zctl">'+
        '<button type="button" data-z="in" title="放大">＋</button>'+
        '<button type="button" data-z="out" title="縮小">－</button>'+
        // 2026-11-05 使用者：用一用會停在某一區 → 「全部顯示」一直放著（沒放大時淡一點）
        '<button type="button" data-z="reset" class="zall'+(zoomed?'':' off')+'" title="回到全景，四個區域都看得到">全部顯示</button>'+
      '</div>'+
      '<div class="zhint">滾輪或右上按鈕縮放　拖曳平移　連點兩下重設</div>'+
      '<div class="tip" id="bubtip"></div></div>';

    if (quick) return;                          // 動畫影格：不綁事件，最後一格（quick=false）才綁
    if (opts.keep) SAVED[opts.keep] = {V: {x0: V.x0, x1: V.x1, y0: V.y0, y1: V.y1}, q: zoomed ? curQ : null};
    // hover tooltip
    var tip = host.querySelector('#bubtip');
    var wrap = host.querySelector('.chartwrap');
    Array.prototype.forEach.call(host.querySelectorAll('.bub'), function(g){
      var d = items[+g.getAttribute('data-i')];
      if (d.click){
        g.style.cursor = 'pointer';
        g.addEventListener('click', function(ev){ if (host._moved) return; d.click(ev); });
      }
      g.addEventListener('mouseenter', function(){ tip.innerHTML = d.tip; tip.style.display='block'; });
      g.addEventListener('mouseleave', function(){ tip.style.display='none'; });
      g.addEventListener('mousemove', function(ev){
        var b = wrap.getBoundingClientRect();
        var x = ev.clientX - b.left, y = ev.clientY - b.top;
        tip.style.left = Math.min(x + 14, b.width - tip.offsetWidth - 8) + 'px';
        tip.style.top  = Math.max(y - tip.offsetHeight - 12, 4) + 'px';
      });
    });
    [].forEach.call(host.querySelectorAll('.zctl button'), function(b){
      b.addEventListener('mousedown', function(ev){ ev.stopPropagation(); });
      b.addEventListener('dblclick', function(ev){ ev.stopPropagation(); });
      b.addEventListener('click', function(ev){
        ev.stopPropagation();
        var k = b.getAttribute('data-z');
        if (k === 'reset') resetView(); else zoomBy(k === 'in' ? 1.5 : 1/1.5, 0.5, 0.5);
      });
    });
    }   // render

    // ── 縮放／平移 ─────────────────────────────────────────
    function zoomAxis(lo, hi, bLo, bHi, f, frac){
      var span = hi - lo, ns = span / f, full = bHi - bLo;
      ns = Math.max(full * MIN_FRAC, Math.min(full, ns));
      var c = lo + frac * span;
      var nlo = c - frac * ns, nhi = nlo + ns;
      if (nlo < bLo){ nhi += bLo - nlo; nlo = bLo; }
      if (nhi > bHi){ nlo -= nhi - bHi; nhi = bHi; }
      return [Math.max(bLo, nlo), Math.min(bHi, nhi)];
    }
    // fx / fy：游標在繪圖區裡的相對位置（0~1，fy 由下往上）
    // ── 平滑過渡（2026-10-24 使用者：縮放和拖曳不要一格一格跳）──
    // 縮放：不直接跳到新範圍，而是設定「目標範圍 G」，每一影格把 V 往 G 靠一段（約 0.2 秒到位）。
    // 連續滾動時目標會一直往前推，畫面跟著滑過去，不會一格一格頓。
    // 中間影格用 render(true)：只畫泡泡和格線，名字等停下來再一次排好（不然名字會一路亂跳）。
    var G = null, raf = 0, settleT = 0;
    var DUR = 200;
    // 排下一個影格：requestAnimationFrame 為主；分頁在背景、視窗被遮住時瀏覽器會暫停它，
    // 所以另外排一個 20ms 的 setTimeout 當備援，哪個先到用哪個（不會因此卡住不動）。
    function tick(){
      if (raf) return;
      var fired = false;
      var go = function(){ if (fired) return; fired = true; frame(); };
      raf = requestAnimationFrame(go);
      setTimeout(go, 20);
    }
    function frame(){
      raf = 0;
      if (G){
        var k = Math.min(1, (performance.now() - G.t0) / DUR);
        var e = 1 - Math.pow(1 - k, 3);                     // easeOutCubic
        V.x0 = G.s.x0 + (G.x0 - G.s.x0) * e; V.x1 = G.s.x1 + (G.x1 - G.s.x1) * e;
        V.y0 = G.s.y0 + (G.y0 - G.s.y0) * e; V.y1 = G.s.y1 + (G.y1 - G.s.y1) * e;
        if (k < 1){ render(true); tick(); return; }
        G = null;
      }
      render(true);
      settle();
    }
    // 停下來 120ms 後才完整重畫（排名字、綁 hover／點擊）
    function settle(){
      clearTimeout(settleT);
      settleT = setTimeout(function(){ if (!G && !drag) render(false); }, 120);
    }
    function animateTo(t){
      var from = G ? {x0: G.x0, x1: G.x1, y0: G.y0, y1: G.y1} : null;   // 連續滾動：以目前目標為基準往前推
      G = {s: {x0: V.x0, x1: V.x1, y0: V.y0, y1: V.y1}, x0: t.x0, x1: t.x1, y0: t.y0, y1: t.y1,
           t0: performance.now()};
      tick();
      return from;
    }
    function zoomBy(f, fx, fy){
      var base = G ? {x0: G.x0, x1: G.x1, y0: G.y0, y1: G.y1} : V;
      var a = zoomAxis(base.x0, base.x1, B.x0, B.x1, f, fx);
      var b = zoomAxis(base.y0, base.y1, B.y0, B.y1, f, fy);
      animateTo({x0: a[0], x1: a[1], y0: b[0], y1: b[1]});
    }
    function resetView(){ curQ = null; markQ(); animateTo({x0: B.x0, x1: B.x1, y0: B.y0, y1: B.y1}); }
    // 點上方四張象限卡片（2026-11-04 使用者）：放大到那個象限——從零軸到那一區最遠的泡泡，四周留一點邊（含泡泡半徑）；
    // 那一區沒有泡泡就放大成整個象限。再點同一張回到全景
    function quadTo(k){
      if (!k || k === curQ){ resetView(); return; }
      curQ = k;
      var right = k === 'green' || k === 'yellow', top = k === 'green' || k === 'gray';
      var pts = items.filter(function(d){ return !d.bg && d.cat === k; });
      var xs = pts.map(function(d){ return symlog(d.x); }), ys = pts.map(function(d){ return symlog(d.y); });
      var xa = right ? 0 : (xs.length ? Math.min.apply(null, xs) : B.x0), xb = right ? (xs.length ? Math.max.apply(null, xs) : B.x1) : 0;
      var ya = top ? 0 : (ys.length ? Math.min.apply(null, ys) : B.y0), yb = top ? (ys.length ? Math.max.apply(null, ys) : B.y1) : 0;
      var minX = (B.x1 - B.x0) * MIN_FRAC * 2, minY = (B.y1 - B.y0) * MIN_FRAC * 2;
      if (xb - xa < minX){ if (right) xb = xa + minX; else xa = xb - minX; }
      if (yb - ya < minY){ if (top) yb = ya + minY; else ya = yb - minY; }
      var fx = 0.05 + (rMax * RK + 12) / PW, fy = 0.07 + (rMax * RK + 12) / PH;
      var dx = (xb - xa) * fx, dy = (yb - ya) * fy;
      animateTo({x0: Math.max(B.x0, xa - dx), x1: Math.min(B.x1, xb + dx), y0: Math.max(B.y0, ya - dy), y1: Math.min(B.y1, yb + dy)});
      markQ();
    }
    function cards(){ return host.parentNode ? host.parentNode.querySelectorAll('.qcard[data-q]') : []; }
    function markQ(){ [].forEach.call(cards(), function(c){ c.classList.toggle('on', c.getAttribute('data-q') === curQ); }); }
    [].forEach.call(cards(), function(c){
      c.onclick = function(){
        // 先把四張卡片拉到視窗上方（2026-11-05 使用者：原本對齊圖的上緣，卡片被推出視窗外），圖的高度已限制成卡片＋圖一個畫面放得下
        var tb = document.getElementById('topbar'), hb = tb ? tb.getBoundingClientRect().bottom : 60;
        var row = c.parentNode, r = (row || host).getBoundingClientRect(), y = r.top + window.pageYOffset - hb - 8;
        window.scrollTo(0, y < 0 ? 0 : y);
        quadTo(c.getAttribute('data-q'));
      };
    });
    markQ();
    // 拖曳：滑鼠移動只改範圍，一個影格最多畫一次（requestAnimationFrame 合併），放開才完整重畫
    function panBy(dxFrac, dyFrac){
      G = null;
      var sx = V.x1 - V.x0, sy = V.y1 - V.y0;
      var nx0 = Math.max(B.x0, Math.min(B.x1 - sx, V.x0 - dxFrac * sx));
      var ny0 = Math.max(B.y0, Math.min(B.y1 - sy, V.y0 + dyFrac * sy));
      V.x0 = nx0; V.x1 = nx0 + sx; V.y0 = ny0; V.y1 = ny0 + sy;
      tick();
    }
    function relPos(ev){
      var svg = host.querySelector('svg'); if (!svg) return null;
      var r = svg.getBoundingClientRect();
      if (!r.width || !r.height) return null;          // 還沒排版好（寬高 0）就不處理，不然會算出 NaN 讓整張圖壞掉
      var fx = (ev.clientX - r.left) * W / r.width, fy = (ev.clientY - r.top) * H / r.height;
      return {fx: Math.max(0, Math.min(1, (fx - PAD.l) / PW)),
              fy: Math.max(0, Math.min(1, 1 - (fy - PAD.t) / PH)),
              kx: W / r.width, ky: H / r.height};
    }
    // **滾輪直接縮放（使用者 2026-10-13 指定，不用再按 Ctrl）。**
    // 代價：游標停在圖上時滾輪不會捲動整頁，要把游標移到圖外才能捲頁。
    host.onwheel = function(ev){
      ev.preventDefault();
      var p = relPos(ev); if (!p) return;
      zoomBy(ev.deltaY < 0 ? 1.25 : 1/1.25, p.fx, p.fy);
    };
    var drag = null, moved = false;
    host.onmousedown = function(ev){
      if (ev.button !== 0) return;
      if (!relPos(ev)) return;
      drag = {x: ev.clientX, y: ev.clientY};
      moved = false;
      host._moved = false;
    };
    host.onmousemove = function(ev){
      if (!drag) return;
      var p = relPos(ev); if (!p) return;
      var dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
      if (!moved && Math.abs(dx) + Math.abs(dy) < 4) return;
      moved = true; host._moved = true;
      // 沒放大時整張圖都在畫面內，拖曳沒有地方可去，也就不重畫。
      if (V.x1 - V.x0 >= B.x1 - B.x0 - 1e-9 && V.y1 - V.y0 >= B.y1 - B.y0 - 1e-9) return;
      panBy(dx * p.kx / PW, dy * p.ky / PH);
      drag = {x: ev.clientX, y: ev.clientY};
    };
    host.onmouseup = host.onmouseleave = function(){
      var was = !!drag && moved;
      drag = null;
      if (was) settle();                        // 拖曳結束：補上名字與 hover
      // click 在 mouseup 之後才觸發；下一輪事件再清掉，這樣拖曳結束不會誤開面板。
      setTimeout(function(){ host._moved = false; }, 0);
    };
    host.ondblclick = function(){ resetView(); };

    // ── 手指操作（2026-11-21 使用者：手機放大後手指拖不動）──
    // 只在「已放大」時接手：.chartwrap.zoomed 在 CSS 設 touch-action:none，瀏覽器不捲頁，這裡做單指平移、雙指縮放；
    // 沒放大時 touch-action 照預設，單指照常捲整頁（這裡不 preventDefault），要放大用右上 ＋ 或上方四張象限卡片。
    // 拖曳中每一格都會重畫 host.innerHTML，手指底下的元素會被換掉 → 移動超過 8px（算拖曳、不是點）才 setPointerCapture 到 host（host 本身不會被換掉）；
    // 只是點一下不抓，點泡泡照常展開；拖過的那一下用 host._moved 擋掉誤展開
    var PT = {};
    function ptN(){ return Object.keys(PT).length; }
    function isZoomed(){ return (V.x1 - V.x0) < (B.x1 - B.x0) - 1e-9 || (V.y1 - V.y0) < (B.y1 - B.y0) - 1e-9; }
    function ptPair(){ var k = Object.keys(PT); return [PT[k[0]], PT[k[1]]]; }
    host.onpointerdown = function(ev){
      if (ev.pointerType !== 'touch' || !isZoomed()) return;
      PT[ev.pointerId] = {x: ev.clientX, y: ev.clientY, sx: ev.clientX, sy: ev.clientY};
      if (ptN() === 2){
        var pr = ptPair();
        host._pinch = Math.hypot(pr[0].x - pr[1].x, pr[0].y - pr[1].y) || 1;
        Object.keys(PT).forEach(function(id){ try { host.setPointerCapture(+id); } catch (e) {} });
        host._moved = true;
      }
    };
    host.onpointermove = function(ev){
      var p0 = PT[ev.pointerId]; if (!p0) return;
      var n = ptN();
      if (n === 1){
        if (!host._tdrag && Math.abs(ev.clientX - p0.sx) + Math.abs(ev.clientY - p0.sy) < 8) return;
        if (!host._tdrag){ host._tdrag = true; host._moved = true; try { host.setPointerCapture(ev.pointerId); } catch (e) {} }
        var rp = relPos(ev); if (!rp) return;
        panBy((ev.clientX - p0.x) * rp.kx / PW, (ev.clientY - p0.y) * rp.ky / PH);
        p0.x = ev.clientX; p0.y = ev.clientY;
      } else if (n === 2){
        p0.x = ev.clientX; p0.y = ev.clientY;
        var pr = ptPair(), d = Math.hypot(pr[0].x - pr[1].x, pr[0].y - pr[1].y) || 1;
        var c = relPos({clientX: (pr[0].x + pr[1].x) / 2, clientY: (pr[0].y + pr[1].y) / 2});
        if (c && Math.abs(d / host._pinch - 1) > 0.02){ zoomBy(d / host._pinch, c.fx, c.fy); host._pinch = d; }
      }
    };
    host.onpointerup = host.onpointercancel = function(ev){
      if (!PT[ev.pointerId]) return;
      delete PT[ev.pointerId];
      if (ptN() === 2) return;
      if (ptN() === 1){ var r1 = ptPair()[0]; r1.sx = r1.x; r1.sy = r1.y; return; }
      var was = host._tdrag || host._moved;
      host._tdrag = false;
      if (was){ settle(); setTimeout(function(){ host._moved = false; }, 350); }
    };
    // 容器寬度跨過 NARROW_W（手機轉向、視窗縮放、分頁從隱藏變顯示）就換座標重畫
    if (host._bubRO) host._bubRO.disconnect();
    if (window.ResizeObserver){
      host._bubRO = new ResizeObserver(function(){
        var w0 = W; setDims();
        if (W !== w0) render(false);
      });
      host._bubRO.observe(host);
    }

    render(false);
  }

  function legend(counts, unit){
    return '<div class="qcards">' + CAT_ORDER.map(function(k){
      return '<div class="qcard" data-q="'+k+'" style="--qc:'+CAT[k].color+'">'+
             '<div class="qn">'+CAT[k].label+'</div>'+
             '<div class="qv">'+(counts[k]||0)+'<span>'+unit+'</span></div>'+
             '<div class="qs">'+CAT[k].sub+'</div></div>';
    }).join('') + '</div>';
  }

  return {
    accelOf: accelOf, catOf: catOf, flowTip: flowTip, flowWord: flowWord, flowAvg: flowAvg, CAT: CAT, CAT_ORDER: CAT_ORDER,
    draw: draw, legend: legend, n1: n1, n2: n2, esc: esc
  };
})();
