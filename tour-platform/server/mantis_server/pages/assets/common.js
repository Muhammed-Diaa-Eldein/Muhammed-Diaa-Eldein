// Shared by the staff and owner pages: talking to the server, the bar at the top, small helpers.

export const $ = (id) => document.getElementById(id);

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? '' : value);
  }
  for (const child of children.flat()) if (child != null && child !== false) node.append(child);
  return node;
}

export const enc = encodeURIComponent;
export const jobUrl = (client, apartment) => `/api/jobs/${enc(client)}/${enc(apartment)}`;

export function signInAgain() {
  location.href = `/signin?next=${enc(location.pathname + location.search)}`;
}

/**
 * Ask the server. Answers { ok, status, data } and never throws: when the server cannot be
 * reached, status is 0 and data.detail says so in plain words.
 */
export async function api(path, { method = 'GET', body, stay = false } = {}) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: 'no-store',
    });
  } catch {
    return { ok: false, status: 0, data: { detail: 'The server cannot be reached. Check the connection and try again.' } };
  }
  let data = {};
  try { data = await res.json(); } catch { /* an empty answer */ }
  if (res.status === 401 && !stay) signInAgain();
  if (!res.ok && typeof data.detail !== 'string') data = { ...data, detail: `Something went wrong on the server (${res.status}). Try again.` };
  return { ok: res.ok, status: res.status, data };
}

export function bytes(n) {
  if (!n) return '0 MB';
  if (n < 1e6) return `${Math.max(1, Math.round(n / 1e3))} KB`;
  if (n < 1e9) return `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB`;
  return `${(n / 1e9).toFixed(n < 1e10 ? 2 : 1)} GB`;
}

export function ago(iso) {
  if (!iso) return '';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 50) return 'just now';
  if (s < 3600) { const m = Math.round(s / 60); return `${m} minute${m === 1 ? '' : 's'} ago`; }
  if (s < 86400) { const h = Math.round(s / 3600); return `${h} hour${h === 1 ? '' : 's'} ago`; }
  const d = Math.round(s / 86400);
  if (d < 31) return `${d} day${d === 1 ? '' : 's'} ago`;
  return new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

let toastTimer;
export function toast(text) {
  let node = document.querySelector('.toast');
  if (!node) { node = el('p', { class: 'toast', role: 'status' }); document.body.append(node); }
  node.textContent = text;
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 2600);
}

export async function copy(text, done = 'Copied.') {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // pages opened over plain http on the office network are not allowed to use the clipboard directly
    const box = el('textarea', { readonly: true, 'aria-hidden': 'true' });
    box.value = text;
    box.style.position = 'fixed';
    box.style.opacity = '0';
    document.body.append(box);
    box.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch { /* nothing more to try */ }
    box.remove();
    if (!ok) { toast('Copying is blocked here. Select the text and copy it by hand.'); return false; }
  }
  toast(done);
  return true;
}

/** A button that asks once more before doing something that cannot be undone. */
export function confirmButton(label, sureLabel, action, cls = 'btn-quiet danger') {
  let timer;
  const button = el('button', { type: 'button', class: cls, text: label });
  button.addEventListener('click', () => {
    if (button.classList.contains('sure')) {
      clearTimeout(timer);
      button.classList.remove('sure');
      button.textContent = label;
      action(button);
      return;
    }
    button.classList.add('sure');
    button.textContent = sureLabel;
    timer = setTimeout(() => { button.classList.remove('sure'); button.textContent = label; }, 3500);
  });
  return button;
}

const NAV = {
  staff: [['/staff/', 'Jobs'], ['/staff/upload', 'Upload'], ['/staff/owners', 'Owners']],
  owner: [['/my', 'Your tours']],
};

/** Draw the bar at the top and answer who is signed in. Sends the visitor to sign in when nobody is. */
export async function shell() {
  const { ok, data: user } = await api('/api/me');
  if (!ok) return null;
  const here = location.pathname;
  const nav = el('nav', { 'aria-label': 'Pages' });
  for (const [href, name] of NAV[user.role] || []) {
    nav.append(el('a', { href, text: name, 'aria-current': href === here ? 'page' : null }));
  }
  const out = el('button', {
    type: 'button', class: 'link', text: 'Sign out',
    onclick: async () => { await api('/api/logout', { method: 'POST', stay: true }); location.href = '/signin'; },
  });
  document.body.prepend(el('header', { class: 'top' },
    el('a', { class: 'brand', href: '/' }, el('img', { src: '/app/favicon.svg', alt: '' }), 'Mantis Tours'),
    nav,
    el('div', { class: 'who' }, el('a', { class: 'link', href: '/my', text: user.email, title: 'Your tours and your password' }), out)));
  return user;
}
