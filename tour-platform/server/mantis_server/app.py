"""The web server: sign-in, the upload API for the field, the build queue's controls,
the staff pages, and the tours themselves.

The upload API is shared with the phone app. Its shape is written down in
server/README.md; change both together or not at all.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import stat
import time
import zlib
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import ClientDisconnect
from starlette.staticfiles import NotModifiedResponse, StaticFiles

from . import __version__
from .annotations import AnnotationStore, BadAnnotations, Conflict
from .auth import MIN_PASSWORD, LoginBrake, Signer, hash_password, new_password, verify_password, waste_time
from .builds import BuildQueue, read_build, tail
from .config import Settings
from .db import Database, clean_email
from .names import BadName, inside, safe_name, safe_relpath
from .uploads import UploadError, Uploads, file_sha256, list_files, promote_parts, remove, stored

COOKIE = "mantis_session"
PAGES = Path(__file__).parent / "pages"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
TRAJECTORY_NAMES = ("trajectory.txt", "trajectory.tum", "traj.txt", "poses.txt")
PHOTO_TYPES = (".jpg", ".jpeg", ".png")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SHA_ON_HEAD_BYTES = 64 * 1024 * 1024
_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
_BUILD_ID = re.compile(r"[0-9a-f]{12}")
FOR_GOOD = "public, max-age=31536000, immutable"      # tours are open to anyone with the link, so `public`

PAGE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Robots-Tag": "noindex, nofollow",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; "
                               "form-action 'self'",
}


def iso(stamp: float | None) -> str | None:
    if not stamp:
        return None
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tour_path(client: str, apartment: str) -> str:
    return f"/t/{quote(client, safe='')}/{quote(apartment, safe='')}/"


class _Headers:
    """Adds the same few safety headers to every answer."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                names = {name.lower() for name, _ in headers}
                for name, value in ((b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin")):
                    if name not in names:
                        headers.append((name, value))
            await send(message)

        await self.app(scope, receive, send_with_headers)


class _Gzip:
    """Sends text (pages, scripts, styles, JSON) compressed to browsers that can read it.

    Pictures, models and the phone app are packed already and pass through untouched. So does
    every answer that is part of a file (206), and everything that is not a plain GET.
    """

    KINDS = {"application/json", "application/javascript", "application/manifest+json", "image/svg+xml"}
    LEAST = 1024                              # under this there is nothing worth saving

    def __init__(self, app):
        self.app = app

    @staticmethod
    def wanted(accept: str) -> bool:
        for item in accept.lower().split(","):
            name, _, weight = item.replace(" ", "").partition(";")
            if name == "gzip":
                return not re.fullmatch(r"q=0(\.0*)?", weight)
        return False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET":
            return await self.app(scope, receive, send)
        wanted = self.wanted(Headers(scope=scope).get("accept-encoding", ""))
        packer = None

        async def send_packed(message):
            nonlocal packer
            if message["type"] == "http.response.start":
                headers = MutableHeaders(raw=message.setdefault("headers", []))
                kind = headers.get("content-type", "").partition(";")[0].strip().lower()
                if (kind.startswith("text/") or kind in self.KINDS) and message["status"] != 206 \
                        and "content-encoding" not in headers:
                    headers.add_vary_header("Accept-Encoding")
                    if wanted and int(headers.get("content-length", self.LEAST)) >= self.LEAST:
                        packer = zlib.compressobj(6, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
                        headers["content-encoding"] = "gzip"
                        # the length is not known yet, and a piece of the packed file cannot be asked for
                        for name in ("content-length", "accept-ranges"):
                            if name in headers:
                                del headers[name]
                        etag = headers.get("etag", "")
                        if etag.startswith('"'):
                            headers["etag"] = "W/" + etag      # same content, not the same bytes
            elif packer and message["type"] == "http.response.body":
                more = message.get("more_body", False)
                body = packer.compress(message.get("body", b"")) + (b"" if more else packer.flush())
                if more and not body:
                    return
                message = {**message, "body": body}
            await send(message)

        await self.app(scope, receive, send_packed)


class _AskFirst(StaticFiles):
    """Files that keep their name when they change: the browser asks each time whether they have."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


class _BuildFile(FileResponse):
    """A file of one build, chosen by address.

    A rebuild can be published between choosing the file and opening it, and then the same path
    leads to another build's file. So nothing is sent until the file is open. If the folder has
    been swapped by then, the file is chosen again, from where the build is now.
    """

    still_there = staticmethod(lambda: True)
    choose_again = None

    async def __call__(self, scope, receive, send):
        start, sent = None, False

        async def send_checked(message):
            nonlocal start, sent
            if message["type"] == "http.response.start":
                start = message
                return
            if not sent:
                if not self.still_there():
                    raise FileNotFoundError(self.path)
                sent = True
                await send(start)
            await send(message)

        try:
            await super().__call__(scope, receive, send_checked)
        except FileNotFoundError:
            if sent:
                raise
            response = await run_in_threadpool(self.choose_again)
            await response(scope, receive, send)


async def json_body(request: Request, limit: int = 64 * 1024) -> dict:
    """The request's JSON object, read with a size limit so nobody can fill the memory."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        raise HTTPException(413, "That is too much to send at once.")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > limit:
            raise HTTPException(413, "That is too much to send at once.")
    try:
        body = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeError):
        raise HTTPException(400, "The request could not be read. It must be JSON.") from None
    if not isinstance(body, dict):
        raise HTTPException(400, "The request could not be read. It must be a JSON object.")
    return body


def text_field(body: dict, key: str, *, limit: int = 300, required: bool = False) -> str:
    value = body.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        raise HTTPException(400, f"The field {key!r} must be text of at most {limit} characters.")
    if required and not value.strip():
        raise HTTPException(400, f"The field {key!r} is missing.")
    return value


def create_app(settings: Settings) -> FastAPI:
    settings.prepare()
    db = Database(settings.db_path)
    signer = Signer(settings.signing_key())
    brake = LoginBrake(settings.login_tries, settings.login_tries_per_address, settings.login_window)
    uploads = Uploads(settings.data, settings.min_free_bytes, settings.max_file_bytes)
    notes = AnnotationStore(settings.tours_dir, settings.history_dir, settings.history_versions)
    queue = BuildQueue(settings, db, notes)
    tours_static = StaticFiles(directory=settings.tours_dir, check_dir=False)

    @asynccontextmanager
    async def lifespan(_app):
        queue.start()
        try:
            yield
        finally:
            await run_in_threadpool(queue.stop)

    app = FastAPI(title="Mantis Tours server", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(_Headers)
    app.add_middleware(_Gzip)
    app.state.settings, app.state.db, app.state.queue, app.state.notes = settings, db, queue, notes

    # ------------------------------------------------------------- errors

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, err):
        body = err.detail if isinstance(err.detail, dict) else {"detail": err.detail}
        return JSONResponse(body, status_code=err.status_code, headers=getattr(err, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def bad_request(_request, _err):
        return JSONResponse({"detail": "The request has a value of the wrong kind. Numbers such as `offset` "
                                       "must be whole numbers, zero or more."}, status_code=400)

    @app.exception_handler(BadName)
    async def bad_name(_request, err):
        return JSONResponse({"detail": str(err)}, status_code=400)

    @app.exception_handler(UploadError)
    async def upload_error(_request, err):
        body = {"detail": err.detail}
        headers = {}
        if err.offset is not None:
            body["offset"] = err.offset
            headers["Upload-Offset"] = str(err.offset)
        return JSONResponse(body, status_code=err.status, headers=headers)

    # ------------------------------------------------------------ who is it

    def identify(request: Request) -> dict | None:
        header = request.headers.get("authorization", "")
        if header[:7].lower() == "bearer ":
            token, via = header[7:].strip(), "bearer"
        elif request.cookies.get(COOKIE):
            token, via = request.cookies[COOKIE], "cookie"
        else:
            return None
        payload = signer.read(token)
        if not payload:
            return None
        user = db.user(int(payload["u"]))
        if not user or user["token_version"] != payload["v"]:
            return None
        user["via"] = via
        return user

    def same_site(request: Request) -> None:
        """A browser that sends our cookie from another website's page is turned away."""
        source = request.headers.get("origin") or request.headers.get("referer")
        if not source:
            return                              # not a browser: nothing can ride on the cookie
        host = urlsplit(source).netloc.lower()
        ours = {request.headers.get("host", "").lower(), request.headers.get("x-forwarded-host", "").lower()}
        if host not in ours:
            raise HTTPException(403, "This request came from another website and was refused.")

    def signed_in(request: Request) -> dict:
        user = identify(request)
        if not user:
            raise HTTPException(401, "You are not signed in. Sign in and try again.")
        if user["via"] == "cookie" and request.method not in SAFE_METHODS:
            same_site(request)
        return user

    def staff(request: Request) -> dict:
        user = signed_in(request)
        if user["role"] != "staff":
            raise HTTPException(403, "Only Mantis staff can do this.")
        return user

    def can_edit(user: dict | None, client: str, apartment: str) -> bool:
        if not user:
            return False
        return user["role"] == "staff" or db.owns(user["id"], client, apartment)

    def session_response(request: Request, user: dict, **extra) -> JSONResponse:
        """Sign the person in: the token goes back in the answer (for the phone app) and as a cookie."""
        token = signer.make(user["id"], user["token_version"], settings.token_days)
        response = JSONResponse({"token": token, "role": user["role"], "email": user["email"],
                                 "name": user["name"], "expires_in": settings.token_days * 86400, **extra})
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(COOKIE, token, max_age=settings.token_days * 86400, httponly=True,
                            samesite="lax", secure=secure, path="/")
        return response

    def check_new_password(password: str) -> None:
        if len(password) < MIN_PASSWORD:
            raise HTTPException(400, f"The password is too short. Use at least {MIN_PASSWORD} characters.")
        if len(password) > 200:
            raise HTTPException(400, "The password is too long. Keep it under 200 characters.")

    # --------------------------------------------------------------- sign-in

    @app.get("/api/ping")
    def ping():
        return {"ok": True, "service": "mantis-tours", "version": __version__}

    @app.post("/api/login")
    async def login(request: Request):
        body = await json_body(request)
        email = clean_email(text_field(body, "email", required=True))
        password = text_field(body, "password", limit=200, required=True)
        address = request.client.host if request.client else "unknown"
        wait = brake.wait_seconds(email, address)
        if wait:
            minutes = max(1, round(wait / 60))
            raise HTTPException(429, f"Too many wrong tries. Wait {minutes} minute{'s' if minutes > 1 else ''} "
                                     "and try again.", headers={"Retry-After": str(wait)})
        user = db.user_by_email(email)
        if user:
            right = await run_in_threadpool(verify_password, password, user["password"])
        else:
            await run_in_threadpool(waste_time, password)
            right = False
        if not right:
            brake.failed(email, address)
            raise HTTPException(401, "The email or password is not right. Check both and try again.")
        brake.succeeded(email)
        return session_response(request, user)

    @app.post("/api/logout")
    def logout():
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/")
        return response

    @app.get("/api/me")
    def me(user: dict = Depends(signed_in)):
        return {"email": user["email"], "name": user["name"], "role": user["role"]}

    @app.post("/api/password")
    async def change_password(request: Request, user: dict = Depends(signed_in)):
        body = await json_body(request)
        current = text_field(body, "current", limit=200, required=True)
        new = text_field(body, "new", limit=1000, required=True)
        check_new_password(new)
        if not await run_in_threadpool(verify_password, current, user["password"]):
            raise HTTPException(403, "The current password is not right.")
        db.set_password(user["id"], await run_in_threadpool(hash_password, new))
        return session_response(request, db.user(user["id"]))           # every other device is signed out

    # ------------------------------------------------------------------ jobs

    _sizes: dict[tuple[str, str], tuple[float, int, int]] = {}

    def job_dir(job: dict) -> Path:
        return settings.jobs_dir / job["client"] / job["apartment"]

    def job_size(job: dict) -> tuple[int, int]:
        key = (job["client"], job["apartment"])
        cached = _sizes.get(key)
        if cached and time.time() - cached[0] < 15:
            return cached[1], cached[2]
        files = list_files(job_dir(job))
        count, size = len(files), sum(f["size"] for f in files)
        _sizes[key] = (time.time(), count, size)
        return count, size

    def has_tour(client: str, apartment: str) -> bool:
        return (settings.tours_dir / client / apartment / "tour.json").is_file()

    def present(job: dict, positions: dict | None = None, *, files: bool = False) -> dict:
        client, apartment = job["client"], job["apartment"]
        count, size = job_size(job)
        if positions is None:
            positions = {(r["client"], r["apartment"]): i + 1 for i, r in enumerate(db.queue())}
        out = {
            "client": client, "apartment": apartment, "title": job["title"] or apartment,
            "status": job["status"],
            "error": job["error"] if job["status"] == "failed" else None,
            "log": tail(settings.logs_dir / job["log"]) if job["log"] else [],
            "queue_position": positions.get((client, apartment)) if job["status"] == "queued" else None,
            "files": count, "bytes": size,
            "created": iso(job["created"]), "updated": iso(job["updated"]),
            "queued_at": iso(job["queued_at"]), "started_at": iso(job["started_at"]),
            "finished_at": iso(job["finished_at"]),
            "tour_url": tour_path(client, apartment) if has_tour(client, apartment) else None,
        }
        if files:
            out["file_list"] = list_files(job_dir(job))
        return out

    def sync_jobs() -> None:
        """Job folders copied onto the computer by hand are picked up as jobs, and jobs whose
        folder and tour have both been deleted by hand leave the list."""
        known = set()
        for job in db.jobs():
            key = (job["client"], job["apartment"])
            gone = not (settings.jobs_dir / key[0] / key[1]).is_dir() and not has_tour(*key)
            if gone and job["status"] not in ("queued", "building"):
                db.remove_job(*key)
            else:
                known.add(key)
        for folder in settings.jobs_dir.glob("*/*"):
            key = (folder.parent.name, folder.name)
            if key in known or not folder.is_dir():
                continue
            try:
                if (safe_name(key[0]), safe_name(key[1])) != key:
                    continue
            except BadName:
                continue
            db.add_job(*key, status="built" if has_tour(*key) else "uploading", created_by="found on disk")

    def find_job(client: str, apartment: str) -> dict:
        client, apartment = safe_name(client, "client name"), safe_name(apartment, "apartment name")
        job = db.job(client, apartment)
        if not job:
            raise HTTPException(404, "There is no job with that client and apartment name. Create it first.")
        return job

    def not_while_building(job: dict) -> None:
        if job["status"] in ("queued", "building"):
            raise HTTPException(409, "This job is being built right now, so its files cannot change. "
                                     "Wait for the build to finish, or stop it first.")

    def missing_for_build(folder: Path) -> str | None:
        if not any((folder / name).is_file() for name in TRAJECTORY_NAMES):
            return ("This job cannot be built yet: the scan path file is missing. "
                    "Upload trajectory.txt from Lidar Extractor, then try again.")
        photos = folder / "photos"
        if not photos.is_dir() or not any(p.suffix.lower() in PHOTO_TYPES for p in photos.iterdir() if p.is_file()):
            return ("This job cannot be built yet: there are no photos. "
                    "Upload the 360 photos into the photos folder, then try again.")
        return None

    @app.get("/api/jobs")
    def list_jobs(_user: dict = Depends(staff)):
        sync_jobs()
        positions = {(r["client"], r["apartment"]): i + 1 for i, r in enumerate(db.queue())}
        return [present(job, positions) for job in db.jobs()]

    @app.post("/api/jobs")
    async def create_job(request: Request, user: dict = Depends(staff)):
        body = await json_body(request)
        client = safe_name(body.get("client"), "client name")
        apartment = safe_name(body.get("apartment"), "apartment name")
        title = text_field(body, "title", limit=200).strip()
        sync_jobs()
        existing = db.job_like(client, apartment)
        if existing:
            if title and title != existing["title"]:
                existing = db.update_job(existing["client"], existing["apartment"], title=title)
            return JSONResponse(present(existing, files=True), status_code=200)
        client = db.client_like(client) or client        # one folder per client, whatever the capitals
        (settings.jobs_dir / client / apartment).mkdir(parents=True, exist_ok=True)
        job = db.add_job(client, apartment, title=title, created_by=user["email"])
        return JSONResponse(present(job, files=True), status_code=201)

    @app.get("/api/jobs/{client}/{apartment}")
    def get_job(client: str, apartment: str, _user: dict = Depends(staff)):
        return present(find_job(client, apartment), files=True)

    @app.head("/api/jobs/{client}/{apartment}/files/{path:path}")
    def file_offset(client: str, apartment: str, path: str, _user: dict = Depends(staff)):
        job = find_job(client, apartment)
        target = inside(job_dir(job), safe_relpath(path))
        size, done = stored(target)
        headers = {"Upload-Offset": str(size), "Upload-Complete": "1" if done else "0"}
        if done and size <= SHA_ON_HEAD_BYTES:
            # lets the phone see that a file it changed (job.json after a room was renamed)
            # is not the one the office holds; large files are not read for a question
            headers["Upload-Sha256"] = file_sha256(target)
        return Response(headers=headers)

    @app.put("/api/jobs/{client}/{apartment}/files/{path:path}")
    async def put_file(client: str, apartment: str, path: str, request: Request,
                       offset: int = Query(0, ge=0), _user: dict = Depends(staff)):
        job = find_job(client, apartment)
        not_while_building(job)
        target = inside(job_dir(job), safe_relpath(path))
        complete = request.headers.get("upload-complete", "").strip().lower() in ("1", "true")
        sha256 = request.headers.get("upload-sha256", "").strip() or None
        if sha256 and not _SHA256.match(sha256):
            raise HTTPException(400, "Upload-Sha256 must be the 64 letters and digits of a SHA-256 checksum.")
        length = request.headers.get("content-length")
        length = int(length) if length and length.isdigit() else None
        before = stored(target)
        try:
            result = await uploads.receive(request.stream(), target, offset, complete=complete,
                                           sha256=sha256, length=length)
        except ClientDisconnect:
            _sizes.pop((job["client"], job["apartment"]), None)
            return Response(status_code=400)      # nobody is listening; what arrived is kept
        _sizes.pop((job["client"], job["apartment"]), None)
        if stored(target) != before and job["status"] in ("built", "failed"):
            db.update_job(job["client"], job["apartment"], status="uploading")
        else:
            db.update_job(job["client"], job["apartment"])
        return JSONResponse(result, headers={"Upload-Offset": str(result["offset"]),
                                             "Upload-Complete": "1" if result["complete"] else "0"})

    @app.delete("/api/jobs/{client}/{apartment}/files/{path:path}")
    def delete_file(client: str, apartment: str, path: str, _user: dict = Depends(staff)):
        job = find_job(client, apartment)
        not_while_building(job)
        folder = job_dir(job)
        if not remove(folder, inside(folder, safe_relpath(path))):
            raise HTTPException(404, "That file is not in the job.")
        _sizes.pop((job["client"], job["apartment"]), None)
        if job["status"] in ("built", "failed"):
            db.update_job(job["client"], job["apartment"], status="uploading")
        return {"ok": True}

    def queue_build(client: str, apartment: str) -> dict:
        job = find_job(client, apartment)
        if job["status"] in ("queued", "building"):
            return present(job)                  # asking twice is fine
        folder = job_dir(job)
        promote_parts(folder)
        _sizes.pop((job["client"], job["apartment"]), None)
        problem = missing_for_build(folder)
        if problem:
            raise HTTPException(409, problem)
        return present(queue.enqueue(job["client"], job["apartment"]))

    @app.post("/api/jobs/{client}/{apartment}/finish")
    def finish_job(client: str, apartment: str, _user: dict = Depends(staff)):
        return queue_build(client, apartment)

    @app.post("/api/jobs/{client}/{apartment}/sent")
    def phone_has_sent(client: str, apartment: str, _user: dict = Depends(staff)):
        """The phone has sent what it has. Nothing is built and no unfinished upload is touched:
        the scanner's files usually come later, from a computer, and that upload says "finish"."""
        job = find_job(client, apartment)
        answer = present(job, files=True)
        answer["waiting_for"] = None if job["status"] in ("queued", "building") else missing_for_build(job_dir(job))
        return answer

    @app.post("/api/jobs/{client}/{apartment}/build")
    def build_again(client: str, apartment: str, _user: dict = Depends(staff)):
        return queue_build(client, apartment)

    @app.post("/api/jobs/{client}/{apartment}/cancel")
    def cancel_build(client: str, apartment: str, _user: dict = Depends(staff)):
        job = find_job(client, apartment)
        return present(queue.cancel(job["client"], job["apartment"]))

    @app.get("/api/jobs/{client}/{apartment}/log")
    def job_log(client: str, apartment: str, _user: dict = Depends(staff)):
        job = find_job(client, apartment)
        if not job["log"]:
            return PlainTextResponse("This job has not been built yet.")
        path = settings.logs_dir / job["log"]
        try:
            with open(path, "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 2_000_000))
                return PlainTextResponse(f.read().decode("utf-8", "replace"))
        except OSError:
            return PlainTextResponse("The log of this build is no longer on the computer.")

    @app.get("/api/status")
    def status(_user: dict = Depends(staff)):
        disk = shutil.disk_usage(settings.data)
        jobs = db.jobs()
        return {"version": __version__, "free_bytes": disk.free, "total_bytes": disk.total,
                "building": sum(j["status"] == "building" for j in jobs),
                "queued": sum(j["status"] == "queued" for j in jobs)}

    # ----------------------------------------------------------------- tours

    _tours: dict[tuple[str, str], tuple[tuple, dict]] = {}

    def tour_info(client: str, apartment: str) -> dict | None:
        """What the lists and the link preview need from tour.json. None when there is no tour."""
        folder = settings.tours_dir / client / apartment
        try:
            now = (folder / "tour.json").stat()
        except OSError:
            _tours.pop((client, apartment), None)
            return None
        cached = _tours.get((client, apartment))
        if cached and cached[0] == (now.st_mtime_ns, now.st_size):
            return cached[1]
        found = read_build(folder)
        if not found:
            return None
        build, raw, file = found
        try:
            tour = json.loads(raw.decode("utf-8"))
            panos = {p["id"]: p for p in tour.get("panos", [])}
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
        first = panos.get(tour.get("start")) or next(iter(panos.values()), {})
        info = {
            "title": tour.get("title") or apartment, "client_name": tour.get("client") or client,
            "photos": len(panos), "built": iso(file.st_mtime), "build": build,
            "cover": f"panos/{first['id']}/{first['thumb']}" if first.get("thumb") else None,
        }
        _tours[(client, apartment)] = ((file.st_mtime_ns, file.st_size), info)
        return info

    def present_tour(client: str, apartment: str, info: dict, *, with_owners: bool) -> dict:
        details = (notes.read(client, apartment)[0] or {}).get("details") or {}
        base = tour_path(client, apartment)
        out = {
            "client": client, "apartment": apartment,
            "title": details.get("title") or info["title"], "client_name": info["client_name"],
            "photos": info["photos"], "built": info["built"],
            "url": base, "edit_url": base + "?edit",
            "cover_url": base + "tour/" + info["cover"] if info["cover"] else None,
        }
        if with_owners:
            out["owners"] = [o["email"] for o in db.owners_of(client, apartment)]
        return out

    def find_tour(client: str, apartment: str) -> tuple[str, str, dict]:
        try:
            client, apartment = safe_name(client), safe_name(apartment)
        except BadName:
            raise HTTPException(404, "There is no tour at this address.") from None
        info = tour_info(client, apartment)
        if not info:
            raise HTTPException(404, "There is no tour at this address.")
        return client, apartment, info

    @app.get("/api/tours")
    def list_tours(user: dict = Depends(signed_in)):
        if user["role"] == "staff":
            keys = sorted((f.parent.parent.name, f.parent.name) for f in settings.tours_dir.glob("*/*/tour.json")
                          if not f.parent.name.startswith("."))
        else:
            keys = db.owner_tours(user["id"])
        tours = []
        for client, apartment in keys:
            info = tour_info(client, apartment)
            if info:
                tours.append(present_tour(client, apartment, info, with_owners=user["role"] == "staff"))
        return tours

    @app.get("/api/tours/{client}/{apartment}/annotations")
    def read_annotations(client: str, apartment: str, request: Request):
        client, apartment, _info = find_tour(client, apartment)
        user = identify(request)
        data, revision = notes.read(client, apartment)
        return JSONResponse({"revision": revision, "annotations": data,
                             "canEdit": can_edit(user, client, apartment),
                             "user": user["email"] if user else None},
                            headers={"Cache-Control": "no-store"})

    @app.put("/api/tours/{client}/{apartment}/annotations")
    async def save_annotations(client: str, apartment: str, request: Request, user: dict = Depends(signed_in)):
        client, apartment, _info = find_tour(client, apartment)
        if not can_edit(user, client, apartment):
            raise HTTPException(403, "This account cannot change this tour. Sign in as its owner.")
        body = await json_body(request, limit=2_000_000)
        try:
            revision = await run_in_threadpool(notes.write, client, apartment, body.get("annotations"),
                                               str(body.get("revision", "")), user["email"])
        except BadAnnotations as err:
            raise HTTPException(422, str(err)) from None
        except Conflict as err:
            return JSONResponse({"detail": "This tour was changed somewhere else since you opened it.",
                                 "revision": err.revision, "annotations": err.data}, status_code=409)
        return {"revision": revision}

    # ---------------------------------------------------------------- owners

    def present_owner(user: dict) -> dict:
        tours = []
        for client, apartment in db.owner_tours(user["id"]):
            info = tour_info(client, apartment)
            tours.append({"client": client, "apartment": apartment, "title": info["title"] if info else apartment,
                          "ready": bool(info), "url": tour_path(client, apartment)})
        return {"id": user["id"], "email": user["email"], "name": user["name"],
                "created": iso(user["created"]), "tours": tours}

    def find_owner(owner_id: int) -> dict:
        user = db.user(owner_id)
        if not user or user["role"] != "owner":
            raise HTTPException(404, "That owner account does not exist any more.")
        return user

    @app.get("/api/owners")
    def list_owners(_user: dict = Depends(staff)):
        return [present_owner(u) for u in db.users("owner")]

    @app.post("/api/owners")
    async def add_owner(request: Request, _user: dict = Depends(staff)):
        body = await json_body(request)
        email = clean_email(text_field(body, "email", required=True))
        if not _EMAIL.match(email) or len(email) > 254:
            raise HTTPException(400, "That does not look like an email address. Check it and try again.")
        client = safe_name(body.get("client"), "client name")
        apartment = safe_name(body.get("apartment"), "apartment name")
        if not db.job(client, apartment) and not has_tour(client, apartment):
            raise HTTPException(404, "There is no tour or job with that client and apartment name.")
        name = text_field(body, "name", limit=120).strip()
        password = text_field(body, "password", limit=1000)
        user = db.user_by_email(email)
        shown = None
        created = user is None
        if user and user["role"] != "owner":
            raise HTTPException(409, "This email belongs to a staff account. Staff can already change every tour.")
        if user is None:
            if password:
                check_new_password(password)
            shown = password or new_password()
            user = db.add_user(email, "owner", await run_in_threadpool(hash_password, shown), name)
        db.grant(user["id"], client, apartment)
        base = tour_path(client, apartment)
        return JSONResponse({"created": created, "owner": present_owner(user), "password": shown,
                             "visitor_url": base, "owner_url": base + "?edit"},
                            status_code=201 if created else 200)

    @app.post("/api/owners/{owner_id}/password")
    async def reset_owner_password(owner_id: int, _user: dict = Depends(staff)):
        user = find_owner(owner_id)
        shown = new_password()
        db.set_password(user["id"], await run_in_threadpool(hash_password, shown))
        return {"email": user["email"], "password": shown}

    @app.delete("/api/owners/{owner_id}/tours/{client}/{apartment}")
    def revoke_tour(owner_id: int, client: str, apartment: str, _user: dict = Depends(staff)):
        user = find_owner(owner_id)
        db.revoke(user["id"], safe_name(client), safe_name(apartment))
        return present_owner(user)

    @app.delete("/api/owners/{owner_id}")
    def remove_owner(owner_id: int, _user: dict = Depends(staff)):
        db.remove_user(find_owner(owner_id)["id"])
        return {"ok": True}

    # ----------------------------------------------------------------- pages

    def page(name: str) -> FileResponse:
        return FileResponse(PAGES / name, media_type="text/html", headers=PAGE_HEADERS)

    def to_sign_in(request: Request) -> RedirectResponse:
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/signin?next={quote(target, safe='')}", status_code=303)

    @app.get("/", include_in_schema=False)
    def home(request: Request):
        user = identify(request)
        if not user:
            return RedirectResponse("/signin", status_code=303)
        return RedirectResponse("/staff/" if user["role"] == "staff" else "/my", status_code=303)

    @app.get("/signin", include_in_schema=False)
    def sign_in_page():
        return page("signin.html")

    def staff_page(name: str):
        def view(request: Request):
            user = identify(request)
            if not user:
                return to_sign_in(request)
            if user["role"] != "staff":
                return RedirectResponse("/my", status_code=303)
            return page(name)
        return view

    app.get("/staff", include_in_schema=False)(lambda: RedirectResponse("/staff/", status_code=308))
    app.get("/staff/", include_in_schema=False)(staff_page("jobs.html"))
    app.get("/staff/upload", include_in_schema=False)(staff_page("upload.html"))
    app.get("/staff/owners", include_in_schema=False)(staff_page("owners.html"))

    def phone_app_file() -> Path | None:
        """The phone app's installable file: the newest .apk in <data>/app, else the one that came with the code."""
        for folder in (settings.data / "app", settings.phone_app):
            found = sorted(folder.glob("*.apk"), key=lambda f: f.stat().st_mtime) if folder.is_dir() else []
            if found:
                return found[-1]
        return None

    @app.get("/api/phone-app", include_in_schema=False)
    def phone_app_info(_user=Depends(staff)):
        file = phone_app_file()
        return {"available": file is not None, "name": file.name if file else None,
                "bytes": file.stat().st_size if file else None}

    @app.get("/phone-app", include_in_schema=False)
    def phone_app_download(request: Request):
        """Staff open this address on the phone, sign in, and the app downloads."""
        user = identify(request)
        if not user:
            return to_sign_in(request)
        if user["role"] != "staff":
            return RedirectResponse("/my", status_code=303)
        file = phone_app_file()
        if file is None:
            raise HTTPException(404, "The phone app is not on this server yet. Put its .apk file in the data folder, under app.")
        return FileResponse(file, media_type="application/vnd.android.package-archive", filename=file.name)

    @app.get("/my", include_in_schema=False)
    def my_page(request: Request):
        return page("my.html") if identify(request) else to_sign_in(request)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(PAGES / "assets" / "favicon.svg", media_type="image/svg+xml")

    # ------------------------------------------------------------- the tours

    def missing_page() -> HTMLResponse:
        return HTMLResponse((PAGES / "missing.html").read_text(encoding="utf-8"), status_code=404,
                            headers=PAGE_HEADERS)

    def viewer_page(client: str, apartment: str, info: dict, owner_tools: bool, request: Request) -> str:
        """The viewer's own page, pointed at this tour and told that a server stands behind it."""
        page_html = (settings.viewer / "index.html").read_text(encoding="utf-8")
        api = f"/api/tours/{quote(client, safe='')}/{quote(apartment, safe='')}/"
        attrs = f' data-server="{html.escape(api, quote=True)}"' + (" data-mode-switch" if owner_tools else "")
        attrs += f' data-tour="b/{info["build"]}/"'          # where this build's files are, seen from the page
        page_html = re.sub(r"<html\b([^>]*)>", lambda m: f"<html{m.group(1)}{attrs}>", page_html, count=1)
        # the page is served from /t/<client>/<apartment>/, its scripts and styles live in /viewer/
        page_html = re.sub(r'(\s(?:href|src)=")(?![a-zA-Z][a-zA-Z0-9+.-]*:|/|#)', r"\1/viewer/", page_html)
        details = (notes.read(client, apartment)[0] or {}).get("details") or {}
        title = html.escape(str(details.get("title") or info["title"]), quote=True)
        line = html.escape(str(details.get("subtitle") or "A 360 tour you can walk through."), quote=True)
        base = str(request.base_url).rstrip("/") + tour_path(client, apartment)
        head = [f"<title>{title} · Mantis Tours</title>",
                '<meta name="robots" content="noindex">',
                f'<meta property="og:title" content="{title}">',
                f'<meta property="og:description" content="{line}">',
                '<meta property="og:type" content="website">']
        if info["cover"]:
            head.append(f'<meta property="og:image" content="{html.escape(base + "tour/" + info["cover"], quote=True)}">')
        return re.sub(r"<title>.*?</title>", lambda _m: "\n".join(head), page_html, count=1, flags=re.S)

    @app.get("/t/{client}/{apartment}", include_in_schema=False)
    def tour_without_slash(client: str, apartment: str, request: Request):
        query = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(f"/t/{quote(client, safe='')}/{quote(apartment, safe='')}/{query}", status_code=308)

    @app.get("/t/{client}/{apartment}/", include_in_schema=False)
    def tour_page(client: str, apartment: str, request: Request):
        try:
            client, apartment, info = find_tour(client, apartment)
        except HTTPException:
            return missing_page()
        owner_tools = can_edit(identify(request), client, apartment)
        return HTMLResponse(viewer_page(client, apartment, info, owner_tools, request),
                            headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex"})

    @app.get("/t/{client}/{apartment}/tour/{path:path}", include_in_schema=False)
    async def tour_file(client: str, apartment: str, path: str, request: Request):
        try:
            parts = (safe_name(client), safe_name(apartment), *safe_relpath(path))
        except BadName:
            raise HTTPException(404, "There is no such file in this tour.") from None
        response = await tours_static.get_response("/".join(parts), request.scope)
        if response.status_code == 404:
            raise HTTPException(404, "There is no such file in this tour.")
        # always ask whether the file has changed: a rebuilt tour keeps the same file names
        response.headers["Cache-Control"] = "no-cache"
        return response

    def live_build(client: str, apartment: str) -> str | None:
        info = tour_info(client, apartment)
        return info["build"] if info else None

    @app.get("/t/{client}/{apartment}/b/{build}/{path:path}", include_in_schema=False)
    def build_file(client: str, apartment: str, build: str, path: str, request: Request):
        """A file of one particular build. It never changes, so the browser may keep it for a year."""
        def refuse(status: int, why: str) -> HTTPException:
            return HTTPException(status, why, headers={"Cache-Control": "no-store"})

        missing = refuse(404, "There is no such file in this tour.")
        try:
            client, apartment, parts = safe_name(client), safe_name(apartment), safe_relpath(path)
        except BadName:
            raise missing from None
        live = settings.tours_dir / client / apartment
        with queue.swapping:                  # not in the middle of a publish, when neither folder is in its place
            current = live_build(client, apartment)
            if not current or not _BUILD_ID.fullmatch(build):
                raise missing                 # a deleted tour takes its earlier builds with it
            folder = live if build == current else settings.previous_dir / client / apartment / build
            try:
                finished = (folder / "tour.json").stat()
            except OSError:
                raise refuse(410, "This tour has been rebuilt. Open it again to see the newest version.") from None
            owners_file = tuple(p.lower() for p in parts) == ("annotations.json",)
            try:
                # what the owner changes is the same for every build, and lives with the newest
                target = inside(live if owners_file else folder, parts)
                file = target.stat()
            except (BadName, OSError, ValueError):
                raise missing from None
        if not stat.S_ISREG(file.st_mode):
            raise missing
        response = _BuildFile(target, stat_result=file)
        response.choose_again = lambda: build_file(client, apartment, build, path, request)
        if folder == live:
            response.still_there = lambda: (live_build(client, apartment) == build
                                            and target.stat().st_mtime_ns == file.st_mtime_ns)
        # tour.json is the last file a build writes. Anything newer was put into the folder afterwards,
        # by hand or by a copy still in progress, and may change again.
        if owners_file or file.st_mtime_ns > finished.st_mtime_ns:
            response.headers["Cache-Control"] = "no-cache"
        else:
            response.headers["Cache-Control"] = FOR_GOOD
        if tours_static.is_not_modified(response.headers, request.headers):
            return NotModifiedResponse(response.headers)
        return response

    app.mount("/app", _AskFirst(directory=PAGES / "assets"), name="app")
    app.mount("/viewer", _AskFirst(directory=settings.viewer, html=True), name="viewer")
    return app
