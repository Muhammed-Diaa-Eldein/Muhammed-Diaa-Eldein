"""Put the many tiles of a tour into few files.

    python -m mantis_tour.pack <tour folder> --out <new tour folder>

A full-size photo is about 800 tiles, so a whole flat is thousands of files. That is right for a
server or a CDN. Some simple web hosts limit how many files a site may have; for those, this writes
a copy of the tour in which the tiles of one face of one level sit one after another in a single
file, `panos/<id>/l<size>/<face>.pack`, and tour.json says where each one starts and ends. The viewer asks the
host for just the bytes of the tiles it needs (an HTTP Range request).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .tiles import FACES

# At the start of every file. Without it the file begins like a picture, and some hosts refuse that.
MARK = b"MANTIS1\n"


def pack_tour(tour_dir: str | Path, out_dir: str | Path) -> dict:
    tour_dir, out_dir = Path(tour_dir), Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise ValueError(f"{out_dir} is not empty")
    tour = json.loads((tour_dir / "tour.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    tile_folders = set()
    for pano in tour["panos"]:
        ext = pano["tiles"].get("format", "jpg")
        for level in pano["tiles"]["levels"]:
            n = level["tiles"]
            if n < 2 or level.get("packed"):
                continue
            part = Path("panos") / pano["id"] / f"l{level['faceSize']}"
            tile_folders.add(tour_dir / part)
            (out_dir / part).mkdir(parents=True)
            level["packed"] = {}
            for face in FACES:
                edges = [len(MARK)]
                with open(out_dir / part / f"{face}.pack", "wb") as f:
                    f.write(MARK)
                    for row in range(n):
                        for col in range(n):
                            data = (tour_dir / part / f"{face}_{row}_{col}.{ext}").read_bytes()
                            f.write(data)
                            edges.append(edges[-1] + len(data))
                level["packed"][face] = edges
    for path in sorted(tour_dir.rglob("*")):
        if path.is_file() and path.parent not in tile_folders and path.name != "tour.json":
            to = out_dir / path.relative_to(tour_dir)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, to)
    (out_dir / "tour.json").write_text(json.dumps(tour, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return tour


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Copy a tour with its tiles gathered into few files.")
    ap.add_argument("tour", help="a built tour folder")
    ap.add_argument("--out", required=True, help="folder to write the copy to")
    args = ap.parse_args(argv)
    try:
        pack_tour(args.tour, args.out)
    except (OSError, ValueError) as err:
        print(f"Could not pack the tour: {err}", file=sys.stderr)
        return 1
    files = [p for p in Path(args.out).rglob("*") if p.is_file()]
    print(f"{args.out}: {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
