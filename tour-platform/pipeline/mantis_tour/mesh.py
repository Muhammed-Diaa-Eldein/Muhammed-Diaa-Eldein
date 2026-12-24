"""One clean surface model of the whole scan, with one picture wrapped around it.

The point cloud is a haze of separate dots. The viewer needs a real surface:
to draw the dollhouse and the floor plan, to move between photos through the
room without tearing, and to know exactly what each photo can and cannot see.

Steps:

1. `build_mesh`   points -> a surface of triangles (Poisson reconstruction),
                  trimmed to where the scanner really saw something.
2. `unwrap`       lays the surface flat so a picture can be wrapped around it.
3. `depth_from_mesh`  for each photo, how far away the surface is in every direction.
4. `bake_texture` paints the picture: every spot of the surface takes its colour
                  from the photo that sees it best.
5. `write_model`  saves surface and picture for the viewer.

Needs the `open3d`, `scipy` and `xatlas` packages.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .cloud import Cloud

Image.MAX_IMAGE_PIXELS = None           # 120 MP photos are expected here


class MeshError(RuntimeError):
    pass


def _o3d():
    try:
        import open3d
    except ImportError as err:          # pragma: no cover - depends on the machine
        raise MeshError("Building the model needs the open3d package: pip install open3d") from err
    return open3d


# ------------------------------------------------------------------ 1. surface

def _keyframes(path_xyz: np.ndarray, spacing: float = 0.3) -> np.ndarray:
    """Places the scanner stood, one every `spacing` metres along its path."""
    keep, last = [], None
    for p in np.asarray(path_xyz, np.float64):
        if last is None or np.linalg.norm(p - last) >= spacing:
            keep.append(p)
            last = p
    return np.array(keep)


def orient_normals(points: np.ndarray, normals: np.ndarray, path_xyz: np.ndarray, cloud_xyz: np.ndarray,
                   *, candidates: int = 40, voxel: float = 0.04, reach: float = 8.0,
                   chunk: int = 20000) -> np.ndarray:
    """Turn every surface direction to face the place it was scanned from.

    A wall between two rooms was scanned from both sides, a few centimetres apart.
    The nearest scanner position is often on the wrong side. So for each point the
    nearest few positions are tried: stepping off the surface towards the position
    and walking to it, the first one reached without passing through scanned
    material is the side the point was seen from.
    """
    from scipy.spatial import cKDTree

    origin = cloud_xyz.min(axis=0).astype(np.float64) - voxel
    shape = np.ceil((cloud_xyz.max(axis=0) + voxel - origin) / voxel).astype(np.int64) + 1
    grid = np.zeros(shape, bool)
    cell = np.floor((cloud_xyz - origin) / voxel).astype(np.int64)
    grid[cell[:, 0], cell[:, 1], cell[:, 2]] = True

    keys = _keyframes(path_xyz)
    k = min(candidates, len(keys))
    _, near = cKDTree(keys).query(points, k=k, workers=-1)
    near = near.reshape(len(points), k)
    side = np.zeros(len(points), np.float32)             # +1 keep the direction, -1 turn it round
    step = voxel / 2
    along = np.arange(0.0, reach, step)[None, :]
    top = np.array(shape) - 1
    for start in range(0, len(points), chunk):
        sl = slice(start, start + chunk)
        p, n = points[sl], normals[sl]
        todo = np.arange(len(p))
        for c in range(k):
            if not len(todo):
                break
            key = keys[near[sl][todo, c]]
            sign = np.where(np.einsum("ij,ij->i", n[todo], key - p[todo]) >= 0, 1.0, -1.0)
            a = p[todo] + n[todo] * (sign * 0.07)[:, None]
            v = key - a
            length = np.linalg.norm(v, axis=1)
            unit = v / np.maximum(length, 1e-9)[:, None]
            samples = a[:, None, :] + along[:, :, None] * unit[:, None, :]
            idx = np.clip(np.floor((samples - origin) / voxel).astype(np.int64), 0, top)
            hit = grid[idx[..., 0], idx[..., 1], idx[..., 2]] & (along < (length - 0.3)[:, None])
            free = (hit.sum(axis=1) < 2) & (length < reach)
            side[start + todo[free]] = sign[free]
            todo = todo[~free]
        if len(todo):                                     # nothing reached: side with the nearest position
            key = keys[near[sl][todo, 0]]
            side[start + todo] = np.where(np.einsum("ij,ij->i", n[todo], key - p[todo]) >= 0, 1.0, -1.0)
    return normals * side[:, None]


def build_mesh(cloud: Cloud, path_xyz: np.ndarray, *, detail: float = 0.015,
               max_triangles: int = 300_000, close_gaps: float = 0.25, log=print) -> tuple[np.ndarray, np.ndarray]:
    """Points -> triangles. Returns (vertices Nx3 float32, triangles Mx3 int32).

    `detail` is the size of the smallest thing kept, in metres. Gaps in the scan up to
    twice `close_gaps` across (the top of a wardrobe, the floor under a table) are
    closed; larger unscanned areas stay open. The front of every triangle faces the
    room it was scanned from.
    """
    o3d = _o3d()
    from scipy.spatial import cKDTree

    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(cloud.xyz.astype(np.float64))
    pcd = pcd.voxel_down_sample(detail)
    pcd.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=detail * 5, max_nn=40))
    points = np.asarray(pcd.points)
    pcd.normals = o3d.utility.Vector3dVector(
        orient_normals(points, np.asarray(pcd.normals), path_xyz, cloud.xyz))
    log(f"  model: {len(points):,} points after thinning to {detail * 100:.1f} cm")

    extent = float((points.max(axis=0) - points.min(axis=0)).max())
    depth = int(np.clip(np.ceil(np.log2(extent * 1.1 / detail)), 7, 11))
    mesh, _ = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(pcd, depth=depth, scale=1.1)

    # Poisson closes every gap with an invented surface. Keep only what lies near real points.
    verts = np.asarray(mesh.vertices)
    gap, _ = cKDTree(points).query(verts, k=1, workers=-1)
    mesh.remove_vertices_by_mask(gap > max(close_gaps, detail * 3.0))
    # Of the invented surface that is left, keep only what faces up: the top of a wardrobe, the
    # floor under a table. Invented skins on the back of curtains and frames would float in the
    # dollhouse, so they go.
    verts, tris = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    gap, _ = cKDTree(points).query(verts, k=1, workers=-1)
    invented = (gap > detail * 3.0)[tris].any(axis=1)
    normal = np.cross(verts[tris[:, 1]] - verts[tris[:, 0]], verts[tris[:, 2]] - verts[tris[:, 0]])
    up = normal[:, 2] / np.maximum(np.linalg.norm(normal, axis=1), 1e-12)
    mesh.remove_triangles_by_mask(invented & (up < 0.5))
    mesh.remove_unreferenced_vertices()
    # ...and drop crumbs that are not attached to anything
    labels, counts, _ = mesh.cluster_connected_triangles()
    labels, counts = np.asarray(labels), np.asarray(counts)
    if len(counts):
        mesh.remove_triangles_by_mask(counts[labels] < max(60, 0.0005 * len(labels)))
        mesh.remove_unreferenced_vertices()
    # the scanner's few millimetres of noise show as ripples on flat walls: iron them out
    mesh = mesh.filter_smooth_taubin(number_of_iterations=10)
    full = len(mesh.triangles)
    if full > max_triangles:
        mesh = mesh.simplify_quadric_decimation(max_triangles)
    mesh.remove_degenerate_triangles()
    mesh.remove_unreferenced_vertices()
    log(f"  model: {len(mesh.triangles):,} triangles (from {full:,})")
    if not len(mesh.triangles):
        raise MeshError("No surface could be built from this point cloud.")
    return (np.asarray(mesh.vertices, np.float32).copy(), np.asarray(mesh.triangles, np.int32).copy())


# ------------------------------------------------------------------ 2. unwrap

def unwrap(vertices: np.ndarray, triangles: np.ndarray, *, size: int = 4096):
    """Lay the surface flat. Returns (vertices, triangles, uv) where uv is in 0..1.

    Vertices along a cut are doubled, so the returned arrays are a little longer.
    """
    try:
        import xatlas
    except ImportError as err:          # pragma: no cover
        raise MeshError("Wrapping the picture needs the xatlas package: pip install xatlas") from err
    atlas = xatlas.Atlas()
    atlas.add_mesh(vertices, triangles.astype(np.uint32))
    chart = xatlas.ChartOptions()
    chart.max_iterations = 1
    pack = xatlas.PackOptions()
    pack.resolution = size
    pack.padding = 3
    pack.bilinear = True
    pack.create_image = False
    atlas.generate(chart, pack)
    mapping, tri, uv = atlas[0]
    return vertices[mapping], tri.astype(np.int32), uv.astype(np.float32)


# ------------------------------------------------------------------ 3. depth

class Caster:
    """Shoots rays at the surface."""

    def __init__(self, vertices: np.ndarray, triangles: np.ndarray):
        o3d = _o3d()
        self._t = o3d.core.Tensor
        self.scene = o3d.t.geometry.RaycastingScene()
        self.scene.add_triangles(self._t(vertices.astype(np.float32)), self._t(triangles.astype(np.uint32)))

    def distance(self, origins: np.ndarray, directions: np.ndarray) -> np.ndarray:
        """Distance to the first surface along each ray (inf when nothing is hit)."""
        rays = np.concatenate([origins, directions], axis=-1).astype(np.float32)
        return self.scene.cast_rays(self._t(rays))["t_hit"].numpy()

    def blocked(self, a: np.ndarray, b: np.ndarray, margin: float = 0.05) -> np.ndarray:
        """For each pair of points: is there surface on the straight line between them?"""
        v = np.asarray(b, np.float32) - np.asarray(a, np.float32)
        length = np.linalg.norm(v, axis=-1)
        t = self.distance(a, v / np.maximum(length, 1e-9)[..., None])
        return t < length - margin


def photo_directions(width: int, heading_deg: float) -> np.ndarray:
    """World direction of every pixel of a 360 photo, shape (width / 2, width, 3)."""
    height = width // 2
    theta = (0.5 - (np.arange(width) + 0.5) / width) * 2 * np.pi + np.radians(heading_deg)
    phi = (0.5 - (np.arange(height) + 0.5) / height) * np.pi
    cp = np.cos(phi)[:, None]
    return np.stack([cp * np.cos(theta)[None, :], cp * np.sin(theta)[None, :],
                     np.repeat(np.sin(phi)[:, None], width, axis=1)], axis=-1).astype(np.float32)


def depth_from_mesh(caster: Caster, position, heading_deg: float, *, width: int = 1024,
                    max_range: float = 60.0) -> np.ndarray:
    """Distance picture of one photo, read off the surface. 0 where nothing was scanned."""
    dirs = photo_directions(width, heading_deg)
    origin = np.broadcast_to(np.asarray(position, np.float32), dirs.shape)
    t = caster.distance(origin, dirs)
    t[~np.isfinite(t) | (t > max_range)] = 0.0
    return t.astype(np.float32)


# ------------------------------------------------------------------ 4. picture

def _texel_map(uv: np.ndarray, triangles: np.ndarray, size: int) -> np.ndarray:
    """Which triangle covers each spot of the picture (-1 where none)."""
    img = Image.new("I", (size, size), 0)
    draw = ImageDraw.Draw(img)
    px = uv * size
    for i, tri in enumerate(triangles):
        draw.polygon([tuple(px[tri[0]]), tuple(px[tri[1]]), tuple(px[tri[2]])], fill=i + 1, outline=i + 1)
    return np.asarray(img, np.int64) - 1


def _sample_equirect(photo: np.ndarray, direction: np.ndarray, heading_deg: float) -> np.ndarray:
    """Colour a 360 photo shows in each world direction (bilinear)."""
    h, w = photo.shape[:2]
    theta = np.arctan2(direction[:, 1], direction[:, 0]) - np.radians(heading_deg)
    phi = np.arcsin(np.clip(direction[:, 2], -1, 1))
    x = ((0.5 - theta / (2 * np.pi)) % 1.0) * w - 0.5
    y = np.clip((0.5 - phi / np.pi) * h - 0.5, 0, h - 1)
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[:, None].astype(np.float32), (y - y0)[:, None].astype(np.float32)
    x1, y1 = (x0 + 1) % w, np.minimum(y0 + 1, h - 1)
    x0 %= w
    top = photo[y0, x0] * (1 - fx) + photo[y0, x1] * fx
    bottom = photo[y1, x0] * (1 - fx) + photo[y1, x1] * fx
    return top * (1 - fy) + bottom * fy


def bake_texture(vertices: np.ndarray, triangles: np.ndarray, uv: np.ndarray, panos: list[dict],
                 caster: Caster, *, size: int = 4096, cloud: Cloud | None = None,
                 reach: float = 9.0, blend: int = 3, log=print) -> Image.Image:
    """Paint the picture that wraps the surface.

    `panos` is a list of {"position", "heading", "path"}. Every spot takes its colour
    from the few photos that see it most directly and from nearest by; spots no photo
    sees take the colour of the nearest scanned point.
    """
    from scipy import ndimage
    from scipy.spatial import cKDTree

    face = _texel_map(uv, triangles, size)
    rows, cols = np.nonzero(face >= 0)
    tri = triangles[face[rows, cols]]
    # where on its triangle each spot lies -> where in the room
    p = np.stack([(cols + 0.5) / size, (rows + 0.5) / size], axis=1).astype(np.float32)
    a, b, c = uv[tri[:, 0]], uv[tri[:, 1]], uv[tri[:, 2]]
    v0, v1, v2 = b - a, c - a, p - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    den[np.abs(den) < 1e-12] = 1e-12
    wb = np.clip((v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den, 0, 1)
    wc = np.clip((v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den, 0, 1)
    wa = np.clip(1 - wb - wc, 0, 1)
    total = (wa + wb + wc)[:, None]
    A, B, C = vertices[tri[:, 0]], vertices[tri[:, 1]], vertices[tri[:, 2]]
    world = (A * wa[:, None] + B * wb[:, None] + C * wc[:, None]) / total
    normal = np.cross(B - A, C - A)
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    n = len(world)
    log(f"  model: painting {n:,} spots from {len(panos)} photos")

    positions = np.array([q["position"] for q in panos], np.float32)
    k = min(8, len(panos))
    dist, near = cKDTree(positions).query(world, k=k, workers=-1)
    dist, near = dist.reshape(n, k).astype(np.float32), near.reshape(n, k)
    weight = np.zeros((n, k), np.float32)
    lifted = world + normal * 0.02                       # start just off the surface
    for j in range(k):
        cam = positions[near[:, j]]
        to_cam = cam - world
        facing = np.einsum("ij,ij->i", normal, to_cam) / np.maximum(dist[:, j], 1e-6)
        ok = (facing > 0.12) & (dist[:, j] < reach)
        idx = np.flatnonzero(ok)
        if len(idx):
            hidden = caster.blocked(lifted[idx], cam[idx])
            ok[idx[hidden]] = False
        weight[:, j] = np.where(ok, facing / (0.35 + dist[:, j]) ** 2, 0)
    # keep the best few, and let the very best dominate so details stay sharp
    order = np.argsort(-weight, axis=1)[:, :blend]
    near = np.take_along_axis(near, order, axis=1)
    weight = np.take_along_axis(weight, order, axis=1)
    weight = weight ** 4
    seen = weight.sum(axis=1) > 0
    weight[seen] /= weight[seen].sum(axis=1, keepdims=True)

    colour = np.zeros((n, 3), np.float32)
    for i, q in enumerate(panos):
        uses = (near == i) & (weight > 0)
        idx = np.flatnonzero(uses.any(axis=1))
        if not len(idx):
            continue
        with Image.open(q["path"]) as im:
            photo = np.asarray(im.convert("RGB"), np.float32)
        d = world[idx] - positions[i]
        d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
        w = (weight[idx] * uses[idx]).sum(axis=1, keepdims=True)
        colour[idx] += _sample_equirect(photo, d, q["heading"]) * w
        del photo

    unseen = np.flatnonzero(~seen)
    if len(unseen):
        if cloud is not None and cloud.rgb is not None:
            _, nearest = cKDTree(cloud.xyz).query(world[unseen], k=1, workers=-1)
            colour[unseen] = cloud.rgb[nearest]
        else:
            colour[unseen] = 128
    log(f"  model: {100 * seen.mean():.1f}% of the surface is seen by a photo")

    picture = np.zeros((size, size, 3), np.uint8)
    picture[rows, cols] = np.clip(colour + 0.5, 0, 255).astype(np.uint8)
    # spread colour into the gaps between pieces, so no dark seams show
    empty = face < 0
    _, (ri, ci) = ndimage.distance_transform_edt(empty, return_indices=True)
    picture = picture[ri, ci]
    return Image.fromarray(picture, "RGB")


# ------------------------------------------------------------------ 5. files

def write_model(out_dir: str | Path, vertices: np.ndarray, triangles: np.ndarray, uv: np.ndarray,
                texture: Image.Image, *, quality: int = 88) -> dict:
    """Save the model for the viewer.

    `model.png` is not a picture to look at: it carries the numbers. One pixel is three
    bytes. First come the corners (x, y, z as 16-bit steps between the bounds: two pixels
    each), then where each corner sits in the wrapped picture (u, v as 16-bit: two pixels
    each, last two bytes unused), then the triangles (three pixels each, one corner number
    per pixel, low byte first).
    """
    out_dir = Path(out_dir)
    lo, hi = vertices.min(axis=0), vertices.max(axis=0)
    span = np.maximum(hi - lo, 1e-6)
    pos = np.round((vertices - lo) / span * 65535).astype("<u2")
    tex = np.zeros((len(uv), 3), "<u2")
    tex[:, :2] = np.round(np.clip(uv, 0, 1) * 65535)
    idx = triangles.astype("<u4").reshape(-1)
    corners = np.stack([idx & 255, (idx >> 8) & 255, (idx >> 16) & 255], axis=1).astype(np.uint8)
    data = np.concatenate([pos.view(np.uint8).reshape(-1), tex.view(np.uint8).reshape(-1), corners.reshape(-1)])
    width = 2048
    height = int(np.ceil(len(data) / 3 / width))
    padded = np.zeros(width * height * 3, np.uint8)
    padded[:len(data)] = data
    Image.fromarray(padded.reshape(height, width, 3), "RGB").save(out_dir / "model.png", optimize=True)
    texture.save(out_dir / "model.jpg", quality=quality, optimize=True)
    return {
        "file": "model.png", "texture": "model.jpg",
        "vertices": int(len(vertices)), "triangles": int(len(triangles)),
        "bounds": [[round(float(v), 4) for v in lo], [round(float(v), 4) for v in hi]],
        "width": width, "height": height, "textureSize": texture.size[0],
    }


def read_model(out_dir: str | Path, info: dict):
    """Read back what `write_model` wrote: (vertices, triangles, uv)."""
    raw = np.asarray(Image.open(Path(out_dir) / info["file"]).convert("RGB"), np.uint8).reshape(-1)
    n, m = info["vertices"], info["triangles"]
    lo, hi = np.array(info["bounds"][0]), np.array(info["bounds"][1])
    pos = raw[:n * 6].view("<u2").reshape(n, 3).astype(np.float32) / 65535 * (hi - lo) + lo
    tex = raw[n * 6:n * 12].view("<u2").reshape(n, 3)[:, :2].astype(np.float32) / 65535
    c = raw[n * 12:n * 12 + m * 9].reshape(-1, 3).astype(np.int64)
    tri = (c[:, 0] | (c[:, 1] << 8) | (c[:, 2] << 16)).reshape(m, 3)
    return pos.astype(np.float32), tri.astype(np.int32), tex


__all__ = ["MeshError", "build_mesh", "unwrap", "Caster", "depth_from_mesh", "bake_texture",
           "write_model", "read_model", "orient_normals", "photo_directions"]
