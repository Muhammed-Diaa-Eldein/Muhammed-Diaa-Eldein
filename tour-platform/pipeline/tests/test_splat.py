"""Checks on the splat dataset: are the cameras it writes really where the pictures were taken?

Nothing here needs a graphics card. The idea of every test is the same: put things at
known places in the world, make 360 pictures of them with a small renderer written in
this file (it shares no code with mantis_tour.splat), run `prepare`, then read the
files it wrote with a reader also written here, project the known places through the
written cameras, and look whether they land on the right pixels.
"""

import csv
import gzip
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter
from scipy.spatial.transform import Rotation, Slerp

from mantis_tour import splat as S
from mantis_tour.cloud import Cloud, read_cloud, thin, write_ply
from mantis_tour.rig import Rig
from mantis_tour.tiles import direction_to_equirect as tiles_direction_to_equirect
from mantis_tour.trajectory import Trajectory, quat_to_matrix, write_tum

SAMPLE_JOB = Path(os.environ.get("MANTIS_SAMPLE_JOB", "/tmp/claude-0/s/050702907810/scratchpad/apt2"))
QUIET = lambda *a, **k: None    # noqa: E731


# ---------------------------------------------------------------- test's own tools

def tiny_equirect(points, colours, centre, world_from_photo, width, radius_deg=1.3):
    """A 360 picture of coloured dots: each point becomes a disc `radius_deg` across.

    Written from the definition in docs/formats.md, not from the pipeline's code:
    photo frame x forward, y left, z up; column = (0.5 - theta / 2pi) * W; row = (0.5 - phi / pi) * H.
    """
    height = width // 2
    cols = np.arange(width) + 0.5
    rows = np.arange(height) + 0.5
    theta = (0.5 - cols / width) * 2 * np.pi            # angle to the left of the picture's centre
    phi = (0.5 - rows / height) * np.pi                 # angle above the horizon
    ray = np.empty((height, width, 3))
    ray[..., 0] = np.cos(phi)[:, None] * np.cos(theta)[None, :]
    ray[..., 1] = np.cos(phi)[:, None] * np.sin(theta)[None, :]
    ray[..., 2] = np.sin(phi)[:, None]
    img = np.full((height, width, 3), 12, np.uint8)
    for p, c in zip(points, colours):
        d = world_from_photo.T @ (np.asarray(p, float) - centre)     # the point in the photo's frame
        d /= np.linalg.norm(d)
        img[ray @ d > math.cos(math.radians(radius_deg))] = c
    return img


def read_colmap_text(folder):
    """cameras.txt and images.txt -> (width, height, fx, fy, cx, cy), {name: (R, t)}."""
    cam = [l.split() for l in (folder / "cameras.txt").read_text().splitlines() if l and not l.startswith("#")]
    assert len(cam) == 1 and cam[0][1] == "PINHOLE"
    intr = (int(cam[0][2]), int(cam[0][3])) + tuple(float(v) for v in cam[0][4:8])
    lines = [l for l in (folder / "images.txt").read_text().splitlines() if not l.startswith("#")]
    poses = {}
    for head in lines[0::2]:                    # every second line is the picture's 2D points
        f = head.split()
        qw, qx, qy, qz = (float(v) for v in f[1:5])
        r = Rotation.from_quat([qx, qy, qz, qw]).as_matrix()         # scipy wants x y z w
        poses[f[9]] = (r, np.array([float(v) for v in f[5:8]]), int(f[0]))
    return intr, poses


def read_colmap_points_text(folder):
    rows = [l.split() for l in (folder / "points3D.txt").read_text().splitlines() if l and not l.startswith("#")]
    xyz = np.array([[float(v) for v in r[1:4]] for r in rows])
    rgb = np.array([[int(v) for v in r[4:7]] for r in rows])
    tracks = {int(r[0]): [(int(a), int(b)) for a, b in zip(r[8::2], r[9::2])] for r in rows}
    return xyz, rgb, tracks


def project_colmap(point, r, t, intr):
    """World point -> pixel, the COLMAP way: camera looks along +z, x right, y down."""
    _, _, fx, fy, cx, cy = intr
    c = r @ point + t
    if c[2] <= 1e-6:
        return None
    return np.array([fx * c[0] / c[2] + cx, fy * c[1] / c[2] + cy])


def project_nerfstudio(point, c2w, meta):
    """World point -> pixel from transforms.json: camera looks along -z, x right, y up."""
    c = np.linalg.inv(c2w) @ np.append(point, 1.0)
    if -c[2] <= 1e-6:
        return None
    return np.array([meta["fl_x"] * c[0] / -c[2] + meta["cx"], meta["fl_y"] * -c[1] / -c[2] + meta["cy"]])


def blob_centre(img, colour, tol=45):
    """Centre of the largest patch of pixels that have (about) this colour, or None when there is none.

    The largest patch, because where two other dots overlap their colours mix along the
    seam, and a few seam pixels can happen to have this colour.
    """
    from scipy import ndimage
    close = np.abs(img.astype(np.int32) - np.asarray(colour, np.int32)).sum(axis=-1) < tol
    labels, count = ndimage.label(close)
    if not count:
        return None
    sizes = np.bincount(labels.reshape(-1))[1:]
    if sizes.max() < 6:
        return None
    rows, cols = np.nonzero(labels == 1 + int(np.argmax(sizes)))
    return np.array([cols.mean() + 0.5, rows.mean() + 0.5]), int(sizes.max())


def bright_colours(n, rng):
    """Strong colours that stay apart after JPEG.

    Every colour has one channel at full strength. The soft edge of a dot is its colour
    mixed with the dark background, so it is dimmer in every channel and cannot be taken
    for another dot's colour.
    """
    levels = [20, 100, 180, 250]
    grid = [(r, g, b) for r in levels for g in levels for b in levels if max(r, g, b) == 250]
    assert n <= len(grid)
    return np.array([grid[k] for k in rng.permutation(len(grid))[:n]], np.uint8)


def moving_rig(n_samples=80, rate=10.0, t0=5000.0):
    """A scanner path that walks, turns, and tips: 3D rotation, not only heading."""
    t = t0 + np.arange(n_samples) / rate
    s = (t - t0) / (n_samples / rate)
    xyz = np.column_stack([1.0 + 2.4 * s, 0.5 + 0.6 * np.sin(2.0 * s), 1.30 + 0.05 * np.sin(5 * s)])
    yaw = 20.0 + 110.0 * s
    pitch = 14.0 * np.sin(3.0 * s)
    roll = -11.0 * np.cos(2.0 * s)
    rot = Rotation.from_euler("ZYX", np.column_stack([yaw, pitch, roll]), degrees=True)
    return Trajectory(t=t, xyz=xyz, quat=rot.as_quat()), rot


def truth_pose(traj, rot, when, rig_json):
    """Camera centre and photo-to-world matrix at a time, worked out with scipy only."""
    position = np.array([np.interp(when, traj.t, traj.xyz[:, k]) for k in range(3)])
    world_from_scanner = Slerp(traj.t, rot)([when])[0].as_matrix()
    scanner_from_photo = (Rotation.from_euler("z", rig_json["camera_yaw_deg"], degrees=True)
                          * Rotation.from_euler("y", -rig_json.get("camera_pitch_deg", 0.0), degrees=True)
                          * Rotation.from_euler("x", rig_json.get("camera_roll_deg", 0.0), degrees=True)).as_matrix()
    centre = position + world_from_scanner @ np.array(rig_json["camera_offset"])
    return centre, world_from_scanner @ scanner_from_photo


RIG = {"name": "test rig", "camera_offset": [0.06, -0.04, 0.17], "camera_yaw_deg": 90.0,
       "camera_pitch_deg": 6.0, "camera_roll_deg": -4.0}


def scene(rng, n=36):
    """Coloured points scattered on a big shell around the path."""
    d = rng.normal(size=(n, 3))
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    return np.array([2.2, 0.8, 1.3]) + d * rng.uniform(3.5, 6.0, size=(n, 1)), bright_colours(n, rng)


def check_dataset(dataset, points, colours, *, min_hits, max_px=1.5):
    """Project every point through every written camera; compare with where its dot is in the picture."""
    intr, poses = read_colmap_text(dataset / "sparse" / "0")
    meta = json.loads((dataset / "transforms.json").read_text())
    frames = {Path(f["file_path"]).name: np.array(f["transform_matrix"]) for f in meta["frames"]}
    assert set(frames) == set(poses) == {p.name for p in (dataset / "images").iterdir()}
    size = intr[0]
    errors, ns_gap = [], []
    for name, (r, t, _) in sorted(poses.items()):
        img = np.asarray(Image.open(dataset / "images" / name).convert("RGB"))
        assert img.shape == (size, size, 3)
        where = [project_colmap(p, r, t, intr) for p in points]
        for p, c, uv in zip(points, colours, where):
            if uv is None or not (8 < uv[0] < size - 8 and 8 < uv[1] < size - 8):
                continue
            if sum(1 for other in where if other is not None and np.linalg.norm(other - uv) < 14) > 1:
                continue                # two dots on top of each other: the centre of neither can be read
            found = blob_centre(img, c)
            assert found is not None, f"{name}: the dot of colour {c} should be at {uv} but is not in the picture"
            errors.append(float(np.linalg.norm(found[0] - uv)))
            ns = project_nerfstudio(p, frames[name], meta)
            ns_gap.append(float(np.linalg.norm(ns - uv)))
    errors = np.array(errors)
    assert len(errors) >= min_hits, f"only {len(errors)} dots were checked"
    assert errors.max() < max_px, f"worst dot is {errors.max():.2f} px off"
    assert np.median(errors) < 0.6
    assert max(ns_gap) < 1e-6           # transforms.json says the same thing as the COLMAP files
    return errors


# ---------------------------------------------------------------------- small parts

def test_equirect_table_is_the_viewers_table():
    rng = np.random.default_rng(0)
    d = rng.normal(size=(500, 3))
    px, py = S.direction_to_equirect(d, 4096, 2048)
    qx, qy = tiles_direction_to_equirect(d[:, 0], d[:, 1], d[:, 2], 4096, 2048)
    assert np.allclose(px, qx) and np.allclose(py, qy)
    # and the centre of the picture is straight ahead, left is to the left, up is up
    assert np.allclose(S.direction_to_equirect(np.array([1.0, 0, 0]), 400, 200), (199.5, 99.5))
    assert S.direction_to_equirect(np.array([1.0, 0.2, 0]), 400, 200)[0] < 199.5
    assert S.direction_to_equirect(np.array([1.0, 0, 0.2]), 400, 200)[1] < 99.5


def test_view_axes():
    for view in S.default_views(8, up=True, down=True):
        r = view.rotation()
        assert np.allclose(r.T @ r, np.eye(3), atol=1e-12) and np.isclose(np.linalg.det(r), 1.0)
    ahead = S.View(0.0).rotation()
    assert np.allclose(ahead[:, 0], [0, -1, 0])      # picture-right is the photo's right (-y)
    assert np.allclose(ahead[:, 1], [0, 0, -1])      # picture-down is down
    assert np.allclose(ahead[:, 2], [1, 0, 0])       # the view looks along the photo's forward
    assert np.allclose(S.View(90.0).rotation()[:, 2], [0, 1, 0])      # yaw 90 looks left
    assert np.allclose(S.View(0.0, 90.0).rotation()[:, 2], [0, 0, 1])


def test_quaternions_and_interpolation_match_scipy():
    rot = Rotation.random(300, random_state=3)
    q = S.matrix_to_quat(rot.as_matrix())
    want = rot.as_quat()
    want[want[:, 3] < 0] *= -1
    assert np.allclose(q, want, atol=1e-12)
    traj, rots = moving_rig()
    when = np.random.default_rng(1).uniform(traj.t[0], traj.t[-1], 200)
    xyz, quat, ok = S.interpolate_pose(traj, when)
    assert ok.all()
    for k in range(3):
        assert np.allclose(xyz[:, k], np.interp(when, traj.t, traj.xyz[:, k]))
    theirs = Slerp(traj.t, rots)(when)
    assert (Rotation.from_quat(quat) * theirs.inv()).magnitude().max() < 1e-9
    _, _, ok = S.interpolate_pose(traj, np.array([traj.t[0] - 0.01, traj.t[-1] + 0.01]))
    assert not ok.any()


def test_rig_agrees_with_the_tour_pipeline_for_a_level_scanner(tmp_path):
    (tmp_path / "rig.json").write_text(json.dumps({"camera_offset": [0.03, 0.02, 0.17], "camera_yaw_deg": 90.0}))
    old, new = Rig.load(tmp_path / "rig.json"), S.SplatRig.load(tmp_path / "rig.json")
    for yaw in (-170.0, -30.0, 0.0, 75.0, 140.0):
        r = Rotation.from_euler("z", yaw, degrees=True).as_matrix()
        p = np.array([2.0, 3.0, 1.3])
        cam_old, heading = old.camera_pose(p, r)
        cam_new, world_from_photo = new.camera_pose(p, r)
        assert np.allclose(cam_old, cam_new)
        forward = world_from_photo[:, 0]
        assert abs((math.degrees(math.atan2(forward[1], forward[0])) - heading + 180) % 360 - 180) < 1e-9
        assert np.allclose(world_from_photo, S.heading_rotation(heading))


def test_frames_are_grouped_by_distance_and_by_turning():
    n = 200
    xyz = np.zeros((n, 3))
    xyz[:, 0] = np.linspace(0, 2.0, n)              # two metres in a straight line
    still = np.zeros((50, 3)) + xyz[-1] + np.random.default_rng(0).normal(0, 0.002, (50, 3))   # then standing
    turn = Rotation.from_euler("z", np.linspace(0, 180, 60)[:, None], degrees=True).as_quat()            # then turning
    all_xyz = np.vstack([xyz, still, np.repeat(xyz[-1:], 60, axis=0)])
    quat = np.vstack([np.tile([0, 0, 0, 1.0], (250, 1)), turn])
    win = S.plan_windows(all_xyz, quat, np.ones(len(all_xyz), bool), spacing=0.25, turn_deg=45.0)
    assert win[:200].max() == 7                     # 2 m / 0.25 m = 8 stretches while walking
    assert len(set(win[200:250])) <= 2              # standing still adds nothing, jitter or not
    assert len(set(win[250:])) == 4                 # 180 degrees / 45 = 4 more while turning
    ok = np.ones(len(all_xyz), bool)
    ok[10:20] = False
    assert (S.plan_windows(all_xyz, quat, ok, spacing=0.25, turn_deg=45.0)[10:20] == -1).all()


def test_sharpness_prefers_the_sharp_frame():
    rng = np.random.default_rng(4)
    img = Image.fromarray(rng.integers(0, 255, (256, 512, 3), dtype=np.uint8)).resize((1024, 512), Image.BICUBIC)
    sharp = S.sharpness(np.asarray(img))
    soft = S.sharpness(np.asarray(img.filter(ImageFilter.GaussianBlur(2.0))))
    assert sharp > 3 * soft


def test_mask_leaves_out_the_operator():
    behind = S.MaskRegion(yaw=180, width=90, pitch_min=-90, pitch_max=40)
    assert behind.covers(np.array([-1.0, 0.0, 0.0])) and not behind.covers(np.array([1.0, 0.0, 0.0]))
    assert not behind.covers(np.array([-1.0, 0.0, 2.0]))        # high above the operator's head
    share = {v.tag: S.mask_of_view(v, 64, 90.0, S.DEFAULT_MASK).mean() for v in S.default_views(8)}
    assert share["y180p00"] > 0.8 and share["y000p00"] < 0.2
    assert share["y135p00"] > share["y090p00"]


# --------------------------------------------- (a) known points, known poses, full 3D

@pytest.fixture(scope="module")
def dots_job(tmp_path_factory):
    """Six 360 pictures of coloured dots from a path that walks, turns and tips."""
    rng = np.random.default_rng(11)
    job = tmp_path_factory.mktemp("dots")
    traj, rots = moving_rig()
    write_tum(job / "trajectory.txt", traj)
    (job / "rig.json").write_text(json.dumps(RIG))
    points, colours = scene(rng)
    filler = np.array([2.2, 0.8, 1.3]) + rng.uniform(-6, 6, size=(4000, 3))
    write_ply(job / "cloud.ply", Cloud(xyz=np.vstack([points, filler]).astype(np.float32),
                                       rgb=np.vstack([colours, np.full((4000, 3), 90, np.uint8)])))
    (job / "frames").mkdir()
    video_start = 5000.37                      # scanner-clock time of video frame 0
    rows = []
    for k, video_time in enumerate([0.23, 1.31, 2.48, 3.77, 5.02, 6.90]):
        centre, world_from_photo = truth_pose(traj, rots, video_start + video_time, RIG)
        Image.fromarray(tiny_equirect(points, colours, centre, world_from_photo, 1024)).save(
            job / "frames" / f"frame_{k:03d}.png")
        rows.append((f"frame_{k:03d}.png", video_time))
    with (job / "frames" / "frames.csv").open("w", newline="") as fh:
        csv.writer(fh).writerows([("file", "time")] + rows)
    return {"job": job, "points": points, "colours": colours, "traj": traj, "rots": rots, "start": video_start}


def test_points_land_on_their_pixels(dots_job, tmp_path, capsys):
    """Through the command line, as it will be used."""
    out = tmp_path / "dataset"
    code = S.main(["prepare", str(dots_job["job"]), "--out", str(out), "--video-start", str(dots_job["start"]),
                   "--no-mask", "--size", "256", "--up", "--down", "--depth-points", "40"])
    assert code == 0
    summary = json.loads((out / "dataset.json").read_text())
    assert summary["selection"]["frames_kept"] == 6 and summary["views"]["per_frame"] == 10
    assert summary["images"] == 60 and len(list((out / "images").iterdir())) == 60
    errors = check_dataset(out, dots_job["points"], dots_job["colours"], min_hits=250)
    with capsys.disabled():
        print(f"\n  (a) dots through written cameras: {len(errors)} checked, median {np.median(errors):.2f} px, "
              f"worst {errors.max():.2f} px (pictures 256 px, 0.35 degrees per pixel)")

    # the camera centres written are the true ones
    intr, poses = read_colmap_text(out / "sparse" / "0")
    for frame in summary["frames"]:
        centre, _ = truth_pose(dots_job["traj"], dots_job["rots"], frame["time"], RIG)
        for name, (r, t, _) in poses.items():
            if name.endswith(f"_{frame['frame']:05d}.jpg"):
                assert np.allclose(-r.T @ t, centre, atol=1e-6)

    # the starting points are the scan's points, with their colours
    xyz, rgb, tracks = read_colmap_points_text(out / "sparse" / "0")
    assert len(xyz) == summary["points"]["count"] > 3000
    cloud = read_cloud(out / "sparse_pc.ply")
    assert np.allclose(cloud.xyz, xyz, atol=1e-4) and (cloud.rgb == rgb).all()
    for p, c in zip(dots_job["points"], dots_job["colours"]):
        k = int(np.argmin(np.linalg.norm(xyz - p, axis=1)))
        assert np.linalg.norm(xyz[k] - p) < 1e-4 and tuple(rgb[k]) == tuple(c)

    # the points listed for a picture really are inside that picture, in front of the camera
    by_id = {i: (r, t) for r, t, i in poses.values()}
    seen = 0
    for point_id, track in tracks.items():
        for image_id, _ in track:
            uv = project_colmap(xyz[point_id - 1], *by_id[image_id], intr)
            assert uv is not None and 0 <= uv[0] <= 256 and 0 <= uv[1] <= 256
            seen += 1
    assert seen > 500


def test_a_wrong_convention_is_caught(dots_job, tmp_path):
    """The check above is only worth something if it fails for wrong cameras."""
    out = tmp_path / "dataset"
    S.prepare(dots_job["job"], out, video_start=dots_job["start"], log=QUIET,
              options=S.PrepareOptions(mask=(), size=256))
    intr, poses = read_colmap_text(out / "sparse" / "0")

    dots = {}                       # where each dot really is in each picture
    for name in sorted(poses):
        img = np.asarray(Image.open(out / "images" / name).convert("RGB"))
        for k, c in enumerate(dots_job["colours"]):
            found = blob_centre(img, c)
            if found is not None:
                dots[name, k] = found[0]

    def worst(change):
        errs = []
        for (name, k), at in dots.items():
            r, t, _ = poses[name]
            uv = change(dots_job["points"][k], r, t)
            if uv is not None:
                errs.append(float(np.linalg.norm(at - uv)))
        return float(np.median(errs))

    right = worst(lambda p, r, t: project_colmap(p, r, t, intr))
    assert right < 0.6
    flip_y = np.diag([1.0, -1.0, 1.0])
    assert worst(lambda p, r, t: project_colmap(p, flip_y @ r, flip_y @ t, intr)) > 20      # y up, not down
    assert worst(lambda p, r, t: project_colmap(p, r.T, -r.T @ t, intr)) > 20               # pose stored inverted
    tilt = Rotation.from_euler("x", 2.0, degrees=True).as_matrix()
    assert worst(lambda p, r, t: project_colmap(p, tilt @ r, tilt @ t, intr)) > 3           # two degrees off


def test_wrong_clock_offset_shows(dots_job, tmp_path):
    """Half a second of error between the video clock and the scanner clock moves the dots visibly."""
    out = tmp_path / "dataset"
    S.prepare(dots_job["job"], out, video_start=dots_job["start"] + 0.5, log=QUIET,
              options=S.PrepareOptions(mask=(), size=256))
    with pytest.raises(AssertionError):
        check_dataset(out, dots_job["points"], dots_job["colours"], min_hits=100)


def test_binary_model_says_the_same_as_the_text(dots_job, tmp_path):
    out = tmp_path / "dataset"
    S.prepare(dots_job["job"], out, video_start=dots_job["start"], log=QUIET,
              options=S.PrepareOptions(mask=(), size=128, depth_points=25))
    folder = out / "sparse" / "0"
    intr, poses = read_colmap_text(folder)
    raw = (folder / "cameras.bin").read_bytes()
    assert np.frombuffer(raw, "<u8", 1)[0] == 1 and tuple(np.frombuffer(raw, "<i4", 2, 8)) == (1, 1)
    assert tuple(np.frombuffer(raw, "<u8", 2, 16)) == intr[:2]
    assert np.allclose(np.frombuffer(raw, "<f8", 4, 32), intr[2:])
    assert len(raw) == 64

    raw = (folder / "images.bin").read_bytes()
    count, at = int(np.frombuffer(raw, "<u8", 1)[0]), 8
    assert count == len(poses)
    n_obs = 0
    for _ in range(count):
        image_id = int(np.frombuffer(raw, "<u4", 1, at)[0])
        q = np.frombuffer(raw, "<f8", 4, at + 4)
        t = np.frombuffer(raw, "<f8", 3, at + 36)
        assert int(np.frombuffer(raw, "<u4", 1, at + 60)[0]) == 1
        end = raw.index(b"\x00", at + 64)
        name = raw[at + 64:end].decode()
        r_text, t_text, id_text = poses[name]
        assert id_text == image_id and np.allclose(t, t_text, atol=1e-8)
        assert np.allclose(Rotation.from_quat([q[1], q[2], q[3], q[0]]).as_matrix(), r_text, atol=1e-9)
        n2d = int(np.frombuffer(raw, "<u8", 1, end + 1)[0])
        n_obs += n2d
        at = end + 9 + 24 * n2d
    assert at == len(raw) and n_obs > 0

    xyz, rgb, tracks = read_colmap_points_text(folder)
    raw = (folder / "points3D.bin").read_bytes()
    count, at = int(np.frombuffer(raw, "<u8", 1)[0]), 8
    assert count == len(xyz)
    listed = 0
    for i in range(count):
        assert int(np.frombuffer(raw, "<u8", 1, at)[0]) == i + 1
        assert np.allclose(np.frombuffer(raw, "<f8", 3, at + 8), xyz[i], atol=1e-4)
        assert tuple(raw[at + 32:at + 35]) == tuple(rgb[i])
        length = int(np.frombuffer(raw, "<u8", 1, at + 43)[0])
        pairs = np.frombuffer(raw, "<u4", 2 * length, at + 51).reshape(-1, 2)
        assert [tuple(p) for p in pairs] == tracks[i + 1]
        listed += length
        at += 51 + 8 * length
    assert at == len(raw) and listed == n_obs


def test_mask_drops_views_and_is_reported(dots_job, tmp_path):
    out = tmp_path / "dataset"
    summary = S.prepare(dots_job["job"], out, video_start=dots_job["start"], log=QUIET,
                        options=S.PrepareOptions(size=96, mask_overlap=0.2,
                                                 mask=(S.MaskRegion(180, 100, -90, 40), S.MaskRegion(0, 360, -90, -40))))
    kept = set(summary["views"]["directions"])
    assert "y180p00" not in kept and "y000p00" in kept
    assert {d["view"] for d in summary["views"]["left_out"]} >= {"y180p00", "y135p00", "y225p00"}
    assert any("operator mask" in w for w in summary["warnings"])
    # a view that is only clipped by the mask keeps a mask picture, named in transforms.json
    meta = json.loads((out / "transforms.json").read_text())
    masked = [f for f in meta["frames"] if "mask_path" in f]
    assert masked and all((out / f["mask_path"]).exists() for f in masked)
    m = np.asarray(Image.open(out / masked[0]["mask_path"]))
    assert m.shape == (96, 96) and set(np.unique(m)) == {0, 255}

    # nerfstudio wants a mask for every picture or for none ("If used, all images must have a
    # mask", its data conventions page): when only some views are clipped, the rest get a white one
    out = tmp_path / "dataset2"
    S.prepare(dots_job["job"], out, video_start=dots_job["start"], log=QUIET,
              options=S.PrepareOptions(size=96, mask_overlap=0.2, mask=(S.MaskRegion(180, 100, -90, 40),)))
    meta = json.loads((out / "transforms.json").read_text())
    assert all("mask_path" in f for f in meta["frames"])
    values = {f["mask_path"]: set(np.unique(np.asarray(Image.open(out / f["mask_path"])))) for f in meta["frames"]}
    assert values["masks/y000p00.png"] == {255} and values["masks/y090p00.png"] == {0, 255}

    # and with no mask at all there are no mask files and no mask_path
    out = tmp_path / "dataset3"
    S.prepare(dots_job["job"], out, video_start=dots_job["start"], log=QUIET, options=S.PrepareOptions(size=96, mask=()))
    meta = json.loads((out / "transforms.json").read_text())
    assert not any("mask_path" in f for f in meta["frames"]) and not (out / "masks").exists()


def test_poses_can_come_with_the_frames(tmp_path):
    """frames.csv may carry each frame's own pose (used for tripod photos already placed by the tour)."""
    rng = np.random.default_rng(5)
    points, colours = scene(rng, 30)
    job = tmp_path / "job"
    (job / "frames").mkdir(parents=True)
    rows = [("file", "time", "x", "y", "z", "heading")]
    for k, (x, y, heading) in enumerate([(1.0, 0.5, 30.0), (2.5, 1.0, -120.0), (3.2, 0.2, 200.0)]):
        centre = np.array([x, y, 1.5])
        Image.fromarray(tiny_equirect(points, colours, centre, Rotation.from_euler("z", heading, degrees=True).as_matrix(),
                                      1024)).save(job / "frames" / f"p{k}.png")
        rows.append((f"p{k}.png", k, x, y, 1.5, heading))
    with (job / "frames" / "frames.csv").open("w", newline="") as fh:
        csv.writer(fh).writerows(rows)
    summary = S.prepare(job, tmp_path / "ds", log=QUIET, options=S.PrepareOptions(mask=(), size=256))
    assert summary["source"]["poses_from"] == "frames.csv" and summary["selection"]["frames_kept"] == 3
    assert any("no point cloud" in w for w in summary["warnings"])
    check_dataset(tmp_path / "ds", points, colours, min_hits=60)


# ----------------------------------------------------------- video: decoding and timing

def _encode(frames_dir, video, fps):
    exe = S.find_ffmpeg()
    done = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(fps),
                           "-i", str(frames_dir / "v_%03d.png"), "-c:v", "libx264", "-crf", "6",
                           "-pix_fmt", "yuv444p", str(video)], capture_output=True, text=True)
    if done.returncode != 0:
        pytest.skip(f"this ffmpeg cannot encode the test video: {done.stderr[-200:]}")


@pytest.fixture(scope="module")
def video_job(tmp_path_factory):
    """A short 360 video of the dots along the same path, with some frames blurred on purpose."""
    try:
        S.find_ffmpeg()
    except S.SplatError:
        pytest.skip("no ffmpeg on this machine")
    rng = np.random.default_rng(21)
    job = tmp_path_factory.mktemp("video")
    traj, rots = moving_rig()
    write_tum(job / "trajectory.txt", traj)
    (job / "rig.json").write_text(json.dumps(RIG))
    points, colours = scene(rng)
    write_ply(job / "cloud.ply", Cloud(xyz=points.astype(np.float32), rgb=colours))
    fps, n, video_start = 5.0, 36, 5000.21
    raw = job / "raw"
    raw.mkdir()
    texture = rng.integers(0, 60, (256, 512, 3), dtype=np.uint8)
    texture = np.asarray(Image.fromarray(texture).resize((512, 256), Image.NEAREST))
    blurred = set()
    for k in range(n):
        centre, world_from_photo = truth_pose(traj, rots, video_start + k / fps, RIG)
        img = tiny_equirect(points, colours, centre, world_from_photo, 512, radius_deg=2.2)
        img = np.where(img.sum(axis=-1, keepdims=True) < 60, texture, img).astype(np.uint8)   # fine grain to judge sharpness
        if k % 3 != 1:                              # two frames of every three are blurred
            img = np.asarray(Image.fromarray(img).filter(ImageFilter.GaussianBlur(1.6)))
            blurred.add(k)
        Image.fromarray(img).save(raw / f"v_{k:03d}.png")
    _encode(raw, job / "video.mp4", fps)
    shutil.rmtree(raw)
    return {"job": job, "points": points, "colours": colours, "traj": traj, "rots": rots,
            "start": video_start, "fps": fps, "frames": n, "blurred": blurred}


@pytest.mark.parametrize("probe", ["ffprobe", "ffmpeg only"])
def test_video_frames_get_the_right_time_and_pose(video_job, tmp_path, monkeypatch, capsys, probe):
    if probe == "ffmpeg only":                      # as on a machine with only the imageio-ffmpeg package
        monkeypatch.setattr(S, "_ffprobe_for", lambda exe: None)
    elif S._ffprobe_for(S.find_ffmpeg()) is None:
        pytest.skip("no ffprobe on this machine")
    out = tmp_path / "dataset"
    summary = S.prepare(video_job["job"], out, video_start=video_job["start"], log=QUIET,
                        options=S.PrepareOptions(mask=(), size=160, spacing=0.3, turn_deg=25.0))
    src = summary["source"]
    assert src["kind"] == "VideoSource" and src["frames"] == video_job["frames"]
    assert (src["width"], src["height"]) == (512, 256) and abs(src["fps"] - video_job["fps"]) < 1e-6
    assert src["exact_frame_times"] == (probe == "ffprobe")
    kept = summary["frames"]
    assert 5 <= len(kept) < video_job["frames"]
    # every kept frame says which video frame it is, and its time and place are that frame's
    for frame in kept:
        k = frame["source_index"]
        assert abs(frame["time"] - (video_job["start"] + k / video_job["fps"])) < 1e-3
        centre, _ = truth_pose(video_job["traj"], video_job["rots"], frame["time"], RIG)
        assert np.allclose(frame["position"], centre, atol=2e-4)
    # inside each stretch the sharp frame was taken, not a blurred one
    sharp = [f["source_index"] not in video_job["blurred"] for f in kept]
    assert sum(sharp) >= len(kept) - 1
    errors = check_dataset(out, video_job["points"], video_job["colours"], min_hits=100, max_px=2.0)
    with capsys.disabled():
        print(f"\n  video ({probe}): kept {len(kept)} of {video_job['frames']} frames, {sum(sharp)} sharp; "
              f"{len(errors)} dots, median {np.median(errors):.2f} px, worst {errors.max():.2f} px")


@pytest.mark.parametrize("wrong_by", [0.37, -0.62])
def test_clock_offset_is_found_from_the_data(video_job, capsys, wrong_by):
    """Given a wrong guess of --video-start, `sync` finds the right one from the scan and the frames."""
    truth = video_job["start"]
    got = S.estimate_video_start(video_job["job"], around=truth + wrong_by, search=1.0, samples=20,
                                 mask=(), point_spacing=0.001, log=QUIET)
    with capsys.disabled():
        print(f"\n  clock offset: guess wrong by {wrong_by:+.2f} s -> found {got['video_start'] - truth:+.3f} s from the truth "
              f"(agreement {got['agreement']}, typical elsewhere {got['typical_agreement']}, {got['frames_compared']} frames)")
    assert abs(got["video_start"] - truth) < 0.04          # the video has a frame every 0.2 s
    assert got["agreement"] > got["typical_agreement"] + 0.2
    assert abs(got["offset_from_guess"] + wrong_by) < 0.04


def test_video_outside_the_path_is_refused(video_job, tmp_path):
    with pytest.raises(S.SplatError, match="video-start"):
        S.prepare(video_job["job"], tmp_path / "ds", video_start=9000.0, log=QUIET)
    assert S.main(["prepare", str(video_job["job"]), "--out", str(tmp_path / "ds2"), "--video-start", "9000"]) == 1


# --------------------------------------- (b) a whole apartment: scan colours against pictures

def zbuffer_colours(xyz, rgb, r, t, intr):
    """Paint the scan into a picture through a camera: the nearest point wins each pixel.

    Returns (picture, filled) where `filled` marks the pixels a point landed on.
    """
    w, h, fx, fy, cx, cy = intr
    cam = xyz @ r.T + t
    ahead = cam[:, 2] > 0.2
    cam, col = cam[ahead], rgb[ahead]
    u = np.floor(fx * cam[:, 0] / cam[:, 2] + cx).astype(np.int64)
    v = np.floor(fy * cam[:, 1] / cam[:, 2] + cy).astype(np.int64)
    inside = (u >= 0) & (u < w) & (v >= 0) & (v < h)
    u, v, z, col = u[inside], v[inside], cam[inside, 2], col[inside]
    flat = v * w + u
    order = np.argsort(-z)                          # far first, so near ones are written last and win
    near = np.full(w * h, np.inf)
    np.minimum.at(near, flat, z)
    # a point counts only if it is the front surface of its pixel and of the pixels around it
    near2 = near.reshape(h, w)
    grown = near2.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            grown = np.minimum(grown, np.roll(np.roll(near2, dy, axis=0), dx, axis=1))
    front = z <= grown.reshape(-1)[flat] * 1.04 + 0.03
    out = np.zeros((w * h, 3), np.float64)
    filled = np.zeros(w * h, bool)
    keep = order[front[order]]
    out[flat[keep]] = col[keep]
    filled[flat[keep]] = True
    return out.reshape(h, w, 3), filled.reshape(h, w)


def colour_match(img, painted, filled):
    """Mean colour difference (0..255) and correlation between a picture and the scan painted into it."""
    a = img.astype(np.float64)[filled]
    b = painted[filled]
    diff = float(np.abs(a - b).mean())
    ga, gb = a.mean(axis=1), b.mean(axis=1)
    return diff, float(np.corrcoef(ga, gb)[0, 1])


def score_dataset(dataset, cloud, *, change=None, every=1):
    """Average colour match over the dataset's pictures, optionally with the cameras changed on purpose."""
    intr, poses = read_colmap_text(dataset / "sparse" / "0")
    xyz, rgb = cloud.xyz.astype(np.float64), cloud.rgb.astype(np.float64)
    diffs, corrs = [], []
    for name in sorted(poses)[::every]:
        r, t, _ = poses[name]
        if change is not None:
            r, t = change(r, t)
        img = np.asarray(Image.open(dataset / "images" / name).convert("RGB"))
        painted, filled = zbuffer_colours(xyz, rgb, r, t, intr)
        if filled.mean() < 0.2:
            continue
        diff, corr = colour_match(img, painted, filled)
        diffs.append(diff)
        corrs.append(corr)
    if not diffs:                               # the changed cameras look at nothing at all
        return 255.0, 0.0
    return float(np.mean(diffs)), float(np.mean(corrs))


WRONG = {
    "picture y up instead of down": lambda r, t: (np.diag([1.0, -1, 1]) @ r, np.diag([1.0, -1, 1]) @ t),
    "picture x to the left": lambda r, t: (np.diag([-1.0, 1, 1]) @ r, np.diag([-1.0, 1, 1]) @ t),
    "pose stored the other way round": lambda r, t: (r.T, -r.T @ t),
    "heading turned 10 degrees": lambda r, t: (r @ Rotation.from_euler("z", 10, degrees=True).as_matrix(),
                                               t),      # same camera centre? no: see below
    "camera 30 cm too high": lambda r, t: (r, t - r @ np.array([0, 0, 0.3])),
}
# turning the world about Z moves the camera centre too; keep the centre and turn only the camera
WRONG["heading turned 10 degrees"] = lambda r, t: (
    r @ Rotation.from_euler("z", 10, degrees=True).as_matrix(),
    -(r @ Rotation.from_euler("z", 10, degrees=True).as_matrix()) @ (-r.T @ t))


def frames_csv_from_truth(job, out_frames, width):
    """The job's tripod photos as frames with their true poses (truth.json), shrunk to `width`."""
    truth = json.loads((job / "truth.json").read_text())
    out_frames.mkdir(parents=True)
    rows = [("file", "time", "x", "y", "z", "heading")]
    for k, photo in enumerate(truth["photos"]):
        with Image.open(job / "photos" / photo["file"]) as im:
            im.convert("RGB").resize((width, width // 2), Image.LANCZOS).save(out_frames / f"{k:02d}.png")
        rows.append((f"{k:02d}.png", k, *photo["position"], photo["heading"]))
    with (out_frames / "frames.csv").open("w", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return truth


def run_scan_against_pictures(job, tmp_path, *, width, size, voxel, every):
    work = tmp_path / "job"
    frames_csv_from_truth(job, work / "frames", width)
    cloud = thin(read_cloud(job / "cloud.ply"), voxel)
    out = tmp_path / "dataset"
    summary = S.prepare(work, out, cloud=cloud, log=QUIET,
                        options=S.PrepareOptions(mask=(), size=size, point_spacing=voxel))
    right = score_dataset(out, cloud, every=every)
    wrong = {name: score_dataset(out, cloud, change=change, every=every) for name, change in WRONG.items()}
    return summary, right, wrong


def test_scan_colours_match_pictures_drawn_apartment(tmp_path, capsys):
    """Always runs: the quick drawn apartment from mantis_tour.simulate, 8 photos."""
    from mantis_tour.simulate import simulate
    job = tmp_path / "sim"
    simulate(job, pano_width=512, density=1200, quiet=True)
    summary, right, wrong = run_scan_against_pictures(job, tmp_path, width=512, size=96, voxel=0.03, every=5)
    with capsys.disabled():
        print(f"\n  (b) drawn apartment, {summary['images']} pictures: colour difference {right[0]:.1f} of 255, "
              f"correlation {right[1]:.3f}")
        for name, (diff, corr) in wrong.items():
            print(f"      {name:34s} difference {diff:5.1f}, correlation {corr:6.3f}")
    assert right[0] < 12 and right[1] > 0.75
    for name, (diff, corr) in wrong.items():
        assert diff > 1.8 * right[0] and corr < right[1] - 0.15, name


@pytest.mark.skipif(not (SAMPLE_JOB / "truth.json").exists(), reason="the furnished sample job is not on this machine")
def test_scan_colours_match_pictures_furnished_apartment(tmp_path, capsys):
    """The furnished sample apartment (Blender photos, simulated scan), 14 photos."""
    summary, right, wrong = run_scan_against_pictures(SAMPLE_JOB, tmp_path, width=1024, size=160, voxel=0.03, every=5)
    with capsys.disabled():
        print(f"\n  (b) furnished apartment, {summary['images']} pictures: colour difference {right[0]:.1f} of 255, "
              f"correlation {right[1]:.3f}")
        for name, (diff, corr) in wrong.items():
            print(f"      {name:34s} difference {diff:5.1f}, correlation {corr:6.3f}")
    assert summary["images"] == 14 * 8
    # the scan's colours are plain surface colours and the photos have light and shadow, so
    # the match is loose; what counts is that it falls apart when the cameras are wrong
    assert right[1] > 0.4
    for name, (diff, corr) in wrong.items():
        assert corr < right[1] - 0.12 and diff > right[0], name


# ------------------------------------------------------------------ warnings

def test_a_room_without_frames_is_named(tmp_path):
    """Two rooms with a wall between them; the walk only goes through the first."""
    rng = np.random.default_rng(8)

    def box(x0, x1):
        pts = []
        for _ in range(60000):
            face = rng.integers(0, 6)
            p = np.array([rng.uniform(x0, x1), rng.uniform(0, 4), rng.uniform(0, 2.6)])
            p[face // 2] = [x0, x1, 0, 4, 0, 2.6][face]
            pts.append(p)
        return np.array(pts)

    cloud = Cloud(xyz=np.vstack([box(0, 4), box(4.1, 8)]).astype(np.float32),
                  rgb=np.full((120000, 3), 150, np.uint8))
    centres = np.array([[x, 2.0, 1.4] for x in np.linspace(0.6, 3.4, 12)])
    places = [{"label": "Living room", "position": [2.0, 2.0, 1.5]}, {"label": "Bathroom", "position": [6.0, 2.0, 1.5]}]
    got = S.coverage_report(cloud, centres, places=places)
    text = " | ".join(got["warnings"])
    assert "no frames in 'Bathroom'" in text and "no frames in 'Living room'" not in text
    assert any(e.get("near") == "Bathroom" for e in got["report"]["unseen"])
    assert 0.35 < got["report"]["seen_fraction"] < 0.65
    everywhere = np.vstack([centres, centres + [4.1, 0, 0]])
    assert S.coverage_report(cloud, everywhere, places=places)["warnings"] == []


# --------------------------------------------------------------- splat files

def random_splat(n, rng, degree=0):
    k = {0: 0, 1: 3, 2: 8, 3: 15}[degree]
    rot = Rotation.random(n, random_state=7).as_quat()[:, [3, 0, 1, 2]]
    return S.Splat(xyz=rng.uniform(-8, 12, (n, 3)).astype(np.float32),
                   f_dc=rng.uniform(-1.6, 1.6, (n, 3)).astype(np.float32),
                   opacity=rng.uniform(-3, 4, n).astype(np.float32),
                   scale=rng.uniform(-6, -1.5, (n, 3)).astype(np.float32),
                   rot=rot.astype(np.float32),
                   f_rest=rng.uniform(-0.4, 0.4, (n, 3 * k)).astype(np.float32) if k else None)


@pytest.mark.parametrize("degree", [0, 3])
def test_splat_ply_round_trip(tmp_path, degree):
    splat = random_splat(500, np.random.default_rng(2), degree)
    S.write_splat_ply(tmp_path / "s.ply", splat)
    header = (tmp_path / "s.ply").read_bytes().split(b"end_header")[0].decode()
    assert "property float rot_3" in header and "property float f_dc_2" in header
    assert header.count("f_rest_") == (45 if degree == 3 else 0)
    back = S.read_splat_ply(tmp_path / "s.ply")
    assert back.sh_degree == degree
    for a, b in [(splat.xyz, back.xyz), (splat.f_dc, back.f_dc), (splat.opacity, back.opacity),
                 (splat.scale, back.scale), (splat.rot, back.rot)]:
        assert np.array_equal(a, b)
    if degree:
        assert np.array_equal(splat.f_rest, back.f_rest)


@pytest.mark.parametrize("version,degree", [(2, 0), (3, 0), (3, 2)])
def test_spz_round_trip(tmp_path, version, degree):
    splat = random_splat(800, np.random.default_rng(3), degree)
    S.write_spz(tmp_path / "s.spz", splat, version=version)
    raw = gzip.decompress((tmp_path / "s.spz").read_bytes())
    assert raw[:4] == b"NGSP" and raw[4] == version and int.from_bytes(raw[8:12], "little") == 800
    back = S.read_spz(tmp_path / "s.spz")
    assert np.abs(back.xyz - splat.xyz).max() <= 0.5 / 4096 + 1e-6
    assert np.abs(back.scale - splat.scale).max() <= 0.5 / 16 + 1e-6
    assert np.abs(back.alpha() - splat.alpha()).max() <= 0.5 / 255 + 1e-6
    assert np.abs(back.rgb() - splat.rgb()).max() <= 0.02
    turn = (Rotation.from_quat(back.rot[:, [1, 2, 3, 0]]) * Rotation.from_quat(splat.rot[:, [1, 2, 3, 0]]).inv())
    angle = np.degrees(turn.magnitude())
    if version == 2:        # 8 bits per number, and the fourth is worked out from the other three
        assert np.median(angle) < 1.0 and angle.max() < 15
    else:
        assert angle.max() < 0.4
    if degree:              # kept to 5 bits (first band) and 4 bits (the rest)
        assert np.abs(back.f_rest - splat.f_rest).max() <= 8.5 / 128 + 1e-6
    assert (tmp_path / "s.spz").stat().st_size < 0.6 * 800 * (17 + 3 * (8 if degree else 0)) * 4


def tiny_tour(folder):
    """A tour folder holding only a surface model: a floor (left half red, right half green) and a wall (blue)."""
    from mantis_tour.mesh import write_model
    vertices = np.array([[0, 0, 0], [4, 0, 0], [4, 2, 0], [0, 2, 0],        # floor, z = 0
                         [0, 2, 0], [4, 2, 0], [4, 2, 2], [0, 2, 2]], np.float32)   # wall, y = 2
    triangles = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], np.int32)
    uv = np.array([[0.05, 0.05], [0.95, 0.05], [0.95, 0.45], [0.05, 0.45],
                   [0.05, 0.55], [0.95, 0.55], [0.95, 0.95], [0.05, 0.95]], np.float32)
    tex = np.zeros((512, 512, 3), np.uint8)
    tex[:256, :256] = (200, 30, 30)
    tex[:256, 256:] = (30, 200, 30)
    tex[256:] = (30, 30, 200)
    folder.mkdir(parents=True, exist_ok=True)
    info = write_model(folder, vertices, triangles, uv, Image.fromarray(tex), quality=95)
    (folder / "tour.json").write_text(json.dumps({
        "format": "mantis-tour", "version": 3, "title": "tiny", "model": info,
        "floorZ": 0.0, "ceilingZ": 2.0, "start": "a",
        "panos": [{"id": "a", "label": "By the wall", "position": [2, 0.2, 1.0], "heading": 90, "links": ["b"]},
                  {"id": "b", "label": "Far end", "position": [3.5, 1.0, 1.0], "heading": 180, "links": ["a"]}]}))
    return folder


def test_stand_in_splat_lies_on_the_model(tmp_path):
    tour = tiny_tour(tmp_path / "tour")
    info = S.from_model(tour, spacing=0.05, log=QUIET)
    assert info["kind"] == "stand-in" and "not a trained" in info["note"]
    assert json.loads((tour / "splat.json").read_text())["file"] == "splat.ply"
    splat = S.read_splat_ply(tour / "splat.ply")
    assert 0.6 * 16 / 0.05 ** 2 < len(splat) < 1.6 * 16 / 0.05 ** 2        # 16 m2 of surface
    on_floor, on_wall = np.abs(splat.xyz[:, 2]) < 1e-3, np.abs(splat.xyz[:, 1] - 2) < 1e-3
    assert (on_floor | on_wall).all()
    floor, wall = on_floor & (splat.xyz[:, 1] < 1.95), on_wall & (splat.xyz[:, 2] > 0.05)   # away from the shared edge
    assert floor.sum() > 1000 and wall.sum() > 1000
    rgb = splat.rgb() * 255
    inner = floor & (np.abs(splat.xyz[:, 0] - 2) > 0.15)
    left, right = inner & (splat.xyz[:, 0] < 2), inner & (splat.xyz[:, 0] > 2)
    assert np.abs(rgb[left] - (200, 30, 30)).max() < 12 and np.abs(rgb[right] - (30, 200, 30)).max() < 12
    assert np.abs(rgb[wall] - (30, 30, 200)).max() < 12
    # every Gaussian is a thin disc lying in its surface: its thin axis is the surface's normal
    axes = Rotation.from_quat(splat.rot[:, [1, 2, 3, 0]]).as_matrix()
    assert np.abs(np.abs(axes[floor][:, 2, 2]) - 1).max() < 1e-5          # floor: thin axis is world Z
    assert np.abs(np.abs(axes[wall][:, 1, 2]) - 1).max() < 1e-5           # wall: thin axis is world Y
    size = np.exp(splat.scale)
    assert (size[:, 2] < 0.2 * size[:, 0]).all() and 0.02 < np.median(size[:, 0]) < 0.05
    # the compact file holds the same thing
    S.from_model(tour, tour / "splat.spz", spacing=0.05, log=QUIET)
    assert json.loads((tour / "splat.json").read_text())["file"] == "splat.spz"
    packed = S.read_spz(tour / "splat.spz")
    assert len(packed) == len(splat) and np.abs(packed.xyz - splat.xyz).max() < 2e-4
    assert (tour / "splat.spz").stat().st_size < 0.35 * (tour / "splat.ply").stat().st_size


def test_trained_splat_is_cropped_to_the_tour(tmp_path):
    tour = tiny_tour(tmp_path / "tour")
    splat = random_splat(4000, np.random.default_rng(9), 1)
    S.write_splat_ply(tmp_path / "trained.ply", splat)
    info = S.import_trained(tmp_path / "trained.ply", tour, margin=0.5, log=QUIET)
    kept = S.read_splat_ply(tour / "splat.ply")
    assert info["kind"] == "trained" and info["count"] == len(kept) and 0 < len(kept) < 4000
    assert (kept.xyz >= np.array([0, 0, 0]) - 0.5 - 1e-3).all() and (kept.xyz <= np.array([4, 2, 2]) + 0.5 + 1e-3).all()
    far = S.Splat(splat.xyz + 500, splat.f_dc, splat.opacity, splat.scale, splat.rot, splat.f_rest)
    S.write_splat_ply(tmp_path / "far.ply", far)
    with pytest.raises(S.SplatError, match="re-centring"):
        S.import_trained(tmp_path / "far.ply", tour, log=QUIET)


def test_mask_preview_and_train_commands(tmp_path, capsys):
    Image.fromarray(np.full((256, 512, 3), 120, np.uint8)).save(tmp_path / "frame.jpg")
    got = S.mask_preview(tmp_path / "frame.jpg", tmp_path / "preview.jpg")
    assert "y180p00" in got["left_out"] and "y000p00" in got["kept"]
    img = np.asarray(Image.open(tmp_path / "preview.jpg").convert("RGB")).astype(int)
    assert img[128, 2, 0] > img[128, 2, 1] + 40          # straight behind (the picture's edge) is tinted red
    assert abs(img[100, 256, 0] - img[100, 256, 1]) < 25  # straight ahead is left alone
    assert S.main(["train", str(tmp_path / "ds"), "--tour", str(tmp_path / "tour")]) == 0
    text = capsys.readouterr().out
    assert "not run" in text and "simple_trainer.py" in text and "splatfacto" in text
    # the options that keep the result in the tour's own metres, and the way back into the tour
    assert "--no-normalize-world-space" in text and "point_cloud_29999.ply" in text
    assert "--orientation-method none --center-method none --auto-scale-poses False" in text
    assert text.count("mantis_tour.splat import") == 2 and str(tmp_path / "tour") in text


def test_reads_the_ply_layouts_the_trainers_write(tmp_path):
    """gsplat writes x y z, f_dc, f_rest, opacity, scale, rot (gsplat/exporter.py, splat2ply_bytes);
    nerfstudio adds header comments and nx ny nz after the position (scripts/exporter.py). Neither
    normalises the rotation. Both must read the same, and survive the trip into a tour."""
    rng = np.random.default_rng(8)
    n, rest = 500, 24                                                   # SH degree 2
    xyz = rng.uniform(0.2, 3.8, (n, 3)).astype("<f4") * [1, 0.5, 0.5]
    f_dc, f_rest = rng.normal(0, 1, (n, 3)).astype("<f4"), rng.normal(0, 0.2, (n, rest)).astype("<f4")
    opacity, scale = rng.normal(2, 1, (n, 1)).astype("<f4"), rng.uniform(-6, -3, (n, 3)).astype("<f4")
    rot = (Rotation.random(n, random_state=4).as_quat()[:, [3, 0, 1, 2]] * rng.uniform(0.3, 4, (n, 1))).astype("<f4")

    def names(prefix, k):
        return [f"{prefix}_{i}" for i in range(k)]

    gs_cols = ["x", "y", "z"] + names("f_dc", 3) + names("f_rest", rest) + ["opacity"] + names("scale", 3) + names("rot", 4)
    (tmp_path / "gsplat.ply").write_bytes(
        ("ply\nformat binary_little_endian 1.0\n" + f"element vertex {n}\n"
         + "".join(f"property float {c}\n" for c in gs_cols) + "end_header\n").encode()
        + np.hstack([xyz, f_dc, f_rest, opacity, scale, rot]).astype("<f4").tobytes())
    ns_cols = ["x", "y", "z", "nx", "ny", "nz"] + names("f_dc", 3) + names("f_rest", rest) + ["opacity"] + names("scale", 3) + names("rot", 4)
    (tmp_path / "nerfstudio.ply").write_bytes(
        ("ply\nformat binary_little_endian 1.0\ncomment Generated by Nerstudio 1.1.5\ncomment Vertical Axis: z\n"
         + f"element vertex {n}\n" + "".join(f"property float {c}\n" for c in ns_cols) + "end_header\n").encode()
        + np.hstack([xyz, np.zeros((n, 3), "<f4"), f_dc, f_rest, opacity, scale, rot]).astype("<f4").tobytes())

    a, b = S.read_splat_ply(tmp_path / "gsplat.ply"), S.read_splat_ply(tmp_path / "nerfstudio.ply")
    for one in (a, b):
        assert len(one) == n and one.sh_degree == 2
        assert np.array_equal(one.xyz, xyz) and np.array_equal(one.f_dc, f_dc) and np.array_equal(one.f_rest, f_rest)
        assert np.array_equal(one.opacity, opacity[:, 0]) and np.array_equal(one.scale, scale)

    # into a tour, compact: rotations come out as unit quaternions that turn the same way
    tour = tiny_tour(tmp_path / "tour")
    info = S.import_trained(tmp_path / "gsplat.ply", tour, compact=True, log=QUIET)
    assert info["kind"] == "trained" and info["count"] == n and info["shDegree"] == 2
    back = S.read_spz(tour / info["file"])
    unit = rot / np.linalg.norm(rot, axis=1, keepdims=True)
    dots = np.abs((back.rot * unit).sum(axis=1)).clip(0, 1)
    assert np.allclose(np.linalg.norm(back.rot, axis=1), 1, atol=1e-3)
    assert np.degrees(2 * np.arccos(dots)).max() < 1.0
    assert np.abs(back.xyz - xyz).max() < 1 / 4096


# ------------------------------------------------------------- the splat page

PAGE_SCRIPT = r"""
const { chromium } = require('playwright');
const [url, shot] = process.argv.slice(2);
(async () => {
  const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 800, height: 600 } });
  const origin = new URL(url).origin + '/';
  const outside = [], errors = [];
  page.on('request', (r) => { const u = r.url(); if (!u.startsWith(origin) && !u.startsWith('blob:') && !u.startsWith('data:')) outside.push(u); });
  const missing = [];
  page.on('console', (m) => { if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e.message)));
  page.on('response', (r) => { if (r.status() >= 400) missing.push(new URL(r.url()).pathname); });
  await page.goto(url);
  await page.waitForFunction(() => document.documentElement.dataset.state === 'ready' || !document.getElementById('message').hidden, null, { timeout: 90000 });
  await page.waitForTimeout(2500);
  const first = await page.evaluate(() => window.mantisSplat.framesDrawn);
  // the picture alone, without the page's labels and buttons over it
  const plain = await page.addStyleTag({ content: '.where, .kind, .bar, .hint, #marks { visibility: hidden !important; } .stage::before, .stage::after { display: none !important; }' });
  await page.evaluate(() => window.mantisSplat.redraw());
  await page.waitForTimeout(1500);
  await page.screenshot({ path: shot });
  await plain.evaluate((el) => el.remove());
  const out = await page.evaluate(() => {
    const m = window.mantisSplat;
    return { state: document.documentElement.dataset.state, view: m.state.view, pos: m.state.pos.toArray(), yaw: m.state.yaw,
      place: document.getElementById('placeName').textContent, note: document.getElementById('kind').textContent.replace(/\s+/g, ' ').trim(),
      noteHidden: document.getElementById('kind').hidden, back: document.getElementById('backLink').getAttribute('href'),
      marks: document.querySelectorAll('.mark').length, strip: document.querySelectorAll('#stripList button').length };
  });
  out.goTo = await page.evaluate(() => window.mantisSplat.goTo('b'));
  await page.waitForTimeout(2500);
  out.after = await page.evaluate(() => ({ pos: window.mantisSplat.state.pos.toArray(), place: document.getElementById('placeName').textContent, hash: location.hash }));
  await page.click('#orbitBtn');
  await page.waitForTimeout(2500);
  out.orbit = await page.evaluate(() => ({ view: window.mantisSplat.state.view, place: document.getElementById('placeName').textContent, pressed: document.getElementById('orbitBtn').getAttribute('aria-pressed') }));
  out.framesDrawn = first;
  out.outside = outside;
  out.missing = missing;
  out.errors = errors;
  console.log(JSON.stringify(out));
  await browser.close();
})().catch((e) => { console.error(String(e && e.message || e)); process.exit(String(e && e.message).includes("Cannot find module") ? 3 : 1); });
"""


def test_splat_page_in_a_browser(tmp_path):
    """Open viewer/splat.html on a stand-in splat in headless Chromium and look at what it draws.

    The tiny tour's floor is red on one side and green on the other, with a blue wall
    behind. Standing at the start and facing the wall, red must be on the left: a
    mirrored or turned view would put it somewhere else.
    """
    import functools
    import http.server
    import threading

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    viewer = Path(__file__).resolve().parents[2] / "viewer"
    tour = tiny_tour(tmp_path / "tour")
    S.from_model(tour, spacing=0.03, compact=True, log=QUIET)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def translate_path(self, path):
            path = path.split("?", 1)[0].split("#", 1)[0]
            if path.startswith("/tour/"):
                return str(tour / path[len("/tour/"):])
            return str(viewer / path.lstrip("/"))

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        (tmp_path / "page.js").write_text(PAGE_SCRIPT)
        url = f"http://127.0.0.1:{server.server_address[1]}/splat.html?tour=tour/"
        done = subprocess.run([node, str(tmp_path / "page.js"), url, str(tmp_path / "page.png")],
                              capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
    if done.returncode == 3 or "Executable doesn't exist" in done.stderr:
        pytest.skip("Playwright and its Chromium are not installed")
    assert done.returncode == 0, done.stderr[-800:]
    got = json.loads(done.stdout.strip().splitlines()[-1])
    assert got["state"] == "ready" and got["errors"] == []
    assert got["outside"] == []                       # nothing is fetched from anywhere else
    assert set(got["missing"]) <= {"/tour/annotations.json"}     # the one file a tour may do without
    assert got["view"] == "walk" and np.allclose(got["pos"], [2, 0.2, 1.0]) and got["yaw"] == 90
    assert got["place"] == "By the wall" and got["marks"] == 2 and got["strip"] == 2
    assert not got["noteHidden"] and "not a trained splat" in got["note"]
    assert got["back"] == "index.html?tour=tour%2F#a"
    assert got["goTo"] and np.allclose(got["after"]["pos"], [3.5, 1.0, 1.0]) and got["after"]["place"] == "Far end"
    assert got["after"]["hash"] == "#b"
    assert got["orbit"] == {"view": "orbit", "place": "From outside", "pressed": "true"}

    img = np.asarray(Image.open(tmp_path / "page.png").convert("RGB")).astype(int)
    h, w = img.shape[:2]

    def patch(x, y):
        return img[int(y * h) - 8:int(y * h) + 8, int(x * w) - 8:int(x * w) + 8].reshape(-1, 3).mean(axis=0)

    wall, left, right = patch(0.5, 0.45), patch(0.2, 0.93), patch(0.8, 0.93)
    assert wall[2] > wall[0] + 80 and wall[2] > wall[1] + 80, f"the wall ahead should be blue, is {wall}"
    assert left[0] > left[1] + 80 and left[0] > left[2] + 80, f"the floor on the left should be red, is {left}"
    assert right[1] > right[0] + 80 and right[1] > right[2] + 80, f"the floor on the right should be green, is {right}"
