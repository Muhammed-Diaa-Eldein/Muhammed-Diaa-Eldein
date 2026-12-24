"""The build queue, with real builds of a pretend job (no 3D model and no tiles, so each takes seconds)."""

import json
import time
from urllib.parse import quote

from conftest import copy_ready_tour, job_files, start, upload_job

from mantis_server.db import Database


def test_upload_finish_build_and_open(server, sim_job):
    staff = server.staff()
    upload_job(staff, sim_job, "Palm Hills", "Flat 4", title="Garden flat")
    base = "/api/jobs/Palm%20Hills/Flat%204"

    finished = staff.post(f"{base}/finish")
    assert finished.status == 200 and finished.json()["status"] in ("queued", "building")
    # while it is queued or building, its files cannot change
    assert staff.put(f"{base}/files/photos/late.jpg?offset=0", data=b"x").status == 409
    assert staff.delete(f"{base}/files/trajectory.txt").status == 409
    assert staff.post(f"{base}/finish").status == 200                    # asking twice is harmless

    job = server.wait_for(staff, "Palm Hills", "Flat 4", ("built", "failed"))
    assert job["status"] == "built", job
    assert job["seen"][-2:] == ["building", "built"] or job["seen"] == ["built"]
    assert job["tour_url"] == "/t/Palm%20Hills/Flat%204/"
    assert any("Tour written" in line for line in job["log"]) and "live" in job["log"][-1]
    assert job["error"] is None and job["finished_at"]

    listed = {j["apartment"]: j for j in staff.get("/api/jobs").json()}
    assert listed["Flat 4"]["status"] == "built" and listed["Flat 4"]["log"]

    tour = json.loads((server.settings.tours_dir / "Palm Hills" / "Flat 4" / "tour.json").read_text())
    assert tour["format"] == "mantis-tour" and len(tour["panos"]) == 8
    assert list(server.settings.work_dir.iterdir()) == []                # the scratch folder is gone

    # anyone with the link can open it, with no sign-in
    visitor = server.anyone()
    page = visitor.get(job["tour_url"])
    assert page.status == 200
    text = page.body.decode()
    assert 'data-server="/api/tours/Palm%20Hills/Flat%204/"' in text and "data-mode-switch" not in text
    assert 'src="/viewer/src/main.js"' in text and 'href="/viewer/src/style.css"' in text
    assert visitor.get(job["tour_url"] + "tour/tour.json").json()["title"] == tour["title"]
    assert visitor.get("/viewer/src/main.js").status == 200
    assert visitor.get("/t/Palm%20Hills/Flat%204").status == 308
    full_log = staff.get(f"{base}/log").body.decode()
    assert "mantis_tour.build" in full_log and "Tour written" in full_log
    assert visitor.get(f"{base}/log").status == 401


def test_title_from_the_form_is_used_when_the_job_has_none(server, sim_job, tmp_path):
    staff = server.staff()
    bare = tmp_path / "bare"
    for rel, data in job_files(sim_job):
        if rel != "job.json":
            (bare / rel).parent.mkdir(parents=True, exist_ok=True)
            (bare / rel).write_bytes(data)
    upload_job(staff, bare, "Palm Hills", "Flat 9", title="Sea view, ninth floor")
    staff.post("/api/jobs/Palm%20Hills/Flat%209/finish")
    job = server.wait_for(staff, "Palm Hills", "Flat 9", ("built", "failed"))
    assert job["status"] == "built", job
    tour = server.anyone().get("/t/Palm%20Hills/Flat%209/tour/tour.json").json()
    assert tour["title"] == "Sea view, ninth floor" and tour["client"] == "Palm Hills"


def test_finish_says_what_is_missing(server, sim_job):
    staff = server.staff()
    staff.post("/api/jobs", json_body={"client": "A", "apartment": "Empty"})
    nothing = staff.post("/api/jobs/A/Empty/finish")
    assert nothing.status == 409 and "scan path" in nothing.json()["detail"]
    staff.put("/api/jobs/A/Empty/files/trajectory.txt?offset=0", data=b"0 0 0 0 0 0 0 1\n", headers={"Upload-Complete": "1"})
    no_photos = staff.post("/api/jobs/A/Empty/finish")
    assert no_photos.status == 409 and "photos" in no_photos.json()["detail"]
    assert staff.get("/api/jobs/A/Empty").json()["status"] == "uploading"
    assert staff.post("/api/jobs/A/Nothing/finish").status == 404


def test_finish_closes_files_whose_last_piece_was_not_marked(server, sim_job):
    """`Upload-Complete` is optional: a sender that never sets it still gets its files built."""
    staff = server.staff()
    staff.post("/api/jobs", json_body={"client": "A", "apartment": "Plain"})
    for rel, data in job_files(sim_job):
        half = len(data) // 2
        assert staff.put(f"/api/jobs/A/Plain/files/{quote(rel)}?offset=0", data=data[:half]).status == 200
        assert staff.put(f"/api/jobs/A/Plain/files/{quote(rel)}?offset={half}", data=data[half:]).status == 200
    folder = server.settings.jobs_dir / "A" / "Plain"
    assert all(p.name.endswith(".part") for p in folder.rglob("*") if p.is_file())
    assert staff.post("/api/jobs/A/Plain/finish").status == 200
    assert not any(p.name.endswith(".part") for p in folder.rglob("*"))
    assert server.wait_for(staff, "A", "Plain", ("built", "failed"))["status"] == "built"


def test_a_build_that_fails_says_why_and_can_be_built_again(server, sim_job):
    staff = server.staff()
    upload_job(staff, sim_job, "A", "Broken")
    base = "/api/jobs/A/Broken"
    # break it: a scan path that is not a scan path
    staff.delete(f"{base}/files/trajectory.txt")
    staff.put(f"{base}/files/trajectory.txt?offset=0", data=b"this is not a scan path\n", headers={"Upload-Complete": "1"})
    staff.post(f"{base}/finish")
    job = server.wait_for(staff, "A", "Broken", ("built", "failed"))
    assert job["status"] == "failed"
    assert job["error"] and "Traceback" not in job["error"]
    assert job["tour_url"] is None
    assert not (server.settings.tours_dir / "A" / "Broken").exists()      # no half-made tour is left behind
    assert server.anyone().get("/t/A/Broken/").status == 404

    # mend it and build again
    good = dict(job_files(sim_job))["trajectory.txt"]
    staff.delete(f"{base}/files/trajectory.txt")
    staff.put(f"{base}/files/trajectory.txt?offset=0", data=good, headers={"Upload-Complete": "1"})
    assert staff.get(base).json()["status"] == "uploading"
    assert staff.post(f"{base}/build").json()["status"] in ("queued", "building")
    job = server.wait_for(staff, "A", "Broken", ("built", "failed"))
    assert job["status"] == "built" and job["error"] is None


def test_one_build_at_a_time_in_the_order_they_were_queued(server, sim_job):
    staff = server.staff()
    names = ["First", "Second", "Third"]
    for name in names:
        upload_job(staff, sim_job, "Queue", name)
    for name in names:
        assert staff.post(f"/api/jobs/Queue/{name}/finish").status == 200
        time.sleep(0.05)
    waiting = {j["apartment"]: j for j in staff.get("/api/jobs").json()}
    assert waiting["Third"]["status"] == "queued" and waiting["Third"]["queue_position"] in (2, 3)

    # take the last one out of the queue before its turn
    assert staff.post("/api/jobs/Queue/Third/cancel").json()["status"] == "uploading"

    most_at_once, finished_order = 0, []
    deadline = time.time() + 120
    while time.time() < deadline:
        jobs = {j["apartment"]: j for j in staff.get("/api/jobs").json()}
        most_at_once = max(most_at_once, sum(j["status"] == "building" for j in jobs.values()))
        for name in names:
            if jobs[name]["status"] == "built" and name not in finished_order:
                finished_order.append(name)
        if not any(j["status"] in ("queued", "building") for j in jobs.values()):
            break
        time.sleep(0.05)
    assert most_at_once == 1
    assert finished_order == ["First", "Second"]
    assert jobs["Third"]["status"] == "uploading" and jobs["Third"]["tour_url"] is None
    assert jobs["First"]["finished_at"] <= jobs["Second"]["started_at"]


def test_the_queue_survives_a_restart(tmp_path, sim_job):
    data = tmp_path / "data"
    first = start(data)
    staff = first.staff()
    upload_job(staff, sim_job, "Restart", "Was building")
    upload_job(staff, sim_job, "Restart", "Was waiting")
    first.stop()                                            # the office computer is switched off

    # what the records look like when the power goes during a build, with another job waiting
    db = Database(data / "mantis.db")
    db.update_job("Restart", "Was building", status="building", queued_at=100.0, started_at=time.time())
    db.update_job("Restart", "Was waiting", status="queued", queued_at=200.0)
    db.close()
    leftover = data / "work" / "abandoned" / "tour"
    leftover.mkdir(parents=True)
    (leftover / "half.json").write_text("{")

    second = start(data)
    try:
        staff = second.staff()                              # the same account, the same signing key
        one = second.wait_for(staff, "Restart", "Was building", ("built", "failed"))
        two = second.wait_for(staff, "Restart", "Was waiting", ("built", "failed"))
        assert one["status"] == "built" and two["status"] == "built"
        assert one["finished_at"] <= two["started_at"]      # the interrupted one went first
        assert not leftover.exists()
    finally:
        second.stop()


def test_a_build_cut_short_by_stopping_the_server_runs_again(tmp_path, sim_job):
    # first a "pipeline" that never finishes, so the server is certainly stopped in the middle of a build
    slow = tmp_path / "slow"
    (slow / "mantis_tour").mkdir(parents=True)
    (slow / "mantis_tour" / "__init__.py").write_text("")
    (slow / "mantis_tour" / "build.py").write_text("import time\nprint('started', flush=True)\ntime.sleep(600)\n")
    data = tmp_path / "data"
    first = start(data, pipeline=slow)
    staff = first.staff()
    upload_job(staff, sim_job, "Restart", "Cut short")
    staff.post("/api/jobs/Restart/Cut%20short/finish")
    first.wait_for(staff, "Restart", "Cut short", ("building",))
    time.sleep(0.5)
    began = time.time()
    first.stop()
    assert time.time() - began < 20                         # stopping does not wait for the build
    db = Database(data / "mantis.db")
    assert db.job("Restart", "Cut short")["status"] == "building"    # not failed: it was not the job's fault
    db.close()

    second = start(data)                                    # the real pipeline this time
    try:
        staff = second.staff()
        job = second.wait_for(staff, "Restart", "Cut short", ("built", "failed"))
        assert job["status"] == "built", job
    finally:
        second.stop()


def test_a_job_deleted_by_hand_leaves_the_list(server, sim_job):
    import shutil
    staff = server.staff()
    upload_job(staff, sim_job, "Gone", "Flat 1")
    assert len(staff.get("/api/jobs").json()) == 1
    shutil.rmtree(server.settings.jobs_dir / "Gone")
    assert staff.get("/api/jobs").json() == []
    assert staff.get("/api/jobs/Gone/Flat%201").status == 404


def test_a_session_survives_a_restart(tmp_path):
    data = tmp_path / "data"
    first = start(data)
    staff = first.staff()
    first.stop()
    second = start(data)
    try:
        staff.port = second.port
        assert staff.get("/api/me").status == 200           # the signing key is kept in the data folder
    finally:
        second.stop()


def test_stopping_a_build(tmp_path, sim_job):
    # a build that would take a very long time: the "pipeline" here just sleeps
    slow = tmp_path / "slow"
    (slow / "mantis_tour").mkdir(parents=True)
    (slow / "mantis_tour" / "__init__.py").write_text("")
    (slow / "mantis_tour" / "build.py").write_text("import time\nprint('started', flush=True)\ntime.sleep(600)\n")
    running = start(tmp_path / "data", pipeline=slow)
    try:
        staff = running.staff()
        upload_job(staff, sim_job, "Slow", "One")
        staff.post("/api/jobs/Slow/One/finish")
        running.wait_for(staff, "Slow", "One", ("building",))
        time.sleep(0.5)
        began = time.time()
        assert staff.post("/api/jobs/Slow/One/cancel").status == 200
        job = running.wait_for(staff, "Slow", "One", ("failed", "built"), timeout=30)
        assert job["status"] == "failed" and "Stopped" in job["error"]
        assert time.time() - began < 15
        # and the queue carries on with the next job
        assert staff.get("/api/status").json()["building"] == 0
    finally:
        running.stop()


def test_a_rebuild_keeps_the_owners_notes_and_swaps_the_tour_whole(server, sim_job):
    staff = server.staff()
    upload_job(staff, sim_job, "Keep", "Notes")
    staff.post("/api/jobs/Keep/Notes/finish")
    assert server.wait_for(staff, "Keep", "Notes", ("built", "failed"))["status"] == "built"
    live = server.settings.tours_dir / "Keep" / "Notes"
    (live / "leftover-from-the-old-build.txt").write_text("old")

    api = "/api/tours/Keep/Notes/annotations"
    first = staff.get(api).json()
    notes = {"format": "mantis-notes", "version": 1, "details": {"title": "Named by the owner"}, "notes": [
        {"id": "n1", "pano": "01-entrance", "position": [1, 2, 1], "title": "Oak floor"}]}
    saved = staff.put(api, json_body={"revision": first["revision"], "annotations": notes})
    assert saved.status == 200

    assert staff.post("/api/jobs/Keep/Notes/build").status == 200
    time.sleep(0.3)
    job = server.wait_for(staff, "Keep", "Notes", ("built", "failed"))
    assert job["status"] == "built"
    after = server.anyone().get(api).json()
    assert after["annotations"]["notes"][0]["title"] == "Oak floor"
    assert after["revision"] == saved.json()["revision"]
    assert not (live / "leftover-from-the-old-build.txt").exists()        # the old folder was replaced, not added to
    assert not any(p.name.startswith(".old-") for p in live.parent.iterdir())
    assert server.anyone().get("/t/Keep/Notes/").status == 200


def test_job_and_tour_folders_copied_in_by_hand_are_found(server, sim_job, tmp_path):
    import shutil
    shutil.copytree(sim_job, server.settings.jobs_dir / "By hand" / "Flat 1")
    staff = server.staff()
    listed = staff.get("/api/jobs").json()
    assert [(j["client"], j["apartment"], j["status"]) for j in listed] == [("By hand", "Flat 1", "uploading")]
    assert staff.post("/api/jobs/By%20hand/Flat%201/finish").status == 200
    assert server.wait_for(staff, "By hand", "Flat 1", ("built", "failed"))["status"] == "built"
    # a tour folder with no job behind it is listed as a tour
    copy_ready_tour(server.settings, server.settings.tours_dir / "By hand" / "Flat 1", "By hand", "Only a tour")
    tours = {t["apartment"] for t in staff.get("/api/tours").json()}
    assert tours == {"Flat 1", "Only a tour"}
