// The scanned point cloud: loading it, and finding the scanned point under the pointer.

import * as THREE from '../vendor/three.module.min.js';

// File layout written by the pipeline: every x y z as float32, then every r g b as uint8.
export async function loadCloud(url, info) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`cloud ${response.status}`);
  const buffer = await response.arrayBuffer();
  const n = info.count;
  if (buffer.byteLength < n * 15) throw new Error('cloud file is shorter than the tour file says');
  const xyz = new Float32Array(buffer, 0, n * 3);
  const rgb = new Uint8Array(buffer, n * 12, n * 3);

  const toLinear = new Float32Array(256);
  for (let i = 0; i < 256; i++) {
    const c = i / 255;
    toLinear[i] = c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  }
  const colors = new Float32Array(n * 3);
  for (let i = 0; i < n * 3; i++) colors[i] = toLinear[rgb[i]];

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(xyz, 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  const material = new THREE.PointsMaterial({
    size: 0.045, sizeAttenuation: true, vertexColors: true, transparent: true, opacity: 1,
  });
  const points = new THREE.Points(geometry, material);
  points.frustumCulled = false;
  return { points, xyz, count: n };
}

// The first scanned point a ray meets. Returns null when the ray passes through empty space.
export function pickOnRay(xyz, count, origin, direction) {
  const ox = origin.x, oy = origin.y, oz = origin.z;
  const dx = direction.x, dy = direction.y, dz = direction.z;
  for (const widen of [1, 2.5]) {
    let best = -1, bestAlong = Infinity;
    for (let i = 0, j = 0; i < count; i++, j += 3) {
      const vx = xyz[j] - ox, vy = xyz[j + 1] - oy, vz = xyz[j + 2] - oz;
      const along = vx * dx + vy * dy + vz * dz;
      if (along < 0.25 || along >= bestAlong) continue;
      const off2 = vx * vx + vy * vy + vz * vz - along * along;
      const allowed = widen * Math.max(0.012, 0.006 * along);
      if (off2 <= allowed * allowed) { best = j; bestAlong = along; }
    }
    if (best >= 0) return new THREE.Vector3(xyz[best], xyz[best + 1], xyz[best + 2]);
  }
  return null;
}
