# Talking to the camera

The app controls the camera over the camera's own Wi-Fi with Insta360's published
HTTP interface ("OSC", Open Spherical Camera). It does **not** use Insta360's native
Camera SDK, which has to be applied for.

Everything here comes from Insta360's own pages. Where the pages are silent, this file
says so. Nothing in this file has been tried on a real camera yet.

## Pages read

| Page | Read at |
|---|---|
| OSC guide (supported cameras, address, headers) | <https://github.com/Insta360Develop/Insta360-Developer_Docs/blob/main/docs/en/sdk/x-ace-go/osc/guide.md> at commit `42ec998` (25 Nov 2026) |
| OSC API reference (every request and answer) | <https://github.com/Insta360Develop/Insta360-Developer_Docs/blob/main/docs/en/sdk/x-ace-go/osc/api.md>, same commit |
| The same documentation as a website | <https://insta360develop.github.io/Insta360-Developer_Docs/> |
| Older copy of the API reference | <https://github.com/Insta360Develop/Insta360_OSC> at commit `1ab1e40` (13 Jul 2026). Its README says the repository is no longer maintained. |
| The underlying standard | <https://developers.google.com/streetview/open-spherical-camera> |

## Which cameras

The current guide lists, word for word: **"ONE X, ONE X2, ONE R, ONE RS, X3, X4, X4 Air, X5, X6."**

The older repository lists "ONE X, ONE X2, ONE R, ONE RS, X3, X4, X5" (no X6).

So the X5 and the X6 are both named by Insta360 as supported. **That is a statement in
their documentation, not something tested here.** The same documentation's change log
for the native SDK mentions a fix for "no URL was returned after shooting ended on X6",
so the app does not rely on the camera returning the photo's address: if the answer has
none, it takes the newest file on the card that was not there before the shot
(`OscCamera.takePhoto`). The first-day checklist in the README says what to try.

## The facts the app relies on

* The camera's address on its own Wi-Fi is `http://192.168.42.1` (changeable in the
  app's Settings).
* Every request carries `Content-Type: application/json;charset=utf-8`,
  `Accept: application/json` and `X-XSRF-Protected: 1`.
* Insta360 recommends sending the next command only after the previous answer has
  arrived, and asking `/osc/info` at most once a second. The app sends one request at a
  time and never repeats a command by itself (a repeated `takePicture` would be a second
  photo).

| What the app does | Request |
|---|---|
| Is this a camera, which model | `GET /osc/info` |
| Battery, memory card | `POST /osc/state` (`batteryLevel` 0..1, `_cardState`: `pass`, `noCard`, `noSpace`, `invalidFormat`, `writeProtect`, `otherError`) |
| Free space, battery detail, clock | `camera.getOptions` with `remainingSpace`, `totalSpace`, `_batteryCapacity`, `_dateTime`, `_sysTimestamp` |
| Photo mode, HDR, stitching in the camera | `camera.setOptions` with `captureMode: "image"`, `hdr: "off"/"hdr"`, `photoStitching: "ondevice"/"none"` |
| Take a photo | `camera.takePicture`, then `POST /osc/commands/status` with the returned `id` about once a second until `state` is `done` |
| List photos (name, size, time, small preview) | `camera.listFiles` (`maxThumbSize: 100`) |
| Copy a photo to the phone | `GET` of the photo's `fileUrl`, with `Range` to continue a broken copy |
| Remove photos | `camera.delete` |

What the documentation says about the answers the app handles specially:

* `takePicture` can fail with `unactivated` (the camera has never been activated in the
  Insta360 app) and with `disabledCommand` (the camera is asleep or in video mode). For
  the second the documentation says to set the options and try again; the app does that
  once.
* The answer to a finished `takePicture` has `fileUrl`, and for HDR without in-camera
  stitching a group of three files (`_fileGroup`). The app keeps the first as the photo
  and copies the others into the job's `extra/` folder.
* `photoStitching` is to be sent only when the camera lists it in
  `photoStitchingSupport`. The app asks first. When the camera does not stitch by itself
  the files are `.insp`, not `.jpg`: the app stores them in `photos_raw/` and tells the
  operator that the office has to stitch them.
* HDR is switched on only when the camera also stitches the result itself, because the
  office pipeline wants one finished picture per stop.

## What the documentation does not say

1. **Setting the camera's clock.** `_dateTime` appears only in `getOptions` examples.
   The app has a careful attempt (`trySetClock`: it sets, reads back, and believes the
   result only if the clock really moved) but does not use it in normal work. The app
   never needs the camera's clock to be right: see `clocks.md`. (The native Android SDK
   does document a `setLocalTime` call, in `docs/en/sdk/x-ace-go/android/camera-api.md`
   of the same repository; that is one thing a native implementation could add.)
2. **Whether the camera's clock is local time or UTC**, and whether file names follow
   it. The app records what the camera reports and lets the office work it out.
3. **How long a photo takes** on an X5/X6 at full resolution, with and without HDR. The
   app waits up to two minutes.
4. **Whether the camera's own self-timer (`exposureDelay`) applies to `takePicture`.**
   The app sets it to 0 and counts down itself, so that the recorded time is the time
   of the photo.
5. **The Wi-Fi password and whether it can be read without Bluetooth.** The
   documentation of the native SDK says it is shown in the camera's settings. The app
   never needs it unless the operator uses "Join the camera's Wi-Fi from here".

## Changing how the camera is talked to

All camera code sits behind one small interface, `TourCamera`
(`core/src/main/kotlin/com/mantistours/field/core/camera/TourCamera.kt`): connect,
status, prepare, take a photo, list, download, delete, read clock.

* `OscCamera` is the HTTP implementation described above.
* `DemoCamera` is a pretend camera for learning the app ("Practise without a camera").

When the native SDK arrives, write a third class that implements `TourCamera` in the
`app` module and create it in `CameraLink.openReal`. Capture, files and upload do not
change, and neither do the records the app writes (`driver` in `capture.json` says
which one took each photo).
