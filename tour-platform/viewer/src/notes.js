// What the owner adds on top of a scanned tour: notes pinned to surfaces, kept measurements,
// place names, which places are shown, the opening view, and the tour's details.
//
// A published tour reads these from `annotations.json` in its folder. While the owner is
// editing, changes are kept in this browser and can be downloaded as that file.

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
    this.key = `mantis-tour:${new URL(tourUrl).pathname}`;
    this.data = EMPTY();
    this.published = EMPTY();
    this.draft = false;              // true when this browser holds edits newer than the published file
    this.listeners = new Set();
  }

  async load(useDraft) {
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
    let kept = true;
    try { localStorage.setItem(this.key, JSON.stringify(this.data)); } catch { kept = false; }
    this.kept = kept;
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
