"""The tile pyramid: enough pixels, no blur, no lean."""

import numpy as np
import pytest
from PIL import Image

from mantis_tour.rig import Rig
from mantis_tour.tiles import (FACES, choose_levels, direction_to_equirect, face_direction, level_photo, make_tiles,
                               tiles_per_side)


@pytest.mark.parametrize("width, top", [(15520, 5120), (11904, 4096), (8192, 3072), (4096, 1536), (3000, 1024)])
def test_sharpest_level_keeps_every_pixel(width, top):
    levels = choose_levels(width)
    assert levels[0] == 1024 and levels[-1] == top
    assert levels[-1] >= width / np.pi * 0.95 or levels[-1] == 1024
    for small, large in zip(levels, levels[1:]):
        assert large / small <= 2.6                     # the viewer never has to shrink a tile much
        assert large % 512 == 0


def striped(width, period):
    """Upright stripes `period` pixels wide: the finest thing a photo of this size can hold is 2."""
    row = ((np.arange(width) // (period // 2)) % 2 * 200 + 25).astype(np.uint8)
    return Image.fromarray(np.broadcast_to(row[None, :, None], (width // 2, width, 3)).copy(), "RGB")


def test_fine_detail_survives(tmp_path):
    striped(4096, 4).save(tmp_path / "p.png")
    info = make_tiles(tmp_path / "p.png", tmp_path / "out")
    face, n = info["levels"][-1]["faceSize"], info["levels"][-1]["tiles"]
    assert face == 1536
    mid = n // 2
    tile = np.asarray(Image.open(tmp_path / "out" / f"l{face}" / f"f_{mid}_{mid}.webp").convert("L"), float)
    assert tile.shape == (512, 512)
    middle = tile[200:300, 200:300]                     # the centre of the photo, where a face is thinnest
    assert np.percentile(middle, 95) - np.percentile(middle, 5) > 110


def landmarks(width):
    """A photo that says where every pixel points: direction written as colour."""
    theta = (0.5 - (np.arange(width) + 0.5) / width) * 2 * np.pi
    phi = (0.5 - (np.arange(width // 2) + 0.5) / (width // 2)) * np.pi
    d = np.stack([np.cos(phi)[:, None] * np.cos(theta), np.cos(phi)[:, None] * np.sin(theta),
                  np.broadcast_to(np.sin(phi)[:, None], (width // 2, width))], axis=-1)
    return d


def test_leaning_camera_is_straightened(tmp_path):
    """Take a photo with the tripod leaning 3 degrees; the tiles must come out as if it stood upright."""
    from scipy.spatial.transform import Rotation
    rig = Rig(camera_yaw_deg=40.0, photo_is_level=False)
    pose = (Rotation.from_euler("z", 25, degrees=True) * Rotation.from_euler("xy", [2.0, -2.2], degrees=True)).as_matrix()
    _, heading = rig.camera_pose(np.zeros(3), pose)
    turn = rig.photo_turn(pose, heading)
    assert turn is not None and np.allclose(turn @ turn.T, np.eye(3))
    # what the leaning camera records: for every pixel, the world direction it really sees
    camera = pose @ Rotation.from_euler("z", 40, degrees=True).as_matrix()
    world = landmarks(1024) @ camera.T
    Image.fromarray(np.round((world * 0.5 + 0.5) * 255).astype(np.uint8), "RGB").save(tmp_path / "p.png")
    make_tiles(tmp_path / "p.png", tmp_path / "out", turn=turn, quality=100)
    h = np.radians(heading)
    off = []
    for face in FACES:
        got = np.asarray(Image.open(tmp_path / "out" / "l1024" / f"{face}_0_0.webp").convert("RGB"), float) / 255 * 2 - 1
        k = (np.arange(1024) + 0.5) / 512 - 1
        x, y, z = face_direction(face, *np.meshgrid(k, k))
        d = np.stack([np.cos(h) * x - np.sin(h) * y, np.sin(h) * x + np.cos(h) * y, z], axis=-1)
        d /= np.linalg.norm(d, axis=-1, keepdims=True)
        off.append(np.degrees(np.median(np.linalg.norm(got - d, axis=-1))))
    assert max(off) < 0.6                               # colour steps alone are about half a degree; the lean was 3
    # the smaller upright copy agrees
    up = np.asarray(Image.open(level_photo(tmp_path / "p.png", turn, tmp_path / "u.png")).convert("RGB"), float) / 255 * 2 - 1
    want = landmarks(1024) @ Rotation.from_euler("z", heading, degrees=True).as_matrix().T
    assert np.degrees(np.median(np.linalg.norm(up - want, axis=-1))) < 0.6


def test_level_photo_is_left_alone():
    from scipy.spatial.transform import Rotation
    lean = Rotation.from_euler("x", 2, degrees=True).as_matrix()
    assert Rig().photo_turn(lean, 0.0) is None                              # the camera straightened it already
    assert Rig(photo_is_level=False).photo_turn(np.eye(3), 0.0) is None     # nothing to straighten


def test_packed_copy_holds_the_same_tiles(tmp_path):
    import json
    from mantis_tour.pack import pack_tour
    striped(4096, 16).save(tmp_path / "p.png")
    tour = tmp_path / "tour"
    info = make_tiles(tmp_path / "p.png", tour / "panos" / "01-a")
    (tour / "panos" / "01-a" / "thumb.jpg").write_bytes(b"thumb")
    (tour / "tour.json").write_text(json.dumps({"panos": [{"id": "01-a", "tiles": info}]}))
    pack_tour(tour, tmp_path / "packed")
    got = json.loads((tmp_path / "packed" / "tour.json").read_text())
    level = got["panos"][0]["tiles"]["levels"][-1]
    folder = f"panos/01-a/l{level['faceSize']}"
    n = level["tiles"]
    for face in FACES:
        edges = level["packed"][face]
        data = (tmp_path / "packed" / folder / f"{face}.pack").read_bytes()
        assert len(edges) == n * n + 1 and edges[-1] == len(data) and data[:4] != b"RIFF"
        for i, (a, b) in enumerate(zip(edges, edges[1:])):
            assert data[a:b] == (tour / folder / f"{face}_{i // n}_{i % n}.webp").read_bytes()
    assert "packed" not in got["panos"][0]["tiles"]["levels"][0]                    # one tile a face: nothing to gather
    assert (tmp_path / "packed" / "panos" / "01-a" / "l1024" / "f_0_0.webp").exists()
    assert (tmp_path / "packed" / "panos" / "01-a" / "thumb.jpg").read_bytes() == b"thumb"
