"""The phone app's capture record gives the photo times and their order."""

import json

from mantis_tour.photos import apply_capture, list_photos


def _job(tmp_path, stops, files):
    photos = tmp_path / "photos"
    photos.mkdir()
    for name in files:
        (photos / name).write_bytes(b"not a real picture")
    (tmp_path / "capture.json").write_text(json.dumps({"format": "mantis-capture", "version": 1, "stops": stops}))
    return list_photos(photos)


def _stop(i, name, ms, status="KEPT"):
    return {"id": i, "status": status, "fileName": name, "requested": {"wallMs": ms - 400}, "accepted": {"wallMs": ms}}


def test_times_and_order_come_from_the_phone(tmp_path):
    # the camera's clock is a day off and counts whole seconds; the second photo was taken again
    names = ["IMG_20261223_101500_00_001.jpg", "IMG_20261223_101547_00_003.jpg", "IMG_20261223_101620_00_004.jpg"]
    stops = [_stop(1, names[0], 1_798_100_000_250), _stop(2, "IMG_20261223_101530_00_002.jpg", 1_798_100_030_100, "RETAKEN"),
             _stop(3, names[1], 1_798_100_047_900), _stop(4, names[2], 1_798_100_080_010)]
    photos = _job(tmp_path, stops, names)
    said = apply_capture(photos, tmp_path / "capture.json")
    assert "3 photos" in said
    assert [p.name for p in photos] == names
    assert [round(p.camera_time, 3) for p in photos] == [1_798_100_000.25, 1_798_100_047.9, 1_798_100_080.01]


def test_a_photo_stitched_at_the_office_is_found_by_its_stem(tmp_path):
    stops = [_stop(1, "IMG_20261223_101500_00_001.insp", 5_000_000), _stop(2, "IMG_20261223_101547_00_002.insp", 5_047_000)]
    photos = _job(tmp_path, stops, ["IMG_20261223_101500_00_001.jpg", "IMG_20261223_101547_00_002.jpg"])
    assert apply_capture(photos, tmp_path / "capture.json")
    assert [p.camera_time for p in photos] == [5000.0, 5047.0]


def test_two_clocks_are_never_mixed(tmp_path):
    stops = [_stop(1, "IMG_20261223_101500_00_001.jpg", 5_000_000)]
    photos = _job(tmp_path, stops, ["IMG_20261223_101500_00_001.jpg", "IMG_20261223_101547_00_002.jpg"])
    before = [p.camera_time for p in photos]
    said = apply_capture(photos, tmp_path / "capture.json")
    assert "does not list 1 of the 2" in said
    assert [p.camera_time for p in photos] == before


def test_a_file_that_is_not_a_capture_record_is_ignored(tmp_path):
    photos = _job(tmp_path, [], ["IMG_20261223_101500_00_001.jpg"])
    (tmp_path / "capture.json").write_text("{not json")
    assert apply_capture(photos, tmp_path / "capture.json") is None
