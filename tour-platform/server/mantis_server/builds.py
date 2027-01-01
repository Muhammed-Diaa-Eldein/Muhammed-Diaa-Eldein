"""The build queue: one tour is built at a time, in a separate process.

The queue is the jobs table (status `queued`, oldest first), so it is still
there after a restart. Each build writes into a scratch folder and takes the
place of the live tour only when it has finished, so a build that fails, or a
visitor who arrives halfway, never meets a half-written tour.

Each build has an id, which is part of the address of its files. The build it
replaces is kept for a while under `previous/`, so a page that was opened
before the rebuild goes on finding the files it started with.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .annotations import AnnotationStore
from .config import Settings
from .db import Database

STOPPED = "Stopped before it finished."


def tail(path: Path, lines: int = 12, block: int = 8192) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - block))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [line.rstrip() for line in text.splitlines() if line.strip()][-lines:]


def _retry(action, tries: int = 8, pause: float = 0.75):
    """Windows refuses to rename a folder while a file in it is being read; wait and try again."""
    for attempt in range(tries):
        try:
            return action()
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(pause)


def read_build(folder: Path) -> tuple[str, bytes, os.stat_result] | None:
    """The id of the build in this folder, with its tour.json. None when there is no tour.

    The id comes from what tour.json says and when it was written. Nothing has to be stored, so
    tours made before there were ids have one too. The time is needed: putting a better splat into
    a finished tour writes tour.json again with the same words in it.
    """
    tour_file = folder / "tour.json"
    try:
        for _ in range(5):
            before = tour_file.stat()
            raw = tour_file.read_bytes()
            after = tour_file.stat()
            if (before.st_mtime_ns, before.st_size) == (after.st_mtime_ns, after.st_size):
                break                         # nobody wrote to it while it was being read
            time.sleep(0.02)
    except OSError:
        return None
    return hashlib.sha256(b"%d\n" % after.st_mtime_ns + raw).hexdigest()[:12], raw, after


class BuildQueue:
    def __init__(self, settings: Settings, db: Database, annotations: AnnotationStore):
        self.settings, self.db, self.annotations = settings, db, annotations
        self._wake = threading.Event()
        self._closing = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._running: tuple[str, str] | None = None
        self._process: subprocess.Popen | None = None
        self._cancel = False                 # someone pressed Stop on the build that is running
        # held for the moment in which one build's folder takes the place of another's
        self.swapping = threading.Lock()

    # ---------------------------------------------------------------- control

    def start(self) -> None:
        again = self.db.requeue_interrupted()
        self._sweep()
        if again:
            print(f"{again} build(s) were interrupted when the server last stopped and are queued again.")
        self._closing = False
        self._thread = threading.Thread(target=self._loop, name="build-queue", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop for a shutdown. A build in progress is left marked `building`, so the next start redoes it."""
        self._closing = True
        self._wake.set()
        with self._lock:
            process = self._process
        if process and process.poll() is None:
            process.terminate()
        if self._thread:
            self._thread.join(timeout=15)

    def enqueue(self, client: str, apartment: str) -> dict:
        job = self.db.job(client, apartment)
        if job["status"] not in ("queued", "building"):
            job = self.db.update_job(client, apartment, status="queued", queued_at=time.time(), error=None)
        self._wake.set()
        return job

    def cancel(self, client: str, apartment: str) -> dict:
        if self.db.unqueue(client, apartment):
            return self.db.job(client, apartment)
        job = self.db.job(client, apartment)
        if job["status"] == "building":
            with self._lock:
                if self._running == (client, apartment):
                    self._cancel = True
                    if self._process:
                        self._process.terminate()
                    return job
            # marked as building, yet nothing is running: put the record right
            return self.db.update_job(client, apartment, status="failed", error=STOPPED, finished_at=time.time())
        return job

    def position(self, client: str, apartment: str) -> int | None:
        for i, row in enumerate(self.db.queue()):
            if (row["client"], row["apartment"]) == (client, apartment):
                return i + 1
        return None

    # ------------------------------------------------------------------- work

    def _sweep(self) -> None:
        """Remove scratch folders left by a build that was cut short, and builds kept longer than needed."""
        for folder in self.settings.work_dir.glob("*"):
            shutil.rmtree(folder, ignore_errors=True)
        for folder in self.settings.tours_dir.glob("*/.old-*"):      # made by earlier versions of this server
            shutil.rmtree(folder, ignore_errors=True)
        for folder in self.settings.previous_dir.glob("*/*"):
            if (self.settings.tours_dir / folder.parent.name / folder.name / "tour.json").is_file():
                self._prune(folder)
            else:                             # the tour was deleted by hand
                shutil.rmtree(folder, ignore_errors=True)

    def _prune(self, folder: Path) -> None:
        """Keep the newest earlier builds of one tour and remove the rest."""
        def built(build: Path) -> float:
            try:
                return (build / "tour.json").stat().st_mtime
            except OSError:
                return 0.0                    # half removed already

        builds = sorted(folder.glob("*"), key=built, reverse=True)
        for build in builds[max(0, self.settings.keep_builds - 1):]:
            shutil.rmtree(build, ignore_errors=True)

    def _loop(self) -> None:
        while not self._closing:
            job = self.db.next_queued()
            if job is None:
                self._wake.wait(timeout=2.0)
                self._wake.clear()
                continue
            try:
                self._build(job["client"], job["apartment"])
            except Exception as err:          # a fault here must not stop the queue for everyone else
                self.db.update_job(job["client"], job["apartment"], status="failed", finished_at=time.time(),
                                   error=f"The server could not run the build: {err}")

    def command(self, job_dir: Path, out: Path) -> list[str]:
        return [self.settings.python, "-m", "mantis_tour.build", str(job_dir), "--out", str(out),
                *self.settings.build_args]

    def _build(self, client: str, apartment: str) -> None:
        s = self.settings
        job_dir = s.jobs_dir / client / apartment
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        log_path = s.logs_dir / client / apartment / f"build-{stamp}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._running, self._process, self._cancel = (client, apartment), None, False
        if not self.db.claim(client, apartment, log_path.relative_to(s.logs_dir).as_posix()):
            with self._lock:
                self._running = None
            return                            # cancelled while it waited
        scratch = s.work_dir / uuid.uuid4().hex
        staged = scratch / "tour"
        scratch.mkdir(parents=True, exist_ok=True)
        command = self.command(job_dir, staged)
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(s.pipeline), env.get("PYTHONPATH", "")]))
        started = time.time()
        deadline = started + s.build_timeout_hours * 3600
        timed_out = False
        with open(log_path, "w", encoding="utf-8") as log:
            log.write(f"Build of {client} / {apartment}, started {datetime.now().astimezone():%Y-%m-%d %H:%M:%S %z}\n")
            log.write("Command: " + " ".join(command) + "\n\n")
            log.flush()
            found = self._look_over(job_dir, env, log)
            with self._lock:
                if not self._cancel and not self._closing:
                    self._process = subprocess.Popen(
                        command, cwd=s.pipeline, env=env, stdout=log, stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                process = self._process
            code = None
            if process:
                while process.poll() is None:
                    if time.time() > deadline:
                        timed_out = True
                        process.terminate()
                        break
                    time.sleep(0.25)
                try:
                    code = process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    code = process.wait()
        with self._lock:
            cancelled = self._cancel
            self._running = self._process = None

        def note(line: str) -> None:
            with open(log_path, "a", encoding="utf-8") as log:
                log.write(line + "\n")

        if self._closing and code != 0:
            note("\nThe server was stopped during this build. It starts again when the server does.")
            shutil.rmtree(scratch, ignore_errors=True)
            return
        error = None
        if cancelled:
            error = STOPPED
        elif timed_out:
            error = f"The build took longer than {s.build_timeout_hours:g} hours and was stopped."
        elif code != 0 or not (staged / "tour.json").exists():
            # what the look over the files found is usually the clearer explanation
            error = (" ".join(found)[:600] if found else None) \
                or self._reason(log_path) or f"The build stopped with an error (code {code})."
        else:
            try:
                self._finish_tour(staged, client, apartment, job_dir)
                self._publish(staged, s.tours_dir / client / apartment, client, apartment)
            except OSError as err:
                error = f"The tour was built but could not be put in place: {err}"
        shutil.rmtree(scratch, ignore_errors=True)
        took = time.time() - started
        if error:
            note(f"\nFAILED after {took:.0f} s: {error}")
            self.db.update_job(client, apartment, status="failed", error=error, finished_at=time.time())
        else:
            note(f"\nDone in {took:.0f} s. The tour is live.")
            self.db.update_job(client, apartment, status="built", error=None, finished_at=time.time())

    def _look_over(self, job_dir: Path, env: dict, log) -> list[str]:
        """Write what `mantis_tour.check` says about the job at the top of the log; return its problems.

        It never stops a build: the build itself decides whether it can go on.
        """
        try:
            done = subprocess.run(
                [self.settings.python, "-m", "mantis_tour.check", str(job_dir), "--json"],
                cwd=self.settings.pipeline, env=env, capture_output=True, text=True, encoding="utf-8",
                timeout=600, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            findings = json.loads(done.stdout)["findings"]
        except Exception:                     # an older pipeline without the checker, or a fault in it
            return []
        log.write("A look over the files:\n")
        for f in findings:
            mark = {"ok": "  ok     ", "note": "  note   ", "problem": "  PROBLEM"}.get(f.get("level"), "  ")
            log.write(f"{mark} {f.get('about', '')}: {f.get('text', '')}\n")
        log.write("\n")
        log.flush()
        return [f["text"] for f in findings if f.get("level") == "problem"]

    @staticmethod
    def _reason(log_path: Path) -> str | None:
        """The pipeline's own explanation, which it prints after `Could not build the tour:`."""
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        marker = "Could not build the tour:"
        if marker in text:
            return " ".join(text.rsplit(marker, 1)[1].split())[:600] or None
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return lines[-1][:600] if len(lines) > 2 else None

    def _finish_tour(self, staged: Path, client: str, apartment: str, job_dir: Path) -> None:
        """Fill in the tour's name and client from the job when the job's own file did not give them."""
        meta = {}
        try:
            meta = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        if isinstance(meta, dict) and meta.get("title") and meta.get("client"):
            return
        row = self.db.job(client, apartment) or {}
        tour_file = staged / "tour.json"
        tour = json.loads(tour_file.read_text(encoding="utf-8"))
        tour["title"] = (isinstance(meta, dict) and meta.get("title")) or row.get("title") or apartment
        tour["client"] = (isinstance(meta, dict) and meta.get("client")) or client
        tour_file.write_text(json.dumps(tour, indent=1, ensure_ascii=False), encoding="utf-8")

    def _publish(self, staged: Path, live: Path, client: str, apartment: str) -> None:
        """Put the finished tour where visitors open it, keeping what the owner has added."""
        live.parent.mkdir(parents=True, exist_ok=True)
        previous = self.settings.previous_dir / client / apartment
        with self.annotations.lock:
            if not live.exists():
                shutil.rmtree(previous, ignore_errors=True)      # the tour was deleted by hand: so are its earlier builds
                _retry(lambda: os.replace(staged, live))
                return
            kept = live / "annotations.json"
            if kept.exists():
                shutil.copy2(kept, staged / "annotations.json")
            current = read_build(live)
            # without a tour.json no page can have been opened on it, and it goes with the scratch folder
            old = previous / current[0] if current else staged.parent / "old"
            shutil.rmtree(old, ignore_errors=True)
            old.parent.mkdir(parents=True, exist_ok=True)

            def swap() -> None:
                with self.swapping:
                    os.replace(live, old)
                    try:
                        os.replace(staged, live)
                    except OSError:
                        os.replace(old, live)     # put the old tour back rather than leave nothing
                        raise

            try:
                _retry(swap)
            except PermissionError:
                # a file in the live tour is held open and Windows will not move the folder:
                # copy the old build aside, then the new files over the old ones
                spare = staged.parent / "spare"
                shutil.copytree(live, spare)
                os.replace(spare, old)
                # tour.json goes last and in one step. Until then the new files are newer than it,
                # and the server does not let browsers keep those.
                shutil.copytree(staged, live, dirs_exist_ok=True, ignore=shutil.ignore_patterns("tour.json"))
                fresh = live / ".tour.json.new"
                shutil.copy2(staged / "tour.json", fresh)
                _retry(lambda: os.replace(fresh, live / "tour.json"))
        self._prune(previous)
