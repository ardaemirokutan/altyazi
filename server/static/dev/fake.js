// Sozlesmeye uyan sahte sunucu (yalniz gelistirme). Calistir: NODE_PATH=<ws'li node_modules> node fake.js
const http = require('http'), fs = require('fs'), path = require('path');
const WebSocketServer = require('ws').Server;
const ROOT = path.join(__dirname, '..'), TV = path.join(__dirname, '..', '..', '..', 'tv');
let settings = { region: { top: .82, bottom: .96, left: .12, right: .88 }, wait_ms: 600, source_lang: 'en', target_lang: 'tr', engine: 'claude',
  claude_model: 'claude-sonnet-4-5', anthropic_api_key: 'sk-...abcd', game_name: 'GTA VI', instruction: 'Genç, günlük bir dil kullan.',
  glossary: { Vice: 'Vice', heist: 'soygun' }, style: { font_size: 44, bottom_percent: 8, bg_opacity: .55, text_color: '#ffffff', bg_color: '#000000', name_colors: { Lucia: '#ff7aa8', Jason: '#6fc3ff' }, placement: 'cover' },
  ps5: { host: '192.168.1.40', hdmi_input: 1 } };
const GTA = { game_name: 'GTA VI', region: { top: .72, bottom: .95, left: .22, right: .78 }, phone_region: null, glossary: { heist: 'soygun' }, instruction: 'Genç, günlük bir dil kullan.', name_colors: { jason: '#4FD1C5', lucia: '#FF8FAB', cal: '#B794F6' } };
settings.notify = { enabled: false, topic: 'sunucu', cost_limit_usd: 5 }; // v4 panel
let devState = { cost_today_usd: 0.0312, cost_month_usd: 1.2, auto: true }, devHealth = { ok: true }; // /api/dev/v4 ile degisir
settings.auto_start = true; settings.active_profile = 'GTA 6';
settings.profiles = { 'Varsayılan': { game_name: '', region: settings.region, phone_region: null, glossary: settings.glossary, instruction: '', name_colors: {} }, 'GTA 6': GTA };
// Surum 3 ornekleri: box/line_h/lines/cover, tasarim/tv-x sahne 1 karesinde olculdu (alt orta, 1-2 satir; sag ustte telefon balonlari)
const MAIN = [
  { speaker: 'Lucia', src: 'We got to trust him. I mean, he swapped the plates on that Tulip for us.', tr: "Ona güvenmek zorundayız. Sonuçta o Tulip'in plakalarını bizim için değiştirdi.",
    box: { left: .249, top: .8415, right: .751, bottom: .9285 }, line_h: .0435, lines: 2, cover: '#D9C79C', text_color: '#FFFFFF', name_color: '#FF8FAB' },
  { speaker: null, src: 'Okay, yeah. Useful guy to know.', tr: 'Tamam, evet. Tanıması faydalı adam.',
    box: { left: .342, top: .8646, right: .658, bottom: .9054 }, line_h: .0407, lines: 1, cover: '#D9C79C', text_color: '#FFFFFF', name_color: null }];
const PHONE = [
  { speaker: 'Lucia', src: 'Hey, babe, what you doing? You busy?', tr: 'Hey bebeğim, ne yapıyorsun? Meşgul müsün?',
    box: { left: .738, top: .2917, right: .9568, bottom: .3782 }, line_h: .0313, lines: 2, cover: '#1B2430', text_color: '#F1F4F8', name_color: '#FF8FAB' },
  { speaker: 'Cal', src: "The side business, it's over.", tr: 'Yan iş bitti.',
    box: { left: .738, top: .4208, right: .9103, bottom: .4762 }, line_h: .0313, lines: 1, cover: '#1B2430', text_color: '#F1F4F8', name_color: '#B794F6' }];
// Surum 5 kayan sohbet: sohbet penceresi y .33-.62, en yeni altta; sol balon gri, sag balon mavi
const TEL = [
  { src: 'Where are you? I am at the docks already.', tr: 'Neredesin? Ben çoktan limandayım.', lines: 2 },
  { src: 'On my way.', tr: 'Yoldayım.', lines: 1 },
  { src: "Don't let Cal see the bag, he talks too much.", tr: 'Cal çantayı görmesin, çok fazla konuşuyor.', lines: 2 },
  { src: 'Got it. Ten minutes.', tr: 'Anladım. On dakika.', lines: 1 }];
const TEL_TOP = .33, TEL_BOT = .62, TEL_LH = .0313;
function telBoxes(n) { // ilk n mesaj geldiginde her mesajin yazi kutusu; pencerenin ustunden tasan null
  const out = []; let y = TEL_BOT;
  for (let i = n - 1; i >= 0; i--) {
    const h = TEL[i].lines * TEL_LH * 1.2; y -= h;
    out[i] = y >= TEL_TOP ? { left: i % 2 ? .79 : .752, top: +y.toFixed(4), right: i % 2 ? .952 : .914, bottom: +(y + h).toFixed(4) } : null;
    y -= .035;
  }
  return out;
}
const telGeo = (i, box) => ({ box, rows: [box], line_h: TEL_LH, lines: TEL[i].lines, cover: i % 2 ? '#2866E6' : '#3A3C44' });
let mi = 0, pi = 0;
let status = { state: 'idle', detail: '' }, id = 0, hist = [];
const clients = new Set();
const send = (o, f) => clients.forEach(c => (!f || c.kind === f) && c.ws.readyState === 1 && c.ws.send(JSON.stringify(o)));
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.jpg': 'image/jpeg' };
const json = (res, o) => { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(o)); };
const srv = http.createServer((req, res) => {
  const u = req.url.split('?')[0]; res.setHeader('Access-Control-Allow-Origin', '*'); // gercek sunucu gibi CORS acik
  let body = ''; req.on('data', d => body += d); req.on('end', () => {
    if (u === '/api/health') { res.statusCode = devHealth.ok ? 200 : 503; return json(res, devHealth); }
    if (u === '/api/dev/v4') { const b = JSON.parse(body); Object.assign(devState, b.state); if (b.health) devHealth = b.health; return json(res, { ok: true }); }
    if (u === '/api/state') return json(res, { ...status, auto: true, ...devState, tv_clients: [...clients].filter(c => c.kind === 'tv').length });
    let pm = u.match(/^\/api\/profiles(?:\/([^/]+))?(\/activate)?$/);
    if (pm) {
      const n = pm[1] && decodeURIComponent(pm[1]);
      if (n && pm[2]) settings.active_profile = n;
      else if (n && req.method === 'PUT') settings.profiles[n] = JSON.parse(body);
      else if (n && req.method === 'DELETE') { delete settings.profiles[n]; if (settings.active_profile === n) settings.active_profile = Object.keys(settings.profiles)[0]; }
      return json(res, { active: settings.active_profile, profiles: settings.profiles });
    }
    if (u === '/api/dev/phone') { const m = { type: 'sub', area: 'phone', id: ++id, ...PHONE[pi++ % PHONE.length], ts: Date.now() / 1000 }; send(m); hist.unshift({ id, source: m.src, translation: m.tr, area: 'phone' }); return json(res, { ok: true }); }
    // Surum 4 zaman dizisi: cover -> sub (ayni key) -> yeni key -> clear; sonda clear'dan sonra gelen ceviri
    if (u === '/api/dev/dizi') {
      const [a, b] = MAIN, h = (a.box.bottom - a.box.top) / 2;
      const rows = [{ ...a.box, left: .26, right: .74, bottom: a.box.top + h }, { ...a.box, top: a.box.top + h }];
      const geo = ({ tr, src, speaker, ...g }) => g; // cover mesaji: yalniz geometri
      const plan = [[0, { type: 'cover', area: 'main', key: 'k1', ...geo(a), rows }], [700, { type: 'sub', area: 'main', key: 'k1', ...a, rows }],
        [2200, { type: 'cover', area: 'main', key: 'k2', ...geo(b) }], [2800, { type: 'sub', area: 'main', key: 'k2', ...b }], [4300, { type: 'clear', area: 'main' }],
        [5500, { type: 'cover', area: 'main', key: 'k3', ...geo(b) }], [5900, { type: 'clear', area: 'main' }], [6400, { type: 'sub', area: 'main', key: 'k3', ...b, tr: 'Geç gelen çeviri.' }]];
      plan.forEach(([t, m]) => setTimeout(() => send(m.type === 'sub' ? { ...m, id: ++id, ts: Date.now() / 1000 } : m), t));
      return json(res, plan.map(([t, m]) => ({ t, type: m.type, key: m.key || null })));
    }
    // Surum 5 telefon kayma dizisi: her 1.5 sn yeni mesaj altta, eskiler ayni key'le yukari kayar, ustten tasan key'li clear; sonda alan bosalir
    if (u === '/api/dev/telefon') {
      const plan = [];
      for (let n = 1; n <= TEL.length; n++) {
        const t = (n - 1) * 1500, bs = telBoxes(n);
        bs.forEach((box, i) => plan.push([t, box ? { type: 'cover', area: 'phone', key: 't' + i, ...telGeo(i, box) } : { type: 'clear', area: 'phone', key: 't' + i }]));
        const { src, tr } = TEL[n - 1];
        plan.push([t + 600, { type: 'sub', area: 'phone', key: 't' + (n - 1), speaker: null, src, tr, ...telGeo(n - 1, bs[n - 1]), text_color: '#FFFFFF', name_color: null }]);
      }
      plan.push([TEL.length * 1500 + 1000, { type: 'clear', area: 'phone' }]);
      plan.forEach(([t, m]) => setTimeout(() => send(m.type === 'sub' ? { ...m, id: ++id, ts: Date.now() / 1000 } : m), t));
      return json(res, { tel: TEL, plan: plan.map(([t, m]) => ({ t, ...m })) });
    }
    if (u === '/api/settings') {
      if (req.method === 'PUT') { const n = JSON.parse(body); if (n.anthropic_api_key) settings.anthropic_api_key = 'sk-...' + n.anthropic_api_key.slice(-4); delete n.anthropic_api_key; Object.assign(settings, n); send({ type: 'style', ...settings.style, name_colors: settings.profiles[settings.active_profile].name_colors }); }
      return json(res, settings);
    }
    if (u === '/api/start') { status = { state: 'streaming', detail: '1280x720 h264' }; send({ type: 'status', ...status }); return json(res, status); }
    if (u === '/api/stop') { status = { state: 'idle', detail: '' }; send({ type: 'status', ...status }); return json(res, status); }
    if (u === '/api/test-sub') { const m = { type: 'sub', area: 'main', id: ++id, ...(body.length > 2 ? JSON.parse(body) : MAIN[mi++ % MAIN.length]), ts: Date.now() / 1000 }; hist.unshift({ id, source: m.src, translation: m.tr }); send(m); return json(res, { ok: true }); }
    if (u === '/api/history') return json(res, { entries: hist });
    let f = u === '/' ? path.join(ROOT, 'index.html') : u === '/api/frame.jpg' ? path.join(ROOT, 'dev/frame.jpg') : u.startsWith('/tv/') ? path.join(TV, u.slice(4) || 'index.html') : path.join(ROOT, u);
    if (u === '/tv/') f = path.join(TV, 'index.html');
    fs.readFile(f, (e, d) => { if (e) { res.statusCode = 404; return res.end(); } res.setHeader('Content-Type', mime[path.extname(f)] || 'application/octet-stream'); res.end(d); });
  });
});
const wss = new WebSocketServer({ server: srv, path: '/ws' });
wss.on('connection', ws => {
  const c = { ws, kind: '?' }; clients.add(c); ws.on('close', () => clients.delete(c));
  ws.on('message', m => { try { c.kind = JSON.parse(m).client; } catch (e) {} });
  ws.send(JSON.stringify({ type: 'style', ...settings.style, name_colors: settings.profiles[settings.active_profile].name_colors })); ws.send(JSON.stringify({ type: 'status', ...status }));
});
srv.listen(+process.env.PORT || 8090, () => console.log('hazir 8090'));
