// Ekran goruntuleri: node shots.js (fake.js calisirken)
const { chromium } = require('playwright-core');
const O = __dirname + '/../../../ornekler/ekran/';
(async () => {
  const b = await chromium.launch(); const errs = [];
  const open = async (w, h, url) => { const p = await (await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1, hasTouch: w < 500 })).newPage();
    p.on('console', m => m.type() === 'error' && errs.push(url + ' ' + m.text())); p.on('pageerror', e => errs.push(url + ' ' + e.message)); await p.goto('http://localhost:8090' + url); return p; };
  for (const [w, h, n] of [[390, 844, 'panel-mobil'], [1280, 800, 'panel-masaustu']]) {
    const p = await open(w, h, '/');
    await p.click('#go'); await p.click('#test'); await p.waitForTimeout(300); await p.click('#test'); await p.waitForTimeout(400);
    await p.screenshot({ path: O + n + '-canli.png' });
    for (const t of ['bolge', 'ceviri', 'gorunum', 'ayar']) {
      await p.click(`#nav [data-t=${t}]`); await p.waitForTimeout(400);
      if (t === 'bolge') { const bx = await p.locator('#box b[data-c=tl]').boundingBox(); await p.mouse.move(bx.x + 22, bx.y + 22); await p.mouse.down(); await p.mouse.move(bx.x + 62, bx.y - 10, { steps: 5 }); await p.mouse.up(); }
      await p.screenshot({ path: O + n + '-' + t + '.png', fullPage: w < 500 });
    }
    if (w < 500) { await p.fill('#key', 'sk-test-1234abcd'); await p.waitForTimeout(1200); console.log('kaydet:', await p.textContent('#saved'), await p.textContent('#keyHint')); }
  }
  const t = await open(1920, 1080, '/tv/?srv=localhost:8090'); await t.waitForTimeout(500);
  const pn = await open(390, 844, '/'); await pn.click('#go'); await pn.click('#test'); await t.waitForTimeout(600);
  await t.screenshot({ path: O + 'tv-altyazi.png' });
  await pn.click('#test'); await t.waitForTimeout(800); await t.keyboard.press('Enter'); await t.waitForTimeout(400);
  await t.screenshot({ path: O + 'tv-ikinci-satir-durum.png' });
  await t.keyboard.press('Yellow').catch(() => {}); await t.evaluate(() => document.dispatchEvent(new KeyboardEvent('keydown', { keyCode: 405 }))); await t.waitForTimeout(300);
  await t.screenshot({ path: O + 'tv-ayar.png' });
  console.log('konsol hatalari:', errs.length ? errs : 'yok'); await b.close();
})();
