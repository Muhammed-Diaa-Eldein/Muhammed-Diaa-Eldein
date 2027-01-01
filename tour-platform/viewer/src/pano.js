// One 360 photo, shown as a cube of tiles around the camera.
//
// The face table below must stay identical to pipeline/mantis_tour/tiles.py.
// Photo frame: x forward (centre of the photo), y left, z up.

import * as THREE from '../vendor/three.module.min.js';
import { dropTexture, fetchTexture, upload } from './pictures.js';

const FACES = ['f', 'r', 'b', 'l', 'u', 'd'];
const SIZE = 12;            // half-size of the cube in metres. Room-sized, so moving between photos reads as motion

function faceDirection(face, a, b) {
  switch (face) {
    case 'f': return [1, -a, -b];
    case 'r': return [-a, -1, -b];
    case 'b': return [-1, a, -b];
    case 'l': return [a, 1, -b];
    case 'u': return [b, -a, 1];
    default: return [-b, -a, -1];
  }
}

const MAX_LOADING = 8;
const FADE_MS = 180;
const coarsePointer = matchMedia('(pointer: coarse)').matches;
// Sharp tiles kept in picture memory, about 1.3 MB each. Tiles on screen are never dropped.
const MAX_SHARP_TILES = coarsePointer ? 56 : 130;

let nextOrder = 0;
const _dir = new THREE.Vector3(), _fwd = new THREE.Vector3();
const _q = new THREE.Quaternion(), _turn = new THREE.Quaternion(), _back = new THREE.Quaternion();
const RAYS = [[0, 0], [-1, -1], [1, -1], [-1, 1], [1, 1], [0, -1], [0, 1], [-1, 0], [1, 0]];
const UP = new THREE.Vector3(0, 0, 1);

/** Which face a direction (in the photo's own frame) lands on, and where: [face, a, b]. */
function faceOf(d) {
  const ax = Math.abs(d.x), ay = Math.abs(d.y), az = Math.abs(d.z);
  if (ax >= ay && ax >= az) return d.x > 0 ? ['f', -d.y / ax, -d.z / ax] : ['b', d.y / ax, -d.z / ax];
  if (ay > ax && ay >= az) return d.y > 0 ? ['l', d.x / ay, -d.z / ay] : ['r', -d.x / ay, -d.z / ay];
  return d.z > 0 ? ['u', -d.y / az, d.x / az] : ['d', -d.y / az, -d.x / az];
}

/** Every tile of one level, with what is needed to tell quickly whether it can be on screen. */
const tileLists = new Map();
function tilesOf(count) {
  if (tileLists.has(count)) return tileLists.get(count);
  const list = [];
  for (const face of FACES) {
    for (let row = 0; row < count; row++) {
      for (let col = 0; col < count; col++) {
        const a0 = (col / count) * 2 - 1, a1 = ((col + 1) / count) * 2 - 1;
        const b0 = (row / count) * 2 - 1, b1 = ((row + 1) / count) * 2 - 1;
        const at = (a, b) => new THREE.Vector3().fromArray(faceDirection(face, a, b));
        const centre = at((a0 + a1) / 2, (b0 + b1) / 2).normalize();
        // corners, edge middles and centre, and the angle from the centre that holds them all
        const points = [];
        let reach = 0;
        for (let i = 0; i <= 2; i++) {
          for (let j = 0; j <= 2; j++) {
            const p = at(a0 + (a1 - a0) * i / 2, b0 + (b1 - b0) * j / 2);
            points.push(p);
            reach = Math.max(reach, centre.angleTo(p));
          }
        }
        list.push({ face, row, col, a0, a1, b0, b1, centre, points, reach });
      }
    }
  }
  tileLists.set(count, list);
  return list;
}

export class PanoLayer {
  constructor(tourUrl, pano, onChange) {
    this.pano = pano;
    this.url = `${tourUrl}panos/${pano.id}/`;
    this.ext = pano.tiles.format || 'jpg';
    this.onChange = onChange;
    this.group = new THREE.Group();
    this.group.position.fromArray(pano.position);
    this.group.rotation.z = THREE.MathUtils.degToRad(pano.heading);
    this.order = (nextOrder += 10);
    this.opacity = 1;
    this.tiles = new Map();          // key -> { mesh, level, tile, born } or { request } while loading
    this.failed = new Map();         // key -> { times, until }
    this.loading = 0;
    this.disposed = false;
    this.levels = pano.tiles.levels;
    this.seen = '';                  // the view the last update was made for
  }

  /** Resolves to how many of the six faces arrived. */
  async loadPreview() {
    await Promise.all(FACES.map((f) => this._load(`preview/${f}.${this.ext}`,
      { face: f, a0: -1, a1: 1, b0: -1, b1: 1, centre: new THREE.Vector3().fromArray(faceDirection(f, 0, 0)) }, -1)));
    return FACES.filter((f) => this.tiles.get(`preview/${f}.${this.ext}`)?.mesh).length;
  }

  setOpacity(value) {
    this.opacity = value;
    for (const t of this.tiles.values()) if (t.mesh) t.mesh.material.opacity = value * (t.fade ?? 1);
  }

  /** How sharp the picture on screen is right now, for the self-check. */
  status() {
    let waiting = 0;
    for (const t of this.tiles.values()) if (t.request || (t.mesh && t.fade < 1)) waiting++;
    const level = this.levels[this.target ?? 0];
    return {
      faceSize: level?.faceSize ?? this.pano.tiles.preview,
      tiles: [...this.tiles.values()].filter((t) => t.mesh && t.level >= 0).length,
      ready: waiting === 0 && !this.missing, waiting: waiting + (this.missing || 0),
    };
  }

  /** Is any part of this tile on screen? `toCamera` turns a photo-frame direction into camera space. */
  _onScreen(tile, view) {
    // most tiles are ruled out by one angle; only those near the edge of the view need the exact test
    if (tile.centre.dot(view.forward) < Math.cos(Math.min(Math.PI, view.radius + tile.reach))) return false;
    for (const p of tile.points) {
      _dir.copy(p).applyQuaternion(view.toCamera);
      if (_dir.z < 0 && Math.abs(_dir.x / -_dir.z) < view.tanX && Math.abs(_dir.y / -_dir.z) < view.tanY) return true;
    }
    // a tile much larger than the view has none of those points on screen: ask the other way round
    for (const [f, a, b] of view.rays) {
      if (f === tile.face && a >= tile.a0 && a <= tile.a1 && b >= tile.b0 && b <= tile.b1) return true;
    }
    return false;
  }

  _path(li, tile) { return `l${this.levels[li].faceSize}/${tile.face}_${tile.row}_${tile.col}.${this.ext}`; }

  // Load the sharpest tiles that the current view can actually show: first one whole-face
  // picture per visible face, then the tiles of the level that matches the screen.
  update(camera, viewHeight) {
    if (this.disposed || !this.levels.length) return;
    const q = camera.quaternion;
    const now = performance.now();
    const key = `${q.x.toFixed(5)},${q.y.toFixed(5)},${q.z.toFixed(5)},${q.w.toFixed(5)},${camera.fov.toFixed(3)},${viewHeight},${camera.aspect.toFixed(3)}`;
    if (key !== this.seen || this.dirty || (this.retryAt && now >= this.retryAt)) {
      this.seen = key;
      this.dirty = false;
      this.retryAt = 0;
      this._choose(camera, viewHeight, now);
    }
    this._fade(now);
  }

  _choose(camera, viewHeight, now) {
    const fov = THREE.MathUtils.degToRad(camera.fov);
    const needed = viewHeight / Math.tan(fov / 2);
    let target = this.levels.findIndex((l) => l.faceSize >= needed * 0.85);
    if (target < 0) target = this.levels.length - 1;
    this.target = target;

    // camera space <- photo frame
    const toCamera = _q.copy(camera.quaternion).invert().multiply(_turn.setFromAxisAngle(UP, this.group.rotation.z));
    const fromCamera = _back.copy(toCamera).invert();
    const margin = 1.12;
    const tanY = Math.tan(fov / 2) * margin, tanX = tanY * camera.aspect;
    const view = {
      toCamera, tanX, tanY,
      radius: Math.atan(Math.hypot(tanX, tanY)),
      forward: _fwd.set(0, 0, -1).applyQuaternion(fromCamera),
      rays: RAYS.map(([x, y]) => faceOf(_dir.set(x * tanX / margin, y * tanY / margin, -1).applyQuaternion(fromCamera))),
    };

    const wanted = [], onScreen = new Set();
    const ask = (path, tile, li) => {
      onScreen.add(path);
      if (this.tiles.has(path)) return;
      const until = this.failed.get(path)?.until ?? 0;
      if (until > now) { if (until < Infinity) this.retryAt = Math.min(this.retryAt || Infinity, until); return; }
      wanted.push({ path, tile, li, angle: tile.centre.angleTo(view.forward) });
    };
    // the small first pictures are normally all here; any that failed on arrival is asked for again
    for (const tile of tilesOf(1)) ask(`preview/${tile.face}.${this.ext}`, tile, -1);
    for (const li of target > 0 ? [0, target] : [0]) {
      for (const tile of tilesOf(this.levels[li].tiles)) {
        if (!this._onScreen(tile, view)) continue;
        ask(this._path(li, tile), tile, li);
      }
    }
    // A tile asked for a moment ago and turned away from since is not worth waiting for.
    for (const [path, t] of this.tiles) {
      if (t.request && t.level >= 1 && !onScreen.has(path)) t.request.abort();
    }
    // coarse before fine, and the middle of the view before its edges
    wanted.sort((p, q) => p.li - q.li || p.angle - q.angle);
    this.missing = wanted.length;
    for (const w of wanted) {
      if (this.loading >= MAX_LOADING) break;
      this.missing--;
      this._load(w.path, w.tile, w.li);
    }
    this._evict(view.forward, onScreen);
    clearTimeout(this.retryTimer);
    if (this.retryAt) this.retryTimer = setTimeout(() => { if (!this.disposed) this.onChange(); }, Math.max(0, this.retryAt - now) + 20);
  }

  /** New tiles fade in over a moment instead of popping. */
  _fade(now) {
    let busy = false;
    for (const t of this.tiles.values()) {
      if (!t.mesh || t.fade === 1) continue;
      t.fade = Math.min(1, (now - t.born) / FADE_MS);
      t.mesh.material.opacity = this.opacity * t.fade;
      if (t.fade < 1) busy = true;
    }
    if (busy) requestAnimationFrame(() => { if (!this.disposed) this.onChange(); });
  }

  _source(path, tile, li) {
    const level = this.levels[li];
    const edges = level?.packed?.[tile.face];
    if (!edges) return { url: this.url + path };
    // many tiles in one file: each one runs from one edge to the next
    const i = tile.row * level.tiles + tile.col;
    return { url: `${this.url}l${level.faceSize}/${tile.face}.pack`, range: [edges[i], edges[i + 1]] };
  }

  async _load(path, tile, li) {
    const request = new AbortController();
    this.tiles.set(path, { request, level: li });
    this.loading++;
    let texture = null;
    try {
      const { url, range } = this._source(path, tile, li);
      texture = await fetchTexture(url, { signal: request.signal, range, priority: li <= 0 ? 'high' : 'auto' });
      if (!this.disposed) await upload(texture, { first: li <= 0 });
    } catch (err) {
      if (texture) dropTexture(texture);
      texture = null;
      this.tiles.delete(path);               // a missing tile leaves the blurrier one showing
      if (err.name !== 'AbortError' && !this.disposed) {
        // try again after 1, 2, 4 ... and at most 30 seconds; a file the server says is not there is not asked for again
        const times = (this.failed.get(path)?.times ?? 0) + 1;
        this.failed.set(path, { times, until: err.missing ? Infinity : performance.now() + Math.min(30000, 500 * 2 ** times) });
      }
    }
    this.loading--;
    this.dirty = true;
    if (!texture) { if (!this.disposed) this.onChange(); return; }
    if (this.disposed) { dropTexture(texture); return; }
    this.failed.delete(path);
    this._show(path, tile, li, texture);
  }

  _show(path, tile, levelIndex, texture) {
    const { face, a0, a1, b0, b1 } = tile;
    const corners = [[a0, b0], [a1, b0], [a0, b1], [a1, b1]];     // TL TR BL BR
    const positions = new Float32Array(12);
    corners.forEach(([a, b], i) => {
      const d = faceDirection(face, a, b);
      positions.set([d[0] * SIZE, d[1] * SIZE, d[2] * SIZE], i * 3);
    });
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([0, 1, 1, 1, 0, 0, 1, 0]), 2));
    geometry.setIndex([0, 2, 1, 1, 2, 3]);

    // the first picture of a place shows at once; sharper tiles fade in over it
    const fade = levelIndex < 0 ? 1 : 0;
    const material = new THREE.MeshBasicMaterial({
      map: texture, side: THREE.DoubleSide, transparent: true, opacity: this.opacity * fade,
      depthTest: false, depthWrite: false,
    });
    const mesh = new THREE.Mesh(geometry, material);
    mesh.renderOrder = this.order + levelIndex + 1;
    mesh.frustumCulled = false;
    this.group.add(mesh);
    this.tiles.set(path, { mesh, level: levelIndex, tile, born: performance.now(), fade });
    this.onChange();
  }

  _evict(forward, onScreen) {
    let count = 0;
    const spare = [];
    for (const [path, t] of this.tiles) {
      if (!t.mesh || t.level < 1) continue;
      count++;
      if (!onScreen.has(path)) spare.push([path, t, t.tile.centre.angleTo(forward)]);
    }
    if (count <= MAX_SHARP_TILES) return;
    spare.sort((p, q) => q[2] - p[2]);
    for (const [path, t] of spare.slice(0, count - MAX_SHARP_TILES)) {
      this._free(t);
      this.tiles.delete(path);
    }
  }

  _free(t) {
    this.group.remove(t.mesh);
    dropTexture(t.mesh.material.map);
    t.mesh.material.dispose();
    t.mesh.geometry.dispose();
  }

  dispose() {
    this.disposed = true;
    for (const t of this.tiles.values()) if (t.mesh) this._free(t); else t.request?.abort();
    this.tiles.clear();
    this.group.removeFromParent();
  }
}

export function preloadPreview(tourUrl, pano) {
  const ext = pano.tiles.format || 'jpg';
  for (const f of FACES) fetch(`${tourUrl}panos/${pano.id}/preview/${f}.${ext}`, { priority: 'low' }).then((r) => r.blob()).catch(() => {});
}
