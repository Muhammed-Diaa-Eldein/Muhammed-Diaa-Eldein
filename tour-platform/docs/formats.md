# File formats

Everything uses metres, with Z pointing up. Angles are in degrees, measured
counter-clockwise from the +X axis when seen from above.

## Job folder (input)

| File | Required | Layout |
|---|---|---|
| `trajectory.txt` | Yes | One pose per line: `time x y z qx qy qz qw`. Spaces, tabs or commas. Lines starting with `#` are skipped. |
| `photos/` | Yes | Stitched 360 photos (JPG or PNG), twice as wide as they are high. |
| `cloud.ply` | No | Point cloud, PLY (text or binary), with optional `red green blue`. `cloud.las`, `cloud.laz`, `cloud.pcd`, `cloud.e57` and `cloud.xyz` text also work. |
| `marks.txt` | No | One scanner-clock time per line, one per photo stop. |
| `rig.json` | No | See below. |
| `job.json` | No | `title`, `client`, and `labels` (a room name per photo file). |
| `capture.json` | No | Written by the phone app. When every photo in `photos/` is listed in it, the photo times and their order come from the phone's clock (to the millisecond) and not from the file names. |
| `annotations.json` | No | Notes and settings to start the tour with. Copied into the tour only when the tour has none, so a rebuild never overwrites the owner's work. |

### rig.json

```json
{
  "name": "Raven + X5, kit mount",
  "camera_offset": [0.0, 0.0, 0.17],
  "camera_yaw_deg": 0.0
}
```

- `camera_offset`: the camera's lens centre measured from the scanner's
  centre, in the scanner's own axes (forward, left, up), in metres.
- `camera_yaw_deg`: how far the centre of the photo is turned from the
  scanner's forward direction.

The scanner's forward direction on the Raven has not been confirmed. Measure
both values on the real rig, then confirm them with the scan check in the
viewer (add `?check` to the address).

## Tour folder (output)

```
tour.json
floorplan.png
floor.png
annotations.json
model.bin
model.webp
panos/<photo id>/preview/<face>.webp
panos/<photo id>/l<size>/<face>_<row>_<column>.webp
panos/<photo id>/depth.png
panos/<photo id>/thumb.jpg
```

### tour.json

| Field | Meaning |
|---|---|
| `format`, `version` | Always `mantis-tour`, `4`. Tours built by earlier versions have to be built again |
| `title`, `client` | Shown in the viewer and the tours list |
| `floorZ`, `ceilingZ` | Heights of floor and ceiling found in the cloud |
| `start` | Id of the photo the tour opens on |
| `panos[]` | One entry per photo, see below |
| `floorplan` | `image` (wall lines), `floor` (floor colours, same grid), `width`, `height`, `metresPerPixel`, and `origin` (world x, y of the picture's top-left corner) |
| `cloud` | `null` unless the build was run with `--viewer-points N`. Then `file`, `count`, `bounds`; the file holds every x y z as 32-bit floats, then every r g b as bytes |
| `build` | How the tour was made: matching way, clock offset, counts |

Each photo:

| Field | Meaning |
|---|---|
| `id`, `label`, `source` | Id used in links and addresses, room name, original file name |
| `position` | Camera position `[x, y, z]` |
| `heading` | Direction the centre of the photo faces |
| `view` | Direction of a good first look from this place. The thumbnail is cut in this direction |
| `links` | Ids of the photos you can walk to from here |
| `stop` | When the scanner stood still for this photo (seconds from the start of the scan) |
| `tiles` | The picture tiles: `preview` (size of the small faces), `levels`, `format`, `sourceWidth`, `sourceHeight`. See "Picture tiles" |
| `depth` | `file`, `width`, `height`, `unit`. See below |
| `thumb` | A small flat picture of the place, 480 x 300 |

`splat` is there only when a Gaussian splat has been put into the tour folder
(`python -m mantis_tour.splat import` or `from-model`): `{"info": "splat.json",
"kind": "trained" | "stand-in"}`. The photo tour offers its "3D view" button only
for a trained one. `splat.json` and the splat file are described in
[gaussian-splatting.md](gaussian-splatting.md).

### model.bin and model.webp

One solid 3D model of the whole scan. The viewer uses it for the dollhouse,
the floor plan, and for moving between photos. `tour.json` describes it under
`model`: `file`, `texture`, `vertices`, `triangles`, `bounds`, `origin`, `step`, `uvSteps`,
`textureSize`.

How it is made: the points become a surface (Poisson reconstruction), each
piece of surface is turned to face the place it was scanned from, parts the
scanner never saw are cut away (gaps up to half a metre that face up, like
the top of a wardrobe, are closed), and scanner noise is ironed out of flat
walls. Then every spot of the surface takes its colour from the photos that
see it most directly, and from the scan's own colours where no photo does.

- `model.webp` is the picture wrapped around the model.
- `model.bin` is a gzip file. With `n` corners and `m` triangles it holds, one after
  another: for each of x, y, z, u, v a list of `n` steps (first all low bytes, then all
  high bytes; a step `s` is stored as `2s`, or `-2s-1` when it is negative), then
  `3m` corner numbers as three lists (low, middle and high bytes).
  - A corner number is counted back from the newest corner. `0` means a new corner,
    numbered next.
  - A new corner is its step added to a guess. If the other two corners of its
    triangle are known and both belong to the triangle before, the guess is
    `a + b - c`, where `c` is the third corner of that triangle. If not, it is the last
    known corner of its own triangle, or else the corner numbered just before it.
  - `x = origin + number * step` in metres, `u = number / uvSteps`.
  - Written by `write_model` in `mesh.py`, read by `viewer/src/unpack.js`.
- The front of every triangle faces into the room. Seen from outside, walls
  near the viewer are therefore not drawn, which opens the dollhouse up.

Building it needs `open3d`, `scipy` and `xatlas`. Without them, or with
`--no-model`, the tour still builds and the viewer falls back to a simpler
dollhouse made from each photo's own depth.

### depth.png

For every direction of a photo, how far away the nearest scanned surface is.
It is read off the model (and off the raw points where the model has a gap).
It is what lets the viewer put notes on real surfaces, measure, and know which
surfaces each photo really sees when it paints the model during a walk.

- Same layout as the photo itself (equirectangular), 1024 x 512.
- Distance as a 16-bit number of steps of `unit` metres (0.002, so 2 mm): red holds
  the high byte, green the low byte. Blue is unused. `0` means nothing was scanned in that
  direction.
- It is made from the point cloud, so it is only as complete as the scan.
  Glass and mirrors are the usual gaps.

### annotations.json

What the owner of the apartment adds in the viewer. The pipeline never writes
this file over an existing one.

```json
{
  "format": "mantis-notes",
  "version": 1,
  "details": { "title": "", "subtitle": "", "contactLabel": "", "contactUrl": "" },
  "start": { "pano": "02-living-room", "yaw": 128, "pitch": -4 },
  "places": { "05-kitchen-by-the-fridge": { "label": "Kitchen", "hidden": false } },
  "notes": [
    { "id": "n1", "pano": "02-living-room", "position": [5.88, 1.05, 1.12],
      "normal": [-1, 0, 0], "title": "TV point", "text": "", "link": "", "linkLabel": "" }
  ],
  "measures": [
    { "id": "m1", "pano": "02-living-room", "a": [2.3, 5.0, 1.0], "b": [3.7, 5.0, 1.0] }
  ]
}
```

- `position`, `a` and `b` are points in the room, in metres.
- `normal` points straight out of the surface the note sits on. The viewer uses it to know
  from which photos the note can be seen. Notes without it still work.
- `pano` is the place the note or measurement was made from.
- A hidden place is left out of the tour for visitors. Its photo stays on disk.

### Picture tiles

Each photo is cut into the six faces of a cube (`f r b l u d`), at several sizes.
The largest face is the photo's width divided by pi, rounded up to whole tiles of
512 pixels, because that is the size at which the middle of a face still holds
every pixel of the photo: 15520 x 7760 gives 5120, 11904 x 5952 gives 4096. The
sizes below it halve down to 1024, which is kept as one whole picture per face.

Photos are straightened here. When the camera was leaning and did not level the
photo itself (`"photo_is_level": false` in `rig.json`), the lean measured by the
scanner is taken out while the tiles are cut. So the viewer, and anything else that
reads the tour, needs only `heading`.

`levels[]` has `faceSize` and `tiles` (how many per side). After
`python -m mantis_tour.pack` a level also has `packed`: the tiles of a face then sit
one after another, row by row, in `l<size>/<face>.pack`, and `packed.<face>` lists
the byte where the first one starts and then where each one ends. The file begins
with the 8 bytes `MANTIS1` and a new line, so that no host takes it for a picture.

The viewer shows the small `preview` faces at once, then one 1024 picture for
each face on screen, then only the 512 tiles that are on screen at the size
the screen can show. Zooming in fetches the next size for that part of the
view only. New tiles fade in over the blurrier ones.

Tiles are WebP by default (`"format": "webp"` in `tiles`); `--tile-format jpg`
writes JPEG instead. The file ending follows the format. A 15520-pixel photo
becomes 816 files. Cutting takes up to 2 GB of memory for each photo; the build cuts
several side by side.

## Links between photos

Two photos are linked when they are at most 7 m apart and nothing in the
point cloud lies on the straight line between the two cameras. A photo that
would otherwise have no link is tied to its nearest neighbour. Without a
point cloud, every pair within 7 m is linked.
