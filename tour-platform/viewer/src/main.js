// Mantis Tours viewer.
// World frame, same as the pipeline: metres, Z up, yaw in degrees counter-clockwise from +X.

import * as THREE from '../vendor/three.module.min.js';
import { PanoLayer, preloadPreview } from './pano.js';
import { Space, setLod } from './depth.js';
import { useRenderer } from './pictures.js';
import { MiniMap } from './minimap.js';
import { Notes } from './notes.js';
import { Editor } from './editor.js';

const $ = (id) => document.getElementById(id);
const canvas = $('view');
const stage = $('stage');
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const coarse = matchMedia('(pointer: coarse)').matches;
const rad = THREE.MathUtils.degToRad;
const deg = THREE.MathUtils.radToDeg;
const clamp = THREE.MathUtils.clamp;
const smooth = (a, b, t) => { const x = clamp((t - a) / (b - a), 0, 1); return x * x * (3 - 2 * x); };

const LEAF = 0xeef3e6, MANTIS = 0xa6dc5f, AMBER = 0xf2b04a;
const TAP = coarse ? 'Tap' : 'Click';

const params = new URLSearchParams(location.search);
const wantsCheck = params.has('test') || location.hash === '#test';      // some hosts pass on only the part after #
// The server gives every build of a tour its own address, so its files can be kept by the browser for good.
const buildAddress = document.documentElement.dataset.tour;
let tourUrl = new URL(params.get('tour') || buildAddress || 'tour/', location.href).href;
if (!tourUrl.endsWith('/')) tourUrl += '/';
// The owner's tools open with ?edit. A page can also offer the Visitor / Owner switch to everyone
// by putting data-mode-switch on <html>, which is how the demo shows both sides.
const checking = params.has('check');   // ?check draws the scan's shape over the photo, to confirm they line up
// set on the page when it is shown inside another site's frame that blocks downloads and has its own share link
const embedded = document.documentElement.hasAttribute('data-embedded');
const canSwitchMode = document.documentElement.hasAttribute('data-mode-switch') || params.has('edit');
let owner = params.has('edit');

// ------------------------------------------------------------------ scene

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, stencil: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setClearColor(0x000000, 0);
useRenderer(renderer);
// A phone may take the graphics memory back while the page is in the background. Everything on
// screen is gone then, so the page starts again at the same spot.
canvas.addEventListener('webglcontextlost', (e) => e.preventDefault());
canvas.addEventListener('webglcontextrestored', () => location.reload());

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(72, 1, 0.05, 1000);
camera.up.set(0, 0, 1);

const hotspots = new THREE.Group();     // rings on the floor, inside view
const markers = new THREE.Group();      // one disc per place, dollhouse and floor plan
const lines = new THREE.Group();        // measurements, shown only while the measuring tool is open
lines.visible = false;
const house = new THREE.Group();        // every photo as a mesh: the dollhouse
const model = new THREE.Group();        // the dollhouse and the floor colour under it
model.add(house);
scene.add(model, hotspots, markers, lines);
model.visible = markers.visible = false;

let tour, byId, notes, space, minimap, editor;
let current, layer;
let mode = 'inside';                    // 'inside' | 'doll' | 'plan'
let blend = 0;                          // 0 = standing in a photo, 1 = looking at the model from outside
let moving = false;
let passing = false;
let incoming = null;        // the photo being walked to, so its sharp tiles are there on arrival
let started = false;
const meshesInFlight = [];              // photo meshes drawn while moving between two photos

const view = { yaw: 0, pitch: 0, fov: 72 };
const eye = new THREE.Vector3();
const orbit = { target: new THREE.Vector3(), az: -60, polar: 52, dist: 14, fov: 45 };

const editing = () => owner;
const shown = (pano) => editing() || !notes.hidden(pano);
const places = () => tour.panos.filter(shown);
const linksOf = (pano) => pano.links.map((id) => byId.get(id)).filter(shown);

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

const _a = new THREE.Vector3(), _b = new THREE.Vector3(), _c = new THREE.Vector3(), _d = new THREE.Vector3();

function placeCamera() {
  const walkLook = lookDirection(_a).multiplyScalar(3).add(eye);
  if (blend === 0) {
    camera.position.copy(eye);
    camera.lookAt(walkLook);
    camera.fov = view.fov;
  } else {
    camera.position.lerpVectors(eye, orbitPosition(_b), blend);
    camera.lookAt(_c.lerpVectors(walkLook, orbit.target, smooth(0, 0.85, blend)));
    camera.fov = THREE.MathUtils.lerp(view.fov, orbit.fov, blend);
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
  if (!w || !h) return;
  const ratio = renderer.getPixelRatio();
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
  }
  placeCamera();
  if (layer && layer.group.visible) layer.update(camera, canvas.height);
  if (incoming && incoming.group.visible) incoming.update(camera, canvas.height);
  if (checkMesh) checkMesh.visible = blend === 0 && !moving;
  if (cursor.on) {
    // the ring keeps its size on screen; zoomed right in, a visitor is looking at a detail and it only hides it
    reticle.scale.setScalar(reticle.userData.size * Math.tan(rad(view.fov) / 2) / Math.tan(rad(36)));
    reticle.visible = (Boolean(tool) || view.fov > 40) && !moving && mode === 'inside';
  }
  for (const m of meshesInFlight) setLod(m, camera, canvas.height);
  if (model.visible) for (const m of house.children) if (!m.userData.model) setLod(m, camera, canvas.height);
  renderer.render(scene, camera);
  placeLabels();
  placePins();
  if (minimap && current) {
    minimap.set({ current: current.id, yaw: view.yaw, fov: view.fov, showCone: mode === 'inside' });
  }
}

let tweenRun = 0;
function tween(ms, step, ease = true) {
  const run = ++tweenRun;
  return new Promise((resolve) => {
    if (reduceMotion || ms <= 0) { step(1); invalidate(); resolve(true); return; }
    const t0 = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - t0) / ms);
      step(ease === 'in' ? t * t : ease === 'out' ? 1 - (1 - t) * (1 - t)
        : ease ? (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2) : t);
      invalidate();
      if (t < 1) requestAnimationFrame(tick); else resolve(run === tweenRun);
    };
    requestAnimationFrame(tick);
  });
}

// ------------------------------------------------------- rings and markers

function makeSpot(pano, filled) {
  const spot = new THREE.Group();
  spot.position.set(pano.position[0], pano.position[1], tour.floorZ + 0.02);
  spot.userData.pano = pano;
  const flat = { transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide };
  const ring = new THREE.Mesh(
    new THREE.RingGeometry(0.2, 0.255, 64),
    new THREE.MeshBasicMaterial({ color: LEAF, opacity: 0.95, ...flat }));
  const disc = new THREE.Mesh(
    new THREE.CircleGeometry(0.2, 64),
    new THREE.MeshBasicMaterial({ color: filled ? MANTIS : LEAF, opacity: filled ? 0.9 : 0.2, ...flat }));
  const reach = new THREE.Mesh(                    // a larger, unseen target that is easy to hit
    new THREE.CircleGeometry(0.5, 24),
    new THREE.MeshBasicMaterial({ opacity: 0, ...flat }));
  ring.renderOrder = disc.renderOrder = 100000;
  reach.renderOrder = 99999;
  spot.add(disc, ring, reach);
  Object.assign(spot.userData, { ring, disc, reach });
  return spot;
}

function clearGroup(group) {
  for (const child of [...group.children]) {
    child.traverse((o) => { if (o.isMesh || o.isLine) { o.geometry.dispose(); o.material.dispose(); } });
    group.remove(child);
  }
}

function buildHotspots() {
  clearGroup(hotspots);
  for (const pano of linksOf(current)) hotspots.add(makeSpot(pano, false));
  dimHiddenSpots();
}

// A ring whose spot on the floor is hidden behind furniture is drawn fainter.
function dimHiddenSpots() {
  const depth = space.depthNow(current);
  for (const spot of hotspots.children) {
    const seen = !depth || depth.sees(spot.position, 0.25);
    spot.userData.ring.material.opacity = seen ? 0.95 : 0.45;
    spot.userData.disc.material.opacity = seen ? 0.2 : 0.08;
  }
}

function buildMarkers() {
  clearGroup(markers);
  for (const pano of places()) {
    const spot = makeSpot(pano, true);
    spot.scale.setScalar(0.8);
    markers.add(spot);
  }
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
  const group = mode === 'inside' ? hotspots : markers;
  if (!group.visible) return null;
  const hits = rayAt(event).intersectObjects(group.children.map((s) => s.userData.reach), false);
  return hits.length ? hits[0].object.parent : null;
}

// ------------------------------------------------------- labels over the view

const labels = new Set();          // { el, at: Vector3 }
const overlay = $('overlay');

function addLabel(className, text, at) {
  const el = document.createElement('div');
  el.className = `label ${className}`;
  el.textContent = text;
  overlay.append(el);
  const label = { el, at };
  labels.add(label);
  return label;
}

function removeLabel(label) {
  if (!label) return;
  label.el.remove();
  labels.delete(label);
}

function project(at) {
  _a.copy(at).project(camera);
  if (_a.z >= 1 || Math.abs(_a.x) > 1.15 || Math.abs(_a.y) > 1.15) return null;
  return [(_a.x * 0.5 + 0.5) * canvas.clientWidth, (-_a.y * 0.5 + 0.5) * canvas.clientHeight];
}

function placeLabels() {
  for (const label of labels) {
    const at = label.show === false ? null : project(label.at);
    label.el.style.display = at ? '' : 'none';
    if (at) label.el.style.transform = `translate(${at[0]}px, ${at[1]}px)`;
  }
}

let hovered = null, hoverLabel = null;

function setHover(spot) {
  if (spot === hovered) return;
  if (hovered) {
    hovered.scale.setScalar(mode === 'inside' ? 1 : 0.8);
    hovered.userData.ring.material.color.set(LEAF);
  }
  removeLabel(hoverLabel);
  hoverLabel = null;
  hovered = spot;
  if (spot) {
    spot.scale.setScalar(mode === 'inside' ? 1.18 : 1);
    spot.userData.ring.material.color.set(MANTIS);
    hoverLabel = addLabel('name', notes.label(spot.userData.pano), spot.position);
  }
  canvas.classList.toggle('pointing', !!spot && !tool);
  invalidate();
}

// ---------------------------------------------------- the cursor on surfaces

const reticle = new THREE.Group();
{
  const flat = { transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide };
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.82, 1, 64), new THREE.MeshBasicMaterial({ color: LEAF, opacity: 0.9, ...flat }));
  const fill = new THREE.Mesh(new THREE.CircleGeometry(0.82, 64), new THREE.MeshBasicMaterial({ color: LEAF, opacity: 0.14, ...flat }));
  ring.renderOrder = fill.renderOrder = 99000;
  reticle.add(fill, ring);
  reticle.userData = { ring, fill };
  reticle.visible = false;
  scene.add(reticle);
}
const cursor = { point: new THREE.Vector3(), normal: new THREE.Vector3(), on: false };

/** Where the pointer touches the room, read from the current photo's distance picture. */
function surfaceAt(event, point, normal) {
  const depth = current && space.depthNow(current);
  if (!depth || mode !== 'inside' || moving) return false;
  const ray = rayAt(event).ray;
  depth.hit(ray.direction, point, normal);
  return true;
}

function moveReticle(event) {
  cursor.on = !coarse && !dragging && !hovered && surfaceAt(event, cursor.point, cursor.normal);
  reticle.visible = cursor.on;
  if (cursor.on) {
    const dist = cursor.point.distanceTo(eye);
    reticle.position.copy(cursor.point).addScaledVector(cursor.normal, 0.01);
    reticle.quaternion.setFromUnitVectors(_d.set(0, 0, 1), cursor.normal);
    reticle.userData.size = clamp(dist * 0.035, 0.035, 0.22) * (tool ? 0.55 : 1);
    const color = tool ? AMBER : LEAF;
    reticle.userData.ring.material.color.set(color);
    reticle.userData.fill.material.color.set(color);
  }
  invalidate();
}

// ----------------------------------------------------------- hint and toast

const hintEl = $('hint');
let hintTimer = 0;
function hint(text, ms = 0) {
  clearTimeout(hintTimer);
  hintEl.textContent = text;
  hintEl.hidden = !text;
  if (text && ms) hintTimer = setTimeout(() => { hintEl.hidden = true; }, ms);
}

let toastTimer = 0;
function toast(text) {
  clearTimeout(toastTimer);
  $('toast').textContent = text;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 2600);
}

// ------------------------------------------------------------ moving around

function updateWhere() {
  $('tourTitle').textContent = notes.title(tour);
  $('placeName').textContent = mode === 'inside' ? notes.label(current) : (mode === 'doll' ? 'Dollhouse' : 'Floor plan');
  for (const li of $('stripList').children) li.firstChild.setAttribute('aria-current', String(li.dataset.id === current.id));
  const here = $('stripList').querySelector('[aria-current="true"]');
  if (here && !$('strip').hidden) here.scrollIntoView({ block: 'nearest', inline: 'center', behavior: reduceMotion ? 'auto' : 'smooth' });
  if (started) {
    try { history.replaceState(null, '', `#${current.id}`); } catch { /* some embedded frames do not allow it */ }
  }
  editor?.placeChanged();
}

// The scan check: lines every 25 cm of distance from the camera, drawn over the photo. Where the
// scan and the photo agree, the lines bend and break exactly at the edges of walls and furniture.
let checkMesh = null;

async function showCheck(pano) {
  if (checkMesh) { scene.remove(checkMesh); checkMesh.material.dispose(); checkMesh = null; }
  const [depth, faces] = await Promise.all([space.depth(pano), space.textures(pano, false)]);
  if (!depth || current !== pano) return;
  checkMesh = space.mesh(pano, depth, faces);
  checkMesh.material.uniforms.contours.value = true;
  Object.assign(checkMesh.material, { transparent: true, depthTest: false, depthWrite: false });
  checkMesh.renderOrder = 90000;
  scene.add(checkMesh);
  invalidate();
}

function arrive(pano, nextLayer) {
  if (layer && layer !== nextLayer) layer.dispose();
  layer = nextLayer;
  current = pano;
  eye.fromArray(pano.position);
  layer.group.visible = blend === 0;
  layer.setOpacity(1);
  buildHotspots();
  if (!passing) updateWhere();          // a place we only walk through is not announced
  space.depth(pano).then(() => { if (current === pano) { dimHiddenSpots(); invalidate(); } });
  if (checking) showCheck(pano);
  if (!passing) getReady(pano);
  invalidate();
}

const idle = (fn) => (window.requestIdleCallback ? requestIdleCallback(fn, { timeout: 1500 }) : setTimeout(fn, 300));
const pause = (ms) => new Promise((done) => setTimeout(done, ms));
const thrifty = Boolean(navigator.connection?.saveData);        // the visitor asked for less data

/**
 * What to fetch after arriving somewhere, in the order a visitor is likely to need it. What is on
 * screen comes first; the places one step away next; the model of the whole flat last.
 */
async function getReady(pano) {
  const still = () => current === pano && !moving;
  while (moving && current === pano) await pause(50);          // called at the last step of a walk
  for (let i = 0; i < 40 && still() && !layer.status().ready; i++) await pause(100);      // sharp tiles on screen
  await space.depth(pano);
  // the model is for the whole visit, so it is fetched even when the visitor has already moved on
  if (tour.model && !thrifty) setTimeout(() => idle(() => space.model(tour.model).then(() => idle(warmUp))), still() ? 400 : 0);
  if (!still()) return;
  const near = linksOf(pano)
    .map((p) => [p, Math.hypot(p.position[0] - pano.position[0], p.position[1] - pano.position[1])])
    .sort((p, q) => p[1] - q[1]).slice(0, thrifty ? 1 : 4).map(([p]) => p);
  for (const p of near) { preloadPreview(tourUrl, p); space.depth(p); }
  await Promise.all(near.map((p) => space.depth(p)));
  if (!still()) return;
  for (const p of near.slice(0, 2)) {
    if (!still() || thrifty) return;
    await new Promise((done) => idle(done));
    await space.textures(p, true).catch(() => {});
  }
}

/** The first walk would otherwise wait while the graphics card prepares the program that draws it. */
let warmed = null;
async function warmUp() {
  const solid = space.modelReady, depth = space.depthNow(current);
  if (warmed || !solid || !depth) return;
  const faces = await space.textures(current, true).catch(() => null);
  if (!faces || warmed) return;
  const part = { pano: current, depth, faces };
  warmed = space.walkMesh(solid, part, part);          // kept, so the program stays ready
  warmed.material.transparent = true;                  // as in a walk: this is part of which program it is
  if (renderer.extensions.has('KHR_parallel_shader_compile')) await renderer.compileAsync(warmed, camera, scene);
  else renderer.compile(warmed, camera, scene);
}

function newLayer(pano) {
  const next = new PanoLayer(tourUrl, pano, invalidate);
  next.group.visible = false;
  scene.add(next.group);
  return next;
}

/** One step to a neighbouring photo through real space: both photos are drawn as 3D shapes on the way. */
/** The model painted from two photos, with its pictures already on the graphics card, so the first frame of a walk does not stall. */
function walkPair(solid, a, b) {
  const walk = space.walkMesh(solid, a, b);
  walk.material.transparent = true;        // only so that it is drawn after the photos behind it
  walk.renderOrder = 80000;
  for (const u of Object.values(walk.material.uniforms)) if (u.value?.isTexture) renderer.initTexture(u.value);
  return walk;
}

/** The pictures to walk with: the sharp set if it is here or nearly here, otherwise the small one. */
async function walkPictures(pano, patience = 350) {
  const sharp = space.textures(pano, true).catch(() => null);
  const got = await Promise.race([sharp, pause(patience).then(() => null)]);
  return got ?? space.textures(pano, false);
}

async function hop(pano, { ease = true, ms: wantMs = null, onStep = null, ready = null } = {}) {
  const from = current, fromLayer = layer;
  const slow = ready ? 0 : setTimeout(() => hint('Loading the next place'), 600);
  const next = ready?.layer ?? newLayer(pano);
  const pictures = (p) => (ready ? space.textures(p, !coarse) : walkPictures(p));
  let got;
  try {
    got = await Promise.all([space.depth(from), space.depth(pano), pictures(from), pictures(pano), ready ? null : next.loadPreview()]);
  } catch (err) {
    if (!ready) next.dispose();
    throw err;
  } finally {
    if (slow) { clearTimeout(slow); if (hintEl.textContent === 'Loading the next place') hint(''); }
  }
  const [dA, dB, fA, fB] = got;
  const p0 = eye.clone(), p1 = new THREE.Vector3().fromArray(pano.position);
  const ms = wantMs ?? clamp(520 + p0.distanceTo(p1) * 130, 600, 1150);
  incoming = next;

  const solid = space.modelReady;          // if it has not arrived yet, the walk does not wait for it
  if (solid && dA && dB && !reduceMotion) {
    // One real model of the place, painted from both photos. Behind it, for windows and anything
    // the scanner never reached, the two photos themselves cross-fade.
    fA.held = fB.held = true;
    const walk = ready?.walk ?? walkPair(solid, { pano: from, depth: dA, faces: fA }, { pano, depth: dB, faces: fB });
    meshesInFlight.push(walk);
    scene.add(walk);
    next.group.visible = true;
    next.setOpacity(0);
    await tween(ms, (t) => {
      eye.lerpVectors(p0, p1, t);
      const k = smooth(0.08, 0.92, t);
      walk.material.uniforms.mixT.value = k;
      // sharp at both ends, a little soft in the middle, where the eye is moving fastest and the
      // two photos disagree most about thin things like shelves and lamp stands
      walk.userData.soften = 1 + 1.2 * Math.sin(Math.PI * t) ** 2;
      next.setOpacity(k);
      fromLayer.group.position.copy(eye);      // the photos behind the model stay infinitely far away
      next.group.position.copy(eye);
      onStep?.(t);
    }, ease);
    next.group.position.copy(p1);
    for (const m of meshesInFlight.splice(0)) { scene.remove(m); m.material.dispose(); }
    if (!ready) fA.held = fB.held = false;      // a longer walk lets go of its pictures at the end
  } else if (dA && dB && !reduceMotion) {
    fA.held = fB.held = true;
    // Five layers, all cut from the two photos' 3D shapes:
    //   the place we are going to, pushed back, as a backdrop with no holes;
    //   the same without its stretched triangles, which also marks where it is trustworthy;
    //   the place we are leaving, solid wherever the destination is not trustworthy,
    //   and fading out everywhere else.
    const layerOf = (p, depth, faces, clean, order) => {
      const m = space.mesh(p, depth, faces);
      m.material.uniforms.dropStretched.value = clean;
      m.renderOrder = order;
      return m;
    };
    const mark = (m, func, ref, replace) => {
      Object.assign(m.material, {
        stencilWrite: true, stencilFunc: func, stencilRef: ref,
        stencilZPass: replace ? THREE.ReplaceStencilOp : THREE.KeepStencilOp,
      });
    };
    const backdrop = layerOf(pano, dB, fB, false, 1);
    backdrop.material.uniforms.pull.value = 1.6;
    const b = layerOf(pano, dB, fB, true, 2);
    mark(b, THREE.AlwaysStencilFunc, 1, true);
    const aDepth = layerOf(from, dA, fA, true, 3);     // fills only the depth buffer, so `a` never shows through itself
    aDepth.material.colorWrite = false;
    const aSolid = layerOf(from, dA, fA, true, 4);
    mark(aSolid, THREE.EqualStencilFunc, 0, false);
    const a = layerOf(from, dA, fA, true, 5);
    a.material.transparent = true;
    mark(a, THREE.EqualStencilFunc, 1, false);
    for (const m of [aDepth, aSolid, a]) m.material.uniforms.pull.value = 0.97;
    aSolid.material.depthWrite = a.material.depthWrite = false;
    meshesInFlight.push(backdrop, b, aDepth, aSolid, a);
    scene.add(...meshesInFlight);
    fromLayer.group.visible = false;
    await tween(ms, (t) => {
      eye.lerpVectors(p0, p1, t);
      a.material.uniforms.opacity.value = 1 - smooth(0.1, 0.8, t);
      onStep?.(t);
    }, ease);
    for (const m of meshesInFlight.splice(0)) { scene.remove(m); m.material.dispose(); }
    fA.held = fB.held = false;
  } else {
    next.group.visible = true;
    next.setOpacity(0);
    await tween(reduceMotion ? 0 : 420, (t) => { eye.lerpVectors(p0, p1, t); next.setOpacity(t); onStep?.(t); });
  }
  incoming = null;
  arrive(pano, next);
}

function beginMove() {
  moving = true;
  setHover(null);
  cursor.on = reticle.visible = false;
  closeCard();
}

/** Walk to the photo next door. */
async function walkTo(pano) {
  if (moving || pano === current || mode !== 'inside') return;
  beginMove();
  try { await hop(pano); } catch (err) { stayed(err); } finally { moving = false; }
}

/** The pictures of the next place did not arrive: stay here, say why, and leave everything working. */
function stayed(err) {
  console.warn('That place could not be loaded:', err);
  stopPlaying();
  hint(navigator.onLine === false ? 'You are offline. Connect to the internet to go on.'
    : 'That place did not load. Check the connection and try again.', 5000);
}

/** The walkable way to a photo that is not next door, if it is short enough to be worth walking. */
function routeTo(target, maxHops = 4, maxLength = 15) {
  const far = (p, q) => Math.hypot(p.position[0] - q.position[0], p.position[1] - q.position[1], p.position[2] - q.position[2]);
  const length = new Map([[current, 0]]), hops = new Map([[current, 0]]), before = new Map();
  const open = [current];
  while (open.length) {
    open.sort((p, q) => length.get(p) - length.get(q));
    const p = open.shift();
    if (p === target) break;
    if (hops.get(p) >= maxHops) continue;
    for (const q of linksOf(p)) {
      const d = length.get(p) + far(p, q);
      if (d >= (length.get(q) ?? Infinity) || d > maxLength) continue;
      length.set(q, d); hops.set(q, hops.get(p) + 1); before.set(q, p);
      if (!open.includes(q)) open.push(q);
    }
  }
  if (!before.has(target)) return null;
  const path = [];
  for (let p = target; p !== current; p = before.get(p)) path.unshift(p);
  return path;
}

/** Walk through several photos in one unbroken movement. */
async function walkAlong(path, { face = true } = {}) {
  if (moving || mode !== 'inside') return;
  beginMove();
  // have every photo on the way ready first, so the walk never waits in the middle;
  // on a slow connection that takes too long, and melting across is the better answer
  const chain = [current, ...path];
  const layers = path.map((p) => newLayer(p));
  const loaded = Promise.all([
    Promise.all(chain.map((p) => space.depth(p))),
    Promise.all(chain.map((p) => space.textures(p, !coarse))),      // five sharp sets at once are too much for a phone
    ...layers.map((l) => l.loadPreview()),
  ]);
  loaded.catch(() => {});
  const got = await Promise.race([loaded.catch(() => null), pause(900).then(() => null)]);
  const solid = space.modelReady;
  if (!got || !solid || got[0].some((d) => !d)) {
    for (const l of layers) l.dispose();
    moving = false;
    return jumpTo(path[path.length - 1], { face });
  }
  const [depths, faces] = got;
  for (const f of faces) f.held = true;                 // none of them may be dropped half way
  const walks = path.map((p, i) => walkPair(solid,
    { pano: chain[i], depth: depths[i], faces: faces[i] }, { pano: p, depth: depths[i + 1], faces: faces[i + 1] }));
  const stops = [current, ...path].map((p) => new THREE.Vector3().fromArray(p.position));
  const lengths = path.map((_, i) => stops[i].distanceTo(stops[i + 1]));
  const total = lengths.reduce((a, b) => a + b, 0) || 1;
  const target = path[path.length - 1];
  const y0 = view.yaw, dy = face ? ((((target.view ?? target.heading) - y0 + 540) % 360) - 180) : 0;
  const p0 = view.pitch;
  // the whole walk takes between one and two seconds; speeding up and slowing down take twice
  // as long per metre as the steady part, so the speed never jumps between steps
  const whole = clamp(900 + total * 110, 1100, 2100);
  const weight = lengths.map((d, i) => d * (i === 0 || i === path.length - 1 ? 2 : 1));
  const weights = weight.reduce((a, b) => a + b, 0) || 1;
  let done = 0;
  for (let i = 0; i < path.length; i++) {
    const first = i === 0, last = i === path.length - 1;
    passing = !last;
    const start = done / total, share = lengths[i] / total;
    await hop(path[i], {
      ease: first && last ? true : first ? 'in' : last ? 'out' : false,
      ms: whole * weight[i] / weights,
      ready: { layer: layers[i], walk: walks[i] },
      onStep: (t) => {
        const k = smooth(0, 1, start + share * t);
        view.yaw = y0 + dy * k;
        if (face) view.pitch = p0 * (1 - k);
      },
    });
    done += lengths[i];
  }
  for (const f of faces) f.held = false;
  moving = false;
}

// A still copy of the view, laid over the stage: it lets one place melt into another that is too
// far to walk to.
const still = document.createElement('canvas');
still.className = 'still';
stage.append(still);
let stillTimer = 0;
function freeze() {
  clearTimeout(stillTimer);
  frame();                                             // draw now, so there is a picture to copy
  still.width = canvas.width;
  still.height = canvas.height;
  still.getContext('2d').drawImage(canvas, 0, 0);
  still.classList.remove('melt');
  still.classList.add('on');
}
function melt() {
  void still.offsetWidth;                              // so the fade starts from fully shown
  still.classList.add('melt');
  stillTimer = setTimeout(() => still.classList.remove('on', 'melt'), 560);
}

/** Go to a photo that is too far to walk to: the view melts into the new place. */
async function jumpTo(pano, { face = true } = {}) {
  if (moving || pano === current) return;
  beginMove();
  const next = newLayer(pano);
  const faces = await next.loadPreview();
  if (!faces) { next.dispose(); moving = false; stayed('no pictures'); return; }
  if (!reduceMotion) freeze();
  if (face) { view.yaw = pano.view ?? pano.heading; view.pitch = 0; }
  arrive(pano, next);
  if (!reduceMotion) { frame(); melt(); }
  moving = false;
}

/** Go to a photo that is not next door: walk if the way is short, otherwise melt across. */
function travelTo(pano, options) {
  const path = mode === 'inside' && !reduceMotion && space.modelReady ? routeTo(pano) : null;
  return path ? walkAlong(path, options) : jumpTo(pano, options);
}

function goTo(pano, options) {
  if (!pano || pano === current) return Promise.resolve();
  if (mode !== 'inside') return enter(pano);
  return current.links.includes(pano.id) ? walkTo(pano) : travelTo(pano, options);
}

/** The neighbour that best matches "go over there". */
function placeToward(x, y) {
  const hx = current.position[0], hy = current.position[1];
  const dx = x - hx, dy = y - hy, dist = Math.hypot(dx, dy);
  if (dist < 0.5) return null;
  let best = null, bestScore = Infinity;
  for (const p of linksOf(current)) {
    const px = p.position[0] - hx, py = p.position[1] - hy, d = Math.hypot(px, py);
    const cos = (px * dx + py * dy) / (d * dist);
    if (cos < 0.62) continue;
    const left = Math.hypot(x - p.position[0], y - p.position[1]);
    if (left > dist + 0.3) continue;
    const score = left + (1 - cos) * 3;
    if (score < bestScore) { best = p; bestScore = score; }
  }
  return best;
}

function placeAhead(sign) {
  const y = rad(view.yaw);
  return placeToward(current.position[0] + Math.cos(y) * 3 * sign, current.position[1] + Math.sin(y) * 3 * sign);
}

// ------------------------------------------------- dollhouse and floor plan

let houseBuilt = null;
const ceiling = () => tour.ceilingZ ?? tour.floorZ + 2.6;
let planWalls = null;

/** Put the surface model in the dollhouse. Asked again on every visit to it, in case it failed to load before. */
let modelLost = false;
const NO_MODEL = 'The model did not load. Check the connection, go inside and open it again.';
function addModel() {
  modelLost = false;
  if (!tour.model || house.children.some((m) => m.userData.model)) return;
  if (!space.modelReady) hint('Loading the model');
  space.model(tour.model).then((solid) => {
    if (!solid) {
      modelLost = true;
      if (mode !== 'inside') hint(NO_MODEL, 6000);
      return;
    }
    if (house.children.some((m) => m.userData.model)) return;
    house.add(space.houseMesh(solid));
    if (mode !== 'inside' && hintEl.textContent === 'Loading the model') hint('');
    invalidate();
  });
}

function buildHouse() {
  addModel();
  if (houseBuilt) return houseBuilt;
  const list = tour.model ? [] : tour.panos.filter((p) => p.depth);
  let done = 0;
  houseBuilt = Promise.all(list.map(async (pano) => {
    const [depth, faces] = await Promise.all([space.depth(pano), space.textures(pano, false)]);
    if (!depth) return;
    // Seen from outside, the walls and ceiling nearest the camera face away from it and are not
    // drawn, which is what opens the model up.
    const mesh = space.mesh(pano, depth, faces, { detail: coarse ? 'coarse' : 'fine' });
    const u = mesh.material.uniforms;
    u.nearWins.value = 0.004;
    u.dropStretched.value = true;
    u.maxRange.value = 6;
    mesh.visible = shown(pano);
    house.add(mesh);
    done++;
    if (mode !== 'inside') hint(done < list.length ? `Building the model, ${done} of ${list.length}` : '');
    invalidate();
  }));
  const plan = tour.floorplan;
  if (plan) {
    const w = plan.width * plan.metresPerPixel, h = plan.height * plan.metresPerPixel;
    if (plan.floor) {
      // The floor's colour as the scanner saw it, under everything: floor that no photo saw
      // (under a wardrobe, behind a bed) shows this and not a hole.
      new THREE.TextureLoader().load(tourUrl + plan.floor, (map) => {
        map.colorSpace = THREE.SRGBColorSpace;
        const under = new THREE.Mesh(
          new THREE.PlaneGeometry(w, h),
          new THREE.MeshBasicMaterial({ map, color: 0xcfcfcf, alphaTest: 0.5, depthWrite: false, depthTest: false }));
        under.position.set(plan.origin[0] + w / 2, plan.origin[1] - h / 2, tour.floorZ);
        under.renderOrder = -10;
        model.add(under);
        invalidate();
      });
    }
    new THREE.TextureLoader().load(tourUrl + plan.image, (map) => {
      map.colorSpace = THREE.SRGBColorSpace;
      planWalls = new THREE.Mesh(
        new THREE.PlaneGeometry(w, h),
        new THREE.MeshBasicMaterial({ map, color: 0x06110d, transparent: true, opacity: 0, depthTest: false, depthWrite: false }));
      planWalls.position.set(plan.origin[0] + w / 2, plan.origin[1] - h / 2, ceiling());
      planWalls.renderOrder = 90000;
      planWalls.visible = false;
      scene.add(planWalls);
    });
  }
  return houseBuilt;
}

/** The model painted with the photo the visitor stands in: makes leaving and entering a photo seamless. */
async function photoOnModel(pano) {
  const solid = tour.model ? await space.model(tour.model) : null;
  const [depth, faces] = await Promise.all([space.depth(pano), walkPictures(pano)]);
  if (!solid || !depth) return null;
  const part = { pano, depth, faces };
  const mesh = space.walkMesh(solid, part, part);
  Object.assign(mesh.material, { transparent: true, depthWrite: false, polygonOffset: true,
    polygonOffsetFactor: -1, polygonOffsetUnits: -2 });
  mesh.material.uniforms.onlySeen.value = true;
  mesh.renderOrder = 80001;
  meshesInFlight.push(mesh);
  scene.add(mesh);
  return mesh;
}

function dropFlight() {
  for (const m of meshesInFlight.splice(0)) { scene.remove(m); m.material.dispose(); }
}

/** Keep the orbiting camera above the ceiling, so the model is always seen open from the top. */
function clampOrbit() {
  const lift = (ceiling() + 0.5 - orbit.target.z) / orbit.dist;
  const most = deg(Math.acos(clamp(lift, 0.1, 0.98)));
  orbit.polar = clamp(orbit.polar, 6, Math.min(78, most));
}

function houseBox() {
  const xs = tour.panos.map((p) => p.position[0]), ys = tour.panos.map((p) => p.position[1]);
  let x0 = Math.min(...xs) - 2, x1 = Math.max(...xs) + 2, y0 = Math.min(...ys) - 2, y1 = Math.max(...ys) + 2;
  const plan = tour.floorplan;
  if (plan) {
    x0 = plan.origin[0] + 0.4; y1 = plan.origin[1] - 0.4;
    x1 = plan.origin[0] + plan.width * plan.metresPerPixel - 0.4;
    y0 = plan.origin[1] - plan.height * plan.metresPerPixel + 0.4;
  }
  return { x0, x1, y0, y1, w: x1 - x0, h: y1 - y0 };
}

function orbitFor(which) {
  const box = houseBox();
  const aspect = camera.aspect || 1.6;
  const target = new THREE.Vector3((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2, tour.floorZ + 0.4);
  if (which === 'plan') {
    const fov = 20;
    const half = Math.max(box.h / 2, box.w / 2 / aspect) * 1.26;
    target.y -= half * 0.1;                  // sit a little high on the screen, clear of the bar
    return { target, az: -90, polar: 0.6, fov, dist: half / Math.tan(rad(fov / 2)) };
  }
  const fov = 45;
  const radius = Math.hypot(box.w, box.h) / 2;
  return { target, az: orbit.az, polar: 52, fov, dist: radius / Math.tan(rad(fov / 2)) * 1.02 / Math.min(1, aspect * 0.95) };
}

const roomLabels = [];

function buildRoomLabels() {
  for (const l of roomLabels.splice(0)) removeLabel(l);
  const rooms = new Map();
  for (const p of places()) {
    const name = notes.label(p).split(',')[0].trim();
    if (!rooms.has(name)) rooms.set(name, []);
    rooms.get(name).push(p);
  }
  for (const [name, list] of rooms) {
    const at = new THREE.Vector3();
    for (const p of list) at.add(_a.fromArray(p.position));
    at.divideScalar(list.length).setZ(tour.floorZ + 0.05);
    const label = addLabel('room', name, at);
    label.show = mode !== 'inside';
    roomLabels.push(label);
  }
}

function syncViewButtons() {
  $('insideBtn').setAttribute('aria-pressed', String(mode === 'inside'));
  $('dollBtn').setAttribute('aria-pressed', String(mode === 'doll'));
  $('planBtn').setAttribute('aria-pressed', String(mode === 'plan'));
  stage.dataset.view = mode;
  for (const l of roomLabels) l.show = mode !== 'inside';
}

async function setMode(next) {
  if (moving || next === mode) return;
  if (next === 'inside') { await enter(current); return; }
  if (!tour.panos.some((p) => p.depth)) { toast('This tour has no 3D scan, so there is no model to show.'); return; }
  stopPlaying();
  setTool(null);
  moving = true;
  setHover(null);
  cursor.on = reticle.visible = false;
  closeCard();
  const wasInside = mode === 'inside';
  mode = next;
  syncViewButtons();
  updateWhere();
  buildHouse();
  const to = orbitFor(next);
  if (wasInside) {
    // fly out backwards from where the visitor is looking
    if (next === 'doll') to.az = view.yaw + 180 + 25;
    Object.assign(orbit, to);
    const over = reduceMotion ? null : await photoOnModel(current).catch(() => null);
    model.visible = true;
    layer.group.visible = false;
    hotspots.visible = false;
    await tween(1250, (t) => {
      blend = t;
      if (over) over.material.uniforms.opacity.value = 1 - smooth(0.05, 0.55, t);
    });
    dropFlight();
  } else {
    const from = { ...orbit, target: orbit.target.clone() };
    if (next === 'doll') to.az = from.az === -90 ? -60 : from.az;
    await tween(900, (t) => {
      orbit.target.lerpVectors(from.target, to.target, t);
      for (const k of ['az', 'polar', 'fov', 'dist']) orbit[k] = THREE.MathUtils.lerp(from[k], to[k], t);
      if (planWalls) planWalls.material.opacity = next === 'plan' ? t : 1 - t;
    });
  }
  blend = 1;
  if (planWalls) {
    planWalls.visible = next === 'plan';
    planWalls.material.opacity = next === 'plan' ? 1 : 0;
    if (wasInside && next === 'plan') tween(300, (t) => { planWalls.material.opacity = t; });
  }
  buildMarkers();
  markers.visible = true;
  moving = false;
  if (modelLost) hint(NO_MODEL, 6000);
  else hint(next === 'doll' ? `Drag to turn the model. ${TAP} a spot to stand there.` : `${TAP} a spot to stand there.`, 4200);
  invalidate();
}

/** From the model back into a photo. */
async function enter(pano) {
  if (moving || mode === 'inside') return;
  moving = true;
  setHover(null);
  hint('');
  closeCard();
  markers.visible = false;
  if (planWalls) planWalls.visible = false;
  if (pano !== current || !layer) {
    const next = newLayer(pano);
    const faces = await next.loadPreview();
    if (!faces && layer) {                 // stay with the model, which is all here
      next.dispose();
      markers.visible = true;
      if (planWalls) planWalls.visible = mode === 'plan';
      moving = false;
      stayed('no pictures');
      invalidate();
      return;
    }
    arrive(pano, next);
  }
  layer.group.visible = false;
  hotspots.visible = false;
  placeCamera();
  const toward = Math.atan2(pano.position[1] - camera.position.y, pano.position[0] - camera.position.x);
  view.yaw = mode === 'plan' ? (pano.view ?? pano.heading) : deg(toward);
  view.pitch = 0;
  mode = 'inside';
  syncViewButtons();
  updateWhere();
  const over = reduceMotion ? null : await photoOnModel(pano).catch(() => null);
  if (over) over.material.uniforms.opacity.value = 0;
  await tween(1150, (t) => {
    blend = 1 - t;
    if (over) over.material.uniforms.opacity.value = smooth(0.45, 0.95, t);
  });
  dropFlight();
  blend = 0;
  model.visible = false;
  layer.group.visible = true;
  hotspots.visible = true;
  moving = false;
  invalidate();
}

// ------------------------------------------------------------------ notes

const pins = $('pins');
const pinEls = new Map();            // note id -> { el, at }
let openNote = null;

function buildPins() {
  for (const { el } of pinEls.values()) el.remove();
  pinEls.clear();
  for (const note of notes.data.notes) {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'pin';
    el.setAttribute('aria-label', note.title || 'Note');
    el.innerHTML = '<span></span>';
    el.addEventListener('click', (e) => { e.stopPropagation(); showNote(note.id); });
    pins.append(el);
    const normal = Array.isArray(note.normal) ? new THREE.Vector3().fromArray(note.normal) : null;
    pinEls.set(note.id, { el, at: new THREE.Vector3().fromArray(note.position), normal, note, from: null, seen: true });
  }
  invalidate();
}

/** Which way the surface under a note faces. Older notes do not say, so the photo they were made in is asked. */
function pinNormal(pin) {
  if (pin.normal) return pin.normal;
  const pano = byId.get(pin.note.pano), depth = pano && space.depthNow(pano);
  if (!depth) return null;
  const point = new THREE.Vector3(), normal = new THREE.Vector3();
  const dir = pin.at.clone().sub(depth.origin), d = dir.length();
  if (Math.abs(depth.hit(dir.divideScalar(d), point, normal) - d) < 0.1) pin.normal = normal;
  return pin.normal;
}

/** Whether a note can be seen depends only on the photo, so it is worked out once per photo. */
function pinSeen(pin, depth) {
  if (pin.from !== depth || !pin.normal) {
    const normal = pinNormal(pin);
    pin.seen = normal ? depth.seesOn(pin.at, normal) : depth.sees(pin.at, 0.06, 0.02);
    pin.from = depth;
  }
  return pin.seen;
}

function placePins() {
  const depth = current && space.depthNow(current);
  for (const [id, pin] of pinEls) {
    let at = moving && mode === 'inside' ? null : project(pin.at);
    if (at && mode === 'inside' && current.depth && (!depth || !pinSeen(pin, depth))) at = null;     // not before it is known
    pin.el.style.display = at ? '' : 'none';
    if (at) pin.el.style.transform = `translate(${at[0]}px, ${at[1]}px)`;
    pin.el.classList.toggle('open', id === openNote);
    if (id === openNote) placeCard(at);
  }
}

function placeCard(at) {
  const card = $('noteCard');
  if (!at) { card.hidden = true; return; }
  card.hidden = false;
  if (matchMedia('(max-width: 640px)').matches) { card.style.transform = ''; return; }
  const w = card.offsetWidth, h = card.offsetHeight;
  const x = clamp(at[0] + 22, 12, canvas.clientWidth - w - 12);
  const y = clamp(at[1] - h / 2, 70, canvas.clientHeight - h - 90);
  card.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
}

function showNote(id) {
  const pin = pinEls.get(id);
  if (!pin) return;
  if (editing()) { editor.selectNote(id); openNote = id; invalidate(); return; }
  const note = pin.note;
  openNote = id;
  $('noteTitle').textContent = note.title || 'Note';
  $('noteText').textContent = note.text || '';
  $('noteText').hidden = !note.text;
  const link = $('noteLink');
  link.hidden = !note.link;
  if (note.link) {
    link.href = note.link;
    link.textContent = note.linkLabel || 'Open the link';
  }
  invalidate();
}

function closeCard() {
  if (!openNote) return;
  openNote = null;
  $('noteCard').hidden = true;
  invalidate();
}
$('noteClose').addEventListener('click', closeCard);

/** Turn to face a point, walking to a photo that can see it if this one cannot. */
async function lookAtPoint(point, from) {
  const pano = from && byId.get(from);
  if (mode !== 'inside') await enter(pano || current);
  else if (pano && pano !== current) await goTo(pano, { face: false });
  const d = _a.copy(point).sub(eye);
  const yaw = deg(Math.atan2(d.y, d.x)), pitch = clamp(deg(Math.atan2(d.z, Math.hypot(d.x, d.y))), -80, 80);
  const y0 = view.yaw, p0 = view.pitch;
  const dy = ((yaw - y0 + 540) % 360) - 180;
  await tween(500, (t) => { view.yaw = y0 + dy * t; view.pitch = p0 + (pitch - p0) * t; });
}

// --------------------------------------------------------------- measuring

let tool = null;                       // null | 'measure' | 'note'
const measure = { first: null, rubber: null };
const drawn = [];                      // { line, label, id }

function drawMeasure(a, b, id = null) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute([a.x, a.y, a.z, b.x, b.y, b.z], 3));
  const line = new THREE.Line(geometry, new THREE.LineBasicMaterial({ color: AMBER, depthTest: false, transparent: true }));
  line.renderOrder = 98000;
  const ends = new THREE.Points(geometry, new THREE.PointsMaterial({
    color: AMBER, size: 9, sizeAttenuation: false, depthTest: false, transparent: true }));
  ends.renderOrder = 98001;
  line.add(ends);
  lines.add(line);
  const mid = a.clone().add(b).multiplyScalar(0.5);
  const label = addLabel('length', `${a.distanceTo(b).toFixed(2)} m`, mid);
  const item = { line, label, id, a: a.clone(), b: b.clone() };
  drawn.push(item);
  invalidate();
  return item;
}

function eraseMeasure(item) {
  lines.remove(item.line);
  item.line.geometry.dispose();
  item.line.material.dispose();
  removeLabel(item.label);
  drawn.splice(drawn.indexOf(item), 1);
  invalidate();
}

function buildMeasures() {
  for (const item of drawn.filter((d) => d.id)) eraseMeasure(item);
  for (const m of notes.data.measures) {
    drawMeasure(new THREE.Vector3().fromArray(m.a), new THREE.Vector3().fromArray(m.b), m.id);
  }
}

function measureClick(event) {
  const point = new THREE.Vector3();
  if (!surfaceAt(event, point, null)) { hint('The 3D scan of this spot is still loading.', 2500); return; }
  if (!measure.first) {
    measure.first = point;
    hint(`${TAP} the second point.`);
    return;
  }
  const a = measure.first, b = point;
  measure.first = null;
  if (measure.rubber) { eraseMeasure(measure.rubber); measure.rubber = null; }
  if (editing()) {
    notes.addMeasure(a.toArray().map((v) => +v.toFixed(3)), b.toArray().map((v) => +v.toFixed(3)), current.id);
    hint('Kept. Visitors see it when they open the measuring tool.', 3200);
  } else {
    drawMeasure(a, b);
    hint(`${a.distanceTo(b).toFixed(2)} m. ${TAP} to measure again.`);
  }
}

function measureHover(event) {
  if (!measure.first) return;
  const point = new THREE.Vector3();
  if (!surfaceAt(event, point, null)) return;
  if (measure.rubber) eraseMeasure(measure.rubber);
  measure.rubber = drawMeasure(measure.first, point);
}

function setTool(next) {
  if (tool === next) return;
  tool = next;
  measure.first = null;
  if (measure.rubber) { eraseMeasure(measure.rubber); measure.rubber = null; }
  if (next !== 'measure' && !editing()) for (const item of drawn.filter((d) => !d.id)) eraseMeasure(item);
  $('measureBtn').setAttribute('aria-pressed', String(next === 'measure'));
  // measurements show only while the measuring tool is open
  lines.visible = next === 'measure';
  overlay.classList.toggle('measuring', next === 'measure');
  canvas.classList.toggle('aiming', !!next);
  if (next === 'measure') hint(`${TAP} the first point.`);
  else if (next === 'note') hint(`${TAP} the surface where the note belongs.`);
  else hint('');
  editor?.toolChanged(next);
  invalidate();
}

// ------------------------------------------------------------------- input

let dragging = false;
const pointers = new Map();
let downAt = null, pinchStart = 0, travelled = 0;
const spin = { yaw: 0, pitch: 0, last: 0, raf: 0 };

function stopSpin() { cancelAnimationFrame(spin.raf); spin.yaw = spin.pitch = 0; }

function coast() {
  const speed = Math.hypot(spin.yaw, spin.pitch);
  if (speed < 0.004 || mode !== 'inside') return;
  view.yaw += spin.yaw * 16;
  view.pitch = clamp(view.pitch + spin.pitch * 16, -85, 85);
  spin.yaw *= 0.92;
  spin.pitch *= 0.92;
  invalidate();
  spin.raf = requestAnimationFrame(coast);
}

canvas.addEventListener('pointerdown', (e) => {
  stopPlaying();
  stopSpin();
  canvas.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, [e.clientX, e.clientY]);
  if (pointers.size === 1) {
    downAt = { x: e.clientX, y: e.clientY, t: performance.now(), button: e.button };
    travelled = 0;
    dragging = true;
    spin.last = performance.now();
    cursor.on = reticle.visible = false;
  } else if (pointers.size === 2) {
    const [p, q] = [...pointers.values()];
    pinchStart = Math.hypot(p[0] - q[0], p[1] - q[1]);
    travelled = 99;
  }
});

canvas.addEventListener('pointermove', (e) => {
  if (!pointers.has(e.pointerId)) {
    if (moving) return;
    setHover(tool ? null : spotAt(e));
    if (mode === 'inside') {
      moveReticle(e);
      if (tool === 'measure') measureHover(e);
    }
    return;
  }
  const prev = pointers.get(e.pointerId);
  const dx = e.clientX - prev[0], dy = e.clientY - prev[1];
  pointers.set(e.pointerId, [e.clientX, e.clientY]);

  if (pointers.size === 2) {
    const [p, q] = [...pointers.values()];
    const span = Math.hypot(p[0] - q[0], p[1] - q[1]);
    if (pinchStart > 0) zoom(pinchStart / span);
    pinchStart = span;
    return;
  }
  travelled += Math.abs(dx) + Math.abs(dy);
  if (moving) return;
  if (mode === 'inside') {
    const k = view.fov / canvas.clientHeight;
    view.yaw += dx * k;
    view.pitch = clamp(view.pitch + dy * k, -85, 85);
    const now = performance.now(), dt = Math.max(1, now - spin.last);
    spin.yaw = 0.6 * spin.yaw + 0.4 * (dx * k / dt);
    spin.pitch = 0.6 * spin.pitch + 0.4 * (dy * k / dt);
    spin.last = now;
  } else if (mode === 'doll' && downAt.button === 0 && !e.shiftKey) {
    orbit.az -= dx * 0.3;
    orbit.polar -= dy * 0.25;
    clampOrbit();
  } else {
    // slide the model under the pointer
    const scale = orbit.dist * Math.tan(rad(orbit.fov / 2)) * 2 / canvas.clientHeight;
    const a = rad(orbit.az);
    const right = _a.set(-Math.sin(a), Math.cos(a), 0), ahead = _b.set(-Math.cos(a), -Math.sin(a), 0);
    orbit.target.addScaledVector(right, -dx * scale).addScaledVector(ahead, dy * scale / Math.max(0.35, Math.cos(rad(orbit.polar))));
  }
  invalidate();
});

function endPointer(e) {
  if (!pointers.has(e.pointerId)) return;
  pointers.delete(e.pointerId);
  if (pointers.size > 0) return;
  dragging = false;
  pinchStart = 0;
  const quick = downAt && performance.now() - downAt.t < 450 && travelled < 8;
  if (e.type === 'pointerup' && quick && !moving) click(e);
  else if (mode === 'inside' && performance.now() - spin.last < 60 && !reduceMotion) coast();
}
canvas.addEventListener('pointerup', endPointer);
canvas.addEventListener('pointercancel', endPointer);
canvas.addEventListener('pointerleave', () => { if (!dragging) { setHover(null); cursor.on = reticle.visible = false; invalidate(); } });
canvas.addEventListener('contextmenu', (e) => e.preventDefault());

function click(event) {
  if (!started) { start(); return; }
  if (openNote && !editing()) { closeCard(); return; }
  if (mode !== 'inside') {
    const spot = spotAt(event);
    if (spot) { enter(spot.userData.pano); return; }
    // anywhere on the floor: stand at the nearest place
    const ray = rayAt(event).ray;
    const t = (tour.floorZ - ray.origin.z) / ray.direction.z;
    if (!(t > 0)) return;
    const x = ray.origin.x + ray.direction.x * t, y = ray.origin.y + ray.direction.y * t;
    let best = null, bestD = 2.2;
    for (const p of places()) {
      const d = Math.hypot(p.position[0] - x, p.position[1] - y);
      if (d < bestD) { best = p; bestD = d; }
    }
    if (best) enter(best);
    return;
  }
  if (tool === 'measure') { measureClick(event); return; }
  if (tool === 'note') {
    const point = new THREE.Vector3(), normal = new THREE.Vector3();
    if (!surfaceAt(event, point, normal)) { hint('The 3D scan of this spot is still loading.', 2500); return; }
    point.addScaledVector(normal, 0.02);
    editor.notePlaced(point.toArray().map((v) => +v.toFixed(3)), current.id, normal.toArray().map((v) => +v.toFixed(4)));
    return;
  }
  const spot = spotAt(event);
  if (spot) { walkTo(spot.userData.pano); return; }
  const point = new THREE.Vector3();
  if (surfaceAt(event, point, null)) {
    const pano = placeToward(point.x, point.y);
    if (pano) walkTo(pano);
  }
}

function zoom(factor) {
  if (mode === 'inside') {
    // a photo with more detail than the screen can show may be zoomed further, up to the point
    // where its own pixels would start to show
    const top = current?.tiles?.levels?.at(-1)?.faceSize ?? 1024;
    const closest = clamp(deg(2 * Math.atan(canvas.height / (top * 1.6))), 12, 28);
    view.fov = clamp(view.fov * factor, closest, 95);
  }
  else {
    orbit.dist = clamp(orbit.dist * factor, 4, 90);
    if (mode === 'doll') clampOrbit();
  }
  invalidate();
}

canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  stopPlaying();
  zoom(Math.exp(e.deltaY * 0.0011));
}, { passive: false });

canvas.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { setTool(null); closeCard(); return; }
  if (!started || moving) return;
  stopPlaying();
  const step = e.shiftKey ? 15 : 6;
  if (mode === 'inside') {
    if (e.key === 'ArrowLeft') view.yaw += step;
    else if (e.key === 'ArrowRight') view.yaw -= step;
    else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault();
      const pano = placeAhead(e.key === 'ArrowUp' ? 1 : -1);
      if (pano) walkTo(pano);
      return;
    } else return;
  } else if (mode === 'doll') {
    if (e.key === 'ArrowLeft') orbit.az -= step;
    else if (e.key === 'ArrowRight') orbit.az += step;
    else if (e.key === 'ArrowUp') orbit.polar -= step;
    else if (e.key === 'ArrowDown') orbit.polar += step;
    else return;
    clampOrbit();
  } else return;
  e.preventDefault();
  invalidate();
});

// --------------------------------------------------------- playing the tour

let playing = false, playRaf = 0;

function stopPlaying() {
  if (!playing) return;
  playing = false;
  cancelAnimationFrame(playRaf);
  $('playBtn').setAttribute('aria-pressed', 'false');
  $('playBtn').querySelector('use').setAttribute('href', '#i-play');
  $('playBtn').setAttribute('aria-label', 'Play the tour');
}

async function play() {
  if (playing) { stopPlaying(); return; }
  if (mode !== 'inside') await enter(current);
  playing = true;
  $('playBtn').setAttribute('aria-pressed', 'true');
  $('playBtn').querySelector('use').setAttribute('href', '#i-pause');
  $('playBtn').setAttribute('aria-label', 'Pause the tour');
  while (playing) {
    // a slow pan across the best part of each place, rather than whatever wall the walk ended at
    const from = view.yaw, dy = (((current.view ?? current.heading) + 27 - from + 540) % 360) - 180;
    const p0 = view.pitch;
    await tween(clamp(Math.abs(dy) * 14, 300, 1800), (t) => { if (playing) { view.yaw = from + dy * t; view.pitch = p0 * (1 - t); } });
    await new Promise((resolve) => {
      const t0 = performance.now();
      let last = t0;
      const turn = (now) => {
        if (!playing) { resolve(); return; }
        view.yaw -= (now - last) * 0.0085;
        view.pitch *= 0.97;
        last = now;
        invalidate();
        if (now - t0 < 6500) playRaf = requestAnimationFrame(turn); else resolve();
      };
      playRaf = requestAnimationFrame(turn);
    });
    if (!playing) break;
    const list = places();
    const next = list[(list.indexOf(current) + 1) % list.length];
    if (!next || next === current) break;
    if (current.links.includes(next.id)) {
      // turn to face the way we are about to walk
      const want = deg(Math.atan2(next.position[1] - current.position[1], next.position[0] - current.position[0]));
      const y0 = view.yaw, dy = ((want - y0 + 540) % 360) - 180;
      await tween(700, (t) => { view.yaw = y0 + dy * t; });
      await walkTo(next);
    } else await travelTo(next);
  }
}

// ------------------------------------------------------------ bars and lists

function buildStrip() {
  const list = $('stripList');
  list.textContent = '';
  for (const pano of places()) {
    const li = document.createElement('li');
    li.dataset.id = pano.id;
    const b = document.createElement('button');
    b.type = 'button';
    if (pano.thumb) {
      const img = document.createElement('img');
      img.src = `${tourUrl}panos/${pano.id}/${pano.thumb}`;
      img.alt = '';
      img.loading = 'lazy';
      b.append(img);
    }
    const span = document.createElement('span');
    span.textContent = notes.label(pano);
    b.append(span);
    b.classList.toggle('off', notes.hidden(pano));
    b.addEventListener('click', () => { stopPlaying(); goTo(pano); });
    li.append(b);
    list.append(li);
  }
}

function toggle(button, panel, on) {
  const next = on ?? button.getAttribute('aria-pressed') !== 'true';
  button.setAttribute('aria-pressed', String(next));
  panel.hidden = !next;
  stage.classList.toggle(`${panel.id}-open`, next);
  invalidate();
  return next;
}

$('insideBtn').addEventListener('click', () => setMode('inside'));
// A trained Gaussian splat of the place, when the office has added one, opens on its own page.
$('splatBtn').addEventListener('click', () => {
  const page = new URL('../splat.html', import.meta.url);
  // the plain address always shows the live tour, so a saved link outlives a rebuild
  page.searchParams.set('tour', buildAddress ? new URL('tour/', location.href).pathname : new URL(tourUrl).pathname);
  page.searchParams.set('back', location.pathname + location.search);
  if (current) page.hash = encodeURIComponent(current.id);
  location.href = page.href;
});
$('dollBtn').addEventListener('click', () => setMode('doll'));
$('planBtn').addEventListener('click', () => setMode('plan'));
$('playBtn').addEventListener('click', play);
$('placesBtn').addEventListener('click', () => { if (toggle($('placesBtn'), $('strip'))) updateWhere(); });
$('mapBtn').addEventListener('click', () => { toggle($('mapBtn'), $('plan')); minimap?.draw(); });
$('measureBtn').addEventListener('click', async () => {
  if (tool === 'measure') { setTool(null); return; }
  stopPlaying();
  if (mode !== 'inside') await enter(current);
  setTool('measure');
});
$('shareBtn').hidden = embedded;
$('shareBtn').addEventListener('click', async () => {
  const url = `${location.href.split('#')[0]}#${current.id}`;
  try {
    await navigator.clipboard.writeText(url);
    toast('Link to this spot copied.');
  } catch {
    toast('Copying is blocked here. The link is in the address bar.');
  }
});
if (document.fullscreenEnabled) {
  $('fullBtn').addEventListener('click', () => {
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(() => {});
  });
} else $('fullBtn').hidden = true;

window.addEventListener('hashchange', () => {
  const pano = byId?.get(decodeURIComponent(location.hash.slice(1)));
  if (pano && pano !== current && shown(pano)) { if (!started) start(); goTo(pano); }
});
new ResizeObserver(invalidate).observe(canvas);

// -------------------------------------------------------------------- start

let introRaf = 0, firstView = 0;

function showIntro() {
  const details = notes.data.details;
  $('introTitle').textContent = notes.title(tour);
  const n = places().length;
  $('introLine').textContent = details.subtitle || `${n} places to stand in, a dollhouse and a floor plan`;
  const contact = $('contactBtn');
  contact.hidden = !(details.contactUrl && details.contactLabel);
  if (!contact.hidden) { contact.href = details.contactUrl; contact.textContent = details.contactLabel; }
  $('intro').hidden = false;
  stage.classList.add('waiting');
  hotspots.visible = lines.visible = false;
  if (!reduceMotion) {
    let last = performance.now();
    const drift = (now) => {
      if (started) return;
      view.yaw -= (now - last) * 0.0032;
      last = now;
      invalidate();
      introRaf = requestAnimationFrame(drift);
    };
    introRaf = requestAnimationFrame(drift);
  }
}

function start() {
  if (started) return;
  started = true;
  cancelAnimationFrame(introRaf);
  $('intro').hidden = true;
  stage.classList.remove('waiting');
  hotspots.visible = mode === 'inside';
  lines.visible = tool === 'measure';
  updateWhere();
  canvas.focus({ preventScroll: true });
  if (!editing()) hint(coarse ? 'Drag to look around. Tap the floor to walk.' : 'Drag to look around. Click the floor to walk.', 5200);
}
$('startBtn').addEventListener('click', start);

function applyStart() {
  const s = notes.data.start;
  const pano = (s && byId.get(s.pano)) || byId.get(tour.start) || tour.panos[0];
  return { pano: shown(pano) ? pano : places()[0], yaw: s?.yaw, pitch: s?.pitch };
}

/** Everything that depends on who is looking, or on what the owner just changed. */
function refresh(what = 'all') {
  if (what === 'all' || what === 'places') {
    buildStrip();
    buildHotspots();
    if (mode !== 'inside') buildMarkers();
    buildRoomLabels();
    for (const m of house.children) if (!m.userData.model) m.visible = shown(m.userData.pano);
    minimap?.setPlaces(places());
  }
  if (what === 'all' || what === 'notes') buildPins();
  if (what === 'all' || what === 'measures') buildMeasures();
  updateWhere();
  invalidate();
}

function setOwner(on) {
  owner = on;
  document.body.classList.toggle('editing', editing());
  $('asVisitor').setAttribute('aria-pressed', String(!on));
  $('asOwner').setAttribute('aria-pressed', String(on));
  $('editor').hidden = !on;
  setTool(null);
  closeCard();
  if (on) {
    if (!started) start();
    editor.open();
  }
  refresh();
}

function fail(title, body) {
  $('messageTitle').textContent = title;
  $('messageBody').textContent = body;
  $('message').hidden = false;
  for (const id of ['bar', 'where', 'plan']) $(id).hidden = true;
}

async function boot(carried = {}) {
  let response;
  try {
    response = await fetch(`${tourUrl}tour.json`, { cache: buildAddress ? 'default' : 'no-cache' });
  } catch {
    response = null;
  }
  if (response?.status === 410) { location.reload(); return; }        // this build was replaced a moment ago
  if (!response || !response.ok) {
    fail('This tour could not be opened', 'The tour file is missing or the address is wrong. Check the link and try again.');
    return;
  }
  tour = await response.json();
  if (tour.format !== 'mantis-tour' || !tour.panos?.length) {
    fail('This tour could not be opened', 'The file at this address is not a Mantis tour.');
    return;
  }
  byId = new Map(tour.panos.map((p) => [p.id, p]));
  notes = await new Notes(tourUrl).load(canSwitchMode);
  // the host page can reload this one when a new version is published: carry unsaved edits across
  if (carried.draft && canSwitchMode) notes.replace(carried.draft);
  if (carried.owner && canSwitchMode) owner = true;
  hot?.snapshot?.(() => ({ draft: notes.draft ? notes.data : null, owner }));
  space = new Space(tourUrl, renderer);
  document.title = `${notes.title(tour)} · Mantis Tours`;

  const first = applyStart();
  const linked = byId.get(decodeURIComponent(location.hash.slice(1)));
  const pano = linked && shown(linked) ? linked : first.pano;
  view.yaw = (pano === first.pano && first.yaw != null) ? first.yaw : (pano.view ?? pano.heading);
  view.pitch = (pano === first.pano && first.pitch != null) ? first.pitch : 0;

  $('splatBtn').hidden = tour.splat?.kind !== 'trained';      // a stand-in made from the model is not shown to visitors
  minimap = new MiniMap($('planCanvas'), tour, tourUrl, (id) => { stopPlaying(); goTo(byId.get(id)); });
  editor = new Editor($('editor'), {
    tour, notes, tourUrl, byId,
    current: () => current,
    view: () => ({ ...view }),
    goTo: (pano) => { stopPlaying(); return goTo(pano); },
    lookAt: (position, from) => lookAtPoint(new THREE.Vector3().fromArray(position), from),
    setTool: async (next) => {
      if (next) { stopPlaying(); if (mode !== 'inside') await enter(current); }
      setTool(next);
    },
    tool: () => tool,
    toast,
    embedded,
  });
  notes.onChange((what) => { refresh(what); editor.changed(what); });

  const next = newLayer(pano);
  await next.loadPreview();
  firstView = performance.now();
  arrive(pano, next);
  refresh();
  syncViewButtons();
  if (!coarse && innerWidth >= 900 && tour.floorplan) toggle($('mapBtn'), $('plan'), true);
  if (!tour.panos.some((p) => p.depth)) { $('dollBtn').hidden = $('planBtn').hidden = $('measureBtn').hidden = true; }
  $('modeSwitch').hidden = !canSwitchMode;
  $('asVisitor').addEventListener('click', () => setOwner(false));
  // editor.allow() is true at once for a tour opened as plain files; on the Mantis server it asks for a sign-in
  $('asOwner').addEventListener('click', async () => { if (await editor.allow()) setOwner(true); });

  if (owner && !(await editor.allow())) { owner = false; refresh(); }
  if (owner) setOwner(true);
  else if (linked) start();
  else showIntro();
  invalidate();
  if (wantsCheck) import('./selfcheck.js').then((m) => m.openSelfCheck(checkTools()));
}

/** What the self-check may do: the same things a visitor can, and read back what came of it. */
function checkTools() {
  const turnBy = (dy, dp, df, ms) => {
    const y0 = view.yaw, p0 = view.pitch, f0 = view.fov;
    return tween(ms, (t) => { view.yaw = y0 + dy * t; view.pitch = p0 + dp * t; view.fov = f0 * (df / f0) ** t; });
  };
  const around = (a) => ((a + 540) % 360) - 180;
  const closest = () => clamp(deg(2 * Math.atan(canvas.height / (current.tiles.levels.at(-1).faceSize * 1.6))), 12, 28);
  let came = null;
  return {
    firstView,
    hasModel: Boolean(tour.model),
    start,
    inside: () => (mode === 'inside' ? null : enter(current)),
    status: () => layer && { ...layer.status(), top: current.tiles.levels.at(-1).faceSize, fov: view.fov,
      photo: [current.tiles.sourceWidth, current.tiles.sourceHeight] },
    turn: (angle, ms) => turnBy(angle, 0, view.fov, ms),
    look: (yaw, pitch) => turnBy(around(yaw - view.yaw), pitch - view.pitch, view.fov, 700),
    zoomTo: (wide, ms) => turnBy(0, 0, wide ? 72 : closest(), ms),
    /** Something worth zooming in on: the nearest note, or straight ahead. */
    detailSpot() {
      const depth = space.depthNow(current);
      let best = null;
      for (const pin of pinEls.values()) {
        if (!depth || !pinSeen(pin, depth)) continue;
        const d = pin.at.clone().sub(eye), far = d.length();
        if (!best || far < best.far) best = { far, yaw: deg(Math.atan2(d.y, d.x)), pitch: deg(Math.asin(d.z / far)) - 6 };
      }
      return best ?? { yaw: view.yaw, pitch: 0 };
    },
    nextDoor() {
      const list = linksOf(current);
      const next = list.find((p) => p !== came && p !== current) ?? list[0];
      if (!next) return null;
      const yaw = deg(Math.atan2(next.position[1] - eye.y, next.position[0] - eye.x));
      return { yaw, go: () => { came = current; return walkTo(next); } };
    },
    async offSpot() {
      invalidate();                          // the camera is put in place when the next frame is drawn
      for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame);
      return Math.hypot(...current.position.map((v, i) => v - camera.position.getComponent(i)));
    },
    async dollhouse() { await setMode('doll'); return mode === 'doll' && house.children.length > 0; },
    brokenTiles: () => layer.failed.size,
  };
}

const hot = window.mantisHost?.hot;        // set by pages that embed the viewer and can carry its state over a reload
if (hot?.ready) hot.ready((data) => boot(data || {})); else boot(hot?.data ?? {});
