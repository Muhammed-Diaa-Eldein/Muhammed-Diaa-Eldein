"""Look over a job folder before the long build, and say in plain words what is in it.

    python -m mantis_tour.check <job folder>
    python -m mantis_tour.check <job folder> --json
    python -m mantis_tour.check --path <any scan path file>      # describe an unknown file
    python -m mantis_tour.check --path <file> --write trajectory.txt

This is the tool for the first day with a new scanner: it does not assume the
scan path file has the expected layout. It works out which columns hold the
time, the position and the rotation, which unit the time is in, and whether the
rotation is written w-first or w-last, and it can write the path out again in
the layout the build reads.

Every finding is one of:
    ok       as expected
    note     worth knowing, the build will still run
    problem  the build will fail or give a wrong tour until this is fixed
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np

from .photos import list_photos, read_marks, match_by_marks, match_by_order, match_by_time, MatchError
from .rig import Rig
from .stops import find_stops
from .trajectory import Trajectory, TrajectoryError, read_tum, write_tum

PATH_NAMES = ["trajectory.txt", "trajectory.tum", "traj.txt", "poses.txt"]
CLOUD_NAMES = ["cloud.ply", "cloud.laz", "cloud.las", "cloud.pcd", "cloud.e57", "cloud.xyz", "pointcloud.ply"]
MARK_NAMES = ["marks.txt", "controlpoint.txt"]
KNOWN_CAMERAS = {15520: "Insta360 X6 full size", 11904: "Insta360 X5 full size", 7680: "8K export"}


@dataclass
class Finding:
    level: str          # ok | note | problem
    about: str          # path | photos | matching | cloud | rig | job
    text: str


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    facts: dict = field(default_factory=dict)

    def add(self, level: str, about: str, text: str) -> None:
        self.findings.append(Finding(level, about, text))

    @property
    def problems(self) -> int:
        return sum(f.level == "problem" for f in self.findings)

    def to_json(self) -> dict:
        return {"ready": self.problems == 0, "findings": [asdict(f) for f in self.findings], "facts": self.facts}


# ------------------------------------------------------------ scan path sniffing

@dataclass
class PathLayout:
    rows: int
    columns: int
    skipped_lines: int
    separator: str
    time_column: int
    time_unit: str                 # s | ms | us | ns
    position_columns: tuple[int, int, int]
    quat_columns: tuple[int, int, int, int] | None      # as (x, y, z, w)
    quat_order: str                # "x y z w" | "w x y z" | "unknown" | "none"
    notes: list[str] = field(default_factory=list)


def _numeric_rows(path: Path) -> tuple[np.ndarray, int, str]:
    """Every line of numbers in a text file, however it is separated."""
    rows, skipped, widths = [], 0, {}
    separator = "spaces"
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line[0] in "#%/":
                skipped += bool(line)
                continue
            if "," in line:
                separator = "commas"
            elif ";" in line:
                separator = "semicolons"
            elif "\t" in line and separator == "spaces":
                separator = "tabs"
            parts = line.replace(",", " ").replace(";", " ").split()
            try:
                values = [float(p) for p in parts]
            except ValueError:
                skipped += 1
                continue
            widths[len(values)] = widths.get(len(values), 0) + 1
            rows.append(values)
    if not rows:
        raise TrajectoryError(f"{path.name}: no lines of numbers found")
    width = max(widths, key=widths.get)
    skipped += sum(n for w, n in widths.items() if w != width)
    data = np.asarray([r for r in rows if len(r) == width], dtype=np.float64)
    return data, skipped, separator


def sniff_path(path: str | Path) -> tuple[PathLayout, Trajectory]:
    """Work out the layout of a scan path file and read it, whatever the column order."""
    path = Path(path)
    data, skipped, separator = _numeric_rows(path)
    n, width = data.shape
    notes: list[str] = []
    if width < 4:
        raise TrajectoryError(f"{path.name}: only {width} numbers per line; a path needs time and x, y, z")

    # the time: a column that only ever goes up, in steps a scanner would write
    # (between 5 and 400 poses a second). A frame counter also goes up, in steps of one.
    rising = [c for c in range(width)
              if np.ptp(data[:, c]) > 0 and np.mean(np.diff(data[:, c]) > 0) > 0.98]
    if not rising:
        raise TrajectoryError(f"{path.name}: no column that keeps increasing, so there is no time")
    time_col, unit, scale = None, "s", 1.0
    for c in rising:
        step = float(np.median(np.diff(data[:, c])))
        for name, s in (("s", 1.0), ("ms", 1e-3), ("us", 1e-6), ("ns", 1e-9)):
            if 1 / 400 <= step * s <= 1 / 5 + 1e-9:
                time_col, unit, scale = c, name, s
                break
        if time_col is not None:
            break
    if time_col is None:
        time_col = rising[0]
        step = float(np.median(np.diff(data[:, time_col])))
        notes.append(f"the time step is {step:g}, which does not look like seconds, milliseconds, "
                     f"microseconds or nanoseconds; it was read as seconds")
    counters = [c for c in rising if c != time_col]
    if counters:
        notes.append(f"column(s) {[c + 1 for c in counters]} also keep increasing (a frame number or a second "
                     f"clock) and were ignored")

    rest = [c for c in range(width) if c != time_col and c not in counters]
    # the rotation: four neighbouring columns whose squares add up to one
    quat_cols, order = None, "none"
    for i in range(len(rest) - 3):
        cols = rest[i:i + 4]
        if cols[3] - cols[0] != 3:
            continue
        norm = np.linalg.norm(data[:, cols], axis=1)
        if np.all(np.abs(norm - 1) < 2e-3):
            block = np.abs(data[:, cols])
            size = block.mean(axis=0)
            # A scanner carried upright mostly turns about the vertical, so the x and y parts
            # stay small. Their place in the block tells which way round it is written.
            small = np.argsort(size)[:2]
            small.sort()
            if size[small].max() < 0.5 * np.sort(size)[2]:
                if tuple(small) == (0, 1):
                    quat_cols, order = (cols[0], cols[1], cols[2], cols[3]), "x y z w"
                elif tuple(small) == (1, 2):
                    quat_cols, order = (cols[1], cols[2], cols[3], cols[0]), "w x y z"
            if quat_cols is None:
                quat_cols, order = (cols[0], cols[1], cols[2], cols[3]), "unknown"
                notes.append("the rotation columns were found, but not which way round they are written "
                             "(the scanner was not mostly upright, or its up direction is not z); "
                             "read as x y z w")
            break
    pos_candidates = [c for c in rest if quat_cols is None or c not in quat_cols]
    if len(pos_candidates) < 3:
        raise TrajectoryError(f"{path.name}: could not find three position columns")
    pos_cols = tuple(pos_candidates[:3])
    if len(pos_candidates) > 3:
        notes.append(f"{len(pos_candidates) - 3} extra column(s) were ignored")

    t = data[:, time_col] * scale
    xyz = data[:, pos_cols]
    if quat_cols is not None:
        quat = data[:, quat_cols]
        quat = quat / np.linalg.norm(quat, axis=1)[:, None]
    else:
        notes.append("no rotation columns: every pose is read as facing along x")
        quat = np.tile([0.0, 0.0, 0.0, 1.0], (n, 1))
    keep = np.concatenate([[True], np.diff(t) > 0])
    layout = PathLayout(rows=n, columns=width, skipped_lines=skipped, separator=separator,
                        time_column=time_col, time_unit=unit, position_columns=pos_cols,
                        quat_columns=quat_cols, quat_order=order, notes=notes)
    return layout, Trajectory(t=t[keep], xyz=xyz[keep], quat=quat[keep])


def describe_path(report: Report, layout: PathLayout | None, traj: Trajectory) -> None:
    add = report.add
    span = traj.xyz.max(axis=0) - traj.xyz.min(axis=0)
    steps = np.diff(traj.t)
    length = float(np.linalg.norm(np.diff(traj.xyz, axis=0), axis=1).sum())
    rate = 1.0 / float(np.median(steps))
    report.facts["path"] = {
        "poses": len(traj), "seconds": round(traj.duration, 1), "metres": round(length, 1),
        "posesPerSecond": round(rate, 1), "extent": [round(float(v), 2) for v in span]}
    add("ok", "path", f"{len(traj)} poses over {traj.duration / 60:.1f} minutes, {rate:.0f} a second, "
                      f"{length:.0f} m walked, covering {span[0]:.1f} x {span[1]:.1f} x {span[2]:.1f} m")
    if layout is not None:
        standard = (layout.time_column == 0 and layout.position_columns == (1, 2, 3)
                    and layout.quat_columns == (4, 5, 6, 7) and layout.time_unit == "s")
        report.facts["pathLayout"] = asdict(layout)
        if standard:
            add("ok", "path", "the file has the expected layout: time, x, y, z, then rotation as x y z w")
        else:
            q = "none" if layout.quat_columns is None else f"columns {[c + 1 for c in layout.quat_columns]} ({layout.quat_order})"
            add("note", "path", f"the file is not in the expected layout: time in column {layout.time_column + 1} "
                                f"({layout.time_unit}), position in columns {[c + 1 for c in layout.position_columns]}, "
                                f"rotation {q}. Run this tool with --write to save it in the expected layout.")
        for n in layout.notes:
            add("note", "path", n)
    gap = float(steps.max())
    if gap > 1.0:
        at = float(traj.t[int(steps.argmax())] - traj.t[0])
        add("problem" if gap > 5 else "note", "path",
            f"the path has a gap of {gap:.1f} s, {at:.0f} s after the start; the scanner lost track there "
            f"or the recording was paused")
    speed = np.linalg.norm(np.diff(traj.xyz, axis=0), axis=1) / steps
    if float(np.percentile(speed, 99.5)) > 3.0:
        add("note", "path", f"the scanner moved faster than 3 m/s at times (up to {speed.max():.1f} m/s); "
                            f"a jump in the path usually means the scanner lost track for a moment")
    # which way is up: a walk through a flat is far wider than it is tall
    if span[2] > max(span[0], span[1]) and span[2] > 3:
        add("problem", "path", "the path is taller than it is wide: the up direction is probably not z. "
                               "The build expects z up.")
    elif span[2] > 1.2 and max(span[0], span[1]) < 30:
        add("note", "path", f"the scanner's height changed by {span[2]:.1f} m; that is right for stairs or "
                            f"for carrying it at different heights, and wrong for a tripod on one floor")
    if np.abs(traj.xyz).max() > 1e5:
        add("problem", "path", "the positions are map coordinates (very large numbers); the build expects "
                               "metres from where the scan started")


# ------------------------------------------------------------------- the job

def _find(job: Path, names: list[str]) -> Path | None:
    for n in names:
        if (job / n).exists():
            return job / n
    return None


def _cloud_header(path: Path) -> dict:
    """Point count and colour of a cloud without reading the whole file."""
    info: dict = {"megabytes": round(path.stat().st_size / 1e6, 1)}
    suffix = path.suffix.lower()
    if suffix == ".ply":
        names = []
        with path.open("rb") as fh:
            if fh.readline().strip() != b"ply":
                raise ValueError("not a PLY file")
            in_vertex = False
            for _ in range(200):
                parts = fh.readline().decode("ascii", "replace").split()
                if not parts:
                    continue
                if parts[0] == "element":
                    in_vertex = parts[1] == "vertex"
                    if in_vertex:
                        info["points"] = int(parts[2])
                elif parts[0] == "property" and in_vertex:
                    names.append(parts[-1])
                elif parts[0] == "end_header":
                    break
        info["colour"] = {"red", "green", "blue"} <= set(names)
    elif suffix == ".pcd":
        with path.open("rb") as fh:
            for _ in range(30):
                parts = fh.readline().decode("ascii", "replace").split()
                if not parts:
                    continue
                if parts[0] == "FIELDS":
                    info["colour"] = "rgb" in parts or "rgba" in parts
                elif parts[0] == "POINTS":
                    info["points"] = int(parts[1])
                elif parts[0] == "DATA":
                    break
    elif suffix == ".e57":
        import pye57
        e57 = pye57.E57(str(path))
        headers = [e57.get_header(i) for i in range(e57.scan_count)]
        info["points"] = int(sum(h.point_count for h in headers))
        info["colour"] = all("colorRed" in h.point_fields for h in headers)
    elif suffix in (".las", ".laz"):
        import laspy
        with laspy.open(path) as fh:
            h = fh.header
            info["points"] = int(h.point_count)
            info["colour"] = "red" in h.point_format.dimension_names
            info["bounds"] = [[float(v) for v in h.mins], [float(v) for v in h.maxs]]
    return info


def check_job(job: str | Path, *, min_stop: float = 6.0) -> Report:
    job = Path(job)
    report = Report()
    add = report.add
    if not job.is_dir():
        add("problem", "job", f"{job} is not a folder")
        return report

    # --- the scan path
    traj = None
    path = _find(job, PATH_NAMES)
    if path is None:
        others = [p.name for p in job.iterdir() if p.suffix.lower() in (".txt", ".csv", ".tum", ".traj")
                  and p.name not in MARK_NAMES]
        add("problem", "path", "no scan path file. Expected trajectory.txt"
            + (f"; found {', '.join(others)} - try: python -m mantis_tour.check --path <file> --write trajectory.txt"
               if others else ""))
    else:
        try:
            layout, traj = sniff_path(path)
            describe_path(report, layout, traj)
            try:
                read_tum(path)
            except TrajectoryError as err:
                add("problem", "path", f"the build cannot read it as it is ({err}); run this tool with "
                                       f"--path {path.name} --write trajectory.txt")
            else:
                if not (layout.time_column == 0 and layout.position_columns == (1, 2, 3)
                        and layout.quat_columns == (4, 5, 6, 7) and layout.time_unit == "s"):
                    add("problem", "path", "the build would read the columns in the wrong order; run this tool "
                                           f"with --path {path.name} --write trajectory.txt")
        except TrajectoryError as err:
            add("problem", "path", str(err))

    stops = []
    if traj is not None:
        stops = find_stops(traj, min_duration=min_stop)
        report.facts["stops"] = len(stops)
        if stops:
            still = np.array([s.duration for s in stops])
            add("ok", "path", f"{len(stops)} tripod stops found, {still.min():.0f} to {still.max():.0f} s long")
            wander = max(s.spread for s in stops)
            if wander > 0.02:
                add("note", "path", f"during one stop the scanner wandered {wander * 100:.0f} cm; "
                                    f"the tripod was probably touched")
        else:
            add("problem", "path", f"no tripod stops found: the scanner was never still for {min_stop:.0f} s. "
                                   f"If the stops were shorter, pass --min-stop to the build.")

    # --- the photos
    photos = []
    photo_dir = job / "photos"
    if not photo_dir.is_dir():
        add("problem", "photos", "no photos folder")
    else:
        photos = list_photos(photo_dir)
        raw = [p.name for p in photo_dir.iterdir() if p.suffix.lower() in (".insp", ".insv", ".dng")]
        if raw:
            add("problem" if not photos else "note", "photos",
                f"{len(raw)} camera files are not stitched yet ({raw[0]}...). Export them from Insta360 Studio "
                f"as 360 JPEG photos first.")
        if not photos:
            add("problem", "photos", "the photos folder has no JPEG or PNG pictures")
    if photos:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        sizes: dict = {}
        for p in photos:
            try:
                with Image.open(p.path) as im:
                    sizes.setdefault(im.size, []).append(p.name)
            except Exception as err:        # a half-copied file
                add("problem", "photos", f"{p.name} cannot be opened ({err}); copy it from the camera again")
        report.facts["photos"] = {"count": len(photos), "sizes": {f"{w}x{h}": len(v) for (w, h), v in sizes.items()}}
        for (w, h), names in sizes.items():
            if abs(w - 2 * h) > 2:
                add("problem", "photos", f"{len(names)} photo(s) are {w}x{h} ({names[0]}); a 360 photo is twice as "
                                         f"wide as it is high. These are not stitched 360 photos.")
            else:
                kind = KNOWN_CAMERAS.get(w, "")
                add("ok" if w >= 7680 else "note", "photos",
                    f"{len(names)} photos of {w}x{h}" + (f" ({kind})" if kind else "")
                    + ("" if w >= 7680 else ": that is a small size for a finished tour; export at full size"))
        if len(sizes) > 1:
            add("note", "photos", "the photos are not all the same size")
        timed = sum(p.camera_time is not None for p in photos)
        if timed == len(photos):
            times = np.array([p.camera_time for p in photos])
            gaps = np.diff(np.sort(times))
            add("ok", "photos", "every photo has the time it was taken"
                + (f"; {gaps.min():.0f} to {gaps.max():.0f} s apart" if len(gaps) else ""))
            if len(gaps) and gaps.min() < 1:
                add("note", "photos", "two photos were taken in the same second: one of them is probably a repeat")
        else:
            add("note", "photos", f"{len(photos) - timed} of {len(photos)} photos have no time in the file name or "
                                  f"inside the file, so they can only be matched by their order")

    # --- stop marks and matching
    marks_path = _find(job, MARK_NAMES)
    marks = None
    if marks_path is not None:
        marks = read_marks(marks_path)
        add("ok" if marks else "problem", "matching",
            f"{len(marks)} stop marks in {marks_path.name}" if marks else f"{marks_path.name} has no times in it")
        if traj is not None and marks:
            outside = [m for m in marks if m < traj.t[0] - 1 or m > traj.t[-1] + 1]
            if outside:
                add("problem", "matching", f"{len(outside)} of the marks fall outside the scan "
                                           f"({traj.t[0]:.0f} to {traj.t[-1]:.0f} s): the marks are not on the "
                                           f"scanner's clock, or not in seconds")
    if photos and stops:
        if len(photos) != len(stops):
            add("note", "matching", f"{len(photos)} photos but {len(stops)} stops"
                + (": a stop without a photo is fine; " if len(photos) < len(stops) else ": ")
                + ("the extra photos cannot be placed" if len(photos) > len(stops) else "it is left out"))
        mode = "marks" if marks else "time" if all(p.camera_time is not None for p in photos) else "order"
        try:
            if mode == "marks":
                result = match_by_marks(photos, stops, marks)
            elif mode == "time":
                result = match_by_time(photos, stops)
            else:
                result = match_by_order(photos, stops, float(traj.t[0]))
            placed = sum(p.stop is not None for p in photos)
            report.facts["matching"] = {"mode": result.mode, "placed": placed, "clockOffset": result.clock_offset}
            add("ok" if placed == len(photos) else "note", "matching",
                f"{placed} of {len(photos)} photos placed on the path, matched by {result.mode}")
            for m in result.messages:
                add("note", "matching", m)
            for p in photos:
                if p.stop is None:
                    add("note", "matching", f"left out: {p.name} ({p.note})")
        except MatchError as err:
            add("problem", "matching", str(err))

    # --- the point cloud
    cloud_path = _find(job, CLOUD_NAMES)
    if cloud_path is None:
        other = [p.name for p in job.iterdir() if p.suffix.lower() in (".ply", ".las", ".laz", ".pcd", ".e57")]
        add("note", "cloud", "no point cloud, so the tour will have no dollhouse, floor plan or measuring"
            + (f". There is {other[0]}: rename it to cloud{Path(other[0]).suffix.lower()} if it is this scan's cloud."
               if other else ". Expected cloud.ply, cloud.las, cloud.laz, cloud.pcd or cloud.e57."))
    else:
        try:
            info = _cloud_header(cloud_path)
            report.facts["cloud"] = info
            points = info.get("points")
            add("ok", "cloud", f"{cloud_path.name}: " + (f"{points / 1e6:.1f} million points, " if points else "")
                + f"{info['megabytes']:.0f} MB, " + ("with colour" if info.get("colour") else "without colour"))
            if info.get("colour") is False:
                add("note", "cloud", "the cloud has no colour: the model is then coloured from the photos only, "
                                     "which is normal")
            if points is not None and points < 200_000:
                add("note", "cloud", "that is a small cloud; check that the full-density export was chosen")
            if "bounds" in info and traj is not None:
                lo, hi = np.array(info["bounds"])
                inside = np.all((traj.xyz >= lo - 0.5) & (traj.xyz <= hi + 0.5), axis=1).mean()
                if inside < 0.9:
                    add("problem", "cloud", f"only {inside * 100:.0f}% of the scan path lies inside the cloud: "
                                            f"the cloud and the path are not in the same coordinates "
                                            f"(different scans, or one of them was moved on export)")
        except Exception as err:
            add("problem", "cloud", f"{cloud_path.name} cannot be read ({err})")

    # --- the rig and the job details
    rig_path = _find(job, ["rig.json"])
    if rig_path is None:
        add("note", "rig", "no rig.json: the camera is assumed to sit 17 cm above the scanner, facing the same way. "
                           "Measure it once with: python -m mantis_tour.calibrate <job>")
    else:
        try:
            rig = Rig.load(rig_path)
            add("ok", "rig", f"camera at {tuple(round(v, 3) for v in rig.camera_offset)} m from the scanner, "
                             f"turned {rig.camera_yaw_deg:g} degrees ({rig.name})")
        except Exception as err:
            add("problem", "rig", f"rig.json cannot be read ({err})")
    if (job / "job.json").exists():
        try:
            meta = json.loads((job / "job.json").read_text(encoding="utf-8"))
            missing = [n for n in meta.get("labels", {}) if photos and n not in {p.name for p in photos}]
            if missing:
                add("note", "job", f"job.json names {len(missing)} photo(s) that are not in the photos folder "
                                   f"({missing[0]}): those room names will not be used")
        except ValueError as err:
            add("problem", "job", f"job.json is not valid ({err})")
    else:
        add("note", "job", "no job.json: the tour gets the folder's name and photos are named by their number")
    return report


# -------------------------------------------------------------------- output

_MARK = {"ok": "  ok     ", "note": "  note   ", "problem": "  PROBLEM"}


def print_report(report: Report, out=sys.stdout) -> None:
    about = None
    for f in report.findings:
        if f.about != about:
            about = f.about
            print(f"\n{about}", file=out)
        print(f"{_MARK[f.level]} {f.text}", file=out)
    n = report.problems
    print("\n" + ("Ready to build." if n == 0 else f"{n} problem{'s' if n != 1 else ''} to fix before building."),
          file=out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Look over a job folder before building the tour.")
    ap.add_argument("job", nargs="?", help="the job folder")
    ap.add_argument("--path", help="describe one scan path file instead of a whole job")
    ap.add_argument("--write", help="with --path: save the path in the layout the build reads")
    ap.add_argument("--min-stop", type=float, default=6.0, help="shortest tripod stop, in seconds")
    ap.add_argument("--json", action="store_true", help="print the findings as JSON")
    args = ap.parse_args(argv)
    if not args.job and not args.path:
        ap.error("give a job folder, or --path <file>")

    if args.path:
        report = Report()
        try:
            layout, traj = sniff_path(args.path)
            describe_path(report, layout, traj)
            stops = find_stops(traj, min_duration=args.min_stop)
            report.add("ok" if stops else "note", "path", f"{len(stops)} tripod stops found")
            if args.write:
                write_tum(args.write, traj)
                report.add("ok", "path", f"saved as {args.write} in the layout the build reads")
        except (TrajectoryError, OSError) as err:
            report.add("problem", "path", str(err))
    else:
        report = check_job(args.job, min_stop=args.min_stop)

    if args.json:
        print(json.dumps(report.to_json(), indent=1))
    else:
        print_report(report)
    return 1 if report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
