"""Addresses that never change, earlier builds, and compressed text: what makes a second visit quick."""

import gzip
import json
import os
import re
import shutil
import threading
import time

import pytest
from conftest import copy_ready_tour, start, upload_job

from mantis_server.builds import read_build

PAGE = "/t/Acme/Flat%201/"
TILE = "panos/p1/2/0_0.webp"
NOTES = {"format": "mantis-notes", "version": 1, "details": {"title": "Named by the owner"}, "notes": [],
         "places": {}, "measures": []}


def put_file(folder, rel: str, data: bytes) -> None:
    """Add a file as if the build had written it, which is before tour.json."""
    target = folder / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    before = (folder / "tour.json").stat().st_mtime - 5
    os.utime(target, (before, before))


def files_of(visitor, page: str = PAGE) -> str:
    """Where the page says its files are."""
    answer = visitor.get(page)
    assert answer.status == 200 and answer.headers["cache-control"] == "no-cache"
    where = re.search(r'<html[^>]* data-tour="(b/[0-9a-f]{12}/)"', answer.body.decode())
    assert where, answer.body[:300]
    return page + where[1]


def staged_build(server, source, name: str, tile: bytes):
    """A finished build waiting in the scratch folder, the way the queue leaves it."""
    staged = server.settings.work_dir / name / "tour"
    shutil.copytree(source, staged)
    (staged / "tour.json").touch()
    put_file(staged, TILE, tile)
    return staged


def publish(server, source, name: str, tile: bytes) -> None:
    live = server.settings.tours_dir / "Acme" / "Flat 1"
    server.app.state.queue._publish(staged_build(server, source, name, tile), live, "Acme", "Flat 1")


@pytest.fixture
def tour(server, built_tour):
    copy_ready_tour(server.settings, built_tour, "Acme", "Flat 1")
    live = server.settings.tours_dir / "Acme" / "Flat 1"
    (live / "annotations.json").unlink(missing_ok=True)
    put_file(live, TILE, b"old tile" * 1000)
    return server


def forever(answer) -> bool:
    return "immutable" in (answer.headers["cache-control"] or "")


def test_files_of_a_build_are_kept_for_a_year(tour):
    visitor = tour.anyone()
    files = files_of(visitor)
    for rel in (TILE, "tour.json"):
        answer = visitor.get(files + rel)
        assert answer.status == 200
        assert answer.headers["cache-control"] == "public, max-age=31536000, immutable"
        again = visitor.get(files + rel, headers={"If-None-Match": answer.headers["etag"]})
        assert again.status == 304 and again.body == b"" and forever(again)
    assert visitor.get(files + TILE).body == b"old tile" * 1000
    # the address without a build still works, and still asks each time
    old = visitor.get(PAGE + "tour/" + TILE)
    assert old.status == 200 and old.headers["cache-control"] == "no-cache"


def test_what_the_owner_changes_is_never_kept(tour):
    visitor, staff = tour.anyone(), tour.staff()
    files = files_of(visitor)
    none = visitor.get(files + "annotations.json")
    assert none.status == 404 and none.headers["cache-control"] == "no-store"
    api = "/api/tours/Acme/Flat%201/annotations"
    assert staff.put(api, json_body={"revision": "0", "annotations": NOTES}).status == 200
    answer = visitor.get(files + "annotations.json")
    assert answer.json()["details"]["title"] == "Named by the owner"
    assert answer.headers["cache-control"] == "no-cache" and answer.headers["etag"]
    # saving notes does not make another build of it
    assert files_of(visitor) == files


def test_a_tour_from_before_there_were_ids_has_a_steady_one(tour):
    live = tour.settings.tours_dir / "Acme" / "Flat 1"
    files = files_of(tour.anyone())
    assert files_of(tour.staff()) == files
    # the same after a restart, and for a copy of the folder
    again = start(tour.settings.data)
    try:
        assert files_of(again.anyone()) == files
    finally:
        again.stop()
    copy_ready_tour(tour.settings, live, "Acme", "Copy")
    assert files_of(tour.anyone(), "/t/Acme/Copy/").rsplit("/", 2)[1] == files.rsplit("/", 2)[1]


def test_a_file_put_in_after_the_build_is_asked_about_each_time(tour):
    """A splat is added to a finished tour, and a better one may take its place under the same name."""
    visitor = tour.anyone()
    live = tour.settings.tours_dir / "Acme" / "Flat 1"
    files = files_of(visitor)
    (live / "splat.spz").write_bytes(b"first")
    assert visitor.get(files + "splat.spz").headers["cache-control"] == "no-cache"
    # once tour.json is written again, even with the same words in it, the tour has a new address
    time.sleep(0.05)
    (live / "tour.json").write_bytes((live / "tour.json").read_bytes())
    fresh = files_of(visitor)
    assert fresh != files and forever(visitor.get(fresh + "splat.spz"))
    stale = visitor.get(files + "splat.spz")
    assert stale.status == 410 and stale.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("rest", [
    "b/{id}/../../../../mantis.db", "b/{id}/%2e%2e/%2e%2e/%2e%2e/mantis.db", "b/{id}/..%2f..%2f..%2fsecret.key",
    "b/{id}/%2e%2e%5c%2e%2e%5c%2e%2e%5csecret.key", "b/{id}//etc/passwd", "b/{id}/panos", "b/{id}/",
    "b/{id}/missing.json", "b/{id}/.hidden", "b/{id}/way-out/secret.key", "b/../tour.json", "b/%2e%2e/tour.json",
    "b/..%2f..%2fFlat 2/tour.json", "b/%2e%2e%2f%2e%2e%2f%2e%2e%2ftours%2fAcme%2fFlat%202/tour.json",
    "b/./tour.json", "b//tour.json", "b/{ID}/tour.json", "b/{id}%0a/tour.json", "b/{id}0/tour.json",
    "b/latest/tour.json",
])
def test_nothing_outside_a_build_is_served(tour, rest):
    live = tour.settings.tours_dir / "Acme" / "Flat 1"
    (live / ".hidden").write_text("hidden")
    (live / "way-out").symlink_to(tour.settings.data, target_is_directory=True)
    build = read_build(live)[0]
    answer = tour.anyone().get(PAGE + rest.replace("{id}", build).replace("{ID}", build.upper()).replace(" ", "%20"))
    assert answer.status == 404, (rest, answer)
    assert not forever(answer) and len(answer.body) < 2000 and b"hidden" not in answer.body


def test_unknown_builds_and_tours_fail_without_being_remembered(tour):
    visitor = tour.anyone()
    gone = visitor.get(PAGE + "b/0123456789ab/tour.json")
    assert gone.status == 410 and gone.headers["cache-control"] == "no-store" and "rebuilt" in gone.json()["detail"]
    nobody = visitor.get("/t/Acme/Nope/b/0123456789ab/tour.json")
    assert nobody.status == 404 and nobody.headers["cache-control"] == "no-store"


def test_a_page_opened_before_a_rebuild_keeps_its_own_files(tour, built_tour):
    visitor, staff = tour.anyone(), tour.staff()
    first = files_of(visitor)
    publish(tour, built_tour, "two", b"new tile" * 1000)
    second = files_of(visitor)
    assert second != first
    assert visitor.get(first + TILE).body == b"old tile" * 1000 and forever(visitor.get(first + TILE))
    assert visitor.get(second + TILE).body == b"new tile" * 1000 and forever(visitor.get(second + TILE))
    assert visitor.get(PAGE + "tour/" + TILE).body == b"new tile" * 1000
    # notes saved after the rebuild reach the page that is still on the earlier build
    api = "/api/tours/Acme/Flat%201/annotations"
    assert staff.put(api, json_body={"revision": "0", "annotations": NOTES}).status == 200
    notes = visitor.get(first + "annotations.json")
    assert notes.json()["details"]["title"] == "Named by the owner" and notes.headers["cache-control"] == "no-cache"

    # two builds are kept: the next one pushes the first out
    publish(tour, built_tour, "three", b"third tile")
    assert visitor.get(first + TILE).status == 410
    assert visitor.get(second + TILE).body == b"new tile" * 1000
    assert visitor.get(files_of(visitor) + "annotations.json").status == 200
    assert len(list((tour.settings.previous_dir / "Acme" / "Flat 1").iterdir())) == 1
    assert [t["apartment"] for t in staff.get("/api/tours").json()] == ["Flat 1"]      # no extra tours in the list


def test_a_real_rebuild_gets_a_new_address(server, sim_job):
    staff, visitor = server.staff(), server.anyone()
    upload_job(staff, sim_job, "Keep", "Flat 1")
    addresses = []
    for _ in range(2):
        assert staff.post("/api/jobs/Keep/Flat%201/finish").status == 200
        time.sleep(0.3)
        assert server.wait_for(staff, "Keep", "Flat 1", ("built", "failed"))["status"] == "built"
        addresses.append(files_of(visitor, "/t/Keep/Flat%201/"))
    assert addresses[0] != addresses[1]
    for files in addresses:
        answer = visitor.get(files + "tour.json")
        assert answer.status == 200 and forever(answer)


def test_builds_no_longer_needed_are_removed_at_the_start(tour, built_tour):
    visitor = tour.anyone()
    first = files_of(visitor)
    publish(tour, built_tour, "two", b"new")
    previous = tour.settings.previous_dir / "Acme"
    shutil.copytree(built_tour, previous / "Flat 1" / "0123456789ab")
    os.utime(previous / "Flat 1" / "0123456789ab" / "tour.json", (1000, 1000))
    shutil.copytree(built_tour, previous / "Deleted" / "0123456789ab")
    tour.stop()
    again = start(tour.settings.data)
    try:
        assert [b.name for b in (previous / "Flat 1").iterdir()] == [first.rsplit("/", 2)[1]]
        assert not (previous / "Deleted").exists()
        assert again.anyone().get(first + TILE).status == 200
        # a tour deleted by hand is gone at every address, and does not come back with the next build
        shutil.rmtree(again.settings.tours_dir / "Acme" / "Flat 1")
        assert again.anyone().get(first + TILE).status == 404
        publish(again, built_tour, "four", b"fourth")
        assert again.anyone().get(first + TILE).status == 410
    finally:
        again.stop()


def test_a_folder_windows_will_not_move_is_copied_over(tour, built_tour, monkeypatch):
    """Stands in for Windows, where a folder cannot be renamed while one of its files is being read."""
    import mantis_server.builds as builds
    visitor = tour.anyone()
    first = files_of(visitor)
    live = tour.settings.tours_dir / "Acme" / "Flat 1"
    really = os.replace

    def replace(source, target):
        if str(source) == str(live):
            raise PermissionError("in use")
        if str(target) == str(live / "tour.json"):
            # everything else is in place by now, and the address is still the first build's
            assert (live / TILE).read_bytes() == b"new tile"
            assert not forever(visitor.get(first + TILE))
        return really(source, target)

    monkeypatch.setattr(builds.os, "replace", replace)
    monkeypatch.setattr(builds.time, "sleep", lambda _s: None)
    publish(tour, built_tour, "two", b"new tile")
    second = files_of(visitor)
    assert second != first
    assert visitor.get(first + TILE).body == b"old tile" * 1000
    assert visitor.get(second + TILE).body == b"new tile" and forever(visitor.get(second + TILE))


def test_reading_while_rebuilds_are_published_never_mixes_them(tour, built_tour):
    """What a browser is told to keep for a year must be that build's own file, whatever the timing."""
    builds = {}                               # address -> what its tile must say
    wrong, reads = [], [0]
    done = threading.Event()
    builds[files_of(tour.anyone())] = b"old tile" * 1000

    def read():
        visitor = tour.anyone()
        while not done.is_set():
            for files, tile in list(builds.items())[-2:]:
                answer = visitor.get(files + TILE)
                reads[0] += 1
                if forever(answer) and answer.body != tile or answer.status not in (200, 410):
                    wrong.append((files, answer))

    readers = [threading.Thread(target=read) for _ in range(4)]
    for reader in readers:
        reader.start()
    try:
        for i in range(25):
            tile = f"tile of build {i}".encode() * 700
            publish(tour, built_tour, f"n{i}", tile)
            builds[files_of(tour.anyone())] = tile
    finally:
        done.set()
        for reader in readers:
            reader.join()
    assert len(builds) == 26 and reads[0] > 50
    assert not wrong, wrong[:3]


def test_a_swap_between_choosing_and_opening_a_file_is_noticed(tour, built_tour, monkeypatch):
    import mantis_server.app as app
    visitor = tour.anyone()
    files = files_of(visitor)
    send_file, when = app._BuildFile.__call__, {}

    async def late(self, scope, receive, send):
        between = when.pop("between", None)   # the rebuild is published at the worst moment
        if between:
            between()
        await send_file(self, scope, receive, send)

    monkeypatch.setattr(app._BuildFile, "__call__", late)
    when["between"] = lambda: publish(tour, built_tour, "two", b"new tile")
    answer = visitor.get(files + TILE)
    assert answer.status == 200 and answer.body == b"old tile" * 1000 and forever(answer)

    when["between"] = lambda: shutil.rmtree(tour.settings.previous_dir / "Acme" / "Flat 1")
    answer = visitor.get(files + TILE)
    assert answer.status == 410 and answer.headers["cache-control"] == "no-store"


def test_text_is_sent_packed_and_pictures_are_not(tour):
    visitor = tour.anyone()
    files = files_of(visitor)
    live = tour.settings.tours_dir / "Acme" / "Flat 1"
    for name in ("a.webp", "a.png", "a.jpg", "a.bin"):
        put_file(live, name, b"the same words again and again " * 500)
    packs = {"Accept-Encoding": "gzip, deflate, br"}
    for path in (files + "tour.json", PAGE + "tour/tour.json", "/viewer/src/main.js", "/viewer/src/style.css", PAGE):
        plain, packed = visitor.get(path), visitor.get(path, headers=packs)
        assert packed.headers["content-encoding"] == "gzip", path
        assert gzip.decompress(packed.body) == plain.body and len(packed.body) < len(plain.body) / 2
        assert plain.headers["content-encoding"] is None
        assert "accept-encoding" in packed.headers["vary"].lower() and "accept-encoding" in plain.headers["vary"].lower()
        assert packed.headers["cache-control"] == plain.headers["cache-control"]
        if packed.headers["etag"]:
            assert visitor.get(path, headers={**packs, "If-None-Match": packed.headers["etag"]}).status == 304
    for name in ("a.webp", "a.png", "a.jpg", "a.bin"):
        answer = visitor.get(files + name, headers=packs)
        assert answer.headers["content-encoding"] is None and forever(answer)
        assert answer.body == (live / name).read_bytes() and int(answer.headers["content-length"]) == len(answer.body)
    refused = visitor.get(files + "tour.json", headers={"Accept-Encoding": "gzip;q=0"})
    assert refused.headers["content-encoding"] is None and refused.json()["format"] == "mantis-tour"


def test_part_of_a_file_is_still_the_right_part(tour):
    visitor = tour.anyone()
    files = files_of(visitor)
    whole = visitor.get(files + "tour.json").body
    for path in (files + "tour.json", PAGE + "tour/tour.json"):
        part = visitor.get(path, headers={"Range": "bytes=10-2009", "Accept-Encoding": "gzip"})
        assert part.status == 206 and part.headers["content-encoding"] is None
        assert part.body == whole[10:2010] and part.headers["content-range"] == f"bytes 10-2009/{len(whole)}"
    beyond = visitor.get(files + "tour.json", headers={"Range": "bytes=99999999-"})
    assert beyond.status == 416 and not forever(beyond)


def test_the_viewers_own_files_are_asked_about_each_time(tour):
    for path in ("/viewer/src/main.js", "/app/favicon.svg"):
        answer = tour.anyone().get(path)
        assert answer.status == 200 and answer.headers["cache-control"] == "no-cache" and answer.headers["etag"]


def test_the_link_preview_picture_can_be_opened(tour):
    live = tour.settings.tours_dir / "Acme" / "Flat 1"
    about = json.loads((live / "tour.json").read_text())
    for pano in about["panos"]:
        pano["thumb"] = "thumb.jpg"
        put_file(live, f"panos/{pano['id']}/thumb.jpg", b"picture")
    (live / "tour.json").write_text(json.dumps(about))
    visitor = tour.anyone()
    picture = re.search(r'og:image" content="http://[^/]+(/[^"]+)"', visitor.get(PAGE).body.decode())[1]
    assert visitor.get(picture).body == b"picture"
    assert visitor.get(tour.staff().get("/api/tours").json()[0]["cover_url"]).body == b"picture"
