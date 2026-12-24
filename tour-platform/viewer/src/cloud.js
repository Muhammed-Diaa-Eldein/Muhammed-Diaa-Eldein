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

// Where a ray first meets a scanned surface. Returns null when it meets none.
//
// A scan is a scatter of points, so a thin ray can pass between the points of a wall and
// hit whatever is behind it. To avoid that, points are collected in a narrow cone around
// the ray, and the answer is the nearest depth at which several of them sit together.
export function pickOnRay(xyz, count, origin, direction) {
  const ox = origin.x, oy = origin.y, oz = origin.z;
  const dx = direction.x, dy = direction.y, dz = direction.z;
  const depth = [], off = [];
  for (let i = 0, j = 0; i < count; i++, j += 3) {
    const vx = xyz[j] - ox, vy = xyz[j + 1] - oy, vz = xyz[j + 2] - oz;
    const along = vx * dx + vy * dy + vz * dz;
    if (along < 0.25) continue;
    const off2 = vx * vx + vy * vy + vz * vz - along * along;
    const reach = Math.max(0.04, 0.02 * along);
    if (off2 <= reach * reach) { depth.push(along); off.push(off2); }
  }
  const order = depth.map((_, i) => i).sort((a, b) => depth[a] - depth[b]);
  const NEEDED = 4, SLAB = 0.08, GAP = 0.03;
  for (let s = 0; s + NEEDED - 1 < order.length; s++) {
    if (depth[order[s + NEEDED - 1]] - depth[order[s]] > SLAB) continue;      // a stray point, not a surface
    // Follow this surface for as long as its points keep coming without a gap, so the far
    // side of a thin wall is not mixed in. Then average the few points closest to the ray,
    // which evens out the scanner's noise.
    const surface = [order[s]];
    for (let k = s + 1; k < order.length && depth[order[k]] - depth[order[k - 1]] <= GAP; k++) {
      surface.push(order[k]);
    }
    surface.sort((a, b) => off[a] - off[b]);
    const nearest = surface.slice(0, 6);
    const best = nearest.reduce((sum, i) => sum + depth[i], 0) / nearest.length;
    return new THREE.Vector3(ox + dx * best, oy + dy * best, oz + dz * best);
  }
  return null;
}
