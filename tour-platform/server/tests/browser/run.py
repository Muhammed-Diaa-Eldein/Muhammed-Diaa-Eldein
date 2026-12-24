"""The browser run: a real Chromium against a real server.

    python tests/browser/run.py                 (from the server folder)
    python tests/browser/run.py --tour <a built tour folder> --keep

It makes a pretend job with the pipeline's simulator, builds a small tour from
it (or uses the one given with --tour), starts the server on a free port with
a fresh data folder, and runs browser.cjs. Then it serves the viewer as plain
files and runs static.cjs, to confirm the viewer still works with no server.
Both servers are stopped at the end, by their process ids.

Needs Node with Playwright and its Chromium.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

SERVER = Path(__file__).resolve().parents[2]
REPO = SERVER.parent
HERE = Path(__file__).resolve().parent
STAFF = ("staff@mantis.test", "staff-pass-123")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(url: str, seconds: float = 30) -> None:
    deadline = time.time() + seconds
    while True:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return
        except OSError:
            if time.time() > deadline:
                raise SystemExit(f"{url} did not answer")
            time.sleep(0.2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tour", help="a built tour folder to show (default: build a small one)")
    ap.add_argument("--keep", action="store_true", help="keep the work folder (screenshots are in its shots folder)")
    ap.add_argument("--shots", help="folder for screenshots")
    args = ap.parse_args()

    work = Path(tempfile.mkdtemp(prefix="mantis-browser-"))
    python = sys.executable
    started: list[subprocess.Popen] = []
    code = 1
    try:
        print("Making a pretend job ...", flush=True)
        job = work / "job"
        subprocess.run([python, "-m", "mantis_tour.simulate", str(job), "--pano-width", "512", "--density", "400"],
                       cwd=REPO / "pipeline", check=True, capture_output=True)
        (job / "truth.json").unlink()
        if args.tour:
            tour = Path(args.tour)
        else:
            print("Building a small tour from it (tiles, no 3D model) ...", flush=True)
            tour = work / "tour"
            subprocess.run([python, "-m", "mantis_tour.build", str(job), "--out", str(tour), "--no-model"],
                           cwd=REPO / "pipeline", check=True, capture_output=True)

        data = work / "data"
        shutil.copytree(tour, data / "tours" / "Demo" / "Flat 4")
        subprocess.run([python, "-m", "mantis_server", "add-staff", "--data", str(data), "--email", STAFF[0],
                        "--password-stdin"], cwd=SERVER, input=STAFF[1] + "\n", text=True, check=True)
        big = work / "bigfolder" / "raw" / "big.bin"
        big.parent.mkdir(parents=True)
        big.write_bytes(os.urandom(20_000_000))
        shots = Path(args.shots) if args.shots else work / "shots"
        shots.mkdir(parents=True, exist_ok=True)

        port = free_port()
        log = open(work / "server.log", "w")
        started.append(subprocess.Popen(
            [python, "-m", "mantis_server", "serve", "--data", str(data), "--port", str(port),
             "--build-args", "--no-model --skip-tiles"], cwd=SERVER, stdout=log, stderr=subprocess.STDOUT))
        wait_for(f"http://127.0.0.1:{port}/api/ping")
        env = dict(os.environ, BASE=f"http://localhost:{port}", DATA=str(data), SIM=str(job), SHOTS=str(shots),
                   BIGFOLDER=str(big.parent.parent), STAFF_EMAIL=STAFF[0], STAFF_PASSWORD=STAFF[1])
        print(f"\nServer on port {port} (process {started[-1].pid}). Running the browser ...\n", flush=True)
        first = subprocess.run(["node", str(HERE / "browser.cjs")], env=env, cwd=HERE).returncode

        static = work / "static"
        shutil.copytree(REPO / "viewer", static, ignore=shutil.ignore_patterns("tour", "tours"))
        shutil.copytree(tour, static / "tour")
        static_port = free_port()
        started.append(subprocess.Popen([python, "-m", "http.server", str(static_port), "--bind", "127.0.0.1",
                                         "--directory", str(static)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        wait_for(f"http://127.0.0.1:{static_port}/index.html")
        print(f"\nThe viewer as plain files on port {static_port} (process {started[-1].pid}) ...\n", flush=True)
        second = subprocess.run(["node", str(HERE / "static.cjs")], env=dict(env, STATIC=f"http://localhost:{static_port}"),
                                cwd=HERE).returncode
        code = 1 if (first or second) else 0
    finally:
        for process in started:
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
            print(f"Stopped process {process.pid}.")
        if args.keep:
            print(f"Work folder kept: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
