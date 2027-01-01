// What the owner adds on top of a scanned tour: notes pinned to surfaces, kept measurements,
// place names, which places are shown, the opening view, and the tour's details.
//
// A published tour reads these from `annotations.json` in its folder. While the owner is
// editing, changes are kept in this browser and can be downloaded as that file.
//
// When the page is served by the Mantis server, the server puts the tour's address on the page as
// <html data-server="/api/tours/<client>/<apartment>/">. The owner then signs in, and every change
// is saved on the server instead (the part of this file headed "kept on the server"). Without that
// attribute nothing in that part runs.

const SERVER = document.documentElement.dataset.server || '';

const EMPTY = () => ({
  format: 'mantis-notes', version: 1,
  details: {}, start: null, places: {}, notes: [], measures: [],
});

function tidy(raw) {
  const base = EMPTY();
  if (!raw || typeof raw !== 'object') return base;
  return {
    ...base,
    details: { ...(raw.details || {}) },
    start: raw.start || null,
    places: { ...(raw.places || {}) },
    notes: Array.isArray(raw.notes) ? raw.notes.map((n) => ({ ...n })) : [],
    measures: Array.isArray(raw.measures) ? raw.measures.map((m) => ({ ...m })) : [],
  };
}

export class Notes {
  constructor(tourUrl) {
    this.tourUrl = tourUrl;
    // on the server the tour's address changes with every build; unsent edits must still be found after one
    this.key = `mantis-tour:${SERVER ? location.pathname : new URL(tourUrl).pathname}`;
    this.data = EMPTY();
    this.published = EMPTY();
    this.draft = false;              // true when this browser holds edits newer than the published file
    this.listeners = new Set();
    this.statusListeners = new Set();
    this.remote = SERVER ? {
      url: new URL(`${SERVER}annotations`, location.href).href,
      revision: '0',                 // which saved version this page started from
      canEdit: false,                // signed in as this tour's owner, or as staff
      user: null,
      state: 'saved',                // saved | saving | offline | conflict | signedout | refused
      message: '',
      theirs: null,                  // the newer version, when someone else saved first
      dirty: false,
      busy: false,
      timer: 0,
    } : null;
    if (this.remote) {
      // a change typed just before the page is closed or put in the background is still sent
      const flush = () => this.save({ leaving: true });
      addEventListener('pagehide', flush);
      document.addEventListener('visibilitychange', () => { if (document.hidden) flush(); });
    }
  }

  async load(useDraft) {
    if (this.remote) return this.loadRemote();
    try {
      const res = await fetch(`${this.tourUrl}annotations.json`, { cache: 'no-cache' });
      if (res.ok) this.published = tidy(await res.json());
    } catch { /* a tour without annotations is fine */ }
    this.data = tidy(this.published);
    if (useDraft) {
      try {
        const saved = JSON.parse(localStorage.getItem(this.key) || 'null');
        if (saved) { this.data = tidy(saved); this.draft = true; }
      } catch { /* storage can be switched off; edits then last until the page closes */ }
    }
    return this;
  }

  onChange(fn) { this.listeners.add(fn); }

  changed(what) {
    this.draft = true;
    if (this.remote) {
      this.changedRemote();
    } else {
      let kept = true;
      try { localStorage.setItem(this.key, JSON.stringify(this.data)); } catch { kept = false; }
      this.kept = kept;
    }
    for (const fn of this.listeners) fn(what);
  }

  discardDraft() {
    try { localStorage.removeItem(this.key); } catch { /* nothing to remove */ }
    this.data = tidy(this.published);
    this.draft = false;
    for (const fn of this.listeners) fn('all');
  }

  replace(raw) {
    this.data = tidy(raw);
    this.changed('all');
  }

  // ---- reading

  label(pano) { return this.data.places[pano.id]?.label || pano.label; }
  hidden(pano) { return Boolean(this.data.places[pano.id]?.hidden); }
  title(tour) { return this.data.details.title || tour.title; }

  // ---- editing

  setPlace(id, patch) {
    const next = { ...(this.data.places[id] || {}), ...patch };
    if (!next.label) delete next.label;
    if (!next.hidden) delete next.hidden;
    if (Object.keys(next).length) this.data.places[id] = next; else delete this.data.places[id];
    this.changed('places');
  }

  setStart(start) { this.data.start = start; this.changed('start'); }
  setDetails(patch) { Object.assign(this.data.details, patch); this.changed('details'); }

  addNote(note) {
    const id = `n${Date.now().toString(36)}${Math.floor(Math.random() * 1e3).toString(36)}`;
    const full = { id, title: '', text: '', link: '', ...note };
    this.data.notes.push(full);
    this.changed('notes');
    return full;
  }

  updateNote(id, patch) {
    const note = this.data.notes.find((n) => n.id === id);
    if (!note) return;
    Object.assign(note, patch);
    this.changed('notes');
  }

  removeNote(id) {
    this.data.notes = this.data.notes.filter((n) => n.id !== id);
    this.changed('notes');
  }

  addMeasure(a, b, pano) {
    const m = { id: `m${Date.now().toString(36)}`, a, b, pano };
    this.data.measures.push(m);
    this.changed('measures');
    return m;
  }

  removeMeasure(id) {
    this.data.measures = this.data.measures.filter((m) => m.id !== id);
    this.changed('measures');
  }

  text() { return JSON.stringify(this.data, null, 1); }

  // ------------------------------------------------------ kept on the server
  // Everything from here to download() runs only when the Mantis server serves the page.

  /** Called whenever saving starts, succeeds or fails, so the owner tools can say so. */
  onStatus(fn) { this.statusListeners.add(fn); }
  tell() { for (const fn of this.statusListeners) fn(this.remote); }

  async askServer() {
    const r = this.remote;
    const res = await fetch(r.url, { cache: 'no-store', credentials: 'same-origin' });
    if (!res.ok) throw new Error(String(res.status));
    const body = await res.json();
    r.canEdit = Boolean(body.canEdit);
    r.user = body.user || null;
    return body;
  }

  async loadRemote() {
    const r = this.remote;
    try {
      const body = await this.askServer();
      r.revision = body.revision;
      this.published = tidy(body.annotations);
    } catch { /* the tour opens without notes; nothing can be saved until the server answers */ }
    this.data = tidy(this.published);
    this.resumeUnsent();
    return this;
  }

  /** Changes that never reached the server (a closed tab, a lost connection) are sent now. */
  resumeUnsent() {
    const r = this.remote;
    if (!r.canEdit) return;
    let unsent = null;
    try { unsent = JSON.parse(localStorage.getItem(`${this.key}:unsent`) || 'null'); } catch { /* storage is off */ }
    if (!unsent) return;
    if (unsent.base === r.revision) {
      this.data = tidy(unsent.data);
      this.draft = true;
      r.dirty = true;
      r.state = 'saving';
      this.save();
    } else {
      // the tour has been changed since: the saved version wins over a forgotten draft
      this.forgetUnsent();
    }
  }

  rememberUnsent() {
    try {
      localStorage.setItem(`${this.key}:unsent`, JSON.stringify({ base: this.remote.revision, data: this.data }));
    } catch { /* storage is off: an unsent change is then lost if the page closes */ }
  }

  forgetUnsent() {
    try { localStorage.removeItem(`${this.key}:unsent`); } catch { /* nothing to remove */ }
  }

  changedRemote() {
    const r = this.remote;
    r.dirty = true;
    this.rememberUnsent();
    if (r.state !== 'conflict' && r.state !== 'signedout') {
      r.state = 'saving';
      clearTimeout(r.timer);
      r.timer = setTimeout(() => this.save(), 600);       // wait for a pause in the typing
    }
    this.tell();
  }

  /** Send the current state to the server. `leaving` lets the request outlive a closing page. */
  async save({ leaving = false } = {}) {
    const r = this.remote;
    clearTimeout(r.timer);
    if (!r.dirty || r.busy || r.state === 'conflict' || r.state === 'signedout') return;
    r.busy = true;
    r.dirty = false;
    const sent = JSON.stringify(this.data);
    let res = null;
    try {
      res = await fetch(r.url, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        keepalive: leaving && sent.length < 60000,
        body: `{"revision":${JSON.stringify(r.revision)},"annotations":${sent}}`,
      });
    } catch { /* no connection */ }
    r.busy = false;
    let body = {};
    try { if (res) body = await res.json(); } catch { /* an answer without a body */ }
    if (!res) {
      r.dirty = true;
      r.state = 'offline';
      r.timer = setTimeout(() => this.save(), 5000);
    } else if (res.ok) {
      r.revision = body.revision;
      this.published = tidy(JSON.parse(sent));
      if (r.dirty) {                 // more was typed while this was on its way
        this.rememberUnsent();
        r.state = 'saving';
        r.timer = setTimeout(() => this.save(), 300);
      } else {
        this.forgetUnsent();
        r.state = 'saved';
      }
    } else {
      r.dirty = true;
      if (res.status === 409) { r.state = 'conflict'; r.theirs = body; }
      else if (res.status === 401) { r.state = 'signedout'; r.canEdit = false; }
      else {
        r.state = 'refused';
        r.message = body.detail || `The server answered with an error (${res.status}).`;
      }
    }
    this.tell();
  }

  /** After a conflict: drop what was not saved here and show what the server has. */
  takeTheirs() {
    const r = this.remote;
    if (!r.theirs) return;
    r.revision = r.theirs.revision;
    this.published = tidy(r.theirs.annotations);
    this.data = tidy(this.published);
    r.theirs = null;
    r.dirty = false;
    r.state = 'saved';
    this.forgetUnsent();
    for (const fn of this.listeners) fn('all');
    this.tell();
  }

  /** After a conflict: save this page's version over the newer one. */
  keepMine() {
    const r = this.remote;
    if (!r.theirs) return;
    r.revision = r.theirs.revision;
    r.theirs = null;
    r.state = 'saving';
    r.dirty = true;
    this.rememberUnsent();
    this.tell();
    return this.save();
  }

  /** Sign in on the server. Answers '' when this account may now change the tour, or what went wrong. */
  async signIn(email, password) {
    const r = this.remote;
    let res;
    try {
      res = await fetch(new URL('/api/login', location.href), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ email, password }),
      });
    } catch {
      return 'The server cannot be reached. Check the connection and try again.';
    }
    if (!res.ok) {
      try { return (await res.json()).detail || 'Signing in did not work. Try again.'; } catch { return 'Signing in did not work. Try again.'; }
    }
    const midEdit = r.state === 'signedout' && r.dirty;     // the session ran out while the owner was working
    let body;
    try { body = await this.askServer(); } catch { return 'Signed in, but the tour could not be read. Reload the page.'; }
    if (!r.canEdit) return 'This account cannot change this tour. Sign in with the account of its owner.';
    if (midEdit) {
      r.state = 'saving';
      this.tell();
      this.save();
    } else {
      r.revision = body.revision;
      this.published = tidy(body.annotations);
      this.data = tidy(this.published);
      r.state = 'saved';
      this.resumeUnsent();
      for (const fn of this.listeners) fn('all');
      this.tell();
    }
    return '';
  }

  async signOut() {
    await this.save();
    try { await fetch(new URL('/api/logout', location.href), { method: 'POST', credentials: 'same-origin' }); } catch { /* the cookie stays */ }
    this.remote.canEdit = false;
  }

  download() {
    const blob = new Blob([this.text()], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'annotations.json';
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
}
