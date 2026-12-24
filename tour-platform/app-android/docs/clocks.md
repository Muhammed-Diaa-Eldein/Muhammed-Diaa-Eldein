# Clocks, and how a photo finds its stop

To put a photo at the right place the office needs to know at which scanner stop it
was taken. The pipeline (`pipeline/mantis_tour/photos.py`) can do that in three ways:
by marks (`marks.txt`), by time (the time in the photo's file name), or by order.

Three clocks are involved and none of them agrees with another:

| Clock | Who reads it | Notes |
|---|---|---|
| The phone | the app | Two clocks really: the calendar clock (can jump when the network corrects it) and a steady clock that only counts up. |
| The camera | the camera, for file names | Set by hand or by the Insta360 app. Local time or UTC, depending on how it was set. Whole seconds. |
| The scanner | the scanner, for its path file | Unknown until a real export is seen: it may count from the start of the scan or use calendar time. |

## What the app records for every photo

In `capture.json`, for each stop:

* `requested`: both phone clocks at the moment the app sent "take a photo";
* `accepted`: both phone clocks when the camera answered "started";
* `done`: both phone clocks when the camera answered "finished";
* `fileName`: the camera's own name for the photo, which contains the camera's time
  (`IMG_20261224_101500_00_001.jpg`), and `pipelineCameraTime`: that time as the pipeline
  will read it;
* `cameraDateTimeZone`: the time the camera reports for the file, with its time zone
  when the camera gives one;
* `id` and the order in the list: the order the photos were taken in.

For the job as a whole:

* `scanStart`: both phone clocks at the moment the operator tapped "I pressed Start on
  the scanner";
* `clockChecks`: the camera's clock read next to the phone's, at connect time;
* `hints.cameraMinusPhone`: how far the camera's clock (read the way the pipeline reads
  file names) is ahead of the phone's;
* `hints.clockOffsetIfScanStartsAtZero`: the number to give the pipeline as
  `--clock-offset` **if** the scanner's path counts seconds from the start of the scan;
* `hints.phoneRestarted`: true when the phone was restarted during the job, in which
  case intervals fall back to the calendar clock.

Intervals are always measured with the steady clock, so a phone that corrects its
calendar clock in the middle of a job does no harm (there is a test for exactly that).

## What works today without any setting

**By time.** The pipeline reads the camera's time from each file name and works out by
itself how far the camera's clock is from the scanner's (it slides the photo times
along the stops until they fit). This needs nothing from the phone and is what the
app's default produces. It is tested here against the real pipeline code with a
synthetic morning: seven stops, one of them without a photo.

**By order** works when there is exactly one photo per stop. The app helps with that:
"Retake" replaces the last photo instead of adding one, and a removed stop is left out
of the tour.

## marks.txt is off by default: why

The pipeline expects the numbers in `marks.txt` to be on the **scanner's** clock. The
phone cannot read that clock. And the pipeline prefers marks over everything else: as
soon as a `marks.txt` is in the job folder, it is used. A `marks.txt` in the wrong time
base makes the build stop with an error (tested: "marks in the wrong time base are
refused loudly"), or, in an unlucky case, could match photos to the wrong stops.

So the app writes no `marks.txt` unless the office switches it on (Settings, "For the
office"), and offers two kinds:

* **Counted from the scanner start**: seconds between the "I pressed Start" tap and
  each photo. Right when the scanner's path starts at 0 at the moment Start is pressed.
  A tap that is a second late does not matter (the pipeline allows one second each side
  of a stop, and stops last several seconds).
* **On the phone's clock**: seconds since 1970. Right when the scanner stamps calendar
  time and its clock agrees with the phone's.

The setting is copied into a job when the job is created.

## The one-time check with the real scanner

1. Do a short scan with three stops and a photo at each, tapping "I pressed Start".
2. Export the scan and open the path file. Look at the first column of the first line:
   * a small number (0, or a few seconds): the path counts from the start of the scan.
     "Counted from the scanner start" can be used, and `clockOffsetIfScanStartsAtZero`
     is meaningful.
   * a number around 1.8 billion: calendar time. "On the phone's clock" can be used if
     the scanner's clock is set from the same source as the phone's.
   * anything else (for example seconds since the scanner was switched on): leave marks
     off and use matching by time.
3. Build the tour by time and check that each photo sits where it was taken. If it
   does, nothing else is needed.

## A better way, for later

The pipeline could read `capture.json` directly: it has a precise phone time for every
photo (better than the camera's whole seconds) and the order. With the scanner-start
tap that gives marks in scanner time with no guessing about the camera's clock. This
needs a small addition to the pipeline, which is outside this app.
