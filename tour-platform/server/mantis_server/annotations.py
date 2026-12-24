"""What the owner adds to a tour (notes, place names, kept measurements, details).

The live copy is `annotations.json` in the tour folder, the same file the
viewer reads when a tour is hosted as plain files. Every save also goes into
a history folder outside the tours, where the last versions are kept.

A save names the revision it started from. If the file has changed since
(another tab, another person), the save is refused and the newer copy is sent
back, so nobody's work is overwritten without them seeing it.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

MAX_BYTES = 1_000_000
_LINK_STARTS = ("https://", "http://", "mailto:", "tel:")


class BadAnnotations(ValueError):
    pass


class Conflict(Exception):
    def __init__(self, revision: str, data: dict | None):
        super().__init__("changed since")
        self.revision = revision
        self.data = data


def _link(value) -> str:
    """A link that is safe to put on a page.

    Owners type `www.example.com` as often as the full address, and a link is shown to every
    visitor, so anything that does not start the way a web, mail or phone link does is made
    into a web address. That also takes the sting out of `javascript:` and its relatives.
    """
    if not isinstance(value, str):
        return ""
    link = value.strip()
    if not link or link.lower().startswith(_LINK_STARTS):
        return link
    return "https://" + link


def check(raw) -> dict:
    """Return the annotations, tidied, if they have the right shape. Raise BadAnnotations if not."""
    if not isinstance(raw, dict) or raw.get("format") != "mantis-notes":
        raise BadAnnotations("This is not a Mantis notes file.")
    shapes = {"details": dict, "places": dict, "notes": list, "measures": list}
    for key, kind in shapes.items():
        if key in raw and not isinstance(raw[key], kind):
            raise BadAnnotations(f"The notes file is damaged: {key!r} has the wrong shape.")
    if raw.get("start") is not None and not isinstance(raw["start"], dict):
        raise BadAnnotations("The notes file is damaged: 'start' has the wrong shape.")
    for item in [*raw.get("notes", []), *raw.get("measures", [])]:
        if not isinstance(item, dict):
            raise BadAnnotations("The notes file is damaged: a note or measurement has the wrong shape.")
    for place in raw.get("places", {}).values():
        if not isinstance(place, dict):
            raise BadAnnotations("The notes file is damaged: a place has the wrong shape.")
    clean = dict(raw)
    if "notes" in raw:
        clean["notes"] = [{**note, "link": _link(note["link"])} if "link" in note else note for note in raw["notes"]]
    if "contactUrl" in raw.get("details", {}):
        clean["details"] = {**raw["details"], "contactUrl": _link(raw["details"]["contactUrl"])}
    return clean


def revision_of(raw: bytes | None) -> str:
    return hashlib.sha256(raw).hexdigest()[:16] if raw is not None else "0"


class AnnotationStore:
    def __init__(self, tours_dir: Path, history_dir: Path, keep: int = 20):
        self.tours_dir = tours_dir
        self.history_dir = history_dir
        self.keep = keep
        # also held while a rebuilt tour is swapped in, so a save cannot land in the folder being replaced
        self.lock = threading.RLock()

    def _file(self, client: str, apartment: str) -> Path:
        return self.tours_dir / client / apartment / "annotations.json"

    def _read_bytes(self, client: str, apartment: str) -> bytes | None:
        try:
            return self._file(client, apartment).read_bytes()
        except FileNotFoundError:
            return None

    def read(self, client: str, apartment: str) -> tuple[dict | None, str]:
        with self.lock:
            raw = self._read_bytes(client, apartment)
        if raw is None:
            return None, "0"
        try:
            data = json.loads(raw)
        except ValueError:
            data = None                       # a damaged file reads as empty; its revision still guards the save
        return (data if isinstance(data, dict) else None), revision_of(raw)

    def write(self, client: str, apartment: str, data: dict, base_revision: str, by: str = "") -> str:
        new = json.dumps(check(data), indent=1, ensure_ascii=False).encode("utf-8")
        if len(new) > MAX_BYTES:
            raise BadAnnotations("There is too much text in the notes to save. Shorten the longest notes.")
        with self.lock:
            old = self._read_bytes(client, apartment)
            current = revision_of(old)
            if str(base_revision) != current:
                try:
                    theirs = json.loads(old) if old is not None else None
                except ValueError:
                    theirs = None
                raise Conflict(current, theirs)
            if old == new:
                return current
            history = self.history_dir / client / apartment
            history.mkdir(parents=True, exist_ok=True)
            if old is not None and not any(history.glob(f"*-{current}.json")):
                # the copy that was there before the first save here (it came with the job, or by hand)
                self._keep(history, old, current, "before the first save", stamp=time.time() - 1)
            target = self._file(client, apartment)
            temp = target.with_name(f".annotations-{os.getpid()}-{threading.get_ident()}.tmp")
            with open(temp, "wb") as f:
                f.write(new)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, target)
            revision = revision_of(new)
            self._keep(history, new, revision, by)
            self._prune(history)
            return revision

    def _keep(self, history: Path, raw: bytes, revision: str, by: str, stamp: float | None = None) -> None:
        stamp = time.time() if stamp is None else stamp
        when = time.strftime("%Y%m%dT%H%M%S", time.gmtime(stamp)) + f"{int(stamp % 1 * 1000):03d}Z"
        (history / f"{when}-{revision}.json").write_bytes(raw)
        with open(history / "saves.log", "a", encoding="utf-8") as log:
            log.write(f"{when}\t{revision}\t{by}\n")

    def _prune(self, history: Path) -> None:
        versions = sorted(history.glob("*.json"))
        for old in versions[:-self.keep]:
            try:
                old.unlink()
            except OSError:
                pass

    def versions(self, client: str, apartment: str) -> list[str]:
        return [p.name for p in sorted((self.history_dir / client / apartment).glob("*.json"))]
