"""Hands files written by the phone app to the real office pipeline code and prints what it makes of them.

Usage: python3 pipeline_check.py <pipeline folder> <command> <args...>
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])

from mantis_tour import photos as P            # noqa: E402
from mantis_tour.stops import find_stops       # noqa: E402
from mantis_tour.trajectory import read_tum    # noqa: E402

command = sys.argv[2]

if command == "read_marks":
    print(json.dumps(P.read_marks(sys.argv[3])))

elif command == "name_times":
    names = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    print(json.dumps([P._time_from_name(n) for n in names]))

elif command == "match":
    job = Path(sys.argv[3])
    hint = float(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] != "none" else None
    traj = read_tum(job / "trajectory.txt")
    stops = find_stops(traj)
    out = {"stops": [[round(s.t0, 2), round(s.t1, 2)] for s in stops]}

    def run(name, fn):
        photos = P.list_photos(job / "photos")
        try:
            report = fn(photos)
            out[name] = {"pairs": [[p.name, None if p.stop is None else p.stop.index] for p in photos],
                         "offset": report.clock_offset, "unused": report.unused_stops}
        except P.MatchError as err:
            out[name] = {"error": str(err)}

    if (job / "marks.txt").exists():
        marks = P.read_marks(job / "marks.txt")
        out["marks_read"] = marks
        run("marks", lambda ph: P.match_by_marks(ph, stops, marks))
    run("time", lambda ph: P.match_by_time(ph, stops))
    if hint is not None:
        run("time_hint", lambda ph: P.match_by_time(ph, stops, clock_offset=hint))
    run("order", lambda ph: P.match_by_order(ph, stops, float(traj.t[0])))

    # Room names, looked up exactly as build.py does.
    meta = json.loads((job / "job.json").read_text(encoding="utf-8"))
    labels = meta.get("labels", {})
    photos = P.list_photos(job / "photos")
    out["labels"] = [labels.get(p.name) or labels.get(p.path.stem) or f"Stop {i + 1}" for i, p in enumerate(photos)]
    out["title"] = meta.get("title")
    out["client"] = meta.get("client")
    print(json.dumps(out))

else:
    sys.exit("unknown command " + command)
