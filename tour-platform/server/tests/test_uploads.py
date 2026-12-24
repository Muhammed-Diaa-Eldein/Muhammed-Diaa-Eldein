"""The upload contract shared with the phone app: offsets, resuming, checksums, and safe paths."""

import hashlib
import os
import socket
import time

import pytest


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def job(server):
    staff = server.staff()
    made = staff.post("/api/jobs", json_body={"client": "Palm Hills", "apartment": "Flat 4", "title": "Garden flat"})
    assert made.status == 201
    return staff, "/api/jobs/Palm%20Hills/Flat%204", server.settings.jobs_dir / "Palm Hills" / "Flat 4"


def test_creating_a_job(server):
    staff = server.staff()
    made = staff.post("/api/jobs", json_body={"client": " Palm  Hills ", "apartment": "Flat 4", "title": "Garden flat"})
    assert made.status == 201
    body = made.json()
    assert (body["client"], body["apartment"], body["title"], body["status"]) == ("Palm Hills", "Flat 4", "Garden flat", "uploading")
    assert (server.settings.jobs_dir / "Palm Hills" / "Flat 4").is_dir()
    # asking again, even with other capitals, gives the same job and no second folder
    again = staff.post("/api/jobs", json_body={"client": "palm hills", "apartment": "FLAT 4"})
    assert again.status == 200 and again.json()["client"] == "Palm Hills"
    assert [p.name for p in server.settings.jobs_dir.iterdir()] == ["Palm Hills"]
    # a new apartment for the same client, typed with other capitals, goes in the same client folder
    other = staff.post("/api/jobs", json_body={"client": "PALM HILLS", "apartment": "Flat 5"})
    assert other.status == 201 and other.json()["client"] == "Palm Hills"

    listed = staff.get("/api/jobs").json()
    assert isinstance(listed, list) and {j["apartment"] for j in listed} == {"Flat 4", "Flat 5"}
    assert all(j["status"] == "uploading" and j["log"] == [] for j in listed)


@pytest.mark.parametrize("client, apartment", [
    ("../outside", "x"), ("x", "../../outside"), ("a/b", "x"), ("x", "a\\b"), ("..", "x"), (".", "x"),
    ("C:", "x"), ("CON", "x"), ("x", "nul"), (".git", "x"), ("x", "ends."), ("", "x"), ("x", "   "),
    ("x" * 200, "x"), ("x", None), ("x\x00y", "x"), (["list"], "x"),
])
def test_job_names_with_path_tricks_are_refused(server, client, apartment):
    answer = server.staff().post("/api/jobs", json_body={"client": client, "apartment": apartment})
    assert answer.status == 400, answer
    assert answer.json()["detail"]
    assert list(server.settings.jobs_dir.iterdir()) == []
    assert sorted(p.name for p in server.settings.data.iterdir()) == sorted(
        ["jobs", "tours", "logs", "work", "history", "mantis.db", "mantis.db-shm", "mantis.db-wal", "secret.key"])


def test_a_file_goes_up_in_pieces_and_resumes(job):
    staff, base, folder = job
    data = os.urandom(300_000)
    url = f"{base}/files/photos/IMG_0001.jpg"

    nothing = staff.head(url)
    assert nothing.status == 200 and nothing.headers["Upload-Offset"] == "0"

    first = staff.put(f"{url}?offset=0", data=data[:100_000])
    assert first.status == 200 and first.json() == {"offset": 100_000, "complete": False}
    assert staff.head(url).headers["Upload-Offset"] == "100000"
    assert not (folder / "photos" / "IMG_0001.jpg").exists()          # not a photo until it is whole
    assert (folder / "photos" / "IMG_0001.jpg.part").stat().st_size == 100_000

    # the wrong offset: too far ahead, behind, and a repeat of the first piece
    for wrong in (150_000, 50_000, 0):
        refused = staff.put(f"{url}?offset={wrong}", data=data[wrong:wrong + 10])
        assert refused.status == 409, wrong
        assert refused.json()["offset"] == 100_000 and refused.headers["Upload-Offset"] == "100000"
    assert staff.head(url).headers["Upload-Offset"] == "100000"       # and nothing was stored

    staff.put(f"{url}?offset=100000", data=data[100_000:200_000])
    last = staff.put(f"{url}?offset=200000", data=data[200_000:],
                     headers={"Upload-Complete": "1", "Upload-Sha256": sha(data)})
    assert last.status == 200 and last.json()["complete"] is True and last.json()["offset"] == 300_000
    assert (folder / "photos" / "IMG_0001.jpg").read_bytes() == data
    assert not (folder / "photos" / "IMG_0001.jpg.part").exists()

    done = staff.head(url)
    assert done.headers["Upload-Offset"] == "300000" and done.headers["Upload-Complete"] == "1"
    # sending it again from the start does not overwrite it: the answer says it is all there
    again = staff.put(f"{url}?offset=0", data=data)
    assert again.status == 409 and again.json()["offset"] == 300_000
    assert (folder / "photos" / "IMG_0001.jpg").read_bytes() == data

    detail = staff.get(base).json()
    assert detail["file_list"] == [{"path": "photos/IMG_0001.jpg", "size": 300_000, "complete": True}]
    assert detail["files"] == 1 and detail["bytes"] == 300_000


def test_a_wrong_checksum_removes_the_file(job):
    staff, base, folder = job
    data = os.urandom(50_000)
    url = f"{base}/files/cloud.ply"
    staff.put(f"{url}?offset=0", data=data[:20_000])
    bad = staff.put(f"{url}?offset=20000", data=data[20_000:],
                    headers={"Upload-Complete": "1", "Upload-Sha256": sha(b"something else")})
    assert bad.status == 422 and bad.json()["offset"] == 0
    assert "intact" in bad.json()["detail"]
    assert not (folder / "cloud.ply").exists() and not (folder / "cloud.ply.part").exists()
    assert staff.head(url).headers["Upload-Offset"] == "0"
    # in one piece the checksum is worked out as the bytes arrive
    bad = staff.put(f"{url}?offset=0", data=data, headers={"Upload-Complete": "1", "Upload-Sha256": sha(b"x")})
    assert bad.status == 422 and not (folder / "cloud.ply").exists()
    good = staff.put(f"{url}?offset=0", data=data, headers={"Upload-Complete": "1", "Upload-Sha256": sha(data).upper()})
    assert good.status == 200 and good.json()["sha256"] == sha(data)
    assert (folder / "cloud.ply").read_bytes() == data
    # a checksum that is not a checksum
    assert staff.put(f"{base}/files/x.txt?offset=0", data=b"x", headers={"Upload-Sha256": "abc"}).status == 400


def test_completing_with_an_empty_last_request(job):
    staff, base, folder = job
    data = os.urandom(10_000)
    url = f"{base}/files/trajectory.txt"
    staff.put(f"{url}?offset=0", data=data)
    closing = staff.put(f"{url}?offset=10000", data=b"", headers={"Upload-Complete": "1", "Upload-Sha256": sha(data)})
    assert closing.status == 200 and closing.json()["complete"] is True
    assert (folder / "trajectory.txt").read_bytes() == data
    # saying it again is harmless
    assert staff.put(f"{url}?offset=10000", data=b"", headers={"Upload-Complete": "1", "Upload-Sha256": sha(data)}).status == 200
    # an empty file is a file too
    assert staff.put(f"{base}/files/marks.txt?offset=0", data=b"", headers={"Upload-Complete": "1"}).status == 200
    assert (folder / "marks.txt").read_bytes() == b""


def test_a_dropped_connection_keeps_what_arrived(job, server):
    staff, base, folder = job
    data = os.urandom(400_000)
    url = f"{base}/files/photos/dropped.jpg"
    # say 400,000 bytes are coming, send 150,000, and cut the line
    with socket.create_connection(("127.0.0.1", server.port)) as raw:
        raw.sendall((f"PUT {url}?offset=0 HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {staff.token}\r\n"
                     f"Content-Length: {len(data)}\r\nUpload-Complete: 1\r\nUpload-Sha256: {sha(data)}\r\n\r\n").encode())
        raw.sendall(data[:150_000])
        time.sleep(0.5)
    deadline = time.time() + 10
    while time.time() < deadline:
        offset = int(staff.head(url).headers["Upload-Offset"])
        if offset == 150_000:
            break
        time.sleep(0.1)
    assert offset == 150_000
    assert not (folder / "photos" / "dropped.jpg").exists()           # cut short, so not complete
    rest = staff.put(f"{url}?offset={offset}", data=data[offset:],
                     headers={"Upload-Complete": "1", "Upload-Sha256": sha(data)})
    assert rest.status == 200 and rest.json()["complete"] is True
    assert (folder / "photos" / "dropped.jpg").read_bytes() == data


def test_a_new_request_takes_over_from_a_stuck_one(job, server):
    """The phone changes network mid-upload: the old request hangs, the new one must not wait for it."""
    staff, base, folder = job
    data = os.urandom(200_000)
    url = f"{base}/files/photos/stuck.jpg"
    stuck = socket.create_connection(("127.0.0.1", server.port))
    try:
        stuck.sendall((f"PUT {url}?offset=0 HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {staff.token}\r\n"
                       f"Content-Length: {len(data)}\r\n\r\n").encode())
        stuck.sendall(data[:60_000])
        time.sleep(0.5)
        assert staff.head(url).headers["Upload-Offset"] == "60000"
        fresh = staff.put(f"{url}?offset=60000", data=data[60_000:], headers={"Upload-Complete": "1", "Upload-Sha256": sha(data)})
        assert fresh.status == 200
        # the old request wakes up and sends more: it must not be stored
        stuck.sendall(data[60_000:120_000])
        time.sleep(0.5)
    finally:
        stuck.close()
    assert (folder / "photos" / "stuck.jpg").read_bytes() == data


@pytest.mark.parametrize("path", [
    "../escape.txt", "../../escape.txt", "photos/../../escape.txt", "photos/../../../escape.txt",
    "%2e%2e/escape.txt", "photos/%2e%2e/%2e%2e/escape.txt", "..%2fescape.txt", "photos/..%5c..%5cescape.txt",
    "photos%5c..%5c..%5cescape.txt", "/etc/escape.txt", "//escape.txt", "c:/escape.txt", "C:%5cescape.txt",
    "photos//x.jpg", "photos/./x.jpg", ".hidden", "photos/.htaccess", "x.part", "nul", "photos/aux.jpg",
    "a/b/c/d/e/f/g.txt", "bad%00name.txt", "what%3F.txt", "trailing./x.txt",
])
def test_file_paths_with_tricks_are_refused(job, server, path):
    staff, base, folder = job
    before = sorted(p for p in server.settings.data.parent.rglob("*") if "mantis.db" not in p.name)
    put = staff.put(f"{base}/files/{path}?offset=0", data=b"escaped", headers={"Upload-Complete": "1"})
    assert put.status in (400, 404), (path, put)
    assert staff.head(f"{base}/files/{path}").status in (400, 404)
    assert staff.delete(f"{base}/files/{path}").status in (400, 404)
    after = sorted(p for p in server.settings.data.parent.rglob("*") if "mantis.db" not in p.name)
    assert before == after, "something was written"
    assert list(folder.iterdir()) == []


def test_tricks_in_the_job_part_of_the_address(job, server):
    staff, _base, _folder = job
    for address in ("/api/jobs/../Flat%204/files/x.txt", "/api/jobs/Palm%20Hills/../files/x.txt",
                    "/api/jobs/%2e%2e/%2e%2e/files/x.txt", "/api/jobs/Palm%20Hills/..%2f..%2f/files/x.txt",
                    "/api/jobs/Nobody/Nothing/files/x.txt"):
        answer = staff.put(address + "?offset=0", data=b"escaped")
        assert answer.status in (400, 404), (address, answer)
    assert not any(p.name == "x.txt" for p in server.settings.data.parent.rglob("*"))


def test_bad_offsets(job):
    staff, base, _folder = job
    assert staff.put(f"{base}/files/x.txt?offset=-1", data=b"x").status == 400
    assert staff.put(f"{base}/files/x.txt?offset=abc", data=b"x").status == 400
    assert staff.put(f"{base}/files/x.txt?offset=5", data=b"x").json()["offset"] == 0


def test_a_file_cannot_replace_a_folder_or_sit_under_a_file(job):
    staff, base, folder = job
    staff.put(f"{base}/files/photos/a.jpg?offset=0", data=b"a", headers={"Upload-Complete": "1"})
    assert staff.put(f"{base}/files/photos?offset=0", data=b"x").status == 409
    assert staff.put(f"{base}/files/photos/a.jpg/inner.txt?offset=0", data=b"x").status == 409
    assert (folder / "photos" / "a.jpg").read_bytes() == b"a"


def test_removing_a_file(job):
    staff, base, folder = job
    staff.put(f"{base}/files/photos/a.jpg?offset=0", data=b"abc", headers={"Upload-Complete": "1"})
    staff.put(f"{base}/files/photos/b.jpg?offset=0", data=b"abc")
    assert staff.delete(f"{base}/files/photos/a.jpg").status == 200
    assert staff.delete(f"{base}/files/photos/b.jpg").status == 200          # an unfinished one goes too
    assert staff.delete(f"{base}/files/photos/a.jpg").status == 404
    assert not (folder / "photos").exists()                                  # the empty folder is tidied away
    assert staff.head(f"{base}/files/photos/a.jpg").headers["Upload-Offset"] == "0"


def test_no_room_on_the_disk(tmp_path):
    from conftest import start
    running = start(tmp_path / "data", min_free_bytes=10 ** 18)
    try:
        staff = running.staff()
        staff.post("/api/jobs", json_body={"client": "A", "apartment": "B"})
        answer = staff.put("/api/jobs/A/B/files/x.bin?offset=0", data=b"x" * 1000)
        assert answer.status == 507 and "disk space" in answer.json()["detail"]
        assert list((running.settings.jobs_dir / "A" / "B").iterdir()) == []
    finally:
        running.stop()


def test_a_big_file_is_streamed_to_disk(job):
    """48 MB sent as one request body: the server's memory must not grow by anything like that."""
    resource = pytest.importorskip("resource")           # Windows has no such counter
    staff, base, folder = job
    piece = os.urandom(1024 * 1024)
    digest = hashlib.sha256()
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", staff.port, timeout=60)
    conn.putrequest("PUT", f"{base}/files/cloud.las?offset=0")
    conn.putheader("Authorization", f"Bearer {staff.token}")
    conn.putheader("Content-Length", str(48 * len(piece)))
    conn.putheader("Upload-Complete", "1")
    conn.endheaders()
    for _ in range(48):
        conn.send(piece)
        digest.update(piece)
    answer = conn.getresponse()
    body = answer.read()
    conn.close()
    assert answer.status == 200, body
    assert (folder / "cloud.las").stat().st_size == 48 * 1024 * 1024
    from mantis_server.uploads import file_sha256
    assert file_sha256(folder / "cloud.las") == digest.hexdigest()
    grown_mb = (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) / 1024
    assert grown_mb < 24, f"memory grew by {grown_mb:.0f} MB while receiving 48 MB"


def test_the_phone_says_it_has_sent_what_it_has(job):
    """`sent` never builds and never closes an upload that is still running from another computer."""
    staff, base, folder = job
    photo = os.urandom(3000)
    staff.put(f"{base}/files/photos/a.jpg?offset=0", data=photo, headers={"Upload-Complete": "1", "Upload-Sha256": sha(photo)})
    staff.put(f"{base}/files/cloud.ply?offset=0", data=b"half of a cloud")          # the office computer, mid-upload
    said = staff.post(f"{base}/sent")
    assert said.status == 200 and said.json()["status"] == "uploading"
    assert "scan path" in said.json()["waiting_for"]
    assert (folder / "cloud.ply.part").is_file() and not (folder / "cloud.ply").exists()
    staff.put(f"{base}/files/trajectory.txt?offset=0", data=b"0 0 0 0 0 0 0 1\n", headers={"Upload-Complete": "1"})
    again = staff.post(f"{base}/sent")
    assert again.status == 200 and again.json()["waiting_for"] is None and again.json()["status"] == "uploading"
    assert staff.post("/api/jobs/Palm%20Hills/Nothing/sent").status == 404


def test_a_small_finished_file_tells_its_checksum(job):
    """So the phone can see that the office holds an older job.json, remove it and send the new one."""
    staff, base, folder = job
    old, new = b'{"rooms": ["Kitchn"]}', b'{"rooms": ["Kitchen"]}'
    staff.put(f"{base}/files/job.json?offset=0", data=old, headers={"Upload-Complete": "1", "Upload-Sha256": sha(old)})
    asked = staff.head(f"{base}/files/job.json")
    assert asked.headers["Upload-Complete"] == "1" and asked.headers["Upload-Sha256"] == sha(old)
    assert staff.put(f"{base}/files/job.json?offset=0", data=new).status == 409      # it is never overwritten in place
    assert staff.delete(f"{base}/files/job.json").status == 200
    sent = staff.put(f"{base}/files/job.json?offset=0", data=new, headers={"Upload-Complete": "1", "Upload-Sha256": sha(new)})
    assert sent.status == 200 and (folder / "job.json").read_bytes() == new
    staff.put(f"{base}/files/photos/b.jpg?offset=0", data=b"unfinished")
    assert "Upload-Sha256" not in staff.head(f"{base}/files/photos/b.jpg").headers
