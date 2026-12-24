"""List the 360 photos of a job and match each one to a tripod stop."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .stops import Stop, describe

PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png"}

# Insta360 names stills IMG_YYYYMMDD_HHMMSS_00_xxx
_NAME_TIME = re.compile(r"(\d{8})_(\d{6})")


class MatchError(ValueError):
    """Photos and stops could not be paired with confidence."""


@dataclass
class Photo:
    path: Path
    camera_time: float | None      # seconds, on the camera's own clock
    stop: Stop | None = None
    note: str = ""

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class MatchReport:
    mode: str
    clock_offset: float | None = None     # scanner time = camera time + offset
    unused_stops: list[int] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)


def _time_from_name(name: str) -> float | None:
    m = _NAME_TIME.search(name)
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc).timestamp()


def _time_from_exif(path: Path) -> float | None:
    try:
        from PIL import Image
        with Image.open(path) as im:
            exif = im.getexif()
            raw = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)   # DateTimeOriginal / DateTime
        if not raw:
            return None
        dt = datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S")
        return dt.replace(tzinfo=timezone.utc).timestamp()
    except Exception:
        return None


def list_photos(folder: str | Path) -> list[Photo]:
    """Photos of a job in shooting order (by camera time, then by file name)."""
    folder = Path(folder)
    photos = []
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in PHOTO_SUFFIXES or p.name.startswith("."):
            continue
        t = _time_from_name(p.name)
        if t is None:
            t = _time_from_exif(p)
        photos.append(Photo(path=p, camera_time=t))
    if all(ph.camera_time is not None for ph in photos):
        photos.sort(key=lambda ph: (ph.camera_time, ph.name))
    return photos


# ---------------------------------------------------------------- matching

def match_by_order(photos: list[Photo], stops: list[Stop], t_start: float = 0.0) -> MatchReport:
    """First photo goes with the first stop, second with the second, and so on."""
    if len(photos) != len(stops):
        raise MatchError(
            f"Matching by order needs one photo per stop, but there are "
            f"{len(photos)} photos and {len(stops)} stops.\n"
            f"Stops found:\n{describe(stops, t_start)}\n"
            f"Fix: match by time instead, or remove the extra photo, or change the "
            f"minimum stop length so brief pauses are not counted.")
    for ph, st in zip(photos, stops):
        ph.stop = st
    return MatchReport(mode="order")


def estimate_clock_offset(photo_times: np.ndarray, stops: list[Stop], tolerance: float = 1.5
                          ) -> tuple[float, int, int]:
    """Find the camera-to-scanner clock offset that puts most photos inside stops.

    Returns (offset, photos explained by it, photos explained by the best
    clearly different offset). The second number shows how sure the answer is.
    """
    mids = np.array([s.mid for s in stops])
    t0 = np.array([s.t0 for s in stops]) - tolerance
    t1 = np.array([s.t1 for s in stops]) + tolerance

    def score(offset: float) -> int:
        shifted = photo_times + offset
        inside = (shifted[:, None] >= t0[None, :]) & (shifted[:, None] <= t1[None, :])
        used = set()
        hits = 0
        for row in inside:                       # each stop explains one photo at most
            for k in np.flatnonzero(row):
                if k not in used:
                    used.add(k)
                    hits += 1
                    break
        return hits

    candidates = np.unique(np.round((mids[None, :] - photo_times[:, None]).ravel(), 1))
    scores = np.array([score(c) for c in candidates])
    best_score = int(scores.max())
    best = candidates[scores == best_score]
    offset = float(np.median(best))
    different = np.abs(candidates - offset) > 10.0 + (best.max() - best.min())
    runner_up = int(scores[different].max()) if different.any() else 0
    return offset, best_score, runner_up


def match_by_time(photos: list[Photo], stops: list[Stop], *, clock_offset: float | None = None,
                  tolerance: float = 1.5) -> MatchReport:
    """Use each photo's capture time. The clock offset is worked out when not given."""
    missing = [ph.name for ph in photos if ph.camera_time is None]
    if missing:
        raise MatchError("No capture time could be read for: " + ", ".join(missing[:5]))
    if not stops:
        raise MatchError("No stops were found in the scan path.")

    times = np.array([ph.camera_time for ph in photos])
    report = MatchReport(mode="time")
    if clock_offset is None:
        clock_offset, hits, runner_up = estimate_clock_offset(times, stops, tolerance)
        report.messages.append(
            f"clock offset {clock_offset:+.1f}s places {hits} of {len(photos)} photos in a stop "
            f"(next best different offset: {runner_up})")
        if hits < len(photos):
            report.messages.append(f"{len(photos) - hits} photo(s) do not fall inside any stop")
        if runner_up >= hits and len(photos) > 1:
            raise MatchError(
                "The photo times fit the stops equally well in more than one way, so the "
                "clock offset is not certain. Give the offset by hand or match by order.")
    report.clock_offset = clock_offset

    used: set[int] = set()
    for ph in photos:
        ts = ph.camera_time + clock_offset
        best, best_d = None, None
        for s in stops:
            if s.index in used:
                continue
            d = 0.0 if s.t0 - tolerance <= ts <= s.t1 + tolerance else min(abs(ts - s.t0), abs(ts - s.t1))
            if best_d is None or d < best_d:
                best, best_d = s, d
        if best is not None and best_d == 0.0:
            ph.stop = best
            used.add(best.index)
        else:
            ph.note = "taken while the scanner was moving, or outside the scan"
    report.unused_stops = [s.index for s in stops if s.index not in used]
    return report


def read_marks(path: str | Path) -> list[float]:
    """Read stop marks: one scanner-clock timestamp per line (first number on the line).

    The real layout of the Raven's control-point file has not been seen yet;
    this reader takes the first number of each non-comment line.
    """
    marks = []
    for raw in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            marks.append(float(line.replace(",", " ").split()[0]))
        except ValueError:
            continue
    return sorted(marks)


def match_by_marks(photos: list[Photo], stops: list[Stop], marks: list[float]) -> MatchReport:
    """One button press per photo stop: the n-th photo goes with the n-th marked stop."""
    marked: list[Stop] = []
    for m in marks:
        inside = [s for s in stops if s.t0 - 1.0 <= m <= s.t1 + 1.0]
        if inside and (not marked or inside[0].index != marked[-1].index):
            marked.append(inside[0])
    if len(marked) != len(photos):
        raise MatchError(
            f"{len(marks)} marks point to {len(marked)} stops, but there are {len(photos)} photos.")
    for ph, st in zip(photos, marked):
        ph.stop = st
    used = {s.index for s in marked}
    return MatchReport(mode="marks", unused_stops=[s.index for s in stops if s.index not in used])
