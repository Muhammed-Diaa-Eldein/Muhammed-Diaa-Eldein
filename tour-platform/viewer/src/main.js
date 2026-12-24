// Mantis Tours viewer.
// World frame, same as the pipeline: metres, Z up, yaw in degrees counter-clockwise from +X.

import * as THREE from '../vendor/three.module.min.js';
import { PanoLayer, preloadPreview } from './pano.js';
import { loadCloud, pickOnRay } from './cloud.js';
import { MiniMap } from './minimap.js';

const $ = (id) => document.getElementById(id);
const canvas = $('view');
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const rad = THREE.MathUtils.degToRad;
const clamp = THREE.MathUtils.clamp;

const LEAF = 0xe9f2dc, MANTIS = 0x9bd35a, AMBER = 0xffb84d;
const TAP = matchMedia('(pointer: coarse)').matches ? 'Tap' : 'Click';

const params = new URLSearchParams(location.search);
const checking = params.has('check');      // ?check adds the tool that draws the scan over the photos
let tourUrl = new URL(params.get('tour') || 'tour/', location.href).href;
if (!tourUrl.endsWith('/')) tourUrl += '/';

// ------------------------------------------------------------------ scene

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setClearColor(0x081712);
renderer.localClippingEnabled = true;

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(72, 1, 0.05, 1000);
camera.up.set(0, 0, 1);

const hotspots = new THREE.Group();     // rings on the floor, walk mode
const markers = new THREE.Group();      // one dot per photo, dollhouse mode
scene.add(hotspots, markers);
markers.visible = false;

let tour, byId, current, layer, minimap;
let cloud = null, cloudLoading = null;
let mode = 'walk';
let blend = 0;                          // 0 = standing in a photo, 1 = dollhouse
let busy = false;
let showPoints = false;

const view = { yaw: 0, pitch: 0, fov: 72 };
const eye = new THREE.Vector3();
const orbit = { target: new THREE.Vector3(), az: -62, polar: 50, dist: 14 };

function lookDirection(out) {
  const y = rad(view.yaw), p = rad(view.pitch);
  return out.set(Math.cos(p) * Math.cos(y), Math.cos(p) * Math.sin(y), Math.sin(p));
}

function orbitPosition(out) {
  const a = rad(orbit.az), p = rad(orbit.polar);
  return out.set(
    orbit.target.x + orbit.dist * Math.sin(p) * Math.cos(a),
    orbit.target.y + orbit.dist * Math.sin(p) * Math.sin(a),
    orbit.target.z + orbit.dist * Math.cos(p));
}

const _a = new THREE.Vector3(), _b = new THREE.Vector3(), _c = new THREE.Vector3();

function placeCamera() {
  const walkLook = lookDirection(_a).multiplyScalar(3).add(eye);
  if (blend === 0) {
    camera.position.copy(eye);
    camera.lookAt(walkLook);
    camera.fov = view.fov;
  } else {
    camera.position.lerpVectors(eye, orbitPosition(_b), blend);
    camera.lookAt(_c.lerpVectors(walkLook, orbit.target, blend));
    camera.fov = THREE.MathUtils.lerp(view.fov, 50, blend);
  }
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld();
}

// -------------------------------------------------------- render on demand

let queued = false;
function invalidate() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(frame);
}

function frame() {
  queued = false;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const ratio = renderer.getPixelRatio();
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
  }
  placeCamera();
  if (layer && blend < 1) layer.update(camera, canvas.height);
  renderer.render(scene, camera);
  placeTags();
  if (minimap && current) {
    minimap.set({ current: current.id, yaw: view.yaw, fov: view.fov, showCone: mode === 'walk' });
  }
}

function tween(ms, step) {
  return new Promise((resolve) => {
    if (reduceMotion || ms <= 0) { step(1); invalidate(); resolve(); return; }
    const t0 = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - t0) / ms);
      step(t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
      invalidate();
      if (t < 1) requestAnimationFrame(tick); else resolve();
    };
    requestAnimationFrame(tick);
  });
}

// --------------------------------------------------------- spots on the floor

function makeSpot(pano, filled) {
  const spot = new THREE.Group();
  spot.position.set(pano.position[0], pano.position[1], tour.floorZ + 0.02);
  spot.userData.pano = pano;
  const flat = { transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide };
  const ring = new THREE.Mesh(
    new THREE.RingGeometry(0.2, 0.27, 56),
    new THREE.MeshBasicMaterial({ color: LEAF, opacity: 0.95, ...flat }));
  const disc = new THREE.Mesh(
    new THREE.CircleGeometry(0.2, 56),
    new THREE.MeshBasicMaterial({ color: filled ? MANTIS : LEAF, opacity: filled ? 0.95 : 0.22, ...flat }));
  const reach = new THREE.Mesh(                    // a larger, unseen target that is easy to hit
    new THREE.CircleGeometry(0.5, 24),
    new THREE.MeshBasicMaterial({ opacity: 0, ...flat }));
  ring.renderOrder = disc.renderOrder = 100000;
  reach.renderOrder = 99999;
  spot.add(disc, ring, reach);
  spot.userData.ring = ring;
  spot.userData.reach = reach;
  return spot;
}

function clearGroup(group) {
  for (const spot of [...group.children]) {
    spot.traverse((o) => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose(); } });
    group.remove(spot);
  }
}

function buildHotspots() {
  clearGroup(hotspots);
  for (const id of current.links) hotspots.add(makeSpot(byId.get(id), false));
}

function buildMarkers() {
  clearGroup(markers);
  for (const pano of tour.panos) markers.add(makeSpot(pano, true));
}

const raycaster = new THREE.Raycaster();
const ndc = new THREE.Vector2();

function rayAt(event) {
  const r = canvas.getBoundingClientRect();
  ndc.set(((event.clientX - r.left) / r.width) * 2 - 1, -((event.clientY - r.top) / r.height) * 2 + 1);
  placeCamera();
  raycaster.setFromCamera(ndc, camera);
  return raycaster;
}

function spotAt(event) {
  const group = mode === 'walk' ? hotspots : markers;
  if (!group.visible) return null;
  const hits = rayAt(event).intersectObjects(group.children.map((s) => s.userData.reach), false);
  return hits.length ? hits[0].object.parent : null;
}

// ------------------------------------------------------------------ labels

const tags = new Set();          // { el, at: Vector3 }
const labels = $('labels');

function addTag(className, text, at) {
  const el = document.createElement('div');
  el.className = `tag ${className}`;
  el.textContent = text;
  labels.append(el);
  const tag = { el, at };
  tags.add(tag);
  return tag;
}

function removeTag(tag) {
  if (!tag) return;
  tag.el.remove();
  tags.delete(tag);
}

function placeTags() {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  for (const tag of tags) {
    _a.copy(tag.at).project(camera);
    const seen = _a.z < 1 && Math.abs(_a.x) < 1.2 && Math.abs(_a.y) < 1.2;
    tag.el.style.display = seen ? '' : 'none';
    if (seen) {
      tag.el.style.left = `${(_a.x * 0.5 + 0.5) * w}px`;
      tag.el.style.top = `${(-_a.y * 0.5 + 0.5) * h}px`;
    }
  }
}

let hovered = null, hoverTag = null;

function setHover(spot) {
  if (spot === hovered) return;
  if (hovered) {
    hovered.scale.setScalar(1);
    hovered.userData.ring.material.color.set(LEAF);
  }
  removeTag(hoverTag);
  hoverTag = null;
  hovered = spot;
  if (spot) {
    spot.scale.setScalar(1.18);
    spot.userData.ring.material.color.set(MANTIS);
    hoverTag = addTag('name', spot.userData.pano.label, spot.position);
  }
  canvas.classList.toggle('pointing', !!spot && !measure.on);
  invalidate();
}

// -------------------------------------------------------------------- hint

const hintEl = $('hint');
let hintTimer = 0;

function hint(text, ms = 0) {
  clearTimeout(hintTimer);
  hintEl.textContent = text;
  hintEl.hidden = !text;
  if (text && ms) hintTimer = setTimeout(() => { hintEl.hidden = true; }, ms);
}

// ------------------------------------------------------------ moving around

function updateWhere() {
  $('roomName').textContent = current.label;
  for (const b of $('roomList').querySelectorAll('button')) {
    b.setAttribute('aria-current', String(b.dataset.id === current.id));
  }
  try { history.replaceState(null, '', `#${current.id}`); } catch { /* some embedded frames do not allow it */ }
}

async function showPano(pano, ms) {
  const next = new PanoLayer(tourUrl, pano, invalidate);
  next.setOpacity(0);
  scene.add(next.group);
  await next.loadPreview();
  setHover(null);
  hotspots.visible = false;
  const from = eye.clone();
  const to = new THREE.Vector3().fromArray(pano.position);
  await tween(ms, (t) => {
    eye.lerpVectors(from, to, t);
    next.setOpacity(mode === 'walk' ? t : 0);
  });
  if (layer) layer.dispose();
  layer = next;
  current = pano;
  eye.copy(to);
  buildHotspots();
  hotspots.visible = mode === 'walk';
  updateWhere();
  for (const id of pano.links) preloadPreview(tourUrl, byId.get(id));
}

// Go to a photo. From the dollhouse this also drops you back into the walk-through.
async function visit(id) {
  const pano = byId.get(id);
  if (!pano || busy) return;
  busy = true;
  try {
    if (mode === 'walk') {
      if (pano !== current) {
        const far = eye.distanceTo(_a.fromArray(pano.position));
        await showPano(pano, Math.min(950, 420 + far * 80));
      }
    } else {
      if (pano !== current) await showPano(pano, 0);
      await setMode('walk', true);
    }
  } finally {
    busy = false;
    invalidate();
  }
}

function ensureCloud() {
  if (cloud) return Promise.resolve(cloud);
  if (!cloudLoading) {
    hint('Loading the scan…');
    cloudLoading = loadCloud(tourUrl + tour.cloud.file, tour.cloud).then((c) => {
      cloud = c;
      cloud.points.visible = false;
      cloud.points.renderOrder = 50000;          // over the photo, under the floor spots
      scene.add(cloud.points);
      const lo = tour.cloud.bounds[0], hi = tour.cloud.bounds[1];
      const ceiling = tour.ceilingZ ?? hi[2];
      cloud.cut = [new THREE.Plane(new THREE.Vector3(0, 0, -1), ceiling - 0.12)];
      orbit.target.set((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, tour.floorZ + 0.8);
      orbit.dist = 1.25 * Math.max(hi[0] - lo[0], hi[1] - lo[1], 6) / Math.min(1, camera.aspect * 1.15);
      hint('');
      return cloud;
    }).catch((err) => {
      cloudLoading = null;
      hint('The scan could not be loaded. Check your connection and try again.', 6000);
      throw err;
    });
  }
  return cloudLoading;
}

// The scan is shown two ways: in its own colours as the dollhouse, or as plain green dots
// over a photo, which makes any mismatch between photo and scan easy to see.
function stylePoints(overlay) {
  const m = cloud.points.material;
  m.vertexColors = !overlay;
  m.color.set(overlay ? MANTIS : 0xffffff);
  m.size = overlay ? 0.02 : 0.045;
  m.clippingPlanes = overlay ? null : cloud.cut;
  m.needsUpdate = true;
}

async function setMode(next, alreadyBusy = false) {
  if (next === mode || (busy && !alreadyBusy)) return;
  if (!alreadyBusy) busy = true;
  try {
    setHover(null);
    if (next === 'dollhouse') {
      await ensureCloud();
      mode = 'dollhouse';
      hotspots.visible = false;
      showPoints = false;
      $('pointsBtn').setAttribute('aria-pressed', 'false');
      stylePoints(false);
      cloud.points.material.opacity = 0;
      cloud.points.visible = true;
      await tween(1100, (t) => {
        blend = t;
        layer.setOpacity(1 - t);
        cloud.points.material.opacity = t;
      });
      layer.group.visible = false;
      markers.visible = true;
      hint(`Drag to turn the model. ${TAP} a green dot to step inside.`, 6000);
    } else {
      mode = 'walk';
      markers.visible = false;
      layer.group.visible = true;
      await tween(1100, (t) => {
        blend = 1 - t;
        layer.setOpacity(t);
        if (cloud) cloud.points.material.opacity = 1 - t;
      });
      if (cloud) cloud.points.visible = false;
      hotspots.visible = true;
      hint('');
    }
    $('walkBtn').setAttribute('aria-pressed', String(mode === 'walk'));
    $('dollBtn').setAttribute('aria-pressed', String(mode === 'dollhouse'));
    $('pointsBtn').hidden = !checking || mode !== 'walk';
  } finally {
    if (!alreadyBusy) busy = false;
    invalidate();
  }
}

async function togglePoints() {
  if (busy || mode !== 'walk') return;
  await ensureCloud();
  showPoints = !showPoints;
  stylePoints(true);
  cloud.points.material.opacity = 0.75;
  cloud.points.visible = showPoints;
  $('pointsBtn').setAttribute('aria-pressed', String(showPoints));
  hint(showPoints ? 'The green dots are the scan. They should sit exactly on the walls and furniture in the photo.' : '', 7000);
  invalidate();
}

// ----------------------------------------------------------------- measure

const measure = { on: false, first: null, tags: [], ends: [] };
let measureDots = null, measureLines = null;

function dotTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  g.beginPath(); g.arc(32, 32, 26, 0, Math.PI * 2);
  g.fillStyle = '#fff'; g.fill();
  g.lineWidth = 6; g.strokeStyle = 'rgba(42,26,0,0.9)'; g.stroke();
  return new THREE.CanvasTexture(c);
}

function drawMeasure() {
  if (!measureDots) {
    measureDots = new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({
      size: 13, sizeAttenuation: false, color: AMBER, map: dotTexture(), transparent: true,
      depthTest: false, depthWrite: false,
    }));
    measureLines = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({
      color: AMBER, transparent: true, depthTest: false, depthWrite: false,
    }));
    measureDots.renderOrder = 100002;
    measureLines.renderOrder = 100001;
    measureDots.frustumCulled = measureLines.frustumCulled = false;
    scene.add(measureLines, measureDots);
  }
  const dots = [...measure.ends];
  if (measure.first) dots.push(measure.first);
  // a fresh attribute each time: the library's setFromPoints cannot grow or shrink an existing one
  const flat = (points) => new THREE.Float32BufferAttribute(points.flatMap((p) => [p.x, p.y, p.z]), 3);
  measureDots.geometry.setAttribute('position', flat(dots));
  measureLines.geometry.setAttribute('position', flat(measure.ends));
  invalidate();
}

function clearMeasure() {
  measure.first = null;
  measure.ends = [];
  measure.tags.forEach(removeTag);
  measure.tags = [];
  if (measureDots) drawMeasure();
}

async function setMeasure(on) {
  if (on) await ensureCloud();
  measure.on = on;
  $('measureBtn').setAttribute('aria-pressed', String(on));
  canvas.classList.toggle('measuring', on);
  if (on) hint(`${TAP} two points to measure between them.`);
  else { clearMeasure(); hint(''); }
}

function measureClick(event) {
  const ray = rayAt(event).ray;
  const p = pickOnRay(cloud.xyz, cloud.count, ray.origin, ray.direction);
  if (!p) { hint(`Nothing was scanned there. ${TAP} a wall, the floor or furniture.`); return; }
  if (!measure.first) {
    measure.first = p;
    hint(`Now ${TAP.toLowerCase()} the second point.`);
  } else {
    const a = measure.first, length = a.distanceTo(p);
    measure.ends.push(a, p);
    measure.tags.push(addTag('length', `${length.toFixed(2)} m`, a.clone().add(p).multiplyScalar(0.5)));
    measure.first = null;
    hint(`${TAP} two more points to measure again. Turn Measure off to clear.`);
  }
  drawMeasure();
}

// ------------------------------------------------------------------- input

const pointers = new Map();
let drag = null, pinch = null;

function pinchState() {
  const [p, q] = [...pointers.values()];
  return { d: Math.hypot(p.x - q.x, p.y - q.y), x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 };
}

function zoom(factor) {
  if (mode === 'walk') view.fov = clamp(view.fov * factor, 25, 95);
  else orbit.dist = clamp(orbit.dist * factor, 2, 90);
  invalidate();
}

function panOrbit(dx, dy) {
  const a = rad(orbit.az);
  const k = orbit.dist * 2 * Math.tan(rad(25)) / canvas.clientHeight;
  orbit.target.x += (Math.sin(a) * dx - Math.cos(a) * dy) * k;
  orbit.target.y += (-Math.cos(a) * dx - Math.sin(a) * dy) * k;
}

canvas.addEventListener('pointerdown', (e) => {
  canvas.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (pointers.size === 1) {
    drag = { x: e.clientX, y: e.clientY, travelled: 0, pan: e.button === 2 || e.shiftKey };
  } else if (pointers.size === 2) {
    pinch = pinchState();
    if (drag) drag.travelled = 99;
  }
});

canvas.addEventListener('pointermove', (e) => {
  if (!pointers.has(e.pointerId)) {
    if (!busy) setHover(spotAt(e));
    return;
  }
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (pointers.size === 2 && pinch) {
    const now = pinchState();
    zoom(pinch.d / Math.max(now.d, 1));
    if (mode === 'dollhouse') panOrbit(now.x - pinch.x, now.y - pinch.y);
    pinch = now;
    return;
  }
  if (!drag || busy) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  drag.x = e.clientX; drag.y = e.clientY;
  drag.travelled += Math.abs(dx) + Math.abs(dy);
  if (drag.travelled < 5) return;
  canvas.classList.add('dragging');
  if (mode === 'walk') {
    const perPixel = view.fov / canvas.clientHeight;
    view.yaw += dx * perPixel;
    view.pitch = clamp(view.pitch + dy * perPixel, -85, 85);
  } else if (drag.pan) {
    panOrbit(dx, dy);
  } else {
    orbit.az -= dx * 0.35;
    orbit.polar = clamp(orbit.polar - dy * 0.35, 4, 86);
  }
  invalidate();
});

function release(e) {
  if (!pointers.has(e.pointerId)) return;
  pointers.delete(e.pointerId);
  canvas.classList.remove('dragging');
  if (pointers.size < 2) pinch = null;
  const wasClick = drag && drag.travelled < 5 && pointers.size === 0 && e.type === 'pointerup';
  if (pointers.size === 0) drag = null;
  if (!wasClick || busy) return;
  if (measure.on) { measureClick(e); return; }
  const spot = spotAt(e);
  if (spot) visit(spot.userData.pano.id);
}
canvas.addEventListener('pointerup', release);
canvas.addEventListener('pointercancel', release);
canvas.addEventListener('pointerleave', () => { if (!pointers.size) setHover(null); });
canvas.addEventListener('contextmenu', (e) => e.preventDefault());
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  zoom(Math.exp(clamp(e.deltaY, -120, 120) * 0.0016));
}, { passive: false });

canvas.addEventListener('keydown', (e) => {
  const walk = mode === 'walk';
  if (e.key === 'ArrowLeft') walk ? (view.yaw += 8) : (orbit.az -= 8);
  else if (e.key === 'ArrowRight') walk ? (view.yaw -= 8) : (orbit.az += 8);
  else if (e.key === 'ArrowUp') walk ? (view.pitch = clamp(view.pitch + 6, -85, 85)) : (orbit.polar = clamp(orbit.polar - 6, 4, 86));
  else if (e.key === 'ArrowDown') walk ? (view.pitch = clamp(view.pitch - 6, -85, 85)) : (orbit.polar = clamp(orbit.polar + 6, 4, 86));
  else if (e.key === '+' || e.key === '=') zoom(0.9);
  else if (e.key === '-') zoom(1.1);
  else return;
  e.preventDefault();
  invalidate();
});

$('walkBtn').addEventListener('click', () => setMode('walk'));
$('dollBtn').addEventListener('click', () => setMode('dollhouse'));
$('measureBtn').addEventListener('click', () => setMeasure(!measure.on));
$('pointsBtn').addEventListener('click', togglePoints);

const roomButton = $('roomButton'), roomList = $('roomList');
function openRooms(open) {
  roomList.hidden = !open;
  roomButton.setAttribute('aria-expanded', String(open));
}
roomButton.addEventListener('click', () => openRooms(roomList.hidden));
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') openRooms(false); });
document.addEventListener('pointerdown', (e) => {
  if (!roomList.hidden && !e.target.closest('.where')) openRooms(false);
});

$('planToggle').addEventListener('click', () => {
  const planCanvas = $('planCanvas');
  planCanvas.hidden = !planCanvas.hidden;
  $('planToggle').textContent = planCanvas.hidden ? 'Show plan' : 'Hide plan';
  $('planToggle').setAttribute('aria-expanded', String(!planCanvas.hidden));
  if (!planCanvas.hidden) minimap.draw();
});

window.addEventListener('resize', invalidate);
window.addEventListener('hashchange', () => {
  const id = decodeURIComponent(location.hash.slice(1));
  if (byId?.has(id) && id !== current?.id) visit(id);
});

// ------------------------------------------------------------------- start

function fail(title, body) {
  $('messageTitle').textContent = title;
  $('messageBody').textContent = body;
  $('message').hidden = false;
}

async function start() {
  let response;
  try {
    response = await fetch(`${tourUrl}tour.json`);
  } catch {
    response = null;
  }
  if (!response || !response.ok) {
    fail('This tour could not be opened',
      `No tour file was found at ${tourUrl}tour.json. Check the link, or build the tour again.`);
    return;
  }
  tour = await response.json();
  if (tour.format !== 'mantis-tour' || !tour.panos?.length) {
    fail('This tour has no photos', 'The tour file was read, but it lists no photos. Build the tour again.');
    return;
  }
  if (!tour.panos[0].tiles) {
    fail('This tour has positions but no pictures',
      'It was built with the option that skips cutting the photos. Build it again without that option.');
    return;
  }
  byId = new Map(tour.panos.map((p) => [p.id, p]));
  document.title = `${tour.title} | Mantis Tours`;
  $('tourTitle').textContent = tour.title;

  for (const pano of tour.panos) {
    const li = document.createElement('li');
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.id = pano.id;
    b.textContent = pano.label;
    b.addEventListener('click', () => { openRooms(false); visit(pano.id); });
    li.append(b);
    roomList.append(li);
  }

  $('pointsBtn').hidden = !checking || !tour.cloud;
  if (!tour.cloud) {
    document.querySelector('.views').hidden = true;
    $('measureBtn').hidden = true;
  }
  minimap = new MiniMap($('planCanvas'), tour, tourUrl, visit);
  buildMarkers();

  const first = byId.get(decodeURIComponent(location.hash.slice(1))) || byId.get(tour.start) || tour.panos[0];
  eye.fromArray(first.position);
  view.yaw = first.heading;
  if (first.links.length) {                         // start by facing the way onward
    const onward = byId.get(first.links[0]).position;
    view.yaw = THREE.MathUtils.radToDeg(Math.atan2(onward[1] - first.position[1], onward[0] - first.position[0]));
  }
  busy = true;
  await showPano(first, 0);
  busy = false;
  hint(first.links.length ? `Drag to look around. ${TAP} a ring on the floor to move.` : 'Drag to look around.', 7000);
  invalidate();
}

start();
