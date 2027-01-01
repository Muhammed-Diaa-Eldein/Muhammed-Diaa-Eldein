"""For every direction of a 360 photo, how far away is the surface it shows?

The answer comes from the point cloud: the points are looked at from the
photo's own position. The result is a "distance picture" the same shape as
the photo. The viewer uses it to move between photos through real 3D space,
to build the dollhouse, to measure, and to pin notes onto surfaces.

The work is done on the six faces of a cube (so the floor and ceiling are not
squeezed the way they are at the top and bottom of a 360 photo) and joined
into one picture at the end.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from .tiles import FACES, face_direction

MAX_RANGE = 60.0


def _to_photo_frame(xyz: np.ndarray, position, heading_deg: float) -> np.ndarray:
    d = xyz.astype(np.float32) - np.asarray(position, np.float32)[None, :]
    h = np.radians(heading_deg)
    c, s = np.float32(np.cos(h)), np.float32(np.sin(h))
    out = np.empty_like(d)
    out[:, 0] = c * d[:, 0] + s * d[:, 1]          # forward
    out[:, 1] = -s * d[:, 0] + c * d[:, 1]         # left
    out[:, 2] = d[:, 2]
    return out


def _face_coords(face: str, d: np.ndarray):
    """Which points fall on a cube face, and where: returns (mask, a, b) with a, b in -1..1."""
    x, y, z = d[:, 0], d[:, 1], d[:, 2]
    ax, ay, az = np.abs(x), np.abs(y), np.abs(z)
    if face == "f":
        m = (x > 0) & (ax >= ay) & (ax >= az)
        k = ax[m]
        return m, -y[m] / k, -z[m] / k
    if face == "b":
        m = (x < 0) & (ax >= ay) & (ax >= az)
        k = ax[m]
        return m, y[m] / k, -z[m] / k
    if face == "l":
        m = (y > 0) & (ay > ax) & (ay >= az)
        k = ay[m]
        return m, x[m] / k, -z[m] / k
    if face == "r":
        m = (y < 0) & (ay > ax) & (ay >= az)
        k = ay[m]
        return m, -x[m] / k, -z[m] / k
    if face == "u":
        m = (z > 0) & (az > ax) & (az > ay)
        k = az[m]
        return m, -y[m] / k, x[m] / k
    if face == "d":
        m = (z < 0) & (az > ax) & (az > ay)
        k = az[m]
        return m, -y[m] / k, -x[m] / k
    raise ValueError(face)


def _window(a: np.ndarray, r: int):
    """Every shifted copy of `a` within a (2r+1) square window, edges repeated."""
    p = np.pad(a, r, mode="edge")
    h, w = a.shape
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            yield p[dy:dy + h, dx:dx + w]


def _pool_min(a: np.ndarray) -> np.ndarray:
    h, w = a.shape
    return a.reshape(h // 2, 2, w // 2, 2).min(axis=(1, 3))


def _face_depth(a: np.ndarray, b: np.ndarray, rng: np.ndarray, n: int) -> np.ndarray:
    """Distance picture for one cube face, n x n, 0 where nothing is known yet."""
    col = np.clip(((a + 1) * 0.5 * n).astype(np.int64), 0, n - 1)
    row = np.clip(((b + 1) * 0.5 * n).astype(np.int64), 0, n - 1)
    flat = row * n + col
    near = np.full(n * n, np.inf, np.float32)
    np.minimum.at(near, flat, rng)
    # the nearest point in a pixel is biased towards the camera by the scanner's noise:
    # average every point that belongs to the same front surface instead
    front = rng <= near[flat] * 1.03 + 0.03
    total = np.bincount(flat[front], weights=rng[front], minlength=n * n)
    count = np.bincount(flat[front], minlength=n * n)
    depth = np.where(count > 0, total / np.maximum(count, 1), np.inf).astype(np.float32).reshape(n, n)

    # see-through: far points showing between the points of a nearer surface. A scanner
    # often draws a near wall as thin lines with gaps, so the test is repeated on coarser
    # and coarser grids. Only a near surface that fills the whole neighbourhood hides what
    # is behind it; a chair leg or a lamp pole does not.
    levels = [depth]
    while levels[-1].shape[0] > 8 and len(levels) < 5:
        levels.append(_pool_min(levels[-1]))
    hidden = np.zeros((n, n), bool)
    for level in range(1, len(levels)):
        m = levels[level]
        limit = m * 1.08 + 0.03
        covered = sum((w <= limit).astype(np.int16) for w in _window(m, 1))
        solid = np.isfinite(m) & (covered >= 7)
        scale = 1 << level
        up_m = np.repeat(np.repeat(m, scale, axis=0), scale, axis=1)
        up_solid = np.repeat(np.repeat(solid, scale, axis=0), scale, axis=1)
        hidden |= up_solid & (depth > up_m * 1.15 + 0.06)
    depth[hidden] = np.inf

    # holes take the value of the nearest pixel that has one. Where a near and a far
    # surface are equally close the far one wins, so near objects do not grow halos.
    for _ in range(2 * n):
        missing = ~np.isfinite(depth)
        if not missing.any():
            break
        best = np.full_like(depth, -np.inf)
        for w in _window(depth, 1):
            best = np.maximum(best, np.where(np.isfinite(w), w, -np.inf))
        fill = missing & np.isfinite(best)
        if not fill.any():
            break
        depth[fill] = best[fill]
    return np.where(np.isfinite(depth), depth, 0.0).astype(np.float32)


def _fill_unknown(depth: np.ndarray) -> np.ndarray:
    """Directions with no point at all (open sky, glass) copy their nearest known neighbour."""
    depth = depth.copy()
    for _ in range(64):
        missing = depth == 0
        if not missing.any():
            break
        best = np.zeros_like(depth)
        for w in _window(depth, 1):
            best = np.where((best == 0) & (w > 0), w, best)
        depth[missing] = best[missing]
    depth[depth == 0] = 10.0
    return depth


def _smooth(depth: np.ndarray, passes: int = 3) -> np.ndarray:
    """Average each pixel with the neighbours on the same surface; edges stay sharp."""
    for _ in range(passes):
        total = np.zeros_like(depth)
        weight = np.zeros_like(depth)
        tol = depth * 0.025 + 0.02
        for w in _window(depth, 1):
            same = np.abs(w - depth) <= tol
            total += np.where(same, w, 0.0)
            weight += same
        depth = total / np.maximum(weight, 1.0)
    return depth


def _cube_to_equirect(faces: dict[str, np.ndarray], width: int) -> np.ndarray:
    height = width // 2
    theta = (0.5 - (np.arange(width, dtype=np.float32) + 0.5) / width) * 2 * np.pi
    phi = (0.5 - (np.arange(height, dtype=np.float32) + 0.5) / height) * np.pi
    cp, sp = np.cos(phi)[:, None], np.sin(phi)[:, None]
    d = np.stack([cp * np.cos(theta)[None, :], cp * np.sin(theta)[None, :],
                  np.broadcast_to(sp, (height, width))], axis=2).reshape(-1, 3)
    out = np.zeros(len(d), np.float32)
    for face in FACES:
        m, a, b = _face_coords(face, d)
        img = faces[face]
        n = img.shape[0]
        # the same surface test keeps the blend from smearing across an edge
        fx = np.clip((a + 1) * 0.5 * n - 0.5, 0, n - 1)
        fy = np.clip((b + 1) * 0.5 * n - 0.5, 0, n - 1)
        x0, y0 = np.floor(fx).astype(np.int64), np.floor(fy).astype(np.int64)
        x1, y1 = np.minimum(x0 + 1, n - 1), np.minimum(y0 + 1, n - 1)
        wx, wy = fx - x0, fy - y0
        corners = [(img[y0, x0], (1 - wx) * (1 - wy)), (img[y0, x1], wx * (1 - wy)),
                   (img[y1, x0], (1 - wx) * wy), (img[y1, x1], wx * wy)]
        nearest = img[np.round(fy).astype(np.int64), np.round(fx).astype(np.int64)]
        total = np.zeros_like(nearest)
        weight = np.zeros_like(nearest)
        for value, w in corners:
            same = np.abs(value - nearest) <= nearest * 0.04 + 0.03
            total += np.where(same, value * w, 0.0)
            weight += np.where(same, w, 0.0)
        out[m] = np.where(weight > 1e-6, total / np.maximum(weight, 1e-6), nearest)
    return out.reshape(height, width)


def depth_from_cloud(xyz: np.ndarray, position, heading_deg: float, *, width: int = 1024,
                     min_range: float = 0.15, floor_z: float | None = None,
                     ceiling_z: float | None = None) -> np.ndarray:
    """Distance in metres for every pixel of a `width` x `width/2` 360 picture.

    Rows run from straight up to straight down, columns from the left of the
    photo to the right: the same layout as the photo itself.

    When the floor and ceiling heights are given, no direction may reach past
    them. That repairs the patches a scanner misses right under and right
    above itself.
    """
    n = max(64, 1 << int(np.ceil(np.log2(width / 4))))
    d = _to_photo_frame(xyz, position, heading_deg)
    rng = np.linalg.norm(d, axis=1)
    keep = (rng > min_range) & (rng < MAX_RANGE)
    d, rng = d[keep], rng[keep]
    faces = {}
    for face in FACES:
        m, a, b = _face_coords(face, d)
        faces[face] = _face_depth(a, b, rng[m], n) if m.any() else np.zeros((n, n), np.float32)
    # a face can be empty at its edge where the neighbour has points: fill, then smooth
    for face in FACES:
        faces[face] = _smooth(_fill_unknown(faces[face]))
    out = _cube_to_equirect(faces, width)
    height = width // 2
    sin_phi = np.sin((0.5 - (np.arange(height, dtype=np.float32) + 0.5) / height) * np.pi)[:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        if floor_z is not None and position[2] > floor_z:
            reach = np.where(sin_phi < -1e-3, (floor_z - 0.03 - position[2]) / sin_phi, np.inf)
            out = np.minimum(out, reach)
        if ceiling_z is not None and position[2] < ceiling_z:
            reach = np.where(sin_phi > 1e-3, (ceiling_z + 0.03 - position[2]) / sin_phi, np.inf)
            out = np.minimum(out, reach)
    return out.astype(np.float32)


DEPTH_UNIT = 0.002       # metres per step: finer than any scanner measures, and a quarter smaller than 1 mm steps


def write_depth_png(path: str | Path, depth: np.ndarray, unit: float = DEPTH_UNIT) -> dict:
    """Save as a PNG any browser or Java program can read: steps of `unit`, high byte in red, low byte in green."""
    steps = np.clip(np.round(depth / unit), 0, 65535).astype(np.uint16)
    rgb = np.zeros((*steps.shape, 3), np.uint8)
    rgb[..., 0] = steps >> 8
    rgb[..., 1] = steps & 255
    Image.fromarray(rgb, "RGB").save(path, optimize=True)
    return {"file": Path(path).name, "width": int(steps.shape[1]), "height": int(steps.shape[0]), "unit": unit}


def read_depth_png(path: str | Path, unit: float = DEPTH_UNIT) -> np.ndarray:
    """`unit` is the one written in tour.json for this picture."""
    rgb = np.asarray(Image.open(path).convert("RGB"), dtype=np.uint16)
    return ((rgb[..., 0] << 8) | rgb[..., 1]).astype(np.float32) * unit


def open_view(depth: np.ndarray, heading_deg: float, photo: Image.Image | None = None) -> float:
    """World direction (degrees) of a good cover shot: an open view with something in it.

    Openness alone often picks a doorway or a bare wall across the room. When the photo is given,
    each candidate direction is also scored by how much detail a flat picture in that direction
    holds, so the view lands on the furnished side of the room.
    """
    h, w = depth.shape
    band = np.minimum(depth[int(h * 0.42):int(h * 0.58)], 8.0).mean(axis=0)
    span = max(1, w // 8)                                   # 45 degrees either side of centre
    kernel = np.ones(2 * span + 1, np.float32)
    wrapped = np.concatenate([band[-span:], band, band[:span]])
    openness = np.convolve(wrapped, kernel, mode="valid") / kernel.size
    if photo is None:
        col = int(np.argmax(openness))
        theta = (0.5 - (col + 0.5) / w) * 360.0
        return float((heading_deg + theta + 180.0) % 360.0 - 180.0)

    small = photo.convert("L").resize((720, 360), Image.BILINEAR)
    best, best_score = heading_deg, -1.0
    scores = []
    for step in range(24):
        theta = step * 15.0 - 180.0
        col = int((0.5 - theta / 360.0) * w) % w
        view = np.asarray(perspective_view(small, 0.0, theta, size=(96, 60)).convert("L"), dtype=np.float32)
        detail = np.abs(np.diff(view, axis=0)).mean() + np.abs(np.diff(view, axis=1)).mean()
        scores.append((theta, float(openness[col]), float(detail)))
    top_open = max(s[1] for s in scores) or 1.0
    top_detail = max(s[2] for s in scores) or 1.0
    for theta, o, d in scores:
        score = 0.45 * o / top_open + 0.55 * d / top_detail
        if score > best_score:
            best, best_score = theta, score
    return float((heading_deg + best + 180.0) % 360.0 - 180.0)


def perspective_view(photo: Image.Image, heading_deg: float, yaw_deg: float, *, size=(480, 300),
                     fov_deg: float = 86.0) -> Image.Image:
    """An ordinary flat picture cut from a 360 photo, looking towards world direction `yaw_deg`."""
    src = np.asarray(photo.convert("RGB"), dtype=np.float32)
    sh, sw = src.shape[:2]
    w, h = size
    f = 0.5 * w / np.tan(np.radians(fov_deg) / 2)
    u, v = np.meshgrid(np.arange(w) + 0.5 - w / 2, np.arange(h) + 0.5 - h / 2)
    rel = np.radians(yaw_deg - heading_deg)
    x = f * np.cos(rel) + u * np.sin(rel)                   # photo frame: x forward, y left
    y = f * np.sin(rel) - u * np.cos(rel)
    z = -v
    theta = np.arctan2(y, x)
    phi = np.arctan2(z, np.hypot(x, y))
    px = ((0.5 - theta / (2 * np.pi)) * sw - 0.5).astype(np.int64) % sw
    py = np.clip(((0.5 - phi / np.pi) * sh - 0.5).astype(np.int64), 0, sh - 1)
    return Image.fromarray(src[py, px].astype(np.uint8), "RGB")


__all__ = ["depth_from_cloud", "write_depth_png", "read_depth_png", "open_view", "perspective_view",
           "face_direction"]
