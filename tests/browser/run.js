// node run.js <scene> '<json>'  Opens a real browser on a running app, plays one scene, and ends with one line of JSON.
const { chromium } = require('playwright');
const scenes = require('./scenes');

(async () => {
  const [name, raw] = process.argv.slice(2), d = JSON.parse(raw), noise = [];
  if (!scenes[name]) throw new Error(`no scene ${name}`);
  const b = await chromium.launch();
  const open = async ({ login = 'owner', width = 1280, height = 900, theme = 'light', at = '', on = b, ...more } = {}) => {
    const c = await on.newContext({ viewport: { width, height }, colorScheme: theme, reducedMotion: 'reduce', ...more }), p = await c.newPage();
    p.setDefaultTimeout(8000);
    p.on('console', (m) => { if (m.type() === 'error') noise.push(`${m.text().slice(0, 300)} ${m.text().startsWith('Failed to load') ? m.location().url.replace(/^https?:\/\/[^/]+/, '') : ''}`.trim()); });
    p.on('pageerror', (e) => noise.push(`ERROR ${e.message}`));
    await p.goto(`http://127.0.0.1:${d.port}/`);
    await p.waitForSelector('input[name=phrase]');
    if (await p.locator('input[name=login]').count()) await p.fill('input[name=login]', login); // with one person the password alone is asked for
    await p.fill('input[name=phrase]', d.phrase);
    await p.click('button.primary');
    await p.waitForSelector('nav.side', { state: 'attached' });
    if (at) await go(p, at);
    return p;
  };
  const go = async (p, at) => { await p.evaluate((x) => { location.hash = x; }, `#/${at}`); await p.waitForFunction((x) => document.querySelector('#main')?.dataset.at === x && document.querySelector('#main h1'), `#/${at}`); };
  const shot = async (p, n) => { if (process.env.SHOTS) await p.screenshot({ path: `${process.env.SHOTS}/${n}.png`, fullPage: true }); };
  const must = (yes, why) => { if (!yes) throw new Error(why); };
  try {
    console.log(JSON.stringify({ ok: true, ...(await scenes[name]({ d, open, go, shot, must, browser: b, noise })), noise }));
  } catch (e) {
    console.log(JSON.stringify({ ok: false, why: e.message.slice(0, 1500), at: (e.stack || '').split('\n').find((x) => x.includes('scenes.js'))?.trim(), noise }));
    process.exitCode = 1;
  } finally { await b.close(); }
})();
