"""Build every job in a jobs folder, organised by client and apartment.

    jobs/<client>/<apartment>/      what came back from the field
    tours/<client>/<apartment>/     what the viewer opens

Run:

    python -m mantis_tour.jobs <jobs folder> --out <tours folder>

A job whose tour is already newer than everything in the job is skipped, so
the command can be run again after each new upload. The tours folder also
gets an index.json that the viewer's tours.html page lists.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .build import BuildError, build


def find_jobs(root: Path) -> list[Path]:
    """Job folders are the ones that hold a photos folder, two levels down."""
    return sorted(p.parent for p in root.glob("*/*/photos") if p.is_dir())


def _newest(folder: Path) -> float:
    return max((p.stat().st_mtime for p in folder.rglob("*") if p.is_file()), default=0.0)


def build_all(jobs_root: str | Path, tours_root: str | Path, *, force: bool = False, log=print,
              **build_options) -> list[dict]:
    jobs_root, tours_root = Path(jobs_root), Path(tours_root)
    jobs = find_jobs(jobs_root)
    if not jobs:
        log(f"No jobs found. Expected folders like {jobs_root / 'Client name' / 'Apartment name' / 'photos'}")
    results = []
    for job in jobs:
        rel = job.relative_to(jobs_root)
        out = tours_root / rel
        tour_file = out / "tour.json"
        name = f"{rel.parts[0]} / {rel.parts[1]}"
        if not force and tour_file.exists() and tour_file.stat().st_mtime >= _newest(job):
            log(f"[up to date] {name}")
            results.append({"job": name, "status": "up to date"})
            continue
        log(f"[building]   {name}")
        try:
            meta_path = job / "job.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
            tour = build(job, out, **build_options, log=lambda line: log("    " + str(line).replace("\n", "\n    ")))
            if "title" not in meta or "client" not in meta:      # fall back to the folder names
                tour["title"] = meta.get("title", rel.parts[1])
                tour["client"] = meta.get("client", rel.parts[0])
                tour_file.write_text(json.dumps(tour, indent=1, ensure_ascii=False), encoding="utf-8")
            results.append({"job": name, "status": "built"})
        except (BuildError, ValueError) as err:
            log(f"    FAILED: {err}")
            results.append({"job": name, "status": "failed", "reason": str(err)})

    index = []
    for tour_file in sorted(tours_root.glob("*/*/tour.json")):
        tour = json.loads(tour_file.read_text(encoding="utf-8"))
        panos = {p["id"]: p for p in tour.get("panos", [])}
        first = panos.get(tour.get("start")) or next(iter(panos.values()), {})
        index.append({
            "cover": f"panos/{first['id']}/{first['thumb']}" if first.get("thumb") else None,
            "client": tour.get("client") or tour_file.parent.parent.name,
            "title": tour.get("title") or tour_file.parent.name,
            "path": tour_file.parent.relative_to(tours_root).as_posix() + "/",
            "photos": len(tour.get("panos", [])),
            "built": datetime.fromtimestamp(tour_file.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d"),
        })
    tours_root.mkdir(parents=True, exist_ok=True)
    (tours_root / "index.json").write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build every job under a jobs folder.")
    ap.add_argument("jobs", help="folder holding <client>/<apartment>/ job folders")
    ap.add_argument("--out", required=True, help="folder to write <client>/<apartment>/ tours into")
    ap.add_argument("--force", action="store_true", help="rebuild tours that are already up to date")
    args = ap.parse_args(argv)
    results = build_all(args.jobs, args.out, force=args.force)
    failed = [r for r in results if r["status"] == "failed"]
    print(f"\n{sum(r['status'] == 'built' for r in results)} built, "
          f"{sum(r['status'] == 'up to date' for r in results)} already up to date, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
