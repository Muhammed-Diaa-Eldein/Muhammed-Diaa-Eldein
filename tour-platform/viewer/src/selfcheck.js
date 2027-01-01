// The self-check: opened with ?test, it shows live numbers and can run a test on this very device.
//
// It drives the real viewer the way a visitor would (turn, zoom, walk, dollhouse) and measures what
// that visitor would see: how evenly the frames come, whether the full-size photo really reaches
// the screen, and whether a walk ends exactly where the photo was taken.

import { traffic } from './pictures.js';

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const mb = (bytes) => `${(bytes / 1048576).toFixed(1)} MB`;

/** Times between frames while something is moving. */
class Frames {
  start() {
    this.gaps = [];
    this.on = true;
    let last = 0;
    const tick = (now) => {
      if (!this.on) return;
      if (last) this.gaps.push(now - last);
      last = now;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    return this;
  }

  stop() {
    this.on = false;
    const g = [...this.gaps].sort((a, b) => a - b);
    if (!g.length) return { fps: 0, slow: 1, worst: 0 };
    const total = g.reduce((a, b) => a + b, 0);
    return {
      fps: Math.round(1000 * g.length / total),
      slow: g.filter((x) => x > 34).length / g.length,        // frames that missed two turns of a 60 Hz screen
      worst: Math.round(g[g.length - 1]),
      count: g.length,
    };
  }
}

export function openSelfCheck(api) {
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: new URL('./selfcheck.css', import.meta.url).href }));
  const box = document.createElement('section');
  box.className = 'sc';
  box.setAttribute('aria-label', 'Tour check');
  box.innerHTML = `<header><b>Tour check</b><button type="button" class="fold">Hide</button></header>
    <div class="sc-body"><dl></dl><button type="button" class="go">Run the test (about 1 minute)</button><ol></ol><p class="sum" role="status"></p></div>`;
  document.body.append(box);
  const fold = box.querySelector('.fold');
  fold.onclick = () => { fold.textContent = box.toggleAttribute('data-small') ? 'Show' : 'Hide'; };

  const dl = box.querySelector('dl'), list = box.querySelector('ol'), sum = box.querySelector('.sum');
  let busy = false;

  // live numbers, twice a second
  let frames = new Frames().start();
  setInterval(() => {
    const f = frames.stop();
    frames = new Frames().start();
    const s = api.status();
    if (!s) return;
    const rows = [
      ['Original photo', `${s.photo[0]} × ${s.photo[1]}`],
      ['Detail on screen now', s.faceSize === s.top ? 'Full size' : `${Math.round(100 * s.faceSize / s.top)}% of full size`],
      ['Zoom', `${(72 / s.fov).toFixed(1)}×`],
      ['Sharp tiles loaded', String(s.tiles)],
      ['Downloaded so far', mb(traffic.bytes)],
      ['Frames per second', String(f.fps)],
    ];
    dl.replaceChildren(...rows.flatMap(([k, v]) => [
      Object.assign(document.createElement('dt'), { textContent: k }),
      Object.assign(document.createElement('dd'), { textContent: v })]));
  }, 500);

  const results = [];
  const say = (ok, title, detail) => {
    results.push({ ok, title, detail });
    const li = document.createElement('li');
    li.dataset.ok = ok === true ? 'yes' : ok === false ? 'no' : 'note';
    li.append(Object.assign(document.createElement('b'), { textContent: title }), detail);
    list.append(li);
    li.scrollIntoView({ block: 'nearest' });
  };
  const smooth = (f) => f.slow <= 0.05 && f.fps >= 45;
  const words = (f) => `${f.fps} frames per second. ${Math.round(f.slow * 100)}% came late; the longest wait was ${f.worst} ms.`;

  async function sharp(limit = 12000) {
    const t0 = performance.now();
    await wait(60);
    while (performance.now() - t0 < limit) {
      if (api.status().ready) return performance.now() - t0;
      await wait(50);
    }
    return null;
  }

  async function run() {
    busy = true;
    results.length = 0;
    list.replaceChildren();
    sum.textContent = 'Running. Please do not touch the tour.';
    go.disabled = true;
    try {
      api.start();
      await api.inside();
      await wait(400);

      // 1. how long the first picture took
      if (api.firstView) say(api.firstView < 4000, 'First picture', `Shown ${(api.firstView / 1000).toFixed(1)} seconds after the page opened.`);

      // 2. turning
      await sharp();
      let f = new Frames().start();
      await api.turn(360, 7000);
      let m = f.stop();
      say(smooth(m), 'Looking all the way round', words(m));

      // 3. full size
      const s0 = api.status();
      const spot = api.detailSpot();
      await api.look(spot.yaw, spot.pitch);
      f = new Frames().start();
      await api.zoomTo(0, 1800);
      m = f.stop();
      const took = await sharp();
      const s = api.status();
      say(took !== null && s.faceSize === s.top, 'Zooming in to full size', took === null
        ? 'The sharpest tiles did not all arrive within 12 seconds. Is the connection slow?'
        : `The ${s0.photo[0]} × ${s0.photo[1]} photo was sharp ${(took / 1000).toFixed(1)} seconds after zooming. ${words(m)}`);
      const have = s.top * Math.PI / s0.photo[0];
      say(have > 0.97, 'No detail lost when cutting', `The tiles hold ${Math.round(Math.min(1, have) * 100)}% of the detail in the original photo.`);
      await wait(1200);
      await api.zoomTo(1, 900);

      // 4. walking
      const walks = [], ends = [];
      for (let i = 0; i < 4; i++) {
        const next = api.nextDoor(i);
        if (!next) break;
        await api.look(next.yaw, 0);
        f = new Frames().start();
        await next.go();
        walks.push(f.stop());
        ends.push(await api.offSpot());
        await sharp(4000);
      }
      if (walks.length) {
        const all = {
          fps: Math.round(walks.reduce((a, w) => a + w.fps, 0) / walks.length),
          slow: walks.reduce((a, w) => a + w.slow, 0) / walks.length, worst: Math.max(...walks.map((w) => w.worst)),
        };
        say(smooth(all), `Walking, ${walks.length} steps`, words(all));
        say(Math.max(...ends) < 0.001, 'Each walk ends in the right place',
          `The view stopped ${(Math.max(...ends) * 1000).toFixed(1)} mm from where the photo was taken.`);
      }

      // 5. the model
      if (api.hasModel) {
        f = new Frames().start();
        const ok = await api.dollhouse();
        m = f.stop();
        say(ok && smooth(m), 'Dollhouse', ok ? words(m) : 'The model did not open.');
        await wait(900);
        await api.inside();
      }
      say(traffic.failed === 0 && api.brokenTiles() === 0, 'Every file arrived', `${traffic.files} files, ${mb(traffic.bytes)} in all.`);
      const bad = results.filter((r) => r.ok === false).length;
      sum.textContent = bad ? `${bad} of ${results.length} checks need a look.` : `All ${results.length} checks passed on this device.`;
    } catch (err) {
      sum.textContent = `The test stopped: ${err.message}`;
    }
    go.disabled = false;
    go.textContent = 'Run the test again';
    busy = false;
    window.mantisCheck = { results, summary: sum.textContent };
  }
  const go = box.querySelector('.go');
  go.addEventListener('click', () => { if (!busy) run(); });
}
