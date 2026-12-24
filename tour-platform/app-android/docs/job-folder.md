# What a job looks like on the phone and at the office

One job is one folder, named by client and apartment:

```
jobs/<client>/<apartment>/
    job.json           title, client and the room name of each photo      -> sent
    capture.json       the full record of the capture (see below)         -> sent
    marks.txt          only when switched on (see clocks.md)              -> sent
    photos/            the 360 photos, with the camera's own file names   -> sent
    photos_raw/        photos the camera did not stitch (.insp)           -> sent
    extra/             extra frames of an unstitched HDR shot             -> sent
    phone.json         the phone's notes: files picked, what was sent     stays on the phone
    .thumbs/           small previews for the list of stops               stays on the phone
```

On the phone the jobs live in the app's own storage,
`Android/data/com.mantistours.field/files/jobs/`, which can be reached over a USB cable
if a job ever has to be collected by hand.

Scanner files are not copied into the folder (a point cloud can be several gigabytes).
The app remembers where each picked file is and sends it from there, under the name the
pipeline looks for:

| What the operator says the file is | Name at the office |
|---|---|
| The scanner's path | `trajectory.txt` |
| The point cloud | `cloud.ply`, `cloud.las`, `cloud.laz` or `cloud.xyz` (by the file's ending) |
| Where the camera sits on the scanner | `rig.json` |
| The scanner's own stop marks | `controlpoint.txt` |
| Something else | `extra/<original name>` |

Names of clients, apartments and files are cleaned so that they are valid folder names
on every system: characters such as `/ \ : * ? " < > |` become spaces, invisible
text-direction marks are removed, and at most 80 characters are kept. Arabic names are
kept as typed.

## job.json

Exactly what the pipeline reads (`docs/formats.md` of the platform):

```json
{
  "title": "Sample flat",
  "client": "Nile Homes",
  "labels": {
    "IMG_20261224_101500_00_001.jpg": "Kitchen",
    "IMG_20261224_101547_00_002.jpg": "Living room"
  }
}
```

A photo without a room name is left out, and the pipeline calls it "Stop 3". Photos
that still have to be stitched at the office are listed without their ending
(`IMG_..._001`), because the pipeline looks a photo up by full name first and then by
the name without ending; the room name then still fits the stitched `.jpg`.

## capture.json

Format name `mantis-capture`, version 1. Written after every change, first to a
temporary file and then swapped in, so a crash cannot leave half a file.

```
format, version
client, apartment, title, createdUtc
app                 app version and Android version
phone               make and model
camera              driver (osc / demo), model, serial number, firmware, photo settings, notes
scanStart           both phone clocks at the "I pressed Start on the scanner" tap
marks               whether marks.txt is written, and in which time base
clockChecks[]       the camera's clock read next to the phone's
stops[]             one entry per photo taken, including retaken and removed ones
nextStopId
hints               numbers worked out from the above, for the office (see clocks.md)
```

Each stop:

```
id                  1, 2, 3 ... in the order taken; never reused
status              KEPT, RETAKEN (replaced by a later photo) or DELETED
label               the room name
requested, accepted, done     phone clocks: wallMs (calendar), monoMs (steady), boot
requestedUtc        the same moment as readable text
utcOffsetSeconds    the phone's time zone at that moment
driver, commandId   how the photo was taken
fileName, fileUrl   the photo on the camera
otherUrls           extra frames of the same shot
cameraDateTimeZone  the camera's time for the file, as the camera reports it
pipelineCameraTime  the time the pipeline will read from the file name
width, height, cameraBytes
localPath, localBytes, sha256   once copied to the phone
```

Only stops with status KEPT are part of the tour. The others stay in the record so
that it is always possible to see what happened on site.
