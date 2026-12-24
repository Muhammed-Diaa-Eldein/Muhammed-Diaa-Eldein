"""Measure where the 360 camera sits on the scanner, from one ordinary scan.

    python -m mantis_tour.calibrate <job folder>            # prints the result
    python -m mantis_tour.calibrate <job folder> --save     # and writes rig.json into the job

How it works. The scanner's point cloud carries colour from the scanner's own
cameras. For any guess of "the 360 camera is this far from the scanner and
turned this much", every point of the cloud lands on some pixel of each 360
photo. With the right guess the cloud's light and dark patches line up with the
photo's; with a wrong one they do not. The tool searches for the guess that
lines them up best over several photos:

  1. the turn about the vertical, over the full circle;
  2. the offset forward, sideways and up, a few millimetres at a time;
  3. the turn once more.

It needs a cloud with colour, photos already matched to tripod stops (the same
matching the build does), and it only measures a camera that stands upright on
the scanner (turn about the vertical; no tilt).

The result is a rig.json. One good measurement serves every later job made
with the same mount.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

from .check import CLOUD_NAMES, MARK_NAMES, PATH_NAMES, _find
from .cloud import read_cloud, thin
from .photos import list_photos, match_by_marks, match_by_order, match_by_time, read_marks
from .rig import Rig
from .stops import find_stops
from .trajectory import read_tum

Image.MAX_IMAGE_PIXELS = None
WIDTH = 1440                    # photos are compared at this width: 4 pixels a degree


class CalibrationError(ValueError):
    """The scan does not hold enough to measure the rig."""


@dataclass
class View:
    name: str
    position: np.ndarray         # scanner position at the stop
    rotation: np.ndarray         # scanner rotation at the stop
    grey: np.ndarray             # the photo, small and grey, float32
    edges: np.ndarray            # its local contrast, which survives a different exposure
    points: np.ndarray           # nearby cloud points, world frame
    tone: np.ndarray             # their brightness


def _local_contrast(grey: np.ndarray, radius: float) -> np.ndarray:
    """Brightness minus its surroundings: what a different camera and exposure leave unchanged."""
    return grey - gaussian_filter(grey, radius, mode=("nearest", "wrap"))


def _prepare(job: Path, *, max_photos: int, reach: float, min_stop: float, log) -> list[View]:
    traj_path = _find(job, PATH_NAMES)
    cloud_path = _find(job, CLOUD_NAMES)
    if traj_path is None or cloud_path is None or not (job / "photos").is_dir():
        raise CalibrationError("the job needs trajectory.txt, a point cloud and a photos folder")
    traj = read_tum(traj_path)
    stops = find_stops(traj, min_duration=min_stop)
    photos = list_photos(job / "photos")
    marks_path = _find(job, MARK_NAMES)
    if marks_path is not None:
        match_by_marks(photos, stops, read_marks(marks_path))
    elif all(p.camera_time is not None for p in photos):
        match_by_time(photos, stops)
    else:
        match_by_order(photos, stops, float(traj.t[0]))
    placed = [p for p in photos if p.stop is not None]
    if len(placed) < 2:
        raise CalibrationError("fewer than two photos could be placed on the scan path")

    cloud = read_cloud(cloud_path)
    if cloud.rgb is None:
        raise CalibrationError("the point cloud has no colour, and this tool lines up colour. "
                               "Export the cloud with colour for the calibration scan.")
    cloud = thin(cloud, 0.02)
    tone_all = cloud.rgb.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    log(f"cloud: {len(cloud)} points after thinning to 2 cm")

    # spread the chosen photos over the scan
    pick = np.unique(np.linspace(0, len(placed) - 1, min(max_photos, len(placed))).round().astype(int))
    views = []
    for i in pick:
        p = placed[i]
        with Image.open(p.path) as im:
            small = im.convert("L").resize((WIDTH, WIDTH // 2), Image.LANCZOS)
        grey = np.asarray(small, dtype=np.float32)
        near = np.linalg.norm(cloud.xyz - p.stop.position.astype(np.float32), axis=1) < reach
        if near.sum() < 5000:
            continue
        pts = cloud.xyz[near].astype(np.float64)
        views.append(View(p.name, np.asarray(p.stop.position, float), np.asarray(p.stop.rotation, float),
                          grey, _local_contrast(grey, 6.0), pts, tone_all[near]))
    if len(views) < 2:
        raise CalibrationError("too few photos have cloud points around them")
    log(f"using {len(views)} photos: " + ", ".join(v.name for v in views))
    return views


def _project(view: View, offset: np.ndarray):
    """Cloud points as seen from the camera, in the scanner's own frame: (azimuth, row, visible mask)."""
    camera = view.position + view.rotation @ offset
    local = (view.points - camera) @ view.rotation          # world -> scanner frame
    dist = np.linalg.norm(local, axis=1)
    keep = dist > 0.3
    theta = np.arctan2(local[:, 1], local[:, 0])
    phi = np.arcsin(np.clip(local[:, 2] / np.maximum(dist, 1e-9), -1, 1))
    # hidden points: keep only what is close to the nearest point in its direction
    w, h = 720, 360
    col = ((0.5 - theta / (2 * np.pi)) * w).astype(np.int64) % w
    row = np.clip(((0.5 - phi / np.pi) * h).astype(np.int64), 0, h - 1)
    cell = row * w + col
    nearest = np.full(w * h, np.inf)
    np.minimum.at(nearest, cell[keep], dist[keep])
    # a neighbour pixel may hold the surface in front when this one is empty
    grid = nearest.reshape(h, w)
    around = np.minimum.reduce([grid, np.roll(grid, 1, 1), np.roll(grid, -1, 1),
                                np.vstack([grid[:1], grid[:-1]]), np.vstack([grid[1:], grid[-1:]])])
    visible = keep & (dist <= around.reshape(-1)[cell] * 1.04 + 0.03)
    return theta, phi, visible


def _sample(img: np.ndarray, px: np.ndarray, py: np.ndarray) -> np.ndarray:
    h, w = img.shape
    x0 = np.floor(px).astype(np.int64)
    y0 = np.clip(np.floor(py).astype(np.int64), 0, h - 2)
    fx, fy = px - x0, np.clip(py - y0, 0, 1)
    x1 = (x0 + 1) % w
    x0 %= w
    return ((img[y0, x0] * (1 - fx) + img[y0, x1] * fx) * (1 - fy)
            + (img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x1] * fx) * fy)


def _agreement(view: View, theta, phi, visible, yaw_deg: float, tone_edges: np.ndarray) -> float:
    """How well the cloud's light and dark line up with the photo: -1 to 1."""
    h, w = view.edges.shape
    px = (0.5 - (theta[visible] - np.radians(yaw_deg)) / (2 * np.pi)) * w - 0.5
    py = (0.5 - phi[visible] / np.pi) * h - 0.5
    a = _sample(view.edges, px, py)
    b = tone_edges[visible]
    # leave out the very top and bottom, where one pixel is a sliver of the room
    ok = np.abs(phi[visible]) < np.radians(70)
    a, b = a[ok], b[ok]
    if len(a) < 500:
        return 0.0
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9))


def _tone_edges(view: View, theta, phi, visible) -> np.ndarray:
    """The cloud's own local contrast, made the same way as the photo's: paint it, blur it, subtract."""
    h, w = view.edges.shape
    col = ((0.5 - theta / (2 * np.pi)) * w).astype(np.int64) % w
    row = np.clip(((0.5 - phi / np.pi) * h).astype(np.int64), 0, h - 1)
    total = np.zeros(h * w, np.float32)
    count = np.zeros(h * w, np.float32)
    cell = (row * w + col)[visible]
    np.add.at(total, cell, view.tone[visible])
    np.add.at(count, cell, 1)
    filled = count > 0
    mean = float(total[filled].sum() / max(1, count[filled].sum()))
    picture = np.where(filled, total / np.maximum(count, 1), mean).reshape(h, w)
    weight = filled.reshape(h, w).astype(np.float32)
    # blur the picture and its coverage together, so empty pixels do not drag the average
    blur = lambda a: gaussian_filter(a.astype(np.float32), 6.0, mode=("nearest", "wrap"))
    surround = blur(picture * weight) / np.maximum(blur(weight), 1e-3)
    return view.tone - surround.reshape(-1)[row * w + col]


def _score(views: list[View], offset: np.ndarray, yaws: np.ndarray) -> np.ndarray:
    """Mean agreement over the photos, for each turn in `yaws`."""
    out = np.zeros(len(yaws))
    for v in views:
        theta, phi, visible = _project(v, offset)
        edges = _tone_edges(v, theta, phi, visible)
        out += [_agreement(v, theta, phi, visible, y, edges) for y in yaws]
    return out / len(views)


def _best_yaw(views, offset, centre: float | None, log) -> tuple[float, float, float]:
    if centre is None:
        coarse = np.arange(-180.0, 180.0, 2.0)
        s = _score(views, offset, coarse)
        centre = float(coarse[int(s.argmax())])
        second = float(np.sort(s)[-max(2, len(s) // 20)])           # how far the peak stands out
        log(f"  turn, full circle: best near {centre:.0f} degrees (agreement {s.max():.3f}, the rest below {second:.3f})")
    fine = centre + np.arange(-3.0, 3.01, 0.1)
    s = _score(views, offset, fine)
    i = int(s.argmax())
    yaw = float(fine[i])
    if 0 < i < len(fine) - 1:                                       # a parabola through the top three
        a, b, c = s[i - 1], s[i], s[i + 1]
        if (a - 2 * b + c) < 0:
            yaw += 0.1 * 0.5 * (a - c) / (a - 2 * b + c)
    return yaw, float(s.max()), float(np.median(_score(views, offset, np.arange(-180.0, 180.0, 15.0))))


def calibrate(job: str | Path, *, max_photos: int = 8, reach: float = 7.0, min_stop: float = 6.0,
              start: Rig | None = None, log=print) -> tuple[Rig, dict]:
    """Measure the rig from a job. Returns the rig and how sure the measurement is."""
    job = Path(job)
    views = _prepare(job, max_photos=max_photos, reach=reach, min_stop=min_stop, log=log)
    offset = np.array((start or Rig()).camera_offset, float)

    yaw, peak, floor = _best_yaw(views, offset, None, log)
    log(f"  turn: {yaw:.2f} degrees")

    # The offset and the turn pull on each other (a camera a little to the side looks like a camera
    # turned a little), so they are settled in rounds: offset, then turn, until neither moves.
    for round_no in range(4):
        before, yaw_before = offset.copy(), yaw
        step = 0.04 if round_no == 0 else 0.01
        best = _score(views, offset, np.array([yaw]))[0]
        while step >= 0.002:
            improved = False
            for axis in range(3):
                for sign in (1, -1):
                    trial = offset.copy()
                    trial[axis] += sign * step
                    if np.abs(trial).max() > 0.6:
                        continue
                    s = _score(views, trial, np.array([yaw]))[0]
                    if s > best + 1e-5:
                        best, offset, improved = s, trial, True
            if not improved:
                step /= 2
        yaw, peak, floor = _best_yaw(views, offset, yaw, log)
        log(f"  round {round_no + 1}: forward {offset[0] * 100:+.1f} cm, left {offset[1] * 100:+.1f} cm, "
            f"up {offset[2] * 100:+.1f} cm, turned {yaw:.2f} degrees (agreement {peak:.3f})")
        if np.abs(offset - before).max() < 0.003 and abs(yaw - yaw_before) < 0.05:
            break

    yaw = (yaw + 180.0) % 360.0 - 180.0
    each = [float(_score([v], offset, np.array([yaw]))[0]) for v in views]
    # how much each photo alone would turn the answer: the spread says how sure the turn is
    alone = []
    for v in views:
        fine = yaw + np.arange(-2.0, 2.01, 0.1)
        alone.append(float(fine[int(_score([v], offset, fine).argmax())]))
    spread = float(np.std(alone))
    sure = peak > 0.15 and peak > floor + 0.1 and spread < 0.5
    quality = {
        "agreement": round(peak, 3), "agreementElsewhere": round(floor, 3),
        "perPhoto": {v.name: round(s, 3) for v, s in zip(views, each)},
        "turnSpreadDegrees": round(spread, 2), "photos": len(views), "sure": bool(sure),
    }
    rig = Rig(camera_offset=tuple(round(float(v), 4) for v in offset), camera_yaw_deg=round(float(yaw), 2),
              name=f"measured from {job.name}")
    return rig, quality


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Measure where the 360 camera sits on the scanner.")
    ap.add_argument("job", help="a job folder with a coloured cloud and photos taken at tripod stops")
    ap.add_argument("--save", action="store_true", help="write rig.json into the job folder")
    ap.add_argument("--out", help="write the rig to this file instead")
    ap.add_argument("--photos", type=int, default=8, help="how many photos to use")
    ap.add_argument("--min-stop", type=float, default=6.0)
    args = ap.parse_args(argv)
    try:
        rig, q = calibrate(args.job, max_photos=args.photos, min_stop=args.min_stop)
    except CalibrationError as err:
        print(f"Cannot measure the rig: {err}", file=sys.stderr)
        return 2
    print(f"\nCamera on the scanner: forward {rig.camera_offset[0] * 100:+.1f} cm, "
          f"left {rig.camera_offset[1] * 100:+.1f} cm, up {rig.camera_offset[2] * 100:+.1f} cm, "
          f"turned {rig.camera_yaw_deg:+.2f} degrees")
    print(f"Agreement between cloud and photos: {q['agreement']:.2f} here, {q['agreementElsewhere']:.2f} for a "
          f"wrong turn; the photos differ by {q['turnSpreadDegrees']:.2f} degrees among themselves")
    if not q["sure"]:
        print("This measurement is NOT reliable: the cloud and the photos do not line up clearly. "
              "Use a room with pictures, furniture and strong edges, and check the photo matching first.")
    target = Path(args.out) if args.out else (Path(args.job) / "rig.json" if args.save else None)
    if target is not None:
        if not q["sure"]:
            print(f"Not saved to {target}.")
            return 1
        rig.save(target)
        data = json.loads(target.read_text(encoding="utf-8"))
        data["measurement"] = q
        target.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(f"Saved to {target}")
    return 0 if q["sure"] else 1


if __name__ == "__main__":
    sys.exit(main())
