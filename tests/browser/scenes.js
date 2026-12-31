// What a person does and sees, step by step. Each scene gets a signed-in browser and returns what it saw.
const nap = (ms) => new Promise((k) => setTimeout(k, ms));

/** What axe-core and a few rules of our own say against the page as it stands. axe has to be on the page. */
const AXE = require('fs').readFileSync(require('path').join(__dirname, 'vendor', 'axe.min.js'), 'utf8');
const judge = async (p) => {
  const say = [];
  const r = await p.evaluate(async () => {
    const t = document.querySelector('#main').innerText, wide = [...document.querySelectorAll('#main *')].filter((x) => x.getBoundingClientRect().right > innerWidth + 1 && !x.closest('.scroll, .diff, .ways, svg, .toasts')).slice(0, 3).map((x) => `${x.nodeName}.${x.className?.baseVal ?? x.className}`);
    const a = await window.axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'], resultTypes: ['violations'] });
    // text that runs out of the box that it stands in, over whatever stands next to it
    const boxes = 'button, a.btn, .tile, .node, .pin, td, th, .sidepanel, .notice, dialog, .toast', out = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) {
      const box = n.data.trim() && n.parentElement.closest(boxes);
      if (!box || n.parentElement.closest('.sr, svg, select, .scroll pre') || !n.parentElement.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
      let cut = false; for (let e = n.parentElement; e && !cut; e = e.parentElement) { cut = getComputedStyle(e).overflowX !== 'visible'; if (e === box) break; }
      if (cut) continue;
      const r = document.createRange(), b = box.getBoundingClientRect(); r.selectNodeContents(n);
      if ([...r.getClientRects()].some((x) => x.width && (x.right > b.right + 1 || x.left < b.left - 1))) out.push(`"${n.data.trim().slice(0, 40)}" in ${box.nodeName.toLowerCase()}.${[...box.classList].join('.')}`);
    }
    return { out: [...new Set(out)], h1: document.querySelectorAll('h1').length, odd: t.match(/.{0,40}(undefined|NaN|\[object|Invalid Date|\bnull\b).{0,20}/g), over: document.documentElement.scrollWidth - innerWidth, wide,
      axe: a.violations.map((v) => `${v.id}: ${v.nodes.length}x ${v.nodes.slice(0, 3).map((n) => `${n.target.join(' ')} ${(n.any[0] || n.all[0] || n.none[0])?.message || ''}`).join(' | ')}`.slice(0, 700)) };
  });
  if (r.h1 !== 1) say.push(`${r.h1} main headings`);
  if (r.odd) say.push(`words of a program: ${r.odd.join(' / ')}`);
  const lost = await p.evaluate(async () => { const { PAGES } = await import('/js/shell.js'); return [...new Set([...document.querySelectorAll('#app a[href^="#"]')].map((a) => a.getAttribute('href')).filter((x) => !PAGES[x.replace(/^#\/?/, '').split(/[/?]/)[0]]))]; });
  if (lost.length) say.push(`links that lead nowhere: ${lost.join(', ')}`);
  if (r.over > 0) say.push(`${r.over} px too wide: ${r.wide.join(', ')}`);
  if (r.out.length) say.push(`text runs out of its box: ${r.out.slice(0, 6).join(' / ')}${r.out.length > 6 ? ` and ${r.out.length - 6} more` : ''}`);
  r.axe.forEach((x) => say.push(x));
  return say;
};

module.exports = {
  // an added feature on its own page: it shows, it keeps, it asks the app to play a second of a film, and it survives a redraw
  async feature({ d, open, go, must, shot }) {
    const p = await open({ at: 'feature/tally' }), f = p.frameLocator('iframe[data-key="tally"]');
    await f.locator('#out').filter({ hasText: 'en' }).waitFor();
    const counts = await f.locator('#out').textContent();
    must((await p.locator('nav.side a', { hasText: 'Tally' }).count()) === 1, 'the menu does not show the feature');
    await f.locator('#t').fill('first note');
    await f.locator('#b').click();
    await f.locator('#kept').filter({ hasText: '1' }).waitFor();
    await f.locator('#draft').fill('half a sentence');
    await f.locator('#jump').click(); // asks the app to show the film at second 2
    await p.locator('#side-film').waitFor();
    must((await f.locator('#draft').inputValue()) === 'half a sentence', 'the page around the feature threw away what was being typed');
    const film = await p.locator('#side-film').getAttribute('src');
    await f.locator('#hello').click();
    await p.locator('.toast', { hasText: 'Tally: hello' }).waitFor();
    const size = await p.locator('iframe[data-key="tally"]').evaluate((x) => [x.clientHeight, x.getAttribute('sandbox'), x.title]);
    await shot(p, 'feature');
    await go(p, 'home'); await go(p, 'feature/tally');
    await p.frameLocator('iframe[data-key="tally"]').locator('#kept').filter({ hasText: '1' }).waitFor();
    return { counts, film, size };
  },

  // from a wish in plain words to the folder for a builder, without leaving the page
  async ask({ open, go, must, shot }) {
    const p = await open({ at: 'changes' });
    await p.locator('#main button', { hasText: 'Ask for a new feature' }).first().click();
    await p.locator('dialog textarea[name=text]').fill('Show me how many editions there are for each language. Let me keep notes. Count them in the background.');
    await p.locator('dialog input[name=title]').fill('Tally');
    await p.locator('dialog button[type=submit]').click();
    await p.locator('#main h1', { hasText: 'Tally' }).waitFor();
    const id = p.url().split('/').pop();
    must((await p.locator('#main').textContent()).includes('Let me keep notes.'), 'the points of the request are not on the page');
    await shot(p, 'change-planned');
    await p.locator('#main button', { hasText: 'Change the plan' }).click();
    await p.locator('dialog input[name=title]').fill('Tally of languages');
    await p.locator('dialog button[type=submit]').click();
    await p.locator('#main h1', { hasText: 'Tally of languages' }).waitFor();
    const down = p.waitForEvent('download');
    await p.locator('#main button', { hasText: 'Make the folder' }).click();
    const name = (await down).suggestedFilename();
    await p.locator('#main a', { hasText: 'Download' }).waitFor();
    return { id, name };
  },

  // the result comes back: checked, tried alone, signed, used, undone
  async returned({ d, open, go, must, shot }) {
    const p = await open({ at: `changes/${d.change}` });
    await p.locator('#main button', { hasText: 'Hand in the result' }).click();
    await p.locator('dialog input[type=file]').setInputFiles(d.file);
    await p.locator('dialog button[type=submit]').click();
    await p.locator('#main .badge', { hasText: 'Being checked' }).first().waitFor();
    await p.locator('#main .badge', { hasText: 'Ready to try' }).first().waitFor({ timeout: 25000 });
    await shot(p, 'change-candidate');
    await p.locator('#main button', { hasText: 'Try it, only for me' }).click();
    await p.frameLocator('iframe[data-key="tally~trial"]').locator('h1').waitFor();
    await shot(p, 'change-trial');
    await p.locator('#main button', { hasText: 'Approve and open it' }).click();
    must((await p.locator('dialog').textContent()).includes('You sign exactly this'), 'the form does not say what is signed');
    await p.locator('dialog input[value=all]').check();
    await p.locator('dialog input[name=phrase]').fill(d.phrase);
    await p.locator('dialog button[type=submit]').click();
    await p.locator('nav.side a', { hasText: 'Tally' }).waitFor();
    await p.locator('#main .badge', { hasText: 'Open to everyone' }).first().waitFor();
    await shot(p, 'change-full');
    await go(p, 'changes');
    await p.locator('#main a', { hasText: 'Tally' }).first().waitFor();
    await shot(p, 'changes');
    await go(p, `changes/${d.change}`);
    await p.locator('#main button', { hasText: 'Undo this change' }).click();
    if (await p.locator('dialog input[name=__phrase]').count()) await p.locator('dialog input[name=__phrase]').fill(d.phrase);
    await p.locator('dialog button[type=submit]').click();
    await p.locator('#main .badge', { hasText: 'Undone' }).first().waitFor();
    await p.locator('nav.side a', { hasText: 'Tally' }).waitFor({ state: 'detached' }); // it leaves the menu with the next news from the app
    return {};
  },

  // the version in use and the next one, side by side, each on its own data
  async compare({ d, open, shot }) {
    const p = await open({ at: `changes/${d.change}` });
    const kept = [];
    for (const k of ['tally', 'tally~trial']) { const f = p.frameLocator(`iframe[data-key="${k}"]`); await f.locator('h1').waitFor(); kept.push(await f.locator('h1').textContent()); }
    await shot(p, 'change-compare');
    const wide = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    return { kept, wide, lines: await p.locator('#main .diff').count() };
  },

  // a line of the inbox that asks for a decision, decided where it stands
  async suggested({ open, must, shot }) {
    const p = await open({ at: 'inbox' });
    await p.locator('#main button', { hasText: 'Look at the suggestion' }).click();
    const said = await p.locator('dialog').textContent();
    await shot(p, 'suggestion');
    await p.locator('dialog input[value=true]').check();
    await p.locator('dialog button[type=submit]').click();
    await p.locator('#main button', { hasText: 'Look at the suggestion' }).waitFor({ state: 'detached' });
    return { said };
  },

  // a new version of the app itself: handed in, its maker trusted, rehearsed on a copy, signed, in use, and back again
  async update({ d, open, must, shot }) {
    const p = await open({ at: 'changes' }), main = p.locator('#main'), box = p.locator('dialog'), is = (t, ms = 8000) => main.locator('.head .badge', { hasText: t }).waitFor({ timeout: ms });
    await shot(p, 'update-app');
    await main.locator('details', { hasText: 'Packages from a publisher' }).locator('summary').click();
    await main.locator('button', { hasText: 'Hand in an update' }).click();
    await box.locator('input[type=file]').setInputFiles(d.file);
    await box.locator('button[type=submit]').click();
    await is('Publisher not known yet');
    await shot(p, 'update-stranger');
    await main.locator('button', { hasText: 'Trust this publisher' }).click();
    const given = await box.locator('input[name=publisher]').inputValue();
    await box.locator('input[name=name]').fill('Maker');
    await box.locator('input[name=key]').fill(d.key);
    await box.locator('input[name=phrase]').fill(d.phrase);
    await box.locator('button[type=submit]').click();
    await is('Checked');
    await main.locator('button', { hasText: 'Rehearse it' }).click();
    await is('Being rehearsed');
    await is('Ready to install', 60000);
    await main.locator('details', { hasText: 'frozen cases' }).locator('summary').click();
    const groups = await main.locator('table tbody tr').count();
    await shot(p, 'update-rehearsed');
    await main.locator('button', { hasText: 'Install this version' }).click();
    const sign = await box.locator('.signed').textContent();
    await shot(p, 'update-sign');
    await box.locator('input[name=phrase]').fill(d.phrase);
    await box.locator('button[type=submit]').click();
    await is('In use', 20000);
    await shot(p, 'update-active');
    must((await main.textContent()).includes('2.1 seconds'), 'how long the app was away is not on the page');
    await main.locator('button', { hasText: 'Go back to version 1.0.0' }).click();
    await box.locator('input[name=phrase]').fill(d.phrase);
    await box.locator('button[type=submit]').click();
    await is('Undone', 20000);
    return { given, sign, groups };
  },

  // the newest version of the app: noticed, one press, on its way, and the reason when it did not work
  async newest({ d, open, shot }) {
    const p = await open({ at: 'home' }), main = p.locator('#main'), box = p.locator('dialog'), at = main.locator('[data-role=newest]');
    const home = await main.locator('.answers', { hasText: 'What needs a decision?' }).innerText();
    await p.goto(p.url().replace(/#.*/, '#/changes'));
    await at.getByRole('button', { name: 'Look now' }).click();
    await at.locator('h3', { hasText: 'is ready' }).waitFor();
    const ready = await at.innerText();
    await shot(p, 'newest-ready');
    await p.evaluate(AXE);
    const found = await judge(p);
    await at.getByRole('button', { name: 'Update now' }).click();
    const sign = await box.locator('.signed').textContent();
    await box.locator('input[name=phrase]').fill(d.phrase);
    await box.locator('button[type=submit]').click();
    await at.locator('h3', { hasText: 'is on its way' }).waitFor();
    const way = await at.innerText();
    await at.locator('p', { hasText: 'It is being put in place' }).waitFor();
    await at.locator('.because').waitFor();
    const failed = await at.innerText();
    await shot(p, 'newest-failed');
    await p.goto(p.url().replace(/#.*/, '#/home'));
    const decide = main.locator('.answers', { hasText: 'did not go in' });
    await decide.waitFor();
    return { home, ready, sign, way, failed, found };
  },

  // the server comes back as another version while pages are open
  async quit({ open }) {
    const p = await open({ at: 'health' }), off = p.locator('.notice', { hasText: 'switched off' });
    await p.locator('#main button', { hasText: 'Switch the app off' }).click();
    const d = p.locator('dialog[open]'), asks = await d.innerText();
    await d.getByRole('button', { name: 'Switch the app off', exact: true }).click();
    await p.locator('.toast', { hasText: 'Its icon starts it again' }).waitFor();
    await p.route('**/events*', (r) => r.abort());
    await p.context().setOffline(true);
    await p.evaluate(() => { const now = Date.now; Date.now = () => now() + 14000; });  // the line has been silent for so long
    await off.waitFor();
    const out = { asks, notice: (await off.locator('p').innerText()).replace(/\s+/g, ' ').trim(), alert: await p.locator('.notice', { hasText: 'does not answer' }).count() > 0 };
    await p.unroute('**/events*');
    await p.context().setOffline(false);
    await off.waitFor({ state: 'detached' });
    out.after = await p.locator('.notice', { hasText: 'does not answer' }).count();
    return out;
  },
  async renewed({ open, must }) {
    const a = await open({ at: 'health' }), b = await open({ at: 'changes' });
    const first = await a.evaluate(async () => (await (await fetch('/api/session')).json()).version);
    await b.locator('#main button', { hasText: 'Ask for a new feature' }).first().click();
    await b.locator('dialog textarea[name=text]').fill('half a sentence');
    for (const p of [a, b]) {
      await p.evaluate(() => { window.old = true; });
      await p.route('**/events*', (r) => r.fulfill({ status: 200, contentType: 'text/event-stream', body: 'event: hello\ndata: {"now":1,"version":"99.0.0"}\n\n' }));
      await p.context().setOffline(true); await nap(300); await p.context().setOffline(false);
    }
    await a.waitForFunction(() => window.old === undefined, null, { timeout: 20000 });
    must(a.url().endsWith('#/health'), 'the page did not stay where it was');
    await b.locator('.toast, .banner', { hasText: 'A new version of the app runs' }).waitFor({ timeout: 20000 });
    return { first, after: true, typing: await b.evaluate(() => window.old === true && document.querySelector('dialog textarea[name=text]').value === 'half a sentence') };
  },

  // the rules as a drawing: connect with the keyboard and by dragging, get refused with a reason, put a part in force, take it back
  async workflow({ d, open, go, must, shot }) {
    const p = await open({ at: 'workflows', width: 1440, height: 1000 }), main = p.locator('#main');
    const step = (id) => main.locator(`[data-step="${id}"]`), way = (a, b) => main.locator(`path[data-way="${a}>${b}"]`), said = main.locator('[data-role="refused"]');
    const changes = main.locator('[data-role="changes"]'), settled = () => p.waitForFunction(() => !document.querySelector('#main [aria-busy="true"]'));
    const drag = async (a, b, drop = true) => {
      await step(a).scrollIntoViewIfNeeded();
      const x = await step(a).locator('.port').boundingBox(), y = await step(b).boundingBox();
      await p.mouse.move(x.x + x.width / 2, x.y + x.height / 2); await p.mouse.down();
      await p.mouse.move(x.x + 60, x.y + 40, { steps: 4 }); await p.mouse.move(y.x + y.width / 2, y.y + y.height / 2, { steps: 6 });
      if (drop) { await p.mouse.up(); await settled(); }
    };
    await step('story.storm').waitFor();
    await shot(p, 'flow-in-force');
    must((await way('storm', 'en').count()) === 1 && (await way('en', d.chan).count()) === 1, 'the routes in force are not drawn');
    must((await main.locator('.gate').count()) === 3, 'the checks nobody can take out are not shown');

    // keyboard only: add Korean, connect it
    await main.locator('button', { hasText: 'Add a language' }).focus(); await p.keyboard.press('Enter');
    await p.locator('dialog label', { hasText: 'Korean' }).click(); await p.locator('dialog button[type=submit]').click();
    await step('lang.ko').waitFor();
    await main.locator('[data-role="problems"] li').nth(1).waitFor(); // the server says what is still missing
    const open2 = await main.locator('[data-role="problems"] li').allTextContents();
    await shot(p, 'flow-unfinished');
    await p.locator('.sidepanel input[name="from.storm"]').focus(); await p.keyboard.press('Space'); await way('storm', 'ko').waitFor({ state: 'attached' });
    await p.locator(`.sidepanel input[name="to.${d.chan}"]`).focus(); await p.keyboard.press('Space'); await way('ko', d.chan).waitFor({ state: 'attached' });
    await settled();
    const kept = await p.evaluate(() => document.activeElement?.name);
    must((await main.locator('[data-role="problems"] li').count()) === 0, 'a finished drawing still shows problems');

    // dragging: one connection that works, three that never do
    await drag('story.quiet_sun', 'lang.ko'); await way('quiet_sun', 'ko').waitFor({ state: 'attached' });
    const no = [];
    await drag('story.storm', `to.${d.chan}`); no.push(await said.textContent()); await shot(p, 'flow-refused');
    await drag('lang.en', 'story.moon'); no.push(await said.textContent());
    await drag(`to.${d.chan}`, `to.${d.second}`); await way(d.chan, d.second).waitFor({ state: 'attached' });
    await drag(`to.${d.second}`, `to.${d.chan}`); no.push(await said.textContent());
    await drag('story.storm', 'lang.ko', false); await p.keyboard.press('Escape'); await p.mouse.up();
    must((await way('storm', 'ko').count()) === 1, 'a drag that was broken off changed something');

    // the second window sees the draft, a reviewer sees why nothing can be changed
    const q = await open({ login: 'reviewer', at: 'workflows' });
    await q.locator('#main path[data-way="storm>ko"]').waitFor({ state: 'attached' });
    await q.locator('[data-step="lang.ko"]').click(); await q.locator('.sidepanel .close').waitFor();
    const why = await q.locator('.sidepanel').textContent(), off = await q.locator('.sidepanel input:not(:disabled), .sidepanel select:not(:disabled)').count();

    // look at the changes, leave one out, put the others in force
    const list = await changes.locator('li').allTextContents();
    await main.locator('button', { hasText: 'Try both on the last' }).click();
    await main.locator('[data-role="replay"]').waitFor();
    await shot(p, 'flow-draft');
    await changes.locator('li', { hasText: 'waits until a film is out' }).locator('input').uncheck();
    await main.locator('button', { hasText: /^Put \d+ changes in force$/ }).click();
    await p.locator('dialog input[name=note]').fill('Korean from today');
    await p.locator('dialog input[type=password]').fill(d.phrase);
    await p.locator('dialog button[type=submit]').click();
    await p.locator('.toast', { hasText: 'In force as version' }).waitFor();
    await p.waitForFunction(() => document.querySelectorAll('#main [data-role="changes"] li').length === 1);
    const left = await changes.locator('li').allTextContents();
    await main.locator('button', { hasText: 'Throw the draft away' }).click(); await p.locator('dialog button[type=submit]').click();
    await p.waitForFunction(() => !document.querySelector('#main [data-role="changes"]'));

    // the choice survives a reload; then the last change is taken back
    if (await step('lang.ko').getAttribute('aria-pressed') !== 'true') await step('lang.ko').click();
    await p.reload(); await step('lang.ko').waitFor();
    const still = await step('lang.ko').getAttribute('aria-pressed');
    await main.locator('button', { hasText: 'Undo the last change' }).click(); await p.locator('dialog button[type=submit]').click();
    await p.waitForFunction(() => !document.querySelector('#main [data-step="lang.ko"]'));
    await shot(p, 'flow-undone');
    await main.locator('[data-role="versions"] a').first().click();
    await main.locator('h1', { hasText: 'Version' }).waitFor();
    const one = await main.textContent();

    const m = await open({ at: 'workflows', width: 390, height: 800, isMobile: true, hasTouch: true });
    await m.locator('[data-step="story.storm"]').click();
    await m.locator('.sidepanel .close').waitFor(); // the panel is always there. This button comes with the choice, one frame after the click
    const wide = await m.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    await shot(m, 'flow-phone');
    const shuts = await m.evaluate(() => { // both at the same moment: the page brings the panel into view by itself
      const [a, b] = ['.sidepanel .close', '.sidepanel'].map((s) => document.querySelector(s).getBoundingClientRect());
      return a.top >= b.top && a.top < b.top + 60 && a.right <= b.right + 1;
    });
    must(shuts, 'the panel cannot be closed on a phone');
    const n = await open({ at: 'workflows', width: 1280, height: 900, theme: 'dark' });
    await n.locator('[data-step="lang.en"]').click();
    await shot(n, 'flow-dark');
    return { open: open2, kept, no, list, left, why, off, still, one, wide };
  },

  // every page of the menu, and one of each kind behind it: opens without an error, fits the screen, and passes the checks of axe
  async tour({ d, open, go, must, shot, noise }) {
    const p = await open(d.look), found = {}, menu = await p.evaluate(async () => Object.values((await import('/js/shell.js')).PAGES).filter((x) => x.group).map((x) => x.key));
    await p.evaluate(AXE);
    const note = (at, what) => (found[at] ??= []).push(what);
    const look = async (at, name) => {
      (await judge(p)).forEach((x) => note(at, x));
      noise.splice(0).forEach((x) => note(at, `console: ${x}`));
      await shot(p, `tour-${d.look.name}-${name}`);
    };
    const all = [...menu, ...d.more];
    for (const at of all) {
      try { await go(p, at); await p.waitForFunction(() => !document.querySelector('#main[aria-busy], #main .wait'), null, { timeout: 4000 }); }
      catch { note(at, `never opens: ${(await p.locator('#main').innerText().catch(() => '')).slice(0, 200)}`); }
      await p.waitForTimeout(60);
      await look(at, at.includes('/') ? `${at.split('/')[0]}-${1 + all.filter((x) => x.split('/')[0] === at.split('/')[0]).indexOf(at)}` : at);
    }
    for (const [name, words] of [['pause', /^Pause a/], ['find', /^Find/]]) {
      if (!(await p.locator('button:visible', { hasText: words }).count())) await p.locator('.dock button', { hasText: 'More' }).click();
      await p.locator('button:visible', { hasText: words }).first().click();
      await p.locator('dialog[open]').first().waitFor();
      await look(`dialog ${name}`, `dialog-${name}`);
      await p.keyboard.press('Escape');
      await p.waitForFunction(() => !document.querySelector('dialog[open]'));
    }
    await go(p, 'home');
    await p.locator('button:visible', { hasText: /^Stop all/ }).first().click(); // one press is enough: Stop asks nothing
    await p.locator('.under', { hasText: 'Stopped' }).first().waitFor();
    await p.waitForTimeout(200);
    await look('after Stop', 'stopped');
    return { found, seen: all };
  },

  // every reason why something does not go out stands beside what to press against it
  async remedies({ d, open, go }) {
    const p = await open({ at: `delivery/${d.held}`, width: 1280, height: 1000 }), rows = () => p.locator('[data-role="reason"]').evaluateAll((l) => l.map((x) => [x.querySelector('span').textContent, x.querySelector('a, button')?.textContent || '', x.querySelector('a')?.getAttribute('href') || '']));
    await p.locator('[data-role="reason"]').first().waitFor();
    const delivery = await rows();
    await go(p, `edition/${d.edition}`);
    await p.locator('[data-role="reason"]').first().waitFor({ state: 'attached' });
    const edition = await rows();
    // paused: the button beside the reason resumes exactly this channel
    await go(p, `delivery/${d.held}`);
    await p.locator('[data-role="reason"] button', { hasText: 'Resume' }).click();
    await p.locator('dialog[open] input[type=password]').fill(d.phrase); await p.keyboard.press('Enter');
    await p.waitForFunction(() => ![...document.querySelectorAll('[data-role="reason"]')].some((x) => /paused/.test(x.textContent)));
    return { delivery, edition, after: await rows() };
  },

  // the owner sets up a phone, sees the first message, and says so
  async alerts({ d, open, shot, must }) {
    const p = await open({ at: 'health', width: 1280, height: 900 }), box = p.locator('[data-role="alerts"]'), row = box.locator('[data-role="address"]');
    const before = await box.locator('.because').innerText();
    await box.getByRole('button', { name: 'Tell my phone' }).click();
    const form = p.locator('dialog[open]'), name = await form.locator('input[name=topic]').inputValue();
    await shot(p, 'alerts-form');
    await form.locator('input[name=server]').fill(d.server);
    await form.locator('input[name=sure]').check();
    await form.locator('button.primary, button[type=submit]').first().click();
    await row.waitFor();
    must(!(await box.innerText()).includes(name), 'the secret name stands on the page');
    await row.getByRole('button', { name: 'It arrived' }).waitFor({ timeout: 12000 });
    const waiting = await row.locator('.badge').innerText();
    await shot(p, 'alerts-asked');
    await row.getByRole('button', { name: 'It arrived' }).click();
    await row.locator('.badge', { hasText: 'Works' }).waitFor();
    await shot(p, 'alerts-works');
    return { before, name, waiting, after: await row.innerText(), restart: await p.getByRole('button', { name: 'Restart the app' }).count() };
  },

  // a recording is dropped anywhere in the app: a tick, finished clips, a change, thrown away and back, another moment, and the end
  async clips({ d, open, must, shot }) {
    const p = await open({ at: 'home' }), main = p.locator('#main'), box = p.locator('dialog[open]'), cards = main.locator('[data-role="clip"]');
    const hold = await p.evaluateHandle((n) => { const t = new DataTransfer(); t.items.add(new File(['film '.repeat(4000)], n, { type: 'video/mp4' })); return t; }, 'My surf trip.mp4');
    await p.dispatchEvent('body', 'dragover', { dataTransfer: hold });
    await p.locator('.veil:visible').waitFor();
    await p.dispatchEvent('body', 'drop', { dataTransfer: hold }); // on Home, not on a special place: the app takes it, and the browser does not open the file itself
    await box.waitFor();
    const asked = await box.locator('[data-role="file"] strong').allInnerTexts();
    await shot(p, 'clips-asked');
    await box.locator('button[type=submit]').click();
    const still = await box.locator('input[name=mine]:invalid').count() === 1;
    await box.locator('input[name=mine]').check();
    await box.locator('button[type=submit]').click();
    await p.waitForFunction(() => location.hash === '#/clips');
    await p.waitForFunction(() => document.querySelectorAll('[data-role="clip"] img').length === 2, null, { timeout: 15000 });
    await shot(p, 'clips');
    const list = await cards.evaluateAll((l) => l.map((x) => ({ title: x.querySelector('h3').textContent, text: x.innerText })));
    await cards.nth(0).getByRole('button', { name: /^Watch/ }).click();
    await cards.nth(0).locator('video').waitFor();
    const film = await cards.nth(0).locator('video').getAttribute('src');
    must(await cards.nth(0).locator('video').evaluate((v) => v === document.activeElement), 'the keyboard lost its place when the film opened');
    await cards.nth(1).getByRole('button', { name: /^Watch/ }).click();
    await cards.nth(1).locator('video').waitFor();
    const playing = await main.locator('video').count();
    // a change: the new version comes by itself
    await cards.nth(0).getByRole('button', { name: 'Change' }).click();
    await shot(p, 'clips-change');
    await box.locator('input[name=title]').fill('Slow is fine');
    must(!(await box.locator('input[name=cover]').isVisible()), 'the form for a change begins with everything at once');
    await box.getByText('More choices').click();
    await box.locator('input[name=cover]').fill('Slow');
    await box.locator('button[type=submit]').click();
    await main.locator('h3', { hasText: 'Slow is fine' }).waitFor({ timeout: 10000 });
    await cards.nth(0).locator('img').waitFor({ timeout: 10000 });
    const changed = await cards.nth(0).innerText();
    // thrown away, and back with one press
    await cards.nth(1).getByRole('button', { name: /^Throw away/ }).click();
    await p.waitForFunction(() => document.querySelectorAll('[data-role="clip"]').length === 1);
    const away = await cards.count();
    await p.locator('.toast', { hasText: 'Thrown away' }).getByRole('button', { name: 'Undo' }).click();
    await p.waitForFunction(() => document.querySelectorAll('[data-role="clip"] img').length === 2, null, { timeout: 10000 });
    const back = await cards.count();
    // a moment that somebody remembers
    await main.getByRole('button', { name: 'Cut another moment' }).click();
    await box.locator('input[name=words]').fill('the worst part');
    await box.locator('button[type=submit]').click();
    await p.waitForFunction(() => document.querySelectorAll('[data-role="clip"] img').length === 3, null, { timeout: 10000 });
    const third = await cards.count();
    // the end
    await main.getByRole('button', { name: 'About this recording' }).click();
    await shot(p, 'clips-about');
    await box.getByRole('button', { name: 'Stop using this recording' }).click();
    await p.locator('dialog[open] textarea[name=why]').fill('They changed their mind');
    await p.locator('dialog[open] button.danger').click();
    await main.getByText('They changed their mind').waitFor();
    must((await p.locator('dialog[open]').count()) === 0, 'a dialog stayed open');
    return { asked, still, cards: list, film, playing, changed, away, back, third };
  },

  // the last step of the loop: watch, say yes once, and one press for each network. The pages of the networks are stand-ins.
  // Home: one film and one button, and it is in sight on every screen
  async home_answers({ open }) {
    const p = await open();
    await p.locator('#main .answers a').first().waitFor();
    return { answers: await p.locator('#main .answers a').evaluateAll((l) => l.map((a) => ({ q: a.querySelector('.q').textContent, a: a.querySelector('strong').textContent, sub: a.querySelector('.sub')?.textContent || '', to: a.getAttribute('href') }))) };
  },
  async home_health({ open }) {
    const p = await open(), line = p.locator('#main [data-role=health]');
    await line.waitFor();
    const x = line.locator('a, button').first(), n = await x.count();
    return { line: (await line.locator('p').innerText()).trim(), press: n ? await x.innerText() : null, to: n ? await x.getAttribute('href') : null };
  },
  async home_waits({ open, go }) {
    const p = await open({ at: 'clips' }), say = p.locator('#main .recording .hearing p');
    await say.waitFor();
    const out = { say: await say.innerText() };
    await go(p, 'health');
    out.health = await p.locator('#main dt', { hasText: 'Speech parts' }).locator('+ dd').innerText();
    return out;
  },
  async home_seen({ d, open, shot }) {
    const p = await open(d.look), main = p.locator('#main');
    await main.locator(`[data-role=${d.of}]`).waitFor();
    await p.waitForFunction(() => document.querySelector('#stage canvas') && [...document.querySelectorAll('#main img')].every((x) => x.complete));
    await p.waitForTimeout(150);
    await p.evaluate(AXE);
    const found = await judge(p), order = await p.evaluate(() => { const e = document.querySelector('#stage'), s = document.querySelector('#main [data-role]:not([data-role=health])'); return [e.getBoundingClientRect().top < s.getBoundingClientRect().top, !!(e.compareDocumentPosition(s) & 4)]; });
    if (order[0] !== order[1]) found.push('the order on the screen is not the order for the keyboard');
    if (order[0] !== d.look.width > 900) found.push('a phone shows the film first, a large screen the Earth');
    await shot(p, `home-${d.of}-${d.look.name}`);
    return { found };
  },
  // the loop: see it, press Share, the next one is there
  async share_loop({ open, shot, noise }) {
    const p = await open({ width: 1440, height: 900, permissions: ['clipboard-read', 'clipboard-write'] }), c = p.context(), main = p.locator('#main'), box = main.locator('[data-role=share]'), title = () => box.locator('h2').innerText(), tabs = [];
    const other = (x) => p.waitForFunction((y) => { const t = document.querySelector('#main .sharing h2'); return t && t.innerText !== y; }, x), press = (name) => box.getByRole('button', { name, exact: true }).click();
    await c.route(/^https:/, (r) => r.fulfill({ contentType: 'text/html', body: '<h1>there</h1>' }));
    c.on('page', (q) => tabs.push(q));
    await box.waitFor();
    const out = { first: await title(), primary: await main.locator('.primary:visible').allInnerTexts(), below: [] };
    await box.getByLabel(/^Your channel/).fill('nonsense'); await press('Save');
    out.wrong = await box.locator('[role=alert]', { hasText: /./ }).innerText(); noise.splice(0, noise.length, ...noise.filter((x) => !/422.*share\.channel/.test(x))); // the browser writes down that this was refused
    await box.getByLabel(/^Your channel/).fill('youtube.com/@my-channel'); await press('Save');
    await box.locator('strong', { hasText: 'youtube.com/@my-channel' }).waitFor();
    for (const [width, height] of [[1440, 900], [1440, 780], [1280, 720], [1024, 768], [390, 844], [360, 640]]) {
      await p.setViewportSize({ width, height }); await p.evaluate(() => scrollTo(0, 0)); await p.waitForTimeout(150);
      const b = await box.locator('.primary').boundingBox(), low = await p.evaluate(() => { const d = document.querySelector('.dock').getBoundingClientRect(); return d.height ? d.top : innerHeight; });
      if (!b || b.y + b.height > low) out.below.push(`${width} x ${height}: ${b && Math.round(b.y + b.height)} of ${Math.round(low)}`);
      if (process.env.SHOTS) await p.screenshot({ path: `${process.env.SHOTS}/share-${width}-${height}.png` });
    }
    await p.setViewportSize({ width: 1440, height: 900 });
    out.text = await box.locator('details .pre').textContent();
    await press('Share');
    await other(out.first);
    out.second = await title(); out.said = await p.locator('#toasts').innerText(); out.notes = await p.locator('#toasts .toast').count();
    await Promise.all(tabs.map((t) => t.waitForURL(/^https:/)));
    out.tabs = tabs.map((t) => t.url()); out.openers = await Promise.all(tabs.map((t) => t.evaluate(() => String(window.opener))));
    await p.bringToFront();
    out.copied = await p.evaluate(() => navigator.clipboard.readText());
    out.last = await box.locator('.todo > p', { hasText: 'Last shared' }).innerText();
    await shot(p, 'share-next');
    await p.locator('#toasts').getByRole('button', { name: 'Undo' }).last().click();
    await other(out.second); out.back = await title();
    await press('Skip'); await other(out.first); out.skipped = await title();
    await p.locator('#toasts').getByRole('button', { name: 'Undo' }).last().click();
    await other(out.skipped); out.again = await title();
    // one from the strip, and it stays through a reload
    const pick = box.locator('.upnext button').nth(2), third = await pick.locator('.clip').innerText();
    await pick.click(); await other(out.again); await p.reload(); await box.waitFor();
    out.picked = [third, await title()];
    // another network, and a longer time
    await box.getByLabel('Telegram').check(); await box.getByLabel('Facebook').uncheck();
    await press('Week'); await p.waitForFunction(() => location.hash.includes('window=week')); await p.reload(); await box.waitFor();
    out.kept = [await box.locator('.nets input:checked').evaluateAll((l) => l.map((x) => x.parentElement.textContent)), await box.locator('.tabs [aria-pressed=true]').innerText()];
    return out;
  },
  // a browser that lets one page through for each press, as browsers do until somebody allows more
  async share_blocked({ open, shot, noise }) {
    const { chromium } = require('playwright'), strict = await chromium.launch({ channel: 'chromium', ignoreDefaultArgs: ['--disable-popup-blocking'] });
    try {
      const p = await open({ on: strict, width: 1440, height: 900 }), c = p.context(), box = p.locator('#main [data-role=share]'), go = box.locator('.primary'), out = { steps: [] }, seen = [];
      await c.route(/^https:/, (r) => { if (r.request().isNavigationRequest()) seen.push(new URL(r.request().url()).hostname); return r.fulfill({ contentType: 'text/html', body: '<h1>there</h1>' }); });
      await box.waitFor();
      const first = await box.locator('h2').innerText();
      for (let i = 0; i < 4; i++) {
        const says = await go.innerText();
        out.steps.push(says);
        await go.click();
        await p.waitForFunction(([x, y]) => document.querySelector('#main .sharing .primary').innerText !== x || document.querySelector('#main .sharing h2').innerText !== y, [says, first]);
        await p.bringToFront();
        if (i === 0) { out.hint = await box.locator('.because').innerText(); await shot(p, 'share-blocked'); }
        if (i === 1) { await p.reload(); await box.waitFor(); out.kept = [await box.locator('h2').innerText() === first, await box.locator('.net.done').evaluateAll((l) => l.map((x) => x.firstChild.nextSibling.textContent))]; }
      }
      out.next = (await box.locator('h2').innerText()) !== first; out.then = await go.innerText(); out.seen = seen;
      noise.splice(0, noise.length, ...noise.filter((x) => !/blocked/i.test(x))); // the browser writes down that it blocked a window
      return out;
    } finally { await strict.close(); }
  },
  // a network that the app serves itself: connected once, and from then on the same press reaches it, or the best clip goes there alone
  async share_lines({ d, open, go, shot }) {
    const p = await open({ width: 1440, height: 900 }), main = p.locator('#main'), box = main.locator('[data-role=share]'), title = () => box.locator('h2').innerText(), dlg = p.locator('dialog[open]'), tabs = [], out = { found: [] };
    const other = (x) => p.waitForFunction((y) => { const t = document.querySelector('#main .sharing h2'); return t && t.innerText !== y; }, x);
    p.context().on('page', (q) => tabs.push(q));
    await box.waitFor(); await p.evaluate(AXE);
    for (const name of ['X', 'Facebook', 'Threads', 'YouTube']) await box.getByLabel(name, { exact: true }).uncheck();
    await box.getByRole('button', { name: 'Connect a network' }).click();
    await dlg.waitFor();
    out.kinds = await dlg.locator('li button strong').allInnerTexts(); out.found.push(...await judge(p)); await shot(p, 'lines-kinds');
    await dlg.getByRole('button', { name: /^Telegram/ }).click();
    await dlg.getByLabel(/^The key of your bot/).fill(d.key); await dlg.getByLabel(/^Your channel/).fill('@world_clips'); await dlg.getByLabel(/^Your password/).fill(d.phrase);
    out.steps = await dlg.innerText(); out.found.push(...await judge(p)); await shot(p, 'lines-form');
    await dlg.getByRole('button', { name: 'Connect a network' }).click();
    await box.locator('.net', { hasText: 'World Clips' }).waitFor();
    out.how = await box.locator('.todo > p', { hasText: 'at once' }).innerText(); out.title = await title(); out.text = await box.locator('details .pre').textContent();
    await shot(p, 'lines-home');
    await box.getByRole('button', { name: 'Share', exact: true }).click(); await other(out.title);
    const after = await title(); // read before the press: Undo can be quicker than the next question
    await p.locator('#toasts').getByRole('button', { name: 'Undo' }).last().click(); await other(after);
    out.taken = await box.locator('.net.done').count(); out.tabs = tabs.length;
    await box.getByRole('button', { name: 'Share', exact: true }).click(); await other(out.title); out.next = await title();
    await go(p, 'post');
    const book = main.locator('[data-role=shared]').first(), row = main.locator('[data-role=line]');
    out.link = await book.getByRole('link', { name: /World Clips/ }).getAttribute('href', { timeout: 25000 }); out.row = await row.innerText(); out.found.push(...await judge(p)); await shot(p, 'lines-post');
    await row.getByRole('button', { name: /^Change/ }).click();
    await dlg.getByLabel('Every hour, the best of the hour').check(); await dlg.getByLabel(/^Your password/).fill(d.phrase); await dlg.getByRole('button', { name: 'When clips go there', exact: true }).click();
    await row.getByText(/Next at/).waitFor(); out.alone = await row.innerText(); await shot(p, 'lines-alone');
    await go(p, 'home'); await box.waitFor(); out.home = await box.locator('.todo > p', { hasText: 'By itself' }).innerText();
    await p.getByRole('button', { name: /^Pause/ }).first().click();
    await dlg.locator('li', { hasText: 'World Clips' }).getByRole('button', { name: /^Pause/ }).click();
    const bar = p.locator('.under .notice', { hasText: 'World Clips is paused since' }); await bar.waitFor(); out.paused = await bar.innerText();
    out.off = await box.getByLabel(/^World Clips/).isDisabled(); await shot(p, 'lines-paused');
    return out;
  },
  // how far below the edge the one button, the four answers and the line about the app stand, on the screens that people have; the numbers are the room inside a browser window
  async home_fold({ d, open, go, shot }) {
    const p = await open({ width: 1366, height: 633 }), box = p.locator('#main [data-role=share]'), out = { first: {}, then: {}, wide: [], cut: [], earth: {} };
    const SIZES = [[1024, 700], [1280, 600], [1280, 720], [1366, 633], [1440, 790], [1470, 840], [1512, 860], [1920, 960], [2560, 1300], [390, 760]];
    const look = async (into, name) => {
      for (const [w, h] of SIZES) {
        await p.setViewportSize({ width: w, height: h }); await p.evaluate(() => scrollTo(0, 0)); await p.waitForTimeout(150);
        const r = await p.evaluate(() => {
          const y = (q) => document.querySelector(q).getBoundingClientRect(), dock = document.querySelector('nav.dock'), floor = getComputedStyle(dock).display === 'none' ? innerHeight : dock.getBoundingClientRect().top, under = (q) => Math.max(0, Math.round(y(q).bottom - floor));
          return { say: [under('#main .sharing .actions .primary'), under('#main .answers'), under('#main .howitis')], cut: [...document.querySelectorAll('#main .answers .sub')].filter((x) => x.scrollHeight > x.clientHeight + 1).map((x) => x.innerText), over: document.documentElement.scrollWidth - innerWidth, earth: [Math.round(y('#stage').top), Math.round(y('#stage').height)] };
        });
        into[`${w}x${h}`] = r.say; if (r.over > 0) out.wide.push(`${w}: ${r.over}`); out.cut.push(...r.cut.map((t) => `${w}x${h}: ${t}`)); out.earth[`${w}x${h}`] = r.earth;
        if (['1366x633', '1440x790', '1280x600'].includes(`${w}x${h}`)) await shot(p, `fold-${name}-${w}`);
      }
    };
    await box.waitFor(); await p.waitForFunction(() => document.querySelectorAll('#stage .pins a').length > 1);
    if (d.hook) { await box.locator('[data-role=hook]').getByText('First line by').waitFor(); await look(out.then, 'hook'); out.lines = await box.locator('[data-role=hook] .first').evaluate((x) => Math.round(x.getBoundingClientRect().height / parseFloat(getComputedStyle(x).lineHeight))); return out; }
    await look(out.first, 'first');
    await p.setViewportSize({ width: 1366, height: 633 });
    await box.getByLabel(/^Your channel/).fill('youtube.com/@my-channel'); await box.getByRole('button', { name: 'Save' }).click(); await box.getByLabel(/^Your channel/).waitFor({ state: 'detached' });
    await look(out.then, 'then');
    // and once something went out, when the fourth answer has more to say
    await p.context().route(/^https:/, (r) => r.fulfill({ contentType: 'text/html', body: '<h1>there</h1>' }));
    await box.getByRole('button', { name: 'Share', exact: true }).click(); await p.bringToFront(); await p.locator('#main .answers', { hasText: 'this week' }).waitFor();
    out.told = await p.locator('#main .answers .sub').last().innerText(); await look({}, 'shared');
    return out;
  },
  // free, paid, or both: one page says what each position costs, and the choice changes what a press on Share does
  async costs_switch({ d, open, go, shot }) {
    const p = await open({ width: 1366, height: 768 }), main = p.locator('#main'), mode = (n) => main.locator('[data-role=mode]').nth(n), dlg = p.locator('dialog[open]'), out = { found: [] }, way = p.locator('nav.side').getByRole('link', { name: /^Costs/ });
    const now = () => main.locator('[data-role=mode].yes h2').innerText(), money = () => main.locator('[data-role=mode] .price').allInnerTexts();
    await main.locator('[data-role=share]').waitFor(); await p.evaluate(AXE);
    out.menu = [(await way.innerText()).replace(/\s+/g, ' ')]; await way.click(); await mode(0).waitFor();
    out.names = await main.locator('[data-role=mode] h2').allInnerTexts(); out.start = await now(); out.first = await money(); out.free = await mode(0).innerText(); out.paid = await mode(1).innerText(); out.tip = await main.locator('.tip').innerText();
    out.sight = await mode(2).evaluate((x) => x.getBoundingClientRect().bottom <= innerHeight); out.found.push(...await judge(p)); await shot(p, 'costs-free');
    // one network more: now paying can save a press
    await go(p, 'home'); await main.locator('[data-role=share]').getByLabel('LinkedIn', { exact: true }).check(); await go(p, 'money'); await main.locator('[data-role=mode] .price', { hasText: '24.00' }).waitFor();
    out.fourth = await money();
    await main.getByRole('button', { name: 'One clip a day less' }).click(); await main.locator('.pace strong', { hasText: '2' }).waitFor();
    await p.waitForFunction(() => /12\.00/.test(document.querySelectorAll('#main [data-role=mode] .price')[2].innerText)); out.fewer = await money(); out.advice = await main.locator('.tip').innerText();
    await p.reload(); await mode(0).waitFor(); await p.evaluate(AXE); out.kept = await main.locator('.pace strong').innerText();
    // what costs money is not offered while the app stands on Free, and it says where to change that
    await main.getByRole('button', { name: 'Connect a network' }).click(); await dlg.waitFor();
    out.shut = await dlg.locator('li', { hasText: '$0.20' }).innerText(); out.press = await dlg.locator('li button strong').allInnerTexts(); out.found.push(...await judge(p)); await shot(p, 'costs-doors');
    await p.keyboard.press('Escape'); await dlg.waitFor({ state: 'detached' });
    // Both: the limit of the month and the password
    await mode(2).getByRole('button', { name: 'Choose Both' }).click(); await dlg.waitFor(); out.asks = await dlg.innerText(); out.found.push(...await judge(p)); await shot(p, 'costs-limit');
    await dlg.getByLabel(/^The most/).click(); await p.waitForTimeout(100); await p.keyboard.type('5'); out.typed = await dlg.getByLabel(/^The most/).inputValue(); await dlg.getByLabel(/^Your password/).fill(d.phrase); await dlg.getByRole('button', { name: 'Set to Both' }).click(); await dlg.waitFor({ state: 'detached' });
    await main.locator('[data-role=mode].yes h2', { hasText: 'Both' }).waitFor(); out.then = await now(); out.month = await main.locator('[data-role=month]').innerText();
    const t0 = Date.now(); await way.filter({ hasText: 'Both' }).waitFor(); out.lag = Date.now() - t0; out.menu.push((await way.innerText()).replace(/\s+/g, ' ')); // the menu hears of it in a request of its own
    await main.getByRole('button', { name: 'Connect a network' }).click(); await dlg.locator('li', { hasText: '$0.20' }).getByRole('button').click();
    for (const [k, v] of Object.entries(d.keys)) await dlg.locator(`[name="${k}"]`).fill(v);
    await dlg.getByLabel(/^Your password/).fill(d.phrase); out.form = await dlg.innerText(); out.found.push(...await judge(p)); await shot(p, 'costs-x');
    await dlg.getByRole('button', { name: 'Connect a network' }).click(); await dlg.waitFor({ state: 'detached' });
    const row = main.locator('[data-role=cost]'); await row.waitFor(); out.row = await row.innerText(); out.spent = await main.locator('[data-role=month] .meter').getAttribute('aria-label'); await shot(p, 'costs-both');
    await main.getByText('What each part of the app costs').click(); await main.getByText('Income, bills and your time').click(); out.found.push(...await judge(p)); await shot(p, 'costs-all');
    // back to Free with one press: the line rests, and the page of the network is there again
    await mode(0).getByRole('button', { name: 'Choose Free' }).click(); await main.locator('[data-role=mode].yes h2', { hasText: 'Free' }).waitFor(); out.rests = await row.innerText();
    await go(p, 'home'); const box = main.locator('[data-role=share]'); await box.waitFor(); out.nets = [await box.getByLabel(/^X @/).count(), await box.getByLabel('X', { exact: true }).isEnabled()];
    return out;
  },
  // an AI writes the first line: picked once, and from then on the line stands above the button before anything goes out
  async ai_pick({ d, open, go, shot }) {
    const p = await open({ width: 1366, height: 768 }), main = p.locator('#main'), box = main.locator('[data-role=share]'), dlg = p.locator('dialog[open]'), hook = box.locator('[data-role=hook]'), out = { found: [] }, seen = [];
    const title = () => box.locator('h2').innerText(), first = () => box.locator('details .pre').evaluate((x) => x.textContent.split('\n')[0]), foot = () => box.getByRole('button', { name: 'Share', exact: true }).evaluate((x) => Math.round(x.getBoundingClientRect().bottom));
    const other = (x) => p.waitForFunction((y) => { const t = document.querySelector('#main .sharing h2'); return t && t.innerText !== y; }, x), check = async (n) => { out.found.push(...await judge(p)); await shot(p, n); };
    await p.context().route(/^https:/, (r) => { if (r.request().isNavigationRequest()) seen.push(r.request().url()); return r.fulfill({ contentType: 'text/html', body: '<h1>there</h1>' }); });
    await box.waitFor(); await p.evaluate(AXE);
    out.none = await hook.count(); out.offer = await box.locator('.todo > p', { hasText: 'first line' }).innerText();
    await box.getByRole('button', { name: 'Let an AI write it' }).click(); await dlg.waitFor();
    out.list = await dlg.locator('li button strong:visible').allInnerTexts(); out.says = await dlg.innerText(); await check('ai-list');
    for (const s of await dlg.locator('summary').all()) await s.click();
    out.all = await dlg.locator('li button:visible').count(); await check('ai-all');
    await dlg.getByRole('button', { name: /^Claude Opus 5\.6/ }).click();
    await dlg.getByLabel(/^The key from Anthropic/).fill(d.key); out.limit = await dlg.getByLabel(/^The most/).inputValue(); await dlg.getByLabel(/^Your password/).fill(d.phrase);
    out.form = await dlg.innerText(); await check('ai-form');
    await dlg.getByRole('button', { name: 'Let it write' }).click(); await dlg.waitFor({ state: 'detached' });
    await hook.getByText('writes the first line').waitFor(); out.waits = await hook.innerText(); const before = await foot(); await check('ai-waits');
    await hook.getByText('First line by').waitFor(); out.moved = await foot() - before; out.hook = await hook.locator('.first').innerText(); out.text = await first(); await check('ai-home');
    // whoever likes the title better takes it with one press
    await hook.getByRole('button', { name: 'Use the title instead' }).click(); await hook.getByText('First line by').waitFor({ state: 'detached' }); out.plain = [await title(), await first()];
    // the next clip has its line, and it goes out as it stood there
    const a = await title(); await box.getByRole('button', { name: 'Skip', exact: true }).click(); await other(a); await hook.getByText('First line by').waitFor();
    const b = await title(); out.next = await hook.locator('.first').innerText();
    await box.getByRole('button', { name: 'Share', exact: true }).click(); await other(b); await p.bringToFront(); out.sent = seen.filter((u) => u.startsWith('https://x.com/')).map((u) => new URL(u).searchParams.get('text'));
    // the page about costs says who writes and what it took; another model is one press
    await go(p, 'money'); const pen = main.locator('[data-role=pen]'); await pen.waitFor(); out.costs = await pen.innerText(); out.modes = await main.locator('[data-role=mode]').allInnerTexts(); await check('ai-costs');
    await pen.getByRole('button', { name: 'Another model' }).click(); await dlg.waitFor(); out.now = await dlg.locator('[aria-current=true] strong').allInnerTexts(); await dlg.getByRole('button', { name: /^Claude Haiku 5\.5/ }).click();
    await pen.getByText('Claude Haiku 5.5').first().waitFor(); out.asked = await dlg.count();
    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(80); await pen.getByRole('button', { name: 'Another model' }).click(); await dlg.waitFor(); await check('ai-phone'); await p.keyboard.press('Escape');
    await pen.getByRole('button', { name: 'The app itself' }).click(); await pen.getByRole('button', { name: 'Let an AI write it' }).waitFor(); out.end = await pen.innerText();
    return out;
  },
  // a key that the company does not take any more is asked for in the same breath
  async ai_key({ d, open, go }) {
    const p = await open({ at: 'money', width: 1366, height: 768 }), pen = p.locator('#main [data-role=pen]'), dlg = p.locator('dialog[open]'), out = {};
    await pen.getByRole('button', { name: 'Another model' }).click(); await dlg.getByRole('button', { name: /^Claude Haiku 5\.5/ }).click();
    await dlg.getByLabel(/^The key from Anthropic/).waitFor(); out.says = await dlg.locator('[role=alert]').innerText();
    await dlg.getByLabel(/^The key from Anthropic/).fill(d.key); await dlg.getByLabel(/^Your password/).fill(d.phrase); await dlg.getByRole('button', { name: 'Let it write' }).click(); await dlg.waitFor({ state: 'detached' });
    await pen.getByText('Claude Haiku 5.5').first().waitFor(); out.now = await pen.innerText();
    await go(p, 'home'); out.home = await p.locator('#main [data-role=hook]').innerText();
    return out;
  },
  // set to Paid with nothing connected: nothing can go out, so Home says what to do
  async costs_paid({ open, go, shot }) {
    const p = await open({ width: 1366, height: 768 }), box = p.locator('#main [data-role=share]'), out = { found: [] };
    await box.waitFor(); await p.evaluate(AXE);
    out.text = await box.locator('.todo').innerText(); out.go = await box.getByRole('button', { name: 'Share', exact: true }).count(); out.found.push(...await judge(p)); await shot(p, 'costs-paid-home');
    await box.getByRole('link', { name: 'Choose Free or Both' }).click(); await p.locator('#main [data-role=mode]').first().waitFor(); out.at = await p.locator('#main [data-role=mode].yes h2').innerText();
    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(80); out.found.push(...await judge(p)); await shot(p, 'costs-phone');
    return out;
  },
  async share_computer({ open }) {
    const p = await open(), box = p.locator('#main [data-role=share]'), tabs = [];
    p.context().on('page', (q) => tabs.push(q.url()));
    await box.waitFor();
    const first = await box.locator('h2').innerText();
    await box.getByRole('button', { name: 'Share', exact: true }).click();
    await p.waitForFunction((x) => document.querySelector('#main .sharing h2').innerText !== x, first);
    return { tabs, said: await p.locator('#toasts').innerText() };
  },
  /** The answer that was asked for before Undo is on its way for a long time. What stands on the screen is written down. */
  async share_late({ d, open }) {
    const p = await open(), a = d.a, box = p.locator('#main [data-role=share]'), title = () => box.locator('h2').innerText();
    let free, late = 0;
    const held = new Promise((r) => { free = r; });
    await box.waitFor();
    const first = await title();
    await p.route(/\/share\?/, async (r) => {
      const other = new URL(r.request().url()).searchParams.get('clip') !== a, got = await r.fetch();
      if (other) { late += 1; await held; }
      await r.fulfill({ response: got });
    });
    const at = (x) => p.waitForFunction((y) => document.querySelector('#main .sharing h2').innerText === y, x);
    await box.getByRole('button', { name: 'Skip' }).click();
    await p.waitForFunction((x) => document.querySelector('#main .sharing h2').innerText !== x, first);
    while (!late) await p.waitForTimeout(50);
    await p.evaluate(() => { const t = () => document.querySelector('#main .sharing h2')?.innerText; window.seen = [t()]; new MutationObserver(() => { if (t() !== window.seen.at(-1)) window.seen.push(t()); }).observe(document.querySelector('#main'), { childList: true, subtree: true, characterData: true }); });
    await p.locator('#toasts').getByRole('button', { name: 'Undo' }).last().click();
    await at(first);
    const answered = p.waitForResponse((r) => r.url().includes(`clip=${a}`));
    free(); await answered; await p.waitForTimeout(300);
    return { seen: await p.evaluate(() => window.seen) };
  },
  /** Two ticks taken away one after the other, while every answer about the page is slow. What is ticked at any moment is written down. */
  async share_ticks({ open }) {
    const p = await open(), box = p.locator('#main [data-role=share]'), out = {};
    let slow = false, free;
    const held = new Promise((r) => { free = r; });
    await box.waitFor();
    await p.route(/\/share\?/, async (r) => { const got = await r.fetch(); if (slow) await held; await r.fulfill({ response: got }); });
    await p.evaluate(() => { const t = () => [...document.querySelectorAll('#main .nets input:checked')].map((x) => x.parentElement.textContent).join(' '); window.seen = [t()]; const f = () => { if (t() !== window.seen.at(-1)) window.seen.push(t()); requestAnimationFrame(f); }; f(); });
    slow = true;
    for (const n of ['X', 'Facebook']) { const saved = p.waitForResponse((r) => r.url().includes('share.to')); await box.getByLabel(n, { exact: true }).click(); await saved; await p.waitForTimeout(250); }
    free(); await p.waitForTimeout(700);
    out.seen = await p.evaluate(() => window.seen);
    await p.reload(); await box.waitFor(); out.kept = await box.locator('.nets input:checked').evaluateAll((l) => l.map((x) => x.parentElement.textContent).join(' '));
    return out;
  },
  async share_play({ open, shot }) {
    const p = await open({ width: 1440, height: 900 }), box = p.locator('#main [data-role=share]'), asked = [], out = {};
    await p.context().route(/^https:/, (r) => { asked.push([r.request().url(), r.request().headers().referer || '']); return r.fulfill({ contentType: 'text/html', body: '<h1>player</h1>' }); });
    await box.waitFor(); await p.waitForTimeout(200);
    out.before = asked.length;
    await box.getByRole('button', { name: /^Watch/ }).click();
    const f = box.locator('iframe');
    await f.waitFor();
    out.frame = await f.evaluate((x) => [x.title === document.querySelector('#main .sharing h2').innerText.trim(), x.allow.includes('autoplay'), x === document.activeElement]);
    await p.evaluate(async () => { (await import('/js/store.js')).store.tell('acted'); }); await p.waitForTimeout(400);
    out.once = asked.length;
    const first = await box.locator('h2').innerText();
    await shot(p, 'share-play');
    await box.getByRole('button', { name: 'Skip' }).click();
    await p.waitForFunction((x) => document.querySelector('#main .sharing h2').innerText !== x, first);
    await p.waitForTimeout(300);
    out.on = [await f.count(), asked.length]; out.asked = asked;
    return out;
  },
  async share_ends({ open }) {
    const p = await open(), main = p.locator('#main'), out = {};
    await main.locator('[data-role=share]').getByRole('button', { name: 'Skip' }).click();
    await main.locator('[data-role=through]').waitFor();
    out.through = await main.locator('[data-role=through]').innerText();
    await main.getByRole('button', { name: 'Show the week' }).click();
    await main.locator('[data-role=share]').waitFor();
    await p.getByRole('button', { name: 'Stop all publishing' }).click();
    await main.locator('.sharing .primary[aria-disabled=true]').waitFor();
    out.stopped = await main.locator('[data-role=share]').innerText();
    return out;
  },
  async share_book({ open, go, shot }) {
    const p = await open({ at: 'post' }), main = p.locator('#main'), row = main.locator('[data-role=shared]'), box = main.locator('[data-role=share]'), learned = main.locator('[data-role=learned]'), out = {};
    await row.first().waitFor();
    out.line = await row.first().innerText(); out.learned = await learned.innerText();
    await shot(p, 'post-shared');
    await row.first().getByRole('link', { name: /^More networks/ }).click();
    await box.locator('.net.done').first().waitFor();
    out.title = await box.locator('h2').innerText(); out.done = await box.locator('.net.done').evaluateAll((l) => l.map((x) => x.firstChild.nextSibling.textContent)); out.go = await box.locator('.primary').innerText();
    await go(p, 'post');
    await learned.getByRole('button', { name: 'Switch it off' }).click();
    await learned.getByText('switched off').waitFor(); out.off = await learned.innerText();
    await row.first().getByRole('button', { name: /^It did not go out/ }).click();
    await row.first().waitFor({ state: 'detached' });
    out.gone = await row.count();
    await go(p, 'home'); await box.waitFor(); out.first = await box.locator('h2').innerText();
    return out;
  },
  async share_counts({ open }) {
    const p = await open({ at: 'post' }), book = p.locator('#main section', { has: p.getByRole('heading', { name: 'What went out' }) });
    await book.waitFor();
    return { says: await book.locator('p.sub').first().innerText() };
  },
  async share_early({ open, shot }) {
    const p = await open({ width: 1440, height: 900 }), main = p.locator('#main');
    await main.locator('[data-role=looking] h2').waitFor();
    const out = { early: await main.locator('[data-role=looking]').innerText() };
    await shot(p, 'home-early');
    await p.evaluate(async () => { const n = await import('/js/net.js'); await n.call('POST', n.ws('do/viral.now'), {}); });
    await main.locator('[data-role=share]').waitFor({ timeout: 20000 });
    out.then = await main.locator('.primary:visible').allInnerTexts();
    return out;
  },
  // the eye: every label leads to its list, none covers another, whichever way the Earth is turned
  async home_world({ open, shot }) {
    const wrong = [], seen = {}, out = {};
    for (const [flat, width, height] of [['0', 1440, 900], ['0', 1280, 720], ['0', 1024, 768], ['0', 390, 844], ['1', 1440, 900], ['1', 1024, 768], ['1', 390, 844]]) {
      const name = `${flat === '1' ? 'map' : 'globe'} ${width}`, p = await open({ width, height });
      await p.evaluate((x) => localStorage.setItem('attn:flat', x), flat); await p.reload();
      await p.waitForFunction(() => document.querySelectorAll('#stage .pins a').length > 1 && [...document.querySelectorAll('#stage img')].every((x) => x.complete));
      const look = () => p.evaluate(() => {
        const s = document.querySelector('.eye').getBoundingClientRect(), l = [...document.querySelectorAll('#stage .pins > *, .eyebar > *')].filter((x) => x.getClientRects().length).map((x) => [x.textContent.slice(0, 24), x.getBoundingClientRect()]), bad = [];
        for (const [i, [t, a]] of l.entries()) {
          if (a.left < s.left - 1 || a.right > s.right + 1 || a.top < s.top - 1 || a.bottom > s.bottom + 1) bad.push(`${t} leaves the picture`);
          for (const [u, b] of l.slice(i + 1)) if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) bad.push(`${t} lies on ${u}`);
        }
        return bad;
      });
      for (let i = 0; i < 7; i++) {
        await p.waitForTimeout(120);
        wrong.push(...(await look()).map((x) => `${name}, turn ${i}: ${x}`));
        if (i === 0 && process.env.SHOTS) await p.screenshot({ path: `${process.env.SHOTS}/eye-${name.replace(' ', '-')}.png` });
        await p.getByRole('button', { name: 'Turn right' }).click();
      }
      seen[name] = await p.locator('#stage .pins a').evaluateAll((q) => q.map((a) => [new URLSearchParams(a.getAttribute('href').split('?')[1]).get('lang'), a.querySelector('strong').textContent]));
      if (name === 'globe 1440') {
        out.still = await p.evaluate(() => document.getAnimations().filter((a) => a.playState === 'running').length);
        for (const la of ['ko', 'en']) { // the place that is in front, and the one on the far side
          const l = p.locator(`#stage .pins a[href*="lang=${la}"]`), says = await l.innerText(), film = await l.locator('strong').innerText();
          await l.click();
          await p.waitForFunction((x) => document.querySelector('#main .sharing h2')?.textContent === x, film);
          await p.waitForFunction((x) => document.querySelector('#stage .pins a.yes')?.href.includes(`lang=${x}`), la);
          await p.waitForTimeout(150);
          (out.places ||= []).push({ says, lang: await p.locator('#main .sharing h2').getAttribute('lang'), pick: await p.locator('#main select[name=lang]').inputValue(), marked: await p.locator('#stage .pins a[aria-current=true]').count(), front: await p.locator('#stage .pins a.yes:not(.far)').count(), others: await p.locator('#stage .pins a').count() });
        }
        out.at = await p.evaluate(() => location.hash.split('&')[0]);
      }
      await p.close();
    }
    return { ...out, wrong, seen };
  },
  // five labels beside the Earth: all of them stand between the lids, however the Earth is turned, and the outline of the eye does not jump about meanwhile
  async home_lids({ open, shot }) {
    const p = await open({ width: 1366, height: 690 }), out = { wrong: [], labels: 0 };
    const ink = async (clip) => p.evaluate(async (b) => { // how much of this strip of the screen is dark
      const i = await createImageBitmap(new Blob([Uint8Array.from(atob(b), (x) => x.charCodeAt(0))])), c = new OffscreenCanvas(i.width, i.height).getContext('2d'); c.drawImage(i, 0, 0);
      const d = c.getImageData(0, 0, i.width, i.height).data; let n = 0; for (let k = 0; k < d.length; k += 4) n += d[k] + d[k + 1] + d[k + 2] < 330; return n / (d.length / 4);
    }, (await p.screenshot({ clip })).toString('base64'));
    await p.waitForFunction(() => document.querySelectorAll('#stage .pins a').length === 5); out.labels = await p.locator('#stage .pins a').count();
    for (const [w, h] of [[1024, 700], [1180, 720], [1280, 720], [1280, 800], [1366, 690], [1440, 790], [1512, 860], [1920, 960], [2560, 1300]]) {
      await p.setViewportSize({ width: w, height: h }); await p.waitForTimeout(150);
      if (await p.locator('#stage.list').count()) continue; // too narrow for labels at the side: they stand in a list below
      const lids = [];
      for (let i = 0; i < 5; i++) {
        const r = await p.evaluate(() => {
          const s = document.querySelector('.lids'), at = s.getBoundingClientRect(), white = s.querySelector('.white'), bad = [];
          for (const a of document.querySelectorAll('#stage .pins a')) {
            const b = a.getBoundingClientRect(), far = [[b.left - 3, b.top - 3], [b.right + 3, b.top - 3], [b.left - 3, b.bottom + 3], [b.right + 3, b.bottom + 3]].filter(([x, y]) => { const q = s.createSVGPoint(); q.x = x - at.left; q.y = y - at.top; return !white.isPointInFill(q); });
            if (far.length) bad.push(`${a.querySelector('.city').textContent.trim()} ${far.length} corners outside`);
          }
          const text = (q) => { const r = document.createRange(); r.selectNodeContents(q); return r.getBoundingClientRect(); }, dark = [white, ...s.querySelectorAll('.lid')];
          for (const [name, b] of [...[...document.querySelectorAll('.eyebar h2, .eyebar .sub')].map((q) => [q.textContent, text(q)]), ...[...document.querySelectorAll('.eyebar button')].map((q) => [q.textContent || q.title, q.getBoundingClientRect()])]) {
            const on = [[b.left, b.top], [b.right, b.top], [b.left, b.bottom], [b.right, b.bottom]].some(([x, y]) => { const q = s.createSVGPoint(); q.x = x - at.left; q.y = y - at.top; return dark.some((d) => d.isPointInFill(q)); });
            if (on) bad.push(`the outline runs through "${name}"`);
          }
          return { bad, d: white.getAttribute('d') };
        });
        out.wrong.push(...r.bad.map((x) => `${w}x${h}, turn ${i}: ${x}`)); lids.push(r.d);
        if (i === 0) {
          await shot(p, `lids-${w}x${h}`);
          const a = await p.locator('#stage .pins a.yes').boundingBox(), row = (y) => ink({ x: a.x + 8, y, width: a.width - 16, height: 1 }), frame = [await row(Math.round(a.y) - 6), await row(Math.round(a.y + a.height) + 5)];
          if (frame.some((k) => k < 0.95)) out.wrong.push(`${w}x${h}: the frame of the chosen label is covered, ${frame.map((k) => k.toFixed(2)).join(' and ')} of it is there`);
          if (h <= 800) out.wrong.push(...(await p.evaluate(() => [...document.querySelectorAll('#stage .pins strong, #main .answers strong')].filter((x) => x.scrollHeight > x.clientHeight * 1.5).map((x) => `${x.lang || 'en'}: a hidden second line shows its tips`))).map((x) => `${w}x${h}, ${x}`));
        }
        await p.getByRole('button', { name: 'Turn right' }).click(); await p.waitForTimeout(120);
      }
      if (new Set(lids).size > 1) out.wrong.push(`${w}x${h}: the outline changes while the Earth turns`);
    }
    return out;
  },
  // the globe opens into the flat map and closes again: one picture, never two
  async home_unroll({ open, must, shot }) {
    const PLACE = { en: [38.9, -77.04], ko: [37.57, 126.98], ja: [35.68, 139.69] }, out = {}, stage = '#stage[data-kind]';
    const dots = (p) => p.evaluate(() => [...document.querySelector('.leads .dots').getAttribute('d').matchAll(/M(-?[\d.]+) (-?[\d.]+)a/g)].map((m) => [Number(m[1]) + 4, Number(m[2])]));
    const still = async (p) => { const c = p.locator('#stage canvas'), a = await c.screenshot(); await p.waitForTimeout(250); return a.equals(await c.screenshot()); };
    const shown = (p, yes) => p.waitForFunction((x) => getComputedStyle(document.querySelector('#stage .pins')).opacity === (x ? '1' : '0'), yes);
    const p = await open({ width: 1440, height: 900, reducedMotion: 'no-preference' });
    await p.waitForSelector(stage); await p.waitForFunction(() => document.querySelectorAll('.pin.hot').length === 3); await p.waitForTimeout(1100);
    await p.evaluate(() => { document.querySelector('#stage canvas').dataset.mark = 'same'; });
    await p.click('button:text-is("Map")');
    await shown(p, false); await p.waitForTimeout(260); await shot(p, 'unroll-half');
    await shown(p, true); await p.waitForTimeout(400);
    const at = await dots(p), order = Object.entries(PLACE).sort((a, b) => a[1][1] - b[1][1]);
    out.kept = await p.evaluate(() => [document.querySelector('#stage canvas').dataset.mark, document.querySelector('#stage').dataset.kind, document.querySelector('.eyebar button[aria-pressed=true]').textContent]);
    // every place stands where a flat map puts it: one number of pixels for one degree, to the side and upwards
    const [t, s, w] = await p.evaluate(() => { const ls = [...document.querySelectorAll('.pin.hot')].map((x) => x.href.match(/lang=(..)/)[1]); return ['ja', 'ko', 'en'].map((l) => ls.indexOf(l)); }), side = at[t][0] > at[w][0] ? 216.73 : -143.27, k = (at[t][0] - at[w][0]) / side;
    out.k = k; out.off = [at[s][0] - (at[t][0] - 12.71 * k), at[s][1] - (at[t][1] - 1.89 * k), at[w][1] - (at[t][1] - 3.22 * k)].map((x) => Math.round(x * 10) / 10);
    out.still = await still(p); await shot(p, 'unroll-map');
    await p.click('button:text-is("Globe")');
    await shown(p, false); await shown(p, true); await p.waitForTimeout(400);
    out.back = [await p.locator('#stage').getAttribute('data-kind'), await p.evaluate(() => document.querySelector('#stage canvas').dataset.mark), await still(p)];
    // who asks for less motion gets the other picture at once
    const q = await open({ width: 1280, height: 800 });
    await q.waitForFunction(() => document.querySelectorAll('.pin.hot').length === 3); await q.waitForTimeout(300);
    out.quick = await q.evaluate(async () => { const seen = new Set(), pins = document.querySelector('#stage .pins'); [...document.querySelectorAll('.eyebar button')].find((x) => x.textContent === 'Map').click(); for (let i = 0; i < 12; i++) { await new Promise(requestAnimationFrame); seen.add(getComputedStyle(pins).opacity); } return [document.querySelector('#stage').dataset.kind, [...seen]]; });
    // a computer that cannot draw the globe shows the flat map, and offers nothing that it cannot do
    const r = await open({ width: 1280, height: 800 });
    await r.addInitScript(() => { const g = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (kind, ...a) { return kind === 'webgl2' ? null : g.call(this, kind, ...a); }; });
    await r.evaluate(() => localStorage.setItem('attn:flat', '0')); await r.reload();
    await r.waitForFunction(() => document.querySelectorAll('.pin.hot').length === 3);
    out.plain = [await r.locator('#stage').getAttribute('data-kind'), await r.locator('.eyebar button:text-is("Globe")').count(), await r.locator('.eyebar button[aria-label="Turn left"]').count()];
    await shot(r, 'unroll-plain');
    return out;
  },

  // five things in the menu, everything else behind one word
  async menu_five({ open, go, shot }) {
    const p = await open(), side = p.locator('nav.side'), more = side.getByRole('button', { name: /^More/ });
    const seen = () => side.locator('a:visible').evaluateAll((l) => l.map((a) => a.querySelector('span').textContent)), n = (x) => x.locator('.n').textContent(), at = () => side.locator('a[aria-current=page] span').first().textContent();
    const press = async (yes) => { await more.click(); await p.waitForFunction((x) => document.querySelector('nav.side .more').getAttribute('aria-expanded') === x, String(yes)); };
    const first = await seen(), out = { first, post: await n(side.locator('a', { hasText: 'Post' })), more: await n(more) };
    await shot(p, 'menu-shut');
    await press(true);
    out.all = await seen(); out.heads = await side.locator('h2:visible').allInnerTexts();
    out.pages = await p.evaluate(async () => Object.values((await import('/js/shell.js')).PAGES).filter((x) => x.group).length);
    await shot(p, 'menu-open');
    await p.reload(); await side.waitFor(); out.kept = await seen();
    await press(false); out.shut = await seen();
    await go(p, 'sources'); out.inside = await seen(); out.at = await at();
    await press(false); await p.evaluate(async () => (await import('/js/store.js')).store.tell('line')); await p.waitForTimeout(80); out.closed = await seen();
    await go(p, 'rights'); out.other = await seen(); out.at2 = await at();
    await go(p, 'home'); out.home = await seen();
    return out;
  },
  async menu_phone({ open, go, shot }) {
    const p = await open({ width: 390, height: 844, hasTouch: true, isMobile: true }), side = p.locator('nav.side'), dock = p.locator('.dock'), more = dock.getByRole('button', { name: /^More/ }), wrong = [];
    const words = (l) => l.evaluateAll((q) => q.filter((x) => x.getClientRects().length).map((x) => [...x.querySelectorAll('span:not(.sr, .wide)')].filter((s) => !s.parentElement.closest('span') && s.getClientRects().length).map((s) => s.textContent).join('')));
    const fits = async (name) => (await p.evaluate(() => {
      const w = innerWidth, out = document.documentElement.scrollWidth > w ? ['the page is wider than the screen'] : [], b = [...document.querySelectorAll('.top > *, .top .halt > *, .dock > *')].filter((x) => x.getClientRects().length && !x.matches('.halt')).map((x) => [x.innerText.trim() || x.className || x.tagName, x.getBoundingClientRect()]);
      for (const [i, [t, a]] of b.entries()) {
        if (a.left < 0 || a.right > w + .5) out.push(`${t} leaves the screen`);
        for (const [u, c] of b.slice(i + 1)) if (a.left < c.right - .5 && c.left < a.right - .5 && a.top < c.bottom - .5 && c.top < a.bottom - .5) out.push(`${t} lies on ${u}`);
      }
      return out;
    })).map((x) => `${name}: ${x}`);
    const out = { tabs: await dock.locator('a, button').evaluateAll((l) => l.map((x) => x.querySelector('span').textContent + (x.querySelector('.n')?.textContent || ''))), top: await words(p.locator('.top button')) };
    await p.getByRole('button', { name: 'Pause a channel' }).waitFor(); await p.getByRole('button', { name: 'Stop all publishing' }).waitFor();
    for (const w of [390, 360, 320]) { await p.setViewportSize({ width: w, height: 700 }); await p.waitForTimeout(60); wrong.push(...await fits(w)); await shot(p, `phone-${w}`); }
    await p.setViewportSize({ width: 390, height: 844 });
    await more.click();
    await p.waitForFunction(() => document.querySelector('nav.side').contains(document.activeElement));
    out.inside = await words(side.locator('a, button'));
    out.twice = out.inside.filter((x) => ['Home', 'Viral', 'Post'].includes(x)).length;
    out.pages = await p.evaluate(async () => Object.values((await import('/js/shell.js')).PAGES).filter((x) => x.group).length);
    out.free = await p.evaluate(() => { const b = document.querySelector('.halt .stop').getBoundingClientRect(); return !!document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2)?.closest('.halt .stop'); });
    await shot(p, 'phone-more');
    await side.getByRole('link', { name: 'Sources' }).click();
    await p.waitForFunction(() => document.querySelector('#main').dataset.at === '#/sources' && document.querySelector('#main h1'));
    out.page = await p.locator('#main h1').innerText(); out.shut = await side.locator('a:visible').count(); out.now = await more.getAttribute('aria-current');
    await more.click(); await side.locator('a:visible').first().waitFor(); await p.keyboard.press('Escape'); await side.waitFor({ state: 'hidden' });
    out.escaped = await side.locator('a:visible').count(); out.back = await p.evaluate(() => document.activeElement.querySelector('span')?.textContent);
    // the other workspace is chosen in the menu, and the mark for practice stands in the top bar
    await more.click();
    await side.getByLabel('Workspace').selectOption({ label: 'Try it (practice)' });
    await p.locator('.top .tag').waitFor(); out.tag = await p.locator('.top .tag').innerText();
    for (const w of [390, 360, 320]) { await p.setViewportSize({ width: w, height: 700 }); await p.waitForTimeout(60); wrong.push(...await fits(`practice ${w}`)); }
    await shot(p, 'phone-practice');
    await go(p, 'clips');
    await more.click(); await side.locator('a:visible').first().waitFor();
    await p.getByRole('button', { name: 'Stop all publishing' }).click();
    await p.locator('.under', { hasText: 'is stopped' }).waitFor();
    out.stopped = await p.locator('.under .big').innerText();
    if (await side.locator('a:visible').count()) wrong.push('the menu hides the answer to Stop');
    return { ...out, wrong };
  },
  async post({ d, open, must, shot }) {
    const p = await open({ at: 'post', permissions: ['clipboard-read', 'clipboard-write'] }), main = p.locator('#main'), box = main.locator('[data-role=posting]'), films = [], steps = [];
    await p.context().route(/^https:/, (r) => r.fulfill({ contentType: 'text/html', body: '<h1>Upload</h1>' }));
    p.on('download', (x) => films.push(x.suggestedFilename()));
    await box.waitFor();
    const first = await box.locator('h2').innerText(), chips = await box.locator('fieldset label').allInnerTexts();
    await box.getByRole('button', { name: /^Watch/ }).click();
    await box.locator('video').waitFor();
    await p.waitForTimeout(300);
    await shot(p, 'post');
    for (const name of ['Post on TikTok', 'Yes, next: Instagram', 'Yes, next: YouTube', 'Yes, next: Facebook']) {
      const popup = p.waitForEvent('popup');
      await box.getByRole('link', { name }).click();
      const t = await popup;
      await t.waitForLoadState();
      const at = t.url();
      await t.close();
      await p.bringToFront();
      await box.locator('h3', { hasText: `Is it up on ${name.split(' ').pop()}?` }).waitFor();
      steps.push({ at, text: await p.evaluate(() => navigator.clipboard.readText()), says: await box.locator('[role=status]').innerText() });
      if (steps.length === 1) await shot(p, 'post-asks');
    }
    await box.getByRole('button', { name: 'Yes, done' }).click();
    const said = await p.locator('.toast').last().innerText();
    await p.waitForFunction((x) => { const t = document.querySelector('[data-role=posting] h2'); return t && t.textContent !== x; }, first);
    const next = await box.locator('h2').innerText(), out = await main.locator('[data-role=posted]').allInnerTexts();
    await shot(p, 'post-next');
    // the second film is not wanted, and comes back with one press
    await box.getByRole('button', { name: 'Skip' }).click();
    await main.getByText('Nothing waits for you').waitFor();
    await shot(p, 'post-empty');
    await p.locator('.toast', { hasText: 'Thrown away' }).getByRole('button', { name: 'Undo' }).click();
    await box.waitFor();
    return { first, chips, steps, films, said, next, out };
  },

  // a person who posts on two networks only says so once; one clip may leave out a network without changing that
  async post_chips({ d, open, must, shot }) {
    const p = await open({ at: 'post', permissions: ['clipboard-read', 'clipboard-write'] }), box = p.locator('#main [data-role=posting]'), chip = (n) => box.getByRole('checkbox', { name: n });
    await p.context().route(/^https:/, (r) => r.fulfill({ contentType: 'text/html', body: 'x' }));
    await chip('YouTube').uncheck();
    await chip('Facebook').uncheck();
    await box.getByRole('link', { name: 'Post on TikTok' }).click();
    await box.getByRole('button', { name: 'Leave out TikTok' }).click();
    await box.getByRole('link', { name: 'Post on Instagram' }).waitFor();
    const left = await chip('TikTok').isChecked();
    await box.getByRole('link', { name: 'Post on Instagram' }).click();
    await box.getByRole('button', { name: 'Yes, done' }).click();
    await p.locator('.toast', { hasText: 'It is up on Instagram.' }).waitFor();
    await p.reload();
    await box.getByRole('link', { name: 'Post on TikTok' }).waitFor();
    return { left, after: await box.getByRole('checkbox').evaluateAll((l) => l.map((x) => x.checked)) };
  },

  // a connected channel needs no tab and no last button: one press, or the reason why not
  async post_auto({ open, shot }) {
    const p = await open({ at: 'post' }), box = p.locator('#main [data-role=posting]');
    for (const n of ['TikTok', 'Instagram', 'Facebook']) await box.getByRole('checkbox', { name: n }).uncheck();
    const b = box.getByRole('button', { name: 'Post on My channel' }), tabs = p.context().pages().length;
    await b.click();
    await p.waitForFunction(() => document.querySelector('.posting [role=alert] .reasons, .toast'));
    await shot(p, 'post-auto');
    const said = await p.locator('.toast').count() ? await p.locator('.toast').last().innerText() : '', refused = await box.locator('[role=alert]').innerText();
    return { said, refused, opened: p.context().pages().length - tabs };
  },

  // the people in the clip speak a language: somebody has to understand it before the first yes
  async post_reader({ open, shot }) {
    const p = await open({ at: 'post' }), box = p.locator('#main [data-role=posting]');
    await box.getByText('Do you understand Korean?').waitFor();
    const early = await box.getByRole('link', { name: /^Post on/ }).count();
    await shot(p, 'post-reader');
    await box.getByRole('button', { name: 'Yes, I do' }).click();
    await box.getByRole('link', { name: 'Post on TikTok' }).waitFor();
    return { early };
  },

  // a stop: the button says why it does nothing, and what to press against it
  async post_stopped({ d, open, shot }) {
    const p = await open({ at: 'post' }), box = p.locator('#main [data-role=posting]');
    await box.getByRole('link', { name: 'Post on TikTok' }).waitFor();
    await p.locator('.halt button.stop').click();
    await box.getByRole('button', { name: 'Post on TikTok' }).waitFor();
    const off = await box.getByRole('button', { name: 'Post on TikTok' }).getAttribute('aria-disabled'), why = await box.locator('.reasons').innerText();
    await shot(p, 'post-stopped');
    await box.getByRole('button', { name: /^Resume/ }).click();
    await p.locator('dialog[open] input[type=password]').fill(d.phrase);
    await p.locator('dialog[open] button[type=submit]').click();
    await box.getByRole('link', { name: 'Post on TikTok' }).waitFor();
    return { off, why };
  },

  // what is left from earlier: a question without an answer, a post that has to come down, and the address of a post
  async post_lists({ open, must, shot }) {
    const p = await open({ at: 'post' }), main = p.locator('#main'), asked = main.locator('[data-role=asked]'), down = main.locator('[data-role=down]'), out = main.locator('[data-role=posted]');
    await asked.first().waitFor();
    await shot(p, 'post-lists');
    const first = { asked: await asked.allInnerTexts(), down: await down.allInnerTexts() };
    await asked.first().getByRole('button', { name: /^Yes, it is up/ }).click();
    await asked.first().waitFor({ state: 'detached' });
    await down.first().getByRole('button', { name: /^It is gone/ }).click();
    await down.first().waitFor({ state: 'detached' });
    const own = out.filter({ hasText: 'TikTok,' });
    await own.getByRole('button', { name: /^Add the link/ }).click();
    await p.locator('dialog[open] input[name=link]').fill('https://www.youtube.com/watch?v=1');
    await p.locator('dialog[open] button[type=submit]').click();
    const wrong = await p.locator('dialog[open] [role=alert]', { hasText: /\S/ }).innerText();
    await p.locator('dialog[open] input[name=link]').fill('https://www.tiktok.com/@me/video/7301');
    await p.locator('dialog[open] button[type=submit]').click();
    await own.getByRole('link', { name: /^Open/ }).waitFor();
    return { first, wrong, link: await own.getByRole('link', { name: /^Open/ }).getAttribute('href') };
  },

  // the page as axe and the rules of the house see it, before and after the first press
  async post_seen({ d, open, shot }) {
    const p = await open({ ...d.look, at: 'post' }), box = p.locator('#main [data-role=posting]');
    await p.context().route(/^https:/, (r) => r.fulfill({ contentType: 'text/html', body: 'x' }));
    await box.waitFor();
    await p.waitForFunction(() => [...document.querySelectorAll('#main img')].every((x) => x.complete));
    await p.evaluate(AXE);
    const found = await judge(p);
    await shot(p, `post-${d.look.name}`);
    await box.getByRole('link', { name: /^Post on/ }).click();
    await box.locator('h3', { hasText: 'Is it up on' }).waitFor();
    found.push(...await judge(p));
    await shot(p, `post-asks-${d.look.name}`);
    return { found };
  },

  // what goes viral and what is free: one press makes clips, a look first where it is needed, hidden and back, and a choice that survives a reload
  async viral({ d, open, go, must, shot }) {
    const p = await open({ at: 'viral' }), main = p.locator('#main'), box = p.locator('dialog[open]'), free = main.locator('[data-role=free]'), lead = main.locator('[data-role=viral]'), on = main.locator('.tabs [aria-pressed=true]');
    await free.first().waitFor();
    await p.waitForFunction(() => [...document.querySelectorAll('#main [data-role] img')].slice(0, 3).every((x) => x.complete && x.naturalWidth > 0));
    await shot(p, 'viral');
    const first = { free: await free.count(), lead: await lead.count(), tab: await on.innerText(), top: await lead.first().innerText(), card: await free.filter({ hasText: 'Colpidium' }).innerText() };
    const c = free.filter({ hasText: 'Colpidium' });
    await c.getByRole('button', { name: /^Post the video itself/ }).click();
    await c.getByRole('link', { name: /^See the 2 clips/ }).waitFor({ timeout: 15000 });
    must((await p.evaluate(() => location.hash)) === '#/viral', 'one press led away from the list');
    await shot(p, 'viral-clipped');
    await c.getByRole('link', { name: /^See the 2 clips/ }).click();
    await main.locator('[data-role=clip]').first().waitFor();
    const only = { at: await p.evaluate(() => location.hash), films: await main.locator('.recording').count(), credit: '' };
    await main.getByRole('button', { name: 'About this recording' }).click();
    only.credit = await box.innerText();
    await p.keyboard.press('Escape');
    await go(p, 'viral');
    // somebody else is named in this one: look first
    await free.first().waitFor();
    if (await main.getByRole('button', { name: /^Show all/ }).count()) await main.getByRole('button', { name: /^Show all/ }).click();
    const look = free.filter({ hasText: 'Dragon' });
    await look.getByRole('button', { name: /^Look first/ }).click();
    await shot(p, 'viral-look-first');
    await box.locator('button[type=submit]').click();
    const held = await box.locator('input[name=sure]:invalid').count();
    await box.locator('input[name=sure]').check();
    await box.locator('button[type=submit]').click();
    await look.getByRole('link', { name: /^See the 2 clips/ }).waitFor({ timeout: 15000 });
    // hidden, and back
    const storm = lead.filter({ hasText: 'Storms are lighting' });
    await storm.getByRole('button', { name: /^Hide/ }).click();
    await storm.waitFor({ state: 'detached' });
    await p.locator('.toast', { hasText: 'Hidden' }).getByRole('button', { name: 'Undo' }).click();
    await storm.waitFor();
    // the grave ones are counted, and one press away
    const calm = await lead.count(), said = await main.getByText('left out').innerText();
    await main.getByRole('button', { name: 'Show them' }).click();
    await p.waitForFunction((n) => document.querySelectorAll('[data-role=viral]').length > n, calm);
    const all = await lead.count();
    // a choice stays after a reload
    await main.getByRole('button', { name: 'Month', exact: true }).click();
    await main.locator('select[name=lang]').selectOption('ja');
    await p.waitForFunction(() => { const l = [...document.querySelectorAll('[data-role=viral] h3 a')]; return l.length > 0 && l.every((a) => a.closest('h3').lang === 'ja'); });
    const at = await p.evaluate(() => location.hash);
    await p.reload();
    await lead.first().waitFor();
    return { first, only, held, said, calm, all, at, after: { tab: await on.innerText(), lang: await main.locator('select[name=lang]').inputValue(), n: await lead.count() } };
  },

  // the page as it stands after a real reading, judged by axe in three looks
  async viral_seen({ d, open, must, shot }) {
    const p = await open({ ...d.look, at: 'viral' });
    await p.locator('#main [data-role=free]').first().waitFor();
    await p.evaluate(AXE);
    const found = await judge(p);
    await shot(p, `viral-${d.look.name}`);
    await p.locator('#main [data-role=viral]').first().getByRole('button', { name: /^More/ }).click();
    await p.locator('dialog[open]').waitFor();
    found.push(...await judge(p));
    await shot(p, `viral-use-${d.look.name}`);
    return { found };
  },

  // a clip of somebody else: the ways that are fine, a ready message, and the file when there is one
  async viral_use({ d, open, go, must, shot }) {
    const p = await open({ at: 'viral', permissions: ['clipboard-read', 'clipboard-write'] }), main = p.locator('#main'), box = p.locator('dialog[open]'), ufo = main.locator('[data-role=viral]', { hasText: 'UFO' });
    await ufo.getByRole('link', { name: /^Share/ }).click();
    await main.locator('[data-role=share] h2', { hasText: 'UFO' }).waitFor();
    const share = 'UFO', there = await p.evaluate(() => location.hash.startsWith('#/home?clip='));
    await go(p, 'viral');
    await ufo.getByRole('button', { name: /^More/ }).click();
    const ways = await box.locator('h3').allInnerTexts(), lead = await box.innerText();
    await box.getByRole('button', { name: 'See the message' }).click();
    await box.locator('textarea').waitFor();
    const text = await box.locator('textarea').inputValue();
    await shot(p, 'viral-ask');
    await box.getByRole('button', { name: 'Copy the message' }).click();
    await p.locator('.toast', { hasText: 'Copied' }).waitFor();
    const copied = await p.evaluate(() => navigator.clipboard.readText()), page = await box.getByRole('link', { name: /^Open the maker/ }).getAttribute('href'), clip = await box.getByRole('link', { name: /^Open the clip/ }).getAttribute('href');
    await box.locator('input[type=file]').setInputFiles({ name: 'ufo-original.mp4', mimeType: 'video/mp4', buffer: Buffer.from('the original '.repeat(500)) });
    await p.locator('dialog.taking input[name=mine]').waitFor();
    const credit = await p.locator('dialog.taking input[name=credit]').inputValue();
    await p.locator('dialog.taking input[name=mine]').check();
    await p.locator('dialog.taking button[type=submit]').click();
    await p.waitForFunction(() => location.hash.startsWith('#/clips'));
    await go(p, 'viral');
    await ufo.getByRole('link', { name: /^See the/ }).waitFor({ timeout: 15000 });
    return { share, there, ways, lead, text, copied, page, clip, credit, after: await ufo.innerText() };
  },

  // one box for a link and for a subject, and a link pasted anywhere in the app
  async viral_box({ d, open, go, must, shot }) {
    const p = await open({ at: 'viral', permissions: ['clipboard-read', 'clipboard-write'] }), main = p.locator('#main'), field = main.locator('#look'), lead = main.locator('[data-role=viral]'), free = main.locator('[data-role=free]');
    await free.first().waitFor();
    const before = await free.count();
    await field.fill('Northern lights');
    await field.press('Enter');
    await main.getByRole('heading', { name: /Northern lights/ }).waitFor({ timeout: 15000 });
    await free.first().waitFor();
    const found = { n: await free.count(), at: await p.evaluate(() => location.hash) };
    await shot(p, 'viral-found');
    await main.getByRole('button', { name: 'Back to all free films' }).click();
    await p.waitForFunction((n) => document.querySelectorAll('[data-role=free]').length === n, before);
    await field.fill('https://www.tiktok.com/@scout2015/video/6718335390845095173');
    await field.press('Enter');
    const ready = main.locator('[data-role=share]');
    await ready.locator('.net', { hasText: 'Repost' }).waitFor({ timeout: 15000 });
    const link = { go: await main.locator('.primary:visible').allInnerTexts(), nets: await ready.locator('.net').first().innerText() };
    await go(p, 'viral');
    await field.fill('-- ??');
    await field.press('Enter');
    await main.locator('.look [role=alert]', { hasText: /\S/ }).waitFor();
    await p.evaluate(() => import('/js/main.js').then((m) => m.refresh()));
    const no = await main.locator('.look [role=alert]').innerText();
    // copied in another window, pasted here without looking for the box
    await go(p, 'home');
    await p.evaluate(() => navigator.clipboard.writeText('Look at this https://www.tiktok.com/@another.one/video/7000000000000000001 #fyp'));
    await p.keyboard.press('Control+V');
    await p.waitForFunction(() => location.hash.startsWith('#/home?clip='));
    await ready.filter({ hasText: 'another.one' }).waitFor({ timeout: 15000 });
    return { found, link, no, pasted: await ready.innerText(), over: await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) };
  },

  // YouTube's own list needs the owner's free key
  async viral_key({ d, open, must, shot }) {
    const p = await open({ at: 'viral' }), main = p.locator('#main'), box = p.locator('dialog[open]'), lead = main.locator('[data-role=viral]');
    await main.getByRole('button', { name: /^Connect YouTube/ }).click();
    await box.locator('input[name=value]').waitFor();
    await shot(p, 'viral-key');
    const links = await box.locator('a.out').evaluateAll((l) => l.map((a) => a.href));
    await box.locator('input[name=value]').fill(d.key);
    if (await box.locator('input[name=__phrase]').count()) await box.locator('input[name=__phrase]').fill(d.phrase);
    await box.locator('button[type=submit]').click();
    await lead.first().filter({ hasText: 'YouTube' }).waitFor({ timeout: 15000 });
    await shot(p, 'viral-youtube');
    return { links, top: await lead.first().innerText(), place: await main.locator('[data-place=youtube_trends]').innerText(), html: (await p.content()).includes(d.key) };
  },

  // before the first reading, and for somebody who may only look
  async viral_early({ d, open, shot }) {
    const p = await open({ at: 'viral', width: 390, height: 800 }), main = p.locator('#main');
    await main.getByText('for the first time').waitFor();
    await shot(p, 'viral-early');
    return { text: await main.innerText(), box: await main.locator('#look').count() };
  },

  async viral_reader({ d, open }) {
    const p = await open({ at: 'viral', login: 'readonly' }), main = p.locator('#main');
    await main.locator('[data-role=free]').first().waitFor();
    const b = main.locator('[data-role=free]').first().getByRole('button', { name: /^Post the video itself/ });
    const off = [await b.getAttribute('aria-disabled'), await b.getAttribute('title')];
    return { box: await main.locator('#look').count(), off };
  },

  // what a person picked stays: through a reload, a lost connection, and a look at an earlier time
  async kept({ d, open, go, must, shot }) {
    const p = await open({ at: 'board' }), main = p.locator('#main'), box = (label) => main.locator('.filters label', { hasText: new RegExp(`^${label}`) }).locator('select, input'), out = { reload: {} };
    const still = () => p.waitForFunction(() => document.querySelector('#main h1') && !document.querySelector('#main[aria-busy], #main .wait'));
    const seen = () => p.evaluate(() => ({ at: location.hash, fields: [...document.querySelectorAll('#main .filters select, #main .filters input')].map((x) => x.value), on: [...document.querySelectorAll('#main [aria-pressed=true]')].map((x) => x.textContent), side: document.querySelector('.sidepanel h2')?.parentElement.textContent.slice(0, 60) || '' }));
    const again = async (name) => { await still(); await p.waitForTimeout(150); const a = await seen(); await p.reload(); await p.waitForSelector('nav.side', { state: 'attached' }); await still(); await p.waitForTimeout(150); out.reload[name] = [a, await seen()]; return a; };
    await box('Market').selectOption('VN'); await box('State').selectOption('review'); await box('Words').fill('storm');
    await main.locator('button.tile', { hasText: 'Vietnamese' }).first().click();
    await p.locator('.sidepanel h2', { hasText: /\S/ }).first().waitFor();
    out.board = await again('board');
    await shot(p, 'kept');
    // two choices in one breath, before the page is drawn again: the second does not take the first one back
    out.quick = await p.evaluate(async () => {
      const pick = (l, v) => { const s = [...document.querySelectorAll('#main .filters label')].find((x) => x.textContent.startsWith(l)).querySelector('select'); s.value = v; s.dispatchEvent(new Event('change', { bubbles: true })); };
      const now = () => [...document.querySelectorAll('#main .filters select')].slice(0, 2).map((x) => x.value), frame = () => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 0)));
      pick('Market', 'KR'); pick('State', 'held');
      await frame(); await frame();
      const both = now();
      pick('Market', 'VN'); pick('State', 'review');
      await frame(); await frame();
      return both;
    });
    // the line is lost and comes back
    await p.route('**/events*', (r) => r.abort());
    await p.context().setOffline(true);
    await p.evaluate(() => { const now = Date.now; Date.now = () => now() + 14000; });
    await p.locator('.notice', { hasText: 'does not answer' }).waitFor();
    out.lost = await seen();
    await p.unroute('**/events*');
    await p.context().setOffline(false);
    await p.locator('.notice', { hasText: 'does not answer' }).waitFor({ state: 'detached' });
    out.back = await seen();
    // an earlier time
    const past = p.locator('.notice', { hasText: 'You are looking at' }), said = async () => (await past.locator('strong').innerText());
    await p.reload(); await still();
    await box('Time').focus();
    await p.waitForFunction(() => [...document.querySelectorAll('#main .filters select')].at(-1).options.length > 1);
    await box('Time').selectOption({ index: 1 });
    await past.waitFor();
    out.then = [await said()];
    await p.reload(); await past.waitFor();
    out.then.push(await said());
    await past.getByRole('button', { name: 'Back to now' }).click();
    await past.waitFor({ state: 'detached' });
    out.now = await past.count();
    // the pages with a list of their own
    await go(p, 'rising'); await still();
    await main.getByRole('button', { name: 'Week', exact: true }).click(); await box('Language').selectOption('vi'); await box('Market').selectOption('VN');
    await again('rising');
    await go(p, 'rights'); await still();
    await box('Words').fill('youtube'); await box('State').selectOption('denied');
    await again('rights');
    await go(p, 'history'); await still();
    await box('Words').fill('story'); await p.waitForTimeout(500);
    await again('history');
    await go(p, 'help'); await still();
    await box('Search').fill('voice');
    await again('help');
    return out;
  },

  // somebody changes the film that is picked on the board
  async follows({ d, open }) {
    const p = await open({ at: 'board' }), side = p.locator('.sidepanel');
    await p.locator('#main button.tile', { hasText: 'Vietnamese' }).first().click();
    await side.getByRole('button', { name: 'Change the voice' }).click();
    await p.locator('dialog[open] .option input:enabled').first().check();
    await p.locator('dialog[open] button[type=submit]').click();
    await p.waitForFunction((x) => location.hash.startsWith('#/edition/') && !location.hash.endsWith(x), d.edition);
    const at = await p.evaluate(() => location.hash);
    await p.goBack();
    await p.locator('#main h1', { hasText: 'Board' }).waitFor();
    await side.locator('h2', { hasText: /\S/ }).first().waitFor();
    await p.waitForFunction(() => /Revision\s*2/.test(document.querySelector('.sidepanel')?.innerText), null, { timeout: 5000 }).catch(() => {}); // the new picture of the server is on its way
    return { at, side: await side.innerText() };
  },

  // Vietnam, a rising story, another voice for the Korean film, a look, the check again, and where it goes
  async journey({ d, open, shot }) {
    const p = await open({ at: 'board' }), main = p.locator('#main'), form = p.locator('dialog[open]'), out = {}, h1 = (t) => main.locator('h1', { hasText: t }).waitFor();
    const others = () => p.evaluate(async (ws) => (await (await fetch(`/api/w/${ws}/state`)).json()).stories.flatMap((s) => Object.values(s.editions)).filter((e) => e.lang !== 'ko').map((e) => [e.lang, e.id, e.revision, e.digest, e.state]).sort(), d.ws);
    out.others = [await others()];
    await main.locator('button.colhead', { hasText: 'Vietnam' }).click();
    await main.getByRole('link', { name: 'What is rising here' }).click();
    await h1('Rising');
    const top = main.locator('.opp', { hasText: 'storm' }).first();
    await top.waitFor();
    out.market = await main.locator('.filters label', { hasText: /^Market/ }).locator('select').inputValue();
    await shot(p, 'journey-rising');
    await top.getByRole('link', { name: /^Open the story/ }).click();
    await main.getByRole('heading', { name: 'Editions' }).waitFor();
    await main.getByRole('link', { name: /^Korean/ }).click();
    const bad = main.locator('.because', { hasText: 'may not be used' });
    out.why = await bad.innerText();
    out.held = await main.locator('ol.path button').allInnerTexts();
    await shot(p, 'journey-held');
    await bad.getByRole('button', { name: 'Choose another voice' }).click();
    await form.locator('.option').first().waitFor();
    out.voices = await form.locator('.option').evaluateAll((l) => l.map((x) => [x.querySelector('label').firstChild.textContent, x.querySelector('input').disabled]));
    await form.locator('.option', { has: p.locator('input:enabled') }).first().locator('input').check();
    const was = p.url();
    await form.locator('button[type=submit]').click();
    // the new film: watched, judged, checked by the machine, and sent to one place
    const go = main.getByRole('button', { name: 'Record a review' });
    await p.waitForURL((u) => u.href !== was);
    await p.waitForFunction(() => { const m = document.querySelector('#main'); return m.dataset.at === location.hash && !m.hasAttribute('aria-busy'); });
    await main.getByRole('button', { name: 'I read Korean well' }).click();
    await go.waitFor({ timeout: 20000 });
    out.checked = await main.locator('ol.path > li').first().evaluate((x) => x.classList.contains('done'));
    out.film = await p.evaluate(async () => (await fetch(document.querySelector('video#film').src, { headers: { Range: 'bytes=0-99' } })).status).then((s) => (s === 206 ? 200 : s));
    await go.click();
    await form.locator('.score').first().waitFor();
    await form.locator('input[value=pass]').check();
    for (const x of await form.locator('.score').all()) await x.locator('input[value="4"]').check();
    await form.locator('button[type=submit]').click();
    await main.getByRole('button', { name: 'Approve for a destination' }).click();
    const to = form.locator('select[name=account]');
    await to.waitFor();
    out.places = await to.locator('option').evaluateAll((l) => l.map((x) => [x.textContent, x.disabled]));
    await shot(p, 'journey-approve');
    await to.selectOption({ label: 'Seoul channel (test)' });
    await form.locator('button[type=submit]').click();
    await main.locator('ol.path > li').nth(3).locator('.badge', { hasText: 'Out, private' }).waitFor({ timeout: 15000 });
    await shot(p, 'journey-out');
    out.others.push(await others());
    return out;
  },

  // Stop on one device, a new version of the film, and a second device that was away and comes back
  async devices({ d, open, go, shot }) {
    const desk = await open({ at: 'home' }), phone = await open({ at: `edition/${d.edition}`, width: 390, height: 844 }), out = {}, main = desk.locator('#main'), form = desk.locator('dialog[open]');
    const says = async (p) => [(await p.locator('.under').innerText()).replace(/\s+/g, ' ').trim(), (await p.locator('#main').innerText()).replace(/\s+/g, ' ').trim()];
    await phone.locator('#main ol.path').waitFor();
    await phone.route('**/events*', (r) => r.abort());
    await phone.context().setOffline(true);
    await phone.evaluate(() => { const now = Date.now; Date.now = () => now() + 14000; });
    await phone.locator('.notice', { hasText: 'does not answer' }).waitFor();
    out.away = await says(phone);
    // meanwhile at the desk: everything stops, and the film gets another text
    await desk.getByRole('button', { name: 'Stop all publishing' }).click();
    const box = desk.locator('.under .big', { hasText: 'is stopped' });
    await box.waitFor({ timeout: 2000 });
    out.stopped = (await box.innerText()).replace(/\s+/g, ' ').trim().split(' Nothing was')[0];
    await go(desk, `edition/${d.edition}`);
    await main.getByRole('button', { name: 'Change the text' }).click();
    const words = form.locator('textarea, input[type=text]').first();
    await words.fill(`${await words.inputValue()} Look up tonight.`);
    await form.locator('button[type=submit]').click();
    await main.getByRole('button', { name: 'Record a review' }).or(main.getByRole('link', { name: 'Open the newest revision' })).first().waitFor({ timeout: 20000 });
    // the phone is back
    await phone.unroute('**/events*');
    await phone.context().setOffline(false);
    await phone.locator('.notice', { hasText: 'does not answer' }).waitFor({ state: 'detached' });
    await phone.locator('#main', { hasText: 'A newer revision replaced this one' }).waitFor();
    out.back = await says(phone);
    await shot(phone, 'devices-back');
    // orders that belong to the picture of before
    const order = (name, body) => phone.evaluate(async ([ws, name, body]) => { try { await (await import('/js/net.js')).call('POST', `/api/w/${ws}/do/${name}`, body); return [200, '']; } catch (e) { return [e.status, e.message]; } }, [d.ws, name, body]);
    out.stale = [await order('edition.approve', { id: d.edition, digest: d.digest, account: d.account, visibility: 'private' }), await order('resume', { scope: `ws:${d.ws}`, epoch: 1 })];
    out.old = await phone.locator('#main button').allInnerTexts();
    out.newest = (await phone.getByRole('link', { name: 'Open the newest revision' }).getAttribute('href')).split('/').pop();
    await phone.locator('.under').getByRole('button', { name: 'Resume publishing' }).click();
    const ask = phone.locator('dialog[open]');
    out.asks = await ask.innerText();
    await ask.locator('input[type=password]').fill(d.phrase); await phone.keyboard.press('Enter');
    const halted = phone.locator('.notice', { hasText: 'All publishing is stopped' });
    await halted.waitFor({ state: 'detached' });
    // stopped once more at the desk: an order to resume that was meant for the first stop does not lift the second one
    await desk.getByRole('button', { name: 'Stop all publishing' }).click();
    await halted.waitFor();
    out.stale.push(await order('resume', { scope: `ws:${d.ws}`, epoch: 1 }));
    out.still = await halted.count();
    await phone.locator('.under').getByRole('button', { name: 'Resume publishing' }).click();
    await halted.waitFor({ state: 'detached' });
    return out;
  },

  async asked_again({ open, go }) {
    const p = await open({ at: 'home' }), words = [], box = p.locator('#main .filters input[type=search]');
    for (const at of ['rights?q=gdelt', 'rights?q=noaa_swpc', 'rights']) { await go(p, at); await box.waitFor(); words.push(await box.inputValue()); await go(p, 'sources'); }
    return { words };
  },

  // the guides are text files: their code and their tables must look like code and tables
  async guides({ open, shot }) {
    const p = await open({ at: 'help' });
    await p.locator('details.guide').first().waitFor();
    await p.evaluate(() => { for (const x of document.querySelectorAll('details.guide')) x.open = true; });
    await shot(p, 'guides');
    return p.evaluate(() => ({
      code: [...document.querySelectorAll('.prose pre')].map((x) => x.textContent.trim()),
      table: [...(document.querySelector('.prose table')?.rows || [])].map((r) => [...r.cells].map((c) => c.textContent)),
      raw: [...document.querySelectorAll('.prose p, .prose li, .prose td')].map((x) => x.textContent).filter((t) => /```|\|---|\|.*\|/.test(t)).map((t) => t.slice(0, 80)),
    }));
  },

  // something changes while the page is still reading: the answer on its way is already old, so the page reads once more
  async meanwhile({ open }) {
    const p = await open({ at: 'settings' }); let n = 0, free;
    await p.waitForFunction(() => !document.querySelector('#main[aria-busy]'));
    const held = new Promise((k) => { free = k; });
    await p.route('**/settings', async (r) => { n++; if (n === 1) await held; await r.continue(); });
    const tell = () => p.evaluate(async () => (await import('/js/store.js')).store.tell('state'));
    await tell();
    for (let i = 0; i < 40 && !n; i++) await p.waitForTimeout(25);
    await tell(); await tell();
    const during = n;
    free();
    await p.waitForTimeout(500);
    return { during, after: n };
  },

  // a redraw builds the page anew and throws most of it away: pictures and films of what is thrown away must not be loaded
  async again({ d, open, go }) {
    const p = await open({ at: 'clips' }), n = [], many = async () => { for (let i = 0; i < 5; i++) { await p.evaluate(async () => (await import('/js/store.js')).store.tell('acted')); await p.waitForTimeout(120); } };
    p.on('request', (r) => { const m = r.url().match(/file\/.+/); if (m) n.push(m[0]); });
    await p.waitForFunction(() => [...document.querySelectorAll('[data-role="clip"] img')].filter((x) => x.complete).length === 2);
    await p.locator('[data-role="clip"]').first().getByRole('button', { name: /^Watch/ }).click();
    await p.locator('#main video').waitFor();
    await p.waitForTimeout(300);
    n.length = 0;
    await many();
    const sheet = n.splice(0);
    await go(p, `edition/${d.edition}`);
    await p.locator('#film').waitFor();
    await p.waitForTimeout(300);
    const first = n.splice(0);
    await many();
    return { sheet, first, film: n.splice(0) };
  },

  async unreadable({ open, shot }) {
    const p = await open({ at: 'clips', width: 390, height: 800 }), box = p.locator('dialog[open]');
    await p.locator('#main input[type=file]').setInputFiles({ name: 'trip.mov', mimeType: 'video/quicktime', buffer: Buffer.from('not a film') });
    await box.locator('input[name=mine]').check();
    await box.locator('button[type=submit]').click();
    await p.locator('#main .because').waitFor({ timeout: 10000 });
    await shot(p, 'clips-unreadable');
    return { said: await p.locator('#main .because').innerText() };
  },

  async forbid({ d, open }) {
    const p = await open({ at: 'clips' }), box = p.locator('dialog[open]');
    await p.locator('#main').getByRole('button', { name: 'About this recording' }).click();
    await box.getByRole('button', { name: 'Stop using this recording' }).click();
    await p.locator('dialog[open] textarea[name=why]').fill('Not theirs after all');
    await p.locator('dialog[open] button.danger').click();
    await p.waitForFunction(() => location.hash.startsWith('#/recall/'));
    return { at: await p.evaluate(() => location.hash) };
  },

  // a page says that it is still reading, and which page it is, so nobody has to guess (a screen reader least of all)
  // the very first minute on an empty computer: a name, a password, and the app is there; the next day the password alone
  async begin({ d, browser, shot, must }) {
    const url = `http://127.0.0.1:${d.port}/`, found = [], KEY = 'four quiet green rivers';
    const at = async (o) => { const c = await browser.newContext({ reducedMotion: 'reduce', timezoneId: 'Asia/Seoul', ...o }), p = await c.newPage(); p.setDefaultTimeout(8000); await p.goto(url); await p.waitForSelector('input[name=phrase]'); await p.evaluate(AXE); return p; };
    const plain = async (p) => (await p.evaluate(async () => { const a = await window.axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'], resultTypes: ['violations'] }); return [...a.violations.map((v) => `${v.id}: ${v.nodes[0].target.join(' ')}`), ...(document.documentElement.scrollWidth > innerWidth ? ['too wide'] : []), ...(document.querySelectorAll('h1').length === 1 ? [] : ['not one heading'])]; }));
    const asked = (p) => p.locator('#main input:visible').evaluateAll((l) => l.map((x) => x.name)), looks = { light: { viewport: { width: 1280, height: 800 } }, dark: { viewport: { width: 1280, height: 800 }, colorScheme: 'dark' }, phone: { viewport: { width: 390, height: 844 } }, narrow: { viewport: { width: 320, height: 640 } }, mac: { viewport: { width: 1440, height: 764 } }, small: { viewport: { width: 1024, height: 640 } } };
    let first;
    for (const [n, o] of Object.entries(looks)) {
      const p = await at(o);
      first = await asked(p);
      found.push(...(await plain(p)).map((x) => `first, ${n}: ${x}`));
      const b = await p.locator('button.primary').boundingBox();
      if (b.y + b.height > o.viewport.height) found.push(`first, ${n}: the button is below the edge`);
      const eye = p.locator('#look');
      if (await eye.isVisible()) { await p.waitForSelector('#look[data-kind=globe]'); await p.waitForTimeout(300); if (await p.locator('#look .lids path').count() !== 3) found.push(`first, ${n}: the eye is not drawn`); } else if (n !== 'narrow') found.push(`first, ${n}: no eye`);
      const [off, shape, below] = await p.evaluate(() => { const r = document.documentElement, a = document.querySelector('.door').getBoundingClientRect(), e = document.querySelector('#look .lids path')?.getBoundingClientRect(); return [Math.round(a.left - (r.clientWidth - a.right)), e?.width ? e.width / e.height : 2, r.scrollHeight - innerHeight]; });
      if (Math.abs(off) > 1) found.push(`first, ${n}: the page stands ${off} points beside the middle`);
      if (shape < 1.25) found.push(`first, ${n}: the eye stands upright`);
      if (o.viewport.width > 900 && below > 0) found.push(`first, ${n}: ${below} points lie below the edge`);
      await shot(p, `begin-${n}`);
    }
    const p = await at(looks.light), say = p.locator('#main [role=alert]');
    await p.fill('input[name=name]', 'Mai'); await p.fill('input[name=phrase]', 'short'); await p.keyboard.press('Enter');
    await say.waitFor();
    const short = [await say.innerText(), await p.evaluate(() => document.activeElement.name), await p.inputValue('input[name=name]')];
    await p.click('button:has-text("Show it")');
    must(await p.getAttribute('input[name=phrase]', 'type') === 'text', 'the password can be read before it is used');
    await p.fill('input[name=phrase]', KEY); await p.keyboard.press('Enter');
    await p.waitForSelector('nav.side', { state: 'attached' });
    const s = await p.evaluate(async () => { const x = await (await fetch('/api/session')).json(); return [x.name, x.workspaces[0].name, x.workspaces[0].tz]; }), title = await p.title();
    await p.evaluate(() => { location.hash = '#/settings'; });
    await p.click('button:has-text("Sign out")');
    await p.waitForSelector('input[name=phrase]'); await p.evaluate(AXE);
    const again = [await asked(p), await p.evaluate(() => document.activeElement.name)];
    found.push(...(await plain(p)).map((x) => `sign in: ${x}`));
    await shot(p, 'begin-in');
    await p.keyboard.type('not the right one'); await p.keyboard.press('Enter');
    await say.waitFor();
    const wrong = await say.innerText();
    await p.fill('input[name=phrase]', KEY); await p.keyboard.press('Enter');
    await p.waitForSelector('nav.side', { state: 'attached' });
    // the page never shows a field that it takes away again
    const c = await browser.newContext(), q = await c.newPage();
    await q.addInitScript(() => { window.__seen = new Set(); new MutationObserver(() => document.querySelectorAll('input').forEach((x) => window.__seen.add(x.name))).observe(document, { childList: true, subtree: true }); });
    await q.goto(url); await q.waitForSelector('input[name=phrase]');
    return { found, first, short, s, title, again, wrong, ever: await q.evaluate(() => [...window.__seen]) };
  },

  async opening({ open }) {
    const p = await open({ at: 'home' }), main = () => p.locator('#main').evaluate((m) => [m.dataset.at, m.getAttribute('aria-busy')]);
    let free; const held = new Promise((k) => { free = k; });
    await p.route('**/settings', async (r) => { await held; await r.continue(); });
    await p.evaluate(() => { location.hash = '#/settings'; });
    await p.waitForFunction(() => document.querySelector('#main').dataset.at === '#/settings');
    const during = await main();
    free();
    await p.waitForFunction(() => !document.querySelector('#main').hasAttribute('aria-busy'));
    return { during, after: await main() };
  },

  // the frames of every second are counted on the globe and on the flat map alike
  async frames({ open }) {
    const one = async (flat) => {
      const p = await open({ at: 'home' }), say = p.locator('#main [role=status]', { hasText: 'of 5 seconds had 30 frames or more' });
      await p.evaluate((x) => localStorage.setItem('attn:flat', x), flat ? '1' : '0');
      await p.goto(p.url().replace(/#.*/, '#/globe?measure=5')); await p.reload();
      await say.waitFor({ timeout: 14000 });
      return [await p.locator('#stage').getAttribute('data-kind'), await say.textContent()];
    };
    const [flat, first] = await Promise.all([one(true), one(false)]);
    return { flat, first };
  },

  // the page Checks: from the count of all checks down to the sentence that one test tried
  async checks({ open, shot }) {
    const p = await open({ at: 'checks' }), found = [];
    await p.evaluate(AXE);
    const rows = p.locator('details.check');
    await rows.first().waitFor();
    const checks = await rows.count(), gates = (await p.locator('[data-role="gate"] > .badge').allInnerTexts()).map((x) => x.trim());
    await shot(p, 'checks-all');
    await p.locator('#c-B11 > summary').click();
    const proofs = p.locator('#c-B11 details.proof');
    await proofs.first().locator('summary').click();
    await proofs.first().locator('.tried li').first().waitFor();
    const sentences = await proofs.first().locator('.tried li').allInnerTexts();
    await shot(p, 'checks-open');
    found.push(...await judge(p));
    // the names of what a gate still needs lead to the check, on the page that is open already
    await p.locator('[data-role="gate"] summary').first().click();
    await p.locator('[data-role="gate"] a').first().click();
    await p.waitForFunction(() => document.activeElement?.closest('details.check'));
    const went = await p.evaluate(() => { const d = document.activeElement.closest('details'); return [d.id, d.open]; });
    // only one kind, also after a reload
    await p.getByRole('button', { name: /^Not tested/ }).click();
    await p.getByRole('button', { name: /^Not tested/, pressed: true }).waitFor();
    const only = await rows.count(), chosen = () => p.locator('.tabs [aria-pressed="true"]').innerText().then((t) => t.replace(/ \d+$/, ''));
    await p.reload();
    await rows.first().waitFor();
    const kept = [await rows.count(), await chosen()];
    const small = await open({ at: 'checks/B11', width: 390, height: 800, theme: 'dark' });
    await small.evaluate(AXE);
    await small.locator('#c-B11 ul.parts').waitFor();
    await shot(small, 'checks-phone');
    found.push(...(await judge(small)).map((x) => `phone: ${x}`));
    return { found, checks, gates, sentences, went, only, kept };
  },

  // run them, see one fail, read what it wrote, write down what people managed, and take the proof away
  async prove({ open, shot }) {
    const p = await open({ at: 'checks' }), found = [], state = () => p.locator('details.check').evaluateAll((l) => l.map((x) => [x.querySelector('.code').textContent, x.querySelector('summary .badge').innerText.trim()]));
    await p.evaluate(AXE);
    await p.getByRole('button', { name: 'Run checks' }).click();
    const said = await p.locator('.toast').first().innerText();
    await p.locator('[data-role="running"]').waitFor();
    const running = (await p.locator('[data-role="running"] strong').innerText()).split(/ (?=of)/);
    found.push(...await judge(p));
    await shot(p, 'checks-running');
    await p.locator('[data-role="running"]').waitFor({ state: 'detached', timeout: 30000 });
    const after = await state();
    await p.locator('#c-A01 > summary').click();
    const why = await p.locator('#c-A01 [data-role="part"] > p').last().innerText();
    await p.locator('#c-A01 details.proof > summary').click();
    await p.locator('#c-A01 [data-role="fact"]', { hasText: 'Failed' }).getByRole('button', { name: 'What the tests wrote' }).click();
    const box = p.locator('dialog[open]'), wrote = await box.locator('pre').innerText();
    await p.keyboard.press('Escape');
    await box.waitFor({ state: 'detached' });
    await p.locator('#c-A02 > summary').click();
    await p.locator('#c-A02').getByRole('button', { name: 'Write down a result' }).click();
    await box.locator('input[name=tried]').fill('5');
    await box.locator('input[name=managed]').fill('4');
    await box.locator('input[name=who]').fill('Mai');
    await shot(p, 'checks-note');
    await box.locator('button.primary').click();
    await box.waitFor({ state: 'detached' });
    await p.locator('#c-A02 [data-ref="A02.a"] .badge', { hasText: 'Passed' }).first().waitFor();
    await p.locator('#c-A02 [data-ref="A02.a"] details.proof > summary').click();
    const people = await p.locator('#c-A02 [data-ref="A02.a"] [data-role="fact"]').innerText();
    found.push(...await judge(p));
    const [file] = await Promise.all([p.waitForEvent('download'), p.getByRole('link', { name: 'Export proof' }).click()]);
    return { found, said, running, after, why, wrote, people, file: file.suggestedFilename() };
  },

  // turn the Earth all the way round at several sizes: no label may ever cover another one or leave the picture
  async labels({ open }) {
    const bad = [], seen = {};
    for (const [flat, width, height] of [['0', 1280, 900], ['0', 1440, 1000], ['0', 390, 800], ['1', 1280, 900], ['1', 390, 800]]) {
      const p = await open({ at: 'home', width, height });
      await p.evaluate((x) => localStorage.setItem('attn:flat', x), flat);
      await p.goto(p.url().replace(/#.*/, '#/globe')); await p.reload();
      await p.waitForFunction(() => document.querySelectorAll('.pins button').length > 2);
      for (let i = 0; i <= 15; i++) {
        await p.evaluate(() => new Promise((k) => setTimeout(k, 90)));
        const r = await p.evaluate(() => {
          const box = document.querySelector('#stage').getBoundingClientRect(), l = [...document.querySelectorAll('.pins button')].map((x) => [x.querySelector('strong, span')?.textContent.slice(0, 24), x.getBoundingClientRect()]).filter(([, b]) => b.width), out = [];
          for (const [i, [n, a]] of l.entries()) {
            if (a.left < box.left - 1 || a.top < box.top - 1 || a.right > box.right + 1 || a.bottom > box.bottom + 1) out.push(`${n} leaves the picture`);
            for (const [m, b] of l.slice(i + 1)) { const w = Math.min(a.right, b.right) - Math.max(a.left, b.left), h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top); if (w > 1 && h > 1) out.push(`${n} and ${m} share ${Math.round(w)} x ${Math.round(h)} px`); }
          }
          return out;
        });
        r.forEach((x) => bad.push(`${flat === '1' ? 'map' : 'globe'} ${width}, turn ${i}: ${x}`));
        await p.locator('#stage canvas').first().press(i < 15 ? 'ArrowRight' : 'Home');
        await p.locator('#stage canvas').first().press(i < 15 ? 'ArrowRight' : 'Home');
      }
      seen[`${flat}-${width}`] = await p.locator('.pins button').count();
      await p.context().close();
    }
    return { bad, seen };
  },

  // a label is never seen without its place: not at the beginning, and not while the page is drawn again
  async labels_early({ open }) {
    const p = await open({ at: 'board', width: 1280, height: 900 });
    const early = await p.evaluate(async () => {
      const raf = window.requestAnimationFrame.bind(window), early = []; let slow = true;
      window.requestAnimationFrame = (f) => raf((t) => (slow && document.querySelector('.pins button') ? setTimeout(() => f(t), 400) : f(t)));
      localStorage.setItem('attn:flat', '0'); location.hash = '#/globe';
      for (const t0 = performance.now(); performance.now() - t0 < 5000 && !document.querySelector('.pins button');) await new Promise((k) => setTimeout(k, 10));
      early.push([...document.querySelectorAll('.pins button')].filter((x) => !x.style.transform && x.checkVisibility({ checkVisibilityCSS: true })).length);
      await new Promise((k) => setTimeout(k, 1500));
      early.push([...document.querySelectorAll('.pins button')].filter((x) => !x.checkVisibility({ checkVisibilityCSS: true })).length);
      const { store } = await import('/js/store.js'); let most = 0;
      store.tell('state');
      for (const t0 = performance.now(); performance.now() - t0 < 1500;) { most = Math.max(most, [...document.querySelectorAll('.pins button')].filter((x) => !x.style.transform && x.checkVisibility({ checkVisibilityCSS: true })).length); await new Promise((k) => setTimeout(k, 5)); }
      return [...early, most];
    });
    await p.locator('.zoom button', { hasText: 'Flat map' }).click();
    await p.waitForSelector('#stage[data-kind=flat]:not(.turning)');
    return { early, flat: await p.locator('.zoom button', { hasText: 'Flat map' }).getAttribute('aria-pressed') };
  },

  // redrawing leaves alone what did not change: nothing that stays is moved, so focus, a pulled line and a playing film survive
  async redraw({ open }) {
    const p = await open({ at: 'help' });
    return p.evaluate(async () => {
      const { h, fill } = await import('/js/dom.js'), box = document.createElement('div'), moved = [];
      document.body.append(box);
      const row = (k) => h('p', { key: k }, h('input', { name: k }));
      fill(box, row('note'), row('a'), row('b'), row('c'));
      const b = box.children[2], input = b.firstChild;
      input.focus();
      const see = new MutationObserver((l) => l.forEach((m) => moved.push(...[...m.addedNodes].map((n) => n._key))));
      see.observe(box, { childList: true });
      fill(box, row('a'), row('b'), row('c')); // the note goes away
      const gone = [box.children.length, document.activeElement === input, box.children[1] === b];
      fill(box, row('new'), row('a'), row('b'), row('c'), row('d')); // others arrive
      await new Promise((k) => setTimeout(k, 0));
      const come = [box.children.length, document.activeElement === input, box.children[2] === b];
      see.disconnect();
      fill(box, row('c'), row('b'), row('a')); // another order: whatever has to move moves, and nothing is lost or doubled
      const order = [...box.children].map((x) => x._key).join('');
      // the same without keys: a list and a note disappear above the field somebody is typing in
      const two = document.createElement('div'), field = (x) => h('fieldset', x, h('input', { name: 'x' }));
      document.body.append(two);
      fill(two, h('h2', 'A'), h('ul', h('li', 'gone soon')), field({ key: 'f' }));
      two.querySelector('input').focus();
      fill(two, h('h2', 'A'), field({ key: 'f' }));
      const plain = [document.activeElement?.name === 'x', two.childNodes.length];
      const three = document.createElement('div');
      document.body.append(three);
      fill(three, 'words', h('ul', h('li', 'gone soon')), h('p', 'and this'), field({}));
      three.querySelector('input').focus();
      fill(three, 'words', h('p', 'and this'), field({}), h('ul', h('li', 'elsewhere')));
      plain.push(document.activeElement?.name === 'x', [...three.childNodes].map((x) => x.nodeName).join(' '), three.textContent);
      // a bar grows on the open page: the rules of the page let no style in as text, so it has to be set another way
      const bar = document.createElement('div'), full = (n) => h('span', { css: n && { width: `${n}%` } });
      document.body.append(bar);
      const grows = [10, 60, null].map((n) => { fill(bar, full(n)); return bar.firstChild.style.width; });
      // the globe has a name from its first moment, also before it knows what to show
      const { openStage } = await import('/js/scene.js'), root = document.createElement('div'), named = [];
      document.body.append(root);
      for (const flat of [false, true]) { const s = await openStage(root, { pin: () => null, lost: () => {} }, flat, flat); named.push(root.querySelector('canvas').getAttribute('aria-label')); s.close(); }
      return { gone, come, moved: moved.join(' '), order, same: box.children[1] === b, plain, grows, named };
    });
  },

  async menu({ open }) {
    const p = await open({ at: 'home' });
    return { added: await p.locator('nav.side a[href^="#/feature/"]').allTextContents() };
  },

  // a feature that wants out: every door is tried from inside, by code that hides what it does
  async hostile({ open, d }) {
    const p = await open({ at: 'feature/tally' }), top = p.url();
    await p.frameLocator('iframe[data-key="tally"]').locator('#done').filter({ hasText: 'tried' }).waitFor({ timeout: 20000 });
    await nap(1500);
    return { tried: JSON.parse(await p.frameLocator('iframe[data-key="tally"]').locator('#tried').textContent()), top: p.url() === top, pages: p.context().pages().length, head: await p.locator('#main h1').textContent() };
  },

  // the same code on a page without any protection: what the listener hears then
  async control({ d, browser }) {
    const p = await (await browser.newContext()).newPage();
    await p.goto(`http://127.0.0.1:${d.ear}/control`);
    await p.locator('#done').filter({ hasText: 'tried' }).waitFor({ timeout: 40000 });
    return { tried: JSON.parse(await p.locator('#tried').textContent()) };
  },

  // the frame asks to leave for another address, carrying what it knows
  async leaves({ open }) {
    const p = await open({ at: 'feature/tally' }), top = p.url();
    await p.frameLocator('iframe[data-key="tally"]').locator('#go').click();
    await nap(1500);
    return { top: p.url() === top, frames: p.frames().map((x) => x.url()) };
  },
};
