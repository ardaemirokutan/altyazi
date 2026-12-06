// TV uygulamasi senaryo testi: Chromium 1920x1080, sahte WebSocket (Playwright routeWebSocket), gercek sunucu/API YOK.
// Calistirma:  node tv/test/senaryo.mjs            (depo kokunden)
//   PW_CORE=<playwright-core dizini>  playwright-core bulunamazsa (varsayilan: ~/.npm-global/.../@playwright/mcp/node_modules/playwright-core)
//   CHROME=<chrome yolu>              (varsayilan: ~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome)
//   TEMA=mevcut|kontur|serit|sinema   TV altyazi stili (varsayilan mevcut); ekran goruntulerine tema eki girer
//   EKRAN=<klasor>                    ekran goruntuleri (varsayilan: tv/test/ekran)
// `node --test tv/test/` altinda atlanir (tarayici gerektirir).
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
import os from 'node:os';
import assert from 'node:assert/strict';

if (process.env.NODE_TEST_CONTEXT) { console.log('atlandi: node --test altinda tarayici yok'); process.exit(0); }
const here = path.dirname(fileURLToPath(import.meta.url));
const home = os.homedir();
const core = process.env.PW_CORE || path.join(home, '.npm-global/lib/node_modules/@playwright/mcp/node_modules/playwright-core');
const { chromium } = createRequire(import.meta.url)(core);
const chrome = process.env.CHROME || fs.globSync(path.join(home, '.cache/ms-playwright/chromium-*/chrome-linux64/chrome'))[0];
const tema = process.env.TEMA || 'mevcut';
const ekran = process.env.EKRAN || path.join(here, 'ekran');
fs.mkdirSync(ekran, { recursive: true });
const url = pathToFileURL(path.join(here, '../index.html')).href + '?srv=127.0.0.1:1'; // :1 -> fetch/ws gercek yere gitmez

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const BOX = (l, t, r, b) => ({ left: l, top: t, right: r, bottom: b });
const cover = (o) => ({ type: 'cover', area: 'main', key: 1, box: BOX(.3, .8, .7, .86), line_h: .03, lines: 1, cover: '#223344', ...o });
const q = (page, sel) => page.$$eval(sel, (e) => e.map((x) => ({ t: x.textContent, bg: x.style.background, c: getComputedStyle(x).color })));
const yamalar = (page) => page.$$eval('.yama.on', (e) => e.map((x) => x.style.backgroundColor));
const metinler = (page) => page.$$eval('.ctr', (e) => e.map((x) => x.textContent));

const browser = await chromium.launch({ executablePath: chrome, headless: true });
async function yeni() {
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  const hatalar = []; page.on('pageerror', (e) => hatalar.push(String(e)));
  let ws; const hazir = new Promise((r) => page.routeWebSocket(/\/ws$/, (w) => { ws = w; r(); }));
  await page.goto(url); await hazir;
  const send = async (m, ms = 60) => { ws.send(JSON.stringify(m)); await sleep(ms); };
  await send({ type: 'style', theme: tema }, 100);
  return { page, send, hatalar };
}
const sonuc = [];
async function senaryo(ad, f) {
  const c = await yeni();
  try { await f(c); assert.deepEqual(c.hatalar, [], 'sayfa hatasi'); sonuc.push([ad, 'GECTI']); }
  catch (e) { sonuc.push([ad, 'KALDI: ' + e.message.split('\n')[0]]); await c.page.screenshot({ path: path.join(ekran, ad.split(' ')[0] + '-HATA.png') }).catch(() => {}); }
  await c.page.close();
}
const shot = (c, n) => c.page.screenshot({ path: path.join(ekran, n + '-' + tema + '.png') });

await senaryo('1 ana-cover-sub-clear', async (c) => {
  await c.send(cover({ key: 1 }));
  assert.equal((await yamalar(c.page)).length, 1, 'cover yamasi');
  await c.send({ type: 'sub', area: 'main', key: 1, id: 1, speaker: null, src: 'Hello', tr: 'Merhaba dünya', box: BOX(.3, .8, .7, .86), line_h: .03, lines: 1, cover: '#223344' }, 150);
  assert.deepEqual(await metinler(c.page), ['Merhaba dünya']);
  assert.equal((await yamalar(c.page)).length, 1, 'yama sub sonrasi kalmali');
  await shot(c, '1-sub');
  await c.send({ type: 'clear' }, 400);
  assert.equal((await yamalar(c.page)).length, 0, 'yama kalkmali');
  await sleep(1500); // readMs 0.8 sn + 200 ms soluk
  assert.deepEqual(await metinler(c.page), [], 'metin kalkmali');
  await shot(c, '1-clear');
});

await senaryo('2 uzun-turkce-2-satir', async (c) => {
  const tr = 'Sana daha önce söylemeliydim ama zamanım olmadı, şimdi her şey çok karmaşık.';
  await c.send(cover({ key: 2 }));
  await c.send({ type: 'sub', area: 'main', key: 2, id: 2, speaker: null, src: 'x', tr, box: BOX(.3, .8, .7, .86), line_h: .03, lines: 1, cover: '#223344' }, 150);
  const [t] = await metinler(c.page), l = t.split('\n');
  assert.ok(l.length === 2, 'satir sayisi ' + l.length + ': ' + JSON.stringify(l));
  assert.ok(l.every((x) => x.length <= 42), 'uzunluk ' + l.map((x) => x.length));
  assert.equal(l.join(' '), tr);
  await shot(c, '2-uzun');
});

await senaryo('2b buyuk-yazi-ekrana-sigar', async (c) => {
  const tr = 'Sana daha önce söylemeliydim ama zamanım olmadı, şimdi her şey çok karmaşık.';
  await c.send({ type: 'style', font_size: 120 }, 100);
  await c.send(cover({ key: 3 }));
  await c.send({ type: 'sub', area: 'main', key: 3, id: 3, speaker: null, src: 'x', tr, box: BOX(.3, .8, .7, .86), line_h: .03, lines: 1, cover: '#223344' }, 150);
  const r = await c.page.$eval('.ctr', (e) => { const b = e.getBoundingClientRect(); return [b.left, b.right]; });
  assert.ok(r[0] >= 0 && r[1] <= 1920, 'ekran disi: ' + r);
  await shot(c, '2b-buyuk');
});

await senaryo('3 telefon-iki-balon', async (c) => {
  await c.send({ type: 'style', name_colors: { jason: '#4FD1C5', lucia: '#FF8FAB' } });
  const ph = (key, y) => ({ area: 'phone', key, box: BOX(.78, y, .96, y + .06), line_h: .025, lines: 2, cover: '#2b6cb0' });
  await c.send({ type: 'cover', ...ph(11, .2) }); await c.send({ type: 'cover', ...ph(12, .35) });
  await c.send({ type: 'sub', ...ph(11, .2), id: 1, speaker: 'Jason', src: 'a', tr: 'Nerdesin şimdi?' });
  await c.send({ type: 'sub', ...ph(12, .35), id: 2, speaker: 'Lucia', src: 'b', tr: 'Yoldayım, geliyorum.' }, 150);
  assert.equal((await yamalar(c.page)).length, 2);
  const renk = await c.page.$$eval('.ctr.tel .name', (e) => e.map((x) => [x.textContent, getComputedStyle(x).color]));
  assert.deepEqual(renk, [['Jason', 'rgb(79, 209, 197)'], ['Lucia', 'rgb(255, 143, 171)']]);
  await shot(c, '3-iki-balon');
  await c.send({ type: 'clear', area: 'phone', key: 11 }, 400);
  assert.equal((await yamalar(c.page)).length, 1);
  assert.deepEqual(await c.page.$$eval('.ctr.tel .name', (e) => e.map((x) => x.textContent)), ['Lucia']);
  await shot(c, '3-key11-clear');
});

await senaryo('4 bildirim-readMs-ve-keysiz-clear', async (c) => {
  const z = (key, y, kind) => ({ area: 'phone', zone: 'Bildirim', kind, key, box: BOX(.4, y, .6, y + .05), line_h: .025, lines: 1, cover: '#333333' });
  const tr = 'Görev güncellendi: yeni hedef eklendi'; // 37 kar -> 2175 ms
  await c.send({ type: 'cover', ...z(21, .05, 'bildirim') });
  await c.send({ type: 'sub', ...z(21, .05, 'bildirim'), id: 1, speaker: null, src: 'x', tr }, 100);
  await c.send({ type: 'clear', area: 'phone', key: 21 }, 400);
  assert.equal((await yamalar(c.page)).length, 0, 'yama hemen kalkmali');
  assert.deepEqual(await metinler(c.page), [tr], 'metin readMs boyunca kalmali');
  await shot(c, '4-bildirim-yamasiz');
  await sleep(2300);
  assert.deepEqual(await metinler(c.page), [], 'readMs sonra kalkmali');
  // key'siz phone clear: zone yamasi kalir, gercek telefon balonu silinir
  await c.send({ type: 'cover', ...z(22, .15, 'kutu') });
  await c.send({ type: 'cover', area: 'phone', key: 23, box: BOX(.78, .4, .96, .46), line_h: .025, lines: 1, cover: '#2b6cb0' });
  assert.equal((await yamalar(c.page)).length, 2);
  await c.send({ type: 'clear', area: 'phone' }, 200);
  assert.equal((await yamalar(c.page)).length, 1, 'yalniz zone yamasi kalmali');
  await shot(c, '4-keysiz-clear');
});

await senaryo('5 kutusuz-gec-bildirim', async (c) => {
  const tr = 'Yeni bildirim geldi';
  await c.send({ type: 'sub', area: 'phone', zone: 'Bildirim', kind: 'bildirim', key: 31, id: 1, speaker: null, src: 'x', tr, box: BOX(.4, .05, .6, .1), line_h: .025, lines: 1, cover: '#333333' }, 200);
  assert.deepEqual(await metinler(c.page), [tr]);
  assert.equal((await yamalar(c.page)).length, 0, 'yama olmamali');
  await shot(c, '5-yalniz-metin');
  await sleep(1500); // readMs 19 kar -> 1118 ms + 200 ms soluk
  assert.deepEqual(await metinler(c.page), []);
});

await senaryo('6 on-iki-balon-en-cok-10', async (c) => {
  for (let i = 0; i < 12; i++) await c.send({ type: 'cover', area: 'phone', key: 100 + i, box: BOX(.6, .02 + i * .075, .9, .06 + i * .075), line_h: .02, lines: 1, cover: '#2b6cb0' }, 20);
  await sleep(100);
  assert.equal((await yamalar(c.page)).length, 10);
  await shot(c, '6-balon-12');
});

await senaryo('7 cover_gain-0.6', async (c) => {
  await c.send({ type: 'style', patch: 'oyun' }); // v9: cover_gain yalniz oyun-rengi yamasinda (kutu sabit renk)
  await c.send(cover({ key: 1, cover: '#808080' }));
  assert.deepEqual(await yamalar(c.page), ['rgb(128, 128, 128)']);
  await c.send({ type: 'style', cover_gain: 0.6 });
  await c.send(cover({ key: 2, cover: '#808080' }), 450);
  const y = await yamalar(c.page);
  assert.ok(y.includes('rgb(77, 77, 77)'), 'koyulasmali: ' + y);
  await shot(c, '7-gain');
});

await senaryo('8 akis-sifirlaninca-bildirim-metni', async (c) => {
  const z = { area: 'phone', zone: 'Bildirim', kind: 'bildirim', key: 41, box: BOX(.4, .05, .6, .1), line_h: .025, lines: 1, cover: '#333333' };
  await c.send({ type: 'cover', ...z });
  await c.send({ type: 'sub', ...z, id: 1, speaker: null, src: 'x', tr: 'Uzun bir bildirim metni burada duruyor' });
  await c.send({ type: 'clear', area: 'phone', key: 41 }, 200);
  assert.equal((await metinler(c.page)).length, 1);
  await c.send({ type: 'status', state: 'idle', detail: '' }, 500);
  assert.deepEqual(await metinler(c.page), [], 'status sifirlamasi bildirim metnini silmeli');
  // gec bildirim (lateNote) icin de ayni
  await c.send({ type: 'sub', ...z, key: 42, id: 2, speaker: null, src: 'x', tr: 'Gec gelen bildirim metni' }, 200);
  assert.equal((await metinler(c.page)).length, 1);
  await c.send({ type: 'status', state: 'error', detail: '' }, 500);
  assert.deepEqual(await metinler(c.page), []);
});

await senaryo('9 tema-iki-konusmaci-ve-bildirim', async (c) => {
  await c.send({ type: 'style', name_colors: { jason: '#4FD1C5', lucia: '#FF8FAB' } });
  const bk = { area: 'main', key: 91, box: BOX(.3, .8, .7, .9), line_h: .03, lines: 2, cover: '#2a1d18' };
  const z = { area: 'phone', zone: 'Bildirim', kind: 'bildirim', key: 92, box: BOX(.4, .05, .6, .1), line_h: .025, lines: 1, cover: '#333333' };
  await c.send({ type: 'cover', ...bk }); await c.send({ type: 'cover', ...z });
  await c.send({ type: 'sub', ...bk, id: 1, speaker: 'Jason', src: 'x', tr: 'Nereye gidiyoruz? Sen sür, ben bakarım.' });
  await c.send({ type: 'sub', ...z, id: 2, speaker: null, src: 'x', tr: 'Görev güncellendi: yeni hedef eklendi' }, 400);
  assert.ok((await c.page.evaluate(() => getComputedStyle(document.querySelector('.ctr')).fontFamily)).length);
  if (tema !== 'mevcut') assert.ok(await c.page.evaluate((t) => document.body.classList.contains('th-' + t), tema), 'tema sinifi');
  await shot(c, '9-iki-konusmaci-bildirim');
});

await senaryo('10 kutu-satir-boyunca-yerinde', async (c) => {
  const el = () => c.page.$$eval('.yama.on', (e) => e.map((x) => { x.__n = x.__n || Math.random(); const r = x.getBoundingClientRect();
    return { n: x.__n, bg: getComputedStyle(x).backgroundColor, l: r.left, t: r.top, r: r.right, b: r.bottom }; }));
  await c.send(cover({ key: 1, cover: '#808080' }));
  const [a] = await el();
  const [cr, cg, cb, al] = a.bg.match(/[\d.]+/g).map(Number); // tema kutu rengi (koyu, ~0.985 opak, Ingilizce alttan gorunmesin), oyun rengi (#808080) degil
  assert.ok(Math.max(cr, cg, cb) < 20 && al >= .97 && al <= 1, 'kutu rengi ' + a.bg);
  // ayni key: renk/kucuk titreme -> ayni oge, ayni yer
  await c.send(cover({ key: 1, cover: '#FFFFFF', box: BOX(.302, .801, .698, .859) }));
  let y = await el();
  assert.equal(y.length, 1); assert.equal(y[0].n, a.n); assert.deepEqual([y[0].l, y[0].t, y[0].r, y[0].b], [a.l, a.t, a.r, a.b]);
  // sub: ayni oge kalir, yalniz buyuyebilir; Ingilizce kutusunu kaplar
  await c.send({ type: 'sub', area: 'main', key: 1, id: 1, speaker: null, src: 'x', tr: 'Merhaba', box: BOX(.3, .8, .7, .86), line_h: .03, lines: 1, cover: '#000000' }, 150);
  y = await el();
  assert.equal(y.length, 1); assert.equal(y[0].n, a.n);
  assert.ok(y[0].l <= .3 * 1920 && y[0].r >= .7 * 1920 && y[0].t <= .8 * 1080 && y[0].b >= .86 * 1080, 'kaplama');
  // daktilo: buyur, ayni oge
  await c.send(cover({ key: 1, box: BOX(.25, .77, .75, .86), lines: 2 }));
  const [g] = await el();
  assert.equal(g.n, a.n); assert.ok(g.l < y[0].l && g.t < y[0].t, 'buyumeli');
  // yeni satir: tek kutu (eski hemen gider), eski Turkce de
  await c.send(cover({ key: 2, box: BOX(.35, .8, .65, .86) }), 30);
  y = await el();
  assert.equal(y.length, 1, 'ust uste iki kutu olmamali'); assert.notEqual(y[0].n, a.n);
  assert.deepEqual(await metinler(c.page), []);
  await shot(c, '10-kutu');
});

await senaryo('17 hibrit-ayni-key-yerinde-degisir', async (c) => {
  // v11: yerel ceviri once, Claude ayni key/id ile gelir: metin yerinde degisir, kutu tek kalir
  const g = { area: 'main', key: 7, id: 7, speaker: null, src: 'Grab the bag', box: BOX(.3, .8, .7, .86), line_h: .03, lines: 1, cover: '#223344' };
  await c.send(cover({ key: 7 }));
  await c.send({ type: 'sub', ...g, tr: 'Çantayı kap', engine: 'local' }, 150);
  assert.deepEqual(await metinler(c.page), ['Çantayı kap']);
  await c.send({ type: 'sub', ...g, tr: 'Çantayı al', engine: 'claude' }, 0);
  assert.deepEqual(await c.page.$$eval('.ctr.on', (e) => e.map((x) => x.textContent)), ['Çantayı al'], 'solmadan hemen gorunmeli');
  await sleep(150);
  assert.deepEqual(await metinler(c.page), ['Çantayı al']);
  assert.equal((await yamalar(c.page)).length, 1, 'tek kutu');
  await shot(c, '17-hibrit');
  // yamasiz (fixed) yolda ayni id onceki satira kaymaz; telefon kartinda da ayni kart degisir
  await c.send({ type: 'style', theme: tema, placement: 'fixed' }, 100);
  await c.send({ type: 'sub', area: 'main', id: 8, speaker: null, src: 'Go', tr: 'Gidelim', engine: 'local' }, 150);
  await c.send({ type: 'sub', area: 'main', id: 8, speaker: null, src: 'Go', tr: 'Git', engine: 'claude' }, 150);
  assert.equal(await c.page.$eval('#cur', (e) => e.textContent), 'Git');
  assert.equal(await c.page.$eval('#prev', (e) => e.classList.contains('on')), false, 'onceki satir bos kalmali');
  await c.send({ type: 'sub', area: 'phone', id: 9, speaker: null, src: 'Hi', tr: 'Selamlar', engine: 'local' });
  await c.send({ type: 'sub', area: 'phone', id: 9, speaker: null, src: 'Hi', tr: 'Selam', engine: 'claude' });
  assert.deepEqual(await c.page.$$eval('#phone .pm', (e) => e.map((x) => x.textContent)), ['Selam']);
});

const STATE = { running: true, state: 'streaming', ps5_ready: true, profile: 'GTA 6', game: 'Grand Theft Auto VI', area: 'Bildirim', engine: 'claude', engine_ready: true,
  last_sub: { src: 'Hey, babe, what you doing?', tr: 'Hey bebeğim, ne yapıyorsun?' }, lat: { pub: 1840 }, lat_n: 5 };
const apiSahte = (page, st, cagri) => page.route('**/api/*', (r) => {
  const u = new URL(r.request().url()), ad = u.pathname.split('/').pop();
  if (r.request().method() === 'POST') { cagri.push(ad); if (st.postHang) return; }
  r.fulfill({ status: r.request().method() === 'POST' && st.postStatus || 200, contentType: 'application/json', headers: { 'access-control-allow-origin': '*' }, body: JSON.stringify(ad === 'state' ? st : {}) });
});

await senaryo('11 durum-paneli-mavi-tus', async (c) => {
  await apiSahte(c.page, STATE, []);
  await c.page.keyboard.press('b'); await sleep(400);
  const t = await c.page.$eval('#durum', (e) => e.textContent);
  for (const x of ['Açık', 'Bağlı', 'GTA 6 / Grand Theft Auto VI', 'Bölge:Altyazı', 'what you doing', 'ne yapıyorsun', '1.8 sn', 'Claude', 'Oynat/Duraklat: durdur/başlat'])
    assert.ok(t.includes(x), 'eksik: ' + x + ' / ' + t);
  const r = await c.page.$eval('#durum', (e) => { const b = e.getBoundingClientRect(); return [b.right, b.bottom]; });
  assert.ok(r[0] < 700 && r[1] < 400, 'kose paneli buyuk: ' + r);
  await shot(c, 'durum-1-acik');
  STATE.state = 'idle'; STATE.running = false; await sleep(1300); // 1 sn tazeleme
  assert.ok((await c.page.$eval('#durum', (e) => e.textContent)).includes('Çeviri:Kapalı'), 'tazelenmedi');
  STATE.state = 'streaming'; STATE.running = true;
  await c.page.keyboard.press('b'); await sleep(100);
  assert.equal(await c.page.$eval('#durum', (e) => e.hidden), true, 'ikinci Mavi kapatmali');
});

await senaryo('12 kirmizi-durdur-baslat-bildirim', async (c) => {
  const cagri = []; const st = { ...STATE };
  await apiSahte(c.page, st, cagri);
  await c.page.keyboard.press('r'); await sleep(300);
  assert.deepEqual(cagri, ['stop']);
  assert.equal(await c.page.$eval('#bildirim', (e) => e.textContent), 'Çeviri durduruldu');
  await shot(c, 'durum-2-durduruldu');
  st.state = 'idle'; st.running = false; await sleep(2300);
  assert.equal(await c.page.$eval('#bildirim', (e) => e.classList.contains('on')), false, '2 sn sonra kalkmali');
  await c.page.keyboard.press('r'); await sleep(300);
  assert.deepEqual(cagri, ['stop', 'start']);
  assert.equal(await c.page.$eval('#bildirim', (e) => e.textContent), 'Çeviri başladı');
});

await senaryo('12b ok-durum-oynat-duraklat', async (c) => {
  const cagri = []; await apiSahte(c.page, { ...STATE }, cagri);
  await c.page.keyboard.press('Enter'); await sleep(400);
  assert.equal(await c.page.$eval('#durum', (e) => e.hidden), false, 'OK paneli acmali');
  await c.page.keyboard.press('Enter'); await sleep(100);
  assert.equal(await c.page.$eval('#durum', (e) => e.hidden), true, 'ikinci OK kapatmali');
  await c.page.evaluate(() => document.dispatchEvent(new KeyboardEvent('keydown', { keyCode: 10252 }))); await sleep(300);
  assert.deepEqual(cagri, ['stop'], 'Oynat/Duraklat (10252) durdurmali');
});

await senaryo('13 kirmizi-hatada-isci-canliysa-durdur', async (c) => {
  const cagri = [], st = { ...STATE, state: 'error', running: true };
  await apiSahte(c.page, st, cagri);
  await c.page.keyboard.press('r'); await sleep(300);
  assert.deepEqual(cagri, ['stop'], 'start gonderilmemeli');
  await c.page.keyboard.press('b'); await sleep(400);
  assert.ok((await c.page.$eval('#durum', (e) => e.textContent)).includes('PS5:Bağlantı yok'), 'baglanti ayri gosterilmeli');
});

await senaryo('14 kirmizi-post-takilirsa-kilit-acilir', async (c) => {
  const cagri = [], st = { ...STATE, postHang: true };
  await apiSahte(c.page, st, cagri);
  await c.page.keyboard.press('r'); await sleep(5600);
  assert.equal(await c.page.$eval('#bildirim', (e) => e.textContent), 'Sunucuya ulaşılamadı');
  st.postHang = false; await c.page.keyboard.press('r'); await sleep(300);
  assert.deepEqual(cagri, ['stop', 'stop'], 'kilit acilmali');
});

await senaryo('15 kirmizi-durmadi-202', async (c) => {
  const st = { ...STATE, postStatus: 202 };
  await apiSahte(c.page, st, []);
  await c.page.keyboard.press('r'); await sleep(300);
  assert.equal(await c.page.$eval('#bildirim', (e) => e.textContent), 'Çeviri duruyor, birkaç saniye bekle');
});

await senaryo('16 durum-bolge-ve-satir-birlikte', async (c) => {
  await apiSahte(c.page, STATE, []); // sunucu last_sub'i ana altyazi; telefon sub'i sonra gelir
  await c.send({ type: 'sub', area: 'phone', zone: 'Bildirim', kind: 'bildirim', key: 5, id: 1, speaker: null, src: 'New objective', tr: 'Yeni hedef', box: BOX(.4, .05, .6, .1), line_h: .025, lines: 1, cover: '#333333' });
  await c.page.keyboard.press('b'); await sleep(400);
  const t = await c.page.$eval('#durum', (e) => e.textContent);
  assert.ok(t.includes('Bölge:Bildirim') && t.includes('EN:New objective') && t.includes('TR:Yeni hedef'), t);
  await shot(c, 'durum-3-bolge');
});

await browser.close();
sonuc.forEach(([a, s]) => console.log(s === 'GECTI' ? 'GECTI ' : 'KALDI ', a, s === 'GECTI' ? '' : s));
process.exit(sonuc.every(([, s]) => s === 'GECTI') ? 0 : 1);
