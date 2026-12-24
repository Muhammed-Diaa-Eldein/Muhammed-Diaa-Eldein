"""Cut a 360 photo into small tiles the viewer can load piece by piece.

A full X6 photo is 15520 pixels wide. No phone can load that as one picture,
so the photo is re-projected onto the six faces of a cube, at several sizes,
and each face is cut into tiles of at most `TILE` pixels.

Camera frame: x forward (the centre of the photo), y left, z up.
For a face, `a` runs -1..1 from left to right and `b` runs -1..1 from top to
bottom. The viewer uses exactly the same table, so the two always agree.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None      # 120MP photos are expected here

TILE = 512          # the size of one tile; small enough that a phone only fetches what is on screen
WHOLE_FACE = 1024   # up to this size a face is one picture (the viewer also paints the 3D model with it)
PREVIEW = 512
FACES = ["f", "r", "b", "l", "u", "d"]


def face_direction(face: str, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    one = np.ones_like(a)
    if face == "f":
        return one, -a, -b
    if face == "r":
        return -a, -one, -b
    if face == "b":
        return -one, a, -b
    if face == "l":
        return a, one, -b
    if face == "u":
        return b, -a, one
    if face == "d":
        return -b, -a, -one
    raise ValueError(face)


def direction_to_equirect(x, y, z, width: int, height: int):
    """Pixel coordinates in an equirectangular photo for a viewing direction."""
    theta = np.arctan2(y, x)                       # CCW from forward, so left is positive
    phi = np.arctan2(z, np.hypot(x, y))            # up is positive
    px = (0.5 - theta / (2 * np.pi)) * width - 0.5
    py = (0.5 - phi / np.pi) * height - 0.5
    return px, py


def _sample(src: np.ndarray, px: np.ndarray, py: np.ndarray) -> np.ndarray:
    """Bilinear lookup, wrapping left/right and clamping top/bottom. `src` stays 8-bit to save memory."""
    h, w = src.shape[:2]
    x0 = np.floor(px).astype(np.int64)
    y0 = np.floor(py).astype(np.int64)
    fx = (px - x0).astype(np.float32)[..., None]
    fy = (py - y0).astype(np.float32)[..., None]
    x1 = (x0 + 1) % w
    x0 = x0 % w
    y1 = np.clip(y0 + 1, 0, h - 1)
    y0 = np.clip(y0, 0, h - 1)
    top = src[y0, x0] * (1 - fx) + src[y0, x1] * fx
    bottom = src[y1, x0] * (1 - fx) + src[y1, x1] * fx
    return top * (1 - fy) + bottom * fy


def _render(src: np.ndarray, face: str, face_size: int, col0: int, row0: int, size: int) -> Image.Image:
    cols = (np.arange(col0, col0 + size, dtype=np.float32) + 0.5) / face_size * 2 - 1
    rows = (np.arange(row0, row0 + size, dtype=np.float32) + 0.5) / face_size * 2 - 1
    a, b = np.meshgrid(cols, rows)
    x, y, z = face_direction(face, a, b)
    px, py = direction_to_equirect(x, y, z, src.shape[1], src.shape[0])
    out = _sample(src, px, py)
    return Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8), "RGB")


def choose_levels(width: int) -> list[int]:
    """Cube face sizes worth making for a photo `width` pixels wide."""
    native = width / 4.0                 # one face covers a quarter turn
    levels = [1024]
    while levels[-1] * 2 <= native * 1.45:
        levels.append(levels[-1] * 2)
    return levels


def tiles_per_side(face_size: int) -> int:
    return 1 if face_size <= WHOLE_FACE else face_size // TILE


def _save(image: Image.Image, path: Path, fmt: str, quality: int) -> None:
    if fmt == "webp":
        image.save(path, "WEBP", quality=quality, method=4)
    else:
        image.save(path, "JPEG", quality=quality, optimize=True, progressive=True)


def make_tiles(photo: str | Path, out_dir: str | Path, *, quality: int | None = None,
               levels: list[int] | None = None, fmt: str = "webp") -> dict:
    """Write the tile pyramid for one photo. Returns what the viewer needs to know.

    `fmt` is "webp" (about a third smaller for the same look) or "jpg".
    """
    if fmt not in ("webp", "jpg"):
        raise ValueError(f"tile format {fmt!r}: use webp or jpg")
    if quality is None:
        quality = 84 if fmt == "webp" else 88
    out_dir = Path(out_dir)
    with Image.open(photo) as im:
        full = im.convert("RGB")
    width = full.size[0]
    if abs(full.size[0] - 2 * full.size[1]) > 2:
        raise ValueError(f"{Path(photo).name} is {full.size[0]}x{full.size[1]}; "
                         f"a 360 photo must be twice as wide as it is high")
    levels = levels or choose_levels(width)

    def source_for(face_size: int) -> np.ndarray:
        # shrink first so each output pixel averages the source instead of skipping it
        target_w = min(width, face_size * 4)
        img = full if target_w == width else full.resize((target_w, target_w // 2), Image.LANCZOS)
        return np.asarray(img, dtype=np.uint8)

    (out_dir / "preview").mkdir(parents=True, exist_ok=True)
    src = source_for(PREVIEW)
    for face in FACES:
        _save(_render(src, face, PREVIEW, 0, 0, PREVIEW), out_dir / "preview" / f"{face}.{fmt}", fmt, quality - 6)

    level_info = []
    for face_size in levels:
        src = source_for(face_size)
        n = tiles_per_side(face_size)
        size = face_size // n
        folder = out_dir / f"l{face_size}"
        folder.mkdir(exist_ok=True)
        for face in FACES:
            for row in range(n):
                for col in range(n):
                    _save(_render(src, face, face_size, col * size, row * size, size),
                          folder / f"{face}_{row}_{col}.{fmt}", fmt, quality)
        level_info.append({"faceSize": face_size, "tiles": n})
    return {"preview": PREVIEW, "levels": level_info, "format": fmt,
            "sourceWidth": width, "sourceHeight": full.size[1]}
