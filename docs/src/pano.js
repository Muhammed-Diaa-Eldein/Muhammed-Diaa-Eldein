// One 360 photo, shown as a cube of tiles around the camera.
//
// The face table below must stay identical to pipeline/mantis_tour/tiles.py.
// Photo frame: x forward (centre of the photo), y left, z up.

import * as THREE from '../vendor/three.module.min.js';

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
const MAX_SHARP_TILES = coarsePointer ? 56 : 110;     // about 1 MB of picture memory each

// Tiles are decoded off the main thread where the browser allows it, so turning the view never
// stutters while sharper tiles arrive.
const plainLoader = new THREE.TextureLoader();
let bitmapLoader = null;
if (typeof createImageBitmap === 'function') {
  bitmapLoader = new THREE.ImageBitmapLoader();
  bitmapLoader.setOptions({ imageOrientation: 'flipY', premultiplyAlpha: 'none' });
}

function loadTexture(url, done, failed) {
  const finish = (texture) => {
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.generateMipmaps = false;
    texture.minFilter = texture.magFilter = THREE.LinearFilter;
    done(texture);
  };
  const plain = () => plainLoader.load(url, finish, undefined, failed);
  if (!bitmapLoader) { plain(); return; }
  bitmapLoader.load(url, (bitmap) => {
    const texture = new THREE.CanvasTexture(bitmap);
    texture.flipY = false;                 // the bitmap was flipped while decoding
    finish(texture);
  }, undefined, () => { bitmapLoader = null; plain(); });
}

let nextOrder = 0;
const _dir = new THREE.Vector3(), _fwd = new THREE.Vector3(), _q = new THREE.Quaternion();
const UP = new THREE.Vector3(0, 0, 1);

/** Which face a direction (in the photo's own frame) lands on, and where: [face, a, b]. */
function faceOf(d) {
  const ax = Math.abs(d.x), ay = Math.abs(d.y), az = Math.abs(d.z);
  if (ax >= ay && ax >= az) return d.x > 0 ? ['f', -d.y / ax, -d.z / ax] : ['b', d.y / ax, -d.z / ax];
  if (ay > ax && ay >= az) return d.y > 0 ? ['l', d.x / ay, -d.z / ay] : ['r', -d.x / ay, -d.z / ay];
  return d.z > 0 ? ['u', -d.y / az, d.x / az] : ['d', -d.y / az, -d.x / az];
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
    this.tiles = new Map();          // key -> { mesh, level, centre, born } or 'loading'
    this.loading = 0;
    this.disposed = false;
    this.levels = pano.tiles.levels;
  }

  loadPreview() {
    return Promise.all(FACES.map((f) => this._load(`preview/${f}.${this.ext}`, f, -1, 1, -1, 1, -1)));
  }

  setOpacity(value) {
    this.opacity = value;
    for (const t of this.tiles.values()) if (t.mesh) t.mesh.material.opacity = value * (t.fade ?? 1);
  }

  /** Is any part of this tile on screen? `toCamera` turns a photo-frame direction into camera space. */
  _onScreen(face, a0, a1, b0, b1, toCamera, tanY, tanX, rays) {
    // the tile's own corners, edge middles and centre, seen from the camera
    for (let i = 0; i <= 2; i++) {
      for (let j = 0; j <= 2; j++) {
        _dir.fromArray(faceDirection(face, a0 + (a1 - a0) * i / 2, b0 + (b1 - b0) * j / 2)).applyQuaternion(toCamera);
        if (_dir.z < 0 && Math.abs(_dir.x / -_dir.z) < tanX && Math.abs(_dir.y / -_dir.z) < tanY) return true;
      }
    }
    // a tile much larger than the view has none of those points on screen: ask the other way round
    for (const [f, a, b] of rays) if (f === face && a >= a0 && a <= a1 && b >= b0 && b <= b1) return true;
    return false;
  }

  // Load the sharpest tiles that the current view can actually show: first one whole-face
  // picture per visible face, then the tiles of the level that matches the screen.
  update(camera, viewHeight) {
    if (this.disposed || !this.levels.length) return;
    const fov = THREE.MathUtils.degToRad(camera.fov);
    const needed = viewHeight / Math.tan(fov / 2);
    let target = this.levels.findIndex((l) => l.faceSize >= needed * 0.85);
    if (target < 0) target = this.levels.length - 1;

    // camera space <- photo frame
    const toCamera = _q.copy(camera.quaternion).invert()
      .multiply(new THREE.Quaternion().setFromAxisAngle(UP, this.group.rotation.z));
    const fromCamera = toCamera.clone().invert();
    const margin = 1.12;
    const tanY = Math.tan(fov / 2) * margin, tanX = tanY * camera.aspect;
    const rays = [[0, 0], [-1, -1], [1, -1], [-1, 1], [1, 1], [0, -1], [0, 1], [-1, 0], [1, 0]].map(([x, y]) =>
      faceOf(new THREE.Vector3(x * tanX / margin, y * tanY / margin, -1).applyQuaternion(fromCamera)));
    const forward = _fwd.set(0, 0, -1).applyQuaternion(fromCamera).clone();

    const wanted = [];
    const levelsToLoad = target > 0 ? [0, target] : [0];
    for (const li of levelsToLoad) {
      const level = this.levels[li];
      const n = level.tiles;
      for (const face of FACES) {
        for (let row = 0; row < n; row++) {
          for (let col = 0; col < n; col++) {
            const path = `l${level.faceSize}/${face}_${row}_${col}.${this.ext}`;
            if (this.tiles.has(path)) continue;
            const a0 = (col / n) * 2 - 1, a1 = ((col + 1) / n) * 2 - 1;
            const b0 = (row / n) * 2 - 1, b1 = ((row + 1) / n) * 2 - 1;
            if (!this._onScreen(face, a0, a1, b0, b1, toCamera, tanY, tanX, rays)) continue;
            _dir.fromArray(faceDirection(face, (a0 + a1) / 2, (b0 + b1) / 2)).normalize();
            wanted.push({ path, face, a0, a1, b0, b1, li, angle: _dir.angleTo(forward) });
          }
        }
      }
    }
    // coarse before fine, and the middle of the view before its edges
    wanted.sort((p, q) => p.li - q.li || p.angle - q.angle);
    for (const w of wanted) {
      if (this.loading >= MAX_LOADING) break;
      this._load(w.path, w.face, w.a0, w.a1, w.b0, w.b1, w.li);
    }
    this._evict(forward);
    this._fade();
  }

  /** New tiles fade in over a moment instead of popping. */
  _fade() {
    const now = performance.now();
    let busy = false;
    for (const t of this.tiles.values()) {
      if (!t.mesh || t.fade === 1) continue;
      t.fade = Math.min(1, (now - t.born) / FADE_MS);
      t.mesh.material.opacity = this.opacity * t.fade;
      if (t.fade < 1) busy = true;
    }
    if (busy) requestAnimationFrame(() => { if (!this.disposed) this.onChange(); });
  }

  _load(path, face, a0, a1, b0, b1, levelIndex) {
    this.tiles.set(path, 'loading');
    this.loading++;
    return new Promise((resolve) => {
      loadTexture(this.url + path, (texture) => {
        this.loading--;
        if (this.disposed) { texture.dispose(); resolve(); return; }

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
        const centre = new THREE.Vector3().fromArray(faceDirection(face, (a0 + a1) / 2, (b0 + b1) / 2)).normalize();
        this.tiles.set(path, { mesh, level: levelIndex, centre, born: performance.now(), fade });
        this.onChange();
        resolve();
      }, () => {
        this.loading--;
        this.tiles.delete(path);      // a missing tile leaves the blurrier one showing
        resolve();
      });
    });
  }

  _evict(forward) {
    const sharp = [];
    for (const [path, t] of this.tiles) if (t.mesh && t.level >= 1) sharp.push([path, t]);
    if (sharp.length <= MAX_SHARP_TILES) return;
    sharp.sort((p, q) => q[1].centre.angleTo(forward) - p[1].centre.angleTo(forward));
    for (const [path, t] of sharp.slice(0, sharp.length - MAX_SHARP_TILES)) {
      this._free(t);
      this.tiles.delete(path);
    }
  }

  _free(t) {
    this.group.remove(t.mesh);
    t.mesh.material.map.dispose();
    t.mesh.material.dispose();
    t.mesh.geometry.dispose();
  }

  dispose() {
    this.disposed = true;
    for (const t of this.tiles.values()) if (t.mesh) this._free(t);
    this.tiles.clear();
    this.group.removeFromParent();
  }
}

export function preloadPreview(tourUrl, pano) {
  const ext = pano.tiles.format || 'jpg';
  for (const f of FACES) new Image().src = `${tourUrl}panos/${pano.id}/preview/${f}.${ext}`;
}
