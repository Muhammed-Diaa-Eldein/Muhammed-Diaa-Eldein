// The viewer opened as plain files, with no Mantis server: it must behave as it did before.
//
// Started by run.py, which serves a copy of viewer/ with a tour in it and passes the address in STATIC.
const { chromium } = require('playwright');
const BASE = process.env.STATIC;
let failed = 0;
const check = (ok, what) => { console.log(`${ok ? 'PASS' : 'FAIL'}  ${what}`); if (!ok) failed += 1; };
(async () => {
  const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage();
  const errors = [], calls = [];
  page.on('pageerror', (e) => errors.push(e.message));
  // a tour with no annotations.json answers 404 for it, which the viewer expects; any other missing file is an error
  page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('404')) errors.push(m.text()); });
  page.on('response', (r) => { if (r.status() >= 400 && !r.url().endsWith('/annotations.json')) errors.push(`${r.status()} ${r.url()}`); });
  page.on('request', (r) => { if (r.url().includes('/api/')) calls.push(r.url()); });

  await page.goto(`${BASE}/`);
  await page.waitForSelector('#intro:not([hidden]) #startBtn', { timeout: 60000 });
  check(await page.locator('#modeSwitch').isHidden(), 'plain visitor: no owner switch');
  check(await page.evaluate(() => !document.documentElement.hasAttribute('data-server')), 'the page has no data-server attribute');

  await page.goto(`${BASE}/?edit`);
  await page.waitForSelector('#editor:not([hidden])', { timeout: 60000 });
  check(await page.locator('dialog').count() === 0, '?edit opens the owner tools at once, with no sign-in');
  check((await page.textContent('.ed-status')) === 'Nothing changed yet.', `footer: ${await page.textContent('.ed-status')}`);
  check((await page.textContent('.ed-foot')).includes('Download the file') && (await page.textContent('.ed-foot')).includes('Load a file'), 'footer offers Download the file and Load a file');
  const before = await page.locator('.ed-row-title').count();
  await page.click('.ed-add');
  const box = await page.locator('#view').boundingBox();
  await page.mouse.click(box.x + box.width * 0.42, box.y + box.height * 0.7);
  await page.waitForSelector('.ed-form input');
  await page.locator('.ed-form input').first().fill('Kept in this browser');
  check((await page.textContent('.ed-status')).startsWith('Changes are saved in this browser only.'), `footer: ${await page.textContent('.ed-status')}`);
  check(await page.locator('.ed-foot >> text=Discard').count() === 1, 'Discard is offered');
  await page.reload();
  await page.waitForSelector('#editor:not([hidden])', { timeout: 60000 });
  await page.waitForSelector('.ed-row-title');
  const titles = await page.locator('.ed-row-title').allTextContents();
  check(titles.includes('Kept in this browser') && titles.length === before + 1, 'after a reload the draft is still in this browser');
  await page.click('#asVisitor');
  check(await page.locator('#editor').isHidden(), 'Visitor closes the owner tools');
  await page.click('#asOwner');
  await page.waitForSelector('#editor:not([hidden])');
  check(await page.locator('dialog').count() === 0, 'Owner opens them again with no sign-in');
  const [download] = await Promise.all([page.waitForEvent('download'), page.click('.ed-foot button:has-text("Download the file")')]);
  check(download.suggestedFilename() === 'annotations.json', 'Download the file gives annotations.json');
  check(calls.length === 0, `no request went to a server API (${calls.length})`);
  check(errors.length === 0, `no errors in the console${errors.length ? ': ' + errors.join(' | ') : ''}`);
  await browser.close();
  console.log(failed ? `\n${failed} check(s) FAILED` : '\nall checks passed');
  process.exit(failed ? 1 : 0);
})().catch((err) => { console.error('STOPPED:', err.message.split('\n').slice(0, 5).join('\n')); process.exit(2); });
