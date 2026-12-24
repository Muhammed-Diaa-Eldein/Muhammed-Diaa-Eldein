# Mantis Tours platform

Software that turns one scan of an apartment into a 360 tour that opens in a
web browser: photos you walk between, a floor plan, a dollhouse view and a
measuring tool.

It has two parts.

| Part | Folder | What it does |
|---|---|---|
| Pipeline | `pipeline/` | Runs on the office computer. Reads the scan and the photos, works out where each photo was taken, and writes a tour folder. |
| Viewer | `viewer/` | A web page. Opens a tour folder and shows it to the client. |

## What is proven and what is not

Everything here was built **before any hardware arrived**, so it has only been
run on a simulated apartment (`pipeline/mantis_tour/simulate.py`). On that
simulation the photo positions come out within 1 mm and the headings within
0.02 degrees of the truth, and 17 automated tests pass.

Three things can only be confirmed with a real Raven scan:

1. **The scan path file.** The reader expects the common "TUM" text layout
   (`time x y z qx qy qz qw`). Lidar Extractor is expected to export this, but
   no real export has been seen yet.
2. **The camera offset.** `rig.json` says where the 360 camera sits on the
   scanner. The numbers are placeholders until the real rig is measured.
3. **The button-mark file.** The Raven's own layout for stop marks has not
   been seen. The reader takes the first number on each line.

Each of these is a small, isolated piece of code (`trajectory.py`, `rig.py`,
`photos.py`), so correcting them does not touch the rest.

## Try it now, with the simulated apartment

You need Python 3.11 or newer. In a terminal, from this folder:

```bash
pip install -r pipeline/requirements.txt
```

```bash
cd pipeline
```

Make a pretend scan (takes a few minutes, it draws eight 360 photos):

```bash
python -m mantis_tour.simulate ../demo/job
```

Build the tour from it:

```bash
python -m mantis_tour.build ../demo/job --out ../viewer/tour
```

Show it:

```bash
python -m http.server 8000 --directory ../viewer
```

Then open `http://localhost:8000` in a browser.

## Using it with a real scan

Put what comes back from the field in one folder per apartment:

```
jobs/
  Client name/
    Apartment name/
      trajectory.txt     scanner path, exported from Lidar Extractor
      cloud.ply          point cloud (optional, but needed for plan, dollhouse, measuring)
      photos/            the 360 photos, as stitched JPG files
      marks.txt          stop marks (optional)
      rig.json           camera offset (optional until measured)
      job.json           optional: {"title": "...", "client": "...", "labels": {"IMG_....jpg": "Kitchen"}}
```

Build every job that is new or changed:

```bash
python -m mantis_tour.jobs ../jobs --out ../viewer/tours
```

Open `http://localhost:8000/tours.html` for the list of tours.

### How photos are matched to positions

The pipeline finds the moments where the scanner stood still (the tripod
stops) and gives each photo one stop. There are three ways, chosen with
`--match`:

| Way | When to use it | What it needs |
|---|---|---|
| `time` | Normal use | The photo's capture time, read from the file name or the photo's own data. The difference between the camera clock and the scanner clock is worked out automatically. |
| `order` | When times are missing | Exactly one photo per stop, taken in order. |
| `marks` | When the scanner button was pressed at each stop | `marks.txt` |

If photos and stops cannot be paired with confidence, the build stops and
says why instead of guessing.

### Checking a real scan

Add `?check` to the viewer address, for example
`http://localhost:8000/?check`. A **Scan points** button appears. It draws the
scan as green dots over the photo. If the dots sit exactly on the walls and
furniture, the position and heading of that photo are right. If they are
shifted or turned, `rig.json` needs correcting.

## Tests

```bash
cd pipeline
```

```bash
python -m pytest -q
```

## What is not built yet

- Gaussian splatting (needs real scan data and the 360 video)
- The phone app that triggers the camera (needs the camera and the Insta360 SDK)
- Uploading from the field and hosting for clients
- A mesh for the dollhouse (it is drawn as points for now)
- Reading LAS, LAZ and E57 point clouds (only PLY and XYZ so far)

More detail on the files is in [`docs/formats.md`](docs/formats.md).
