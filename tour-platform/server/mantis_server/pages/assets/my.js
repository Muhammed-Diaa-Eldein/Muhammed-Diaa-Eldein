// The owner's own page: their tours, and their password.

import { $, api, el, shell } from './common.js';

if (await shell()) {
  const { ok, data } = await api('/api/tours');
  if (ok) {
    $('none').hidden = data.length > 0;
    $('tours').replaceChildren(...data.map((t) => el('li', {},
      el('a', { class: 'cover', href: t.url, 'aria-hidden': 'true', tabindex: '-1' },
        t.cover_url ? el('img', { src: t.cover_url, alt: '', loading: 'lazy' }) : null),
      el('div', { class: 'text' },
        el('h3', { text: t.title }),
        el('p', { class: 'meta', text: `${t.photos} place${t.photos === 1 ? '' : 's'}` }),
        el('div', { class: 'actions' },
          el('a', { class: 'btn', href: t.edit_url, text: 'Open the owner tools' }),
          el('a', { class: 'btn-quiet', href: t.url, text: 'See it as a visitor' }))))));
  }

  $('form').addEventListener('submit', async (event) => {
    event.preventDefault();
    $('problem').hidden = $('good').hidden = true;
    const body = { current: $('current').value, new: $('new').value };
    if (!body.current || !body.new) {
      $('problem').textContent = 'Type your current password and the new one.';
      $('problem').hidden = false;
      return;
    }
    $('change').disabled = true;
    const res = await api('/api/password', { method: 'POST', body, stay: true });
    $('change').disabled = false;
    if (res.ok) {
      $('current').value = $('new').value = '';
      $('good').textContent = 'Password changed. Other devices have been signed out.';
      $('good').hidden = false;
    } else {
      $('problem').textContent = res.status === 401 ? 'You have been signed out. Sign in again first.' : res.data.detail;
      $('problem').hidden = false;
    }
  });
}
