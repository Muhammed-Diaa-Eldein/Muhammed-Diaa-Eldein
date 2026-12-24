"""Read the scanner path.

The path is expected in the TUM text layout, one pose per line:

    timestamp tx ty tz qx qy qz qw

Lines starting with '#' are ignored. Values may be separated by spaces, tabs
or commas. This is the layout Lidar Extractor says it exports for the Raven;
it has not been checked against a real export yet, so the reader is tolerant
and reports clearly when a file does not fit.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


class TrajectoryError(ValueError):
    """The path file could not be understood."""


@dataclass
class Trajectory:
    t: np.ndarray      # (N,)   seconds
    xyz: np.ndarray    # (N, 3) metres
    quat: np.ndarray   # (N, 4) qx qy qz qw, unit length

    def __len__(self) -> int:
        return len(self.t)

    @property
    def duration(self) -> float:
        return float(self.t[-1] - self.t[0]) if len(self.t) else 0.0

    def rotation_matrices(self) -> np.ndarray:
        """(N, 3, 3) matrices turning scanner-frame vectors into world vectors."""
        return quat_to_matrix(self.quat)

    def yaw(self) -> np.ndarray:
        """Heading of the scanner's forward (+X) axis, radians, per sample."""
        r = self.rotation_matrices()
        return np.arctan2(r[:, 1, 0], r[:, 0, 0])


def quat_to_matrix(q: np.ndarray) -> np.ndarray:
    q = np.atleast_2d(np.asarray(q, dtype=np.float64))
    x, y, z, w = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    m = np.empty((len(q), 3, 3))
    m[:, 0, 0] = 1 - 2 * (y * y + z * z)
    m[:, 0, 1] = 2 * (x * y - z * w)
    m[:, 0, 2] = 2 * (x * z + y * w)
    m[:, 1, 0] = 2 * (x * y + z * w)
    m[:, 1, 1] = 1 - 2 * (x * x + z * z)
    m[:, 1, 2] = 2 * (y * z - x * w)
    m[:, 2, 0] = 2 * (x * z - y * w)
    m[:, 2, 1] = 2 * (y * z + x * w)
    m[:, 2, 2] = 1 - 2 * (x * x + y * y)
    return m


def yaw_to_quat(yaw: np.ndarray) -> np.ndarray:
    """Quaternions (qx qy qz qw) for a rotation of `yaw` radians about Z."""
    yaw = np.atleast_1d(np.asarray(yaw, dtype=np.float64))
    q = np.zeros((len(yaw), 4))
    q[:, 2] = np.sin(yaw / 2)
    q[:, 3] = np.cos(yaw / 2)
    return q


def read_tum(path: str | Path) -> Trajectory:
    path = Path(path)
    rows: list[list[float]] = []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line_no, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.replace(",", " ").split()
            try:
                values = [float(p) for p in parts]
            except ValueError:
                if not rows:        # a header line without '#'
                    continue
                raise TrajectoryError(
                    f"{path.name}, line {line_no}: not a number in {line[:60]!r}")
            if len(values) < 8:
                raise TrajectoryError(
                    f"{path.name}, line {line_no}: expected 8 values "
                    f"(time, x, y, z, qx, qy, qz, qw) but found {len(values)}")
            rows.append(values[:8])
    if len(rows) < 2:
        raise TrajectoryError(f"{path.name}: no poses found")

    data = np.asarray(rows, dtype=np.float64)
    order = np.argsort(data[:, 0], kind="stable")
    data = data[order]
    keep = np.concatenate([[True], np.diff(data[:, 0]) > 0])   # drop repeated times
    data = data[keep]

    quat = data[:, 4:8]
    norm = np.linalg.norm(quat, axis=1)
    if np.any(norm < 1e-6):
        raise TrajectoryError(f"{path.name}: found a rotation of zero length")
    return Trajectory(t=data[:, 0], xyz=data[:, 1:4], quat=quat / norm[:, None])


def write_tum(path: str | Path, traj: Trajectory) -> None:
    out = np.column_stack([traj.t, traj.xyz, traj.quat])
    header = "timestamp tx ty tz qx qy qz qw"
    np.savetxt(path, out, fmt=["%.6f"] + ["%.6f"] * 3 + ["%.8f"] * 4, header=header)
