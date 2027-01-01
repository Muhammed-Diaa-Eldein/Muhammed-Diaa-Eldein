// Owner tools: the panel beside the tour where the apartment's owner pins notes to surfaces,
// names and hides places, keeps measurements, and fills in the tour's details.

const TABS = [['notes', 'Notes'], ['places', 'Places'], ['measures', 'Measurements'], ['details', 'Details']];

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? '' : value);
  }
  for (const child of children) if (child != null && child !== false) node.append(child);
  return node;
}

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', `#i-${name}`);
  svg.append(use);
  svg.setAttribute('aria-hidden', 'true');
  return svg;
}

export class Editor {
  constructor(root, host) {
    this.root = root;
    this.host = host;
    this.tab = 'notes';
    this.selected = null;        // the note whose form is open
    this.moving = null;          // the note being placed again
    this.typing = false;         // true while a field is writing, so the list is not rebuilt under the cursor
    this.confirming = null;

    this.tabs = el('div', { class: 'ed-tabs', role: 'tablist' });
    for (const [id, name] of TABS) {
      this.tabs.append(el('button', {
        type: 'button', role: 'tab', 'data-tab': id, text: name,
        onclick: () => { this.tab = id; this.host.setTool(null); this.render(); },
      }));
    }
    this.body = el('div', { class: 'ed-body' });
    this.foot = el('footer', { class: 'ed-foot' });
    root.replaceChildren(
      el('header', { class: 'ed-head' },
        el('h2', { text: 'Owner tools' }),
        el('p', { text: 'What you set here is what visitors see.' })),
      this.tabs, this.body, this.foot);
    host.notes.onStatus(() => this.renderFoot());     // only a tour on the Mantis server reports saving
  }

  open() { this.render(); }

  /**
   * Whether the owner tools may open. A tour opened as plain files lets anyone try them in their
   * own browser. A tour on the Mantis server asks for the owner's sign-in first.
   */
  async allow() {
    const { remote } = this.host.notes;
    if (!remote || remote.canEdit) return true;
    return signIn(this.host.notes);
  }

  changed() {
    if (!this.typing) this.render(); else this.renderFoot();
  }

  placeChanged() {
    if (this.tab === 'places' && !this.typing && !this.root.hidden) this.render();
  }

  toolChanged(tool) {
    if (tool !== 'note') this.moving = null;
    if (!this.typing && !this.root.hidden) this.render();
  }

  selectNote(id) {
    this.tab = 'notes';
    this.selected = id;
    this.render();
    this.body.querySelector('.ed-form input')?.focus({ preventScroll: false });
  }

  /** The owner clicked a surface while placing a note. */
  notePlaced(position, panoId, normal) {
    const { notes } = this.host;
    if (this.moving) {
      notes.updateNote(this.moving, { position, normal, pano: panoId });
      this.selected = this.moving;
    } else {
      this.selected = notes.addNote({ position, normal, pano: panoId }).id;
    }
    this.moving = null;
    this.host.setTool(null);
    this.selectNote(this.selected);
  }

  write(fn) {
    this.typing = true;
    try { fn(); } finally { this.typing = false; }
  }

  field(label, value, onInput, { multiline = false, placeholder = '', type = 'text' } = {}) {
    const input = multiline
      ? el('textarea', { rows: 3, placeholder })
      : el('input', { type, placeholder, autocomplete: 'off' });
    input.value = value || '';
    input.addEventListener('input', () => this.write(() => onInput(input.value)));
    return el('label', { class: 'ed-field' }, el('span', { text: label }), input);
  }

  render() {
    for (const b of this.tabs.children) b.setAttribute('aria-selected', String(b.dataset.tab === this.tab));
    this.body.replaceChildren();
    this[`render_${this.tab}`]();
    this.renderFoot();
  }

  // ------------------------------------------------------------------ notes

  render_notes() {
    const { host } = this;
    const { notes } = host;
    const placing = host.tool() === 'note';
    this.body.append(el('button', {
      type: 'button', class: 'ed-add', 'aria-pressed': String(placing && !this.moving),
      onclick: () => { this.moving = null; host.setTool(placing ? null : 'note'); },
    }, icon('plus'), placing && !this.moving ? 'Click a surface in the tour' : 'Add a note'));

    if (!notes.data.notes.length) {
      this.body.append(el('p', { class: 'ed-empty', text:
        'No notes yet. Pin one to an appliance, a finish or a view you want visitors to notice.' }));
      return;
    }
    const list = el('ul', { class: 'ed-list' });
    for (const note of notes.data.notes) {
      const open = note.id === this.selected;
      const place = host.byId.get(note.pano);
      const row = el('li', { class: open ? 'open' : '' },
        el('button', {
          type: 'button', class: 'ed-row', 'aria-expanded': String(open),
          onclick: () => {
            this.selected = open ? null : note.id;
            this.render();
            if (!open) host.lookAt(note.position, note.pano);
          },
        },
        el('span', { class: 'ed-dot' }),
        el('span', { class: 'ed-row-title', text: note.title || 'Untitled note' }),
        el('span', { class: 'ed-row-sub', text: place ? notes.label(place) : '' })));
      if (open) {
        const titleEl = row.querySelector('.ed-row-title');
        row.append(el('div', { class: 'ed-form' },
          this.field('Title', note.title, (v) => {
            notes.updateNote(note.id, { title: v });
            titleEl.textContent = v || 'Untitled note';
          }, { placeholder: 'Oak flooring' }),
          this.field('Text', note.text, (v) => notes.updateNote(note.id, { text: v }),
            { multiline: true, placeholder: 'A sentence or two about it' }),
          this.field('Link', note.link, (v) => notes.updateNote(note.id, { link: v.trim() }),
            { type: 'url', placeholder: 'https://' }),
          this.field('Link text', note.linkLabel, (v) => notes.updateNote(note.id, { linkLabel: v }),
            { placeholder: 'Open the link' }),
          el('div', { class: 'ed-actions' },
            el('button', {
              type: 'button', class: 'ed-quiet', 'aria-pressed': String(this.moving === note.id),
              text: this.moving === note.id ? 'Click its new surface' : 'Move',
              onclick: () => {
                if (this.moving === note.id) { host.setTool(null); return; }
                this.moving = note.id;
                host.setTool('note');
                this.moving = note.id;
                this.render();
              },
            }),
            this.confirmButton(`note:${note.id}`, 'Delete', 'Delete this note', () => {
              this.selected = null;
              notes.removeNote(note.id);
            }))));
      }
      list.append(row);
    }
    this.body.append(list);
  }

  confirmButton(key, label, confirmLabel, action) {
    const sure = this.confirming === key;
    return el('button', {
      type: 'button', class: `ed-quiet danger${sure ? ' sure' : ''}`, text: sure ? confirmLabel : label,
      onclick: () => {
        if (sure) { this.confirming = null; action(); return; }
        this.confirming = key;
        this.render();
        setTimeout(() => { if (this.confirming === key) { this.confirming = null; this.render(); } }, 3500);
      },
    });
  }

  // ----------------------------------------------------------------- places

  render_places() {
    const { host } = this;
    const { notes } = host;
    const here = host.current();
    const start = notes.data.start?.pano || host.tour.start || host.tour.panos[0].id;
    const startPano = host.byId.get(start);
    this.body.append(el('div', { class: 'ed-card' },
      el('p', {}, 'Visitors start in ', el('strong', { text: startPano ? notes.label(startPano) : 'the first place' }), '.'),
      el('button', {
        type: 'button', class: 'ed-quiet',
        text: 'Start here, looking this way',
        onclick: () => {
          const v = host.view();
          notes.setStart({ pano: host.current().id, yaw: Math.round(v.yaw * 10) / 10, pitch: Math.round(v.pitch * 10) / 10 });
          host.toast('Opening view set.');
        },
      })));

    const visible = host.tour.panos.filter((p) => !notes.hidden(p)).length;
    const list = el('ul', { class: 'ed-list places' });
    for (const pano of host.tour.panos) {
      const hidden = notes.hidden(pano);
      const name = el('input', { type: 'text', 'aria-label': 'Name of this place', autocomplete: 'off' });
      name.value = notes.label(pano);
      name.addEventListener('input', () => this.write(() => {
        notes.setPlace(pano.id, { label: name.value.trim() === pano.label ? '' : name.value });
      }));
      const thumb = el('button', {
        type: 'button', class: 'ed-thumb', 'aria-label': `Go to ${notes.label(pano)}`,
        onclick: () => host.goTo(pano),
      });
      if (pano.thumb) thumb.append(el('img', { src: `${host.tourUrl}panos/${pano.id}/${pano.thumb}`, alt: '', loading: 'lazy' }));
      list.append(el('li', { class: `${pano === here ? 'here' : ''}${hidden ? ' off' : ''}` },
        thumb,
        el('div', { class: 'ed-place' }, name,
          pano.id === start ? el('span', { class: 'ed-badge', text: 'Start' }) : null),
        el('button', {
          type: 'button', class: 'ed-icon', 'aria-pressed': String(hidden),
          'aria-label': hidden ? 'Show to visitors' : 'Hide from visitors',
          title: hidden ? 'Hidden from visitors' : 'Visitors can stand here',
          disabled: !hidden && visible <= 1,
          onclick: () => notes.setPlace(pano.id, { hidden: !hidden }),
        }, icon(hidden ? 'eye-off' : 'eye'))));
    }
    this.body.append(list);
  }

  // ----------------------------------------------------------- measurements

  render_measures() {
    const { host } = this;
    const { notes } = host;
    const on = host.tool() === 'measure';
    this.body.append(el('button', {
      type: 'button', class: 'ed-add', 'aria-pressed': String(on),
      onclick: () => host.setTool(on ? null : 'measure'),
    }, icon('measure'), on ? 'Click two points in the tour' : 'Measure and keep'));

    if (!notes.data.measures.length) {
      this.body.append(el('p', { class: 'ed-empty', text:
        'Nothing kept yet. Measure a wall, a doorway or a window, and visitors will see the length in the tour.' }));
      return;
    }
    const list = el('ul', { class: 'ed-list' });
    for (const m of notes.data.measures) {
      const length = Math.hypot(m.a[0] - m.b[0], m.a[1] - m.b[1], m.a[2] - m.b[2]);
      const place = host.byId.get(m.pano);
      const mid = m.a.map((v, i) => (v + m.b[i]) / 2);
      list.append(el('li', {},
        el('div', { class: 'ed-measure' },
          el('button', { type: 'button', class: 'ed-row', onclick: () => host.lookAt(mid, m.pano) },
            el('span', { class: 'ed-dot amber' }),
            el('span', { class: 'ed-row-title', text: `${length.toFixed(2)} m` }),
            el('span', { class: 'ed-row-sub', text: place ? notes.label(place) : '' })),
          el('button', {
            type: 'button', class: 'ed-icon', 'aria-label': `Remove the ${length.toFixed(2)} metre measurement`,
            onclick: () => notes.removeMeasure(m.id),
          }, icon('trash')))));
    }
    this.body.append(list);
  }

  // ---------------------------------------------------------------- details

  render_details() {
    const { host } = this;
    const { notes } = host;
    const d = notes.data.details;
    this.body.append(
      this.field('Tour name', d.title ?? host.tour.title, (v) => notes.setDetails({ title: v })),
      this.field('Opening line', d.subtitle, (v) => notes.setDetails({ subtitle: v }),
        { placeholder: 'Three bedrooms, 180 m², fourth floor' }),
      el('p', { class: 'ed-help', text: 'Shown under the name before the tour starts.' }),
      this.field('Button text', d.contactLabel, (v) => notes.setDetails({ contactLabel: v }),
        { placeholder: 'Book a viewing' }),
      this.field('Button link', d.contactUrl, (v) => notes.setDetails({ contactUrl: v.trim() }),
        { type: 'url', placeholder: 'https://' }),
      el('p', { class: 'ed-help', text: 'With both filled in, the button appears next to “Start the tour”.' }));
  }

  // ------------------------------------------------------------------ footer

  renderFoot() {
    const { host } = this;
    const { notes } = host;
    if (notes.remote) { this.renderServerFoot(); return; }
    const file = el('input', { type: 'file', accept: 'application/json,.json', hidden: true });
    file.addEventListener('change', async () => {
      const picked = file.files[0];
      if (!picked) return;
      try {
        const raw = JSON.parse(await picked.text());
        if (raw.format !== 'mantis-notes') throw new Error('not a notes file');
        this.selected = null;
        notes.replace(raw);
        host.toast('File loaded.');
      } catch {
        host.toast('That file is not a Mantis notes file.');
      }
    });
    // a page shown inside another site's frame is often not allowed to start a download
    const take = host.embedded ? 'Copy the file' : 'Download the file';
    const status = !notes.draft ? 'Nothing changed yet.'
      : notes.kept === false ? `This browser blocks saving, so changes last until the page closes. ${take} to keep them.`
        : `Changes are saved in this browser only. ${take} to publish them.`;
    const copy = async () => {
      try {
        await navigator.clipboard.writeText(notes.text());
        host.toast('Copied. Save it as annotations.json in the tour folder.');
      } catch {
        host.toast('Copying is blocked here.');
      }
    };
    this.foot.replaceChildren(
      el('p', { class: 'ed-status', text: status }),
      el('div', { class: 'ed-actions' },
        host.embedded
          ? el('button', { type: 'button', class: 'ed-primary', text: 'Copy the file', onclick: copy })
          : el('button', { type: 'button', class: 'ed-primary', text: 'Download the file', onclick: () => notes.download() }),
        el('button', { type: 'button', class: 'ed-quiet', text: 'Load a file', onclick: () => file.click() }),
        notes.draft ? this.confirmFoot() : null),
      file);
  }

  confirmFoot() {
    const sure = this.confirming === 'discard';
    return el('button', {
      type: 'button', class: `ed-quiet danger${sure ? ' sure' : ''}`, text: sure ? 'Discard all changes' : 'Discard',
      onclick: () => {
        if (sure) { this.confirming = null; this.selected = null; this.host.notes.discardDraft(); this.host.toast('Changes discarded.'); return; }
        this.confirming = 'discard';
        this.renderFoot();
        setTimeout(() => { if (this.confirming === 'discard') { this.confirming = null; this.renderFoot(); } }, 3500);
      },
    });
  }
}

// ---------------------------------------------------------------------------
// On the Mantis server. Nothing below runs when the tour is opened as plain files.

Editor.prototype.renderServerFoot = function renderServerFoot() {
  const { host } = this;
  const { notes } = host;
  const r = notes.remote;
  const text = {
    saved: notes.draft ? 'Saved. Visitors see it now.' : 'Changes are saved as you make them.',
    saving: 'Saving…',
    offline: 'Not saved yet. The server cannot be reached, trying again…',
    conflict: 'This tour was changed in another tab or by someone else, so your last changes are not saved.',
    signedout: 'You have been signed out, so your last changes are not saved yet.',
    refused: `Not saved. ${r.message}`,
  }[r.state];
  const actions = el('div', { class: 'ed-actions' });
  if (r.state === 'conflict') {
    actions.append(
      el('button', {
        type: 'button', class: 'ed-primary', text: 'Show the newest version',
        onclick: () => { this.selected = null; notes.takeTheirs(); host.toast('This is the newest version.'); },
      }),
      el('button', { type: 'button', class: 'ed-quiet danger', text: 'Save mine over it', onclick: () => notes.keepMine() }));
  } else if (r.state === 'signedout') {
    actions.append(el('button', { type: 'button', class: 'ed-primary', text: 'Sign in', onclick: () => signIn(notes) }));
  } else {
    if (!host.embedded) {
      actions.append(el('button', { type: 'button', class: 'ed-quiet', text: 'Download a copy', onclick: () => notes.download() }));
    }
    actions.append(el('button', {
      type: 'button', class: 'ed-quiet', text: 'Sign out', title: r.user ? `Signed in as ${r.user}` : null,
      onclick: async () => { await notes.signOut(); location.reload(); },
    }));
  }
  this.foot.replaceChildren(el('p', { class: `ed-status live ${r.state}`, role: 'status', text }), actions);
};

const SERVER_STYLE = `
.ed-signin { width: min(92vw, 23.500rem); padding: 24px 24px 22px; border: 1px solid var(--line); border-radius: 16px;
  background: #0d1a16; color: var(--leaf); box-shadow: 0 24px 70px rgba(4, 10, 8, 0.6); }
.ed-signin::backdrop { background: rgba(6, 14, 12, 0.62); backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px); }
.ed-signin h2 { margin: 0 0 6px; font-size: 1.4rem; font-weight: 300; letter-spacing: -0.012em; line-height: 1.15; }
.ed-signin > form > p { margin: 0 0 18px; color: var(--leaf-dim); font-size: 0.93rem; }
.ed-signin .ed-field input { min-height: 42px; }
.ed-signin p.ed-problem { margin: 2px 0 14px; color: #f0a08c; }
.ed-signin .ed-actions { margin-top: 6px; }
.ed-signin .ed-primary, .ed-signin .ed-quiet { height: 40px; padding: 0 18px; }
.ed-status.live { display: block; }
.ed-status.conflict, .ed-status.signedout, .ed-status.refused, .ed-status.offline { color: var(--amber); }
`;

let signInOpen = null;

/** Ask for the owner's email and password. Answers true once they may change this tour. */
function signIn(notes) {
  if (signInOpen) return signInOpen;
  if (!document.getElementById('ed-server-style')) {
    document.head.append(el('style', { id: 'ed-server-style', text: SERVER_STYLE }));
  }
  const { remote } = notes;
  const email = el('input', { type: 'email', name: 'email', autocomplete: 'username', autocapitalize: 'none', spellcheck: 'false', required: true });
  const password = el('input', { type: 'password', name: 'password', autocomplete: 'current-password', required: true });
  const problem = el('p', { class: 'ed-problem', role: 'alert', hidden: true });
  const go = el('button', { type: 'submit', class: 'ed-primary', text: 'Sign in' });
  const dialog = el('dialog', { class: 'ed-signin', 'aria-labelledby': 'ed-signin-title' });
  const form = el('form', { method: 'dialog', novalidate: true },
    el('h2', { id: 'ed-signin-title', text: 'Sign in to change this tour' }),
    el('p', { text: remote.user
      ? `You are signed in as ${remote.user}, and that account cannot change this tour. Sign in as its owner.`
      : 'The owner tools are for the owner of this apartment. Visitors do not need to sign in.' }),
    el('label', { class: 'ed-field' }, el('span', { text: 'Email' }), email),
    el('label', { class: 'ed-field' }, el('span', { text: 'Password' }), password),
    problem,
    el('div', { class: 'ed-actions' }, go,
      el('button', { type: 'button', class: 'ed-quiet', text: 'Not now', onclick: () => dialog.close() })));
  dialog.append(form);

  signInOpen = new Promise((resolve) => {
    let allowed = false;
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (!email.value.trim() || !password.value) {
        problem.textContent = 'Type your email and your password.';
        problem.hidden = false;
        return;
      }
      go.disabled = true;
      go.textContent = 'Signing in…';
      const wrong = await notes.signIn(email.value.trim(), password.value);
      go.disabled = false;
      go.textContent = 'Sign in';
      if (wrong) {
        problem.textContent = wrong;
        problem.hidden = false;
        password.select();
        return;
      }
      allowed = true;
      dialog.close();
    });
    dialog.addEventListener('close', () => { dialog.remove(); signInOpen = null; resolve(allowed); });
  });
  document.body.append(dialog);
  dialog.showModal();
  email.focus();
  return signInOpen;
}

