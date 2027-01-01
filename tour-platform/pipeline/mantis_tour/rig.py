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
    # Insta360 cameras and their Studio program straighten the horizon of a 360 photo themselves.
    # Set to false for photos exported without that, and the lean of the tripod is taken out here.
    photo_is_level: bool = True

    @classmethod
    def load(cls, path: str | Path | None) -> "Rig":
        if path is None:
            return cls()
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            camera_offset=tuple(float(v) for v in data.get("camera_offset", (0, 0, 0.17))),
            camera_yaw_deg=float(data.get("camera_yaw_deg", 0.0)),
            name=str(data.get("name", Path(path).stem)),
            photo_is_level=bool(data.get("photo_is_level", True)))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps({
            "name": self.name,
            "camera_offset": list(self.camera_offset),
            "camera_yaw_deg": self.camera_yaw_deg,
            "photo_is_level": self.photo_is_level}, indent=2), encoding="utf-8")

    def camera_pose(self, position: np.ndarray, rotation: np.ndarray) -> tuple[np.ndarray, float]:
        """Scanner pose -> (camera position, photo heading in degrees)."""
        cam = np.asarray(position, float) + rotation @ np.asarray(self.camera_offset, float)
        yaw = np.degrees(np.arctan2(rotation[1, 0], rotation[0, 0])) + self.camera_yaw_deg
        return cam, float((yaw + 180.0) % 360.0 - 180.0)

    def photo_turn(self, rotation: np.ndarray, heading_deg: float) -> np.ndarray | None:
        """What straightens this photo: upright photo direction -> direction in the photo as taken.

        None when there is nothing to do: the photo is level already, or leans less than 0.03
        degrees, which is under one pixel of the largest photo.
        """
        if self.photo_is_level:
            return None
        def about_z(deg):
            c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
            return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        turn = (np.asarray(rotation) @ about_z(self.camera_yaw_deg)).T @ about_z(heading_deg)
        lean = np.degrees(np.arccos(np.clip(turn[2, 2], -1, 1)))
        return turn if lean > 0.03 else None
