// One real browser run against a running server: owner signs in on a built tour, adds a note,
// reloads and sees it; a signed-out visitor cannot save; two tabs do not overwrite each other;
// the field upload page sends a job (with a resumed file and a dropped request) and it gets built.
//
// Started by run.py, which makes the data folder, the pretend job and the server, and passes
// their places in through the environment.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const { BASE, SHOTS, SIM, BIGFOLDER, DATA } = process.env;      // set by run.py
const BIG = path.join(BIGFOLDER, 'raw', 'big.bin');
const STAFF = { email: process.env.STAFF_EMAIL, password: process.env.STAFF_PASSWORD };
const TOUR = '/t/Demo/Flat%204/';
const API = '/api/tours/Demo/Flat%204/annotations';

let failed = 0;
const check = (ok, what) => { console.log(`${ok ? 'PASS' : 'FAIL'}  ${what}`); if (!ok) failed += 1; };
const json = async (res) => { try { return await res.json(); } catch { return {}; } };

(async () => {
  const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const errors = [];
  const watch = (page, name) => {
    page.on('pageerror', (e) => errors.push(`${name}: ${e.message}`));
    page.on('console', (m) => { if (m.type() === 'error' && !/401|403|409|Failed to load resource/.test(m.text())) errors.push(`${name}: ${m.text()}`); });
  };

  // ---- staff makes the owner's account through the API, as the Owners page does
  const staffCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const login = await staffCtx.request.post(`${BASE}/api/login`, { data: STAFF });
  check(login.ok(), 'staff signs in');
  const ownerEmail = `owner-${Date.now()}@home.test`;
  const made = await json(await staffCtx.request.post(`${BASE}/api/owners`, { data: { email: ownerEmail, name: 'Mona', client: 'Demo', apartment: 'Flat 4' } }));
  check(Boolean(made.password), 'owner account made, password shown once');
  const before = await json(await staffCtx.request.get(`${BASE}${API}`));
  const notesBefore = (before.annotations?.notes || []).length;
  const tourTitle = (await json(await staffCtx.request.get(`${BASE}/api/tours`)))[0].title;

  // ---- a visitor: no sign-in, no owner tools, cannot save
  const visitorCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const visitor = await visitorCtx.newPage();
  watch(visitor, 'visitor');
  await visitor.goto(`${BASE}${TOUR}`);
  await visitor.waitForSelector('#intro:not([hidden]) #startBtn', { timeout: 60000 });
  check(await visitor.locator('#modeSwitch').isHidden(), 'visitor is not shown the Visitor / Owner switch');
  check(await visitor.locator('#editor').isHidden(), 'visitor has no owner tools');
  check((await visitor.title()).includes('Mantis Tours'), `visitor page title: ${await visitor.title()}`);
  await visitor.screenshot({ path: path.join(SHOTS, 'viewer-visitor-intro.png') });
  await visitor.click('#startBtn');
  await visitor.waitForTimeout(1500);
  const pinsBefore = await visitor.locator('#pins .pin').count();
  const visitorSave = await visitor.evaluate(async (api) => {
    const seen = await (await fetch(api)).json();
    const res = await fetch(api, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ revision: seen.revision, annotations: { format: 'mantis-notes', notes: [{ id: 'x', title: 'defaced' }] } }) });
    return { status: res.status, canEdit: seen.canEdit };
  }, API);
  check(visitorSave.status === 401 && visitorSave.canEdit === false, `signed-out visitor cannot save (answer ${visitorSave.status})`);
  await visitor.screenshot({ path: path.join(SHOTS, 'viewer-visitor.png') });

  // ---- the owner: opens the owner link, signs in, adds a note
  const ownerCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const owner = await ownerCtx.newPage();
  watch(owner, 'owner');
  await owner.goto(`${BASE}${TOUR}?edit`);
  await owner.waitForSelector('dialog.ed-signin[open]', { timeout: 60000 });
  check(await owner.locator('#editor').isHidden(), 'owner tools stay shut until the owner signs in');
  await owner.screenshot({ path: path.join(SHOTS, 'viewer-signin.png') });
  await owner.fill('dialog.ed-signin input[type=email]', ownerEmail);
  await owner.fill('dialog.ed-signin input[type=password]', 'not-the-password');
  await owner.click('dialog.ed-signin button[type=submit]');
  await owner.waitForSelector('dialog.ed-signin .ed-problem:not([hidden])');
  check((await owner.textContent('dialog.ed-signin .ed-problem')).includes('not right'), 'a wrong password is explained in the dialog');
  await owner.fill('dialog.ed-signin input[type=password]', made.password);
  await owner.click('dialog.ed-signin button[type=submit]');
  await owner.waitForSelector('#editor:not([hidden])');
  check(await owner.locator('dialog.ed-signin').count() === 0, 'dialog closes after sign-in');
  check((await owner.textContent('.ed-status')).includes('saved as you make them'), `footer says: ${await owner.textContent('.ed-status')}`);
  check(!(await owner.textContent('.ed-foot')).includes('Download the file'), 'no "Download the file" on the server');

  await owner.click('.ed-add');
  const box = await owner.locator('#view').boundingBox();
  await owner.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.62);
  await owner.waitForSelector('.ed-form input', { timeout: 15000 });
  const title = `Oak floor ${Date.now() % 100000}`;
  await owner.locator('.ed-form input').first().fill(title);
  await owner.locator('.ed-form textarea').fill('Laid in 2024.');
  await owner.locator('.ed-form input[type=url]').fill('www.example.com/floor');
  await owner.waitForFunction(() => document.querySelector('.ed-status')?.textContent.startsWith('Saved'), null, { timeout: 15000 });
  check(true, `footer says: ${await owner.textContent('.ed-status')}`);
  check(await owner.evaluate(() => document.activeElement?.type === 'url'), 'typing is not interrupted by saving (the field keeps the cursor)');
  await owner.screenshot({ path: path.join(SHOTS, 'viewer-owner-saved.png') });

  const stored = await json(await visitorCtx.request.get(`${BASE}${API}`));
  const note = stored.annotations.notes.find((n) => n.title === title);
  check(Boolean(note) && stored.annotations.notes.length === notesBefore + 1, 'the note is on the server');
  check(note?.link === 'https://www.example.com/floor', `the link was made into a web address: ${note?.link}`);
  check(fs.existsSync(path.join(DATA, 'tours/Demo/Flat 4/annotations.json'))
    && fs.readFileSync(path.join(DATA, 'tours/Demo/Flat 4/annotations.json'), 'utf8').includes(title), 'and in annotations.json in the tour folder');

  // ---- reload: still signed in, the note is there
  await owner.reload();
  await owner.waitForSelector('#editor:not([hidden])', { timeout: 60000 });
  check(await owner.locator('dialog.ed-signin').count() === 0, 'after a reload the owner is still signed in');
  await owner.waitForSelector('.ed-row-title');
  const titles = await owner.locator('.ed-row-title').allTextContents();
  check(titles.includes(title), 'after a reload the owner sees the note');
  check(await owner.locator('#modeSwitch').isVisible(), 'the signed-in owner has the Visitor / Owner switch');

  // ---- the visitor reloads and sees it too, and still cannot save
  await visitor.reload();          // the address now names the place, so the tour opens without the opening screen
  await visitor.waitForFunction((n) => document.querySelectorAll('#pins .pin').length > n || document.querySelector('#placeName')?.textContent, pinsBefore, { timeout: 60000 });
  await visitor.waitForTimeout(1500);
  check(await visitor.locator('#modeSwitch').isHidden(), 'the visitor still has no owner switch');
  const visitorNotes = await visitor.evaluate(async (api) => (await (await fetch(api)).json()).annotations.notes.map((n) => n.title), API);
  check(visitorNotes.includes(title), 'the visitor gets the note');
  const again = await visitor.evaluate(async (api) => (await fetch(api, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: '{"revision":"0","annotations":{"format":"mantis-notes"}}' })).status, API);
  check(again === 401, 'and still cannot save');

  // ---- two tabs: the second one is told, and nothing is lost silently
  const second = await ownerCtx.newPage();
  watch(second, 'second tab');
  await second.goto(`${BASE}${TOUR}?edit`);
  await second.waitForSelector('#editor:not([hidden])', { timeout: 60000 });
  await owner.click('.ed-tabs [data-tab=details]');
  await owner.locator('.ed-body input').first().fill('Named in tab one');
  await owner.waitForFunction(() => document.querySelector('.ed-status')?.textContent.startsWith('Saved'));
  await second.click('.ed-tabs [data-tab=details]');
  await second.locator('.ed-body input').first().fill('Named in tab two');
  await second.waitForFunction(() => document.querySelector('.ed-status.conflict'), null, { timeout: 15000 });
  check(true, `second tab says: ${await second.textContent('.ed-status')}`);
  let now = await json(await visitorCtx.request.get(`${BASE}${API}`));
  check(now.annotations.details.title === 'Named in tab one', 'the first tab\'s save was not overwritten');
  await second.screenshot({ path: path.join(SHOTS, 'viewer-conflict.png') });
  await second.click('text=Show the newest version');
  await second.waitForFunction(() => !document.querySelector('.ed-status.conflict'));
  check(await second.locator('.ed-body input').first().inputValue() === 'Named in tab one', 'the second tab shows the newest version');
  await second.locator('.ed-body input').first().fill(tourTitle);
  await second.waitForFunction(() => document.querySelector('.ed-status')?.textContent.startsWith('Saved'));
  now = await json(await visitorCtx.request.get(`${BASE}${API}`));
  check(now.annotations.details.title === tourTitle, 'and can save again afterwards');
  await second.close();

  // ---- sign out from the tour: back to a visitor
  await owner.click('text=Sign out');
  await owner.waitForSelector('dialog.ed-signin[open]', { timeout: 60000 });      // ?edit is still in the address, so it asks again
  await owner.click('text=Not now');
  check(await owner.locator('#editor').isHidden(), 'after signing out the owner tools are shut');
  const ownerSave = await owner.evaluate(async (api) => (await fetch(api, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: '{"revision":"0","annotations":{"format":"mantis-notes"}}' })).status, API);
  check(ownerSave === 401, 'and the signed-out owner cannot save either');

  // ---- staff pages
  const staff = await staffCtx.newPage();
  watch(staff, 'staff');
  const fresh = await browser.newContext({ viewport: { width: 390, height: 780 }, isMobile: true, hasTouch: true });
  const phone = await fresh.newPage();
  watch(phone, 'phone');
  await phone.goto(`${BASE}/staff/upload?client=Field&apartment=Flat%207`);
  await phone.waitForURL(/\/signin\?next=/);
  check(true, 'a stranger asking for the upload page is sent to sign in');
  await phone.screenshot({ path: path.join(SHOTS, 'phone-signin.png') });
  await phone.fill('#email', STAFF.email);
  await phone.fill('#password', 'wrong-password');
  await phone.click('#go');
  await phone.waitForSelector('#problem:not([hidden])');
  check((await phone.textContent('#problem')).includes('not right'), `sign-in page explains: ${await phone.textContent('#problem')}`);
  await phone.fill('#password', STAFF.password);
  await phone.click('#go');
  await phone.waitForURL(/\/staff\/upload\?client=Field/);
  check(await phone.inputValue('#client') === 'Field', 'after signing in, the page that was asked for opens');

  // half of one big file is already at the office (an upload that was cut off earlier)
  const apartment = `Flat ${Date.now() % 100000}`;
  await staffCtx.request.post(`${BASE}/api/jobs`, { data: { client: 'Field', apartment } });
  const big = fs.readFileSync(BIG);
  const part = await staffCtx.request.put(`${BASE}/api/jobs/Field/${encodeURIComponent(apartment)}/files/raw/big.bin?offset=0`, { data: big.subarray(0, 5_000_000), headers: { 'Content-Type': 'application/octet-stream' } });
  check(part.ok(), 'first 5 MB of a 20 MB file put there ahead of time');

  await phone.fill('#apartment', apartment);
  await phone.fill('#title', 'Uploaded from the phone');
  const files = [];
  const walk = (dir) => { for (const f of fs.readdirSync(dir)) { const p = path.join(dir, f); if (fs.statSync(p).isDirectory()) walk(p); else if (f !== 'truth.json') files.push(p); } };
  walk(SIM);
  await phone.setInputFiles('#filesInput', files);
  check(await phone.locator('#files li').count() === files.length, `${files.length} files listed`);
  check((await phone.textContent('#needPhotos')).includes(`${files.filter((f) => f.endsWith('.jpg')).length} photos`) && await phone.locator('#needPath.have').count() === 1 && await phone.locator('#needCloud.have').count() === 1, 'the page ticks off scan path, photos and point cloud');
  const aPhoto = path.basename(files.find((f) => f.endsWith('.jpg')));
  check((await phone.locator('#files li', { hasText: aPhoto }).textContent()).includes(`photos/${aPhoto}`), 'photos are filed under photos/');
  check(await phone.locator('#files li', { hasText: 'null' }).count() === 0 && await phone.locator('#files progress').count() === 0, 'rows that are not uploading show no progress bar');
  await phone.screenshot({ path: path.join(SHOTS, 'phone-upload-chosen.png'), fullPage: true });

  // drop the connection once, in the middle of the list
  let dropped = 0;
  const cut = path.basename(files.filter((f) => f.endsWith('.jpg'))[2]);
  await phone.route(`**/files/photos/${cut}?offset=*`, (route) => {
    if (route.request().method() === 'PUT' && dropped === 0) { dropped += 1; return route.abort('connectionreset'); }
    return route.continue();
  });
  await phone.click('#start');
  await phone.waitForSelector('#good:not([hidden])', { timeout: 120000 });
  check(dropped === 1, 'one request was cut off on purpose');
  check((await phone.textContent('#good')).includes('being built'), `upload page says: ${await phone.textContent('#good')}`);
  const states = await phone.locator('#files li .state').allTextContents();
  check(states.every((s) => s === 'Uploaded'), `every file ended as Uploaded (${[...new Set(states)].join(', ')})`);
  check(await phone.locator('#start').isHidden() && await phone.locator('#toJobs').isVisible(), 'when it is all done the page offers Go to jobs, not Start again');
  await phone.screenshot({ path: path.join(SHOTS, 'phone-upload-done.png'), fullPage: true });

  // the big file: add it in a second go; the page must carry on from 5 MB and the checksum must hold
  await phone.setInputFiles('#filesInput', []);
  const jobDir = path.join(DATA, 'jobs', 'Field', apartment);
  for (const f of files) {
    const rel = path.relative(SIM, f);
    const there = path.join(jobDir, rel);
    if (!fs.existsSync(there) || !fs.readFileSync(there).equals(fs.readFileSync(f))) { check(false, `${rel} differs on the server`); }
  }
  check(true, 'every uploaded file is byte-for-byte the same on the server');

  await staff.goto(`${BASE}/staff/`);
  await staff.waitForSelector('.job');
  await staff.waitForFunction((name) => [...document.querySelectorAll('.job')].some((j) => j.textContent.includes(name) && j.querySelector('.chip.built')), 'Uploaded from the phone', { timeout: 120000 });
  check(true, 'the Jobs page shows the uploaded job as Ready, without a reload');
  await staff.screenshot({ path: path.join(SHOTS, 'staff-jobs.png'), fullPage: true });

  // a second go on the desktop: the 20 MB file whose first 5 MB are already there
  await staff.goto(`${BASE}/staff/upload?client=Field&apartment=${encodeURIComponent(apartment)}`);
  await staff.waitForSelector('#needPath.have');
  check(true, 'the upload page knows what the job already has');
  // the job was built in the meantime, so the half-file from before was closed with it; put the half back
  await staffCtx.request.delete(`${BASE}/api/jobs/Field/${encodeURIComponent(apartment)}/files/raw/big.bin`);
  await staffCtx.request.put(`${BASE}/api/jobs/Field/${encodeURIComponent(apartment)}/files/raw/big.bin?offset=0`, { data: big.subarray(0, 5_000_000), headers: { 'Content-Type': 'application/octet-stream' } });
  await staff.uncheck('#thenBuild');
  const puts = [];
  staff.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('big.bin')) puts.push(new URL(r.url()).searchParams.get('offset')); });
  await staff.setInputFiles('#folderInput', BIGFOLDER);
  await staff.waitForSelector('#files li');
  await staff.screenshot({ path: path.join(SHOTS, 'staff-upload.png'), fullPage: true });
  await staff.click('#start');
  await staff.waitForSelector('#good:not([hidden])', { timeout: 120000 });
  check(JSON.stringify(puts) === JSON.stringify(['5000000', '13388608']), `the big file carried on from 5 MB in pieces (offsets ${puts.join(', ')})`);
  const onServer = fs.readFileSync(path.join(jobDir, 'raw', 'big.bin'));
  check(crypto.createHash('sha256').update(onServer).digest('hex') === crypto.createHash('sha256').update(big).digest('hex'), 'the resumed 20 MB file is intact on the server (the server checked the page\'s checksum too)');

  await staff.goto(`${BASE}/staff/owners?client=Demo&apartment=Flat%204`);
  await staff.waitForSelector('#people li');
  check((await staff.locator('#tour option:checked').textContent()).includes(tourTitle), 'the Owners page opens on the tour that was asked for');
  await staff.fill('#email', `second-${Date.now()}@home.test`);
  await staff.click('#give');
  await staff.waitForSelector('#handout:not([hidden])');
  const handed = await staff.locator('#handoutRows .v').allTextContents();
  check(handed[0] === `${BASE}${TOUR}` && handed[1] === `${BASE}${TOUR}?edit` && handed[3]?.length >= 16, `the Owners page hands over: ${handed.slice(0, 3).join(' | ')} | (password)`);
  await staff.screenshot({ path: path.join(SHOTS, 'staff-owners.png'), fullPage: true });

  // the owner's own page
  const mine = await ownerCtx.newPage();
  watch(mine, 'owner page');
  await mine.goto(`${BASE}/my`);
  await mine.waitForURL(/\/signin/);
  await mine.fill('#email', ownerEmail);
  await mine.fill('#password', made.password);
  await mine.click('#go');
  await mine.waitForSelector('.tours li');
  check(await mine.locator('.tours li').count() === 1, 'the owner sees their one tour on their page');
  await mine.goto(`${BASE}/staff/`);
  await mine.waitForURL(/\/my$/);
  check(true, 'an owner who asks for the staff pages lands on their own page');
  await mine.screenshot({ path: path.join(SHOTS, 'owner-my.png'), fullPage: true });

  check(errors.length === 0, `no errors in the browser console${errors.length ? ': ' + errors.join(' || ') : ''}`);
  await browser.close();
  console.log(failed ? `\n${failed} check(s) FAILED` : '\nall checks passed');
  process.exit(failed ? 1 : 0);
})().catch((err) => { console.error('STOPPED:', err.message.split('\n').slice(0, 6).join('\n')); process.exit(2); });
