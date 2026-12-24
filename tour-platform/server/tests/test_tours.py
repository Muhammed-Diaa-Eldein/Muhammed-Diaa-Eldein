"""Hosting: the visitor link, who may save what, revisions, kept versions, and owner accounts."""

import json

import pytest
from conftest import Client, copy_ready_tour

NOTES = {"format": "mantis-notes", "version": 1, "details": {"title": "A"}, "start": None,
         "places": {}, "notes": [], "measures": []}
API = "/api/tours/Acme/Flat%201/annotations"


@pytest.fixture
def tour(server, built_tour):
    """A server with two finished tours that have no notes yet."""
    for flat in ("Flat 1", "Flat 2"):
        copy_ready_tour(server.settings, built_tour, "Acme", flat)
        (server.settings.tours_dir / "Acme" / flat / "annotations.json").unlink(missing_ok=True)
    return server


def test_visitor_link_needs_no_sign_in(tour):
    visitor = tour.anyone()
    page = visitor.get("/t/Acme/Flat%201/")
    assert page.status == 200 and page.headers["x-robots-tag"] == "noindex"
    text = page.body.decode()
    assert 'data-server="/api/tours/Acme/Flat%201/"' in text
    assert "data-mode-switch" not in text                  # a visitor is not offered the owner tools
    assert '<meta property="og:title"' in text
    assert visitor.get("/t/Acme/Flat%201/tour/tour.json").status == 200
    assert visitor.get("/t/Acme/Flat%201/tour/tour.json").headers["content-type"] == "application/json"
    depth = visitor.get("/t/Acme/Flat%201/tour/panos/01-entrance/depth.png")
    if depth.status == 200:                                 # the ready-made tour names its places differently
        assert depth.headers["content-type"] == "image/png"
    # but the list of tours is not public
    assert visitor.get("/api/tours").status == 401


def test_unchanged_files_are_not_sent_twice(tour):
    visitor = tour.anyone()
    first = visitor.get("/t/Acme/Flat%201/tour/tour.json")
    assert first.headers["cache-control"] == "no-cache" and first.headers["etag"]
    again = visitor.get("/t/Acme/Flat%201/tour/tour.json", headers={"If-None-Match": first.headers["etag"]})
    assert again.status == 304 and again.body == b""


@pytest.mark.parametrize("path", [
    "/t/Acme/Nope/", "/t/Nobody/Flat%201/", "/t/../Flat%201/", "/t/Acme/%2e%2e/",
    "/t/Acme/Flat%201/tour/../../../mantis.db", "/t/Acme/Flat%201/tour/%2e%2e/%2e%2e/%2e%2e/mantis.db",
    "/t/Acme/Flat%201/tour/..%2f..%2f..%2fsecret.key", "/t/Acme/Flat%201/tour/%2e%2e%5c%2e%2e%5c%2e%2e%5csecret.key",
    "/t/Acme/Flat%201/tour//etc/passwd", "/t/Acme/Flat%201/tour/panos", "/t/Acme/Flat%201/tour/missing.json",
    "/t/Acme/.old-x/", "/viewer/../server/README.md", "/viewer/%2e%2e/%2e%2e/data/secret.key",
    "/app/%2e%2e/%2e%2e/app.py", "/app/../../config.py",
])
def test_nothing_outside_a_tour_is_served(tour, path):
    answer = tour.anyone().get(path)
    assert answer.status == 404, (path, answer)
    assert b"scrypt" not in answer.body and len(answer.body) < 2000


def test_only_the_owner_and_staff_can_save(tour):
    visitor = tour.anyone()
    staff = tour.staff()
    owner = tour.add_owner("owner@home.test", "owner-pass-123", ("Acme", "Flat 1"))
    neighbour = tour.add_owner("other@home.test", "other-pass-123", ("Acme", "Flat 2"))

    seen = visitor.get(API).json()
    assert seen == {"revision": "0", "annotations": None, "canEdit": False, "user": None}
    assert owner.get(API).json()["canEdit"] is True
    assert neighbour.get(API).json()["canEdit"] is False
    assert staff.get(API).json()["canEdit"] is True

    body = {"revision": "0", "annotations": NOTES}
    refused = visitor.put(API, json_body=body)
    assert refused.status == 401 and "sign" in refused.json()["detail"].lower()
    assert neighbour.put(API, json_body=body).status == 403
    assert Client(tour.port, token="made.up").put(API, json_body=body).status == 401
    assert not (tour.settings.tours_dir / "Acme" / "Flat 1" / "annotations.json").exists()

    saved = owner.put(API, json_body=body)
    assert saved.status == 200
    on_disk = json.loads((tour.settings.tours_dir / "Acme" / "Flat 1" / "annotations.json").read_text())
    assert on_disk["details"]["title"] == "A"
    # visitors read the same thing, from the API and as the tour's own file
    assert visitor.get(API).json()["annotations"]["details"]["title"] == "A"
    assert visitor.get("/t/Acme/Flat%201/tour/annotations.json").json()["details"]["title"] == "A"

    # the owner sees the owner switch on their own tour only
    assert b"data-mode-switch" in owner.get("/t/Acme/Flat%201/").body
    assert b"data-mode-switch" not in owner.get("/t/Acme/Flat%202/").body
    assert b"data-mode-switch" in staff.get("/t/Acme/Flat%202/").body
    assert [t["apartment"] for t in owner.get("/api/tours").json()] == ["Flat 1"]
    assert {t["apartment"] for t in staff.get("/api/tours").json()} == {"Flat 1", "Flat 2"}


def test_two_tabs_do_not_overwrite_each_other(tour):
    owner = tour.add_owner("owner@home.test", "owner-pass-123", ("Acme", "Flat 1"))
    start = owner.get(API).json()["revision"]

    tab_one = owner.put(API, json_body={"revision": start, "annotations": {**NOTES, "details": {"title": "From tab one"}}})
    assert tab_one.status == 200
    revision_one = tab_one.json()["revision"]
    assert revision_one != start

    # tab two still thinks it is on the first revision
    tab_two = owner.put(API, json_body={"revision": start, "annotations": {**NOTES, "details": {"title": "From tab two"}}})
    assert tab_two.status == 409
    conflict = tab_two.json()
    assert conflict["revision"] == revision_one
    assert conflict["annotations"]["details"]["title"] == "From tab one"
    assert owner.get(API).json()["annotations"]["details"]["title"] == "From tab one"

    # having seen the newer version, tab two may save over it
    retry = owner.put(API, json_body={"revision": conflict["revision"], "annotations": {**NOTES, "details": {"title": "From tab two"}}})
    assert retry.status == 200
    assert owner.get(API).json()["annotations"]["details"]["title"] == "From tab two"
    # a missing revision is a conflict too, never a silent overwrite
    assert owner.put(API, json_body={"annotations": NOTES}).status == 409
    # saving the very same thing again changes nothing
    same = owner.put(API, json_body={"revision": retry.json()["revision"], "annotations": {**NOTES, "details": {"title": "From tab two"}}})
    assert same.json()["revision"] == retry.json()["revision"]


def test_the_last_twenty_versions_are_kept(tour):
    owner = tour.add_owner("owner@home.test", "owner-pass-123", ("Acme", "Flat 1"))
    revision = owner.get(API).json()["revision"]
    for i in range(26):
        saved = owner.put(API, json_body={"revision": revision, "annotations": {**NOTES, "details": {"title": f"Version {i}"}}})
        assert saved.status == 200
        revision = saved.json()["revision"]
    history = tour.settings.history_dir / "Acme" / "Flat 1"
    versions = sorted(history.glob("*.json"))
    assert len(versions) == 20
    titles = [json.loads(v.read_text())["details"]["title"] for v in versions]
    assert titles == [f"Version {i}" for i in range(6, 26)]
    log = (history / "saves.log").read_text().splitlines()
    assert len(log) == 26 and all(line.endswith("owner@home.test") for line in log)
    # the history is not reachable from the web
    assert tour.anyone().get(f"/t/Acme/Flat%201/tour/../../../history/Acme/Flat%201/{versions[-1].name}").status == 404


def test_the_file_that_came_with_the_tour_is_kept_before_the_first_save(tour):
    live = tour.settings.tours_dir / "Acme" / "Flat 1" / "annotations.json"
    live.write_text(json.dumps({**NOTES, "details": {"title": "Came with the job"}}))
    staff = tour.staff()
    start = staff.get(API).json()
    assert start["annotations"]["details"]["title"] == "Came with the job"
    staff.put(API, json_body={"revision": start["revision"], "annotations": NOTES})
    versions = sorted((tour.settings.history_dir / "Acme" / "Flat 1").glob("*.json"))
    assert [json.loads(v.read_text())["details"]["title"] for v in versions] == ["Came with the job", "A"]


def test_what_is_saved_is_checked(tour):
    staff = tour.staff()
    put = lambda notes: staff.put(API, json_body={"revision": staff.get(API).json()["revision"], "annotations": notes})
    assert put({"format": "something-else"}).status == 422
    assert put("text").status == 422
    assert put({**NOTES, "notes": "many"}).status == 422
    assert put({**NOTES, "notes": ["not a note"]}).status == 422
    assert staff.put(API, data=b"{not json", headers={"Content-Type": "application/json"}).status == 400
    assert staff.put(API, data=b"x" * 3_000_000, headers={"Content-Type": "application/json"}).status == 413
    huge = put({**NOTES, "notes": [{"id": f"n{i}", "text": "x" * 1000} for i in range(1500)]})
    assert huge.status == 422 and "too much" in huge.json()["detail"]
    # links a visitor will click are made safe, whatever was typed
    links = put({**NOTES, "details": {"contactUrl": "javascript:alert(1)"}, "notes": [
        {"id": "a", "link": "www.example.com/kitchen"}, {"id": "b", "link": "https://example.com"},
        {"id": "c", "link": " JavaScript:alert(document.cookie)"}, {"id": "d", "link": "tel:+201234"}, {"id": "e", "link": ""}]})
    assert links.status == 200
    stored = staff.get(API).json()["annotations"]
    assert [n["link"] for n in stored["notes"]] == [
        "https://www.example.com/kitchen", "https://example.com", "https://JavaScript:alert(document.cookie)", "tel:+201234", ""]
    assert stored["details"]["contactUrl"] == "https://javascript:alert(1)"
    assert staff.put("/api/tours/Acme/Nope/annotations", json_body={"revision": "0", "annotations": NOTES}).status == 404


def test_owner_accounts(tour):
    staff = tour.staff()
    made = staff.post("/api/owners", json_body={"email": " Owner@Home.test", "name": "Mona", "client": "Acme", "apartment": "Flat 1"})
    assert made.status == 201
    body = made.json()
    assert body["created"] is True and body["owner"]["email"] == "owner@home.test"
    assert body["visitor_url"] == "/t/Acme/Flat%201/" and body["owner_url"] == "/t/Acme/Flat%201/?edit"
    password = body["password"]
    assert len(password) >= 16
    assert password.encode() not in (tour.settings.data / "mantis.db").read_bytes()     # only its hash is kept

    owner = tour.sign_in("owner@home.test", password)
    assert owner.get("/api/me").json() == {"email": "owner@home.test", "name": "Mona", "role": "owner"}
    assert owner.get(API).json()["canEdit"] is True
    assert owner.get("/api/owners").status == 403

    # a second tour for the same person: same account, and the password is not shown or changed
    second = staff.post("/api/owners", json_body={"email": "owner@home.test", "client": "Acme", "apartment": "Flat 2"})
    assert second.status == 200 and second.json()["created"] is False and second.json()["password"] is None
    listed = staff.get("/api/owners").json()
    assert len(listed) == 1 and [t["apartment"] for t in listed[0]["tours"]] == ["Flat 1", "Flat 2"]
    assert staff.get("/api/tours").json()[0]["owners"] == ["owner@home.test"]
    owner_id = listed[0]["id"]

    # mistakes are explained
    assert staff.post("/api/owners", json_body={"email": "not-an-email", "client": "Acme", "apartment": "Flat 1"}).status == 400
    assert staff.post("/api/owners", json_body={"email": "x@y.zz", "client": "Acme", "apartment": "No such"}).status == 404
    assert staff.post("/api/owners", json_body={"email": "staff@mantis.test", "client": "Acme", "apartment": "Flat 1"}).status == 409
    assert staff.post("/api/owners", json_body={"email": "x@y.zz", "client": "../..", "apartment": "Flat 1"}).status == 400

    # taking a tour away
    assert staff.delete(f"/api/owners/{owner_id}/tours/Acme/Flat%202").status == 200
    assert owner.get("/api/tours/Acme/Flat%202/annotations").json()["canEdit"] is False

    # a new password: the old one and the old session stop working
    fresh = staff.post(f"/api/owners/{owner_id}/password").json()["password"]
    assert fresh != password
    assert owner.get("/api/me").status == 401
    assert tour.anyone().post("/api/login", json_body={"email": "owner@home.test", "password": password}).status == 401
    owner = tour.sign_in("owner@home.test", fresh)

    # removing the account
    assert staff.delete(f"/api/owners/{owner_id}").status == 200
    assert owner.get("/api/me").status == 401
    assert staff.get("/api/owners").json() == []
    assert staff.delete(f"/api/owners/{owner_id}").status == 404
    staff_id = tour.db.user_by_email("staff@mantis.test")["id"]
    assert staff.delete(f"/api/owners/{staff_id}").status == 404                        # staff cannot be removed this way
