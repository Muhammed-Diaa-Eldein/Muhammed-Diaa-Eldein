// Owner accounts: make one for a tour, hand over the links and the password, and look after the list.

import { $, api, confirmButton, copy, el, enc, shell, toast } from './common.js';

let tours = [];
let message = '';

function problem(text) {
  $('problem').textContent = text || '';
  $('problem').hidden = !text;
}

function handout({ title, note, rows }) {
  $('handoutTitle').textContent = title;
  $('handoutNote').textContent = note;
  $('handoutRows').replaceChildren(...rows.map(([key, value, secret]) => el('div', {},
    el('span', { class: 'k', text: key }),
    el('span', { class: `v${secret ? ' secret' : ''}`, text: value }),
    el('button', { type: 'button', class: 'btn-quiet', text: 'Copy', 'aria-label': `Copy the ${key.toLowerCase()}`, onclick: () => copy(value) }))));
  message = rows.map(([key, value]) => `${key}: ${value}`).join('\n');
  $('handout').hidden = false;
  $('handout').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

async function loadTours() {
  const [jobs, built] = await Promise.all([api('/api/jobs'), api('/api/tours')]);
  if (!jobs.ok || !built.ok) return;
  const seen = new Map();
  for (const t of built.data) seen.set(`${t.client}/${t.apartment}`, { client: t.client, apartment: t.apartment, title: t.title, ready: true });
  for (const j of jobs.data) {
    const key = `${j.client}/${j.apartment}`;
    if (!seen.has(key)) seen.set(key, { client: j.client, apartment: j.apartment, title: j.title, ready: false });
  }
  tours = [...seen.values()].sort((a, b) => `${a.client} ${a.title}`.localeCompare(`${b.client} ${b.title}`));
  const asked = new URLSearchParams(location.search);
  const want = `${asked.get('client')}/${asked.get('apartment')}`;
  $('tour').replaceChildren(
    el('option', { value: '', text: tours.length ? 'Choose a tour' : 'There are no tours yet' }),
    ...tours.map((t, i) => el('option', {
      value: String(i), selected: `${t.client}/${t.apartment}` === want,
      text: `${t.client} · ${t.title}${t.ready ? '' : ' (not built yet)'}`,
    })));
}

async function loadOwners() {
  const { ok, data } = await api('/api/owners');
  if (!ok) return;
  $('nobody').hidden = data.length > 0;
  $('people').replaceChildren(...data.map((owner) => {
    const tags = el('div', { class: 'tags' });
    for (const t of owner.tours) {
      tags.append(el('span', { class: 'tag' }, `${t.client} · ${t.title}`,
        el('button', {
          type: 'button', text: '×', title: 'Take this tour away from the owner',
          'aria-label': `Take ${t.title} away from ${owner.email}`,
          onclick: async () => {
            const res = await api(`/api/owners/${owner.id}/tours/${enc(t.client)}/${enc(t.apartment)}`, { method: 'DELETE' });
            if (res.ok) toast('Access removed.'); else problem(res.data.detail);
            loadOwners();
          },
        })));
    }
    if (!owner.tours.length) tags.append(el('span', { class: 'meta', text: 'No tours. This sign-in cannot change anything.' }));
    return el('li', { class: 'card' },
      el('h3', { text: owner.name || owner.email }),
      owner.name ? el('p', { class: 'meta', text: owner.email }) : null,
      tags,
      el('div', { class: 'actions' },
        confirmButton('New password', 'Replace the old password', async () => {
          const res = await api(`/api/owners/${owner.id}/password`, { method: 'POST' });
          if (!res.ok) { problem(res.data.detail); return; }
          handout({
            title: 'New password',
            note: 'The old password no longer works. This one is shown only now, so copy it before leaving the page.',
            rows: [['Email', res.data.email], ['Password', res.data.password, true]],
          });
        }, 'btn-quiet'),
        confirmButton('Remove the sign-in', 'Remove it for good', async () => {
          const res = await api(`/api/owners/${owner.id}`, { method: 'DELETE' });
          if (res.ok) toast('Sign-in removed.'); else problem(res.data.detail);
          loadOwners();
        })));
  }));
}

if (await shell()) {
  await Promise.all([loadTours(), loadOwners()]);

  $('form').addEventListener('submit', async (event) => {
    event.preventDefault();
    problem('');
    const tour = tours[Number($('tour').value)];
    const email = $('email').value.trim();
    if (!$('tour').value || !tour) { problem('Choose the tour this owner belongs to.'); return; }
    if (!email) { problem("Type the owner's email."); return; }
    $('give').disabled = true;
    const { ok, data } = await api('/api/owners', {
      method: 'POST',
      body: { email, name: $('name').value.trim(), client: tour.client, apartment: tour.apartment },
    });
    $('give').disabled = false;
    if (!ok) { problem(data.detail); return; }
    const rows = [
      ['Tour for visitors', location.origin + data.visitor_url],
      ['Tour with owner tools', location.origin + data.owner_url],
      ['Email', data.owner.email],
    ];
    if (data.password) rows.push(['Password', data.password, true]);
    handout({
      title: 'Send this to the owner',
      note: data.created
        ? 'The password is shown only now, so copy it before leaving the page. If it gets lost, make a new one from the list below.'
        : 'This owner already had a sign-in, and the tour has been added to it. Their password has not changed.',
      rows,
    });
    $('email').value = ''; $('name').value = '';
    loadOwners();
  });
  $('copyAll').addEventListener('click', () => copy(message, 'Message copied.'));
}
