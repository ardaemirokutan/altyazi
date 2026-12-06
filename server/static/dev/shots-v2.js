// v2 ekran goruntuleri: node shots-v2.js (fake.js calisirken)
const { chromium } = require('playwright-core');
const O = __dirname + '/../../../ornekler/ekran/';
(async () => {
  const b = await chromium.launch(); const errs = [];
  const open = async (w, h, url) => { const p = await (await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1, hasTouch: w < 500 })).newPage();
    p.on('console', m => m.type() === 'error' && errs.push(url + ' ' + m.text())); p.on('pageerror', e => errs.push(url + ' ' + e.message)); p.on('dialog', d => d.accept('Test Oyunu')); await p.goto('http://localhost:8091' + url); return p; };
  const tv = await open(1920, 1080, '/tv/?srv=localhost:8091'); await tv.waitForTimeout(500);
  const p = await open(390, 844, '/'); await p.waitForTimeout(500);
  await p.click('#go'); await p.click('#test'); await p.waitForTimeout(300);
  for (let i = 0; i < 3; i++) { await p.evaluate(() => fetch('/api/dev/phone', { method: 'POST' })); await p.waitForTimeout(200); }
  await p.waitForTimeout(600);
  await p.screenshot({ path: O + 'v2-panel-canli.png' });
  await tv.screenshot({ path: O + 'v2-tv.png' });
  await p.click('#nav [data-t=bolge]'); await p.click('label.sw:has(#phoneOn)'); await p.waitForTimeout(500);
  await p.screenshot({ path: O + 'v2-panel-bolge.png', fullPage: true });
  await p.click('#pAdd'); await p.waitForTimeout(500);
  console.log('profiller:', await p.$$eval('#profSel option', o => o.map(x => x.textContent)));
  await p.selectOption('#profSel', 'GTA 6'); await p.waitForTimeout(500);
  await p.click('#nav [data-t=ceviri]'); await p.screenshot({ path: O + 'v2-panel-ceviri.png', fullPage: true });
  console.log('font:', await p.evaluate(() => getComputedStyle(document.body).fontFamily));
  console.log('konsol hatalari:', errs.length ? errs : 'yok'); await b.close();
})();
