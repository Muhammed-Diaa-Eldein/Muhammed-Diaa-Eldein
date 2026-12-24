// The free-moving 3D view of a tour: a Gaussian splat, drawn with Spark (vendor/spark.module.min.js).
// World frame, same as the pipeline and the tour viewer: metres, Z up, yaw in degrees
// counter-clockwise from +X. The splat file is in that frame already, so nothing is turned here.
//
// Address:  splat.html?tour=<tour folder>/#<photo id>      &view=orbit starts from outside
// Files read from the tour folder: tour.json, annotations.json (optional), splat.json (optional),
// and the splat itself (splat.json's "file", else splat.ply).

import * as THREE from 'three';
import {
  SparkRenderer, SplatMesh, SplatEdit, SplatEditSdf, SplatEditSdfType, SplatEditRgbaBlendMode,
} from '@sparkjsdev/spark';

const $ = (id) => document.getElementById(id);
const stage = $('stage');
const canvas = $('view');
const marksLayer = $('marks');

const params = new URLSearchParams(location.search);
const tourParam = params.get('tour');
let tourUrl = new URL(tourParam || 'tour/', location.href).href;
if (!tourUrl.endsWith('/')) tourUrl += '/';

const FOV = 72;                 // the tour viewer's own, so going back and forth does not zoom
const WALK_SPEED = 1.4;         // metres a second
const TURN_SPEED = 70;          // degrees a second, with the arrow keys
const rad = THREE.MathUtils.degToRad;
const clamp = THREE.MathUtils.clamp;
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

// ------------------------------------------------------------------ drawing

const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: true, powerPreference: 'high-performance' });
renderer.setClearColor(0x000000, 0);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(FOV, 1, 0.05, 500);
camera.up.set(0, 0, 1);

let dirty = true;               // something changed: draw a frame
const spark = new SparkRenderer({ renderer, onDirty: () => { dirty = true; } });
scene.add(spark);

function resize() {
  const w = stage.clientWidth, h = stage.clientHeight;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(w, h, false);
  camera.aspect = w / Math.max(h, 1);
  camera.updateProjectionMatrix();
  dirty = true;
}
new ResizeObserver(resize).observe(stage);

// ---------------------------------------------------------------- the tour

let tour = null;
let places = [];                // the tour's photo positions that visitors may see
let byId = new Map();
let mesh = null;
let cut = null;                 // hides the ceiling when looking from outside
let bounds = null;

const state = {
  view: 'walk',
  pos: new THREE.Vector3(), yaw: 0, pitch: 0,                 // walking
  target: new THREE.Vector3(), dist: 12, az: -60, el: 52,     // from outside
  glide: null,
  place: null,
};

function showMessage(title, html) {
  $('loading').hidden = true;
  $('bar').hidden = true;
  $('messageTitle').textContent = title;
  $('messageBody').innerHTML = html;
  $('message').hidden = false;
}

async function getJson(name, optional = false) {
  let response;
  try {
    response = await fetch(`${tourUrl}${name}`, { cache: 'no-cache' });
  } catch (err) {
    if (optional) return null;
    throw err;
  }
  if (!response.ok) {
    if (optional) return null;
    throw new Error(`${name}: ${response.status}`);
  }
  try {
    return await response.json();
  } catch (err) {
    if (optional) return null;
    throw err;
  }
}

function walkDirection(yaw, pitch) {
  const cp = Math.cos(rad(pitch));
  return new THREE.Vector3(cp * Math.cos(rad(yaw)), cp * Math.sin(rad(yaw)), Math.sin(rad(pitch)));
}

function orbitPosition() {
  const ce = Math.cos(rad(state.el));
  return new THREE.Vector3(
    state.target.x + state.dist * ce * Math.cos(rad(state.az)),
    state.target.y + state.dist * ce * Math.sin(rad(state.az)),
    state.target.z + state.dist * Math.sin(rad(state.el)));
}

// where the camera should be for the current state (when no glide is running)
function restPose() {
  const pose = { pos: new THREE.Vector3(), quat: new THREE.Quaternion() };
  const probe = new THREE.PerspectiveCamera();
  probe.up.set(0, 0, 1);
  if (state.view === 'walk') {
    pose.pos.copy(state.pos);
    probe.position.copy(state.pos);
    probe.lookAt(state.pos.clone().add(walkDirection(state.yaw, state.pitch)));
  } else {
    pose.pos.copy(orbitPosition());
    probe.position.copy(pose.pos);
    probe.lookAt(state.target);
  }
  pose.quat.copy(probe.quaternion);
  return pose;
}

function applyCamera(now) {
  const g = state.glide;
  if (g) {
    const u = clamp((now - g.t0) / g.ms, 0, 1);
    const e = u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2;      // ease in and out
    camera.position.lerpVectors(g.from.pos, g.to.pos, e);
    camera.quaternion.slerpQuaternions(g.from.quat, g.to.quat, e);
    if (u >= 1) state.glide = null;
    dirty = true;
  } else {
    const pose = restPose();
    camera.position.copy(pose.pos);
    camera.quaternion.copy(pose.quat);
  }
  camera.updateMatrixWorld();
}

// change the state through `change`, and move the camera there smoothly
function glideTo(change, ms = 900) {
  const from = { pos: camera.position.clone(), quat: camera.quaternion.clone() };
  change();
  const to = restPose();
  const far = from.pos.distanceTo(to.pos);
  state.glide = reduceMotion ? null
    : { from, to, t0: performance.now(), ms: clamp(ms * (0.6 + far / 8), 350, 1600) };
  dirty = true;
  afterMove();
}

function nearestPlace(point) {
  let best = null, bestD = Infinity;
  for (const p of places) {
    const d = Math.hypot(p.position[0] - point.x, p.position[1] - point.y);
    if (d < bestD) { best = p; bestD = d; }
  }
  return best;
}

function afterMove() {
  if (state.view === 'walk') {
    const near = nearestPlace(state.pos);
    if (near !== state.place) {
      state.place = near;
      $('placeName').textContent = near ? near.label : '';
      for (const b of $('stripList').querySelectorAll('button')) {
        b.setAttribute('aria-current', String(near && b.dataset.id === near.id));
      }
    }
  } else {
    state.place = null;
    $('placeName').textContent = 'From outside';
    for (const b of $('stripList').querySelectorAll('button')) b.setAttribute('aria-current', 'false');
  }
  const here = state.place || nearestPlace(state.view === 'walk' ? state.pos : state.target);
  const query = tourParam ? `?tour=${encodeURIComponent(tourParam)}` : '';
  // the photo tour says where it lives when it opens this page (on the office server it is not index.html)
  const back = params.get('back');
  const home = back && back.startsWith('/') && !back.startsWith('//') && !back.includes('\\') ? back : `index.html${query}`;
  $('backLink').href = `${home}${here ? `#${encodeURIComponent(here.id)}` : ''}`;
  if (cut) {
    const want = state.view === 'orbit';
    if (cut.parent !== (want ? mesh : null)) {
      if (want) mesh.add(cut); else mesh.remove(cut);
    }
  }
}

function goToPlace(place, ms) {
  glideTo(() => {
    state.view = 'walk';
    stage.dataset.view = 'walk';
    setPressed();
    state.pos.set(place.position[0], place.position[1], place.position[2]);
    state.yaw = place.view ?? place.heading ?? 0;
    state.pitch = 0;
  }, ms);
  history.replaceState(null, '', `${location.pathname}${location.search}#${encodeURIComponent(place.id)}`);
}

function setView(view) {
  if (view === state.view) return;
  glideTo(() => {
    if (view === 'orbit') {
      // keep looking at where you were standing
      state.target.set(state.pos.x, state.pos.y, tour.floorZ ?? 0);
      const c = bounds.getCenter(new THREE.Vector3());
      state.target.lerp(new THREE.Vector3(c.x, c.y, tour.floorZ ?? 0), 0.65);
      state.az = state.yaw + 180;
      state.el = 52;
      state.dist = fitDistance();
    } else {
      const near = nearestPlace(state.target) || places[0];
      if (near) {
        state.pos.set(near.position[0], near.position[1], near.position[2]);
        state.yaw = near.view ?? near.heading ?? 0;
      }
      state.pitch = 0;
    }
    state.view = view;
    stage.dataset.view = view;
    setPressed();
  }, 1100);
}

function fitDistance() {
  const size = bounds.getSize(new THREE.Vector3());
  const half = 0.5 * Math.hypot(size.x, size.y);
  const v = rad(FOV) / 2;
  const h = Math.atan(Math.tan(v) * camera.aspect);
  return clamp(half / Math.tan(Math.min(v, h)) * 1.05, 4, 120);
}

function setPressed() {
  $('walkBtn').setAttribute('aria-pressed', String(state.view === 'walk'));
  $('orbitBtn').setAttribute('aria-pressed', String(state.view === 'orbit'));
  canvas.setAttribute('aria-label', state.view === 'walk'
    ? '3D view. Drag to look around. Use the arrow keys or W A S D to move.'
    : '3D view from outside. Drag to turn it, scroll to zoom, hold Shift and drag to slide it.');
}

// ------------------------------------------------------------- place marks

const marks = [];

function buildMarks() {
  marksLayer.textContent = '';
  marks.length = 0;
  for (const place of places) {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'mark';
    el.setAttribute('aria-label', `Go to ${place.label}`);
    const name = document.createElement('span');
    name.textContent = place.label;
    el.append(name);
    el.addEventListener('click', () => goToPlace(place));
    marksLayer.append(el);
    marks.push({ place, el, at: new THREE.Vector3(place.position[0], place.position[1], (tour.floorZ ?? 0) + 0.02) });
  }
}

const projected = new THREE.Vector3();
function placeMarks() {
  const w = stage.clientWidth, h = stage.clientHeight;
  const linked = state.view === 'walk' && state.place ? new Set(state.place.links || []) : null;
  const eye = camera.position;
  for (const m of marks) {
    let show = !state.glide;
    if (show && linked) show = linked.has(m.place.id);      // only places in plain sight of where you stand
    if (show && state.view === 'walk') {
      const flat = Math.hypot(m.at.x - eye.x, m.at.y - eye.y);
      show = flat > 0.7 && flat < 9;
    }
    if (show) {
      projected.copy(m.at).project(camera);
      show = projected.z > -1 && projected.z < 1 && Math.abs(projected.x) < 1.05 && Math.abs(projected.y) < 1.05;
    }
    m.el.hidden = !show;
    if (show) {
      const x = (projected.x * 0.5 + 0.5) * w, y = (-projected.y * 0.5 + 0.5) * h;
      const scale = state.view === 'walk'
        ? clamp(3.2 / Math.hypot(m.at.x - eye.x, m.at.y - eye.y, m.at.z - eye.z), 0.55, 1.25) : 0.8;
      m.el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) scale(${scale.toFixed(3)})`;
    }
  }
}

function buildStrip() {
  const list = $('stripList');
  list.textContent = '';
  for (const place of places) {
    const li = document.createElement('li');
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.id = place.id;
    if (place.thumb) {
      const img = document.createElement('img');
      img.loading = 'lazy';
      img.alt = '';
      img.src = `${tourUrl}panos/${encodeURIComponent(place.id)}/${place.thumb}`;
      b.append(img);
    }
    const name = document.createElement('span');
    name.textContent = place.label;
    b.append(name);
    b.addEventListener('click', () => goToPlace(place));
    li.append(b);
    list.append(li);
  }
}

// ------------------------------------------------------------------ moving

const keys = new Set();
const pointers = new Map();
let gesture = null;             // what the fingers or the mouse are doing right now
let hintShown = false;

function used() {
  if (hintShown) {
    $('hint').classList.add('gone');
    hintShown = false;
    setTimeout(() => { $('hint').hidden = true; }, 500);
  }
}

function degPerPixel() {
  return FOV / Math.max(stage.clientHeight, 1);
}

function keepInside() {
  if (!bounds) return;
  state.pos.x = clamp(state.pos.x, bounds.min.x - 1.5, bounds.max.x + 1.5);
  state.pos.y = clamp(state.pos.y, bounds.min.y - 1.5, bounds.max.y + 1.5);
  state.target.x = clamp(state.target.x, bounds.min.x - 2, bounds.max.x + 2);
  state.target.y = clamp(state.target.y, bounds.min.y - 2, bounds.max.y + 2);
}

function walkBy(forward, sideways) {
  const y = rad(state.yaw);
  state.pos.x += Math.cos(y) * forward + Math.sin(y) * sideways;
  state.pos.y += Math.sin(y) * forward - Math.cos(y) * sideways;
  keepInside();
  dirty = true;
  afterMove();
}

function panBy(dxPixels, dyPixels) {
  // slide the model under the pointer: one pixel is this many metres at the target
  const metres = 2 * state.dist * Math.tan(rad(FOV) / 2) / Math.max(stage.clientHeight, 1);
  const a = rad(state.az);
  const right = new THREE.Vector2(-Math.sin(a), Math.cos(a));          // screen right, on the ground
  const away = new THREE.Vector2(-Math.cos(a), -Math.sin(a));          // screen up, on the ground
  const lift = 1 / Math.max(Math.sin(rad(state.el)), 0.35);
  state.target.x += (-dxPixels * right.x + dyPixels * away.x * lift) * metres;
  state.target.y += (-dxPixels * right.y + dyPixels * away.y * lift) * metres;
  keepInside();
  dirty = true;
  afterMove();
}

function zoomBy(factor) {
  state.dist = clamp(state.dist * factor, 1.5, 150);
  dirty = true;
}

canvas.addEventListener('pointerdown', (e) => {
  canvas.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  state.glide = null;
  const pts = [...pointers.values()];
  if (pts.length === 2) {
    gesture = { kind: 'two', gap: Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y),
      mx: (pts[0].x + pts[1].x) / 2, my: (pts[0].y + pts[1].y) / 2 };
  } else {
    gesture = { kind: (e.button === 2 || e.shiftKey) && state.view === 'orbit' ? 'pan' : 'look', moved: 0 };
  }
  canvas.focus({ preventScroll: true });
  used();
});

canvas.addEventListener('pointermove', (e) => {
  const last = pointers.get(e.pointerId);
  if (!last || !gesture) return;
  const dx = e.clientX - last.x, dy = e.clientY - last.y;
  last.x = e.clientX;
  last.y = e.clientY;
  if (gesture.kind === 'two') {
    const pts = [...pointers.values()];
    if (pts.length < 2) return;
    const gap = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
    const mx = (pts[0].x + pts[1].x) / 2, my = (pts[0].y + pts[1].y) / 2;
    if (state.view === 'orbit') {
      zoomBy(gesture.gap / Math.max(gap, 1));
      panBy(mx - gesture.mx, my - gesture.my);
    } else {
      walkBy((gap - gesture.gap) * 0.012, 0);               // spread the fingers to walk forward
    }
    gesture.gap = gap;
    gesture.mx = mx;
    gesture.my = my;
    return;
  }
  gesture.moved += Math.abs(dx) + Math.abs(dy);
  const k = degPerPixel();
  if (gesture.kind === 'pan') {
    panBy(dx, dy);
  } else if (state.view === 'walk') {
    state.yaw += dx * k;                                     // the room follows the hand
    state.pitch = clamp(state.pitch + dy * k, -85, 85);
  } else {
    state.az -= dx * k * 1.6;
    state.el = clamp(state.el + dy * k * 1.6, 8, 88);
  }
  dirty = true;
});

function endPointer(e) {
  pointers.delete(e.pointerId);
  if (pointers.size === 0) gesture = null;
  else if (pointers.size === 1) gesture = { kind: 'look', moved: 99 };
}
canvas.addEventListener('pointerup', endPointer);
canvas.addEventListener('pointercancel', endPointer);
canvas.addEventListener('contextmenu', (e) => e.preventDefault());

canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  state.glide = null;
  const step = e.deltaMode === 1 ? e.deltaY * 30 : e.deltaY;
  if (state.view === 'walk') walkBy(-step * 0.004, 0);
  else zoomBy(Math.exp(step * 0.0012));
  used();
}, { passive: false });

// double click: walk to the spot under the pointer
const raycaster = new THREE.Raycaster();
canvas.addEventListener('dblclick', (e) => {
  if (!mesh || state.view !== 'walk') return;
  const r = canvas.getBoundingClientRect();
  raycaster.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1,
    -((e.clientY - r.top) / r.height) * 2 + 1), camera);
  raycaster.far = 30;
  const hits = raycaster.intersectObject(mesh, false);
  if (!hits.length) return;
  const hit = hits[0].point;
  const eye = state.pos.clone();
  const flat = new THREE.Vector2(hit.x - eye.x, hit.y - eye.y);
  const reach = flat.length();
  if (reach < 0.3) return;
  // a spot on the floor: stand on it. A wall or a thing: stop a step short of it.
  const onFloor = hit.z < (tour.floorZ ?? 0) + 0.25;
  const go = onFloor ? reach : Math.max(reach - 1.0, 0);
  flat.setLength(go);
  glideTo(() => {
    state.pos.x = eye.x + flat.x;
    state.pos.y = eye.y + flat.y;
    keepInside();
  }, 700);
});

window.addEventListener('keydown', (e) => {
  if (e.target instanceof HTMLElement && e.target.closest('a, input, textarea')) return;
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'w', 'a', 's', 'd', '+', '=', '-'].includes(k)) {
    keys.add(k);
    state.glide = null;
    dirty = true;
    used();
    e.preventDefault();
  } else if (k === 'Escape' && !$('strip').hidden) {
    togglePlaces(false);
  }
});
window.addEventListener('keyup', (e) => keys.delete(e.key.length === 1 ? e.key.toLowerCase() : e.key));
window.addEventListener('blur', () => keys.clear());

function moveWithKeys(dt, fast) {
  if (!keys.size) return;
  const has = (...names) => names.some((n) => keys.has(n));
  if (state.view === 'walk') {
    const speed = WALK_SPEED * (fast ? 2.4 : 1) * dt;
    const forward = (has('ArrowUp', 'w') ? 1 : 0) - (has('ArrowDown', 's') ? 1 : 0);
    const side = (has('d') ? 1 : 0) - (has('a') ? 1 : 0);
    const turn = (has('ArrowLeft') ? 1 : 0) - (has('ArrowRight') ? 1 : 0);
    state.yaw += turn * TURN_SPEED * dt;
    if (forward || side) walkBy(forward * speed, side * speed);
  } else {
    state.az += ((has('ArrowLeft', 'a') ? 1 : 0) - (has('ArrowRight', 'd') ? 1 : 0)) * TURN_SPEED * dt;
    state.el = clamp(state.el + ((has('ArrowUp', 'w') ? 1 : 0) - (has('ArrowDown', 's') ? 1 : 0)) * TURN_SPEED * 0.6 * dt, 8, 88);
    if (has('+', '=')) zoomBy(Math.exp(-1.2 * dt));
    if (has('-')) zoomBy(Math.exp(1.2 * dt));
  }
  dirty = true;
}

let shiftDown = false;
window.addEventListener('keydown', (e) => { if (e.key === 'Shift') shiftDown = true; });
window.addEventListener('keyup', (e) => { if (e.key === 'Shift') shiftDown = false; });

// ------------------------------------------------------------------ buttons

function togglePlaces(open = $('strip').hidden) {
  $('strip').hidden = !open;
  $('placesBtn').setAttribute('aria-pressed', String(open));
  stage.classList.toggle('strip-open', open);
}
$('placesBtn').addEventListener('click', () => togglePlaces());
$('walkBtn').addEventListener('click', () => setView('walk'));
$('orbitBtn').addEventListener('click', () => setView('orbit'));
$('fullBtn').addEventListener('click', () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen?.().catch(() => {});
});
if (!document.documentElement.requestFullscreen) $('fullBtn').hidden = true;

// --------------------------------------------------------------- each frame

let lastTime = performance.now();
let framesDrawn = 0;
function frame(now) {
  const dt = Math.min((now - lastTime) / 1000, 0.3);        // a slow frame still moves you a fair step
  lastTime = now;
  moveWithKeys(dt, shiftDown);
  if (dirty || state.glide) {
    dirty = false;
    applyCamera(now);
    renderer.render(scene, camera);
    placeMarks();
    framesDrawn += 1;
  }
  requestAnimationFrame(frame);
}

// -------------------------------------------------------------------- start

function megabytes(n) {
  return `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB`;
}

async function start() {
  resize();
  try {
    tour = await getJson('tour.json');
  } catch (err) {
    showMessage('No tour here', `Nothing could be read from <code>${tourUrl}</code>. Check the address.`);
    return;
  }
  const [notes, info] = await Promise.all([getJson('annotations.json', true), getJson('splat.json', true)]);

  const title = notes?.details?.title || tour.title || 'Tour';
  $('tourTitle').textContent = `${title} · 3D view`;
  document.title = `${title}, 3D view`;
  places = (tour.panos || [])
    .filter((p) => !notes?.places?.[p.id]?.hidden)
    .map((p) => ({ ...p, label: notes?.places?.[p.id]?.label || p.label || p.id }));
  byId = new Map(places.map((p) => [p.id, p]));

  const file = info?.file || 'splat.ply';
  const total = info?.bytes || 0;
  $('loadText').textContent = total ? megabytes(total) : '';
  mesh = new SplatMesh({
    url: `${tourUrl}${file}`,
    // full-precision positions: the default packing rounds them to about 4 mm at this distance from the origin
    extSplats: true,
    onProgress: (e) => {
      const all = e.lengthComputable ? e.total : total;
      if (all) {
        $('loadBar').style.width = `${Math.min(100, (e.loaded / all) * 100).toFixed(1)}%`;
        $('loadText').textContent = `${megabytes(e.loaded)} of ${megabytes(all)}`;
      } else {
        $('loadText').textContent = megabytes(e.loaded);
      }
    },
  });
  try {
    await mesh.initialized;
  } catch (err) {
    console.error(err);
    showMessage('No 3D view yet', `This tour has no splat file (<code>${file}</code>). A stand-in can be made from the `
      + `tour's own model with <code>python -m mantis_tour.splat from-model &lt;tour&gt;</code>. `
      + `<a href="index.html${tourParam ? `?tour=${encodeURIComponent(tourParam)}` : ''}">Back to the photo tour</a>`);
    return;
  }
  scene.add(mesh);

  // how big the place is: from the splat's own note, else the tour's model, else the photos
  const box = info?.bounds || tour.model?.bounds;
  bounds = new THREE.Box3();
  if (box) {
    bounds.set(new THREE.Vector3(...box[0]), new THREE.Vector3(...box[1]));
  } else {
    for (const p of places) bounds.expandByPoint(new THREE.Vector3(...p.position));
    bounds.expandByScalar(3);
  }

  // from outside, everything above this height is hidden so the rooms can be looked into
  const ceiling = tour.ceilingZ ?? bounds.max.z;
  const floor = tour.floorZ ?? bounds.min.z;
  const plane = new SplatEditSdf({ type: SplatEditSdfType.PLANE, opacity: 0, invert: true });
  plane.position.set(0, 0, floor + Math.max(0.72 * (ceiling - floor), ceiling - floor - 0.45));
  cut = new SplatEdit({ rgbaBlendMode: SplatEditRgbaBlendMode.MULTIPLY, softEdge: 0.06, sdfs: [plane] });

  // the note about what this model is
  const kind = $('kind');
  if (info?.kind === 'stand-in') {
    $('kindTitle').textContent = 'Stand-in, not a trained splat';
    $('kindText').textContent = 'Made from the scan\'s surface model. It shows the layout, '
      + 'not the picture quality a trained Gaussian splat will have.';
    kind.open = !matchMedia('(max-width: 640px)').matches;
    kind.hidden = false;
  } else if (info?.kind === 'trained') {
    kind.classList.add('trained');
    $('kindTitle').textContent = 'Gaussian splat';
    $('kindText').textContent = `${Number(info.count || 0).toLocaleString('en')} points, trained from the walk-through video.`;
    kind.hidden = false;
  }

  buildMarks();
  buildStrip();

  // where to begin: the address, else the owner's choice, else the tour's first place
  const wanted = byId.get(decodeURIComponent(location.hash.slice(1)));
  const first = wanted || byId.get(notes?.start?.pano) || byId.get(tour.start) || places[0];
  if (first) {
    state.pos.set(first.position[0], first.position[1], first.position[2]);
    state.yaw = (!wanted && first.id === notes?.start?.pano && Number.isFinite(notes.start.yaw))
      ? notes.start.yaw : (first.view ?? first.heading ?? 0);
  } else {
    const c = bounds.getCenter(new THREE.Vector3());
    state.pos.set(c.x, c.y, floor + 1.5);
  }
  const c = bounds.getCenter(new THREE.Vector3());
  state.target.set(c.x, c.y, floor);
  state.dist = fitDistance();
  if (params.get('view') === 'orbit' || !first) {
    state.view = 'orbit';
    stage.dataset.view = 'orbit';
  }
  setPressed();
  afterMove();

  $('loading').hidden = true;
  $('bar').hidden = false;
  const touch = matchMedia('(pointer: coarse)').matches;
  $('hint').textContent = touch
    ? 'Drag to look. Spread two fingers to walk. Tap a dot to go there.'
    : 'Drag to look. Arrow keys or W A S D to walk. Click a dot to go there.';
  $('hint').hidden = false;
  hintShown = true;
  setTimeout(used, 9000);

  dirty = true;
  requestAnimationFrame(frame);
  document.documentElement.dataset.state = 'ready';
}

// for tests and for the tour viewer, should it ever embed this page
window.mantisSplat = {
  state, camera, renderer, spark,
  get mesh() { return mesh; },
  get places() { return places; },
  get framesDrawn() { return framesDrawn; },
  goTo: (id) => { const p = byId.get(id); if (p) goToPlace(p); return Boolean(p); },
  setView,
  redraw: () => { dirty = true; },
};

start().catch((err) => {
  console.error(err);
  showMessage('The 3D view could not start', 'This browser may not support WebGL 2, or the splat file is damaged.');
});
