"""End-to-end check on a simulated scan, where the true answer is known."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from mantis_tour.build import BuildError, build
from mantis_tour.cloud import Cloud, Occupancy, floor_height, read_ply, thin, write_ply
from mantis_tour.photos import MatchError, list_photos, match_by_order, match_by_time
from mantis_tour.simulate import simulate
from mantis_tour.stops import find_stops
from mantis_tour.tiles import direction_to_equirect, face_direction, make_tiles
from mantis_tour.trajectory import TrajectoryError, read_tum


@pytest.fixture(scope="session")
def job(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("job")
    simulate(folder, pano_width=512, density=1200, quiet=True)
    return folder


@pytest.fixture(scope="session")
def truth(job) -> dict:
    return json.loads((job / "truth.json").read_text())


def _check(tour: dict, truth: dict, pos_tol=0.02, heading_tol=0.5):
    by_file = {p["source"]: p for p in tour["panos"]}
    ids = {p["source"]: p["id"] for p in tour["panos"]}
    assert len(by_file) == len(truth["photos"])
    for want in truth["photos"]:
        got = by_file[want["file"]]
        assert np.linalg.norm(np.array(got["position"]) - np.array(want["position"])) < pos_tol
        assert abs((got["heading"] - want["heading"] + 180) % 360 - 180) < heading_tol
        assert sorted(got["links"]) == sorted(ids[f] for f in want["links"])


def test_stops_found(job, truth):
    stops = find_stops(read_tum(job / "trajectory.txt"))
    assert len(stops) == len(truth["photos"])       # start-up pause and pass-throughs are not stops
    for s, want in zip(stops, truth["photos"]):
        assert want["stop"][0] - 1.5 <= s.t0 and s.t1 <= want["stop"][1] + 1.5
        assert s.spread < 0.01


@pytest.mark.parametrize("mode", ["time", "order", "marks"])
def test_build_matches_truth(job, truth, tmp_path, mode):
    tour = build(job, tmp_path / "tour", match=mode, skip_tiles=True, model=False, log=lambda *_: None)
    _check(tour, truth)
    assert tour["build"]["matchedBy"] == mode
    assert abs(tour["floorZ"]) < 0.03
    assert (tmp_path / "tour" / "floorplan.png").exists()
    assert tour["cloud"] is None and not (tmp_path / "tour" / "cloud.bin").exists()


def test_thinned_cloud_is_written_on_request(job, tmp_path):
    tour = build(job, tmp_path / "tour", skip_tiles=True, model=False, viewer_points=50_000, log=lambda *_: None)
    assert 0 < tour["cloud"]["count"] <= 50_000
    assert (tmp_path / "tour" / "cloud.bin").stat().st_size == tour["cloud"]["count"] * 15


def test_clock_offset_recovered(job, truth):
    stops = find_stops(read_tum(job / "trajectory.txt"))
    photos = list_photos(job / "photos")
    report = match_by_time(photos, stops)
    assert abs(report.clock_offset - truth["clock_offset"]) < 3.0
    assert all(p.stop is not None for p in photos)


def test_order_refuses_wrong_count(job):
    stops = find_stops(read_tum(job / "trajectory.txt"))
    photos = list_photos(job / "photos")[:-1]
    with pytest.raises(MatchError, match="one photo per stop"):
        match_by_order(photos, stops)


def test_time_matching_survives_a_missing_photo(job, truth):
    stops = find_stops(read_tum(job / "trajectory.txt"))
    photos = list_photos(job / "photos")
    del photos[3]
    report = match_by_time(photos, stops)
    assert report.unused_stops == [3]
    assert [p.stop.index for p in photos] == [0, 1, 2, 4, 5, 6, 7]


def test_build_without_cloud_still_links(job, tmp_path):
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "photos").symlink_to(job / "photos")
    (bare / "trajectory.txt").write_bytes((job / "trajectory.txt").read_bytes())
    (bare / "rig.json").write_bytes((job / "rig.json").read_bytes())
    tour = build(bare, tmp_path / "tour", skip_tiles=True, model=False, log=lambda *_: None)
    assert tour["cloud"] is None and tour["floorplan"] is None
    assert all(p["links"] for p in tour["panos"])


def test_missing_path_is_explained(tmp_path):
    (tmp_path / "photos").mkdir()
    with pytest.raises(BuildError, match="trajectory.txt"):
        build(tmp_path, tmp_path / "out", log=lambda *_: None)


def test_bad_path_file_is_explained(tmp_path):
    f = tmp_path / "trajectory.txt"
    f.write_text("1.0 0 0 0 0 0 0 1\n2.0 0 0 0\n")
    with pytest.raises(TrajectoryError, match="line 2"):
        read_tum(f)


def test_path_reader_accepts_commas_and_header(tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("time,x,y,z,qx,qy,qz,qw\n2.0,1,2,3,0,0,0,2\n1.0,0,0,0,0,0,0,1\n")
    traj = read_tum(f)
    assert list(traj.t) == [1.0, 2.0]
    assert np.allclose(traj.quat[1], [0, 0, 0, 1])       # normalised


def test_ply_round_trip_and_thin(tmp_path):
    rng = np.random.default_rng(0)
    cloud = Cloud(xyz=rng.uniform(0, 1, (5000, 3)).astype(np.float32),
                  rgb=rng.integers(0, 255, (5000, 3), dtype=np.uint8))
    write_ply(tmp_path / "c.ply", cloud)
    back = read_ply(tmp_path / "c.ply")
    assert np.array_equal(back.xyz, cloud.xyz) and np.array_equal(back.rgb, cloud.rgb)
    small = thin(cloud, 0.25)
    assert len(small) <= 5 ** 3 and len(small) > 30


def test_occupancy_sees_a_wall():
    ys, zs = np.meshgrid(np.arange(-1, 1, 0.02), np.arange(0, 2, 0.02))
    wall = np.column_stack([np.full(ys.size, 2.0), ys.ravel(), zs.ravel()]).astype(np.float32)
    occ = Occupancy(Cloud(xyz=wall), voxel=0.05)
    assert occ.blocked([0, 0, 1], [4, 0, 1])
    assert not occ.blocked([0, 0, 1], [1.5, 0, 1])
    assert not occ.blocked([0, 3, 1], [4, 3, 1])           # passes beside the wall


def test_floor_height_ignores_stray_points_below():
    rng = np.random.default_rng(1)
    floor = np.column_stack([rng.uniform(0, 4, (20000, 2)), rng.normal(0.5, 0.005, 20000)])
    ceiling = np.column_stack([rng.uniform(0, 4, (20000, 2)), rng.normal(3.2, 0.005, 20000)])
    stray = np.column_stack([rng.uniform(0, 4, (40, 2)), rng.uniform(-3, 0, 40)])
    z = floor_height(Cloud(xyz=np.vstack([floor, ceiling, stray]).astype(np.float32)))
    assert abs(z - 0.5) < 0.03


def test_tiles_put_each_direction_on_the_right_face(tmp_path):
    # a photo whose colour encodes the viewing direction: red = heading, green = height
    w, h = 1024, 512
    xs = (np.arange(w) + 0.5) / w
    ys = (np.arange(h) + 0.5) / h
    img = np.zeros((h, w, 3), np.uint8)
    img[..., 0] = (xs * 255)[None, :]
    img[..., 1] = (ys * 255)[:, None]
    Image.fromarray(img).save(tmp_path / "p.png")
    info = make_tiles(tmp_path / "p.png", tmp_path / "tiles", levels=[256], fmt="jpg")
    assert info["levels"] == [{"faceSize": 256, "tiles": 1}]

    def centre(face):
        with Image.open(tmp_path / "tiles" / "l256" / f"{face}_0_0.jpg") as im:
            return np.asarray(im)[128, 128].astype(int)

    assert abs(centre("f")[0] - 127) < 6 and abs(centre("f")[1] - 127) < 6   # photo centre
    assert abs(centre("l")[0] - 64) < 6      # left of centre is a quarter of the way in
    assert abs(centre("r")[0] - 191) < 6
    assert centre("u")[1] < 8                # top row of the photo
    assert centre("d")[1] > 247


def test_face_table_is_consistent():
    a = np.array([0.0])
    for face, want in {"f": (1, 0, 0), "r": (0, -1, 0), "b": (-1, 0, 0), "l": (0, 1, 0),
                       "u": (0, 0, 1), "d": (0, 0, -1)}.items():
        got = [float(v[0]) for v in face_direction(face, a, a)]
        assert got == [float(v) for v in want]
    px, py = direction_to_equirect(np.array([1.0]), np.array([0.0]), np.array([0.0]), 1000, 500)
    assert abs(px[0] - 499.5) < 1e-6 and abs(py[0] - 249.5) < 1e-6


def test_jobs_folder_is_built_by_client_and_apartment(job, tmp_path):
    from mantis_tour.jobs import build_all

    target = tmp_path / "jobs" / "Client A" / "Flat 12"
    target.mkdir(parents=True)
    for name in ("trajectory.txt", "rig.json", "marks.txt"):
        (target / name).write_bytes((job / name).read_bytes())
    (target / "photos").symlink_to(job / "photos")
    broken = tmp_path / "jobs" / "Client B" / "Villa"
    (broken / "photos").mkdir(parents=True)

    quiet = lambda *_: None
    results = build_all(tmp_path / "jobs", tmp_path / "tours", log=quiet, model=False)
    assert [r["status"] for r in results] == ["built", "failed"]
    index = json.loads((tmp_path / "tours" / "index.json").read_text())
    assert index == [{"client": "Client A", "title": "Flat 12", "path": "Client A/Flat 12/",
                      "photos": 8, "built": index[0]["built"], "cover": index[0]["cover"]}]
    assert index[0]["cover"].endswith("thumb.jpg")
    again = build_all(tmp_path / "jobs", tmp_path / "tours", log=quiet, model=False)
    assert again[0]["status"] == "up to date"
