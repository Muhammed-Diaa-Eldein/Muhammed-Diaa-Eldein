# Mantis Field: the phone app for capturing a tour

The app the person on site uses. It takes the 360 photos through the camera's Wi-Fi,
writes down exactly when and in which order each was taken, collects the photos and
the scanner's files, and sends the job to the office under the client's and the
apartment's name.

Android 8.0 or newer. English and Arabic (right-to-left), dark, large buttons for one
hand outdoors, in the colours of the web viewer.

## Where this stands

| | |
|---|---|
| `core` module (camera control, records, upload) | Built and tested here: **109 tests, 0 failed, 0 skipped**, plus 2 that run the upload code against the real office server (`tour-platform/server`) when one is named, which also pass. Also checked that it uses nothing missing on Android 8.0. |
| `app` module (the screens, Android glue) | **Builds and starts.** The installable file is in `dist/` (11.5 MB, Android 8.0 and newer, English and Arabic). A test starts the real app on a computer and walks through a whole job with the practice camera in both languages; pictures of its screens are in `../screenshots/`. It has **not been installed on a phone** and has not met a real camera. |
| Real camera, real scanner | **Nothing has been tried on real hardware.** See "First day with the real camera". |
| Real office server | The upload code (`core`) was run against it: a cut upload resumed, a changed `job.json` replaced, the office said what it still needed, and with a scan path it built the tour. The app itself, on a phone, has not been run against it. |

## Install without building

`dist/mantis-field-0.1.0-debug.apk` is ready to install. Download it on the phone (or
copy it over), open it, and allow "install unknown apps" when Android asks. It is a test
build: Android will say it is from an unknown developer, and Play Protect may ask before
installing. If you later install a build made on another computer, remove this one first
(the two are signed with different test keys, and Android refuses to replace one with the
other).

The office server also hands this file out: staff open `<office address>/phone-app` in
the phone's browser, sign in, and the download starts. To give out a newer build, put its
`.apk` in the server's data folder under `app/`.

## Build and install

You need Android Studio (any recent version) and an internet connection for the first
build.

1. In Android Studio choose **Open** and pick this folder, `tour-platform/app-android`.
   Let it finish "Gradle sync". If it offers to install "Android SDK Platform 36",
   accept.
2. Plug in a phone with USB debugging on and press **Run**, or build the installable
   file with this one command in Android Studio's Terminal tab:

   ```
   ./gradlew :app:assembleDebug
   ```

   (on Windows: `gradlew.bat :app:assembleDebug`). The file is then at
   `app/build/outputs/apk/debug/app-debug.apk`. Copy it to a phone and open it, or
   `adb install -r app/build/outputs/apk/debug/app-debug.apk`.

All library versions are in one file, `gradle/libs.versions.toml`.

To build and test only the shared logic, on any machine with Java 17 or newer and no
Android tools:

```
./gradlew -p core test
```

Some of those tests hand files to the real office pipeline (`../pipeline`) through
`python3`; they are reported as skipped when Python or numpy is missing.

`python3 tools/check_app.py` checks the texts and resources of the `app` module
(English and Arabic complete and matching, every referenced text and picture exists).

## Using it

1. **Sign in** to the office once (address, e-mail, password). The phone remembers the
   sign-in, not the password. Photos can be taken without signing in.
2. **New job**: client and apartment, written the way the office files them.
3. **Photos**
   * Turn the camera on, join its Wi-Fi on the phone, tap *Connect to camera*. The
     camera's Wi-Fi has no internet; that is normal and the app says so. On Android 10
     and newer the app can also ask the phone to join the camera's Wi-Fi itself.
   * Tap *I pressed Start on the scanner* at the moment you start the scan.
   * At each stop: put the tripod down, tap *Take photo*, step out of view during the
     countdown. Each stop shows its number, time and a small preview. Tap a stop to
     give it a room name. *Retake last* replaces the last photo; the bin removes it.
   * Battery and free space of the camera are shown at the top.
4. **Files**: *Copy photos from the camera* brings them onto the phone. *Add files*
   opens the phone's file picker for the scanner's exported files, if they are on the
   phone.
5. **Send**: switch the camera off if you like. Sending uses mobile data or a Wi-Fi
   with internet, goes on with the screen off, and continues by itself after a dropped
   connection, from the byte where it stopped.

*Practise without a camera* runs all of this with a pretend camera, for learning.

### The two networks

While photos are taken the phone is on the camera's Wi-Fi, which has no internet. The
app ties each request to the network that can answer it: camera requests to that
Wi-Fi, office requests to whichever network the office actually answers on (Wi-Fi with
internet first, then mobile data). It changes no setting of the phone.

## The camera interface

The app uses Insta360's published HTTP interface (OSC), not the native SDK.

* Documentation read: the OSC guide and API reference in
  <https://github.com/Insta360Develop/Insta360-Developer_Docs> (`docs/en/sdk/x-ace-go/osc/`,
  commit `42ec998`, 25 Nov 2026; website
  <https://insta360develop.github.io/Insta360-Developer_Docs/>), and the older
  <https://github.com/Insta360Develop/Insta360_OSC> (commit `1ab1e40`, marked as no
  longer maintained).
* Cameras the current guide names as supported: **ONE X, ONE X2, ONE R, ONE RS, X3, X4,
  X4 Air, X5, X6**. The older page stops at X5. So the X6 is named by Insta360, but
  **X6 (and X5) support is unverified here**: no camera was available.
* Address `http://192.168.42.1`; take a photo with `camera.takePicture` and ask
  `/osc/commands/status` until done; list with `camera.listFiles`; copy with a plain
  download; options with `camera.getOptions` / `camera.setOptions`.
* The documentation shows how to read the camera's clock but not how to set it. The app
  does not need to set it.

Details, and how to put the native SDK behind the same interface later:
[docs/camera-osc.md](docs/camera-osc.md).

## What was checked

**Run here, with results** (`./gradlew -p core clean build`: 109 tests passed):

* *Camera* (34 tests, against a pretend camera that follows Insta360's pages): the
  required headers; take a photo and ask until done; the three recorded moments; one
  retry when the camera is in the wrong mode; never sending "take a photo" twice; lost
  answers; a camera that never finishes; a camera that returns no file address (the X6
  note); HDR groups; settings the camera does not offer; list with previews; download,
  download continued after a cut, delete; reading the clock.
* *Upload* (35 tests, against a pretend office server that follows the agreed
  interface): sign-in; pieces with the checksum on the last one only; Arabic names;
  connection dropped in the middle of a piece; answer lost; app stopped and started
  again; wrong offset (`409`) with the size in each possible place; server busy; server
  gone; sign-in expired; piece too large; damaged piece sent again; checksum refused;
  a different file of the same name; cancel; a 320 MB file sent from a process allowed
  only 96 MB of memory.
* *A whole job* (24 tests): stops, retake, remove, room names into `job.json`, copying
  photos, unstitched photos, the record surviving a restart, sending in the right
  order, sending again sends nothing, a half-sent job continues, a corrected room name
  is sent again.
* *Agreement with the office pipeline* (10 tests that run the real
  `pipeline/mantis_tour/photos.py`): file-name times read the same way; `marks.txt`
  read the same way; on a synthetic morning with seven stops the pipeline puts every
  photo on the right stop by time, by order, and by marks in both time bases; marks in
  the wrong time base are refused instead of mismatched; room names arrive.
* *Small rules* (6 tests): folder-safe names (Arabic kept), the camera's time formats,
  numbers in files staying Western digits when the phone is set to Arabic, intervals
  surviving a jump of the phone's clock.
* The `core` module uses no Java call that Android 8.0 lacks (checked by the build, and
  the check itself was tried with a deliberate mistake).

**The `app` module builds and starts.** The real Android build (Android Gradle plugin
8.11.1, compile SDK 36, the real AndroidX and Compose libraries) compiled it and packaged
the installable file without an error or a compiler warning. Android's own checker (lint)
reports 0 errors and 30 style notes.

`./gradlew :app:testDebugUnitTest` then starts the real app on the computer, on a copy of
Android 15 that runs without a phone (Robolectric), once in English and once in Arabic.
It skips sign-in, makes a job, connects the practice camera, notes the scanner start,
takes three photos through the countdown, opens the Files and Send tabs, goes back to
the list, and opens Settings and the clock card. It checks that the capture record holds
three photos and saves a picture of each of the 11 screens (`app/build/screens/`; the
ones in `../screenshots/app-*.jpg` come from there). Arabic is laid out right to left.

This shows the app starts, every screen draws, and the taps lead where they should. It
does **not** show how the app behaves on a real phone: touch, the keyboard, permissions,
Wi-Fi, notifications, the file picker and the background upload were not exercised.

**Not checked at all:**

* installing and running the app on a phone;
* the camera: nothing was sent to a real X5 or X6;
* the scanner: no real export was seen, so the time base of its path file is unknown;
* the app on a phone against the office server. The upload code itself was run against the
  real server (see `RealOfficeServerTest`), the screens and the background job were not.
* joining the camera's Wi-Fi from inside the app, and the behaviour of different phone
  brands when a Wi-Fi has no internet;
* uploads in the background over hours (Android limits such jobs; from Android 15 to
  six hours a day, after which it continues the next time it is allowed or the app is
  opened).

## First day with the real camera

About half an hour, with the camera, the phone and a computer.

1. Build and install the app. Go through *Practise without a camera* once to see that
   every screen opens, in English and in Arabic.
2. Camera on, phone on the camera's Wi-Fi, *Connect to camera*. Expected: the model
   name, battery and free space. If the phone drops the Wi-Fi because it has no
   internet, choose "stay connected" when the phone asks.
3. Take three photos. For each, check: one photo on the camera (not two), a preview in
   the list, and that the time shown is the time you tapped. Note how many seconds a
   photo takes.
4. Look at the notes under the camera's name. "Not joining its two lenses" means the
   camera delivers `.insp` files; then stitching has to be set up at the office, or
   the camera's own setting changed.
5. *Files*, *Copy photos from the camera*: three files arrive in `photos/`. Open one on
   a computer: it must be a full 360 picture, twice as wide as high.
6. Switch HDR on in Settings, connect again, take one photo, copy it. Still one
   finished picture?
7. Open `capture.json` from the job folder and compare `fileName` with
   `requestedUtc`: is the camera's clock local time or UTC, and how far off?
8. With the scanner: the short check in [docs/clocks.md](docs/clocks.md) (what the first
   column of the path file looks like).
9. Send the job to the office server and compare checksums of one photo on both ends.
   Pull the phone off the network in the middle once and see that it continues.

## What is where

```
core/                      plain Kotlin, no Android; all tests are here
  camera/                  TourCamera (the interface), OscCamera (HTTP), DemoCamera (practice)
  capture/                 CaptureSession: stops, retake, copy photos
  job/                     the job folder: capture.json, job.json, marks.txt, names
  upload/                  OfficeApi, ResumableUploader, JobUploader
  time/                    the phone's clocks, the camera's time formats
app/                       the Android app
  platform/                Android clock, settings, networks, picked files, language
  state/                   view models, the link to the camera
  work/                    the upload job that runs with the screen off
  ui/                      theme and screens (Jetpack Compose)
docs/                      camera-osc.md, clocks.md, job-folder.md, server-contract.md
tools/check_app.py         checks texts and resources without Android tools
gradle/libs.versions.toml  every library version, in one place
```

## Decisions worth knowing

* **`marks.txt` is not written unless the office switches it on.** The pipeline expects
  marks on the scanner's clock, which the phone cannot read, and it prefers marks over
  everything else. The default therefore relies on matching by time, which is tested
  here against the pipeline. Reasons and the one-time check: [docs/clocks.md](docs/clocks.md).
* **The password is not stored**, only the sign-in token, locked with a key kept in the
  phone's key store.
* **Scanner files are sent from where they are**, not copied into the app first.
* **The app allows plain `http`**, because the camera speaks nothing else. For the
  office it uses `https` unless the address is a bare number on the local network, and
  it warns when an `http` address is typed.
