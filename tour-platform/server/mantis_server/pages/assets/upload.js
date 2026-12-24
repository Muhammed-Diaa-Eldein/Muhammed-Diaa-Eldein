// The field upload page. Each file goes up in pieces. Before each file, and after any dropped
// connection, the page asks the server how much of the file it already has and carries on from
// there, so nothing is sent twice and nothing is lost.

import { $, api, bytes, el, enc, jobUrl, shell, signInAgain } from './common.js';
import { Sha256 } from './sha256.js';

const PIECE = 8 * 1024 * 1024;          // bytes sent per request
const STALL = 60_000;                   // a request that moves nothing for this long is given up and retried
const WAITS = [1, 2, 4, 8, 15, 30];     // seconds between tries after a dropped connection
const MAX_TRIES = 24;
const PHOTO = ['jpg', 'jpeg', 'png'];
const CLOUD = ['ply', 'las', 'laz', 'xyz'];

/** @type {{file: File, dest: string, state: string, sent: number, message: string, node?: HTMLElement}[]} */
let items = [];
let known = [];                         // jobs already on the server, for the suggestions
let onServer = [];                      // files the chosen job already has
let running = false;
let paused = false;
let allDone = false;                    // everything chosen is at the office, and the build was asked for if wanted
let currentRequest = null;

// ------------------------------------------------------------ where files go

/** Where a picked file is saved in the job folder. `rel` is its path inside the picked folder. */
export function destination(rel) {
  const parts = rel.split('/').filter(Boolean);
  const name = parts[parts.length - 1];
  const lower = name.toLowerCase();
  const ext = lower.includes('.') ? lower.split('.').pop() : '';
  if (parts.length > 1) {
    if (parts[0].toLowerCase() === 'photos') parts[0] = 'photos';
    return parts.join('/');
  }
  if (PHOTO.includes(ext)) return `photos/${name}`;
  if (CLOUD.includes(ext)) return `cloud.${ext}`;
  if (ext === 'tum' || (ext === 'txt' && /traj|pose|path/.test(lower))) return 'trajectory.txt';
  if (ext === 'txt' && /mark|control/.test(lower)) return 'marks.txt';
  return name;
}

function add(file, rel) {
  allDone = false;
  const name = rel.split('/').pop();
  if (!name || name.startsWith('.') || /^(thumbs\.db|desktop\.ini)$/i.test(name)) return;   // files computers add by themselves
  const dest = destination(rel);
  const same = items.find((it) => it.dest === dest);
  if (same) {
    if (same.file.size === file.size && same.file.name === file.name) return;                // picked twice
    items.push({ file, dest, state: 'failed', sent: 0,
      message: `Two of the chosen files would be saved as ${dest}. Remove the one that does not belong.` });
    return;
  }
  items.push({ file, dest, state: 'waiting', sent: 0, message: '' });
}

function addPicked(fileList) {
  const files = [...fileList];
  // a picked folder gives each file a path that starts with the folder's own name: drop that
  for (const file of files) {
    const rel = file.webkitRelativePath ? file.webkitRelativePath.split('/').slice(1).join('/') : file.name;
    add(file, rel || file.name);
  }
  draw();
}

async function addDropped(event) {
  const entries = [...(event.dataTransfer.items || [])].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.length) { addPicked(event.dataTransfer.files); return; }
  const readAll = (reader) => new Promise((resolve) => {
    const all = [];
    const more = () => reader.readEntries((batch) => { if (!batch.length) resolve(all); else { all.push(...batch); more(); } }, () => resolve(all));
    more();
  });
  const walk = async (entry, prefix) => {
    if (entry.isFile) {
      const file = await new Promise((resolve) => entry.file(resolve, () => resolve(null)));
      if (file) add(file, prefix + entry.name);
    } else if (entry.isDirectory) {
      for (const child of await readAll(entry.createReader())) await walk(child, `${prefix}${entry.name}/`);
    }
  };
  // one dropped folder is the job folder itself: its name is left out, like a picked folder
  const single = entries.length === 1 && entries[0].isDirectory;
  for (const entry of entries) {
    if (single) for (const child of await readAll(entry.createReader())) await walk(child, '');
    else await walk(entry, '');
  }
  draw();
}

// ------------------------------------------------------------------ drawing

const WORDS = {
  waiting: () => 'Waiting',
  checking: () => 'Checking what the office already has…',
  uploading: (it) => `Uploading, ${Math.floor(100 * it.sent / Math.max(1, it.file.size))}%`,
  retrying: (it) => it.message,
  done: () => 'Uploaded',
  there: () => 'Already at the office',
  differs: () => 'A different file with this name is already at the office',
  failed: (it) => it.message,
};

function drawItem(it) {
  const row = it.node || (it.node = el('li'));
  row.className = it.state;
  const shown = it.file.name === it.dest.split('/').pop() ? it.dest : `${it.file.name}`;
  const side = el('div', { class: 'side' });
  if (it.state === 'differs' && !running) {
    side.append(el('button', { type: 'button', class: 'btn-quiet', text: 'Replace it',
      onclick: () => { it.replace = true; it.state = 'waiting'; draw(); } }));
  }
  if (!running && !['done', 'there'].includes(it.state)) {
    side.append(el('button', { type: 'button', class: 'x', 'aria-label': `Remove ${it.file.name} from the list`, text: '×',
      onclick: () => { items = items.filter((other) => other !== it); row.remove(); draw(); } }));
  }
  row.replaceChildren(
    el('span', { class: 'name' }, shown,
      shown !== it.dest ? el('small', { text: `  saved as ${it.dest}` }) : null,
      el('small', { text: `  ${bytes(it.file.size)}` })),
    el('span', { class: 'state', text: WORDS[it.state](it) }),
    side);
  if (['uploading', 'retrying', 'checking'].includes(it.state)) {
    row.append(el('progress', { max: Math.max(1, it.file.size), value: it.sent }));
  }
  return row;
}

function drawNeeds() {
  const have = [...items.filter((it) => it.state !== 'failed').map((it) => it.dest), ...onServer];
  const photos = have.filter((d) => d.startsWith('photos/') && PHOTO.includes(d.split('.').pop().toLowerCase())).length;
  const path = have.some((d) => ['trajectory.txt', 'trajectory.tum', 'traj.txt', 'poses.txt'].includes(d));
  const cloud = have.some((d) => /^(cloud\.(ply|las|laz|xyz)|pointcloud\.ply)$/.test(d));
  $('needPath').className = path ? 'have' : '';
  $('needPhotos').className = photos ? 'have' : '';
  $('needPhotos').textContent = photos ? `${photos} photo${photos === 1 ? '' : 's'}` : '360 photos';
  $('needCloud').className = cloud ? 'have' : '';
  $('needCloud').textContent = cloud ? 'Point cloud' : 'Point cloud (optional)';
  return { path, photos, cloud };
}

function drawTotal() {
  const all = items.reduce((sum, it) => sum + it.file.size, 0);
  const sent = items.reduce((sum, it) => sum + (['done', 'there'].includes(it.state) ? it.file.size : it.sent), 0);
  const finished = items.filter((it) => ['done', 'there'].includes(it.state)).length;
  $('total').hidden = !items.length;
  $('totalText').textContent = `${finished} of ${items.length} file${items.length === 1 ? '' : 's'} · ${bytes(sent)} of ${bytes(all)}`;
  $('totalBar').max = Math.max(1, all);
  $('totalBar').value = sent;
}

function draw() {
  const list = $('files');
  const rows = items.map(drawItem);
  if (rows.length !== list.children.length || rows.some((r, i) => list.children[i] !== r)) list.replaceChildren(...rows);
  drawNeeds();
  drawTotal();
  const todo = items.some((it) => ['waiting', 'retrying', 'uploading', 'checking'].includes(it.state));
  const named = $('client').value.trim() && $('apartment').value.trim();
  $('start').disabled = running || !named || !(todo || (items.length && $('thenBuild').checked));
  $('start').hidden = running || allDone;
  $('toJobs').hidden = !allDone;
  $('toJobs').className = allDone ? 'btn big' : 'btn-quiet';
  $('pause').hidden = !running;
  for (const id of ['client', 'apartment', 'title', 'pickFolder', 'pickFiles']) $(id).disabled = running;
}

function say(kind, text) {
  $('problem').hidden = kind !== 'problem';
  $('good').hidden = kind !== 'good';
  if (kind) $(kind).textContent = text;
}

// ---------------------------------------------------------------- uploading

class Gone extends Error {}             // the connection dropped: worth trying again
class Stop extends Error {}             // the server said no, in words for the person: do not try again

const sleep = (seconds) => new Promise((resolve) => {
  const wake = () => { clearTimeout(timer); removeEventListener('online', wake); resolve(); };
  const timer = setTimeout(wake, seconds * 1000);
  addEventListener('online', wake);     // the network coming back ends the wait early
});

/** Send one piece. Answers { status, data } or throws Gone. */
function put(url, body, headers, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    currentRequest = xhr;
    let stall;
    const alive = () => { clearTimeout(stall); stall = setTimeout(() => xhr.abort(), STALL); };
    xhr.open('PUT', url);
    for (const [name, value] of Object.entries(headers)) xhr.setRequestHeader(name, value);
    xhr.upload.onprogress = (e) => { alive(); onProgress(e.loaded); };
    xhr.onload = () => {
      clearTimeout(stall);
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* no body */ }
      resolve({ status: xhr.status, data });
    };
    xhr.onerror = xhr.onabort = xhr.ontimeout = () => { clearTimeout(stall); reject(new Gone()); };
    alive();
    xhr.send(body);
  });
}

async function whatIsThere(url) {
  let res;
  try { res = await fetch(url, { method: 'HEAD', cache: 'no-store' }); } catch { throw new Gone(); }
  if (res.status === 401) { signInAgain(); throw new Stop('You have been signed out. Sign in again, then start the upload again.'); }
  if (res.status === 404) throw new Stop('The job is no longer on the server. Go back to Jobs and check.');
  if (!res.ok) throw new Stop(`The server refused this file name (${res.status}). Rename the file and try again.`);
  return { offset: Number(res.headers.get('Upload-Offset') || 0), complete: res.headers.get('Upload-Complete') === '1' };
}

async function feed(hasher, file, from, to, it) {
  for (let at = from; at < to; at += PIECE) {
    if (paused) throw new Gone();
    hasher.update(new Uint8Array(await file.slice(at, Math.min(to, at + PIECE)).arrayBuffer()));
    it.sent = Math.min(to, at + PIECE);
    drawItem(it); drawTotal();
  }
}

async function sendFile(base, it) {
  const { file } = it;
  const url = `${base}/files/${it.dest.split('/').map(enc).join('/')}`;
  let hasher = new Sha256();
  let hashed = 0;                       // the hasher has taken the file's bytes up to here
  let tries = 0;
  let badSums = 0;

  for (;;) {
    if (paused) return;
    try {
      it.state = 'checking'; drawItem(it);
      let { offset, complete } = await whatIsThere(url);
      if (it.replace && (complete || offset > file.size || badSums)) {
        const gone = await api(url, { method: 'DELETE' });
        if (!gone.ok && gone.status !== 404) throw new Stop(gone.data.detail);
        offset = 0; complete = false; it.replace = false;
      } else if (complete) {
        it.state = offset === file.size ? 'there' : 'differs';
        it.sent = file.size;
        return;
      } else if (offset > file.size) {
        it.state = 'differs';
        return;
      }
      // bring the checksum up to where the server is
      if (offset < hashed) { hasher = new Sha256(); hashed = 0; }
      await feed(hasher, file, hashed, offset, it);
      hashed = offset;
      it.sent = offset;
      it.state = 'uploading'; drawItem(it);

      do {
        if (paused) return;
        const end = Math.min(file.size, offset + PIECE);
        const piece = new Uint8Array(await file.slice(offset, end).arrayBuffer());
        const before = hasher.clone();
        hasher.update(piece);
        const last = end === file.size;
        const headers = { 'Content-Type': 'application/octet-stream' };
        if (last) { headers['Upload-Complete'] = '1'; headers['Upload-Sha256'] = hasher.hex(); }
        let answer;
        try {
          answer = await put(`${url}?offset=${offset}`, piece, headers, (loaded) => {
            it.sent = offset + loaded; drawItem(it); drawTotal();
          });
        } catch (err) {
          hasher = before;              // the piece may have arrived only in part
          hashed = offset;
          throw err;
        }
        if (answer.status === 200) {
          offset = end; hashed = end; tries = 0;
          it.sent = offset; drawItem(it); drawTotal();
        } else if (answer.status === 409 && typeof answer.data.offset === 'number') {
          hasher = before; hashed = offset;
          throw new Gone();             // the server has a different amount than we thought: ask again
        } else if (answer.status === 422) {
          badSums += 1;
          if (badSums > 2) throw new Stop('This file keeps arriving damaged. Check the file on this device, then try again.');
          hasher = new Sha256(); hashed = 0;
          throw new Gone();             // the server removed the damaged copy: send it again from the start
        } else if (answer.status === 401) {
          signInAgain();
          throw new Stop('You have been signed out. Sign in again, then start the upload again.');
        } else if (answer.status === 0 || answer.status >= 500 && answer.status !== 507) {
          hasher = before; hashed = offset;
          throw new Gone();
        } else {
          throw new Stop(answer.data.detail || `The server refused this file (${answer.status}).`);
        }
      } while (offset < file.size);
      it.state = 'done';
      return;
    } catch (err) {
      if (err instanceof Stop) { it.state = 'failed'; it.message = err.message; return; }
      if (paused) return;
      tries += 1;
      if (tries > MAX_TRIES) {
        it.state = 'failed';
        it.message = 'The connection kept dropping. Check the Wi-Fi, then press Start the upload to carry on.';
        return;
      }
      const wait = WAITS[Math.min(tries - 1, WAITS.length - 1)];
      it.state = 'retrying';
      it.message = navigator.onLine === false
        ? 'No connection. The upload carries on by itself when it is back.'
        : `The connection dropped. Trying again in ${wait} second${wait === 1 ? '' : 's'}…`;
      drawItem(it);
      await sleep(wait);
    }
  }
}

async function start() {
  const client = $('client').value.trim();
  const apartment = $('apartment').value.trim();
  say(null);
  running = true; paused = false;
  draw();
  let lock = null;
  try { lock = await navigator.wakeLock?.request('screen'); } catch { /* the screen may sleep; the upload resumes after */ }

  const made = await api('/api/jobs', { method: 'POST', body: { client, apartment, title: $('title').value.trim() } });
  if (!made.ok) {
    running = false;
    say('problem', made.data.detail);
    draw();
    lock?.release?.();
    return;
  }
  const job = made.data;
  // the server may have tidied the names (spare spaces) or matched an existing job
  $('client').value = job.client; $('apartment').value = job.apartment;
  onServer = (job.file_list || []).filter((f) => f.complete).map((f) => f.path);
  const base = jobUrl(job.client, job.apartment);

  for (const it of items) {
    if (paused) break;
    if (!['waiting', 'retrying', 'uploading', 'checking'].includes(it.state)) continue;
    await sendFile(base, it);
    if (paused && !['done', 'there', 'differs', 'failed'].includes(it.state)) it.state = 'waiting';
    drawItem(it); drawTotal();
  }
  running = false;
  lock?.release?.();

  const failed = items.filter((it) => it.state === 'failed' || it.state === 'differs');
  const left = items.filter((it) => it.state === 'waiting');
  if (paused) {
    say('good', 'Paused. What has been sent is kept. Press Start the upload to carry on.');
  } else if (failed.length) {
    say('problem', `${failed.length} file${failed.length === 1 ? ' was' : 's were'} not uploaded. See the list above, fix them, and press Start the upload again.`);
  } else if (!left.length) {
    if ($('thenBuild').checked) {
      const built = await api(`${base}/finish`, { method: 'POST' });
      if (built.ok) {
        allDone = true;
        say('good', 'Everything is at the office and the tour is being built. You can close this page.');
      } else {
        say('problem', `Everything is uploaded, but the build did not start. ${built.data.detail}`);
      }
    } else {
      allDone = true;
      say('good', 'Everything is at the office. Build the tour from the Jobs page when you are ready.');
    }
  }
  draw();
}

// ------------------------------------------------------------------- wiring

async function suggest() {
  const { ok, data } = await api('/api/jobs');
  if (!ok) return;
  known = data;
  $('clients').replaceChildren(...[...new Set(known.map((j) => j.client))].sort().map((c) => el('option', { value: c })));
  suggestApartments();
}

function suggestApartments() {
  const client = $('client').value.trim().toLowerCase();
  $('apartments').replaceChildren(...known.filter((j) => j.client.toLowerCase() === client)
    .map((j) => el('option', { value: j.apartment })));
}

async function lookUpJob() {
  const client = $('client').value.trim();
  const apartment = $('apartment').value.trim();
  onServer = [];
  const match = known.find((j) => j.client.toLowerCase() === client.toLowerCase() && j.apartment.toLowerCase() === apartment.toLowerCase());
  if (match) {
    const { ok, data } = await api(jobUrl(match.client, match.apartment));
    if (ok) {
      onServer = data.file_list.filter((f) => f.complete).map((f) => f.path);
      if (!$('title').value && data.title !== data.apartment) $('title').value = data.title;
    }
  }
  draw();
}

if (await shell()) {
  const asked = new URLSearchParams(location.search);
  $('client').value = asked.get('client') || '';
  $('apartment').value = asked.get('apartment') || '';
  await suggest();
  await lookUpJob();

  $('client').addEventListener('input', () => { suggestApartments(); draw(); });
  $('apartment').addEventListener('input', draw);
  $('client').addEventListener('change', lookUpJob);
  $('apartment').addEventListener('change', lookUpJob);
  $('thenBuild').addEventListener('change', draw);
  $('pickFolder').addEventListener('click', () => $('folderInput').click());
  $('pickFiles').addEventListener('click', () => $('filesInput').click());
  for (const id of ['folderInput', 'filesInput']) {
    $(id).addEventListener('change', () => { addPicked($(id).files); $(id).value = ''; });
  }
  // phones cannot pick a whole folder
  if (!('webkitdirectory' in HTMLInputElement.prototype) || matchMedia('(pointer: coarse)').matches) {
    $('pickFolder').hidden = true;
    $('pickFiles').className = 'btn';
    $('dropHint').textContent = 'Pick the scan path file, the photos and the point cloud. You can add more in a second go.';
  } else {
    $('dropHint').textContent += ' You can also drop them here.';
  }
  const drop = $('drop');
  for (const name of ['dragenter', 'dragover']) drop.addEventListener(name, (e) => { e.preventDefault(); if (!running) drop.classList.add('over'); });
  for (const name of ['dragleave', 'drop']) drop.addEventListener(name, (e) => { e.preventDefault(); drop.classList.remove('over'); });
  drop.addEventListener('drop', (e) => { if (!running) addDropped(e); });

  $('start').addEventListener('click', start);
  $('pause').addEventListener('click', () => { paused = true; currentRequest?.abort(); $('pause').hidden = true; });
  addEventListener('beforeunload', (e) => { if (running) { e.preventDefault(); e.returnValue = ''; } });
  draw();
}
