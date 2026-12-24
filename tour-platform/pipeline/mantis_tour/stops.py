"""Find the moments where the scanner stood still (the tripod stops)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .trajectory import Trajectory


@dataclass
class Stop:
    index: int
    t0: float
    t1: float
    position: np.ndarray       # (3,) median scanner position during the stop
    rotation: np.ndarray       # (3, 3) average scanner rotation during the stop
    spread: float              # metres, how much the position wandered (RMS)

    @property
    def duration(self) -> float:
        return self.t1 - self.t0

    @property
    def mid(self) -> float:
        return 0.5 * (self.t0 + self.t1)

    @property
    def yaw_deg(self) -> float:
        return float(np.degrees(np.arctan2(self.rotation[1, 0], self.rotation[0, 0])))


def _average_rotation(mats: np.ndarray) -> np.ndarray:
    """Mean of nearby rotations: average the matrices, then snap back with SVD."""
    u, _, vt = np.linalg.svd(mats.mean(axis=0))
    r = u @ vt
    if np.linalg.det(r) < 0:
        u[:, -1] *= -1
        r = u @ vt
    return r


def find_stops(
    traj: Trajectory,
    *,
    window: float = 2.0,
    max_move: float = 0.04,
    max_turn_deg: float = 3.0,
    min_duration: float = 6.0,
    merge_gap: float = 1.5,
) -> list[Stop]:
    """Return the still periods of a path.

    A sample counts as still when, during the `window` seconds around it, the
    scanner stayed inside a `max_move` metre box and did not turn by more than
    `max_turn_deg`. Still samples are joined into
    periods; periods closer than `merge_gap` seconds are merged, and periods
    shorter than `min_duration` are dropped (a brief pause is not a photo stop).
    """
    t, xyz = traj.t, traj.xyz
    n = len(t)
    if n < 3:
        return []

    half = window / 2
    lo = np.searchsorted(t, t - half, side="left")
    hi = np.searchsorted(t, t + half, side="right")

    mats = traj.rotation_matrices()
    axes = np.concatenate([mats[:, :, 0], mats[:, :, 1]], axis=1)   # forward and left, per sample
    max_axis_move = 2.0 * np.sin(np.radians(max_turn_deg) / 2.0)

    still = np.zeros(n, dtype=bool)
    for i in range(n):
        seg = xyz[lo[i]:hi[i]]
        if len(seg) < 3:
            continue
        extent = seg.max(axis=0) - seg.min(axis=0)
        if float(np.linalg.norm(extent)) > max_move:
            continue
        turn = axes[lo[i]:hi[i]]
        turn = turn.max(axis=0) - turn.min(axis=0)
        still[i] = max(np.linalg.norm(turn[:3]), np.linalg.norm(turn[3:])) <= max_axis_move

    # group consecutive still samples
    periods: list[list[int]] = []
    i = 0
    while i < n:
        if still[i]:
            j = i
            while j + 1 < n and still[j + 1]:
                j += 1
            periods.append([i, j])
            i = j + 1
        else:
            i += 1

    # merge periods separated by a short wobble, as long as the scanner did not move away
    merged: list[list[int]] = []
    for p in periods:
        if merged:
            prev = merged[-1]
            gap = t[p[0]] - t[prev[1]]
            a = np.median(xyz[prev[0]:prev[1] + 1], axis=0)
            b = np.median(xyz[p[0]:p[1] + 1], axis=0)
            if gap <= merge_gap and np.linalg.norm(a - b) <= max_move:
                prev[1] = p[1]
                continue
        merged.append(p)

    stops: list[Stop] = []
    for a, b in merged:
        t0, t1 = t[a], t[b]
        if t1 - t0 < min_duration:
            continue
        seg = xyz[a:b + 1]
        pos = np.median(seg, axis=0)
        spread = float(np.sqrt(np.mean(np.sum((seg - pos) ** 2, axis=1))))
        stops.append(Stop(
            index=len(stops), t0=float(t0), t1=float(t1), position=pos,
            rotation=_average_rotation(mats[a:b + 1]), spread=spread))
    return stops


def describe(stops: list[Stop], t_start: float = 0.0) -> str:
    lines = []
    for s in stops:
        lines.append(
            f"  stop {s.index + 1:>2}: {s.t0 - t_start:7.1f}s to {s.t1 - t_start:7.1f}s "
            f"({s.duration:4.1f}s) at x={s.position[0]:6.2f} y={s.position[1]:6.2f} "
            f"z={s.position[2]:5.2f}")
    return "\n".join(lines) if lines else "  (no stops found)"
