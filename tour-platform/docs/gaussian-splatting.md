# Gaussian splatting

A Gaussian splat is a 3D picture of the place that a visitor can move through freely, not only
from one photo position to the next. It is trained from the walk-through video (scan A) on a PC
with an NVIDIA graphics card.

This page covers the whole road: the capture, the dataset, the training, and the page that shows
the result. It also says, for each step, whether it has been run.

## Where things stand

| Step | State |
| --- | --- |
| Video + scanner path → training dataset (`splat.py prepare`) | Built and tested on made-up data and on the sample apartment. Not yet run on a real scan. |
| Loading that dataset in the trainers | gsplat's own COLMAP reader loads it on this machine and reads the same cameras. nerfstudio's reader was checked by reading its source, not by running it. |
| Training | **Not run.** There is no NVIDIA card on the machine this was written on. The commands below come from the trainers' own files. |
| Trained splat → tour (`splat.py import`, `compress`) | Tested with files laid out the way both trainers write them. Not yet tested with a real trained splat. |
| The splat page (`viewer/splat.html`) | Runs in headless Chromium on a stand-in splat. Speed on a real graphics card and on phones is not measured. |
| Stand-in splat (`splat.py from-model`) | Works. It is **not a trained splat**: see [the stand-in](#the-stand-in). |

The two things that can only be settled with the real kit in hand are the **clock offset between
the video and the scanner** (there is a tool that estimates it, `sync`, proven on made-up data
only) and the **camera's place and tilt on the scanner**. Everything
downstream is exact once those are right, and visibly wrong when they are not.

## 1. Capture (scan A)

Walk through every room with the Raven recording and the Insta360 recording video on top of it.

- Walk slowly, about half normal walking pace. Frames are picked every 25 cm, and the sharpest
  one in each stretch is kept, but a fast walk leaves only blurred ones to choose from.
- Go into every room and turn around in it. The dataset report names rooms the chosen frames
  do not see.
- Keep the lights as they will be in the tripod photos. Do not change exposure settings mid-walk
  if the camera lets you lock them.
- Start the scanner first and stop it last, so the whole video lies inside the scanner's path.
  Frames outside the path are thrown away.

**Export from Insta360 Studio** as one equirectangular video (2:1), `video.mp4`, at the highest
resolution, with **stabilisation and direction lock turned off**. The dataset needs each frame to
be turned exactly as the camera was; a stabilised export turns the picture away from the camera's
true direction and the pictures will no longer match the scanner's path. *This setting has not
been checked on a real export.* The first real scan must be checked with step 3 below.

## 2. The job folder

```
job/
  video.mp4          the 360 video (or: frames/ with frames.csv, see below)
  trajectory.txt     the scanner's path: t x y z qx qy qz qw, one line per pose
  rig.json           where the camera sits on the scanner
  cloud.ply          the scanner's point cloud (.las and .laz are read too)
```

`rig.json` is the file the rest of the pipeline already uses (`camera_offset_m`,
`camera_yaw_deg`). This command also reads three more keys from it when they are there; nothing
else in the pipeline looks at them:

```json
{
  "camera_offset_m": [0.0, 0.0, 0.17],
  "camera_yaw_deg": 0.0,
  "camera_pitch_deg": 0.0,
  "camera_roll_deg": 0.0,
  "operator_mask": [
    {"yaw": 180, "width": 90, "pitch_min": -90, "pitch_max": 40},
    {"yaw": 0, "width": 360, "pitch_min": -90, "pitch_max": -55}
  ]
}
```

Pitch is positive when the centre of the 360 picture looks up; roll is right-handed about the
picture's forward direction. A handheld scanner is tilted as it is carried, so, unlike the tripod
photos, the camera's full 3D rotation is taken from the scanner's path here.

**Stills instead of video.** Put pictures in `job/frames/` with a `frames.csv`:

```
file,time
0001.jpg,12.40
0002.jpg,12.90
```

`time` is in seconds on the scanner's clock (or add `--video-start`). The optional columns
`x,y,z` with `heading`, or with `qx,qy,qz,qw`, give each picture's own pose and replace the one
worked out from the path. That is how the tripod photos of scan B can be added to a dataset.

## 3. Make the dataset

```
cd pipeline
python -m mantis_tour.splat prepare <job> --out <dataset> --video-start <seconds> --tour <tour>
```

What it does:

1. Reads the video through ffmpeg, frame by frame, without unpacking it to disk. If the machine
   has no ffmpeg, `pip install imageio-ffmpeg` provides one (tested: the frame times are then
   taken from a constant frame rate, because that package has no ffprobe).
2. Finds the scanner's pose at every frame time (position interpolated in a straight line,
   rotation along the shortest turn) and from it the camera's pose.
3. Cuts the walk into stretches of `--spacing` metres (default 0.25) or `--turn` degrees
   (default 45) and keeps the sharpest frame of each.
4. Cuts each kept frame into flat pictures: `--views` around the horizon (default 8) at `--fov`
   degrees (default 90), plus `--up` and `--down` if asked. Views that look at the operator are
   left out (see the mask below).
5. Thins the scanner's cloud to one point every `--point-spacing` metres (default 1.5 cm, at most
   `--max-points`, default two million) with its colours. These are the trainer's starting points.
6. Writes the dataset and a report.

```
dataset/
  images/y045p00_00012.jpg     view "yaw 45, pitch 0" of kept frame 12
  masks/y090p00.png            only when some view is partly masked: white = use, black = ignore
  sparse/0/cameras.txt .bin    COLMAP model: one PINHOLE camera,
  sparse/0/images.txt .bin       one pose per picture (world to camera, qw qx qy qz, tx ty tz),
  sparse/0/points3D.txt .bin     the scanner's points
  transforms.json              the same cameras for nerfstudio (camera to world, OpenGL axes)
  sparse_pc.ply                the same points for nerfstudio
  dataset.json                 what was done, the numbers, and the warnings
```

The world of the dataset is the tour's own: **metres, Z up, the same origin as the tour**. Nothing
is re-centred or re-scaled, so a splat trained from it drops straight into the tour.

Read the warnings at the end. Examples from the sample apartment when only half of the photo
positions were used: `about 11.2 m2 of scanned surface around x=8.48, y=2.91 near 'Bathroom' is
not seen by the chosen frames`. A room with a warning like that will be a hole or a blur in the
splat; walk it again.

Useful options: `--size` (pixels across each picture; default follows the video, at most 1600),
`--every 2` (look at every second video frame, twice as fast), `--max-frames 40` (a quick trial),
`--hwaccel cuda` (passed to ffmpeg), `--depth-points 300` (see training, depth).

### The clock offset: `--video-start`

`--video-start` is the time **on the scanner's clock** at which the **first video frame** was
taken. The two devices have separate clocks, and **how this number is measured on the real kit is
still open.** Until the kit is in hand nobody knows what the Raven's timestamps count from, or
whether the camera's file carries a usable time.

What exists is a way to **estimate** it from the data, given a rough guess:

```
python -m mantis_tour.splat sync <job> --around <guess, seconds> --search 3
```

It tries every offset within `--search` seconds of the guess. For each one it places the camera
where the scanner's path says it was, draws the scan's coloured points into the frames, and
measures how well their colours agree with the frames. The right offset is where they agree
best. It prints the best `--video-start`, how far it stands out from the rest, and a warning when
it does not stand out or when a second offset fits nearly as well.

It has been run on made-up data only (numbers under "What was measured"). It needs a scan with
colours and a walk that moves and turns; standing still tells it nothing. On real video, motion
blur, the camera's changing exposure and the scan's own colours may make the peak weaker. Treat
its answer as a starting point and confirm by eye: prepare a short stretch (`--max-frames 20`)
and look whether door frames and edges in neighbouring pictures sit where the scan says.

Other ways to get the first guess, none tried:

- a sharp event both devices record (a quick twist of the rig at the start: it shows as a jump in
  the scanner's rotation and as a jump in the picture);
- timestamps in the video file, if the camera's clock is set from the same source as the scanner's.

How much it matters: at a slow walk of 0.5 m/s, an error of 0.1 s puts every camera 5 cm from
where it really was. In the tests, an error of 0.5 s on the made-up walk is caught at once (the
known points land many pixels from where they should).

If `--video-start` is left out, the video is taken to start at scanner time 0 and the report says
so. That is almost certainly wrong for a real scan.

### The operator mask

The person carrying the scanner is in every frame. The mask is a list of patches of the 360
picture, each `yaw, width, pitch_min, pitch_max` in degrees in the picture's own frame (yaw 0 is
the centre of the picture, counter-clockwise positive; pitch 0 is the horizon). The built-in mask
is a **guess**: a patch behind the camera for the operator and a cap underneath for the scanner
and the hand. Check it on a real frame:

```
python -m mantis_tour.splat mask-preview <one 360 frame.jpg> --out preview.jpg --rig <job>/rig.json
```

The masked part is tinted red in `preview.jpg`, and the command lists which views are kept. A view
with more than `--mask-overlap` (default 5 %) of its area masked is left out altogether; a view
masked less than that is kept with a mask picture. nerfstudio uses those mask pictures. **gsplat's
example trainer does not read per-picture masks** (its COLMAP reader has none), so for gsplat run
`prepare` with `--mask-overlap 0`, which leaves out every view the mask touches.

## 4. Train on the Windows PC (RTX 5070 Ti, 16 GB)

**Nothing in this section was run.** The machine this was written on has no NVIDIA card. The
option names and file paths were read from the trainers' own files on GitHub on 24 December 2026;
each source is listed at the end. Expect to adjust the install steps on the day.

Print the commands for a dataset with:

```
python -m mantis_tour.splat train <dataset> --tour <tour>
```

### The PyTorch build the card needs

The RTX 50 series needs a PyTorch built for CUDA 12.8 or newer; older builds do not contain code
for this card.

- PyTorch's own build script lists the card generations each build covers. For CUDA 12.8 the list
  ends in `12.0`, which is the RTX 50 series; the CUDA 12.6 and 12.4 builds stop at `9.0`
  (source 1). PyTorch 2.6.0 had no CUDA 12.8 build (source 2); 2.7.0 is the first that has one
  (source 3).
- That `12.0` means the RTX 50 series is from memory, not from a fetched page. Confirm on the PC:
  `nvidia-smi --query-gpu=name,compute_cap --format=csv` should print `12.0` for the 5070 Ti.
- gsplat's current code asks for PyTorch 2.7 or newer, and its examples pin `torch==2.9.1` with
  `torchvision==0.24.1` (sources 4, 5). PyTorch 2.9.1 has builds for CUDA 12.6, 12.8, 12.9 and
  13.0, and for Python 3.10 to 3.14 (source 6).

So, in a fresh Python 3.11 or 3.12 environment:

```
pip install torch==2.9.1 torchvision==0.24.1 --index-url https://download.pytorch.org/whl/cu128
python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

The address follows the pattern nerfstudio's install page uses for CUDA 11.8 (source 9); the
`cu128` address itself could not be opened from the machine this was written on. If it fails, take
the command for "Windows, pip, CUDA 12.8" from pytorch.org.

### Route A: gsplat's own trainer (recommended)

gsplat is the library both routes use underneath. Its example trainer reads the `sparse/0` and
`images` folders directly.

Install (source 7, gsplat's Windows page):

1. Install Visual Studio 2022 Build Tools with "Desktop development with C++", then the CUDA
   Toolkit 12.8. gsplat compiles its CUDA code on the PC, and that needs both.
2. Open the "x64 Native Tools Command Prompt" (or run `vcvars64.bat`), activate the Python
   environment, install PyTorch as above.
3. ```
   git clone --recursive https://github.com/nerfstudio-project/gsplat.git
   cd gsplat
   pip install .
   cd examples
   pip install -r requirements.txt --no-build-isolation
   ```

Things to know before starting:

- The newest release on PyPI is gsplat 1.5.3; the repository's main branch is 1.6.0 and "not yet
  on PyPI" (source 4). The trainer script must match the installed library, so install from the
  clone as above, or check out the tag `v1.5.3` and use that tag's `examples` folder (its
  requirements differ: an older COLMAP reader and `numpy<2`, source 8).
- `examples/requirements.txt` on main contains packages that compile CUDA code themselves
  (`fused-ssim`, `fused-bilagrid`, `ppisp`) and `nvidia-ncore` (source 5). Whether every line
  installs on Windows was not checked. If one fails, the fallback that keeps everything else on
  this page unchanged is to do the same inside WSL2 (Ubuntu) on the same PC.
- gsplat also offers ready-built wheels for "certain python-torch-CUDA combinations" (source 4).
  Whether one exists for PyTorch 2.9 with CUDA 12.8 could not be checked from here.

Train:

```
cd gsplat\examples
python simple_trainer.py default --data_dir "<dataset>" --data_factor 1 --result_dir "<result>" ^
    --no-normalize-world-space --max_steps 30000 --save_ply --ply_steps 30000 --disable_viewer
```

| Option | Why | Where it is in the source |
| --- | --- | --- |
| `default` | the standard way of adding and removing Gaussians; `mcmc` is the other choice and keeps a fixed number | `simple_trainer.py`, `configs` at the end |
| `--data_factor 1` | use the pictures at full size; the default is 4 | `Config.data_factor` |
| `--no-normalize-world-space` | **required.** The default re-centres, turns and re-scales the scene, and the result would no longer be in the tour's metres | `Config.normalize_world_space = True`; applied in `datasets/colmap.py`, `if normalize:` |
| `--save_ply --ply_steps 30000` | write the splat as a PLY at the end: `<result>/ply/point_cloud_29999.ply` | `Config.save_ply`, `ply_steps`; file name from `point_cloud_{step}.ply` |
| `--disable_viewer` | without it the script keeps running after training to serve its own viewer | `Config.disable_viewer` |

The starting points are the scanner's: the trainer's default `init_type` is `sfm`, which reads
`points3D` from the dataset. The picture held back for testing is every 8th by file name
(`--test_every 8`); picture names start with the view direction so that these are spread over all
directions.

The option spellings were checked here against the same option parser the trainer uses (tyro
1.0.17): `--no-normalize-world-space`, `--save_ply` and `--ply_steps 30000` are accepted, with
underscores or hyphens. `--normalize_world_space False` is **not** accepted.

Optional, all marked experimental or untested for our data:

- `--depth_loss` uses the scanner's points as depth for each picture. It needs a dataset made with
  `prepare --depth-points 300` (the points each picture sees are then listed in the COLMAP model;
  gsplat's reader finds all of them inside the pictures, checked here). The source calls the depth
  loss experimental.
- `--pose_opt` lets the trainer nudge the cameras. It may absorb a small clock or rig error. The
  splat can then sit slightly off the tour's frame.
- `--antialiased` and the `mcmc` strategy with `--strategy.cap-max` are worth trying if the result
  flickers or the file is too large.

### Route B: nerfstudio (splatfacto)

Use this if you want nerfstudio's viewer and tools, or need the operator masks.

- nerfstudio on PyPI is 1.1.5 and pins `gsplat==1.4.0` (source 10). Its install page and README
  recommend PyTorch 2.1.2 with CUDA 11.8, and say Windows "is less tested and more fragile"
  (source 9). **That recommended PyTorch does not work on an RTX 50 card.** Install the CUDA 12.8
  PyTorch from above first, then `pip install nerfstudio`. Whether gsplat 1.4.0 builds and runs
  against PyTorch 2.9 on this card is **unknown**; if it does not, use route A.
- nerfstudio's page also installs `tiny-cuda-nn`. Splatfacto's model file does not import it, so
  it should be safe to skip if it does not build (not tried).

```
ns-train splatfacto --data "<dataset>" --output-dir "<result>" --max-num-iterations 30000 ^
    nerfstudio-data --orientation-method none --center-method none --auto-scale-poses False
ns-export gaussian-splat --load-config "<result>\<dataset name>\splatfacto\<date_time>\config.yml" ^
    --output-dir "<result>\export"
```

| Option | Why | Where it is in the source |
| --- | --- | --- |
| `--orientation-method none --center-method none --auto-scale-poses False` | **required**, for the same reason as above: the defaults (`up`, `poses`, `True`) turn, re-centre and re-scale the scene | `nerfstudio_dataparser.py`, `NerfstudioDataParserConfig` |
| (nothing needed for the starting points) | splatfacto loads `ply_file_path` from `transforms.json` by default and starts from those points | `method_configs.py`: `NerfstudioDataParserConfig(load_3D_points=True)`; `splatfacto.py`: `random_init = False` |
| `ns-export gaussian-splat` | writes `splat.ply` with the positions as trained, so in the tour's frame when the three options above were used | `scripts/exporter.py`, `ExportGaussianSplat` |

Masks: nerfstudio wants a mask for every picture or for none (source 11), so when any view is
partly masked, `prepare` writes a white mask for the others.

### Memory and time

No source states numbers for this card or for a dataset like ours. What the projects do state:

- gsplat, on the seven Mip-NeRF 360 test scenes: 30,000 steps took 2.2 to 10.6 GB of GPU memory
  depending on the scene, and on average 5.7 GB and 35 m 49 s on one GPU (source 12; the page does
  not name the card for that table).
- nerfstudio: `splatfacto` about 6 GB, `splatfacto-big` about 12 GB (source 13).

Those scenes have a few hundred pictures each (from memory, not from a fetched page). An apartment walk at the defaults gives 8 pictures every
25 cm, so 100 m of walking is about 3,200 pictures of up to 1600 × 1600. What that does to memory
and time on 16 GB is **not known**. If memory runs out: `prepare --size 1024`, or gsplat's
`--packed`, which its source describes as "less memory usage but slightly slower".

## 5. Put the splat into the tour

```
python -m mantis_tour.splat import "<result>/ply/point_cloud_29999.ply" --tour <tour> --compact
```

This reads the trainer's PLY (the layouts of both trainers are read), drops Gaussians more than
`--margin` metres (default 1) outside the scan, which are the stray "floaters" a trainer leaves in
empty space, and writes into the tour folder:

- `splat.spz` (with `--compact`) or `splat.ply`
- `splat.json`: `{"format": "mantis-splat", "file": "splat.spz", "kind": "trained", "count": ...,
  "shDegree": ..., "bounds": [[x,y,z],[x,y,z]], "bytes": ...}`

Nothing is turned or scaled. If the trainer was run without the "required" options above, the
splat will not line up and `import` stops with an error when nothing falls inside the scan.

`.spz` is Niantic's open splat format (gzip layout, version 3). It is about a tenth of the PLY:
positions are rounded to 1/4096 m, colours and opacity to 8 bits, rotations to 10 bits per
component. `python -m mantis_tour.splat compress in.ply --out out.spz` converts any standard splat
PLY.

## 6. The splat page

`viewer/splat.html?tour=<tour folder>/#<photo id>` shows `<tour>/splat.spz` or `splat.ply`
(whichever `splat.json` names; `splat.ply` if there is no `splat.json`).

- **Walk**: drag to look, arrow keys or W A S D to move, wheel or spreading two fingers to go
  forward and back, double-click a spot on the floor to walk to it. Nothing stops you walking
  through a wall. The dots are the tour's photo positions; a click glides
  there. The strip of places works as in the photo tour.
- **From outside**: the whole place seen from above with the ceiling cut away; drag to turn it,
  wheel to zoom, Shift-drag or right-drag to slide it.
- "Photo tour" goes back to `index.html` at the nearest photo position.
- `&view=orbit` in the address starts from outside.

It starts at the photo position in the address, else the owner's chosen start
(`annotations.json`), else the tour's first place, at the tour's own eye height and view
direction. It makes no requests outside its own folder.

The renderer is [Spark](https://github.com/sparkjsdev/spark) 2.4.0 (MIT, World Labs), copied
unchanged from the npm package to `viewer/vendor/spark.module.min.js` with its licence. Spark
needs three.js 0.180 or newer. The photo tour uses the three.js already in `viewer/vendor`
(r170), which is older, so the splat page has its own copy in `viewer/vendor/three-0.180/` and the
two pages do not share it. This was tried: with r170 Spark stops at start with `Timer is not a
constructor`. When the photo tour moves to three.js 0.180 or later, the second copy
can go.

To link it from the photo tour: fetch `<tour>/splat.json`; if it is there, show a button that
opens `splat.html?tour=<same tour value>#<current photo id>`.

## The stand-in

```
python -m mantis_tour.splat from-model <tour> [--compact]
```

makes a splat from the tour's surface model (`model.bin` and `model.webp`): one small flat Gaussian
every 2 cm of surface, lying in the surface, coloured from the model's texture. On the sample
apartment that is 1,170,682 Gaussians, 79.6 MB as PLY and 10.2 MB as SPZ, in about 3 seconds.

**It is not a trained splat.** It exists so that the page, the file formats and the link from the
photo tour can be built and tried before the PC and the kit are there. It looks like the dollhouse
seen from inside: right layout and colours, soft edges, holes where the model has holes, no
reflections, no fine detail. The page says so in a note whenever `splat.json` has
`"kind": "stand-in"`. Do not show it to a client as the product.

## What was measured on the machine this was written on

All without a graphics card. `python -m pytest tests/test_splat.py` runs the lot in about a minute
(31 tests; the page test needs node and Playwright's Chromium and is skipped without them).

**Known points through the written cameras.** 36 coloured dots at known places are drawn into 360
frames by a small renderer that lives in the test and shares no code with `splat.py`, along a
walk where the rig turns, pitches and rolls, with a camera offset, yaw, pitch and roll in
`rig.json`. After `prepare`, each dot is projected with the written COLMAP cameras and compared
with where its colour is in the written pictures:

| Source of frames | Dots checked | Median error | Worst |
| --- | --- | --- | --- |
| stills with times | 304 | 0.19 px | 0.65 px |
| video, frame times from ffprobe | 280 | 0.23 px | 0.66 px |
| video, ffmpeg only (constant frame rate) | 280 | 0.23 px | 0.66 px |

Pictures are 256 px across, 0.35° per pixel. `transforms.json` gives the same pixel to within a
millionth of a pixel. Storing the pose the other way round, flipping the picture's y axis, a 2°
tilt, or a clock offset wrong by 0.5 s each fail the test.

**Scan colours against the pictures.** The scanner's coloured cloud is projected into the
written pictures (the nearest point per pixel wins) and compared with the picture's own colour:

| Dataset | Correct | y up | x to the left | pose inverted | heading +10° | camera 30 cm high |
| --- | --- | --- | --- | --- | --- | --- |
| drawn apartment, 64 pictures: colour difference of 255 / correlation | 3.8 / 0.92 | 30.2 / −0.04 | 21.6 / 0.43 | 56.3 / −0.02 | 12.4 / 0.64 | 11.0 / 0.64 |
| furnished sample, 112 pictures | 47.6 / 0.52 | 55.8 / 0.03 | 54.5 / 0.09 | sees nothing | 52.1 / 0.26 | 51.7 / 0.34 |

In the furnished sample the scan carries plain material colours while the photos are lit, so the
match is loose even when everything is right; what matters is that every wrong convention scores
clearly worse.

**The clock offset, estimated from the data** (`sync`). On the made-up video (a frame every
0.2 s), starting from guesses wrong by +0.37 s and −0.62 s, it lands 0.002 s and 0.007 s from
the truth; colour agreement is 0.99 at the right offset and about 0.13 elsewhere. On the
furnished sample, with its 14 photos placed 10 s apart along a made-up path and the scan's plain
material colours against lit photos, it lands 0.001 s from the truth from guesses wrong by
+1.7 s and −2.5 s; agreement 0.36 at the right offset, 0.18 typically, 0.27 at the next best
place. Neither is a real walk.

**gsplat's own reader.** `examples/datasets/colmap.py` from gsplat's main branch, with pycolmap
4.2.1, loaded a dataset made from the sample apartment (112 pictures, 467,534 points): its
camera-to-world matrices equal `transforms.json` to 4e-15 m from the binary model and 6e-10 m
from the text model; with `--depth-points 300` all 33,600 listed points fall inside their
pictures, in front of the camera.

**The page.** Headless Chromium with software rendering (SwiftShader): no errors, no request
outside the page's own address, the stand-in for the sample apartment drawn from the right place
facing the right way (compared by eye with the photo taken there, and by an automatic test on a
tiny model whose floor is red on the left and green on the right). Spark reads back the PLY and
the SPZ written here as the same Gaussians: positions within 0.12 mm, sizes within 3 %, colours
within 1 of 255, rotations within 0.6°; view-dependent colour (spherical harmonics, degree 1 and
3) drawn from the SPZ differs from the PLY by 1.4 of 255 on average, against 15 when the
coefficient order is deliberately wrong. Software rendering draws about one frame a second for
1.2 million Gaussians, so nothing can be said from here about speed.

## Not proven

- Training itself: installing on Windows, whether the options behave as their source reads,
  memory, time, and how good the result looks.
- The clock offset between the video and the scanner on real data. `sync` estimates it and has
  only seen made-up data; what the Raven's timestamps count from is not known.
- The real rig: the camera's offset, yaw, pitch and roll on the Raven, and the Raven's own axes.
  The code assumes the scanner frame is x forward, y left, z up.
- The Insta360 Studio export settings, and that an unstabilised export keeps each frame turned
  as the camera was.
- The operator mask on real frames.
- Rolling shutter and motion blur in handheld 360 video. Frames are chosen for sharpness but
  nothing corrects for the picture being read out while the camera moves.
- The exposure changing along the walk. gsplat has options for it (`--app_opt`,
  `--post_processing`); none were tried.
- A real trained splat in the page: file size, loading time, speed on a phone.
- nerfstudio reading `transforms.json`: checked against its source only.

## Sources

Fetched from raw.githubusercontent.com on 24 December 2026. Branch `main` unless a tag is named.

1. `pytorch/pytorch` tag `v2.7.0`, `.ci/manywheel/build_cuda.sh`: the list of card generations per
   CUDA version (`12.8)` → `...;10.0;12.0+PTX`; `12.6)` and `12.4)` → `...;9.0`).
2. `pytorch/pytorch` tag `v2.6.0`, `.github/scripts/generate_binary_build_matrix.py`:
   `CUDA_ARCHES = ["11.8", "12.4", "12.6"]`.
3. `pytorch/pytorch` tag `v2.7.0`, same file: `CUDA_ARCHES = ["11.8", "12.6", "12.8"]`.
4. `nerfstudio-project/gsplat`, `README.md` and `gsplat/version.py` (1.6.0, "PyTorch 2.7+ is now
   required", install routes) and `pyproject.toml` (`torch>=2.7`).
5. `nerfstudio-project/gsplat`, `examples/requirements.txt`.
6. `pytorch/pytorch` tag `v2.9.1`, `.github/scripts/generate_binary_build_matrix.py` and
   `.ci/pytorch/windows/cuda128.bat` (`TORCH_CUDA_ARCH_LIST=7.0;7.5;8.0;8.6;9.0;10.0;12.0`).
7. `nerfstudio-project/gsplat`, `docs/INSTALL_WIN.md`.
8. `nerfstudio-project/gsplat` tag `v1.5.3`, `examples/requirements.txt`,
   `examples/simple_trainer.py`, `examples/datasets/colmap.py`.
9. `nerfstudio-project/nerfstudio`, `docs/quickstart/installation.md` and `README.md`.
10. `nerfstudio-project/nerfstudio`, `pyproject.toml`; versions on pypi.org for `nerfstudio`,
    `gsplat`, `pycolmap`, `torchvision`.
11. `nerfstudio-project/nerfstudio`, `docs/quickstart/data_conventions.md` ("If used, all images
    must have a mask") and `nerfstudio/data/dataparsers/nerfstudio_dataparser.py`.
12. `nerfstudio-project/gsplat`, `docs/source/tests/eval.rst`.
13. `nerfstudio-project/nerfstudio`, `docs/nerfology/methods/splat.md`.

Also read for the options in the tables: gsplat `examples/simple_trainer.py`,
`examples/datasets/colmap.py`, `gsplat/exporter.py`; nerfstudio `configs/method_configs.py`,
`configs/experiment_config.py`, `models/splatfacto.py`, `scripts/exporter.py`; and for the `.spz`
layout, `nianticlabs/spz`, `README.md` and `src/cc/load-spz.cc`.
