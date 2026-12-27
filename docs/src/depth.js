// The 3D shape of what each photo shows.
//
// The pipeline writes one "distance picture" per photo: for every direction, how far away
// the surface is. Here it becomes (1) a lookup used for the cursor, measuring and notes, and
// (2) a mesh: the photo pulled out into real space. Moving between two photos, and the
// dollhouse, are drawn from those meshes.
//
// The face table must stay identical to pipeline/mantis_tour/tiles.py.

import * as THREE from '../vendor/three.module.min.js';

export const FACES = ['f', 'r', 'b', 'l', 'u', 'd'];
const TAU = Math.PI * 2;

// ------------------------------------------------------------ distance picture

export class DepthMap {
  constructor(pano, width, height, data) {
    this.pano = pano;
    this.width = width;
    this.height = height;
    this.data = data;                       // metres, rows from straight up to straight down
    this.cos = Math.cos(THREE.MathUtils.degToRad(pano.heading));
    this.sin = Math.sin(THREE.MathUtils.degToRad(pano.heading));
    this.origin = new THREE.Vector3().fromArray(pano.position);
    this._texture = null;
  }

  _pixel(dir) {
    const x = this.cos * dir.x + this.sin * dir.y;          // into the photo's own frame
    const y = -this.sin * dir.x + this.cos * dir.y;
    const theta = Math.atan2(y, x);
    const phi = Math.atan2(dir.z, Math.hypot(x, y));
    let col = Math.floor((0.5 - theta / TAU) * this.width);
    col = ((col % this.width) + this.width) % this.width;
    const row = Math.min(this.height - 1, Math.max(0, Math.floor((0.5 - phi / Math.PI) * this.height)));
    return [col, row];
  }

  _at(col, row) {
    col = ((col % this.width) + this.width) % this.width;
    row = Math.min(this.height - 1, Math.max(0, row));
    return this.data[row * this.width + col];
  }

  _pointAt(col, row, out) {
    const theta = (0.5 - (col + 0.5) / this.width) * TAU;
    const phi = (0.5 - (row + 0.5) / this.height) * Math.PI;
    const r = this._at(col, row);
    const x = Math.cos(phi) * Math.cos(theta), y = Math.cos(phi) * Math.sin(theta);
    return out.set(
      this.origin.x + (this.cos * x - this.sin * y) * r,
      this.origin.y + (this.sin * x + this.cos * y) * r,
      this.origin.z + Math.sin(phi) * r);
  }

  /** Distance to the surface seen in world direction `dir` (unit vector). */
  distance(dir) {
    const [col, row] = this._pixel(dir);
    return this.data[row * this.width + col];
  }

  /** The surface point seen in direction `dir`, and which way that surface faces. */
  hit(dir, point, normal) {
    const [col, row] = this._pixel(dir);
    const r = this.data[row * this.width + col];
    point.copy(dir).multiplyScalar(r).add(this.origin);
    if (normal) {
      const k = 3;
      const tol = r * 0.06 + 0.04;
      const pick = (dc, dr, out) => {
        const rr = this._at(col + dc, row + dr);
        return Math.abs(rr - r) <= tol ? this._pointAt(col + dc, row + dr, out) : this._pointAt(col, row, out);
      };
      pick(k, 0, _p1).sub(pick(-k, 0, _p2));
      pick(0, k, _p3).sub(pick(0, -k, _p4));
      normal.crossVectors(_p1, _p3);
      if (normal.lengthSq() < 1e-12) normal.copy(dir).negate();
      normal.normalize();
      if (normal.dot(dir) > 0) normal.negate();
    }
    return r;
  }

  /** Can this photo see `point`? True unless a surface stands in the way. */
  sees(point, slack = 0.12) {
    _p1.copy(point).sub(this.origin);
    const d = _p1.length();
    if (d < 1e-3) return true;
    return this.distance(_p1.divideScalar(d)) >= d - slack - d * 0.03;
  }

  /** The whole distance picture as a texture: used to tell what this photo can and cannot see. */
  fullTexture() {
    if (this._full) return this._full;
    const t = new THREE.DataTexture(this.data, this.width, this.height, THREE.RedFormat, THREE.FloatType);
    t.minFilter = t.magFilter = THREE.NearestFilter;
    t.wrapS = THREE.RepeatWrapping;
    t.wrapT = THREE.ClampToEdgeWrapping;
    t.needsUpdate = true;
    this._full = t;
    return t;
  }

  texture() {
    if (this._texture) return this._texture;
    const w = this.width >> 1, h = this.height >> 1;         // half size is plenty for the mesh
    const small = new Float32Array(w * h);
    for (let j = 0; j < h; j++) {
      for (let i = 0; i < w; i++) small[j * w + i] = this.data[(j * 2) * this.width + i * 2];
    }
    const t = new THREE.DataTexture(small, w, h, THREE.RedFormat, THREE.FloatType);
    t.minFilter = t.magFilter = THREE.NearestFilter;
    t.wrapS = THREE.RepeatWrapping;
    t.wrapT = THREE.ClampToEdgeWrapping;
    t.needsUpdate = true;
    this._texture = t;
    return t;
  }
}

const _p1 = new THREE.Vector3(), _p2 = new THREE.Vector3(), _p3 = new THREE.Vector3(), _p4 = new THREE.Vector3();

export async function loadDepth(tourUrl, pano) {
  const res = await fetch(`${tourUrl}panos/${pano.id}/${pano.depth.file}`);
  if (!res.ok) throw new Error(`depth ${res.status}`);
  const blob = await res.blob();
  let source;
  try {
    source = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
  } catch {
    source = await createImageBitmap(blob);
  }
  const canvas = document.createElement('canvas');
  canvas.width = source.width;
  canvas.height = source.height;
  const g = canvas.getContext('2d', { willReadFrequently: true });
  g.drawImage(source, 0, 0);
  const px = g.getImageData(0, 0, canvas.width, canvas.height).data;
  const n = canvas.width * canvas.height;
  const data = new Float32Array(n);
  const unit = pano.depth.unit || 0.001;
  for (let i = 0; i < n; i++) data[i] = (px[i * 4] * 256 + px[i * 4 + 1]) * unit;
  return new DepthMap(pano, canvas.width, canvas.height, data);
}

// ------------------------------------------------------------------- the mesh

const grids = new Map();

/** A sphere of `cols` x `rows` points; the shader pushes each one out to its real distance. */
function gridGeometry(cols, rows) {
  const key = `${cols}x${rows}`;
  if (grids.has(key)) return grids.get(key);
  const count = cols * rows + 2;
  const grid = new Float32Array(count * 2);
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      grid[(j * cols + i) * 2] = (i + 0.5) / cols;
      grid[(j * cols + i) * 2 + 1] = (j + 0.5) / rows;
    }
  }
  const top = cols * rows, bottom = top + 1;
  grid.set([0.5, 0.0], top * 2);
  grid.set([0.5, 1.0], bottom * 2);
  const index = new Uint32Array((rows - 1) * cols * 6 + cols * 6);
  let k = 0;
  for (let j = 0; j < rows - 1; j++) {
    for (let i = 0; i < cols; i++) {
      const a = j * cols + i, b = j * cols + (i + 1) % cols;
      const c = a + cols, d = b + cols;
      index[k++] = a; index[k++] = c; index[k++] = b;
      index[k++] = b; index[k++] = c; index[k++] = d;
    }
  }
  for (let i = 0; i < cols; i++) {
    const n = (i + 1) % cols, last = (rows - 1) * cols;
    index[k++] = top; index[k++] = i; index[k++] = n;
    index[k++] = bottom; index[k++] = last + n; index[k++] = last + i;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(count * 3), 3));
  g.setAttribute('grid', new THREE.BufferAttribute(grid, 2));
  g.setIndex(new THREE.BufferAttribute(index, 1));
  g.userData.step = new THREE.Vector2(1 / cols, 1 / rows);
  grids.set(key, g);
  return g;
}

const VERTEX = /* glsl */`
  attribute vec2 grid;
  uniform sampler2D depthMap;
  uniform vec2 gridStep;
  uniform vec3 panoPos;
  uniform float heading;
  uniform float pull;          // < 1 draws the mesh a little nearer, so it wins over another mesh on the same wall
  uniform float nearWins;      // dollhouse: the photo taken closest to a surface is the one that shows
  varying vec3 vDir;
  varying vec3 vWorld;
  varying float vEdge;
  varying float vRange;

  float D(vec2 uv) { return texture2D(depthMap, uv).r; }

  void main() {
    float theta = (0.5 - grid.x) * 6.28318530718;
    float phi = (0.5 - grid.y) * 3.14159265359;
    vec3 d = vec3(cos(phi) * cos(theta), cos(phi) * sin(theta), sin(phi));
    float r = D(grid);
    float jump = max(
      max(abs(D(grid + vec2(gridStep.x, 0.0)) - r), abs(D(grid - vec2(gridStep.x, 0.0)) - r)),
      max(abs(D(grid + vec2(0.0, gridStep.y)) - r), abs(D(grid - vec2(0.0, gridStep.y)) - r)));
    vEdge = jump / max(r, 0.05);
    vRange = r;
    vDir = d;
    float c = cos(heading), s = sin(heading);
    vWorld = vec3(c * d.x - s * d.y, s * d.x + c * d.y, d.z) * r + panoPos;
    vec4 mv = viewMatrix * vec4(vWorld, 1.0);
    mv.xyz *= pull * (1.0 + nearWins * r);
    gl_Position = projectionMatrix * mv;
  }
`;

const FRAGMENT = /* glsl */`
  uniform sampler2D faceF, faceR, faceB, faceL, faceU, faceD;
  uniform float opacity;
  uniform float edgeLimit;     // a jump in distance larger than this is a stretched triangle
  uniform bool dropStretched;
  uniform bool contours;       // draw lines of equal distance and nothing else: the scan check
  uniform float maxRange;
  uniform float lodScale;
  varying vec3 vDir;
  varying vec3 vWorld;
  varying float vEdge;
  varying float vRange;

  vec3 photo(vec3 d, float lod) {
    vec3 a = abs(d);
    vec2 ab;
    if (a.x >= a.y && a.x >= a.z) {
      if (d.x > 0.0) { ab = vec2(-d.y, -d.z) / a.x; return textureLod(faceF, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb; }
      ab = vec2(d.y, -d.z) / a.x; return textureLod(faceB, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb;
    }
    if (a.y > a.x && a.y >= a.z) {
      if (d.y > 0.0) { ab = vec2(d.x, -d.z) / a.y; return textureLod(faceL, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb; }
      ab = vec2(-d.x, -d.z) / a.y; return textureLod(faceR, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb;
    }
    if (d.z > 0.0) { ab = vec2(-d.y, d.x) / a.z; return textureLod(faceU, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb; }
    ab = vec2(-d.y, -d.x) / a.z; return textureLod(faceD, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb;
  }

  void main() {
    // A stretched triangle joins something near to whatever is behind it: not a real surface.
    if (dropStretched && vEdge > edgeLimit) discard;
    if (vRange > maxRange) discard;
    float lod = log2(max(1.0, lodScale * distance(vWorld, cameraPosition) / max(vRange, 0.05)));
    if (contours) {
      // one line per 25 cm, kept about two pixels wide however steeply the surface is seen
      float steps = vRange * 4.0;
      float w = max(fwidth(steps), 1e-4);
      float line = 1.0 - smoothstep(w * 0.8, w * 1.8, abs(fract(steps) - 0.5));
      line *= 1.0 - smoothstep(0.2, 0.45, w);           // too dense to read: fade out
      gl_FragColor = vec4(0.65, 0.86, 0.37, line * 0.9);
    } else {
      gl_FragColor = vec4(photo(vDir, lod), opacity);
    }
    #include <colorspace_fragment>
  }
`;

const loader = new THREE.TextureLoader();

function loadFace(url) {
  return new Promise((resolve, reject) => {
    loader.load(url, (t) => {
      t.colorSpace = THREE.SRGBColorSpace;
      t.generateMipmaps = true;
      t.minFilter = THREE.LinearMipmapLinearFilter;
      t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping;
      resolve(t);
    }, undefined, reject);
  });
}

// ------------------------------------------------------------- the model

async function pixelsOf(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url} ${res.status}`);
  const blob = await res.blob();
  let source;
  try {
    source = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
  } catch {
    source = await createImageBitmap(blob);
  }
  const canvas = document.createElement('canvas');
  canvas.width = source.width;
  canvas.height = source.height;
  const g = canvas.getContext('2d', { willReadFrequently: true });
  g.drawImage(source, 0, 0);
  return g.getImageData(0, 0, canvas.width, canvas.height).data;
}

/**
 * The surface model of the whole scan. Its numbers travel inside a PNG, three bytes per pixel:
 * the corners (x, y, z as 16-bit steps between the bounds), then where each corner sits in the
 * wrapped picture (u, v as 16-bit), then the triangles (three corner numbers each).
 */
export async function loadModel(tourUrl, info) {
  const px = await pixelsOf(tourUrl + info.file);
  const byte = (i) => px[Math.floor(i / 3) * 4 + (i % 3)];
  const word = (i) => byte(i) | (byte(i + 1) << 8);
  const n = info.vertices, m = info.triangles;
  const [lo, hi] = info.bounds;
  const position = new Float32Array(n * 3);
  for (let i = 0; i < n * 3; i++) position[i] = lo[i % 3] + (word(i * 2) / 65535) * (hi[i % 3] - lo[i % 3]);
  const uv = new Float32Array(n * 2);
  let at = n * 6;
  for (let i = 0; i < n; i++) {
    uv[i * 2] = word(at + i * 6) / 65535;
    uv[i * 2 + 1] = word(at + i * 6 + 2) / 65535;
  }
  at = n * 12;
  const index = new Uint32Array(m * 3);
  for (let i = 0; i < m * 3; i++) index[i] = byte(at + i * 3) | (byte(at + i * 3 + 1) << 8) | (byte(at + i * 3 + 2) << 16);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(position, 3));
  geometry.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  geometry.setIndex(new THREE.BufferAttribute(index, 1));
  geometry.computeBoundingBox();
  geometry.computeBoundingSphere();
  const texture = await new Promise((resolve, reject) => loader.load(tourUrl + info.texture, resolve, undefined, reject));
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.flipY = false;
  texture.generateMipmaps = true;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.anisotropy = 8;
  return { geometry, texture };
}

// The model, painted from where two photos were taken. Each surface takes its colour from the
// photo that really sees it; where both do, the two are mixed as the visitor moves from one to
// the other. From photo A's own spot at mix 0 it looks exactly like photo A; at 1, like photo B.
const WALK_VERTEX = /* glsl */`
  varying vec3 vWorld;
  varying vec2 vUv;
  void main() {
    vWorld = position;
    vUv = uv;
    gl_Position = projectionMatrix * viewMatrix * vec4(position, 1.0);
  }
`;

const PHOTO_FN = (tag) => /* glsl */`
  vec3 photo${tag}(vec3 d, float lod) {
    vec3 a = abs(d);
    vec2 ab;
    if (a.x >= a.y && a.x >= a.z) {
      if (d.x > 0.0) { ab = vec2(-d.y, -d.z) / a.x; return textureLod(${tag}F, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb; }
      ab = vec2(d.y, -d.z) / a.x; return textureLod(${tag}B, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb;
    }
    if (a.y > a.x && a.y >= a.z) {
      if (d.y > 0.0) { ab = vec2(d.x, -d.z) / a.y; return textureLod(${tag}L, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb; }
      ab = vec2(-d.x, -d.z) / a.y; return textureLod(${tag}R, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb;
    }
    if (d.z > 0.0) { ab = vec2(-d.y, d.x) / a.z; return textureLod(${tag}U, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb; }
    ab = vec2(-d.y, -d.x) / a.z; return textureLod(${tag}D, vec2(0.5 + 0.5 * ab.x, 0.5 - 0.5 * ab.y), lod).rgb;
  }
`;

const WALK_FRAGMENT = /* glsl */`
  uniform sampler2D aF, aR, aB, aL, aU, aD, bF, bR, bB, bL, bU, bD;
  uniform sampler2D depthA, depthB;
  uniform vec3 posA, posB;
  uniform float headA, headB;
  uniform float mixT;          // 0 = photo A, 1 = photo B
  uniform float opacity;
  uniform bool onlySeen;       // draw only what photo A sees, and nothing else
  uniform float lodScale;
  uniform sampler2D own;       // the model's own wrapped picture, made from every photo
  varying vec3 vWorld;
  varying vec2 vUv;
  ${PHOTO_FN('a')}
  ${PHOTO_FN('b')}

  // the direction of a point in a photo's own frame, and how well that photo sees the point
  vec3 toPhoto(vec3 world, vec3 pos, float heading) {
    vec3 d = world - pos;
    float c = cos(heading), s = sin(heading);
    return vec3(c * d.x + s * d.y, -s * d.x + c * d.y, d.z);
  }
  float seen(sampler2D depth, vec3 d, float range) {
    float theta = atan(d.y, d.x);
    float phi = asin(clamp(d.z / range, -1.0, 1.0));
    float there = texture2D(depth, vec2(0.5 - theta / 6.28318530718, 0.5 - phi / 3.14159265359)).r;
    if (there <= 0.0) return 0.0;
    return 1.0 - smoothstep(0.06 + 0.03 * range, 0.2 + 0.06 * range, range - there);
  }

  void main() {
    vec3 dA = toPhoto(vWorld, posA, headA), dB = toPhoto(vWorld, posB, headB);
    float rA = max(length(dA), 0.05), rB = max(length(dB), 0.05);
    float eyeDist = distance(vWorld, cameraPosition);
    float sA = seen(depthA, dA, rA);
    vec3 cA = photoa(dA, log2(max(1.0, lodScale * eyeDist / rA)));
    if (onlySeen) {
      gl_FragColor = vec4(cA, opacity * sA);
    } else {
      float sB = seen(depthB, dB, rB);
      vec3 cB = photob(dB, log2(max(1.0, lodScale * eyeDist / rB)));
      // a photo that cannot see this surface keeps a sliver of weight, so nothing ever pops
      float wA = (1.0 - mixT) * max(sA, 0.03), wB = mixT * max(sB, 0.03);
      vec3 both = (cA * wA + cB * wB) / max(wA + wB, 1e-5);
      // A surface neither photo sees (the side of a shelf, the wall behind a lamp) would be
      // painted with whatever stands in front of it. The model's own picture, made from all the
      // photos, is the honest colour there. It only shows part of the way: at both ends of the
      // walk the picture is the photo itself.
      float sure = (1.0 - mixT) * sA + mixT * sB;
      float part = (1.0 - smoothstep(0.08, 0.4, sure)) * smoothstep(0.0, 0.12, mixT) * (1.0 - smoothstep(0.88, 1.0, mixT));
      gl_FragColor = vec4(mix(both, texture2D(own, vUv).rgb, part), opacity);
    }
    #include <colorspace_fragment>
  }
`;

/** Everything needed to draw photos in 3D, loaded once per photo and kept for reuse. */
export class Space {
  constructor(tourUrl, renderer) {
    this.tourUrl = tourUrl;
    this.renderer = renderer;
    this.depths = new Map();        // pano id -> Promise<DepthMap>
    this.ready = new Map();         // pano id -> DepthMap, once loaded
    this.faces = new Map();         // "id/level" -> { promise, textures, size, used }
    this.maxSharp = 5;
    this.modelReady = null;         // { geometry, texture } once loaded
  }

  /** The surface model of the scan, if this tour has one. */
  model(info) {
    if (!info) return Promise.resolve(null);
    if (!this._model) {
      this._model = loadModel(this.tourUrl, info).then((m) => { this.modelReady = m; return m; })
        .catch((err) => { console.warn('The model could not be loaded:', err); return null; });
    }
    return this._model;
  }

  /** The model with its own wrapped picture: the dollhouse and the floor plan. */
  houseMesh(model) {
    const mesh = new THREE.Mesh(model.geometry, new THREE.MeshBasicMaterial({ map: model.texture }));
    mesh.userData.model = true;
    return mesh;
  }

  /** The model painted from photo `a`, turning into photo `b` as `mixT` goes from 0 to 1. */
  walkMesh(model, a, b) {
    const uniforms = {
      depthA: { value: a.depth.fullTexture() }, depthB: { value: b.depth.fullTexture() },
      posA: { value: new THREE.Vector3().fromArray(a.pano.position) },
      posB: { value: new THREE.Vector3().fromArray(b.pano.position) },
      headA: { value: THREE.MathUtils.degToRad(a.pano.heading) },
      headB: { value: THREE.MathUtils.degToRad(b.pano.heading) },
      mixT: { value: 0 }, opacity: { value: 1 }, onlySeen: { value: false }, lodScale: { value: 1 },
      own: { value: model.texture },
    };
    ['F', 'R', 'B', 'L', 'U', 'D'].forEach((name, i) => {
      uniforms[`a${name}`] = { value: a.faces.textures[i] };
      uniforms[`b${name}`] = { value: b.faces.textures[i] };
    });
    const material = new THREE.ShaderMaterial({ uniforms, vertexShader: WALK_VERTEX, fragmentShader: WALK_FRAGMENT });
    const mesh = new THREE.Mesh(model.geometry, material);
    mesh.userData.faceSize = Math.min(a.faces.size, b.faces.size);
    return mesh;
  }

  depth(pano) {
    if (!pano.depth) return Promise.resolve(null);
    if (!this.depths.has(pano.id)) {
      const p = loadDepth(this.tourUrl, pano).then((d) => { this.ready.set(pano.id, d); return d; })
        .catch(() => null);
      this.depths.set(pano.id, p);
    }
    return this.depths.get(pano.id);
  }

  depthNow(pano) { return this.ready.get(pano.id) || null; }

  /** The six face pictures of a photo, as textures. `sharp` picks the 1024 set over the preview. */
  textures(pano, sharp) {
    const level = sharp && pano.tiles.levels.some((l) => l.faceSize === 1024 && l.tiles === 1) ? 'l1024' : 'preview';
    const key = `${pano.id}/${level}`;
    let entry = this.faces.get(key);
    if (!entry) {
      const base = `${this.tourUrl}panos/${pano.id}/`;
      const ext = pano.tiles.format || 'jpg';
      const urls = FACES.map((f) => (level === 'preview' ? `${base}preview/${f}.${ext}` : `${base}l1024/${f}_0_0.${ext}`));
      entry = { textures: null, size: level === 'preview' ? pano.tiles.preview : 1024, sharp: level !== 'preview' };
      entry.promise = Promise.all(urls.map(loadFace)).then((t) => { entry.textures = t; return entry; });
      this.faces.set(key, entry);
    }
    entry.used = performance.now();
    if (level !== 'preview') this._trim();
    return entry.promise;
  }

  _trim() {
    const sharp = [...this.faces].filter(([, e]) => e.sharp && e.textures && !e.held);
    if (sharp.length <= this.maxSharp) return;
    sharp.sort((a, b) => a[1].used - b[1].used);
    for (const [key, e] of sharp.slice(0, sharp.length - this.maxSharp)) {
      e.textures.forEach((t) => t.dispose());
      this.faces.delete(key);
    }
  }

  /** A mesh of one photo in real space. */
  mesh(pano, depth, faces, { detail = 'fine' } = {}) {
    const geometry = detail === 'fine' ? gridGeometry(512, 256) : gridGeometry(256, 128);
    const uniforms = {
      depthMap: { value: depth.texture() },
      gridStep: { value: geometry.userData.step },
      panoPos: { value: new THREE.Vector3().fromArray(pano.position) },
      heading: { value: THREE.MathUtils.degToRad(pano.heading) },
      pull: { value: 1 },
      nearWins: { value: 0 },
      opacity: { value: 1 },
      edgeLimit: { value: detail === 'fine' ? 0.06 : 0.1 },
      dropStretched: { value: false },
      contours: { value: false },
      maxRange: { value: 1e9 },
      lodScale: { value: 1 },
    };
    ['faceF', 'faceR', 'faceB', 'faceL', 'faceU', 'faceD'].forEach((name, i) => {
      uniforms[name] = { value: faces.textures[i] };
    });
    const material = new THREE.ShaderMaterial({ uniforms, vertexShader: VERTEX, fragmentShader: FRAGMENT });
    const mesh = new THREE.Mesh(geometry, material);
    mesh.frustumCulled = false;
    mesh.userData.faceSize = faces.size;
    mesh.userData.pano = pano;
    return mesh;
  }
}

/** Tell a mesh how sharp its picture needs to be for the current camera. */
export function setLod(mesh, camera, viewportHeight) {
  const pixel = THREE.MathUtils.degToRad(camera.fov) / viewportHeight;
  const texel = (Math.PI / 2) / mesh.userData.faceSize;
  // `soften` above 1 asks for a softer picture: a walk uses it mid-step, the way a film blurs motion
  mesh.material.uniforms.lodScale.value = (pixel / texel) * (mesh.userData.soften ?? 1);
}
