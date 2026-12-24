# Mantis Tours platform

Software that turns one scan of an apartment into a 360 tour that opens in a
web browser: photos you walk between with real movement through the room, a
dollhouse, a floor plan, notes pinned to things in the room, and a measuring
tool.

It has four parts.

| Part | Folder | What it does |
|---|---|---|
| Pipeline | `pipeline/` | Runs on the office computer. Reads the scan and the photos, works out where each photo was taken, builds the 3D model, and writes a tour folder. |
| Viewer | `viewer/` | A web page. Opens a tour folder and shows it to visitors. The apartment's owner uses the same page to add notes, name places and set the opening view. |
| Server | `server/` | Runs on the same office computer. Takes uploads from the field, builds them one after another, shows the tours to visitors, and lets owners sign in and save their changes. See [`server/README.md`](server/README.md). |
| Phone app | `app-android/` | For the person in the field: takes the 360 photos, keeps them in order with their times, and uploads the job to the office. See [`app-android/README.md`](app-android/README.md). |

## What is proven and what is not

Everything here was built **before any hardware arrived**, so it has only been
run on made-up data: an apartment modelled in Blender, photographed with a
virtual 360 camera and scanned with a simulated scanner
(`pipeline/mantis_tour/sample_apartment.py`), and a simpler drawn one
(`simulate.py`). On that data the photo positions come out within 1 mm and the
headings within 0.01 degrees of the truth, and the automated tests pass.

Three things can only be confirmed with a real Raven scan. Each now has a tool
that settles it on the first day:

1. **The scan path file.** The build expects the common "TUM" text layout
   (`time x y z qx qy qz qw`). No real export has been seen yet. If the Raven
   writes its columns differently, `python -m mantis_tour.check --path <file>`
   works out the layout by itself and saves the path the way the build reads it.
2. **The camera offset.** `rig.json` says where the 360 camera sits on the
   scanner. `python -m mantis_tour.calibrate <job>` measures it from one
   ordinary scan (see below). On the simulated scan it finds the offset to
   2 mm and the turn to 0.04 degrees; on a real scan it is unproven.
3. **The button-mark file.** The Raven's own layout for stop marks has not
   been seen. The reader takes the first number on each line.

Other things that have not met real hardware: the server on Windows, the
phone app (its installable file has not been built yet: that needs Android
Studio, one command, see its README; its camera and upload code is tested
against a pretend camera and the real server), and Gaussian splat training
(which needs an NVIDIA graphics card). Each part's own README says exactly what was run.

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

Opened as plain files, changes are kept in the owner's browser; **Download the
file** saves them as `annotations.json`, and putting that file in the tour
folder publishes them. Served by the office server, the owner signs in and
every change is saved on the server at once.

Photos are cut into small tiles at several sizes. The viewer shows a small
picture at once, then loads only the tiles on screen at the size the screen
can show; zooming in fetches finer tiles for that part of the view. A full
Insta360 X6 photo (15520 pixels wide) is shown at its full detail this way.

Moving to the place next door is a walk through the 3D model. A place a few
steps away is walked to through the places in between, in one movement. A
place farther than that melts in.

## Using it with a real scan

Put what comes back from the field in one folder per apartment:

```
jobs/
  Client name/
    Apartment name/
      trajectory.txt     scanner path
      cloud.ply          point cloud; also read: cloud.las, cloud.laz, cloud.pcd, cloud.e57
                         (optional, but needed for plan, dollhouse, measuring)
      photos/            the 360 photos, as stitched JPG files
      marks.txt          stop marks (optional)
      rig.json           camera offset (optional until measured)
      job.json           optional: {"title": "...", "client": "...", "labels": {"IMG_....jpg": "Kitchen"}}
```

Look it over first. This takes seconds and says in plain words what is in the
folder and what is wrong with it:

```bash
python -m mantis_tour.check "../jobs/Client name/Apartment name"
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

### The first day with the scanner

1. Scan one furnished room the normal way: a few tripod stops, a photo at
   each. A room with pictures, furniture and strong edges works best.
2. Put the files in a job folder and run the check above. If it says the scan
   path is not in the expected layout, run what it suggests:

   ```bash
   python -m mantis_tour.check --path <the path file> --write trajectory.txt
   ```

3. Measure where the camera sits on the scanner. This needs the cloud
   exported with colour, and takes a few minutes:

   ```bash
   python -m mantis_tour.calibrate "../jobs/Client name/Apartment name" --save
   ```

   It writes `rig.json` into the job. Copy that file into every later job made
   with the same mount. If it says the measurement is not reliable, it does
   not save, and says why.
4. Build the tour and open it with `?check` at the end of the address, for
   example `http://localhost:8000/?check`. Green lines are drawn over the
   photo, one for every 25 cm of distance measured by the scanner. If the
   lines bend and break exactly at the edges of walls and furniture, the
   position and heading of that photo are right.

## Tests

```bash
cd pipeline
```

```bash
python -m pytest -q
```

The server has its own tests in `server/tests`, and the phone app's are run
with Gradle; see their READMEs.

## Gaussian splatting

A Gaussian splat is a 3D picture of the place that a visitor can move through
freely, trained from the walk-through video (scan A) on a PC with an NVIDIA
graphics card. What exists:

- `python -m mantis_tour.splat prepare <job>` turns the 360 video and the
  scanner's path into a training dataset: sharp frames picked along the walk,
  cut into ordinary camera views with exact positions, plus the scan's points
  as the starting cloud. Checked here: known points land within 0.7 of a pixel
  in the written cameras, and gsplat's own reader loads the dataset.
- `sync` estimates the clock offset between the video and the scanner by
  comparing the frames with the scan's colours (it needs a coloured cloud).
- `train` prints the training commands; `import` and `compress` put a trained
  splat into a tour folder.
- `viewer/splat.html` shows it: walk inside or look from outside. The photo
  tour shows a "3D view" button when a trained splat is in the tour.
- `from-model` makes a stand-in from the surface model, to try the page
  before any training. The page labels it as a stand-in.

**Training itself has not been run**: this was written on a machine with no
NVIDIA card. The clock offset and the camera's place on the scanner have only
been tried on made-up data. The whole road, with what is and is not proven at
each step, is in [`docs/gaussian-splatting.md`](docs/gaussian-splatting.md).

## What is not built yet

- Glass and mirrors: a laser scanner sees through one and is fooled by the
  other, so the model has gaps or false walls there until they are masked
- Stitching the camera's own files: photos must be exported from Insta360
  Studio as 360 JPG files first
- Several floors in one tour
- Putting the server on the internet with https (the server's README lists
  the ways to do it)

More detail on the files is in [`docs/formats.md`](docs/formats.md).
