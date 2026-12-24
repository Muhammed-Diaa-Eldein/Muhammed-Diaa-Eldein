"""Make a pretend scan of a pretend apartment.

Nothing here comes from a real scanner. It exists so the rest of the pipeline
and the viewer can be built and tested before any hardware arrives, with the
true answer known: every photo's real position is written to truth.json.

Output folder:
    trajectory.txt   scanner path, TUM layout, with walking and tripod stops
    photos/          one 360 photo per stop, named the way an Insta360 names them
    cloud.ply        coloured point cloud of the apartment
    marks.txt        one scanner-clock time per stop (a button press)
    rig.json         where the camera sits on the scanner
    truth.json       the real camera positions, headings and links
    job.json         title, client and a room name for each photo
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from .cloud import Cloud, write_ply
from .rig import Rig
from .trajectory import Trajectory, write_tum

HEIGHT = 2.8          # ceiling
DOOR = 2.1            # door top
FLOOR, CEILING, WALL, THING = 0, 1, 2, 3


@dataclass
class Room:
    name: str
    x0: float
    y0: float
    x1: float
    y1: float
    wall: tuple[float, float, float]
    floor: str                      # "wood" or "tile"


@dataclass
class Scene:
    lo: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))
    hi: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))
    color: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))
    kind: np.ndarray = field(default_factory=lambda: np.zeros((0,), np.int32))
    rooms: list[Room] = field(default_factory=list)
    windows: list[tuple[int, float, float, float, float, float]] = field(default_factory=list)
    extent: tuple[float, float] = (10.0, 8.0)

    def add(self, lo, hi, color=(0.93, 0.93, 0.91), kind=THING):
        self.lo = np.vstack([self.lo, np.asarray(lo, np.float32)[None]])
        self.hi = np.vstack([self.hi, np.asarray(hi, np.float32)[None]])
        self.color = np.vstack([self.color, np.asarray(color, np.float32)[None]])
        self.kind = np.append(self.kind, np.int32(kind))

    # ------------------------------------------------------------ geometry

    def cast(self, origin: np.ndarray, dirs: np.ndarray):
        """Nearest box hit for rays from one origin. Returns (t, box, axis, sign)."""
        p = len(dirs)
        d = np.where(np.abs(dirs) < 1e-9, 1e-9, dirs).astype(np.float32)
        inv = 1.0 / d
        best_t = np.full(p, np.inf, np.float32)
        best_box = np.full(p, -1, np.int32)
        best_axis = np.zeros(p, np.int8)
        o = np.asarray(origin, np.float32)
        for k in range(len(self.lo)):
            t1 = (self.lo[k] - o) * inv
            t2 = (self.hi[k] - o) * inv
            near = np.minimum(t1, t2)
            far = np.maximum(t1, t2)
            t_in = near.max(axis=1)
            t_out = far.min(axis=1)
            hit = (t_out >= t_in) & (t_in > 1e-4) & (t_in < best_t)
            if hit.any():
                best_t[hit] = t_in[hit]
                best_box[hit] = k
                best_axis[hit] = near[hit].argmax(axis=1)
        sign = -np.sign(d[np.arange(p), best_axis])      # the face looks back at the ray
        return best_t, best_box, best_axis, sign

    def room_at(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        idx = np.full(x.shape, -1, np.int32)
        for i, r in enumerate(self.rooms):
            idx[(x >= r.x0) & (x < r.x1) & (y >= r.y0) & (y < r.y1)] = i
        return idx

    # -------------------------------------------------------------- colour

    def shade(self, pts: np.ndarray, box: np.ndarray, axis: np.ndarray, sign: np.ndarray) -> np.ndarray:
        n = len(pts)
        rgb = self.color[np.clip(box, 0, None)].copy()
        kind = self.kind[np.clip(box, 0, None)]
        x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]

        # which room does this surface face?
        step = np.zeros((n, 3), np.float32)
        step[np.arange(n), axis] = sign * 0.08
        room = self.room_at(x + step[:, 0], y + step[:, 1])

        wall = kind == WALL
        for i, r in enumerate(self.rooms):
            rgb[wall & (room == i)] = r.wall
        base = wall & (z < 0.09) & (axis != 2)
        rgb[base] = (0.97, 0.97, 0.96)

        floor = kind == FLOOR
        for i, r in enumerate(self.rooms):
            m = floor & (room == i)
            if not m.any():
                continue
            if r.floor == "wood":
                plank = np.floor(y[m] / 0.14)
                h = np.modf(np.sin(plank * 12.9898) * 43758.5453)[0] % 1.0
                tone = 0.86 + 0.22 * np.abs(h)
                c = np.array([0.72, 0.53, 0.36], np.float32)[None] * tone[:, None]
                joint = (np.modf(y[m] / 0.14)[0] % 1.0) < 0.045
                end = (np.modf((x[m] + np.abs(h) * 1.3) / 1.3)[0] % 1.0) < 0.008
                c[joint | end] *= 0.72
            else:
                gx, gy = np.floor(x[m] / 0.4), np.floor(y[m] / 0.4)
                c = np.where(((gx + gy) % 2 == 0)[:, None],
                             np.array([0.86, 0.87, 0.86], np.float32)[None],
                             np.array([0.78, 0.80, 0.80], np.float32)[None])
                grout = ((np.modf(x[m] / 0.4)[0] % 1.0) < 0.02) | ((np.modf(y[m] / 0.4)[0] % 1.0) < 0.02)
                c = np.where(grout[:, None], np.array([0.6, 0.6, 0.6], np.float32)[None], c)
            rgb[m] = c

        # light: floors brightest, then the two wall directions, so corners read clearly
        light = np.where(axis == 2, np.where(sign > 0, 1.0, 0.96), np.where(axis == 0, 0.88, 0.76))
        light = light * (1.0 - 0.07 * np.clip(z / HEIGHT, 0, 1) * (axis != 2))
        rgb = rgb * light[:, None].astype(np.float32)

        # windows are painted on the wall as daylight
        for w_axis, coord, a0, a1, z0, z1 in self.windows:
            other = 1 - w_axis
            m = (wall & (axis == w_axis) & (np.abs(pts[:, w_axis] - coord) < 0.03)
                 & (pts[:, other] > a0) & (pts[:, other] < a1) & (z > z0) & (z < z1))
            if not m.any():
                continue
            v = (z[m] - z0) / (z1 - z0)
            sky = np.column_stack([0.62 + 0.25 * (1 - v), 0.78 + 0.14 * (1 - v), 0.97 * np.ones_like(v)])
            mid = 0.5 * (a0 + a1)
            frame = ((pts[m, other] - a0 < 0.05) | (a1 - pts[m, other] < 0.05) | (z[m] - z0 < 0.05)
                     | (z1 - z[m] < 0.05) | (np.abs(pts[m, other] - mid) < 0.025))
            sky[frame] = (0.98, 0.98, 0.97)
            rgb[m] = sky
        return np.clip(rgb, 0, 1)

    # -------------------------------------------------------------- output

    def render_pano(self, camera: np.ndarray, heading_deg: float, width: int) -> np.ndarray:
        height = width // 2
        theta = (0.5 - (np.arange(width, dtype=np.float32) + 0.5) / width) * 2 * np.pi \
            + np.radians(heading_deg)
        phi = (0.5 - (np.arange(height, dtype=np.float32) + 0.5) / height) * np.pi
        out = np.zeros((height, width, 3), np.uint8)
        rows = max(1, 400_000 // width)
        for r0 in range(0, height, rows):
            ph = phi[r0:r0 + rows]
            cp, sp = np.cos(ph)[:, None], np.sin(ph)[:, None]
            dirs = np.stack([cp * np.cos(theta)[None, :], cp * np.sin(theta)[None, :],
                             np.broadcast_to(sp, (len(ph), width))], axis=2).reshape(-1, 3)
            t, box, axis, sign = self.cast(camera, dirs)
            t = np.where(np.isfinite(t), t, 0.0)
            pts = camera[None, :].astype(np.float32) + dirs * t[:, None]
            rgb = self.shade(pts, box, axis, sign)
            rgb[box < 0] = (0.1, 0.1, 0.12)
            out[r0:r0 + len(ph)] = (rgb.reshape(len(ph), width, 3) * 255 + 0.5).astype(np.uint8)
        return out

    def sample_cloud(self, density: float, noise: float, rng: np.random.Generator) -> Cloud:
        """Points scattered on every surface that faces the inside of the apartment."""
        pts_all, rgb_all = [], []
        ex, ey = self.extent
        for k in range(len(self.lo)):
            lo, hi = self.lo[k], self.hi[k]
            for axis in range(3):
                u, v = [a for a in range(3) if a != axis]
                area = float((hi[u] - lo[u]) * (hi[v] - lo[v]))
                for sign, coord in ((-1.0, lo[axis]), (1.0, hi[axis])):
                    n = rng.poisson(area * density)
                    if n == 0:
                        continue
                    p = np.empty((n, 3), np.float32)
                    p[:, axis] = coord
                    p[:, u] = rng.uniform(lo[u], hi[u], n)
                    p[:, v] = rng.uniform(lo[v], hi[v], n)
                    inside = ((p[:, 0] > -0.01) & (p[:, 0] < ex + 0.01) & (p[:, 1] > -0.01)
                              & (p[:, 1] < ey + 0.01) & (p[:, 2] > -0.01) & (p[:, 2] < HEIGHT + 0.01))
                    p = p[inside]
                    if not len(p):
                        continue
                    m = len(p)
                    rgb = self.shade(p, np.full(m, k, np.int32), np.full(m, axis, np.int8),
                                     np.full(m, sign, np.float32))
                    pts_all.append(p + rng.normal(0, noise, p.shape).astype(np.float32))
                    rgb_all.append((rgb * 255 + 0.5).astype(np.uint8))
        return Cloud(xyz=np.vstack(pts_all), rgb=np.vstack(rgb_all))

    def sees(self, a: np.ndarray, b: np.ndarray) -> bool:
        d = (b - a).astype(np.float32)
        dist = float(np.linalg.norm(d))
        t, _, _, _ = self.cast(a, (d / dist)[None, :])
        return bool(t[0] >= dist - 1e-3)


# ------------------------------------------------------------------ the flat

def _wall(scene: Scene, axis: int, coord: float, a0: float, a1: float,
          gaps: list[tuple[float, float]] = (), thick: float = 0.1, outer: int = 0):
    """A wall along one axis with door gaps. `outer` pushes the slab outside (+1 / -1)."""
    c0, c1 = (coord - thick / 2, coord + thick / 2)
    if outer > 0:
        c0, c1 = coord, coord + 0.15
    elif outer < 0:
        c0, c1 = coord - 0.15, coord

    def slab(s0, s1, z0, z1):
        lo, hi = [0, 0, z0], [0, 0, z1]
        lo[axis], hi[axis] = c0, c1
        lo[1 - axis], hi[1 - axis] = s0, s1
        scene.add(lo, hi, kind=WALL)

    cursor = a0
    for g0, g1 in sorted(gaps):
        if g0 > cursor:
            slab(cursor, g0, 0.0, HEIGHT)
        slab(g0, g1, DOOR, HEIGHT)                 # the bit of wall above the door
        cursor = g1
    if cursor < a1:
        slab(cursor, a1, 0.0, HEIGHT)


def build_apartment() -> tuple[Scene, list[dict]]:
    s = Scene()
    s.rooms = [
        Room("Living room", 0.0, 0.0, 6.0, 5.0, (0.93, 0.91, 0.86), "wood"),
        Room("Kitchen", 0.0, 5.0, 6.0, 8.0, (0.86, 0.90, 0.88), "tile"),
        Room("Hallway", 6.0, 0.0, 7.2, 8.0, (0.92, 0.92, 0.90), "wood"),
        Room("Bedroom", 7.2, 3.0, 10.0, 8.0, (0.84, 0.87, 0.92), "wood"),
        Room("Bathroom", 7.2, 0.0, 10.0, 3.0, (0.88, 0.92, 0.93), "tile"),
    ]
    s.add([-0.15, -0.15, -0.1], [10.15, 8.15, 0.0], kind=FLOOR)
    s.add([-0.15, -0.15, HEIGHT], [10.15, 8.15, HEIGHT + 0.1], (0.97, 0.97, 0.96), CEILING)

    _wall(s, 1, 0.0, -0.15, 10.15, outer=-1)       # south
    _wall(s, 1, 8.0, -0.15, 10.15, outer=+1)       # north
    _wall(s, 0, 0.0, 0.0, 8.0, outer=-1)           # west
    _wall(s, 0, 10.0, 0.0, 8.0, outer=+1)          # east
    _wall(s, 1, 5.0, 0.0, 5.95, gaps=[(2.0, 3.4)])                  # living | kitchen
    _wall(s, 0, 6.0, 0.0, 8.0, gaps=[(2.0, 2.9)])                   # living, kitchen | hallway
    _wall(s, 0, 7.2, 0.0, 8.0, gaps=[(1.0, 1.8), (5.0, 5.9)])       # hallway | bathroom, bedroom
    _wall(s, 1, 3.0, 7.25, 10.0)                                    # bathroom | bedroom

    s.windows = [(1, 0.0, 1.5, 4.0, 0.9, 2.2), (1, 8.0, 1.5, 3.5, 1.05, 2.1), (0, 10.0, 4.5, 6.5, 0.9, 2.2)]

    sofa, wood, dark, white, steel = (0.36, 0.44, 0.52), (0.55, 0.38, 0.24), (0.14, 0.15, 0.17), \
        (0.95, 0.95, 0.94), (0.72, 0.74, 0.76)
    # living room
    s.add([0.3, 3.9, 0], [2.5, 4.8, 0.45], sofa)
    s.add([0.3, 4.6, 0.45], [2.5, 4.8, 0.9], sofa)
    s.add([1.0, 2.6, 0], [2.0, 3.2, 0.4], wood)
    s.add([4.2, 0.1, 0], [5.8, 0.5, 0.5], wood)
    s.add([4.4, 0.1, 0.7], [5.6, 0.16, 1.4], dark)
    s.add([4.0, 3.9, 0.72], [5.4, 4.7, 0.76], wood)
    for lx, ly in ((4.05, 3.95), (5.3, 3.95), (4.05, 4.6), (5.3, 4.6)):
        s.add([lx, ly, 0], [lx + 0.05, ly + 0.05, 0.72], wood)
    # kitchen
    s.add([0.1, 7.4, 0], [5.9, 7.95, 0.9], white)
    s.add([0.1, 7.38, 0.9], [5.9, 7.95, 0.94], dark)
    s.add([3.7, 7.6, 1.5], [5.9, 7.95, 2.2], white)
    s.add([5.2, 5.15, 0], [5.9, 5.85, 1.9], steel)
    # bedroom
    s.add([7.9, 5.9, 0], [9.5, 7.9, 0.5], (0.90, 0.88, 0.84))
    s.add([7.9, 7.8, 0], [9.5, 7.95, 1.0], wood)
    s.add([7.3, 6.6, 0], [7.9, 7.95, 2.1], white)
    # bathroom
    s.add([7.3, 2.2, 0], [9.9, 2.9, 0.55], white)
    s.add([9.4, 0.2, 0], [9.9, 0.9, 0.45], white)
    s.add([9.5, 1.1, 0.75], [9.95, 1.7, 0.9], white)

    stops = [
        {"label": "Living room, window side", "xy": (1.5, 1.5), "yaw": 20},
        {"label": "Living room, dining side", "xy": (3.0, 3.5), "yaw": 95},
        {"label": "Kitchen", "xy": (2.7, 6.5), "yaw": -160},
        {"label": "Hallway, middle", "xy": (6.6, 2.45), "yaw": 0},
        {"label": "Hallway, bathroom door", "xy": (6.6, 1.4), "yaw": 180},
        {"label": "Bathroom", "xy": (8.6, 1.4), "yaw": -90},
        {"label": "Hallway, bedroom door", "xy": (6.6, 5.45), "yaw": 45},
        {"label": "Bedroom", "xy": (8.6, 5.45), "yaw": 130},
    ]
    return s, stops


# -------------------------------------------------------------------- the scan

def _euler_quat(roll, pitch, yaw):
    cr, sr = np.cos(roll / 2), np.sin(roll / 2)
    cp, sp = np.cos(pitch / 2), np.sin(pitch / 2)
    cy, sy = np.cos(yaw / 2), np.sin(yaw / 2)
    return np.column_stack([sr * cp * cy - cr * sp * sy, cr * sp * cy + sr * cp * sy,
                            cr * cp * sy - sr * sp * cy, cr * cp * cy + sr * sp * sy])


def walk_path(stops: list[dict], rng: np.random.Generator, *, rate: float = 10.0,
              scanner_height: float = 1.33, stand: float = 14.0, speed: float = 0.7,
              t_start: float = 5000.0, order: list | None = None, start=(1.0, 1.0)):
    """Carry the tripod from stop to stop. Returns the path and each stop's time window."""
    if order is None:
        order = [0, 1, 2, ("pass", 1), 3, 4, 5, ("pass", 4), ("pass", 3), 6, 7]
    dt = 1.0 / rate
    xs, ys, zs, yaws, rolls, pitches, windows = [], [], [], [], [], [], {}
    pos = np.array(start, float)
    yaw = 0.0

    def still(seconds, at, facing):
        n = int(round(seconds * rate))
        xs.extend(at[0] + rng.normal(0, 0.0012, n))
        ys.extend(at[1] + rng.normal(0, 0.0012, n))
        zs.extend(scanner_height + rng.normal(0, 0.0008, n))
        yaws.extend(facing + rng.normal(0, np.radians(0.05), n))
        rolls.extend(rng.normal(0, np.radians(0.03), n))
        pitches.extend(rng.normal(0, np.radians(0.03), n))

    def walk(to):
        nonlocal pos, yaw
        delta = np.asarray(to, float) - pos
        dist = float(np.linalg.norm(delta))
        if dist < 1e-6:
            return
        heading = float(np.arctan2(delta[1], delta[0]))
        n = max(2, int(round(dist / speed * rate)))
        s = np.linspace(0, 1, n, endpoint=False)[1:]
        side = np.array([-delta[1], delta[0]]) / dist
        sway = 0.015 * np.sin(np.arange(len(s)) * dt * 2 * np.pi * 0.9)
        xs.extend(pos[0] + delta[0] * s + side[0] * sway)
        ys.extend(pos[1] + delta[1] * s + side[1] * sway)
        zs.extend(scanner_height + 0.06 + 0.02 * np.sin(np.arange(len(s)) * dt * 2 * np.pi * 1.8))
        yaws.extend(heading + rng.normal(0, np.radians(2.0), len(s)))
        rolls.extend(rng.normal(0, np.radians(1.5), len(s)))
        pitches.extend(rng.normal(0, np.radians(1.5), len(s)))
        pos, yaw = np.asarray(to, float), heading

    still(4.0, pos, yaw)                       # the scanner starting up: not a photo stop
    for item in order:
        if isinstance(item, tuple):
            walk(stops[item[1]]["xy"])
            continue
        st = stops[item]
        walk(st["xy"])
        facing = np.radians(st["yaw"])
        still(1.2, pos + rng.normal(0, 0.01, 2), yaw)      # setting the tripod down
        i0 = len(xs)
        still(stand, pos, facing)
        windows[item] = (i0, len(xs) - 1)
        yaw = facing
    walk(pos + np.array([0.3, 0.0]))

    n = len(xs)
    t = t_start + np.arange(n) * dt
    traj = Trajectory(t=t, xyz=np.column_stack([xs, ys, zs]),
                      quat=_euler_quat(np.array(rolls), np.array(pitches), np.array(yaws)))
    return traj, {k: (float(t[a]), float(t[b])) for k, (a, b) in windows.items()}


def simulate(out_dir: str | Path, *, pano_width: int = 4096, density: float = 2500.0,
             seed: int = 7, quiet: bool = False) -> dict:
    out = Path(out_dir)
    (out / "photos").mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    scene, stops = build_apartment()
    rig = Rig(camera_offset=(0.0, 0.0, 0.17), camera_yaw_deg=90.0, name="simulated rig")
    rig.save(out / "rig.json")

    traj, windows = walk_path(stops, rng)
    write_tum(out / "trajectory.txt", traj)

    camera_epoch = datetime(2027, 1, 10, 11, 30, 0, tzinfo=timezone.utc).timestamp()
    t_start = float(traj.t[0])
    truth, marks = [], []
    for i, st in enumerate(stops):
        t0, _ = windows[i]
        cam = np.array([st["xy"][0], st["xy"][1], 1.33 + 0.17])
        heading = (st["yaw"] + rig.camera_yaw_deg + 180.0) % 360.0 - 180.0
        shot = t0 + 6.0 + float(rng.uniform(0, 0.9))
        stamp = datetime.fromtimestamp(camera_epoch + (shot - t_start), tz=timezone.utc)
        name = f"IMG_{stamp:%Y%m%d_%H%M%S}_00_{i + 1:03d}.jpg"
        if not quiet:
            print(f"  rendering {name}  ({st['label']})", flush=True)
        Image.fromarray(scene.render_pano(cam, heading, pano_width), "RGB").save(
            out / "photos" / name, quality=92)
        marks.append(t0 + 3.0)
        truth.append({"file": name, "label": st["label"], "position": cam.tolist(),
                      "heading": heading, "stop": list(windows[i])})

    cams = np.array([p["position"] for p in truth])
    for i, p in enumerate(truth):
        p["links"] = [truth[j]["file"] for j in range(len(truth)) if j != i
                      and np.linalg.norm(cams[i] - cams[j]) <= 7.0 and scene.sees(cams[i], cams[j])]

    (out / "marks.txt").write_text(
        "# one scanner-clock time per photo stop\n" + "\n".join(f"{m:.3f}" for m in marks) + "\n",
        encoding="utf-8")
    write_ply(out / "cloud.ply", scene.sample_cloud(density, 0.008, rng))
    info = {"clock_offset": t_start - camera_epoch, "floor_z": 0.0, "photos": truth,
            "note": "Simulated data. Not from a real scanner."}
    (out / "truth.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    (out / "job.json").write_text(json.dumps({
        "title": "Sample apartment", "client": "Simulated data",
        "labels": {p["file"]: p["label"] for p in truth}}, indent=2), encoding="utf-8")
    return info


def main(argv=None):
    ap = argparse.ArgumentParser(description="Make a simulated scan of a pretend apartment.")
    ap.add_argument("out", help="folder to write the simulated job into")
    ap.add_argument("--pano-width", type=int, default=4096, help="width of each 360 photo in pixels")
    ap.add_argument("--density", type=float, default=2500.0, help="cloud points per square metre")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    simulate(args.out, pano_width=args.pano_width, density=args.density, seed=args.seed)
    print(f"Simulated job written to {args.out}")


if __name__ == "__main__":
    main()
