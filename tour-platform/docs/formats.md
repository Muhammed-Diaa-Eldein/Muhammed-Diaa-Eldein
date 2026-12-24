# File formats

Everything uses metres, with Z pointing up. Angles are in degrees, measured
counter-clockwise from the +X axis when seen from above.

## Job folder (input)

| File | Required | Layout |
|---|---|---|
| `trajectory.txt` | Yes | One pose per line: `time x y z qx qy qz qw`. Spaces, tabs or commas. Lines starting with `#` are skipped. |
| `photos/` | Yes | Stitched 360 photos (JPG or PNG), twice as wide as they are high. |
| `cloud.ply` | No | Point cloud, PLY (text or binary), with optional `red green blue`. `cloud.xyz` text also works. |
| `marks.txt` | No | One scanner-clock time per line, one per photo stop. |
| `rig.json` | No | See below. |
| `job.json` | No | `title`, `client`, and `labels` (a room name per photo file). |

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
both values on the real rig, then confirm them with the **Scan points** check
in the viewer.

## Tour folder (output)

```
tour.json
floorplan.png
cloud.bin
panos/<photo id>/preview/<face>.jpg
panos/<photo id>/l<size>/<face>_<row>_<column>.jpg
```

### tour.json

| Field | Meaning |
|---|---|
| `format`, `version` | Always `mantis-tour`, `1` |
| `title`, `client` | Shown in the viewer and the tours list |
| `floorZ`, `ceilingZ` | Heights of floor and ceiling found in the cloud |
| `start` | Id of the photo the tour opens on |
| `panos[]` | One entry per photo, see below |
| `floorplan` | `image`, `width`, `height`, `metresPerPixel`, and `origin` (world x, y of the picture's top-left corner) |
| `cloud` | `file`, `count`, `bounds`. Layout of the file: every x y z as 32-bit floats, then every r g b as bytes |
| `build` | How the tour was made: matching way, clock offset, counts |

Each photo:

| Field | Meaning |
|---|---|
| `id`, `label`, `source` | Id used in links and addresses, room name, original file name |
| `position` | Camera position `[x, y, z]` |
| `heading` | Direction the centre of the photo faces |
| `links` | Ids of the photos you can walk to from here |
| `stop` | When the scanner stood still for this photo (seconds from the start of the scan) |
| `tiles` | Sizes of the picture tiles that were cut |

### Picture tiles

Each photo is re-projected onto the six faces of a cube (`f` front, `r` right,
`b` back, `l` left, `u` up, `d` down) at several sizes. Each face is cut into
tiles of at most 1024 pixels. The viewer first shows the small `preview`
faces, then loads only the sharp tiles that are on screen.

A 120MP photo (15520 pixels wide) gets face sizes 1024, 2048 and 4096.

## Links between photos

Two photos are linked when they are at most 7 m apart and nothing in the
point cloud lies on the straight line between the two cameras. A photo that
would otherwise have no link is tied to its nearest neighbour. Without a
point cloud, every pair within 7 m is linked.
