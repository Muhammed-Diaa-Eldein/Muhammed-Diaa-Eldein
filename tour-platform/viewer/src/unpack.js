// Turning downloaded files into numbers: distance pictures and the surface model.
// The same code runs in a worker (the normal case, so the view keeps moving) or on the page.

async function inflate(bytes, kind) {
  if (typeof DecompressionStream === 'function') {
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream(kind));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }
  const { gunzipSync, unzlibSync } = await import('../vendor/fflate.js');    // iPhones before iOS 16.4
  return (kind === 'gzip' ? gunzipSync : unzlibSync)(bytes);
}

async function gunzip(buffer) {
  const bytes = new Uint8Array(buffer);
  // a server may have unpacked it on the way
  return bytes[0] === 0x1f && bytes[1] === 0x8b ? inflate(bytes, 'gzip') : bytes;
}

/**
 * The bytes of a PNG, exactly as they were written. Reading them back from a canvas would be
 * shorter, but some browsers (Brave, and Safari in private windows) change canvas pixels slightly
 * on purpose, and here a pixel is a distance.
 */
async function readPng(buffer) {
  const file = new Uint8Array(buffer), view = new DataView(buffer);
  if (view.getUint32(0) !== 0x89504e47) throw new Error('not a PNG');
  let width = 0, height = 0, step = 0;
  const parts = [];
  for (let at = 8; at + 8 <= file.length;) {
    const size = view.getUint32(at), name = view.getUint32(at + 4), data = at + 8;
    if (name === 0x49484452) {                         // IHDR
      width = view.getUint32(data);
      height = view.getUint32(data + 4);
      step = { 2: 3, 6: 4 }[file[data + 9]];
      if (file[data + 8] !== 8 || !step || file[data + 12]) throw new Error('this kind of PNG is not used for distances');
    } else if (name === 0x49444154) parts.push(file.subarray(data, data + size));      // IDAT
    at = data + size + 4;
  }
  const raw = await inflate(new Uint8Array(await new Blob(parts).arrayBuffer()), 'deflate');
  const line = width * step, px = new Uint8Array(line * height);
  if (raw.length < (line + 1) * height) throw new Error('the distance picture is not complete');
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (line + 1)], from = y * (line + 1) + 1, to = y * line;
    for (let i = 0; i < line; i++) {
      const left = i >= step ? px[to + i - step] : 0, up = y ? px[to + i - line] : 0;
      let add = 0;
      if (filter === 1) add = left;
      else if (filter === 2) add = up;
      else if (filter === 3) add = (left + up) >> 1;
      else if (filter === 4) {
        const corner = y && i >= step ? px[to + i - line - step] : 0;
        const a = Math.abs(up - corner), b = Math.abs(left - corner), c = Math.abs(left + up - 2 * corner);
        add = a <= b && a <= c ? left : b <= c ? up : corner;
      }
      px[to + i] = raw[from + i] + add;
    }
  }
  return { width, height, step, px };
}

/**
 * The surface model. Every corner is stored as a small step from where the triangle before it
 * suggests it should be, and every triangle as three numbers counted back from the newest corner.
 * The layout is described in docs/formats.md and written by pipeline/mantis_tour/mesh.py.
 */
export async function unpackModel(buffer, info) {
  const data = await gunzip(buffer);
  const n = info.vertices, m = info.triangles;
  if (data.length !== n * 10 + m * 9) throw new Error('the model file is not complete');
  const step = (k, i) => {
    const v = data[k * 2 * n + i] | (data[(k * 2 + 1) * n + i] << 8);
    return (v >> 1) ^ -(v & 1);
  };
  const at = n * 10, t = m * 3;
  const c = new Int32Array(n * 5);                 // x, y, z, u, v of every corner, still in whole steps
  const index = new Uint32Array(t);
  const tri = [0, 0, 0], fresh = [false, false, false];
  let count = 0, p0 = -1, p1 = -1, p2 = -1;        // the triangle before
  const inBefore = (x) => x === p0 || x === p1 || x === p2;
  for (let i = 0; i < t; i += 3) {
    let ahead = count;
    for (let k = 0; k < 3; k++) {
      const back = data[at + i + k] | (data[at + t + i + k] << 8) | (data[at + 2 * t + i + k] << 16);
      fresh[k] = back === 0;
      tri[k] = back ? ahead - back : ahead++;
    }
    for (let k = 0; k < 3; k++) {
      if (!fresh[k]) continue;
      const x = count;
      let a = -1, b = -1, known = 0;
      for (let j = 0; j < 3; j++) if (tri[j] < x) { a = b; b = tri[j]; known++; }
      if (known === 2 && p0 >= 0 && inBefore(a) && inBefore(b)) {
        const o = p0 !== a && p0 !== b ? p0 : (p1 !== a && p1 !== b ? p1 : p2);
        for (let j = 0; j < 5; j++) c[x * 5 + j] = c[a * 5 + j] + c[b * 5 + j] - c[o * 5 + j] + step(j, x);
      } else {
        const from = known ? b : x - 1;
        for (let j = 0; j < 5; j++) c[x * 5 + j] = (from >= 0 ? c[from * 5 + j] : 0) + step(j, x);
      }
      count++;
    }
    [p0, p1, p2] = tri;
    index[i] = p0; index[i + 1] = p1; index[i + 2] = p2;
  }
  const position = new Float32Array(n * 3), uv = new Float32Array(n * 2);
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < n; i++) {
    for (let k = 0; k < 3; k++) {
      const v = info.origin[k] + c[i * 5 + k] * info.step;
      position[i * 3 + k] = v;
      if (v < lo[k]) lo[k] = v;
      if (v > hi[k]) hi[k] = v;
    }
    uv[i * 2] = c[i * 5 + 3] / info.uvSteps;
    uv[i * 2 + 1] = c[i * 5 + 4] / info.uvSteps;
  }
  return { position, uv, index, lo, hi };
}

/** A distance picture: whole steps of `unit`, high byte in red, low byte in green. Also a half-size copy for the 3D shapes. */
export async function unpackDepth(buffer, unit) {
  const { width: w, height: h, step, px } = await readPng(buffer);
  const data = new Float32Array(w * h);
  for (let i = 0; i < data.length; i++) data[i] = (px[i * step] * 256 + px[i * step + 1]) * unit;
  const sw = w >> 1, sh = h >> 1, small = new Float32Array(sw * sh);
  for (let j = 0; j < sh; j++) for (let i = 0; i < sw; i++) small[j * sw + i] = data[j * 2 * w + i * 2];
  return { width: w, height: h, data, small };
}
