// Pictures on their way from the server to the graphics card.
//
// Three things make a picture cost a dropped frame: unpacking it, and handing it to the graphics
// card, and doing many at once. So pictures are unpacked away from the page's own thread, and
// handed over a few at a time, between frames.

import * as THREE from '../vendor/three.module.min.js';

const PER_FRAME_MS = 4;            // time given to hand-overs in one frame; a frame at 60 per second has 16
let renderer = null;
let bitmaps = typeof createImageBitmap === 'function', refused = 0;

/** Totals since the page opened, for the self-check. */
export const traffic = { files: 0, bytes: 0, failed: 0, longest: 0 };

export function useRenderer(r) { renderer = r; }

// ------------------------------------------------------- to the graphics card

const queue = [];
let running = false;

function work() {
  running = false;
  const t0 = performance.now();
  while (queue.length && performance.now() - t0 < PER_FRAME_MS) {
    const { texture, done } = queue.shift();
    if (!texture.userData.dropped && renderer) {
      const t = performance.now();
      const more = texture.userData.slices ? nextSlice(texture) : renderer.initTexture(texture);
      traffic.longest = Math.max(traffic.longest, performance.now() - t);
      if (more) { queue.unshift({ texture, done }); break; }      // the rest of it in the next frames
    }
    done(texture);
  }
  if (queue.length) { running = true; requestAnimationFrame(work); }
}

// The picture on the 3D model is 4096 across: too much to hand over in one frame. It goes in slices.
const SLICE = 512;
const _at = new THREE.Vector2();

async function inSlices(bitmap) {
  const { width, height } = bitmap;
  const texture = new THREE.DataTexture(null, width, height);
  texture.source.dataReady = false;          // room for the picture first, the picture itself in slices
  texture.userData.slices = [];
  for (let y = 0; y < height; y += SLICE) {
    const part = await createImageBitmap(bitmap, 0, y, width, Math.min(SLICE, height - y));
    texture.userData.slices.push({ y, part });
  }
  bitmap.close?.();
  return texture;
}

/** Hand over the next slice. Returns whether there are more to come. */
function nextSlice(texture) {
  const { slices } = texture.userData;
  if (!texture.userData.room) { texture.userData.room = true; renderer.initTexture(texture); return true; }
  const { y, part } = slices.shift();
  const from = new THREE.Texture(part);
  const mipmaps = texture.generateMipmaps;
  texture.generateMipmaps = mipmaps && !slices.length;      // the smaller copies are made once, at the end
  renderer.copyTextureToTexture(from, texture, null, _at.set(0, y));
  texture.generateMipmaps = mipmaps;
  part.close?.();
  if (!slices.length) delete texture.userData.slices;
  return slices.length > 0;
}

/** Put a texture on the graphics card when there is time. Resolves once it is there. */
export function upload(texture, { first = false } = {}) {
  return new Promise((done) => {
    queue[first ? 'unshift' : 'push']({ texture, done });
    if (!running) { running = true; requestAnimationFrame(work); }
  });
}

// ------------------------------------------------------------ from the server

/** Some tours keep many tiles in one file (see `packed` in docs/formats.md): which bytes to ask for. */
const whole = new Map();           // url -> Promise<Blob>, for hosts that cannot send a part of a file

async function fetchBlob(url, { signal, range, priority } = {}) {
  if (range && whole.has(url)) return (await whole.get(url)).slice(range[0], range[1]);
  const res = await fetch(url, {
    signal, priority,
    headers: range ? { Range: `bytes=${range[0]}-${range[1] - 1}` } : undefined,
  });
  if (!res.ok) {
    traffic.failed++;
    const err = new Error(`${url} ${res.status}`);
    err.missing = res.status === 404 || res.status === 410;
    throw err;
  }
  traffic.files++;
  if (range && res.status !== 206) {
    const all = res.blob();
    whole.set(url, all);
    all.catch(() => whole.delete(url));
    const blob = await all;
    traffic.bytes += blob.size;
    return blob.slice(range[0], range[1]);
  }
  const blob = await res.blob();
  traffic.bytes += blob.size;
  return blob;
}

function viaImage(blob) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const image = new Image();
    image.onload = () => { URL.revokeObjectURL(url); resolve(image); };
    image.onerror = () => { URL.revokeObjectURL(url); reject(new Error('unreadable picture')); };
    image.src = url;
  });
}

/** Fetch and unpack a picture into a texture that is not on the graphics card yet. */
export async function fetchTexture(url, options = {}) {
  const blob = await fetchBlob(url, options);
  const flip = options.flip !== false;
  let texture = null;
  if (bitmaps) {
    try {
      const bitmap = await createImageBitmap(blob, { imageOrientation: flip ? 'flipY' : 'none', premultiplyAlpha: 'none' });
      const { width } = bitmap;
      if (width > 2048) texture = await inSlices(bitmap);
      else {
        texture = new THREE.Texture(bitmap);
        // once the card has the picture, the copy in memory is not needed
        texture.onUpdate = () => { bitmap.close?.(); texture.onUpdate = null; };
      }
      texture.flipY = false;                 // the bitmap was flipped while unpacking
      texture.userData.width = width;
    } catch { texture = null; }
  }
  if (!texture) {
    texture = new THREE.Texture(await viaImage(blob));
    // the browser can read this picture, only not this way: after a few of those, stop trying
    if (bitmaps && ++refused > 2) bitmaps = false;
    texture.flipY = flip;
    texture.userData.width = texture.image.width;
  }
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.generateMipmaps = true;
  texture.minFilter = options.smooth ? THREE.LinearMipmapLinearFilter : THREE.LinearMipmapNearestFilter;
  texture.magFilter = THREE.LinearFilter;
  texture.wrapS = texture.wrapT = THREE.ClampToEdgeWrapping;
  texture.needsUpdate = true;
  return texture;
}

/** Let go of a texture, also one still waiting its turn. */
export function dropTexture(texture) {
  texture.userData.dropped = true;
  for (const { part } of texture.userData.slices ?? []) part.close?.();
  texture.image?.close?.();
  texture.dispose();
}
