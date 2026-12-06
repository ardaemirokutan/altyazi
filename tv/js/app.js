(function () {
  var $ = function (id) { return document.getElementById(id); };
  var KEY = 'altyazi.server', FS = 'altyazi.fsdelta';
  var addr = localStorage.getItem(KEY) || '192.168.1.56:8090'; // sabit varsayilan
  var delta = parseInt(localStorage.getItem(FS) || '0', 10);
  var style = { font_size: 44, bottom_percent: 8, bg_opacity: 0.55, bg_color: '#000000', text_color: '#ffffff', name_colors: {} };
  var phoneBg = 'rgba(0,0,0,.55)', connected = false, ws, retry = 0, hdmi = 1, hdmiSet = false, curTimer, lastSub = null, hdmiErr = '';
  // hizalama (overscan/kayma): kutu = (kare - merkez) * s + merkez + (dx, dy); kumandada Yesil tusla ayarlanir
  var CAL = 'altyazi.hizalama', cal = { dx: 0, dy: 0, s: 1 }, calOn = false;
  try { cal = Object.assign(cal, JSON.parse(localStorage.getItem(CAL) || '{}')); } catch (e) {}
  var KARE = /[?&]kare=1/.test(location.search); // TV'siz on deneme: arka plana sunucunun son karesi

  // HDMI arka plan (Tizen disinda siyah/ornek arka plan)
  // hdmiSet: giris kullanicidan (ayar/?hdmi); degilse bagli ilk HDMI
  function showTv() {
    if (!(window.tizen && tizen.tvwindow)) return;
    document.body.classList.add('tv');
    var rect = ['0px', '0px', '1920px', '1080px'], gen = showTv.gen = (showTv.gen || 0) + 1;
    clearTimeout(showTv.t);
    function live() { return gen === showTv.gen; } // eski denemenin gec gelen geri cagrisi
    function ok() { if (!live()) return; clearTimeout(showTv.t); if (hdmiErr) { hdmiErr = ''; flashStatus(); } }
    function fail(e) {
      if (!live()) return;
      showTv.gen++; clearTimeout(showTv.t);
      hdmiErr = 'HDMI açılamadı: giriş ' + hdmi + (e && e.name ? ' (' + e.name + ')' : ''); document.body.classList.remove('tv'); flashStatus();
      showTv.t = setTimeout(showTv, 5000);
    }
    showTv.t = setTimeout(function () { fail({ name: 'zaman aşımı' }); }, 8000);
    // imza: show(ok, hata, rect, type 'MAIN', zPosition 'BEHIND') -> HTML videonun ustunde kalir
    function go(src) {
      if (!live()) return;
      try {
        tizen.tvwindow.setSource(src, function () {
          try { tizen.tvwindow.show(ok, fail, rect, 'MAIN', 'BEHIND'); } catch (e) { fail(e); }
        }, fail);
      } catch (e) { fail(e); }
    }
    var plain = { type: 'HDMI', number: hdmi };
    // Samsung belgesi: setSource'a VIDEOSOURCE'tan gelen yerel nesne verilir; okunamazsa duz nesne
    try {
      tizen.systeminfo.getPropertyValue('VIDEOSOURCE', function (vs) {
        var c = vs.connected || [], s = (hdmiSet ? c.concat(vs.disconnected || []) : c).filter(function (x) {
          return x.type === 'HDMI' && (!hdmiSet || x.number === hdmi);
        })[0];
        if (s) hdmi = s.number;
        go(s || plain);
      }, function () { go(plain); });
    } catch (e) { go(plain); }
  }
  // oyuncu kumandaya degil DualSense'e basar: ekran koruyucu oyunun ortasinda acilmasin (Samsung belgesi)
  function screenSaverOff() {
    if (!window.tizen) return;
    if (!window.webapis) { // yalniz TV'de: tarayicida 404 olmasin diye index.html yerine burada
      if (screenSaverOff.y) return; screenSaverOff.y = 1;
      var sc = document.createElement('script'); sc.src = '$WEBAPIS/webapis/webapis.js';
      sc.onload = function () { if (window.webapis) screenSaverOff(); }; document.head.appendChild(sc); return;
    }
    try { webapis.appcommon.setScreenSaver(webapis.appcommon.AppCommonScreenSaverState.SCREEN_SAVER_OFF); } catch (e) {}
  }

  var THEMES = ['kontur', 'serit', 'sinema'], theme = 'mevcut';
  function applyStyle() {
    theme = THEMES.indexOf(style.theme) < 0 ? 'mevcut' : style.theme;
    THEMES.forEach(function (t) { document.body.classList.toggle('th-' + t, t === theme); });
    document.body.classList.toggle('kutu', kutu());
    var s = $('subs'), size = Math.max(24, style.font_size + delta);
    s.style.bottom = style.bottom_percent + '%';
    s.style.fontSize = size + 'px';
    var bg = hexA(style.bg_color, style.bg_opacity);
    $('phone').style.fontSize = Math.max(28, Math.round(size * .7)) + 'px';
    [$('cur'), $('prev'), $('phone')].forEach(function (e) { e.style.color = style.text_color; if (e.id !== 'phone') e.style.background = bg; });
    phoneBg = bg;
  }
  function hexA(h, a) {
    h = /^#[0-9a-f]{6}$/i.test(h) ? h : '#000000';
    return 'rgba(' + parseInt(h.slice(1, 3), 16) + ',' + parseInt(h.slice(3, 5), 16) + ',' + parseInt(h.slice(5, 7), 16) + ',' + a + ')';
  }

  function nameColor(sp) {
    var nc = style.name_colors || {}, k = String(sp).toLowerCase();
    return nc[sp] || nc[k] || Object.keys(nc).reduce(function (f, x) { return f || (x.toLowerCase() === k ? nc[x] : null); }, null) || '#F5B83D';
  }
  function fill(el, m, sep, cover, txt) {
    el.textContent = '';
    if (m.speaker) {
      var n = document.createElement('span'); n.className = 'name'; n.textContent = m.speaker + (sep === undefined ? ':' : sep);
      // cover: name_color null = oyunda ad metinle ayni renk, profil paletine dusme
      n.style.color = m.name_color || (cover ? '' : nameColor(m.speaker));
      el.appendChild(n);
    }
    el.appendChild(document.createTextNode(txt === undefined ? m.tr : txt));
  }
  // ana alan Turkce: satir basina <=42 karakter, dengeli; 'Ad:' ilk satirin parcasi. Yazi boyutu kuculmez, 3+ satir sayilir
  var uzun = 0;
  function mainLines(m) {
    var pre = m.speaker ? m.speaker + ':' : '', l = Satir.kir((pre ? pre + '\u00a0' : '') + (m.tr || ''), 42);
    if (pre && l.length) l[0] = l[0].slice(pre.length + 1);
    return l;
  }
  // --- Surum 3 "cover": kutunun ustune yama + Turkce (box yoksa ya da placement fixed ise eski alt sabit) ---
  var W = 1920, H = 1080, covers = { phone: [] }, lastMain = null;
  function kutu() { return style.patch !== 'oyun'; } // v9: Kapat yamasi sabit koyu kutu (varsayilan) | oyun rengi (eski)
  function useCover(m) { return style.placement !== 'fixed' && m.box && m.line_h > 0; }
  function scale() { return Math.max(.5, (style.font_size + delta) / style.font_size); }
  function dropCover(list, keep) {
    while (list.length > keep) {
      var c = list.shift();
      c.forEach(function (e) { e.classList.remove('on'); setTimeout(function () { if (e.parentNode) e.parentNode.removeChild(e); }, 600); });
    }
  }
  function place(b) {
    return { x: (b.left * W - W / 2) * cal.s + W / 2 + cal.dx, y: (b.top * H - H / 2) * cal.s + H / 2 + cal.dy,
      w: (b.right - b.left) * W * cal.s, h: (b.bottom - b.top) * H * cal.s };
  }
  // Turkce metin (ana alan ortali, telefon sol hizali); eklenir ama 'on' verilmez
  function drawText(m, phone) {
    var r = place(m.box), x = r.x, y = r.y, w = r.w, h = r.h, lh = m.line_h * H * cal.s;
    var ex = Math.max(w * .02, lh * .5);
    var t = document.createElement('div'), pt;
    t.className = 'ctr' + (phone ? ' tel' : '');
    // kutu: koyu kutuda olculen oyun rengi (HDR/SDR farki, kahverengi okuma) degil hep beyaz
    t.style.color = /^#[0-9a-f]{6}$/i.test(m.text_color || '') && (phone || !kutu()) ? m.text_color : (phone ? '#F1F4F8' : '#FFFFFF');
    fill(t, m, phone || theme === 'serit' || theme === 'sinema' ? '' : ':', !phone, phone ? undefined : mainLines(m).join('\n'));
    $('cover').appendChild(t);
    if (phone) {
      pt = Math.max(24, lh * .8) * scale();
      t.style.cssText += ';left:' + x + 'px;top:' + y + 'px;width:' + (w + ex) + 'px;font-size:' + pt + 'px';
      // v5: Turkce (genelde uzun) balonun icine sigsin: yama balondan tasip yandaki balonu ortmesin
      var fitH = h + Math.max(h * .02, lh * .3);
      while (t.offsetHeight > fitH && pt > 16) { pt *= .92; t.style.fontSize = pt + 'px'; }
    } else {
      // yazi boyutu: max(kaydirici = en kucuk boyut, line_h x .78) + kumanda adimi (uzun metinde kuculmez)
      pt = Math.max(24, Math.max(style.font_size || 46, lh * .78) + delta);
      // width max-content: left merkezdeyken shrink-to-fit genisligi (1920-left) ile sinirlanmasin
      t.style.cssText += ';left:' + (x + w / 2) + 'px;top:' + (y + h / 2) + 'px;width:-webkit-max-content;width:max-content;max-width:' + (W - 48) + 'px;white-space:pre-wrap;font-size:' + pt + 'px';
      var hw = t.offsetWidth / 2; // kenara yakin kutuda metin ekrandan tasmasin
      t.style.left = Math.min(W - 24 - hw, Math.max(24 + hw, x + w / 2)) + 'px';
    }
    return t;
  }
  // yama rengi SDR akistan olculur; HDR'de TV HDMI'yi farkli parlaklikta gosterir: panelden cover_gain ile carpilir
  function coverColor(m) {
    var c = /^#[0-9a-f]{6}$/i.test(m.cover || '') ? m.cover : '#000000', g = +style.cover_gain;
    if (!(g >= .5 && g <= 1.5) || g === 1) return c;
    return 'rgb(' + [1, 3, 5].map(function (i) { return Math.min(255, Math.round(parseInt(c.substr(i, 2), 16) * g)); }).join(',') + ')';
  }
  // yama 'on' ile eklenir: gecis olmadan hemen gorunur (v4: cover gelince bekleme yok)
  function patchEl(L, T, R, B, f, c, extra, p) {
    if (!p) { p = document.createElement('div'); p.className = 'yama on'; $('cover').appendChild(p); }
    p.style.cssText = 'left:' + L + 'px;top:' + T + 'px;width:' + (R - L) + 'px;height:' + (B - T) + 'px;background:' + c +
      ';box-shadow:0 0 ' + f + 'px ' + (f / 2) + 'px ' + c + (extra || '');
    return p;
  }
  // telefon balonu yamasi: kutu (+ varsa Turkce metin kutusu tr); kenar yumusatma en fazla .35 line_h (v5), renk cover'dan
  function telPatch(m, tr) {
    var r = place(m.box), lh = m.line_h * H * cal.s, pad = lh * .12;
    var ex = Math.max(r.w * .02, lh * .5), ey = Math.max(r.h * .02, lh * .3);
    var L = r.x - ex, T = r.y - ey, R = r.x + r.w + ex, B = r.y + r.h + ey;
    if (tr) { L = Math.min(L, tr.left - pad); T = Math.min(T, tr.top - pad); R = Math.max(R, tr.right + pad); B = Math.max(B, tr.bottom + pad); }
    return patchEl(L, T, R, B, lh * .35, coverColor(m), ';border-radius:2px');
  }
  // telefon balonu: yama + metin birlikte (Surum 3)
  function drawCover(m, phone) {
    var t = drawText(m, phone), p = telPatch(m, t.getBoundingClientRect());
    setTimeout(function () { t.classList.add('on'); }, 30);
    return [p, t];
  }
  // --- Surum 5 telefon: key basina yama+metin (en cok 10, v6: ek bolgeler de burada; m.zone = bolge adi). Ayni key'li cover yeniden konumlar (metin kalir),
  // key'li sub Turkceyi yazar, key'li clear o balonu siler. Kayan sohbette eski yeri sunucu clear'la bosaltir. ---
  var phones = {}, phoneKeys = [], notes = []; // notes: okuma suresi bekleyen bildirim metinleri (tam sifirlamada silinir)
  function keepNote(t, ms) {
    notes.push(t);
    setTimeout(function () { dropEls([t]); var i = notes.indexOf(t); if (i >= 0) notes.splice(i, 1); }, ms);
  }
  function phoneDrop(k) { var s = phones[k]; if (!s) return; dropEls(s.els); delete phones[k]; phoneKeys.splice(phoneKeys.indexOf(k), 1); }
  function phoneShow(m) {
    var s = phones[m.key];
    if (!s) { s = phones[m.key] = { m: {}, els: [] }; phoneKeys.push(m.key); }
    var moved = !!(s.m.tr && s.els.length); // metin zaten gorunuyordu: yeni yerde hemen
    Object.keys(m).forEach(function (k) { s.m[k] = m[k]; }); // cover yalniz geometri getirir; metin/renkler kalir
    if (m.tr) s.t0 = Date.now();
    var t = s.m.tr ? drawText(s.m, true) : null, p = telPatch(s.m, t && t.getBoundingClientRect());
    removeNow(s.els); s.els = t ? [p, t] : [p];
    if (t) { if (moved) t.classList.add('on'); else setTimeout(function () { t.classList.add('on'); }, 30); }
    while (phoneKeys.length > 10) phoneDrop(phoneKeys[0]);
  }
  // v6: kisa bildirimin Turkcesi Ingilizce gidince de okuma suresi (readMs) dolana kadar kalir, yamasiz
  function phoneGone(k) {
    var s = phones[k], left = s && s.m.kind === 'bildirim' && s.els[1] ? s.t0 + readMs(s.m) - Date.now() : 0;
    if (left <= 0) return phoneDrop(k);
    var t = s.els[1]; removeNow([s.els[0]]);
    delete phones[k]; phoneKeys.splice(phoneKeys.indexOf(k), 1);
    keepNote(t, left);
  }
  // kutusu cevirisi gelmeden kaybolan bildirim (sunucu son yeriyle yollar): yalniz metin, okuma suresi kadar
  function lateNote(m) {
    var t = drawText(m, true);
    setTimeout(function () { t.classList.add('on'); }, 30);
    keepNote(t, readMs(m));
  }
  function showCover(m) { // yalniz telefon; ust uste binen eski balon yamasini kaldir
    var list = covers.phone, b = m.box;
    for (var i = list.length - 1; i >= 0; i--) {
      var r = list[i][0].getBoundingClientRect();
      if (r.left < b.right * W && r.right > b.left * W && r.top < b.bottom * H && r.bottom > b.top * H) dropCover(list.splice(i, 1), 0);
    }
    var pair = drawCover(m, true);
    list.push(pair);
    dropCover(list, 4);
    setTimeout(function () { var i = list.indexOf(pair); if (i >= 0) dropCover(list.splice(i, 1), 0); }, 15000);
  }

  // --- Surum 4 ana alan: cover -> yama hemen; ayni key'li sub -> yama kalir + Turkce; clear -> yama 150 ms, metin asgari sure ---
  var cur = null, texts = []; // cur: {key, m, p:[yamalar], t:metin, t0, done}
  function dropEls(a) { a.forEach(function (e) { e.classList.remove('on'); setTimeout(function () { if (e.parentNode) e.parentNode.removeChild(e); }, 200); }); }
  function removeNow(a) { a.forEach(function (e) { if (e.parentNode) e.parentNode.removeChild(e); }); }
  // rows varsa satir basina, yoksa box; tek kutuda Turkce metin kutusu (tr) birlesime girer
  function drawPatches(m, tr) {
    var lh = m.line_h * H * cal.s, c = coverColor(m), pad = lh * .12, bs = m.rows && m.rows.length ? m.rows : [m.box];
    return bs.map(function (b) {
      var r = place(b), ex = Math.max(r.w * .02, lh * .5), ey = Math.max(r.h * .02, lh * .3);
      var L = r.x - ex, T = r.y - ey, R = r.x + r.w + ex, B = r.y + r.h + ey;
      if (tr && bs.length === 1) { L = Math.min(L, tr.left - pad); T = Math.min(T, tr.top - pad); R = Math.max(R, tr.right + pad); B = Math.max(B, tr.bottom + pad); }
      // solma: en fazla 1 line_h (hareketli sahnede leke olmasin)
      return patchEl(L, T, R, B, Math.max(lh * .5, Math.min(lh, (1240 - (R - L)) / 2)), c);
    });
  }
  // v9 kutu: tek koyu kutu (renk temadan, CSS --kutu). Satir boyunca ayni oge yerinde kalir: kutu yalniz buyur
  // (daktilo, Turkce daha genis), dikeyde eskisiyle ortusmeyecek kadar kayarsa yeni yere tasinir; renk hic degismez
  function drawKutu(s, tr) {
    var b = s.m.box, a = s.bb, keep = a && b.top < a.bottom && b.bottom > a.top;
    s.bb = keep ? { left: Math.min(a.left, b.left), top: Math.min(a.top, b.top),
      right: Math.max(a.right, b.right), bottom: Math.max(a.bottom, b.bottom) } : b;
    if (!keep) s.box = null;
    var r = place(s.bb), lh = s.m.line_h * H * cal.s, pad = lh * .3;
    var L = r.x - lh * .6, T = r.y - lh * .4, R = r.x + r.w + lh * .6, B = r.y + r.h + lh * .4;
    if (tr) { L = Math.min(L, tr.left - pad); T = Math.min(T, tr.top - pad); R = Math.max(R, tr.right + pad); B = Math.max(B, tr.bottom + pad); }
    // kutu yalniz buyur: Turkce gelince ya da kalibrasyon disinda kuculup Ingilizceyi acmasin
    var o = s.box;
    if (o && s.p.length) { L = Math.min(L, o[0]); T = Math.min(T, o[1]); R = Math.max(R, o[2]); B = Math.max(B, o[3]); }
    s.box = [L, T, R, B];
    var p = patchEl(L, T, R, B, lh * .4, 'var(--kutu)', ';border-radius:var(--kutu-r)', s.p.length === 1 ? s.p[0] : null);
    if (s.p[0] !== p) { removeNow(s.p); s.p = [p]; }
  }
  function patches(s, tr) {
    if (kutu()) return drawKutu(s, tr);
    var np = drawPatches(s.m, tr); removeNow(s.p); s.p = np;
  }
  function readMs(m) { return Math.min(7000, Math.max(800, (m.tr || '').length / 17 * 1000)); } // Netflix TR okuma hizi 17 kar/sn, 0.8-7 sn
  function showText(s) {
    var swap = !!(s.t && s.t.parentNode); // v11: ayni key'in ikinci sub'i (Claude, yerelin yerine): solmadan yerinde
    removeNow(texts); // yeni Turkce eskisinin yerini alir (eski asgari sure dolmamis olsa da)
    s.t = drawText(s.m, false); texts = [s.t];
    if (!s.done) patches(s, s.t.getBoundingClientRect());
    var t = s.t; if (swap) t.classList.add('on'); else setTimeout(function () { t.classList.add('on'); }, 30);
  }
  function textEnd(s) {
    var t = s.t;
    setTimeout(function () { dropEls([t]); var i = texts.indexOf(t); if (i >= 0) texts.splice(i, 1); }, Math.max(0, s.t0 + readMs(s.m) - Date.now()));
  }
  // ingilizce gitti: yama wait ms sonra soner, metin asgari sureyi doldurur
  function retire(s, wait) {
    if (s.done) return;
    s.done = true;
    var p = s.p; s.p = []; setTimeout(function () { dropEls(p); }, wait);
    if (s.t) textEnd(s);
  }
  function newMain(m) {
    // oyun rengi: eski yama 300 ms yenisiyle birlikte kalir (iki kutunun birlesimi, arada acik/tasma olmaz).
    // kutu: eski kutu+yazi tek seferde gider, yenisi ayni anda gelir (ust uste iki koyu kutu olmasin)
    if (cur) { if (kutu()) { removeNow(cur.p); cur.p = []; cur.done = true; } else retire(cur, 300); }
    (kutu() ? removeNow : dropEls)(texts); texts = []; // yeni Ingilizce satir basladi: eskinin Turkcesi onun ustunde kalmasin
    var s = cur = { key: m.key, m: m, p: [], t: null, t0: 0, done: false };
    patches(s);
    // guvenlik: clear kaybolursa yama oyunun ustunde takili kalmasin
    setTimeout(function () { retire(s, 0); }, 15000);
    lastMain = m; drawFrame();
    return s;
  }
  function sameKey(m) { return cur && m.key != null && cur.key === m.key; }
  function onCover(m) {
    if (m.area === 'phone') { if (useCover(m) && m.key != null) phoneShow(m); return; }
    if (!useCover(m)) return;
    if (sameKey(m) && !cur.done) { // ayni key: yama tazeleme (daktiloyla buyuyen kutu, degisen zemin rengi); metin yerinde kalir
      ['box', 'rows', 'line_h', 'lines', 'cover'].forEach(function (k) { if (k in m) cur.m[k] = m[k]; });
      patches(cur, cur.t && cur.t.getBoundingClientRect());
      lastMain = cur.m; return drawFrame();
    }
    clearFixed(); newMain(m);
  }
  function subCover(m) {
    var s = sameKey(m) ? cur : newMain(m);
    s.m = m; s.t0 = Date.now(); lastMain = m;
    if (mainLines(m).length > 2) console.log('altyazi: 3+ satir, sayac=' + (++uzun));
    showText(s);
    if (s.done) textEnd(s); // clear'dan sonra gelen ceviri: son kutuda, yamasiz, asgari sure
  }
  function redraw() { // hizalama / yazi boyutu degisince
    var s = cur;
    if (s && !s.done) { s.box = null; if (s.t) showText(s); else patches(s); }
    phoneKeys.forEach(function (k) { phoneShow({ key: k }); });
    drawFrame();
  }
  function killMain() { if (cur) removeNow(cur.p); removeNow(texts); texts = []; cur = null; }
  // hizalama modu: sunucunun gordugu ham kutuyu cerceveyle goster, ok tuslari kaydirir, Kirmizi/Mavi olcek
  function drawFrame() {
    var f = $('cerceve');
    f.hidden = !(calOn && lastMain && lastMain.box);
    if (f.hidden) return;
    var r = place(lastMain.box);
    f.style.cssText = 'left:' + r.x + 'px;top:' + r.y + 'px;width:' + r.w + 'px;height:' + r.h + 'px';
  }
  function calMsg() {
    var e = $('boyut'), sg = function (v) { return (v > 0 ? '+' : '') + v; };
    e.textContent = calOn ? 'Hizalama: x ' + sg(cal.dx) + ', y ' + sg(cal.dy) + ', ölçek %' + (cal.s * 100).toFixed(1).replace('.', ',') + ' (Yeşil: bitir)' : 'Hizalama kaydedildi';
    e.classList.add('on'); clearTimeout(showSize.t);
    if (!calOn) showSize.t = setTimeout(function () { e.classList.remove('on'); }, 1600);
  }
  function calKey(k) {
    if (k === 37) cal.dx -= 2; else if (k === 39) cal.dx += 2; else if (k === 38) cal.dy -= 2; else if (k === 40) cal.dy += 2;
    else if (k === 403 || k === 189) cal.s = Math.round((cal.s - .005) * 1000) / 1000;
    else if (k === 406 || k === 187) cal.s = Math.round((cal.s + .005) * 1000) / 1000;
    else return;
    localStorage.setItem(CAL, JSON.stringify(cal));
    redraw();
    calMsg();
  }
  function showSub(m) {
    if (useCover(m)) { clearFixed(); return subCover(m); }
    killMain();
    var cur = $('cur'), prev = $('prev');
    // v11: ayni id'li ikinci sub (Claude) yerelin yerine gecer, onceki satir kutusuna kaymaz
    if (lastSub && m.id != null && lastSub.id === m.id) { clearTimeout(curTimer); fill(cur, m); cur.classList.add('on'); lastSub = m; return; }
    if (lastSub) { fill(prev, lastSub); prev.classList.add('on'); }
    cur.classList.remove('on');
    clearTimeout(curTimer);
    curTimer = setTimeout(function () { fill(cur, m); cur.classList.add('on'); }, 60);
    lastSub = m;
  }
  // telefon karti: son 4 mesaj, 12 sn sonra solar
  function showPhone(m) {
    if (useCover(m) && m.kind === 'bildirim' && m.key != null && !phones[m.key]) return lateNote(m);
    if (useCover(m)) return m.key != null ? phoneShow(m) : showCover(m); // key'siz: eski (v3) istemci yolu
    var box = $('phone'), el = m.id != null && box.querySelector('[data-id="' + m.id + '"]');
    if (el) return fill(el, m); // v11: ayni id'li ikinci sub (Claude) kartin metnini degistirir
    el = document.createElement('div');
    el.className = 'pm'; if (m.id != null) el.setAttribute('data-id', m.id); el.style.background = phoneBg; fill(el, m); box.appendChild(el);
    setTimeout(function () { el.classList.add('on'); }, 30);
    while (box.children.length > 4) box.removeChild(box.firstChild);
    setTimeout(function () { el.classList.remove('on'); setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 450); }, 12000);
  }
  // onlyPhone: sunucunun key'siz telefon clear'i ek bolge (zone) yamalarini silmez (v6)
  function clearPhone(onlyPhone) {
    var b = $('phone'); while (b.firstChild) b.removeChild(b.firstChild); dropCover(covers.phone, 0);
    if (!onlyPhone) { dropEls(notes); notes = []; }
    phoneKeys.filter(function (k) { return !(onlyPhone && phones[k].m.zone); }).forEach(phoneDrop);
  }
  function clearFixed() { $('cur').classList.remove('on'); $('prev').classList.remove('on'); lastSub = null; }
  function clearSub() { clearFixed(); if (cur) retire(cur, 0); }
  function showSize() {
    var e = $('boyut'); e.textContent = 'Yazı boyutu: %' + Math.round(scale() * 100); e.classList.add('on');
    clearTimeout(showSize.t); showSize.t = setTimeout(function () { e.classList.remove('on'); }, 1600);
  }

  function status() { $('dot').textContent = hdmiErr || (connected ? 'Bağlı' : 'Bağlı değil'); $('dot').className = 'on' + (connected && !hdmiErr ? ' ok' : ''); }
  function flashStatus() { status(); clearTimeout(flashStatus.t); if (!hdmiErr) flashStatus.t = setTimeout(function () { $('dot').classList.remove('on'); }, 3000); }
  // durum paneli (Mavi) ve Baslat/Durdur (Kirmizi); veri /api/state
  var durumOn = false, durumT;
  var DURUM_TUS = 'Oynat/Duraklat: durdur/başlat · OK: durum · Yukarı/Aşağı: yazı boyu · 123 menüsü: Yeşil hizalama, Sarı adres';
  function kisalt(t, n) { t = String(t || ''); return t.length > n ? t.slice(0, n - 1) + '…' : t; }
  var lastPub = null; // son yayinlanan altyazi ve bolgesi birlikte (ana ya da telefon/ek bolge)
  function bolgeAd(m) { return m.zone || (m.area === 'phone' ? 'Telefon' : 'Altyazı'); }
  function calisiyor(s) { return s.running != null ? s.running : (s.state === 'streaming' || s.state === 'connecting'); }
  function durumSatirlari(s) {
    var ls = s.last_sub || {}, lat = s.lat || {}, run = calisiyor(s);
    var son = lastPub || (s.last_sub ? { alan: 'Altyazı', src: ls.src, tr: ls.tr } : { alan: '-', src: '', tr: '' });
    var ps5 = s.state === 'streaming' ? 'Bağlı' : s.state === 'connecting' ? 'Bağlanıyor' : run ? 'Bağlantı yok, deniyor' : s.ps5_ready ? 'Hazır' : 'Bağlı değil';
    return [
      ['Çeviri', run ? 'Açık' : 'Kapalı'],
      ['PS5', ps5],
      ['Oyun', kisalt(s.profile + (s.game ? ' / ' + s.game : ''), 34)],
      ['Bölge', son.alan],
      ['EN', kisalt(son.src, 40) || '-'],
      ['TR', kisalt(son.tr, 40) || '-'],
      ['Gecikme', s.lat_n && lat.pub != null ? (lat.pub / 1000).toFixed(1) + ' sn' : '-'],
      ['Motor', (s.engine === 'local' ? 'Yerel' : 'Claude') + (s.engine_ready ? '' : ' (hazır değil)')]
    ];
  }
  function durumCiz(rows) {
    var d = $('durum'); while (d.firstChild) d.removeChild(d.firstChild);
    rows.forEach(function (r) {
      var e = document.createElement('div'), b = document.createElement('b');
      b.textContent = r[0] + ':'; e.appendChild(b); e.appendChild(document.createTextNode(r[1])); d.appendChild(e);
    });
    var t = document.createElement('div'); t.className = 'tus'; t.textContent = DURUM_TUS; d.appendChild(t);
  }
  function getState() {
    return Promise.race([fetch('http://' + addr + '/api/state').then(function (r) { return r.json(); }),
      new Promise(function (_, no) { setTimeout(no, 3000); })]);
  }
  function durumTazele() {
    getState().then(function (s) { if (durumOn) durumCiz(durumSatirlari(s)); })
      .catch(function () { if (durumOn) durumCiz([['Sunucu', 'Ulaşılamıyor']]); });
  }
  function durumTus() {
    durumOn = !durumOn; clearInterval(durumT); $('durum').hidden = !durumOn;
    if (durumOn) { durumCiz([['Durum', 'Yükleniyor...']]); durumTazele(); durumT = setInterval(durumTazele, 1000); }
  }
  function bildir(t) {
    var e = $('bildirim'); e.textContent = t; e.classList.add('on');
    clearTimeout(bildir.t); bildir.t = setTimeout(function () { e.classList.remove('on'); }, 2000);
  }
  function baslatDurdur() {
    if (baslatDurdur.busy) return; baslatDurdur.busy = true;
    var sinir = function (p) { return Promise.race([p, new Promise(function (_, no) { setTimeout(function () { no(new Error('zaman')); }, 5000); })]); };
    sinir(getState().then(function (s) {
      var dur = calisiyor(s); // PS5 kopukken isci canli kalir ve yeniden dener: o an Baslat degil Durdur
      return fetch('http://' + addr + '/api/' + (dur ? 'stop' : 'start'), { method: 'POST' }).then(function (r) {
        bildir(r.status === 202 ? 'Çeviri duruyor, birkaç saniye bekle' : r.ok ? (dur ? 'Çeviri durduruldu' : 'Çeviri başladı') : 'İşlem başarısız (' + r.status + ')');
      });
    })).catch(function () { bildir('Sunucuya ulaşılamadı'); }).then(function () { baslatDurdur.busy = false; });
  }
  function kare() { if (KARE) $('fallback').style.background = 'center/cover no-repeat url(http://' + addr + '/api/frame.jpg?t=' + Date.now() + ')'; }

  function connect() {
    try { ws = new WebSocket('ws://' + addr + '/ws'); } catch (e) { return later(); }
    ws.onopen = function () { connected = true; retry = 0; ws.send(JSON.stringify({ type: 'hello', client: 'tv' })); };
    ws.onmessage = function (e) {
      var m; try { m = JSON.parse(e.data); } catch (x) { return; }
      if (m.type === 'cover') { kare(); onCover(m); }
      else if (m.type === 'sub') { lastPub = { alan: bolgeAd(m), src: m.src, tr: m.tr }; kare(); if (m.area === 'phone') showPhone(m); else showSub(m); }
      else if (m.type === 'clear') { if (m.area !== 'phone') clearSub(); else if (m.key != null) phoneGone(m.key); else clearPhone(true); }
      else if (m.type === 'status') { if (m.state !== 'streaming') { clearSub(); clearPhone(); } }
      else if (m.type === 'style') { Object.assign(style, m); delete style.type; applyStyle(); }
    };
    // baglanti koparsa clear gelmez: bayat yama oyunun ustunde kalmasin
    ws.onclose = function () { connected = false; clearSub(); clearPhone(); later(); };
    ws.onerror = function () { try { ws.close(); } catch (x) {} };
  }
  function later() { setTimeout(connect, Math.min(15000, 1000 * Math.pow(2, retry++))); }

  // ayar ekrani: adres 4 sekizli + port
  var fields = [], fi = 0, editing = false;
  function openInfo() {
    var p = addr.split(/[.:]/).map(Number);
    fields = p.length === 5 ? p : [192, 168, 68, 56, 8090]; fi = 0; editing = true; renderInfo(); $('info').hidden = false;
  }
  function renderInfo() {
    $('info-status').textContent = connected ? 'Sunucuya bağlı' : 'Sunucuya bağlı değil';
    $('info-addr').innerHTML = fields.map(function (v, i) {
      var t = (i === fi ? '<b>' + v + '</b>' : v);
      return t + (i < 3 ? '.' : i === 3 ? ':' : '');
    }).join('');
  }
  function closeInfo() { editing = false; $('info').hidden = true; }
  function saveInfo() {
    var a = fields.slice(0, 4).join('.') + ':' + fields[4];
    closeInfo();
    if (a !== addr) { addr = a; localStorage.setItem(KEY, a); try { ws.close(); } catch (x) {} }
  }

  function exitApp() { try { tizen.application.getCurrentApplication().exit(); } catch (e) { window.close(); } }

  document.addEventListener('keydown', function (e) {
    var k = e.keyCode;
    if (!editing && (k === 404 || k === 75) || (calOn && (k === 10009 || k === 27 || k === 13))) { calOn = !calOn; drawFrame(); return calMsg(); } // Yesil (K): hizalama
    if (calOn) return calKey(k);
    if (k === 10009 || k === 27) { return editing ? closeInfo() : exitApp(); }
    if (editing) {
      var max = fi === 4 ? 65535 : 255;
      if (k === 37) fi = Math.max(0, fi - 1);
      else if (k === 39) fi = Math.min(4, fi + 1);
      else if (k === 38) fields[fi] = Math.min(max, fields[fi] + 1);
      else if (k === 40) fields[fi] = Math.max(0, fields[fi] - 1);
      else if (k >= 48 && k <= 57) { var n = fields[fi] * 10 + (k - 48); fields[fi] = n > max ? k - 48 : n; }
      else if (k === 13) return saveInfo();
      return renderInfo();
    }
    if (k === 38 || k === 40) { delta += k === 38 ? 4 : -4; localStorage.setItem(FS, delta); applyStyle(); showSize(); redraw(); }
    else if (k === 13 || k === 406 || k === 66) durumTus(); // OK ya da Mavi (B): durum paneli
    else if (k === 10252 || k === 415 || k === 19 || k === 403 || k === 82 || k === 80) baslatDurdur(); // Oynat/Duraklat, Kirmizi (R/P): Samsung SolarCell kumandada renkli tus yok (123 menusunde)
    else if (k === 457 || k === 405) openInfo(); // Info / sari tus: adres ayari
  });

  // ayari ac: OK uzun basma yerine Info/sari; test icin ?hdmi=N
  try { var h0 = parseInt((location.search.match(/hdmi=(\d)/) || [])[1] || localStorage.getItem('altyazi.hdmi'), 10); if (h0) { hdmi = h0; hdmiSet = true; } } catch (e) {}
  var q = location.search.match(/srv=([^&]+)/); if (q) addr = decodeURIComponent(q[1]);
  try { if (window.tizen && tizen.tvinputdevice) { ['Info', 'MediaPlayPause', 'MediaPlay', 'MediaPause', 'ColorF2Yellow', 'ColorF1Green', 'ColorF0Red', 'ColorF3Blue', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9'].forEach(function (k) { try { tizen.tvinputdevice.registerKey(k); } catch (x) {} }); } } catch (e) {}
  // oyun goruntusu sunucuyu beklemez; ayardaki giris farkliysa yeniden acilir
  showTv(); screenSaverOff();
  Promise.race([fetch('http://' + addr + '/api/settings').then(function (r) { return r.json(); }),
    new Promise(function (_, no) { setTimeout(no, 3000); })])
    .then(function (c) { var h = parseInt((c.ps5 || {}).hdmi_input, 10); if (h) { var d = h !== hdmi; hdmi = h; hdmiSet = true; if (d) showTv(); } }).catch(function () {});
  document.addEventListener('visibilitychange', function () { if (!document.hidden) { showTv(); screenSaverOff(); } });
  applyStyle(); kare(); connect(); setTimeout(flashStatus, 800);
})();
