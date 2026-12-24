"""Point cloud reading, thinning and the helpers built on it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


class CloudError(ValueError):
    """The point cloud file could not be understood."""


@dataclass
class Cloud:
    xyz: np.ndarray                 # (N, 3) float32, metres
    rgb: np.ndarray | None = None   # (N, 3) uint8

    def __len__(self) -> int:
        return len(self.xyz)


_PLY_TYPES = {
    "char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1",
    "short": "i2", "int16": "i2", "ushort": "u2", "uint16": "u2",
    "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
    "float": "f4", "float32": "f4", "double": "f8", "float64": "f8",
}


def read_ply(path: str | Path) -> Cloud:
    path = Path(path)
    with path.open("rb") as fh:
        if fh.readline().strip() != b"ply":
            raise CloudError(f"{path.name} is not a PLY file")
        fmt, count, props, in_vertex = None, 0, [], False
        while True:
            line = fh.readline()
            if not line:
                raise CloudError(f"{path.name}: header never ends")
            parts = line.decode("ascii", "replace").split()
            if not parts:
                continue
            if parts[0] == "format":
                fmt = parts[1]
            elif parts[0] == "element":
                in_vertex = parts[1] == "vertex"
                if in_vertex:
                    count = int(parts[2])
            elif parts[0] == "property" and in_vertex:
                if parts[1] == "list":
                    raise CloudError(f"{path.name}: list properties on points are not supported")
                props.append((parts[2], _PLY_TYPES[parts[1]]))
            elif parts[0] == "end_header":
                break

        names = [n for n, _ in props]
        if not {"x", "y", "z"} <= set(names):
            raise CloudError(f"{path.name}: no x, y, z columns")
        if fmt == "ascii":
            data = np.loadtxt(fh, max_rows=count, ndmin=2)
            cols = {n: data[:, i] for i, n in enumerate(names)}
        else:
            order = "<" if fmt == "binary_little_endian" else ">"
            dtype = np.dtype([(n, order + t) for n, t in props])
            rec = np.frombuffer(fh.read(count * dtype.itemsize), dtype=dtype, count=count)
            cols = {n: rec[n] for n in names}

    xyz = np.column_stack([cols["x"], cols["y"], cols["z"]]).astype(np.float32)
    rgb = None
    if {"red", "green", "blue"} <= set(names):
        rgb = np.column_stack([cols["red"], cols["green"], cols["blue"]])
        if rgb.dtype != np.uint8:
            scale = 255.0 if rgb.max() <= 1.0 else (255.0 / 65535.0 if rgb.max() > 255 else 1.0)
            rgb = np.clip(rgb * scale, 0, 255)
        rgb = rgb.astype(np.uint8)
    return Cloud(xyz=xyz, rgb=rgb)


def read_xyz(path: str | Path) -> Cloud:
    """Plain text: x y z [r g b] per line."""
    data = np.loadtxt(path, ndmin=2, comments="#")
    if data.shape[1] < 3:
        raise CloudError(f"{Path(path).name}: fewer than 3 columns")
    rgb = None
    if data.shape[1] >= 6:
        rgb = data[:, 3:6]
        rgb = (rgb * 255 if rgb.max() <= 1.0 else rgb).clip(0, 255).astype(np.uint8)
    return Cloud(xyz=data[:, :3].astype(np.float32), rgb=rgb)


def read_las(path: str | Path) -> Cloud:
    """LAS or LAZ, the survey formats most scanner software exports."""
    try:
        import laspy
    except ImportError as err:
        raise CloudError(f"{Path(path).name}: reading LAS and LAZ needs the laspy package: "
                         f"pip install laspy lazrs") from err
    las = laspy.read(str(path))
    xyz = np.stack([np.asarray(las.x), np.asarray(las.y), np.asarray(las.z)], axis=1)
    if np.abs(xyz).max() > 1e5:
        # map coordinates (hundreds of kilometres): float32 would lose the millimetres
        raise CloudError(f"{Path(path).name}: the points are in map coordinates. "
                         f"Export the cloud in the scanner's own local coordinates.")
    rgb = None
    if all(hasattr(las, c) for c in ("red", "green", "blue")):
        rgb = np.stack([np.asarray(las.red), np.asarray(las.green), np.asarray(las.blue)], axis=1)
        if rgb.max() > 255:                                 # LAS stores colour as 16-bit
            rgb = rgb >> 8
        rgb = rgb.astype(np.uint8)
    return Cloud(xyz=xyz.astype(np.float32), rgb=rgb)


def _local(xyz: np.ndarray, name: str) -> np.ndarray:
    if len(xyz) and np.abs(xyz).max() > 1e5:
        raise CloudError(f"{name}: the points are in map coordinates. "
                         f"Export the cloud in the scanner's own local coordinates.")
    return xyz.astype(np.float32)


def read_pcd(path: str | Path) -> Cloud:
    """PCD, the format open-source scanner software writes (text, binary or compressed)."""
    try:
        import open3d as o3d
    except ImportError as err:
        raise CloudError(f"{Path(path).name}: reading PCD needs the open3d package: pip install open3d") from err
    pc = o3d.io.read_point_cloud(str(path))
    xyz = np.asarray(pc.points)
    if not len(xyz):
        raise CloudError(f"{Path(path).name}: no points could be read from this PCD file")
    good = np.isfinite(xyz).all(axis=1)             # scanners write "no return" as NaN
    rgb = None
    if pc.has_colors():
        rgb = np.clip(np.asarray(pc.colors)[good] * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return Cloud(xyz=_local(xyz[good], Path(path).name), rgb=rgb)


def read_e57(path: str | Path) -> Cloud:
    """E57, the exchange format of survey scanners. Every scan in the file is read into one cloud."""
    try:
        import pye57
    except ImportError as err:
        raise CloudError(f"{Path(path).name}: reading E57 needs the pye57 package: pip install pye57") from err
    name = Path(path).name
    try:
        e57 = pye57.E57(str(path))
        parts, colours = [], []
        for i in range(e57.scan_count):
            fields = e57.get_header(i).point_fields
            has_colour = {"colorRed", "colorGreen", "colorBlue"} <= set(fields)
            data = e57.read_scan(i, colors=has_colour, ignore_missing_fields=True, transform=True)
            xyz = np.column_stack([data["cartesianX"], data["cartesianY"], data["cartesianZ"]])
            good = np.isfinite(xyz).all(axis=1)
            parts.append(xyz[good])
            if has_colour:
                rgb = np.column_stack([data["colorRed"], data["colorGreen"], data["colorBlue"]])[good]
                colours.append((rgb >> 8 if rgb.max() > 255 else rgb).astype(np.uint8))
            else:
                colours.append(None)
    except CloudError:
        raise
    except Exception as err:
        raise CloudError(f"{name}: this E57 file could not be read ({err})") from err
    if not parts or not sum(len(p) for p in parts):
        raise CloudError(f"{name}: no points in this E57 file")
    rgb = np.concatenate(colours) if all(c is not None for c in colours) else None
    return Cloud(xyz=_local(np.concatenate(parts), name), rgb=rgb)


def read_cloud(path: str | Path) -> Cloud:
    suffix = Path(path).suffix.lower()
    if suffix in {".las", ".laz"}:
        return read_las(path)
    if suffix == ".ply":
        return read_ply(path)
    if suffix == ".pcd":
        return read_pcd(path)
    if suffix == ".e57":
        return read_e57(path)
    if suffix in {".xyz", ".txt", ".csv"}:
        return read_xyz(path)
    raise CloudError(
        f"{Path(path).name}: PLY, LAS, LAZ, PCD, E57 and XYZ are read. "
        f"Export the cloud as one of these from Lidar Extractor or RayStudio.")


def write_ply(path: str | Path, cloud: Cloud) -> None:
    n = len(cloud)
    fields = [("x", "<f4"), ("y", "<f4"), ("z", "<f4")]
    if cloud.rgb is not None:
        fields += [("red", "u1"), ("green", "u1"), ("blue", "u1")]
    rec = np.empty(n, dtype=np.dtype(fields))
    rec["x"], rec["y"], rec["z"] = cloud.xyz[:, 0], cloud.xyz[:, 1], cloud.xyz[:, 2]
    if cloud.rgb is not None:
        rec["red"], rec["green"], rec["blue"] = cloud.rgb[:, 0], cloud.rgb[:, 1], cloud.rgb[:, 2]
    header = ["ply", "format binary_little_endian 1.0", f"element vertex {n}",
              "property float x", "property float y", "property float z"]
    if cloud.rgb is not None:
        header += ["property uchar red", "property uchar green", "property uchar blue"]
    header.append("end_header")
    with open(path, "wb") as fh:
        fh.write(("\n".join(header) + "\n").encode("ascii"))
        fh.write(rec.tobytes())


# ------------------------------------------------------------------ helpers

def _voxel_keys(xyz: np.ndarray, size: float, origin: np.ndarray) -> np.ndarray:
    idx = np.floor((xyz - origin) / size).astype(np.int64)
    return (idx[:, 0] << 42) | (idx[:, 1] << 21) | idx[:, 2]


def thin(cloud: Cloud, voxel: float, max_points: int | None = None, seed: int = 0) -> Cloud:
    """Keep one point per `voxel`-sized cube; then cap at `max_points` at random."""
    origin = cloud.xyz.min(axis=0) - voxel
    keys = _voxel_keys(cloud.xyz, voxel, origin)
    _, first = np.unique(keys, return_index=True)
    first.sort()
    if max_points is not None and len(first) > max_points:
        rng = np.random.default_rng(seed)
        first = np.sort(rng.choice(first, size=max_points, replace=False))
    return Cloud(xyz=cloud.xyz[first], rgb=None if cloud.rgb is None else cloud.rgb[first])


def floor_height(cloud: Cloud, bin_size: float = 0.02) -> float:
    """Height of the floor: the lowest well-populated level in the cloud."""
    z = cloud.xyz[:, 2]
    lo, hi = float(np.percentile(z, 0.5)), float(np.percentile(z, 99.5))
    bins = max(10, int(np.ceil((hi - lo) / bin_size)))
    hist, edges = np.histogram(z, bins=bins, range=(lo, hi))
    strong = np.flatnonzero(hist >= 0.3 * hist.max())
    k = int(strong[0])
    return float(0.5 * (edges[k] + edges[k + 1]))


def ceiling_height(cloud: Cloud, bin_size: float = 0.02) -> float:
    """Height of the ceiling: the highest well-populated level in the cloud."""
    z = cloud.xyz[:, 2]
    lo, hi = float(np.percentile(z, 0.5)), float(np.percentile(z, 99.5))
    bins = max(10, int(np.ceil((hi - lo) / bin_size)))
    hist, edges = np.histogram(z, bins=bins, range=(lo, hi))
    strong = np.flatnonzero(hist >= 0.3 * hist.max())
    k = int(strong[-1])
    return float(0.5 * (edges[k] + edges[k + 1]))


class Occupancy:
    """Which small cubes of space contain scanned points."""

    def __init__(self, cloud: Cloud, voxel: float = 0.05):
        self.voxel = voxel
        self.origin = cloud.xyz.min(axis=0).astype(np.float64) - voxel
        self.keys = np.unique(_voxel_keys(cloud.xyz.astype(np.float64), voxel, self.origin))

    def occupied(self, xyz: np.ndarray) -> np.ndarray:
        idx = np.floor((np.asarray(xyz, np.float64) - self.origin) / self.voxel).astype(np.int64)
        inside = np.all((idx >= 0) & (idx < (1 << 21)), axis=1)     # outside the scan = empty
        idx[~inside] = 0
        keys = (idx[:, 0] << 42) | (idx[:, 1] << 21) | idx[:, 2]
        pos = np.searchsorted(self.keys, keys)
        pos[pos >= len(self.keys)] = len(self.keys) - 1
        return inside & (self.keys[pos] == keys)

    def blocked(self, a: np.ndarray, b: np.ndarray, *, clear_ends: float = 0.35,
                min_hits: int = 2) -> bool:
        """Is there scanned material on the straight line between a and b?"""
        a, b = np.asarray(a, float), np.asarray(b, float)
        length = float(np.linalg.norm(b - a))
        if length <= 2 * clear_ends:
            return False
        steps = int(np.ceil((length - 2 * clear_ends) / (self.voxel / 2))) + 1
        s = np.linspace(clear_ends, length - clear_ends, steps) / length
        pts = a[None, :] + s[:, None] * (b - a)[None, :]
        return int(self.occupied(pts).sum()) >= min_hits


def write_viewer_cloud(path: str | Path, cloud: Cloud) -> dict:
    """Compact binary for the web viewer: all xyz as float32, then all rgb as uint8."""
    rgb = cloud.rgb if cloud.rgb is not None else np.full((len(cloud), 3), 200, np.uint8)
    with open(path, "wb") as fh:
        fh.write(np.ascontiguousarray(cloud.xyz, dtype="<f4").tobytes())
        fh.write(np.ascontiguousarray(rgb, dtype=np.uint8).tobytes())
    return {"file": Path(path).name, "count": int(len(cloud)), "layout": "xyz-f32,rgb-u8"}
