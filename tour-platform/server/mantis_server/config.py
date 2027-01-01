"""Where things live. Everything the server writes goes under one data folder."""

from __future__ import annotations

import secrets
import sys
from dataclasses import dataclass, field
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]          # tour-platform/


@dataclass
class Settings:
    data: Path
    viewer: Path = _REPO / "viewer"
    pipeline: Path = _REPO / "pipeline"
    # where the phone app's installable file is looked for (the newest .apk wins); <data>/app is looked in first
    phone_app: Path = _REPO / "app-android" / "dist"
    # extra words for `python -m mantis_tour.build`, for example ["--no-model"]
    build_args: list[str] = field(default_factory=list)
    python: str = sys.executable
    build_timeout_hours: float = 12.0
    token_days: int = 30
    # an upload is refused when it would leave less than this free on the data disk
    min_free_bytes: int = 2 * 1024 ** 3
    max_file_bytes: int = 64 * 1024 ** 3
    login_tries: int = 5                 # wrong passwords allowed for one email ...
    login_tries_per_address: int = 30    # ... and from one address ...
    login_window: float = 15 * 60        # ... within this many seconds
    history_versions: int = 20
    # the live build of a tour counts as one; the others are for pages that were opened before it
    keep_builds: int = 2

    def __post_init__(self):
        self.data = Path(self.data).resolve()
        self.viewer = Path(self.viewer).resolve()
        self.pipeline = Path(self.pipeline).resolve()
        self.phone_app = Path(self.phone_app).resolve()

    @property
    def jobs_dir(self) -> Path: return self.data / "jobs"
    @property
    def tours_dir(self) -> Path: return self.data / "tours"
    @property
    def previous_dir(self) -> Path: return self.data / "previous"
    @property
    def logs_dir(self) -> Path: return self.data / "logs"
    @property
    def work_dir(self) -> Path: return self.data / "work"
    @property
    def history_dir(self) -> Path: return self.data / "history"
    @property
    def db_path(self) -> Path: return self.data / "mantis.db"
    @property
    def key_path(self) -> Path: return self.data / "secret.key"

    def prepare(self) -> None:
        for folder in (self.data, self.jobs_dir, self.tours_dir, self.logs_dir, self.work_dir, self.history_dir):
            folder.mkdir(parents=True, exist_ok=True)

    def signing_key(self) -> bytes:
        """The key that signs sessions. Made on first run, kept only in the data folder."""
        self.prepare()
        path = self.key_path
        if not path.exists():
            try:
                with open(path, "xb") as f:
                    f.write(secrets.token_bytes(48))
                try:
                    path.chmod(0o600)
                except OSError:
                    pass                      # Windows keeps its own permissions
            except FileExistsError:
                pass                          # another process made it first
        key = path.read_bytes()
        if len(key) < 32:
            raise RuntimeError(f"The signing key in {path} is damaged. Delete the file and start again; "
                               "everyone will have to sign in again.")
        return key
