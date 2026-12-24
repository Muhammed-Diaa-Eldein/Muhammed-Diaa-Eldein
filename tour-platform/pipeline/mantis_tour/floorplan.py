"""Draw a floor plan image by slicing the point cloud."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from .cloud import Cloud

WALL_RGB = (238, 242, 246)
FLOOR_RGB = (238, 242, 246)


def make_floorplan(
    cloud: Cloud,
    out_path: str | Path,
    floor_z: float,
    *,
    metres_per_pixel: float = 0.025,
    band: tuple[float, float] = (1.6, 2.0),
    margin: float = 0.6,
) -> dict:
    """Write a transparent PNG and return how it maps to world coordinates.

    Walls come from points between `band` metres above the floor. That height
    is above most furniture and below door tops, so doorways show as gaps.
    The room area is filled faintly from the floor points.
    """
    xyz = cloud.xyz
    h = xyz[:, 2] - floor_z
    x_min, y_min = xyz[:, 0].min() - margin, xyz[:, 1].min() - margin
    x_max, y_max = xyz[:, 0].max() + margin, xyz[:, 1].max() + margin
    width = int(np.ceil((x_max - x_min) / metres_per_pixel))
    height = int(np.ceil((y_max - y_min) / metres_per_pixel))

    def raster(mask: np.ndarray) -> np.ndarray:
        px = ((xyz[mask, 0] - x_min) / metres_per_pixel).astype(np.int64)
        py = ((y_max - xyz[mask, 1]) / metres_per_pixel).astype(np.int64)   # image y runs down
        ok = (px >= 0) & (px < width) & (py >= 0) & (py < height)
        grid = np.zeros((height, width), dtype=np.float32)
        np.add.at(grid, (py[ok], px[ok]), 1.0)
        return grid

    walls = raster((h >= band[0]) & (h <= band[1]))
    floor = raster((h >= -0.08) & (h <= 0.08))

    # a wall cell holds many points stacked in height; a stray point does not
    nonzero = walls[walls > 0]
    threshold = max(2.0, 0.25 * float(np.median(nonzero))) if nonzero.size else 1.0
    wall_alpha = np.clip(walls / threshold, 0.0, 1.0)
    wall_alpha[walls < threshold * 0.5] = 0.0

    floor_alpha = (floor > 0).astype(np.float32)
    floor_img = Image.fromarray((floor_alpha * 255).astype(np.uint8))
    floor_img = floor_img.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    floor_alpha = np.asarray(floor_img, dtype=np.float32) / 255.0

    alpha = np.maximum(wall_alpha, floor_alpha * 0.13)
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = WALL_RGB
    rgba[..., 3] = (alpha * 255).astype(np.uint8)
    Image.fromarray(rgba, "RGBA").save(out_path, optimize=True)

    return {
        "image": Path(out_path).name,
        "width": width,
        "height": height,
        "metresPerPixel": metres_per_pixel,
        "origin": [float(x_min), float(y_max)],     # world x, y of the image's top-left corner
    }
