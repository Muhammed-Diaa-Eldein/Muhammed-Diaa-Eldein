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
    assert np.abs(back - depth).max() <= 0.0006      # stored in whole millimetres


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
    return out, build(job, out, log=lambda *_: None), job


def test_build_writes_depth_thumb_and_view(built):
    out, tour, _ = built
    assert tour["version"] == 2 and tour["ceilingZ"] > tour["floorZ"] + 2
    for pano in tour["panos"]:
        folder = out / "panos" / pano["id"]
        depth = read_depth_png(folder / pano["depth"]["file"])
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
    build(job, out, skip_tiles=True, log=lambda *_: None)
    assert json.loads((out / "annotations.json").read_text())["notes"] == [{"id": "kept"}]
