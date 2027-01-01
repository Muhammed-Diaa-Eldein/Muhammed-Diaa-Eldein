// Runs unpack.js away from the page, so the view never waits for it.
import { unpackDepth, unpackModel } from './unpack.js';

onmessage = async ({ data: { id, kind, buffer, info } }) => {
  try {
    if (kind === 'hello') { postMessage({ id, result: true }); return; }
    const result = kind === 'model' ? await unpackModel(buffer, info) : await unpackDepth(buffer, info);
    const parts = Object.values(result).filter((v) => ArrayBuffer.isView(v)).map((v) => v.buffer);
    postMessage({ id, result }, parts);
  } catch (err) {
    postMessage({ id, error: String(err?.message || err) });
  }
};
