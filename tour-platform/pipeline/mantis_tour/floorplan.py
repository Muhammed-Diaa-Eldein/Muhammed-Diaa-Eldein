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


def make_floor_colour(cloud: Cloud, out_path: str | Path, floor_z: float, plan: dict, *, reach: float = 3.0) -> str | None:
    """Write a top-down picture of the floor's colour, on the same grid as the floor plan.

    The viewer lays it under the dollhouse, so floor that no photo saw (under a wardrobe, behind
    a bed) shows the colour of the floor around it and not a hole. Colours come from the scan's
    own points near floor height. Cells with no such point take the colour of their nearest
    neighbours, out to `reach` metres, inside the outline of everything that was scanned.
    Returns the file name, or None when the cloud has no colours.
    """
    if cloud.rgb is None or len(cloud) == 0:
        return None
    mpp, width, height = plan["metresPerPixel"], plan["width"], plan["height"]
    x_min, y_max = plan["origin"]
    px = ((cloud.xyz[:, 0] - x_min) / mpp).astype(np.int64)
    py = ((y_max - cloud.xyz[:, 1]) / mpp).astype(np.int64)
    ok = (px >= 0) & (px < width) & (py >= 0) & (py < height)
    h = cloud.xyz[:, 2] - floor_z
    low = ok & (h > -0.08) & (h < 0.08)

    total = np.zeros((height, width, 3), dtype=np.float64)
    count = np.zeros((height, width), dtype=np.float64)
    np.add.at(total, (py[low], px[low]), cloud.rgb[low].astype(np.float64))
    np.add.at(count, (py[low], px[low]), 1.0)
    known = count > 0
    colour = np.zeros_like(total)
    colour[known] = total[known] / count[known][:, None]

    # the outline: between the first and last scanned cell of each row, and of each column
    scanned = np.zeros((height, width), dtype=bool)
    scanned[py[ok], px[ok]] = True
    cols, rows = np.arange(width)[None, :], np.arange(height)[:, None]
    any_row, any_col = scanned.any(axis=1), scanned.any(axis=0)
    first_c = np.where(any_row, scanned.argmax(axis=1), width)[:, None]
    last_c = np.where(any_row, width - 1 - scanned[:, ::-1].argmax(axis=1), -1)[:, None]
    first_r = np.where(any_col, scanned.argmax(axis=0), height)[None, :]
    last_r = np.where(any_col, height - 1 - scanned[::-1].argmax(axis=0), -1)[None, :]
    inside = (cols >= first_c) & (cols <= last_c) & (rows >= first_r) & (rows <= last_r)

    for _ in range(int(reach / mpp)):
        missing = inside & ~known
        if not missing.any():
            break
        acc = np.zeros_like(colour)
        n = np.zeros_like(count)
        for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
            acc += np.roll(colour * known[..., None], step, axis=axis)
            n += np.roll(known, step, axis=axis)
        grow = missing & (n > 0)
        colour[grow] = acc[grow] / n[grow][:, None]
        known |= grow

    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(colour, 0, 255).astype(np.uint8)
    picture = Image.fromarray(rgba[..., :3], "RGB").filter(ImageFilter.GaussianBlur(3))
    rgba[..., :3] = np.where(known[..., None], np.asarray(picture), 0)
    rgba[..., 3] = np.where(known & inside, 255, 0)
    Image.fromarray(rgba, "RGBA").save(out_path, optimize=True)
    return Path(out_path).name
