"""Turn one job folder into a tour folder the web viewer can open.

A job folder holds what comes back from the field:

    trajectory.txt   the scanner path (TUM layout)
    photos/          the 360 photos
    cloud.ply        the point cloud; .las and .laz also   (optional)
    marks.txt        button-press times, one per stop      (optional)
    rig.json         where the camera sits on the scanner  (optional)
    job.json         {"title": "...", "client": "..."}     (optional)

Run:

    python -m mantis_tour.build <job folder> --out <tour folder>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import __version__
from PIL import Image

from .cloud import Occupancy, ceiling_height, floor_height, read_cloud, thin, write_viewer_cloud
from .depth import depth_from_cloud, open_view, perspective_view, write_depth_png
from .floorplan import make_floor_colour, make_floorplan
from .links import build_links
from .photos import MatchError, apply_capture, list_photos, match_by_marks, match_by_order, match_by_time, read_marks
from .rig import Rig
from .stops import describe, find_stops
from .tiles import level_photo, make_tiles
from .trajectory import read_tum


class BuildError(RuntimeError):
    pass


def _find(job: Path, names: list[str]) -> Path | None:
    for n in names:
        if (job / n).exists():
            return job / n
    return None


def _cut_tiles(job: tuple) -> tuple[int, dict]:
    index, photo, folder, fmt, turn = job
    return index, make_tiles(photo, folder, fmt=fmt, turn=turn)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "pano"


def build(job: str | Path, out: str | Path, *, match: str = "auto", clock_offset: float | None = None,
          min_stop: float = 6.0, link_distance: float = 7.0, viewer_points: int = 0,
          skip_tiles: bool = False, model: bool = True, model_triangles: int = 300_000,
          texture_size: int = 4096, tile_format: str = "webp", tile_workers: int | None = None,
          log=print) -> dict:
    job, out = Path(job), Path(out)
    started = time.time()
    meta = {}
    if (job / "job.json").exists():
        meta = json.loads((job / "job.json").read_text(encoding="utf-8"))

    traj_path = _find(job, ["trajectory.txt", "trajectory.tum", "traj.txt", "poses.txt"])
    if traj_path is None:
        raise BuildError(f"No scan path found in {job}. Expected a file named trajectory.txt.")
    photo_dir = job / "photos"
    if not photo_dir.is_dir():
        raise BuildError(f"No photos folder found in {job}.")

    # 1. the path and its stops
    traj = read_tum(traj_path)
    stops = find_stops(traj, min_duration=min_stop)
    t_start = float(traj.t[0])
    log(f"Scan path: {len(traj)} poses over {traj.duration:.0f} s, {len(stops)} stops")
    log(describe(stops, t_start))

    # 2. photos, matched to stops
    photos = list_photos(photo_dir)
    if not photos:
        raise BuildError(f"The photos folder {photo_dir} is empty.")
    if (job / "capture.json").is_file():
        said = apply_capture(photos, job / "capture.json")
        if said:
            log(f"Phone record: {said}")
    marks_path = _find(job, ["marks.txt", "controlpoint.txt"])
    mode = match
    if mode == "auto":
        if marks_path is not None:
            mode = "marks"
        elif all(p.camera_time is not None for p in photos):
            mode = "time"
        else:
            mode = "order"
    try:
        if mode == "marks":
            if marks_path is None:
                raise BuildError("Matching by marks was asked for, but there is no marks.txt.")
            report = match_by_marks(photos, stops, read_marks(marks_path))
        elif mode == "time":
            report = match_by_time(photos, stops, clock_offset=clock_offset)
        elif mode == "order":
            report = match_by_order(photos, stops, t_start)
        else:
            raise BuildError(f"Unknown matching mode {mode!r}")
    except MatchError as err:
        raise BuildError(str(err)) from err
    log(f"Photos: {len(photos)}, matched by {report.mode}")
    for m in report.messages:
        log(f"  {m}")
    placed = [p for p in photos if p.stop is not None]
    for p in photos:
        if p.stop is None:
            log(f"  left out: {p.name} ({p.note})")
    if not placed:
        raise BuildError("No photo could be placed on the scan path.")

    # 3. camera position and heading for each photo
    rig = Rig.load(_find(job, ["rig.json"]))
    if rig.name == "unmeasured":
        log("  note: no rig.json, so the camera offset is a placeholder (17 cm above the scanner)")
    positions, headings, turns = [], [], []
    for p in placed:
        pos, heading = rig.camera_pose(p.stop.position, p.stop.rotation)
        positions.append(pos)
        headings.append(heading)
        turns.append(rig.photo_turn(p.stop.rotation, heading))
    positions = np.array(positions)
    # Tiles are straightened while they are cut, from the photo itself. Everything that only needs
    # the look of a photo (cover pictures, the model's colours) uses a smaller straightened copy.
    upright = [p.path for p in placed]
    straightened = tempfile.TemporaryDirectory(prefix="mantis-upright-")
    if any(t is not None for t in turns):
        log(f"  straightening {sum(t is not None for t in turns)} photos taken with the tripod leaning")
        for i, turn in enumerate(turns):
            if turn is not None and not skip_tiles:
                upright[i] = level_photo(placed[i].path, turn, Path(straightened.name) / f"{i:03d}.jpg")

    # 4. the point cloud: floor height, links, floor plan, viewer copy
    out.mkdir(parents=True, exist_ok=True)
    cloud_path = _find(job, ["cloud.ply", "cloud.laz", "cloud.las", "cloud.pcd", "cloud.e57", "cloud.xyz", "pointcloud.ply"])
    occupancy = None
    cloud = None
    floor_z = float(positions[:, 2].min() - 1.5)
    floorplan_info = cloud_info = ceiling_z = None
    if cloud_path is not None:
        cloud = read_cloud(cloud_path)
        log(f"Point cloud: {len(cloud):,} points")
        floor_z = floor_height(cloud)
        ceiling_z = round(ceiling_height(cloud), 4)
        occupancy = Occupancy(cloud, voxel=0.05)
        floorplan_info = make_floorplan(cloud, out / "floorplan.png", floor_z)
        floorplan_info["floor"] = make_floor_colour(cloud, out / "floor.png", floor_z, floorplan_info)
        log(f"  floor at z={floor_z:.2f} m, ceiling at z={ceiling_z:.2f} m")
        if viewer_points > 0:
            # The viewer draws the model from the photos and their depth pictures. A thinned copy
            # of the points is only for other tools that want one.
            small = thin(cloud, 0.02, max_points=viewer_points)
            cloud_info = write_viewer_cloud(out / "cloud.bin", small)
            cloud_info["bounds"] = [small.xyz.min(axis=0).tolist(), small.xyz.max(axis=0).tolist()]
            log(f"  thinned copy of the cloud: {len(small):,} points")
    else:
        log("No point cloud in the job: every nearby pair of photos is linked, and there is "
            "no floor plan, dollhouse or measuring.")

    # 4b. one clean surface model of the whole scan (dollhouse, floor plan, moving between photos)
    caster = surface = None
    if cloud is not None and model:
        try:
            from . import mesh as meshing
            verts, tris = meshing.build_mesh(cloud, traj.xyz, max_triangles=model_triangles, log=log)
            surface = meshing.unwrap(verts, tris, size=texture_size)
            caster = meshing.Caster(surface[0], surface[1])
        except ImportError as err:
            log(f"  no model: {err}. Install open3d, scipy and xatlas to get one.")
        except meshing.MeshError as err:
            log(f"  no model: {err}")

    links = build_links(positions, occupancy, max_distance=link_distance, caster=caster)

    # 5. tiles and the tour file
    labels = meta.get("labels", {})
    panos, used_ids, tile_jobs = [], set(), []
    for i, p in enumerate(placed):
        label = labels.get(p.name) or labels.get(p.path.stem) or f"Stop {i + 1}"
        pid = f"{i + 1:02d}-{_slug(label)}"
        while pid in used_ids:
            pid += "x"
        used_ids.add(pid)
        entry = {
            "id": pid, "label": label, "source": p.name,
            "position": [round(float(v), 4) for v in positions[i]],
            "heading": round(float(headings[i]), 3),
            "stop": {"from": round(p.stop.t0 - t_start, 2), "to": round(p.stop.t1 - t_start, 2),
                     "spread": round(p.stop.spread, 4)},
        }
        folder = out / "panos" / pid
        folder.mkdir(parents=True, exist_ok=True)
        entry["view"] = entry["heading"]
        depth = None
        if cloud is not None:
            # how far away every direction of this photo is, read from the cloud
            depth = depth_from_cloud(cloud.xyz, positions[i], headings[i], width=1024,
                                     floor_z=floor_z, ceiling_z=ceiling_z)
            if caster is not None:
                # the model gives cleaner edges; the raw points fill in where the model has a gap
                exact = meshing.depth_from_mesh(caster, positions[i], headings[i], width=1024)
                depth = np.where(exact > 0, exact, depth).astype(np.float32)
            entry["depth"] = write_depth_png(folder / "depth.png", depth)
            entry["view"] = round(open_view(depth, headings[i]), 1)
        if not skip_tiles:
            tile_jobs.append((len(panos), str(p.path), str(folder), tile_format, turns[i]))
            with Image.open(upright[i]) as im:
                if depth is not None:
                    entry["view"] = round(open_view(depth, headings[i], im), 1)
                perspective_view(im, headings[i], entry["view"]).save(folder / "thumb.jpg", quality=82)
            entry["thumb"] = "thumb.jpg"
        panos.append(entry)
    if tile_jobs:
        # a full-size photo takes about 40 s and 2 GB of memory to cut, so a few run side by side
        workers = max(1, min(tile_workers or (os.cpu_count() or 2) // 2, len(tile_jobs)))
        log(f"  cutting tiles for {len(tile_jobs)} photos, {workers} at a time")
        with ProcessPoolExecutor(workers) as pool:
            for index, info in pool.map(_cut_tiles, tile_jobs):
                panos[index]["tiles"] = info
    for i, entry in enumerate(panos):
        entry["links"] = [panos[j]["id"] for j in links[i]]

    model_info = None
    if surface is not None and not skip_tiles:
        shots = [{"position": positions[i], "heading": headings[i], "path": upright[i]}
                 for i in range(len(placed))]
        texture = meshing.bake_texture(*surface, shots, caster, size=texture_size, cloud=cloud, log=log)
        model_info = meshing.write_model(out, *surface, texture)

    tour = {
        "format": "mantis-tour", "version": 4,
        "title": meta.get("title", job.name), "client": meta.get("client", ""),
        "builtWith": f"mantis_tour {__version__}",
        "units": "metres", "up": "z",
        "floorZ": round(floor_z, 4),
        "ceilingZ": ceiling_z,
        "start": panos[0]["id"],
        "panos": panos,
        "floorplan": floorplan_info,
        "model": model_info,
        "cloud": cloud_info,
        "build": {
            "matchedBy": report.mode, "clockOffset": report.clock_offset,
            "stopsFound": len(stops), "photosGiven": len(photos), "photosPlaced": len(placed),
            "stopsWithoutPhoto": len(report.unused_stops), "rig": rig.name,
            "seconds": round(time.time() - started, 1),
        },
    }
    straightened.cleanup()
    (out / "tour.json").write_text(json.dumps(tour, indent=1, ensure_ascii=False), encoding="utf-8")
    # What the owner added (notes, names, opening view). A rebuild never overwrites it.
    if (job / "annotations.json").exists() and not (out / "annotations.json").exists():
        (out / "annotations.json").write_bytes((job / "annotations.json").read_bytes())
    log(f"Tour written to {out}  ({len(panos)} photos, {sum(len(l) for l in links) // 2} links)")
    return tour


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build a tour folder from one job folder.")
    ap.add_argument("job", help="job folder with trajectory.txt and photos/")
    ap.add_argument("--out", required=True, help="tour folder to write")
    ap.add_argument("--match", choices=["auto", "time", "order", "marks"], default="auto",
                    help="how photos are paired with stops (default: marks if present, else time)")
    ap.add_argument("--clock-offset", type=float, default=None,
                    help="scanner time minus camera time in seconds, when already known")
    ap.add_argument("--min-stop", type=float, default=6.0, help="shortest pause that counts as a stop, seconds")
    ap.add_argument("--link-distance", type=float, default=7.0, help="longest arrow between two photos, metres")
    ap.add_argument("--viewer-points", type=int, default=0,
                    help="also write cloud.bin, a thinned copy of the cloud with at most this many points")
    ap.add_argument("--skip-tiles", action="store_true", help="positions only, do not cut photo tiles")
    ap.add_argument("--tile-format", choices=["webp", "jpg"], default="webp",
                    help="picture format of the photo tiles (webp is about a third smaller)")
    ap.add_argument("--no-model", action="store_true", help="do not build the surface model (faster)")
    ap.add_argument("--model-triangles", type=int, default=300_000, help="size of the surface model")
    ap.add_argument("--texture-size", type=int, default=4096, help="width of the picture wrapped on the model")
    args = ap.parse_args(argv)
    try:
        build(args.job, args.out, match=args.match, clock_offset=args.clock_offset,
              min_stop=args.min_stop, link_distance=args.link_distance,
              viewer_points=args.viewer_points, skip_tiles=args.skip_tiles,
              model=not args.no_model, model_triangles=args.model_triangles, texture_size=args.texture_size,
              tile_format=args.tile_format)
    except (BuildError, ValueError) as err:
        print(f"\nCould not build the tour:\n{err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
