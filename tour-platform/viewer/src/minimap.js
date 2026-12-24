// The floor plan in the corner: where every photo was taken, where you are, where you are looking.

const LEAF = '#e9f2dc';
const LEAF_DIM = 'rgba(233, 242, 220, 0.55)';
const MANTIS = '#9bd35a';

export class MiniMap {
  constructor(canvas, tour, tourUrl, onPick) {
    this.canvas = canvas;
    this.tour = tour;
    this.onPick = onPick;
    this.places = tour.panos;
    this.image = null;
    this.state = { current: null, yaw: 0, fov: 70, showCone: true };

    const plan = tour.floorplan;
    if (plan) {
      this.box = {
        x0: plan.origin[0], y1: plan.origin[1],
        w: plan.width * plan.metresPerPixel, h: plan.height * plan.metresPerPixel,
      };
      const img = new Image();
      img.onload = () => { this.image = img; this.draw(); };
      img.src = tourUrl + plan.image;
    } else {
      const xs = tour.panos.map((p) => p.position[0]);
      const ys = tour.panos.map((p) => p.position[1]);
      const pad = 1.5;
      this.box = {
        x0: Math.min(...xs) - pad, y1: Math.max(...ys) + pad,
        w: Math.max(...xs) - Math.min(...xs) + 2 * pad, h: Math.max(...ys) - Math.min(...ys) + 2 * pad,
      };
    }

    canvas.addEventListener('click', (e) => {
      const r = canvas.getBoundingClientRect();
      const hit = this._nearest(e.clientX - r.left, e.clientY - r.top, 22);
      if (hit) this.onPick(hit.id);
    });
    new ResizeObserver(() => this.draw()).observe(canvas);
  }

  /** Which places to draw: a visitor does not see the ones the owner has hidden. */
  setPlaces(list) {
    this.places = list;
    this.draw();
  }

  set(state) {
    Object.assign(this.state, state);
    this.draw();
  }

  _toCanvas(x, y, width) {
    const s = width / this.box.w;
    return [(x - this.box.x0) * s, (this.box.y1 - y) * s];
  }

  _nearest(cx, cy, within) {
    const width = this.canvas.clientWidth;
    let best = null, bestD = within;
    for (const p of this.places) {
      const [px, py] = this._toCanvas(p.position[0], p.position[1], width);
      const d = Math.hypot(px - cx, py - cy);
      if (d < bestD) { best = p; bestD = d; }
    }
    return best;
  }

  draw() {
    const canvas = this.canvas;
    const width = canvas.clientWidth;
    if (!width) return;
    const height = Math.round(width * this.box.h / this.box.w);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.height = `${height}px`;
    }
    const g = canvas.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, width, height);
    if (this.image) g.drawImage(this.image, 0, 0, width, height);

    const at = (p) => this._toCanvas(p.position[0], p.position[1], width);
    const byId = new Map(this.tour.panos.map((p) => [p.id, p]));

    g.lineWidth = 1;
    g.strokeStyle = 'rgba(233, 242, 220, 0.22)';
    g.setLineDash([2, 4]);
    const shown = new Set(this.places.map((p) => p.id));
    for (const p of this.places) {
      for (const id of p.links) {
        if (id < p.id || !shown.has(id)) continue;
        const [x0, y0] = at(p), [x1, y1] = at(byId.get(id));
        g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke();
      }
    }
    g.setLineDash([]);

    const current = byId.get(this.state.current);
    if (current && this.state.showCone) {
      const [cx, cy] = at(current);
      const yaw = this.state.yaw * Math.PI / 180;
      const half = Math.min(60, this.state.fov * 0.75) * Math.PI / 180;
      const reach = Math.max(34, width * 0.16);
      const cone = g.createRadialGradient(cx, cy, 0, cx, cy, reach);
      cone.addColorStop(0, 'rgba(155, 211, 90, 0.55)');
      cone.addColorStop(1, 'rgba(155, 211, 90, 0)');
      g.fillStyle = cone;
      g.beginPath();
      g.moveTo(cx, cy);
      g.arc(cx, cy, reach, -yaw - half, -yaw + half);     // canvas y runs down, so the angle flips
      g.closePath();
      g.fill();
    }

    for (const p of this.places) {
      const [x, y] = at(p);
      const here = current && p.id === current.id;
      g.beginPath();
      g.arc(x, y, here ? 5.5 : 3.6, 0, Math.PI * 2);
      g.fillStyle = here ? MANTIS : '#0e2620';
      g.fill();
      g.lineWidth = here ? 2 : 1.5;
      g.strokeStyle = here ? LEAF : LEAF_DIM;
      g.stroke();
    }
  }
}
