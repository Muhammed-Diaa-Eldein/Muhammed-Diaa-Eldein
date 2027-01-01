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

import gzip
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

UV_STEPS = 8191          # places on the wrapped picture: half a pixel apart for a 4096 picture
MODEL_STEPS = 8191       # corner positions are rounded to the longest side / 8191: 1.2 mm in a 10 m flat


def _walk_order(triangles: np.ndarray) -> list[int]:
    """Triangles in an order where each one usually touches the one before, so numbers repeat and pack small."""
    tris = triangles.tolist()
    near = [[-1, -1, -1] for _ in tris]
    open_edge: dict[tuple[int, int], tuple[int, int]] = {}
    for i, (a, b, c) in enumerate(tris):
        for k, (x, y) in enumerate(((a, b), (b, c), (c, a))):
            key = (x, y) if x < y else (y, x)
            other = open_edge.pop(key, None)
            if other is None:
                open_edge[key] = (i, k)
            else:
                near[i][k] = other[0]
                near[other[0]][other[1]] = i
    done, order = bytearray(len(tris)), []
    for first in range(len(tris)):
        stack = [first]
        while stack:
            i = stack.pop()
            while i >= 0 and not done[i]:
                done[i] = 1
                order.append(i)
                free = [j for j in near[i] if j >= 0 and not done[j]]
                if not free:
                    break
                # go first where few ways are left, which keeps the finished area compact
                free.sort(key=lambda j: sum(1 for q in near[j] if q >= 0 and not done[q]))
                i = free[0]
                stack.extend(free[1:])
    return order


def _planes(values: np.ndarray) -> bytes:
    """Small signed steps as bytes: all low bytes, then all high bytes (nearly all zero)."""
    v = values.astype(np.int32)
    two = (((v << 1) ^ (v >> 31)) & 0xFFFF).astype("<u2").view(np.uint8).reshape(-1, 2)
    return two[:, 0].tobytes() + two[:, 1].tobytes()


def write_model(out_dir: str | Path, vertices: np.ndarray, triangles: np.ndarray, uv: np.ndarray,
                texture: Image.Image, *, quality: int = 84) -> dict:
    """Save the model for the viewer: `model.bin` (the shape) and `model.webp` (the picture on it).

    `model.bin` is gzip. Inside: for every corner its x, y, z, u, v as a small step from where the
    triangles before it suggest it should be, then three corner numbers per triangle, counted back
    from the newest corner. docs/formats.md has the exact layout; the viewer unpacks it in
    `viewer/src/unpack.js`.
    """
    out_dir = Path(out_dir)
    lo, hi = vertices.min(axis=0), vertices.max(axis=0)
    step = max(float((hi - lo).max()), 1e-6) / MODEL_STEPS
    pos = np.round((vertices - lo) / step).astype(int).tolist()
    tex = np.round(np.clip(uv, 0, 1) * UV_STEPS).astype(int).tolist()
    tris = triangles.tolist()
    number = [-1] * len(vertices)                       # the new number of each corner, in order of first use
    steps: list[list[int]] = [[], [], [], [], []]
    back: list[int] = []
    count, before, last = 0, None, -1
    for i in _walk_order(triangles):
        tri = tris[i]
        for x in tri:
            if number[x] >= 0:
                back.append(count - number[x])
                continue
            known = [y for y in tri if number[y] >= 0]
            if len(known) == 2 and before is not None and known[0] in before and known[1] in before:
                # the corner that completes a parallelogram with the triangle before
                a, b = known
                c = next(y for y in before if y != a and y != b)
                guess = [pos[a][k] + pos[b][k] - pos[c][k] for k in range(3)] + \
                        [tex[a][k] + tex[b][k] - tex[c][k] for k in range(2)]
            elif known:
                guess = pos[known[-1]] + tex[known[-1]]
            elif last >= 0:
                guess = pos[last] + tex[last]
            else:
                guess = [0] * 5
            for k, v in enumerate(pos[x] + tex[x]):
                steps[k].append(v - guess[k])
            back.append(0)
            number[x] = count
            count += 1
            last = x
        before = tri
    counted = np.array(back, "<u4").view(np.uint8).reshape(-1, 4)
    data = b"".join([_planes(np.array(s, np.int32)) for s in steps] + [counted[:, k].tobytes() for k in range(3)])
    (out_dir / "model.bin").write_bytes(gzip.compress(data, 9, mtime=0))
    texture.save(out_dir / "model.webp", "WEBP", quality=quality, method=5)
    return {
        "file": "model.bin", "texture": "model.webp",
        "vertices": count, "triangles": len(tris),
        "bounds": [[round(float(v), 4) for v in lo], [round(float(v), 4) for v in hi]],
        "origin": [round(float(v), 7) for v in lo], "step": step, "uvSteps": UV_STEPS, "textureSize": texture.size[0],
    }


def read_model(out_dir: str | Path, info: dict):
    """Read back what `write_model` wrote: (vertices, triangles, uv)."""
    data = np.frombuffer(gzip.decompress((Path(out_dir) / info["file"]).read_bytes()), np.uint8)
    n, m = info["vertices"], info["triangles"]
    steps = []
    for k in range(5):
        part = data[k * 2 * n:(k + 1) * 2 * n]
        v = part[:n].astype(np.int32) | (part[n:].astype(np.int32) << 8)
        steps.append(((v >> 1) ^ -(v & 1)).tolist())
    planes = data[10 * n:].reshape(3, 3 * m).astype(np.int64)
    back = (planes[0] | (planes[1] << 8) | (planes[2] << 16)).tolist()
    corner: list[list[int]] = []
    tris: list[list[int]] = []
    before: list[int] | None = None
    for i in range(m):
        raw = back[i * 3:i * 3 + 3]
        tri = [-1, -1, -1]
        # which of the three are already known has to be settled first: the guess uses all of them
        ahead = len(corner)
        for k, b in enumerate(raw):
            if b:
                tri[k] = ahead - b
            else:
                ahead += 1
        for k, b in enumerate(raw):
            if b:
                continue
            x = len(corner)
            known = [y for y in tri if 0 <= y < x]
            if len(known) == 2 and before is not None and known[0] in before and known[1] in before:
                a, c = known
                o = next(y for y in before if y != a and y != c)
                guess = [corner[a][j] + corner[c][j] - corner[o][j] for j in range(5)]
            elif known:
                guess = corner[known[-1]]
            elif x:
                guess = corner[x - 1]
            else:
                guess = [0] * 5
            corner.append([guess[j] + steps[j][x] for j in range(5)])
            tri[k] = x
        tris.append(tri)
        before = tri
    values = np.array(corner, np.float64)
    pos = values[:, :3] * info["step"] + np.array(info["origin"])
    return pos.astype(np.float32), np.array(tris, np.int32), (values[:, 3:] / info["uvSteps"]).astype(np.float32)


__all__ = ["MeshError", "build_mesh", "unwrap", "Caster", "depth_from_mesh", "bake_texture",
           "write_model", "read_model", "orient_normals", "photo_directions"]
