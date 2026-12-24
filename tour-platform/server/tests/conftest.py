"""A real server on a free port for each test, a tiny HTTP client, and one pretend job."""

from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mantis_server.app import create_app          # noqa: E402
from mantis_server.auth import hash_password      # noqa: E402
from mantis_server.config import Settings         # noqa: E402

REPO = Path(__file__).resolve().parents[2]
STAFF = ("staff@mantis.test", "staff-pass-123")
# hashing takes a tenth of a second each time, so the two test passwords are hashed once
_HASHES: dict[str, str] = {}


def hashed(password: str) -> str:
    if password not in _HASHES:
        _HASHES[password] = hash_password(password)
    return _HASHES[password]


class Answer:
    def __init__(self, status: int, headers, body: bytes):
        self.status, self.headers, self.body = status, headers, body

    def json(self):
        return json.loads(self.body)

    def __repr__(self):
        return f"<Answer {self.status} {self.body[:200]!r}>"


class Client:
    """Plain http.client, so the tests need nothing that the server does not."""

    def __init__(self, port: int, token: str | None = None, cookie: str | None = None):
        self.port, self.token, self.cookie = port, token, cookie

    def call(self, method: str, path: str, *, json_body=None, data: bytes | None = None, headers=None) -> Answer:
        headers = dict(headers or {})
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self.token:
            headers.setdefault("Authorization", f"Bearer {self.token}")
        if self.cookie:
            headers.setdefault("Cookie", self.cookie)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request(method, path, body=data, headers=headers)
            res = conn.getresponse()
            return Answer(res.status, res.headers, res.read())
        finally:
            conn.close()

    def get(self, path, **kw): return self.call("GET", path, **kw)
    def post(self, path, **kw): return self.call("POST", path, **kw)
    def put(self, path, **kw): return self.call("PUT", path, **kw)
    def head(self, path, **kw): return self.call("HEAD", path, **kw)
    def delete(self, path, **kw): return self.call("DELETE", path, **kw)


class Running:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.app = create_app(settings)
        self.db = self.app.state.db
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 15
        while not self.server.started:
            if time.time() > deadline:
                raise RuntimeError("the test server did not start")
            time.sleep(0.02)
        self.url = f"http://127.0.0.1:{self.port}"

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=30)

    def anyone(self) -> Client:
        return Client(self.port)

    def sign_in(self, email: str, password: str) -> Client:
        answer = self.anyone().post("/api/login", json_body={"email": email, "password": password})
        assert answer.status == 200, answer
        return Client(self.port, token=answer.json()["token"])

    def staff(self) -> Client:
        return self.sign_in(*STAFF)

    def add_owner(self, email: str, password: str, *tours: tuple[str, str]) -> Client:
        user = self.db.user_by_email(email) or self.db.add_user(email, "owner", hashed(password))
        for client, apartment in tours:
            self.db.grant(user["id"], client, apartment)
        return self.sign_in(email, password)

    def wait_for(self, client: Client, name: str, apartment: str, statuses, timeout: float = 120) -> dict:
        deadline = time.time() + timeout
        seen = []
        while time.time() < deadline:
            job = client.get(f"/api/jobs/{quote(name)}/{quote(apartment)}").json()
            if not seen or seen[-1] != job["status"]:
                seen.append(job["status"])
            if job["status"] in statuses:
                job["seen"] = seen
                return job
            time.sleep(0.2)
        raise AssertionError(f"{name}/{apartment} never became {statuses}; it went {seen}; last log {job.get('log')}")


def make_settings(data: Path, **overrides) -> Settings:
    options = dict(data=data, build_args=["--no-model", "--skip-tiles"], min_free_bytes=0)
    options.update(overrides)
    return Settings(**options)


def start(data: Path, **overrides) -> Running:
    running = Running(make_settings(data, **overrides))
    if not running.db.user_by_email(STAFF[0]):
        running.db.add_user(STAFF[0], "staff", hashed(STAFF[1]), "Test Staff")
    return running


@pytest.fixture
def server(tmp_path):
    running = start(tmp_path / "data")
    yield running
    running.stop()


@pytest.fixture(scope="session")
def sim_job(tmp_path_factory) -> Path:
    """A pretend scan made by the pipeline's own simulator: small photos, and no point cloud so it builds in seconds."""
    out = tmp_path_factory.mktemp("sim") / "job"
    subprocess.run([sys.executable, "-m", "mantis_tour.simulate", str(out), "--pano-width", "512", "--density", "40"],
                   cwd=REPO / "pipeline", check=True, capture_output=True)
    (out / "cloud.ply").unlink()
    (out / "truth.json").unlink()
    return out


@pytest.fixture(scope="session")
def built_tour(sim_job, tmp_path_factory) -> Path:
    """A finished tour folder to copy into a server. Set MANTIS_READY_TOUR to use a full one instead."""
    ready = os.environ.get("MANTIS_READY_TOUR")
    if ready and (Path(ready) / "tour.json").is_file():
        return Path(ready)
    out = tmp_path_factory.mktemp("built") / "tour"
    subprocess.run([sys.executable, "-m", "mantis_tour.build", str(sim_job), "--out", str(out),
                    "--no-model", "--skip-tiles"], cwd=REPO / "pipeline", check=True, capture_output=True)
    return out


def job_files(folder: Path) -> list[tuple[str, bytes]]:
    return [(p.relative_to(folder).as_posix(), p.read_bytes()) for p in sorted(folder.rglob("*")) if p.is_file()]


def upload_job(client: Client, folder: Path, name: str, apartment: str, title: str | None = None) -> None:
    made = client.post("/api/jobs", json_body={"client": name, "apartment": apartment, "title": title})
    assert made.status in (200, 201), made
    base = f"/api/jobs/{quote(name)}/{quote(apartment)}/files/"
    for rel, data in job_files(folder):
        answer = client.put(base + quote(rel) + "?offset=0", data=data, headers={"Upload-Complete": "1"})
        assert answer.status == 200, answer


def copy_ready_tour(settings: Settings, source: Path, name: str, apartment: str) -> None:
    target = settings.tours_dir / name / apartment
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)
