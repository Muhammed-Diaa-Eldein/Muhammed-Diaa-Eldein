// The list of jobs: what has been uploaded, what is building, and the finished tours.

import { $, ago, api, bytes, confirmButton, copy, el, enc, jobUrl, shell, toast } from './common.js';

const WORDS = {
  uploading: 'Not built yet',
  queued: 'Waiting to build',
  building: 'Building',
  built: 'Ready',
  failed: 'Build failed',
};
// files added after a build: the tour that is live is older than what is in the job
const label = (job) => (job.status === 'uploading' && job.tour_url ? 'Changed since it was built' : WORDS[job.status] || job.status);
const ordinal = (n) => `${n}${['th', 'st', 'nd', 'rd'][n % 100 > 10 && n % 100 < 14 ? 0 : Math.min(n % 10, 4) % 4]}`;

let jobs = [];
let extraTours = [];
let lastDrawn = '';
const openLogs = new Set();      // logs the person has opened stay open when the list is redrawn
let timer;

async function act(job, what, okText) {
  const { ok, data } = await api(`${jobUrl(job.client, job.apartment)}/${what}`, { method: 'POST' });
  showProblem(ok ? '' : data.detail);
  if (ok) toast(okText);
  await refresh();
}

function showProblem(text) {
  $('problem').textContent = text;
  $('problem').hidden = !text;
  if (text) $('problem').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

function statusLine(job) {
  const parts = [];
  if (job.files) parts.push(`${job.files} file${job.files === 1 ? '' : 's'}, ${bytes(job.bytes)}`);
  else parts.push('No files yet');
  if (job.status === 'queued' && job.queue_position) parts.push(`${ordinal(job.queue_position)} in line`);
  else if (job.status === 'building') parts.push(`started ${ago(job.started_at)}`);
  else if (job.status === 'built') parts.push(`built ${ago(job.finished_at || job.updated)}`);
  else parts.push(`changed ${ago(job.updated)}`);
  return parts.join(' · ');
}

function card(job) {
  const key = `${job.client}/${job.apartment}`;
  const uploadHref = `/staff/upload?client=${enc(job.client)}&apartment=${enc(job.apartment)}`;
  const actions = el('div', { class: 'actions job-actions' });
  const link = job.tour_url ? location.origin + job.tour_url : null;

  if (job.status === 'uploading' || job.status === 'failed') {
    actions.append(el('button', {
      type: 'button', class: 'btn', text: job.status === 'failed' || job.tour_url ? 'Build again' : 'Build the tour',
      onclick: () => act(job, 'finish', 'Added to the queue.'),
    }));
  }
  if (job.status === 'queued') {
    actions.append(el('button', { type: 'button', class: 'btn-quiet', text: 'Take out of the queue',
      onclick: () => act(job, 'cancel', 'Taken out of the queue.') }));
  }
  if (job.status === 'building') {
    actions.append(confirmButton('Stop the build', 'Stop it now', () => act(job, 'cancel', 'Stopping the build.')));
  }
  if (link) {
    actions.append(
      el('a', { class: job.status === 'built' ? 'btn' : 'btn-quiet', href: job.tour_url, target: '_blank', rel: 'noopener', text: 'Open the tour' }),
      el('button', { type: 'button', class: 'btn-quiet', text: 'Copy the visitor link', onclick: () => copy(link, 'Link copied.') }),
      el('a', { class: 'btn-quiet', href: `/staff/owners?client=${enc(job.client)}&apartment=${enc(job.apartment)}`, text: 'Owner access' }));
  }
  if (job.status !== 'queued' && job.status !== 'building') {
    actions.append(el('a', { class: 'btn-quiet', href: uploadHref, text: 'Add files' }));
  }
  if (job.status === 'built') {
    actions.append(confirmButton('Build again', 'Yes, build again', () => act(job, 'build', 'Added to the queue.'), 'btn-quiet'));
  }

  const node = el('article', { class: 'card job' },
    el('div', { class: 'job-top' },
      el('div', {}, el('h3', { text: job.title }),
        job.title !== job.apartment ? el('p', { class: 'meta', text: job.apartment }) : null),
      el('span', { class: `chip ${job.status}`, text: label(job) })),
    el('p', { class: 'meta', text: statusLine(job) }),
    job.status === 'failed' && job.error ? el('p', { class: 'problem', text: job.error }) : null,
    job.status === 'building'
      ? el('p', { class: 'meta', text: 'A full build with the 3D model takes ten minutes or more. This page keeps itself up to date.' }) : null,
    actions);

  if (job.log.length) {
    const details = el('details', { class: 'log', open: openLogs.has(key) },
      el('summary', { text: 'What the build said' }),
      el('pre', { text: job.log.join('\n') }),
      el('a', { class: 'link', href: `${jobUrl(job.client, job.apartment)}/log`, target: '_blank', rel: 'noopener', text: 'Open the whole log' }));
    details.addEventListener('toggle', () => { if (details.open) openLogs.add(key); else openLogs.delete(key); });
    node.append(details);
  }
  return node;
}

function draw() {
  const drawn = JSON.stringify([jobs, extraTours]);
  if (drawn === lastDrawn) return;
  lastDrawn = drawn;
  const list = $('list');
  list.replaceChildren();
  if (!jobs.length && !extraTours.length) {
    list.append(el('div', { class: 'empty' },
      el('p', { text: 'Nothing has been uploaded yet.' }),
      el('p', {}, el('a', { class: 'btn', href: '/staff/upload', text: 'Upload the first scan' }))));
    return;
  }
  const byClient = new Map();
  for (const job of jobs) byClient.set(job.client, [...(byClient.get(job.client) || []), job]);
  for (const [client, items] of [...byClient].sort((a, b) => a[0].localeCompare(b[0]))) {
    list.append(el('h2', { text: client }), ...items.map(card));
  }
  if (extraTours.length) {
    list.append(el('h2', { text: 'Tours placed on this computer by hand' }));
    for (const tour of extraTours) {
      const link = location.origin + tour.url;
      list.append(el('article', { class: 'card job' },
        el('div', { class: 'job-top' },
          el('div', {}, el('h3', { text: tour.title }), el('p', { class: 'meta', text: `${tour.client} · ${tour.apartment}` })),
          el('span', { class: 'chip built', text: 'Ready' })),
        el('div', { class: 'actions job-actions' },
          el('a', { class: 'btn', href: tour.url, target: '_blank', rel: 'noopener', text: 'Open the tour' }),
          el('button', { type: 'button', class: 'btn-quiet', text: 'Copy the visitor link', onclick: () => copy(link, 'Link copied.') }),
          el('a', { class: 'btn-quiet', href: `/staff/owners?client=${enc(tour.client)}&apartment=${enc(tour.apartment)}`, text: 'Owner access' }))));
    }
  }
}

async function refresh() {
  clearTimeout(timer);
  const [j, t, s] = await Promise.all([api('/api/jobs'), api('/api/tours'), api('/api/status')]);
  if (j.ok && t.ok) {
    jobs = j.data;
    const withJob = new Set(jobs.map((job) => `${job.client}/${job.apartment}`));
    extraTours = t.data.filter((tour) => !withJob.has(`${tour.client}/${tour.apartment}`));
    if ($('problem').dataset.kind === 'reach') showProblem('');
    draw();
  } else if (j.status === 0) {
    $('problem').dataset.kind = 'reach';
    showProblem(j.data.detail);
  }
  if (s.ok) $('space').textContent = `Free space on the office computer: ${bytes(s.data.free_bytes)} of ${bytes(s.data.total_bytes)}.`;
  const busy = jobs.some((job) => job.status === 'queued' || job.status === 'building');
  if (!document.hidden) timer = setTimeout(refresh, busy ? 3000 : 15000);
}

if (await shell()) {
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  refresh();
}

// The button for the phone app shows only when the office has the app's file.
api('/api/phone-app').then(({ ok, data }) => {
  if (ok && data.available) {
    $('phoneApp').hidden = false;
    $('phoneApp').title = `${data.name}, ${bytes(data.bytes)}. Open this page on the phone to install it.`;
  }
});
