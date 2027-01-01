"""The depth picture each photo gets from the point cloud, and what the build writes around it."""
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from mantis_tour.build import build
from mantis_tour.depth import depth_from_cloud, open_view, read_depth_png, write_depth_png
from mantis_tour.simulate import simulate

ROOM = np.array([[0.0, 0.0, 0.0], [5.0, 4.0, 2.6]])     # one empty room, corner to corner


def room_cloud(step=0.012, noise=0.004, seed=3):
    """Points on the six inner faces of ROOM, as a scanner would leave them."""
    rng = np.random.default_rng(seed)
    lo, hi = ROOM
    parts = []
    for axis in range(3):
        u, v = [a for a in range(3) if a != axis]
        gu, gv = np.meshgrid(np.arange(lo[u], hi[u], step), np.arange(lo[v], hi[v], step))
        for value in (lo[axis], hi[axis]):
            face = np.empty((gu.size, 3))
            face[:, axis] = value
            face[:, u] = gu.ravel()
            face[:, v] = gv.ravel()
            parts.append(face)
    xyz = np.concatenate(parts)
    return (xyz + rng.normal(0, noise, xyz.shape)).astype(np.float32)


def true_room_depth(position, heading_deg, width):
    """Distance from `position` to the walls of ROOM for every pixel of an equirect picture."""
    height = width // 2
    theta = (0.5 - (np.arange(width) + 0.5) / width) * 2 * np.pi + np.radians(heading_deg)
    phi = (0.5 - (np.arange(height) + 0.5) / height) * np.pi
    d = np.stack([np.cos(phi)[:, None] * np.cos(theta)[None, :],
                  np.cos(phi)[:, None] * np.sin(theta)[None, :],
                  np.sin(phi)[:, None] * np.ones(width)[None, :]], axis=-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(d > 0, (ROOM[1] - position) / d, (ROOM[0] - position) / d)
    return t.min(axis=-1)


def test_depth_of_an_empty_room_matches_geometry():
    position, heading = np.array([1.8, 1.5, 1.5]), 35.0
    depth = depth_from_cloud(room_cloud(), position, heading, width=512, floor_z=0.0, ceiling_z=2.6)
    want = true_room_depth(position, heading, 512)
    error = np.abs(depth - want)
    assert depth.shape == (256, 512)
    assert np.median(error) < 0.01
    assert np.percentile(error, 95) < 0.05          # the largest errors sit in the room's corners


def test_depth_png_round_trip(tmp_path):
    depth = np.linspace(0.2, 30.0, 64 * 32, dtype=np.float32).reshape(32, 64)
    write_depth_png(tmp_path / "d.png", depth)
    back = read_depth_png(tmp_path / "d.png")
    assert np.abs(back - depth).max() <= 0.0011      # stored in steps of 2 mm


def test_open_view_faces_the_long_way():
    position = np.array([0.6, 2.0, 1.5])             # close to the x=0 wall, so +x is the open side
    depth = depth_from_cloud(room_cloud(step=0.02), position, 90.0, width=256, floor_z=0.0, ceiling_z=2.6)
    yaw = open_view(depth, 90.0)
    assert abs((yaw + 180) % 360 - 180) < 40


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> tuple[Path, dict]:
    job = tmp_path_factory.mktemp("job")
    simulate(job, pano_width=512, density=1200, quiet=True)
    (job / "annotations.json").write_text(json.dumps({"format": "mantis-notes", "version": 1, "notes": []}))
    out = tmp_path_factory.mktemp("tour")
    return out, build(job, out, model_triangles=30_000, texture_size=1024, log=lambda *_: None), job


def test_build_writes_depth_thumb_and_view(built):
    out, tour, _ = built
    assert tour["version"] == 4 and tour["ceilingZ"] > tour["floorZ"] + 2
    # the surface model and the picture wrapped around it
    assert tour["model"]["triangles"] > 5000
    assert (out / tour["model"]["file"]).exists() and Image.open(out / tour["model"]["texture"]).size == (1024, 1024)
    for pano in tour["panos"]:
        folder = out / "panos" / pano["id"]
        depth = read_depth_png(folder / pano["depth"]["file"], pano["depth"]["unit"])
        assert depth.shape == (pano["depth"]["height"], pano["depth"]["width"])
        assert 0.1 < depth.min() and depth.max() < 60
        # straight down is the floor, one camera height away
        assert abs(depth[-1].mean() - (pano["position"][2] - tour["floorZ"])) < 0.06
        assert Image.open(folder / pano["thumb"]).size == (480, 300)
        assert -180 <= pano["view"] <= 180


def test_build_writes_the_floor_colours(built):
    out, tour, _ = built
    plan = tour["floorplan"]
    floor = Image.open(out / plan["floor"])
    assert floor.mode == "RGBA" and floor.size == (plan["width"], plan["height"])
    alpha = np.asarray(floor)[..., 3]
    # the floor of the apartment is filled in, the outside of the building is left clear
    assert 0.3 < (alpha > 0).mean() < 0.98
    for pano in tour["panos"]:
        col = int((pano["position"][0] - plan["origin"][0]) / plan["metresPerPixel"])
        row = int((plan["origin"][1] - pano["position"][1]) / plan["metresPerPixel"])
        assert alpha[row, col] > 0


def test_rebuild_keeps_the_owners_notes(built):
    out, _, job = built
    assert json.loads((out / "annotations.json").read_text())["notes"] == []
    (out / "annotations.json").write_text(json.dumps({"format": "mantis-notes", "version": 1, "notes": [{"id": "kept"}]}))
    build(job, out, skip_tiles=True, model=False, log=lambda *_: None)
    assert json.loads((out / "annotations.json").read_text())["notes"] == [{"id": "kept"}]


def _room_cloud(rng, spacing=0.02):
    """Points on the inside of a 4 x 3 x 2.6 m room with a box standing on the floor."""
    def plane(u, v, fixed, axis):
        a, b = np.meshgrid(np.arange(*u, spacing), np.arange(*v, spacing))
        cols = {0: (np.full(a.size, fixed), a.ravel(), b.ravel()),
                1: (a.ravel(), np.full(a.size, fixed), b.ravel()),
                2: (a.ravel(), b.ravel(), np.full(a.size, fixed))}[axis]
        return np.stack(cols, axis=1)
    parts = [plane((0, 3), (0, 2.6), 0, 0), plane((0, 3), (0, 2.6), 4, 0),
             plane((0, 4), (0, 2.6), 0, 1), plane((0, 4), (0, 2.6), 3, 1),
             plane((0, 4), (0, 3), 0, 2), plane((0, 4), (0, 3), 2.6, 2),
             plane((1.0, 2.0), (0, 0.8), 3.0, 0), plane((3.0, 3.6), (1.0, 2.0), 0.8, 2)]   # a box: front and top
    xyz = np.concatenate(parts)
    return (xyz + rng.normal(0, 0.003, xyz.shape)).astype(np.float32)


def test_model_from_a_room(tmp_path):
    pytest = __import__("pytest")
    pytest.importorskip("open3d"); pytest.importorskip("scipy"); pytest.importorskip("xatlas")
    from mantis_tour import mesh as M
    from mantis_tour.cloud import Cloud
    rng = np.random.default_rng(3)
    cloud = Cloud(xyz=_room_cloud(rng), rgb=None)
    path = np.stack([np.linspace(0.8, 2.4, 30), np.full(30, 1.5), np.full(30, 1.4)], axis=1)
    verts, tris = M.build_mesh(cloud, path, detail=0.03, max_triangles=20000, log=lambda *_: None)
    caster = M.Caster(verts, tris)
    # from the middle of the room, every direction hits the model, at the right distance
    depth = M.depth_from_mesh(caster, [1.5, 1.5, 1.4], 0.0, width=256)
    assert (depth > 0).mean() > 0.995
    h, w = depth.shape
    assert abs(depth[h // 2, w // 2] - 2.5) < 0.03            # straight ahead (+x): the wall at x = 4
    assert abs(depth[h // 2, 0] - 1.5) < 0.03                 # straight behind: the wall at x = 0
    assert abs(depth[h - 1, w // 2] - 1.4) < 0.04             # straight down: the floor
    # every surface faces into the room
    dirs = M.photo_directions(256, 0.0)
    rays = np.concatenate([np.broadcast_to(np.float32([1.5, 1.5, 1.4]), dirs.shape), dirs], axis=-1)
    hit = caster.scene.cast_rays(caster._t(rays.astype(np.float32)))
    facing = (hit["primitive_normals"].numpy() * dirs).sum(axis=-1)
    assert (facing[np.isfinite(hit["t_hit"].numpy())] < 0).mean() > 0.995
    # the saved model reads back the same
    v2, t2, uv = M.unwrap(verts, tris, size=512)
    from PIL import Image
    info = M.write_model(tmp_path, v2, t2, uv, Image.new("RGB", (512, 512)))
    back = M.read_model(tmp_path, info)
    # the corners and triangles come back in another order, so compare the triangles themselves
    def sheet(v, t, w):
        return np.concatenate([v[t], w[t]], axis=2).reshape(len(t), 15)
    assert len(back[1]) == len(t2) and len(back[0]) == len(np.unique(t2))
    from scipy.spatial import cKDTree
    was, now = sheet(v2, t2, uv), sheet(*back)
    gap, which = cKDTree(was).query(now)
    assert gap.max() < 2e-3 and len(np.unique(which)) == len(t2)     # every triangle once, its corners in the same order
    # two spots in the room see each other; a spot behind the wall does not
    assert not caster.blocked(np.float32([[1, 1.5, 1.4]]), np.float32([[2.5, 1.5, 1.4]]))[0]
    assert caster.blocked(np.float32([[1, 1.5, 1.4]]), np.float32([[5.0, 1.5, 1.4]]))[0]


def test_reads_las(tmp_path):
    pytest = __import__("pytest")
    laspy = pytest.importorskip("laspy")
    from mantis_tour.cloud import read_cloud
    rng = np.random.default_rng(1)
    xyz = rng.uniform(-5, 5, (500, 3))
    las = laspy.LasData(laspy.LasHeader(point_format=2, version="1.2"))
    las.header.scales = [0.001] * 3
    las.x, las.y, las.z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    las.red = las.green = las.blue = np.full(500, 200 * 256, np.uint16)
    las.write(str(tmp_path / "cloud.las"))
    cloud = read_cloud(tmp_path / "cloud.las")
    assert np.abs(cloud.xyz - xyz).max() < 2e-3 and (cloud.rgb == 200).all()


def test_reads_pcd_and_e57(tmp_path):
    """The same small cloud, written as PCD and as E57, comes back with its points and colours."""
    from mantis_tour.cloud import read_cloud
    rng = np.random.default_rng(3)
    xyz = rng.uniform(-3, 3, (500, 3))
    rgb = rng.integers(0, 256, (500, 3), dtype=np.uint8)

    o3d = pytest.importorskip("open3d")
    pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(xyz))
    pc.colors = o3d.utility.Vector3dVector(rgb / 255.0)
    for name, kw in (("binary.pcd", {}), ("ascii.pcd", {"write_ascii": True}), ("packed.pcd", {"compressed": True})):
        o3d.io.write_point_cloud(str(tmp_path / name), pc, **kw)
        got = read_cloud(tmp_path / name)
        assert np.abs(got.xyz - xyz).max() < 1e-4 and np.abs(got.rgb.astype(int) - rgb).max() <= 1

    pye57 = pytest.importorskip("pye57")
    e57 = pye57.E57(str(tmp_path / "cloud.e57"), mode="w")
    e57.write_scan_raw({"cartesianX": xyz[:, 0], "cartesianY": xyz[:, 1], "cartesianZ": xyz[:, 2],
                        "colorRed": rgb[:, 0], "colorGreen": rgb[:, 1], "colorBlue": rgb[:, 2]})
    e57.close()
    got = read_cloud(tmp_path / "cloud.e57")
    assert len(got) == 500 and np.abs(got.xyz - xyz).max() < 1e-4 and np.abs(got.rgb.astype(int) - rgb).max() == 0


def test_viewer_unpacks_the_same_model(tmp_path):
    """The browser's own unpacking code, run in Node, must give exactly what Python reads back."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    if not shutil.which("node"):
        pytest.skip("needs Node")
    from mantis_tour.mesh import read_model, write_model
    rng = np.random.default_rng(3)
    n = 60                                              # a bumpy sheet, and a second piece away from it
    gx, gy = np.meshgrid(np.arange(n), np.arange(n))
    v = np.stack([gx * 0.1, gy * 0.1, rng.normal(0, 0.02, gx.shape)], -1).reshape(-1, 3)
    q = (gy[:-1, :-1] * n + gx[:-1, :-1]).ravel()
    t = np.concatenate([np.stack([q, q + 1, q + n], 1), np.stack([q + 1, q + n + 1, q + n], 1)])
    v, t = np.concatenate([v, v + [0, 0, 2.5]]), np.concatenate([t, t[::-1] + n * n])
    uv = rng.random((len(v), 2))
    info = write_model(tmp_path, v, t, uv, Image.new("RGB", (64, 64)))
    (tmp_path / "info.json").write_text(json.dumps(info))
    code = Path(__file__).resolve().parents[2] / "viewer" / "src" / "unpack.js"
    shutil.copy(code, tmp_path / "unpack.mjs")
    (tmp_path / "run.mjs").write_text("""
import fs from 'fs'; import { unpackModel } from './unpack.mjs';
const raw = fs.readFileSync('model.bin'), info = JSON.parse(fs.readFileSync('info.json'));
const m = await unpackModel(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length), info);
fs.writeFileSync('p', m.position); fs.writeFileSync('u', m.uv); fs.writeFileSync('i', m.index);
""")
    subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, timeout=60)
    want_v, want_t, want_uv = read_model(tmp_path, info)
    assert (np.fromfile(tmp_path / "i", "<u4").reshape(-1, 3) == want_t).all()
    assert np.abs(np.fromfile(tmp_path / "p", "<f4").reshape(-1, 3) - want_v).max() < 1e-5
    assert np.abs(np.fromfile(tmp_path / "u", "<f4").reshape(-1, 2) - want_uv).max() < 1e-6
    a, b = np.sort(want_v[want_t].reshape(-1, 9).round(2), 0), np.sort(v[t].reshape(-1, 9).round(2), 0)
    assert np.abs(a - b).max() < 0.011


def test_viewer_reads_the_same_distances(tmp_path):
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("needs Node")
    rng = np.random.default_rng(1)
    depth = (np.cumsum(rng.normal(0, 0.02, (128, 256)), axis=1) % 9 + 0.3).astype(np.float32)
    depth[10:20, 30:60] = 0
    info = write_depth_png(tmp_path / "d.png", depth)
    shutil.copy(Path(__file__).resolve().parents[2] / "viewer" / "src" / "unpack.js", tmp_path / "unpack.mjs")
    (tmp_path / "run.mjs").write_text(f"""
import fs from 'fs'; import {{ unpackDepth }} from './unpack.mjs';
const raw = fs.readFileSync('d.png');
const d = await unpackDepth(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length), {info['unit']});
fs.writeFileSync('d', d.data);
""")
    subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, timeout=60)
    got = np.fromfile(tmp_path / "d", "<f4").reshape(128, 256)
    assert np.abs(got - read_depth_png(tmp_path / "d.png")).max() < 1e-5 and (got[10:20, 30:60] == 0).all()
