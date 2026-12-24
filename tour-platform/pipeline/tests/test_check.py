"""The job checker and the rig measurement, on simulated scans where the answer is known."""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from mantis_tour.calibrate import CalibrationError, calibrate
from mantis_tour.check import check_job, sniff_path
from mantis_tour.cloud import Cloud, read_ply, write_ply
from mantis_tour.rig import Rig
from mantis_tour.simulate import simulate
from mantis_tour.trajectory import read_tum


@pytest.fixture(scope="module")
def job(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("checkjob")
    simulate(folder, pano_width=1024, density=2500, quiet=True)
    return folder


def _levels(report, about=None):
    return [f.level for f in report.findings if about is None or f.about == about]


def test_a_good_job_is_ready(job):
    report = check_job(job)
    assert report.problems == 0
    data = report.to_json()
    assert data["ready"] and data["facts"]["stops"] == len(json.loads((job / "truth.json").read_text())["photos"])
    assert data["facts"]["matching"]["placed"] == data["facts"]["photos"]["count"]
    assert data["facts"]["cloud"]["colour"] is True


def test_missing_pieces_are_named(job, tmp_path):
    bare = tmp_path / "bare"
    bare.mkdir()
    report = check_job(bare)
    texts = " ".join(f.text for f in report.findings if f.level == "problem")
    assert "no scan path" in texts and "no photos folder" in texts

    # photos that are not 360 photos
    from PIL import Image
    odd = tmp_path / "odd"
    shutil.copytree(job, odd)
    for p in sorted((odd / "photos").iterdir())[:2]:
        Image.new("RGB", (800, 600)).save(p)
    assert any("twice as wide" in f.text for f in check_job(odd).findings if f.level == "problem")


def test_a_cloud_from_another_scan_is_caught(job, tmp_path):
    laspy = pytest.importorskip("laspy")
    moved = tmp_path / "moved"
    shutil.copytree(job, moved)
    cloud = read_ply(moved / "cloud.ply")
    (moved / "cloud.ply").unlink()
    header = laspy.LasHeader(point_format=2, version="1.2")
    header.scales = [0.001] * 3
    las = laspy.LasData(header)
    las.x, las.y, las.z = cloud.xyz[:, 0] + 40.0, cloud.xyz[:, 1], cloud.xyz[:, 2]
    las.write(moved / "cloud.las")
    assert any("not in the same coordinates" in f.text for f in check_job(moved).findings)


@pytest.mark.parametrize("layout", ["w first, nanoseconds, commas", "milliseconds, extra columns"])
def test_an_unknown_path_layout_is_worked_out(job, tmp_path, layout):
    d = np.loadtxt(job / "trajectory.txt")
    t, xyz, q = d[:, 0], d[:, 1:4], d[:, 4:8]
    out = tmp_path / "path.csv"
    if layout.startswith("w first"):
        table = np.column_stack([np.arange(len(d)), t * 1e9, q[:, 3], q[:, 0], q[:, 1], q[:, 2], xyz])
        lines = ["frame,stamp,qw,qx,qy,qz,x,y,z"] + [",".join(f"{v:.9f}" for v in row) for row in table]
    else:
        table = np.column_stack([t * 1e3, xyz, q, np.full(len(d), 0.5)])
        lines = ["% exported path"] + [" ".join(f"{v:.9f}" for v in row) for row in table]
    out.write_text("\n".join(lines))
    found, traj = sniff_path(out)
    assert found.time_unit == ("ns" if layout.startswith("w first") else "ms")
    assert found.quat_order == ("w x y z" if layout.startswith("w first") else "x y z w")
    want = read_tum(job / "trajectory.txt")
    assert np.abs(traj.t - want.t).max() < 1e-5
    assert np.abs(traj.xyz - want.xyz).max() < 1e-6
    # the same rotation, whichever sign the four numbers carry
    assert np.abs(np.abs((traj.quat * want.quat).sum(axis=1)) - 1).max() < 1e-6


def test_the_rig_is_measured_from_the_scan(job, tmp_path):
    """The simulated camera sits 17 cm above the scanner, turned 90 degrees; nobody tells the tool."""
    truth = Rig.load(job / "rig.json")
    scan = tmp_path / "scan"
    shutil.copytree(job, scan)
    (scan / "rig.json").unlink()
    rig, quality = calibrate(scan, max_photos=3, start=Rig(camera_offset=(0.0, 0.0, 0.12)), log=lambda *_: None)
    assert quality["sure"]
    assert abs((rig.camera_yaw_deg - truth.camera_yaw_deg + 180) % 360 - 180) < 0.6
    assert np.abs(np.array(rig.camera_offset) - np.array(truth.camera_offset)).max() < 0.03


def test_a_cloud_without_colour_cannot_measure_the_rig(job, tmp_path):
    grey = tmp_path / "grey"
    shutil.copytree(job, grey)
    cloud = read_ply(grey / "cloud.ply")
    write_ply(grey / "cloud.ply", Cloud(xyz=cloud.xyz, rgb=None))
    with pytest.raises(CalibrationError, match="no colour"):
        calibrate(grey, log=lambda *_: None)
