"""The server's records: people, which owner may change which tour, and jobs.

One SQLite file in the data folder. SQLite keeps the records whole if the
computer loses power in the middle of a write.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

STATUSES = ("uploading", "queued", "building", "built", "failed")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL DEFAULT '',
    role          TEXT NOT NULL CHECK (role IN ('staff', 'owner')),
    password      TEXT NOT NULL,
    token_version INTEGER NOT NULL DEFAULT 1,
    created       REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS owner_tours (
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    client    TEXT NOT NULL,
    apartment TEXT NOT NULL,
    PRIMARY KEY (user_id, client, apartment)
);
CREATE TABLE IF NOT EXISTS jobs (
    client      TEXT NOT NULL,
    apartment   TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL,
    created     REAL NOT NULL,
    updated     REAL NOT NULL,
    queued_at   REAL,
    started_at  REAL,
    finished_at REAL,
    error       TEXT,
    log         TEXT,
    created_by  TEXT,
    PRIMARY KEY (client, apartment)
);
"""


def clean_email(email) -> str:
    return email.strip().lower() if isinstance(email, str) else ""


class Database:
    def __init__(self, path: Path):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _all(self, sql: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args=()) -> dict | None:
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
            return dict(row) if row else None

    def _run(self, sql: str, args=()) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    # ------------------------------------------------------------------ people

    def add_user(self, email: str, role: str, password_hash: str, name: str = "") -> dict:
        email = clean_email(email)
        with self._lock:
            self._db.execute("INSERT INTO users (email, name, role, password, created) VALUES (?, ?, ?, ?, ?)",
                             (email, name.strip(), role, password_hash, time.time()))
        return self.user_by_email(email)

    def user_by_email(self, email: str) -> dict | None:
        return self._one("SELECT * FROM users WHERE email = ?", (clean_email(email),))

    def user(self, user_id: int) -> dict | None:
        return self._one("SELECT * FROM users WHERE id = ?", (user_id,))

    def users(self, role: str | None = None) -> list[dict]:
        if role:
            return self._all("SELECT * FROM users WHERE role = ? ORDER BY email", (role,))
        return self._all("SELECT * FROM users ORDER BY role, email")

    def set_password(self, user_id: int, password_hash: str) -> None:
        """A new password signs the person out everywhere else."""
        self._run("UPDATE users SET password = ?, token_version = token_version + 1 WHERE id = ?",
                  (password_hash, user_id))

    def sign_out_everywhere(self, user_id: int) -> None:
        self._run("UPDATE users SET token_version = token_version + 1 WHERE id = ?", (user_id,))

    def remove_user(self, user_id: int) -> None:
        self._run("DELETE FROM users WHERE id = ?", (user_id,))

    def owner_tours(self, user_id: int) -> list[tuple[str, str]]:
        rows = self._all("SELECT client, apartment FROM owner_tours WHERE user_id = ? ORDER BY client, apartment",
                         (user_id,))
        return [(r["client"], r["apartment"]) for r in rows]

    def owns(self, user_id: int, client: str, apartment: str) -> bool:
        return self._one("SELECT 1 FROM owner_tours WHERE user_id = ? AND client = ? AND apartment = ?",
                         (user_id, client, apartment)) is not None

    def grant(self, user_id: int, client: str, apartment: str) -> None:
        self._run("INSERT OR IGNORE INTO owner_tours (user_id, client, apartment) VALUES (?, ?, ?)",
                  (user_id, client, apartment))

    def revoke(self, user_id: int, client: str, apartment: str) -> None:
        self._run("DELETE FROM owner_tours WHERE user_id = ? AND client = ? AND apartment = ?",
                  (user_id, client, apartment))

    def owners_of(self, client: str, apartment: str) -> list[dict]:
        return self._all("SELECT u.id, u.email, u.name FROM users u JOIN owner_tours t ON t.user_id = u.id "
                         "WHERE t.client = ? AND t.apartment = ? ORDER BY u.email", (client, apartment))

    # -------------------------------------------------------------------- jobs

    def job(self, client: str, apartment: str) -> dict | None:
        return self._one("SELECT * FROM jobs WHERE client = ? AND apartment = ?", (client, apartment))

    def job_like(self, client: str, apartment: str) -> dict | None:
        """The job with this name, ignoring capitals: Windows treats Flat and flat as one folder."""
        found = self.job(client, apartment)
        if found:
            return found
        want = (client.casefold(), apartment.casefold())
        for row in self._all("SELECT * FROM jobs"):
            if (row["client"].casefold(), row["apartment"].casefold()) == want:
                return row
        return None

    def client_like(self, client: str) -> str | None:
        for row in self._all("SELECT DISTINCT client FROM jobs"):
            if row["client"].casefold() == client.casefold():
                return row["client"]
        return None

    def jobs(self) -> list[dict]:
        return self._all("SELECT * FROM jobs ORDER BY updated DESC")

    def add_job(self, client: str, apartment: str, title: str = "", created_by: str = "",
                status: str = "uploading") -> dict:
        now = time.time()
        self._run("INSERT OR IGNORE INTO jobs (client, apartment, title, status, created, updated, created_by) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?)", (client, apartment, title, status, now, now, created_by))
        return self.job(client, apartment)

    def remove_job(self, client: str, apartment: str) -> None:
        self._run("DELETE FROM jobs WHERE client = ? AND apartment = ?", (client, apartment))

    def update_job(self, client: str, apartment: str, **fields) -> dict | None:
        fields["updated"] = time.time()
        names = ", ".join(f"{k} = ?" for k in fields)
        self._run(f"UPDATE jobs SET {names} WHERE client = ? AND apartment = ?",
                  (*fields.values(), client, apartment))
        return self.job(client, apartment)

    def next_queued(self) -> dict | None:
        return self._one("SELECT * FROM jobs WHERE status = 'queued' ORDER BY queued_at, created LIMIT 1")

    def queue(self) -> list[dict]:
        return self._all("SELECT client, apartment FROM jobs WHERE status = 'queued' ORDER BY queued_at, created")

    def claim(self, client: str, apartment: str, log: str) -> bool:
        """Mark a queued job as building. False when it was cancelled in the meantime."""
        now = time.time()
        return self._run("UPDATE jobs SET status = 'building', started_at = ?, finished_at = NULL, error = NULL, "
                         "log = ?, updated = ? WHERE client = ? AND apartment = ? AND status = 'queued'",
                         (now, log, now, client, apartment)) == 1

    def unqueue(self, client: str, apartment: str) -> bool:
        """Take a waiting job out of the queue. False when it was not waiting."""
        return self._run("UPDATE jobs SET status = 'uploading', queued_at = NULL, updated = ? "
                         "WHERE client = ? AND apartment = ? AND status = 'queued'",
                         (time.time(), client, apartment)) == 1

    def requeue_interrupted(self) -> int:
        """Builds that were running when the server stopped go back in the queue.

        They keep the time they were first queued, which is earlier than anything still waiting,
        so they run first.
        """
        return self._run("UPDATE jobs SET status = 'queued' WHERE status = 'building'")
