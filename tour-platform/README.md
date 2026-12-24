# Mantis Tours platform

Software that turns one scan of an apartment into a 360 tour that opens in a
web browser: photos you walk between with real movement through the room, a
dollhouse, a floor plan, notes pinned to things in the room, and a measuring
tool.

It has two parts.

| Part | Folder | What it does |
|---|---|---|
| Pipeline | `pipeline/` | Runs on the office computer. Reads the scan and the photos, works out where each photo was taken, and writes a tour folder. |
| Viewer | `viewer/` | A web page. Opens a tour folder and shows it to visitors. The apartment's owner uses the same page, with `?edit` in the address, to add notes, name places and set the opening view. |

## What is proven and what is not

Everything here was built **before any hardware arrived**, so it has only been
run on made-up data: an apartment modelled in Blender, photographed with a
virtual 360 camera and scanned with a simulated scanner
(`pipeline/mantis_tour/sample_apartment.py`), and a simpler drawn one
(`simulate.py`). On that data the photo positions come out within 1 mm and the
headings within 0.01 degrees of the truth, and the automated tests pass.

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

## Try it now, with the sample apartment

You need Python 3.11 or newer. In a terminal, from this folder:

```bash
pip install -r pipeline/requirements.txt
```

```bash
cd pipeline
```

Make a pretend scan. The quick one draws eight simple 360 photos in a few
minutes:

```bash
python -m mantis_tour.simulate ../demo/job
```

The furnished one needs Blender's Python module (`pip install bpy`) and takes
an hour or more on a computer without a graphics card:

```bash
python -m mantis_tour.sample_apartment ../demo/job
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

## The viewer

| For visitors | What it does |
|---|---|
| Inside | Drag to look around. Click the floor or a ring to walk there. The move happens inside a 3D model of the place, painted from both photos, so it reads as walking and not as a fade. |
| Dollhouse | The whole apartment from outside: one solid 3D model built from the scan and coloured from the photos. Click a place to go in. |
| Floor plan | The same model from straight above, with wall lines and room names. |
| Places | A strip of small pictures to jump to any place. |
| Play | Walks through the tour by itself. |
| Measure | Opens the measuring tool: click two points to read the distance. Measurements, the owner's included, show only while this tool is open. |
| Share | Copies a link that opens on the place you are looking at. |

The owner opens the same tour with `?edit` at the end of the address:

| For the owner | What it does |
|---|---|
| Notes | Click anything in the room to pin a note with a title, text and a link. |
| Places | Rename a place, hide it from visitors, choose where the tour opens. |
| Measurements | Keep a measurement. Visitors see it when they open the measuring tool. |
| Details | Title, a line under it, and a contact button on the opening screen. |

Changes are kept in the owner's browser. **Download the file** saves them as
`annotations.json`; putting that file in the tour folder publishes them.
There is no sign-in and no server yet, so anyone who knows the `?edit`
address can make changes in their own browser, but only the file in the tour
folder is what visitors see.

## Using it with a real scan

Put what comes back from the field in one folder per apartment:

```
jobs/
  Client name/
    Apartment name/
      trajectory.txt     scanner path, exported from Lidar Extractor
      cloud.ply          point cloud, or cloud.las / cloud.laz (optional, but needed for plan, dollhouse, measuring)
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
`http://localhost:8000/?check`. Green lines are drawn over the photo, one for
every 25 cm of distance measured by the scanner. If the lines bend and break
exactly at the edges of walls and furniture, the position and heading of that
photo are right. If they are shifted or turned, `rig.json` needs correcting.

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
- Sign-in for owners and saving their changes on a server
- Reading E57 point clouds (PLY, LAS, LAZ and XYZ are read)
- Glass and mirrors: a laser scanner sees through one and is fooled by the
  other, so the model has gaps or false walls there until they are masked

More detail on the files is in [`docs/formats.md`](docs/formats.md).
