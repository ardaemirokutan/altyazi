(function () {
  var $ = function (id) { return document.getElementById(id); };
  var cfg = { style: {}, ps5: {} };
  var newKey = null, saveT, running = false;

  function api(path, opt) {
    opt = opt || {};
    if (opt.body && typeof opt.body !== 'string') { opt.body = JSON.stringify(opt.body); opt.headers = { 'Content-Type': 'application/json' }; }
    return fetch(path, opt).then(function (r) { if (r.status === 401) authCheck(); if (!r.ok) throw new Error(r.status); return r.json().catch(function () { return {}; }); });
  }
  // ev ağından yazma uçları şifre ister (127.0.0.1 / Cloudflare Access arkası istemez)
  function authCheck() {
    fetch('/api/auth').then(function (r) { return r.json(); }).then(function (a) {
      if (a.ok) return;
      $('gBaslik').textContent = a.set ? 'Panel şifresi' : 'Şifre belirle';
      $('gNot').textContent = a.set ? 'Ev ağından ayar değiştirmek için şifre gerekiyor.'
        : 'İlk açılış: ev ağındaki herkes ayar değiştiremesin diye panele bir şifre koy (en az 6 karakter).';
      $('gBtn').textContent = a.set ? 'Giriş' : 'Şifreyi kaydet';
      $('gSifre').autocomplete = a.set ? 'current-password' : 'new-password';
      $('gForm').dataset.set = a.set ? '1' : '';
      $('giris').hidden = false; $('gSifre').focus();
    }).catch(function () {});
  }
  $('gForm').onsubmit = function (e) {
    e.preventDefault(); $('gHata').textContent = ''; $('gBtn').disabled = true;
    fetch($('gForm').dataset.set ? '/api/auth/login' : '/api/auth/password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: $('gSifre').value }) })
      .then(function (r) {
        if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(j.detail || 'Hata ' + r.status); });
        $('giris').hidden = true; $('gSifre').value = ''; toast('Giriş yapıldı'); loadSettings(); // şifresiz görünümde bildirim/anahtar yoktu
      })
      .catch(function (er) { $('gHata').textContent = er instanceof TypeError ? 'Sunucuya ulaşılamıyor' : er.message; })
      .then(function () { $('gBtn').disabled = false; });
  };
  authCheck();
  function toast(t) { var e = $('toast'); e.textContent = t; e.className = 'on'; clearTimeout(toast.t); toast.t = setTimeout(function () { e.className = ''; }, 1800); }
  function mk(tag, cls, txt) { var e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; }

  // sekmeler
  document.body.dataset.tab = 'canli';
  $('pill').onclick = function () { $('nav').querySelector('[data-t=canli]').click(); };
  document.querySelectorAll('#nav button').forEach(function (b) {
    b.onclick = function () {
      document.querySelectorAll('.tab,#nav button').forEach(function (e) { e.classList.remove('on'); });
      b.classList.add('on'); $(b.dataset.t).classList.add('on'); document.body.dataset.tab = b.dataset.t;
      if (b.dataset.t === 'bolge') loadFrame();
      window.scrollTo(0, 0);
    };
  });

  // durum
  var TXT = { idle: 'Beklemede', connecting: 'PS5\'e bağlanıyor', streaming: 'Çalışıyor', error: 'Hata' };
  var lastSt = { state: 'idle' }, pollFail = false, wsDown = false;
  function setStatus(s) {
    lastSt = s; var st = s.state || 'idle';
    running = st === 'connecting' || st === 'streaming';
    if (s.auto != null) auto.on = s.auto; if (s.tv_clients != null) auto.tv = s.tv_clients; if (s.auto_wait !== undefined) auto.wait = s.auto_wait;
    render();
  }
  function setHal(id, cls) { $(id).className = 'halka' + (cls ? ' ' + cls : ''); }
  function render() {
    var s = lastSt, st = s.state || 'idle', down = pollFail || wsDown;
    if (down) st = 'error';
    var txt = down ? 'Sunucuya ulaşılamıyor' : (TXT[st] || st);
    $('dot').className = st; $('stText').textContent = txt; $('pillDot').parentNode.className = 'pill ' + st; $('pillTx').textContent = txt;
    $('stDetail').textContent = down ? '' : (s.detail || '');
    $('zincNot').textContent = down ? 'Bağlantı koptu, yeniden deneniyor' : '';
    $('go').textContent = running ? 'Durdur' : 'Başlat'; $('go').className = 'ana' + (running ? ' stop' : '');
    $('autoBadge').hidden = !(cfg.auto_start !== false && auto.on !== false);
    var ps = st === 'streaming' ? 'tamam' : st === 'connecting' ? 'bekle' : (!running && auto.wait === 'ps5') ? 'bekle' : '';
    var tv = auto.tv > 0 ? 'tamam' : (auto.tv === 0 && cfg.auto_start !== false) ? 'bekle' : '';
    setHal('hPs5', down ? '' : ps); setHal('hSun', down ? 'kopuk' : 'tamam'); setHal('hTv', down ? '' : tv);
    $('b1').className = 'bag' + (!down && st === 'streaming' ? ' akiyor' : ''); $('b2').className = 'bag' + (!down && st === 'streaming' && auto.tv > 0 ? ' akiyor' : '');
    autoLine();
  }
  var auto = { on: null, tv: null, wait: null };
  // shortcut: PS5 hazır bilgisi /api/state'te yok; TV bağlıysa PS5 bekleniyor sayılır, sunucu auto_wait verirse o kullanılır
  function autoLine() {
    var t = '';
    if (cfg.auto_start !== false) {
      if (running) t = 'Çalışıyor';
      else if (auto.on === false) t = 'Elle durduruldu — PS5 kapanınca ya da TV 1 dk kapalı kalınca otomatik devam eder';
      else t = (auto.wait ? auto.wait === 'tv' : !auto.tv) ? 'TV bekleniyor' : 'PS5 bekleniyor';
      if (auto.on !== false || running) t = 'Otomatik: ' + t;
    }
    if (auto.tv != null) t += (t ? ' · ' : '') + auto.tv + ' TV bağlı';
    $('autoLine').textContent = t;
  }
  function usd(v) { return v < 0.01 && v > 0 ? '<$0.01' : '$' + v.toFixed(2); }
  function costLine(s) {
    $('costLine').textContent = typeof s.cost_today_usd === 'number' && typeof s.cost_month_usd === 'number'
      ? 'Tahmini maliyet: bugün ' + usd(s.cost_today_usd) + ' · bu ay ' + usd(s.cost_month_usd) : '';
  }
  // /api/health ok değilken 503 döner; api() fırlatırdı, bu yüzden düz fetch
  function health() {
    fetch('/api/health').then(function (r) { return r.json(); }).then(function (h) {
      var m = [], e = $('saglik');
      if (!h.ok) {
        if (h.state === 'streaming' && h.last_frame_age_s > 15) m.push('Görüntü ' + Math.round(h.last_frame_age_s) + ' sn\'dir gelmiyor');
        if (h.translate_fail_streak >= 5) m.push('Çeviri ' + h.translate_fail_streak + ' kez başarısız: API anahtarını kontrol et');
        if (!m.length) m.push('Sunucu ' + Math.max(1, Math.round(h.error_for_s / 60)) + ' dk\'dır hata veriyor');
      }
      e.textContent = m.join(' · '); e.hidden = !m.length;
    }).catch(function () {});
  }
  function poll() { health(); api('/api/state').then(function (s) { pollFail = false; costLine(s); setStatus(s.status || s); }).catch(function () { pollFail = true; render(); }); }
  $('go').onclick = function () { api(running ? '/api/stop' : '/api/start', { method: 'POST' }).then(poll).catch(function () { toast('İşlem başarısız'); }); };
  $('test').onclick = function () { api('/api/test-sub', { method: 'POST', body: {} }).catch(function () { toast('Gönderilemedi'); }); };

  // canlı akış
  function nameColor(n) {
    var nc = prof().name_colors || {}, k = (n || '').toLowerCase();
    return nc[k] || (cfg.style && cfg.style.name_colors && cfg.style.name_colors[k]) || (cfg.style && cfg.style.default_name_color) || (profiles[active] && profiles[active].default_name_color) || '#F5B83D';
  }
  function item(m, withTime) {
    var it = mk('div', 'it' + (m.area === 'phone' ? ' ph' : '')), top = mk('div', 'ust-s');
    if (m.area === 'phone') top.appendChild(mk('span', 'tg', 'Telefon'));
    if (m.speaker) { var n = mk('span', 'n', m.speaker); n.style.color = nameColor(m.speaker); it.style.setProperty('--rk', nameColor(m.speaker)); top.appendChild(n); }
    if (withTime) { var z = mk('time', 'zm'); z.dataset.ts = Date.now(); top.appendChild(z); }
    if (top.children.length) it.appendChild(top);
    it.appendChild(mk('div', 'tr', m.tr || m.translation || ''));
    it.appendChild(mk('span', 'o', m.src || m.source || ''));
    return it;
  }
  function addItem(list, m) {
    var e = list.querySelector('.empty'); if (e) e.remove();
    list.insertBefore(item(m, true), list.firstChild); tick();
    while (list.children.length > 30) list.lastChild.remove();
  }
  function tick() {
    document.querySelectorAll('#feed .zm').forEach(function (z) { var s = Math.round((Date.now() - z.dataset.ts) / 1000); z.textContent = s < 60 ? s + ' sn' : Math.floor(s / 60) + ' dk'; });
  }
  setInterval(tick, 1000);
  function view(h) { $('vNow').setAttribute('aria-pressed', !h); $('vHist').setAttribute('aria-pressed', h); $('feed').hidden = h; $('hist').hidden = !h; if (h) loadHist(); }
  $('vNow').onclick = function () { view(false); }; $('vHist').onclick = function () { view(true); };
  function loadHist() {
    api('/api/history').then(function (h) {
      var l = $('hist'); l.textContent = '';
      var arr = Array.isArray(h) ? h : (h.entries || []);
      if (!arr.length) return l.appendChild(mk('p', 'empty', 'Geçmiş boş.'));
      arr.slice(0, 40).forEach(function (m) { var it = item(m, false); it.classList.add('hh'); if (m.id) { editBtn(it, m); ignBtn(it, m); } l.appendChild(it); });
    }).catch(function () {});
  }
  // geçmişten çeviri düzeltme: sunucu aynı cümleyi bundan sonra hep bu çeviriyle verir
  function editBtn(it, m) {
    var b = mk('button', 'dz', 'Düzenle'); b.type = 'button';
    b.onclick = function () {
      b.hidden = true;
      var f = mk('div', 'dzf'), t = mk('textarea'), k = mk('button', 'ana-k', 'Kaydet'), i = mk('button', 'ikincil', 'İptal');
      t.rows = 2; t.value = it.querySelector('.tr').textContent; t.setAttribute('aria-label', 'Türkçe çeviri');
      k.type = i.type = 'button';
      i.onclick = function () { f.remove(); b.hidden = false; };
      k.onclick = function () {
        api('/api/history/' + m.id, { method: 'PUT', body: { tr: t.value } })
          .then(function () { it.querySelector('.tr').textContent = t.value.trim(); f.remove(); b.hidden = false; toast('Düzeltildi, bir dahakine böyle çevrilir'); })
          .catch(function () { toast('Kaydedilemedi'); });
      };
      var g = mk('div', 'dzg'), e = mk('input'), tt = mk('input'), s = mk('button', 'ikincil', 'Sözlüğe ekle');
      e.placeholder = 'English'; tt.placeholder = 'Türkçe'; s.type = 'button'; e.setAttribute('aria-label', 'İngilizce kelime'); tt.setAttribute('aria-label', 'Türkçe karşılık');
      s.onclick = function () {
        if (!e.value.trim() || !tt.value.trim()) return toast('İki alanı da doldur');
        prof().glossary[e.value.trim()] = tt.value.trim(); fillGloss(); later(); e.value = tt.value = ''; toast('Sözlüğe eklendi');
      };
      g.append(e, tt, s); f.append(t, mk('div', 'dzb'), g); f.children[1].append(k, i); it.appendChild(f); t.focus();
    };
    var rb = mk('button', 'dz', 'Yeniden çevir'); rb.type = 'button';
    rb.onclick = function () {
      rb.disabled = true;
      api('/api/history/' + m.id + '/retranslate', { method: 'POST' })
        .then(function (r) { it.querySelector('.tr').textContent = r.tr; toast('Yeniden çevrildi'); })
        .catch(function (e) { toast(e.message === '409' ? 'Elle düzeltilmiş, yeniden çevrilmez' : 'Yeniden çevrilemedi'); })
        .then(function () { rb.disabled = false; });
    };
    it.appendChild(rb);
    it.appendChild(b);
  }
  // geçmişteki İngilizce satırları (HUD yazısı olabilir) profilin yok sayılacaklar listesine ekler
  function ignBtn(it, m) {
    var b = mk('button', 'dz', 'Yok say'); b.type = 'button';
    b.onclick = function () {
      var l = ignList(), add = String(m.src || '').split('\n').map(function (s) { return s.trim(); }).filter(function (s) {
        return s && s.length <= 60 && l.every(function (x) { return x.toLowerCase() !== s.toLowerCase(); });
      });
      if (!add.length) return toast('Eklenecek satır yok (60 karakterden uzun ya da zaten listede)');
      if (l.length + add.length > 50) return toast('Liste dolu (en çok 50)');
      add.forEach(function (s) { l.push(s); }); fillIgnore(); later(); toast('Yok sayılacaklara eklendi'); b.disabled = true;
    };
    it.appendChild(b);
  }
  function loadSeen() {
    api('/api/history/speakers').then(function (r) {
      var c = $('seen'); c.textContent = '';
      var have = {}; Object.keys(prof().glossary).forEach(function (k) { have[k.toLowerCase()] = 1; });
      var list = (r.speakers || []).filter(function (x) { return !have[x.name.toLowerCase()]; });
      if (!list.length) return c.appendChild(mk('p', 'hint', 'Yeni isim yok.'));
      list.forEach(function (x) {
        var b = mk('button', 'cip', x.name + ' +'); b.type = 'button'; b.title = x.count + ' kez görüldü';
        b.onclick = function () { prof().glossary[x.name] = x.name; fillGloss(); later(); b.remove(); };
        c.appendChild(b);
      });
    }).catch(function () {});
  }
  function ws() {
    var s = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
    s.onopen = function () { wsDown = false; render(); s.send(JSON.stringify({ type: 'hello', client: 'panel' })); };
    s.onmessage = function (e) {
      var m = JSON.parse(e.data);
      if (m.type === 'sub') addItem($('feed'), m);
      else if (m.type === 'status') setStatus(m);
      else if (m.type === 'style') { Object.assign(cfg.style, m); delete cfg.style.type; fillStyle(); if (m.name_colors) api('/api/profiles').then(function (r) { var p = r.profiles[active]; if (p) { prof().name_colors = Object.assign({}, p.name_colors); fillNames(); } }).catch(function () {}); }
    };
    s.onclose = function () { wsDown = true; render(); setTimeout(ws, 2000); };
  }

  // ayarlar: genel ayarlar /api/settings, oyuna bağlı alanlar etkin profilde (/api/profiles)
  var profiles = {}, active = '', PK = { game_name: 1, instruction: 1 };
  var DEF_PHONE = { top: .1, bottom: .45, left: .62, right: .97 }, DEF_AREA = { top: .04, bottom: .16, left: .02, right: .34 };
  function prof() { return profiles[active] || (profiles[active] = { glossary: {}, name_colors: {}, ignore: [] }); }
  var hostEdited = false; // sunucu PS5'i yeni IP'de bulup ayarı değiştirebilir: eski adres elle değişmedikçe geri yazılmasın
  function save(extra) {
    var body = { engine: cfg.engine, hybrid: cfg.hybrid, auto_start: cfg.auto_start, notify: cfg.notify, ps5: hostEdited ? cfg.ps5 : { hdmi_input: cfg.ps5.hdmi_input }, style: cfg.style };
    if (newKey) body.anthropic_api_key = newKey;
    var p = prof(); p.glossary = p.glossary || {}; p.name_colors = p.name_colors || {};
    return Promise.all([api('/api/settings', { method: 'PUT', body: body }), active && api('/api/profiles/' + encodeURIComponent(active), { method: 'PUT', body: p })])
      .then(function () { newKey = null; hostEdited = false; $('key').value = ''; $('saved').textContent = 'Kaydedildi'; if (extra) toast(extra); loadSettings(true); }).catch(function () { toast('Kaydedilemedi'); });
  }
  function later() { clearTimeout(saveT); $('saved').textContent = 'Kaydediliyor...'; saveT = setTimeout(save, 700); }

  function loadSettings(keep) {
    return api('/api/settings').then(function (c) {
      if (keep) { cfg.anthropic_api_key = c.anthropic_api_key; if (!hostEdited && c.ps5) { cfg.ps5.host = c.ps5.host; $('host').value = c.ps5.host || ''; } $('keyHint').textContent = c.anthropic_api_key ? 'Kayıtlı anahtar: ' + c.anthropic_api_key : 'Anahtar girilmedi.'; return; }
      cfg = c; cfg.style = cfg.style || {}; cfg.ps5 = cfg.ps5 || {}; cfg.notify = cfg.notify || {};
      document.querySelectorAll('[data-k]').forEach(function (e) { if (!PK[e.dataset.k]) e.value = cfg[e.dataset.k] || ''; });
      $('keyHint').textContent = cfg.anthropic_api_key ? 'Kayıtlı anahtar: ' + cfg.anthropic_api_key : 'Anahtar girilmedi.';
      $('host').value = cfg.ps5.host || ''; $('hdmi').value = cfg.ps5.hdmi_input || 1;
      $('nEn').checked = !!cfg.notify.enabled; $('nTopic').value = cfg.notify.topic || '';
      $('auto').checked = cfg.auto_start !== false; $('hybrid').checked = cfg.hybrid !== false; render();
    });
  }
  function loadProfiles(keepFrame) {
    return api('/api/profiles').then(function (r) {
      profiles = r.profiles || {}; active = r.active || Object.keys(profiles)[0] || '';
      var p = prof(); p.glossary = p.glossary || {}; p.name_colors = p.name_colors || {}; p.ignore = p.ignore || [];
      p.region = p.region || { top: .8, bottom: .95, left: .1, right: .9 };
      var sel = $('profSel'); sel.textContent = '';
      Object.keys(profiles).forEach(function (k) {
        var g = profiles[k].game_name, o = mk('option', null, g || k); o.value = k; sel.appendChild(o);
      });
      sel.value = active;
      document.querySelectorAll('[data-k]').forEach(function (e) { if (PK[e.dataset.k]) e.value = p[e.dataset.k] || ''; });
      fillStyle(); fillGloss(); fillIgnore(); fillNames(); loadSeen(); $('phoneOn').checked = !!p.phone_region; fillAreas();
      if (!keepFrame && $('bolge').classList.contains('on')) loadFrame();
    });
  }
  document.querySelectorAll('[data-k]').forEach(function (e) { e.oninput = function () { (PK[e.dataset.k] ? prof() : cfg)[e.dataset.k] = e.value; later(); }; });
  $('key').oninput = function () { newKey = $('key').value.trim() || null; later(); };
  $('host').oninput = function () { hostEdited = true; cfg.ps5.host = $('host').value.trim(); later(); };
  $('hdmi').onchange = function () { cfg.ps5.hdmi_input = +$('hdmi').value; later(); };
  $('kayit').onclick = function () { // POST /api/ps5/register; bekleyen IP değişikliği önce kaydedilir
    var b = $('kayit'); b.disabled = true; clearTimeout(saveT);
    save().then(function () {
      return fetch('/api/ps5/register', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pin: $('pin').value.trim(), account_id: $('acc').value.trim() }) });
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) throw new Error(j.detail || r.status); });
    }).then(function () { $('pin').value = ''; toast('PS5 bağlandı'); }, function (e) { toast('Bağlanamadı: ' + e.message); })
      .then(function () { b.disabled = false; });
  };
  $('nEn').onchange = function () { cfg.notify.enabled = $('nEn').checked; later(); };
  $('nTopic').oninput = function () { cfg.notify.topic = $('nTopic').value.trim(); later(); };
  $('sifreDeg').onclick = function () {
    var v = $('yeniSifre').value;
    if (v.length < 6) return toast('Şifre en az 6 karakter olmalı');
    api('/api/auth/password', { method: 'POST', body: { password: v } })
      .then(function () { $('yeniSifre').value = ''; toast('Şifre değişti'); }, function () { toast('Şifre değişmedi'); });
  };
  $('auto').onchange = function () { cfg.auto_start = $('auto').checked; render(); later(); };
  $('hybrid').onchange = function () { cfg.hybrid = $('hybrid').checked; later(); };

  // profil seçici
  $('pMenu').onclick = function () { var h = !$('pAct').hidden; $('pAct').hidden = h; $('pMenu').setAttribute('aria-expanded', !h); };
  function fail() { toast('Profil işlemi başarısız'); }
  $('profSel').onchange = function () {
    clearTimeout(saveT); var n = $('profSel').value;
    api('/api/profiles/' + encodeURIComponent(n) + '/activate', { method: 'POST', body: {} }).then(function () { return loadProfiles(); }).catch(fail);
  };
  function newProfile(base, ask) {
    var n = (prompt(ask, '') || '').trim();
    if (!n) return;
    if (profiles[n]) return toast('Bu ad zaten var');
    var p = base ? JSON.parse(JSON.stringify(prof())) : { game_name: n, region: { top: .8, bottom: .95, left: .1, right: .9 }, phone_region: null, glossary: {}, instruction: '', name_colors: {}, ignore: [] };
    if (base) p.game_name = n;
    api('/api/profiles/' + encodeURIComponent(n), { method: 'PUT', body: p })
      .then(function () { return api('/api/profiles/' + encodeURIComponent(n) + '/activate', { method: 'POST', body: {} }); })
      .then(function () { return loadProfiles(); }).then(function () { toast('Profil eklendi'); }).catch(fail);
  }
  $('pAdd').onclick = function () { newProfile(false, 'Yeni profil adı (örn. oyun adı)'); };
  $('pCopy').onclick = function () { newProfile(true, '"' + active + '" profilinin kopyası için ad'); };
  $('pDel').onclick = function () {
    if (Object.keys(profiles).length < 2) return toast('Son profil silinemez');
    if (!confirm('"' + active + '" profili silinsin mi?')) return;
    api('/api/profiles/' + encodeURIComponent(active), { method: 'DELETE' }).then(function () { return loadProfiles(); }).then(function () { toast('Profil silindi'); }).catch(fail);
  };

  // sözlük
  function fillGloss() {
    var g = $('gloss'); g.textContent = '';
    var gl = prof().glossary; Object.keys(gl).forEach(function (k) { glossRow(k, gl[k]); });
  }
  function glossRow(k, v) {
    var r = mk('div', 'gl'), a = mk('input'), b = mk('input'), x = mk('button', null, '×'); x.type = 'button';
    a.placeholder = 'English'; b.placeholder = 'Türkçe'; a.value = k; b.value = v; x.setAttribute('aria-label', 'Sil');
    function sync() {
      var o = {}; document.querySelectorAll('#gloss .gl').forEach(function (r) { var i = r.querySelectorAll('input'); if (i[0].value.trim()) o[i[0].value.trim()] = i[1].value; });
      prof().glossary = o; later();
    }
    a.oninput = b.oninput = sync; x.onclick = function () { r.remove(); sync(); };
    r.append(a, mk('span', 'arr', '→'), b, x); $('gloss').appendChild(r); return a;
  }
  $('addGloss').onclick = function () { glossRow('', '').focus(); };

  // yok sayılacak ifadeler (sözleşme v8): düz metin, büyük/küçük harf duyarsız, tüm satır; * joker
  function ignList() { var p = prof(); return p.ignore || (p.ignore = []); }
  function fillIgnore() {
    $('ign').textContent = ''; ignList().forEach(ignRow); $('addIgn').disabled = ignList().length >= 50;
  }
  function ignRow(v) {
    var r = mk('div', 'gl'), a = mk('input'), x = mk('button', null, '×'); x.type = 'button';
    a.placeholder = 'Örn: WANTED  ya da  Press [*]'; a.maxLength = 60; a.value = v; a.setAttribute('aria-label', 'Yok sayılacak ifade'); x.setAttribute('aria-label', 'Sil');
    function sync() {
      prof().ignore = Array.prototype.map.call(document.querySelectorAll('#ign input'), function (i) { return i.value.trim(); }).filter(Boolean);
      $('addIgn').disabled = document.querySelectorAll('#ign .gl').length >= 50; later();
    }
    a.oninput = sync; x.onclick = function () { r.remove(); sync(); };
    r.append(a, x); $('ign').appendChild(r); return a;
  }
  $('addIgn').onclick = function () { ignRow('').focus(); $('addIgn').disabled = document.querySelectorAll('#ign .gl').length >= 50; };

  // görünüm
  var RNG = { fs: ['font_size', 1], bp: ['bottom_percent', 1], bo: ['bg_opacity', 100], cg: ['cover_gain', 100] };
  function fillStyle() {
    var s = cfg.style;
    Object.keys(RNG).forEach(function (id) { var v = Math.round((s[RNG[id][0]] || 0) * RNG[id][1]); if (id === 'fs') v = Math.max(36, v); $(id).value = v; $('o_' + id).textContent = v + (id === 'fs' ? ' px' : ' %'); });
    var cov = (s.placement || 'cover') !== 'fixed';
    document.querySelectorAll('[data-yer]').forEach(function (b) { b.setAttribute('aria-pressed', (b.dataset.yer === 'cover') === cov); });
    document.querySelectorAll('[data-tema]').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.tema === (s.theme || 'mevcut')); });
    $('sabitAyar').hidden = cov;
    document.querySelectorAll('[data-yama]').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.yama === (s.patch || 'kutu')); });
    $('oyunAyar').hidden = s.patch !== 'oyun';
    $('tc').value = s.text_color || '#ffffff'; $('bc').value = s.bg_color || '#000000';
    preview();
  }
  Object.keys(RNG).forEach(function (id) { $(id).oninput = function () { cfg.style[RNG[id][0]] = $(id).value / RNG[id][1]; fillStyle(); later(); }; });
  document.querySelectorAll('[data-yer]').forEach(function (b) { b.onclick = function () { cfg.style.placement = b.dataset.yer; fillStyle(); later(); }; });
  document.querySelectorAll('[data-yama]').forEach(function (b) { b.onclick = function () { cfg.style.patch = b.dataset.yama; fillStyle(); later(); }; });
  document.querySelectorAll('[data-tema]').forEach(function (b) { b.onclick = function () { cfg.style.theme = b.dataset.tema; fillStyle(); later(); }; });
  $('tc').oninput = function () { cfg.style.text_color = $('tc').value; preview(); later(); };
  $('bc').oninput = function () { cfg.style.bg_color = $('bc').value; preview(); later(); };
  function rgba(h, a) { h = /^#[0-9a-f]{6}$/i.test(h) ? h : '#000000'; return 'rgba(' + parseInt(h.slice(1, 3), 16) + ',' + parseInt(h.slice(3, 5), 16) + ',' + parseInt(h.slice(5, 7), 16) + ',' + a + ')'; }
  function preview() {
    var s = cfg.style, p = $('pv'), e = $('pvSub'), w = p.clientWidth || 300, cov = (s.placement || 'cover') !== 'fixed';
    var fs = Math.max(36, s.font_size || 56) * w / 1920;
    e.style.fontSize = fs + 'px'; $('pvEn').style.fontSize = fs * .8 + 'px';
    e.style.bottom = (cov ? 9 : (s.bottom_percent || 0) + 8) + '%'; $('pvEn').style.display = cov ? 'none' : '';
    e.style.color = cov ? '#fff' : (s.text_color || '#fff');
    var kutu = cov && s.patch !== 'oyun'; // v9: Kapat + koyu kutu
    e.style.background = kutu ? 'rgba(14,15,18,.93)' : cov ? 'none' : rgba(s.bg_color, s.bg_opacity == null ? .55 : s.bg_opacity);
    e.style.padding = cov && !kutu ? '0' : '.3em .7em';
    $('pvNot').textContent = cov ? 'Taklit sahne. Gerçekte yazı, İngilizcenin kapladığı kutuya göre TV\'de ölçülür; boyut İngilizceye göre ölçülür, kaydırıcı onu şimdilik değiştirmez.' : 'Taklit sahne. Sabit yerleşim: alttan kutuda, İngilizce de görünür.';
    e.firstChild.style.color = nameColor('lucia');
  }
  window.addEventListener('resize', preview);
  function fillNames() {
    var n = $('names'); n.textContent = '';
    var nc = prof().name_colors; Object.keys(nc).forEach(function (k) { nameRow(k, nc[k]); });
  }
  function nameRow(k, c) {
    var r = mk('div', 'nm'), a = mk('input'), b = mk('input'), x = mk('button', null, '×'); x.type = 'button';
    a.type = 'text'; a.placeholder = 'Ad (örn. lucia)'; a.value = k; b.type = 'color'; b.value = c || '#F5B83D'; x.setAttribute('aria-label', 'Sil');
    function sync() {
      var o = {}; document.querySelectorAll('#names .nm').forEach(function (r) { var i = r.querySelectorAll('input'); if (i[0].value.trim()) o[i[0].value.trim().toLowerCase()] = i[1].value; });
      prof().name_colors = o; preview(); later();
    }
    a.oninput = b.oninput = sync; x.onclick = function () { r.remove(); sync(); };
    r.append(a, b, x); $('names').appendChild(r); return a;
  }
  $('addName').onclick = function () { nameRow('', '#F5B83D').focus(); };

  // bölge seçimi
  function loadFrame() { $('frame').src = '/api/frame.jpg?t=' + Date.now(); }
  $('frame').onerror = function () { $('frameMsg').textContent = 'Henüz kare yok. Başlat deyip birkaç saniye bekle.'; };
  $('frame').onload = function () { $('frameMsg').textContent = ''; showInfo(); drawBox(); };
  $('reload').onclick = loadFrame;
  var BOX = { box: 'region', pbox: 'phone_region' };
  function pos(b, r) {
    b.style.left = r.left * 100 + '%'; b.style.right = (1 - r.right) * 100 + '%';
    b.style.top = r.top * 100 + '%'; b.style.bottom = (1 - r.bottom) * 100 + '%';
  }
  function areas() { var p = prof(); return p.areas || (p.areas = []); }
  // kutunun bölgesi (ek bölge kutusunda data-a = sıra); r verilirse yazar
  function reg(bx, r) {
    var p = prof(), a = bx.dataset.a;
    if (a == null) { if (r) p[BOX[bx.id]] = r; return p[BOX[bx.id]]; }
    if (r) areas()[a].region = r;
    return areas()[a].region;
  }
  function drawBox() {
    var p = prof(), st = $('stage'), list = areas(), ek = st.querySelectorAll('.box.ek'), i;
    Object.keys(BOX).forEach(function (id) { var r = p[BOX[id]], b = $(id); b.hidden = !r; if (r) pos(b, r); });
    for (i = ek.length; i < list.length; i++) {
      var b = mk('div', 'box ek'); b.dataset.a = i; b.appendChild(mk('i', 'tag'));
      ['tl', 'tr', 'bl', 'br'].forEach(function (c) { var k = mk('b'); k.dataset.c = c; b.appendChild(k); });
      st.appendChild(b);
    }
    for (i = list.length; i < ek.length; i++) ek[i].remove();
    st.querySelectorAll('.box.ek').forEach(function (b, i) { b.firstChild.textContent = list[i].name; pos(b, list[i].region); });
  }
  function fillAreas() {
    var l = $('areas'); l.textContent = '';
    areas().forEach(function (a, i) {
      var r = mk('div', 'nm'), n = mk('input'), k = mk('select'), x = mk('button', null, '×');
      n.type = 'text'; n.maxLength = 30; n.value = a.name; n.setAttribute('aria-label', 'Bölge adı');
      [['bildirim', 'Bildirim'], ['kutu', 'Kutu / hedef']].forEach(function (o) { var e = mk('option', null, o[1]); e.value = o[0]; k.appendChild(e); });
      k.value = a.kind; k.setAttribute('aria-label', 'Tür');
      x.type = 'button'; x.setAttribute('aria-label', 'Bölgeyi sil');
      n.oninput = function () { a.name = n.value; drawBox(); showInfo(); };
      k.onchange = function () { a.kind = k.value; };
      x.onclick = function () { areas().splice(i, 1); fillAreas(); };
      r.append(n, k, x); l.appendChild(r);
    });
    $('addArea').disabled = areas().length >= 4;
    drawBox(); showInfo();
  }
  $('addArea').onclick = function () {
    var a = areas(), n = 1;
    while (a.some(function (x) { return x.name === 'Bölge ' + n; })) n++;
    a.push({ name: 'Bölge ' + n, kind: 'bildirim', region: Object.assign({}, DEF_AREA) }); fillAreas();
  };
  $('phoneOn').onchange = function () { var p = prof(); p.phone_region = $('phoneOn').checked ? (p.phone_region || Object.assign({}, DEF_PHONE)) : null; drawBox(); showInfo(); };
  (function drag() {
    var st = $('stage'), mode, bx, sx, sy, r0;
    st.onpointerdown = function (e) {
      bx = e.target.closest && e.target.closest('.box'); if (!bx) return;
      mode = e.target.dataset.c || 'mv'; sx = e.clientX; sy = e.clientY; r0 = Object.assign({}, reg(bx)); st.setPointerCapture(e.pointerId); e.preventDefault();
    };
    st.onpointermove = function (e) {
      if (!mode) return;
      var rc = st.getBoundingClientRect(), dx = (e.clientX - sx) / rc.width, dy = (e.clientY - sy) / rc.height, r = Object.assign({}, r0), M = .03;
      var cl = function (v) { return Math.min(1, Math.max(0, v)); };
      if (mode === 'mv') {
        dx = Math.min(1 - r0.right, Math.max(-r0.left, dx)); dy = Math.min(1 - r0.bottom, Math.max(-r0.top, dy));
        r.left += dx; r.right += dx; r.top += dy; r.bottom += dy;
      } else {
        if (mode[0] === 't') r.top = Math.min(cl(r0.top + dy), r0.bottom - M); else r.bottom = Math.max(cl(r0.bottom + dy), r0.top + M);
        if (mode[1] === 'l') r.left = Math.min(cl(r0.left + dx), r0.right - M); else r.right = Math.max(cl(r0.right + dx), r0.left + M);
      }
      reg(bx, r); drawBox(); showInfo();
    };
    st.onpointerup = st.onpointercancel = function () { mode = null; };
  })();
  function showInfo() {
    var p = prof(), o = $('oranlar'); o.textContent = '';
    [['Altyazı', p.region, ''], ['Telefon', p.phone_region, 'p']].concat(areas().map(function (a) { return [a.name, a.region, 'e']; })).forEach(function (a) {
      var r = a[1], d = mk('div', a[2]); d.appendChild(mk('b', null, a[0]));
      d.appendChild(document.createTextNode(r ? 'üst %' + Math.round(r.top * 100) + ' · alt %' + Math.round(r.bottom * 100) + ' · sol %' + Math.round(r.left * 100) + ' · sağ %' + Math.round(r.right * 100) : 'kapalı'));
      o.appendChild(d);
    });
    $('telNot').hidden = !!p.phone_region;
  }
  $('saveRegion').onclick = function () {
    var p = prof();
    Object.keys(BOX).map(function (id) { return p[BOX[id]]; }).concat(areas().map(function (a) { return a.region; }))
      .forEach(function (r) { if (r) ['top', 'bottom', 'left', 'right'].forEach(function (k) { r[k] = Math.round(r[k] * 1000) / 1000; }); });
    save('Bölgeler kaydedildi');
  };

  loadSettings().then(function () { return loadProfiles(true); }).then(loadHist); poll(); setInterval(poll, 4000); ws();
})();
