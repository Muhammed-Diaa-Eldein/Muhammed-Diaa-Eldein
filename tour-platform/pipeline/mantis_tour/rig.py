"""Where the 360 camera sits relative to the scanner.

The scanner path gives the scanner's position. The camera is bolted above it
and may face a different way, so each photo's true position and heading need a
fixed correction. The numbers below are placeholders until the real rig is
measured: the Raven's own axis directions have not been confirmed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Rig:
    # camera lens centre in the scanner's frame (x forward, y left, z up), metres
    camera_offset: tuple[float, float, float] = (0.0, 0.0, 0.17)
    # how far the photo's centre is turned from the scanner's forward axis, degrees CCW
    camera_yaw_deg: float = 0.0
    name: str = "unmeasured"

    @classmethod
    def load(cls, path: str | Path | None) -> "Rig":
        if path is None:
            return cls()
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            camera_offset=tuple(float(v) for v in data.get("camera_offset", (0, 0, 0.17))),
            camera_yaw_deg=float(data.get("camera_yaw_deg", 0.0)),
            name=str(data.get("name", Path(path).stem)))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps({
            "name": self.name,
            "camera_offset": list(self.camera_offset),
            "camera_yaw_deg": self.camera_yaw_deg}, indent=2), encoding="utf-8")

    def camera_pose(self, position: np.ndarray, rotation: np.ndarray) -> tuple[np.ndarray, float]:
        """Scanner pose -> (camera position, photo heading in degrees)."""
        cam = np.asarray(position, float) + rotation @ np.asarray(self.camera_offset, float)
        yaw = np.degrees(np.arctan2(rotation[1, 0], rotation[0, 0])) + self.camera_yaw_deg
        return cam, float((yaw + 180.0) % 360.0 - 180.0)
