// One 360 photo, shown as a cube of tiles around the camera.
//
// The face table below must stay identical to pipeline/mantis_tour/tiles.py.
// Photo frame: x forward (centre of the photo), y left, z up.

import * as THREE from '../vendor/three.module.min.js';

const FACES = ['f', 'r', 'b', 'l', 'u', 'd'];
const SIZE = 12;            // half-size of the cube in metres. Room-sized, so moving between photos reads as motion
const MAX_LOADING = 6;
const MAX_SHARP_TILES = 60;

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

const loader = new THREE.TextureLoader();
let nextOrder = 0;

export class PanoLayer {
  constructor(tourUrl, pano, onChange) {
    this.pano = pano;
    this.url = `${tourUrl}panos/${pano.id}/`;
    this.onChange = onChange;
    this.group = new THREE.Group();
    this.group.position.fromArray(pano.position);
    this.group.rotation.z = THREE.MathUtils.degToRad(pano.heading);
    this.order = (nextOrder += 10);
    this.opacity = 1;
    this.tiles = new Map();          // key -> { mesh, level, centre } or 'loading'
    this.loading = 0;
    this.disposed = false;
    this.levels = pano.tiles.levels;
  }

  loadPreview() {
    return Promise.all(FACES.map((f) => this._load(`preview/${f}.jpg`, f, -1, 1, -1, 1, -1)));
  }

  setOpacity(value) {
    this.opacity = value;
    for (const t of this.tiles.values()) if (t.mesh) t.mesh.material.opacity = value;
  }

  // Load the sharpest tiles that the current view can actually show.
  update(camera, viewHeight) {
    if (this.disposed || !this.levels.length) return;
    const fov = THREE.MathUtils.degToRad(camera.fov);
    const needed = viewHeight / Math.tan(fov / 2);
    let li = this.levels.findIndex((l) => l.faceSize >= needed * 0.8);
    if (li < 0) li = this.levels.length - 1;
    const level = this.levels[li];
    const n = level.tiles;

    const forward = camera.getWorldDirection(new THREE.Vector3())
      .applyAxisAngle(new THREE.Vector3(0, 0, 1), -this.group.rotation.z);
    const halfDiagonal = Math.atan(Math.tan(fov / 2) * Math.hypot(1, camera.aspect));
    const reach = Math.min(Math.PI, halfDiagonal + Math.atan(Math.SQRT2 / n) + 0.05);

    const wanted = [];
    const dir = new THREE.Vector3();
    for (const face of FACES) {
      for (let row = 0; row < n; row++) {
        for (let col = 0; col < n; col++) {
          const a0 = (col / n) * 2 - 1, a1 = ((col + 1) / n) * 2 - 1;
          const b0 = (row / n) * 2 - 1, b1 = ((row + 1) / n) * 2 - 1;
          dir.fromArray(faceDirection(face, (a0 + a1) / 2, (b0 + b1) / 2)).normalize();
          const angle = dir.angleTo(forward);
          if (angle > reach) continue;
          const path = `l${level.faceSize}/${face}_${row}_${col}.jpg`;
          if (!this.tiles.has(path)) wanted.push({ path, face, a0, a1, b0, b1, angle });
        }
      }
    }
    wanted.sort((p, q) => p.angle - q.angle);
    for (const w of wanted) {
      if (this.loading >= MAX_LOADING) break;
      this._load(w.path, w.face, w.a0, w.a1, w.b0, w.b1, li);
    }
    this._evict(forward);
  }

  _load(path, face, a0, a1, b0, b1, levelIndex) {
    this.tiles.set(path, 'loading');
    this.loading++;
    return new Promise((resolve) => {
      loader.load(this.url + path, (texture) => {
        this.loading--;
        if (this.disposed) { texture.dispose(); resolve(); return; }
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.generateMipmaps = false;
        texture.minFilter = THREE.LinearFilter;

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

        const material = new THREE.MeshBasicMaterial({
          map: texture, side: THREE.DoubleSide, transparent: true, opacity: this.opacity,
          depthTest: false, depthWrite: false,
        });
        const mesh = new THREE.Mesh(geometry, material);
        mesh.renderOrder = this.order + levelIndex + 1;
        mesh.frustumCulled = false;
        this.group.add(mesh);
        const centre = new THREE.Vector3().fromArray(faceDirection(face, (a0 + a1) / 2, (b0 + b1) / 2)).normalize();
        this.tiles.set(path, { mesh, level: levelIndex, centre });
        this.onChange();
        resolve();
      }, undefined, () => {
        this.loading--;
        this.tiles.delete(path);      // a missing tile leaves the blurrier one showing
        resolve();
      });
    });
  }

  _evict(forward) {
    const sharp = [];
    for (const [path, t] of this.tiles) if (t.mesh && t.level >= 0) sharp.push([path, t]);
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
  for (const f of FACES) new Image().src = `${tourUrl}panos/${pano.id}/preview/${f}.jpg`;
}
