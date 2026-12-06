// v5 telefon kaniti: node shots-v5-telefon.js (fake.js calisirken; PORT ayni). Oyundaki Ingilizce balonlar alt katmanda, ayni kutularda
const { chromium } = require('playwright-core');
const O = __dirname + '/../../../ornekler/ekran', PORT = process.env.PORT || 8090;
(async () => {
  const b = await chromium.launch(); const errs = [];
  const p = await (await b.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 })).newPage();
  p.on('console', m => m.type() === 'error' && errs.push(m.text())); p.on('pageerror', e => errs.push(e.message));
  await p.goto(`http://localhost:${PORT}/tv/?srv=localhost:${PORT}`); await p.waitForTimeout(800);
  // oyun: telefon cercevesi + Ingilizce balonlar (#fallback'in ustunde, #cover'in altinda)
  await p.evaluate(() => {
    const ph = document.createElement('div'); ph.id = 'oyun';
    ph.style.cssText = 'position:fixed;left:1400px;top:290px;width:470px;height:420px;background:#121419;border:6px solid #464650;border-radius:36px;z-index:0';
    document.body.insertBefore(ph, document.getElementById('cover'));
    document.getElementById('cover').style.zIndex = 1;
  });
  const r = await p.evaluate(async () => (await fetch('/api/dev/telefon')).json());
  // oyundaki Ingilizce: plan'daki cover/clear ile ayni anlarda (oyun once, sunucu yamayi gecikmeyle cizer: 120 ms erken)
  await p.evaluate(({ tel, plan }) => {
    const eng = {};
    plan.forEach(m => setTimeout(() => {
      if (m.type === 'clear') { Object.values(m.key ? { [m.key]: eng[m.key] } : eng).forEach(e => e && e.remove()); if (m.key) delete eng[m.key]; return; }
      if (m.type !== 'cover') return;
      const i = +m.key.slice(1), bx = m.box, e = eng[m.key] || (eng[m.key] = document.createElement('div'));
      e.textContent = tel[i].src;
      e.style.cssText = `position:fixed;z-index:0;left:${bx.left * 1920 - 14}px;top:${bx.top * 1080 - 10}px;width:${(bx.right - bx.left) * 1920 + 28}px;` +
        `padding:10px 14px;box-sizing:border-box;border-radius:18px;background:${m.cover};color:#fff;font:600 ${m.line_h * 1080 * .72}px/${m.line_h * 1080 * 1.2}px "Liberation Sans",Arial`;
      document.body.insertBefore(e, document.getElementById('cover'));
    }, Math.max(0, m.t - 120)));
  }, r);
  const shots = [[1100, 1], [1750, '2-yama'], [2700, 2], [4200, 3], [5700, 4], [7000, 5]];
  let t0 = 0;
  for (const [t, n] of shots) {
    await p.waitForTimeout(t - t0); t0 = t;
    const st = await p.evaluate(() => [...document.querySelectorAll('#cover .yama')].map(e => e.style.top).length + ' yama, ' + [...document.querySelectorAll('#cover .ctr.tel.on')].map(e => e.textContent).join(' | '));
    console.log(n, st);
    await p.screenshot({ path: `${O}/v5-telefon-${n}.png`, clip: { x: 1340, y: 250, width: 580, height: 520 } });
  }
  console.log('konsol hatalari:', errs.length ? errs : 'yok'); await b.close();
})();
