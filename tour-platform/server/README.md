# Mantis Tours office server

The program that runs on the office computer. It does four jobs:

1. **Sign-in** for staff and for apartment owners.
2. **Uploads from the field**: the phone app and the upload page send a scan
   here. Large files go up in pieces and carry on after a dropped connection.
3. **Building**: finished uploads wait in a queue and are built into tours
   one at a time.
4. **Hosting**: it shows the tours to visitors, and saves what owners change.

Everything it writes goes into one data folder that you choose.

## What has been run and what has not

Run on Linux, with made-up data (the pipeline's simulator and the sample
apartment):

- 201 automated tests (`python -m pytest tests`), against a real running
  server each time.
- One browser run in Chromium (`python tests/browser/run.py`): an owner signs
  in on a built tour, adds a note, reloads and sees it; a signed-out visitor
  cannot save; two tabs do not overwrite each other; the upload page sends a
  job with one dropped request and one half-uploaded 20 MB file, and the job
  is built; the viewer still works as plain files with no server.

- One full job through the whole chain: the sample apartment (20 files,
  34 MB) uploaded in 4 MB pieces by a script that speaks the phone app's
  API, built in the queue with the 3D model (17 minutes on a 4-core computer
  with no graphics card), then opened from its visitor link in Chromium.

Not run, and to be checked on the real setup:

- **Windows.** The code uses nothing Linux-only, but it has never been started
  on Windows. `start-server.bat` in particular is untested. The one place that
  behaves differently on Windows is swapping a rebuilt tour into place while a
  visitor has one of its files open; the code waits and retries, then falls
  back to copying the new files over the old ones. That path has been run only
  on Linux, in a test that pretends the folder cannot be moved.
- **The phone app on a phone.** Its upload code has been run against this
  server (`app-android`, `RealOfficeServerTest`: a cut upload resumed, a
  changed `job.json` replaced, `sent` answered what was missing, and with a
  scan path the tour was built). The app builds and starts in a test on a computer,
  but has not been run on a phone.
- **Really large files.** The largest upload tested is 48 MB in one request
  and 20 MB in pieces. Files of several GB follow the same code path (bytes go
  straight to disk, memory does not grow), but none has been sent.
- **Reaching it from the internet**, and https. See "Opening it to the
  internet" below.

## Start it

You need Python 3.11 or newer, and the pipeline's requirements installed
(the server runs the pipeline to build tours).

```bash
pip install -r pipeline/requirements.txt -r server/requirements.txt
```

```bash
cd server
```

Make the first staff account. It asks for a password twice:

```bash
python -m mantis_server add-staff --data D:\MantisData --email you@example.com
```

Run the server:

```bash
python -m mantis_server serve --data D:\MantisData --host 0.0.0.0 --port 8080
```

Then open `http://localhost:8080/` on the office computer, or
`http://<the computer's network address>:8080/` from a phone on the same
Wi-Fi. `--host 0.0.0.0` is what lets other devices in; without it only the
office computer itself can open the pages. Windows will ask once whether to
allow Python through the firewall: allow it for private networks.

Stop it with Ctrl+C. A build that was running is started again the next time
the server starts.

`start-server.bat` in this folder runs the same `serve` command with the data
in `MantisData` in your user folder, for a double-click start. It was written
on Linux and has not been run on Windows.

Other commands:

| Command | What it does |
|---|---|
| `python -m mantis_server users --data <folder>` | Lists the accounts |
| `python -m mantis_server set-password --data <folder> --email <email>` | Changes any account's password and signs that person out everywhere |
| `python -m mantis_server serve --help` | All options |

Useful options for `serve`:

| Option | Meaning |
|---|---|
| `--build-args "--no-model"` | Extra words passed to `python -m mantis_tour.build` for every build |
| `--viewer <folder>`, `--pipeline <folder>` | Where the viewer and pipeline are, when not next to `server/` |
| `--ssl-keyfile`, `--ssl-certfile` | Serve over https directly |

## The pages

| Address | Who | What |
|---|---|---|
| `/signin` | Everyone with an account | Sign in |
| `/staff/` | Staff | Jobs: what is uploaded, waiting, building, ready or failed. Build again, stop a build, read the build log, open the tour, copy the visitor link |
| `/staff/upload` | Staff | Upload a scan: choose client and apartment, pick files or a whole folder, watch each file go up |
| `/staff/owners` | Staff | Give an owner a sign-in for a tour, and copy the links and the password to send them |
| `/phone-app` | Staff | Downloads the phone app's installable file. Open it in the phone's browser, sign in, and install. The Jobs page has a button for it when the file is there |
| `/my` | Owners (and staff) | Their tours, and changing their password |
| `/t/<client>/<apartment>/` | Anyone with the link | The tour. No sign-in |
| `/t/<client>/<apartment>/?edit` | The owner | The same tour, asking for the owner's sign-in and then opening the owner tools |

A visitor link is unlisted, not secret: it is not shown anywhere and search
engines are told not to index it, but anyone who has it or guesses the client
and apartment names can open the tour.

### Tour files and caching

A tour is hundreds of picture files. So that a returning visitor does not ask
about each one again, every build of a tour has its own address, and what is at
that address never changes:

| Address | What | The browser |
|---|---|---|
| `/t/<client>/<apartment>/` | The page. `data-tour="b/<build id>/"` on its `<html>` tag says where the files of the live build are | Asks every time |
| `/t/<client>/<apartment>/b/<build id>/<file>` | A file of that build | Keeps it for a year |
| `/t/<client>/<apartment>/b/<build id>/annotations.json` | What the owner has added, always the newest | Asks every time |
| `/t/<client>/<apartment>/tour/<file>` | The same file of whichever build is live. For links made earlier, and for link previews | Asks every time |
| `/viewer/...` | The viewer's scripts and styles | Asks every time |

"Asks every time" costs a short question; the file is sent again only when it
has changed.

- **The build id** is 12 letters and digits worked out from what `tour.json`
  says and when it was written. Nothing is stored, so tours built before this
  existed have one too, and it stays the same after a restart.
- **After a rebuild** the page points at the new id. The build it replaced
  moves to `previous/` and keeps its address, so a visitor who has the page
  open goes on seeing the apartment they started in. Two builds are kept: the
  next rebuild removes the older one. Each tour that has been rebuilt therefore
  takes about twice its size on the disk.
- **An id that is no longer there** answers `410`. A file that is not in the
  build, or a tour that does not exist, answers `404`. Both say `no-store`.
- **Deleting a tour** by hand from `tours/` closes its earlier build as well;
  the leftover folder in `previous/` is removed the next time the server starts
  or the tour is built. To take something out of a tour for good (a photo that
  should not be there), rebuild it and then delete the tour's folder in
  `previous/`. Browsers that have already opened it may keep their copy.
- **A file added to a finished tour by hand** is newer than its `tour.json`.
  Browsers ask about it every time, because it may be changed again.
- Pages, scripts, styles and JSON are sent compressed (gzip). Pictures and
  models are compressed already and are sent as they are.

### What changes in the viewer

When this server serves the viewer it adds
`data-server="/api/tours/<client>/<apartment>/"` to the page's `<html>` tag.
`viewer/src/notes.js` and `viewer/src/editor.js` look for that attribute:

- Notes, place names, measurements and details are read from the server.
- Switching to Owner asks for a sign-in first.
- Each change is saved to the server about half a second after the owner stops
  typing. The bottom of the owner panel says "Saving…", then "Saved. Visitors
  see it now." There is no "Download the file" step.
- If the same tour is changed in another tab or by someone else, the save is
  refused and the owner chooses between seeing the newest version and saving
  theirs over it.
- The Visitor / Owner switch is shown only to a signed-in owner of that tour
  (or to staff). Plain visitors never see it.

Without the attribute (the viewer opened as plain files) none of that code
runs and the viewer behaves as before.

## The data folder

```
<data>/
  jobs/<client>/<apartment>/      what the field uploaded
  tours/<client>/<apartment>/     the built tours; annotations.json here is what the owner saved
  previous/<client>/<apartment>/  the build before the live one, for pages that were opened before the rebuild
  history/<client>/<apartment>/   the last 20 saved versions of each tour's annotations, and saves.log (who, when)
  logs/<client>/<apartment>/      one log file per build
  work/                           scratch space for the build in progress
  app/                            optional: put a newer phone app (.apk) here; the newest file is the one `/phone-app` gives out.
                                  Without it, the file that came with the code is used (app-android/dist)
  mantis.db                       accounts, which owner may change which tour, jobs and the queue (SQLite)
  secret.key                      signs the sessions; made on first run
```

Back up the whole folder. `secret.key` and `mantis.db` must not be shared:
with the key anyone can sign themselves in. If the key is ever lost or
leaked, delete it and restart; everyone signs in again.

To put back an older version of an owner's notes, stop nothing: copy the file
you want from `history/<client>/<apartment>/` over
`tours/<client>/<apartment>/annotations.json`.

A job or tour folder copied into `jobs/` or `tours/` by hand is picked up
the next time the Jobs page is opened. Copy it in a way that keeps the files'
dates (Windows Explorer does, `cp -a` on Linux); otherwise the tour works but
returning visitors ask about its files again.

Do not build straight into a folder under `tours/`, and do not copy a new tour
over an old one there: a page that is open at that moment would get some files
of each. "Build again" on the Jobs page does it safely. Putting a Gaussian
splat into a live tour (`python -m mantis_tour.splat import`) is fine; pages
that were open at the time have to be opened again.

## How it works

- **Passwords** are stored as scrypt hashes (N=32768, r=8, p=1, a new salt
  each). After 5 wrong passwords for one email, or 30 from one address, within
  15 minutes, sign-in is refused until the 15 minutes pass. The count is kept
  in memory and starts again when the server restarts.
- **Sessions** are a signed token, valid 30 days. The browser gets it as an
  HttpOnly cookie; the phone app sends the same token as
  `Authorization: Bearer <token>`. A new password makes every older token of
  that person invalid. A request that changes something and carries the
  cookie is refused if it comes from another website's page.
- **Uploads** are written to disk as they arrive, into `<name>.part`. The
  file gets its real name when the sender marks the last piece as complete,
  or when the job is finished. If a second request arrives for a file while
  an older one is stuck (a phone that changed network), the newer one takes
  over.
- **Names**: client names, apartment names and file paths are checked before
  they touch the disk. Anything with `..`, a slash or backslash inside a name,
  a leading dot, a name Windows reserves (`CON`, `NUL`, ...), control
  characters or a path that would leave the job folder is refused with an
  explanation. Arabic and other non-English names are fine.
- **Builds** run as a separate process, one at a time, oldest first. The
  queue is the `jobs` table, so it is still there after a restart. A build
  writes into `work/` and replaces the live tour only when it has finished,
  so a failed build leaves the old tour as it was, and a rebuild keeps the
  owner's `annotations.json`. The replaced build is kept until the next one
  (see "Tour files and caching"). A build is stopped after 12 hours.
- **Annotations** carry a revision (a short hash of the saved file). A save
  must name the revision it started from. Links typed by owners are made into
  web addresses (`www.example.com` becomes `https://www.example.com`), which
  also disarms `javascript:` links.

## The API

All answers are JSON. An error has the shape `{"detail": "a sentence for the
person"}` and sometimes more fields. Send the token from `/api/login` as
`Authorization: Bearer <token>`.

Client and apartment names in addresses must be percent-encoded (a space is
`%20`), and each folder in a file path separately.

### Sign-in

| Request | Answer |
|---|---|
| `POST /api/login` with `{"email", "password"}` | `200 {"token", "role", "email", "name", "expires_in"}` and the cookie. `401` wrong email or password. `429` too many tries, with a `Retry-After` header in seconds |
| `GET /api/me` | `200 {"email", "name", "role"}`, or `401` |
| `POST /api/logout` | Clears the cookie |
| `POST /api/password` with `{"current", "new"}` | `200` with a fresh `token`; older tokens stop working |
| `GET /api/ping` | `200 {"ok": true, "service": "mantis-tours", "version"}`. No sign-in; lets the app check the address |

`role` is `staff` or `owner`.

### Jobs and uploads (staff only)

| Request | Answer |
|---|---|
| `GET /api/jobs` | `200`, a JSON array of jobs (see below), newest change first |
| `POST /api/jobs` with `{"client", "apartment", "title"?}` | `201` and the job when it is new, `200` and the job when it already exists (capitals are ignored when matching). `400` for a name that cannot be a folder |
| `GET /api/jobs/{client}/{apartment}` | The job, plus `file_list`: `[{"path", "size", "complete"}]` |
| `HEAD /api/jobs/{client}/{apartment}/files/{path}` | `200` with header `Upload-Offset: <bytes already stored>` (`0` if none) and `Upload-Complete: 1` or `0`. A finished file of 64 MB or less also carries `Upload-Sha256`, so the phone can tell that a file it changed is not the one stored here |
| `PUT /api/jobs/{client}/{apartment}/files/{path}?offset=N` | Raw body is the next piece. `200 {"offset": <new size>, "complete": true/false}` when `N` equals the stored size. `409 {"detail", "offset": <stored size>}` (and the `Upload-Offset` header) when it does not; nothing is stored |
| the same, with header `Upload-Complete: 1` | Marks the last piece. With `Upload-Sha256: <hex>` the whole file is checked: on a mismatch the file is removed and the answer is `422 {"detail", "offset": 0}` |
| `DELETE /api/jobs/{client}/{apartment}/files/{path}` | Removes a file, finished or not |
| `POST /api/jobs/{client}/{apartment}/sent` | For the phone: "I have sent what I have". Builds nothing and closes no unfinished upload. Answers the job plus `waiting_for`: a sentence about what is still missing, or null |
| `POST /api/jobs/{client}/{apartment}/finish` | Queues the build and answers with the job. `409` with a sentence when the scan path or the photos are missing |
| `POST /api/jobs/{client}/{apartment}/build` | Build again. Same as `finish` |
| `POST /api/jobs/{client}/{apartment}/cancel` | Takes a waiting job out of the queue, or stops the build that is running |
| `GET /api/jobs/{client}/{apartment}/log` | The latest build log, as text |
| `GET /api/status` | `{"free_bytes", "total_bytes", "building", "queued", "version"}` |

A job:

```json
{
  "client": "Palm Hills", "apartment": "Flat 4", "title": "Garden flat",
  "status": "built",
  "error": null,
  "log": ["Photos: 8, matched by marks", "Tour written to ...", "Done in 12 s. The tour is live."],
  "queue_position": null,
  "files": 13, "bytes": 3215551,
  "created": "2026-12-24T20:50:01Z", "updated": "2026-12-24T21:02:44Z",
  "queued_at": "2026-12-24T21:02:30Z", "started_at": "2026-12-24T21:02:31Z", "finished_at": "2026-12-24T21:02:44Z",
  "tour_url": "/t/Palm%20Hills/Flat%204/"
}
```

- `status` is one of `uploading`, `queued`, `building`, `built`, `failed`.
- `log` is the last lines of the latest build log (empty before the first build).
- `error` is a sentence when `status` is `failed`.
- `tour_url` is the visitor link, without the server's address, once a tour exists.

Details worth knowing when writing a client:

- Other upload errors: `400` bad path or offset, `404` no such job, `409` with
  no `offset` field when the job is queued or building (its files cannot
  change then), `413` file too large (64 GB), `507` the office disk is nearly
  full.
- `Upload-Complete` is optional. Files never marked complete are closed when
  the job is finished.
- A `PUT` at offset 0 for a file that is already complete answers `409` with
  the file's full size: compare it with the local size to know the file is
  there. To replace a file, `DELETE` it first.
- An empty `PUT` with `Upload-Complete: 1` at the final offset is allowed, to
  close a file after its last piece.
- Adding or removing files on a job that was built sets its status back to
  `uploading` until it is finished again. The existing tour stays live.

### Tours and owners

| Request | Who | Answer |
|---|---|---|
| `GET /api/tours` | Signed in | Staff get every tour, an owner gets theirs: `[{"client", "apartment", "title", "photos", "built", "url", "edit_url", "cover_url"}]` |
| `GET /api/tours/{client}/{apartment}/annotations` | Anyone | `{"revision", "annotations", "canEdit", "user"}`. `annotations` is `null` when the tour has none |
| `PUT /api/tours/{client}/{apartment}/annotations` with `{"revision", "annotations"}` | The tour's owner, or staff | `200 {"revision": <new>}`. `409 {"detail", "revision", "annotations"}` with the newer copy when `revision` is not the current one. `401` not signed in, `403` not this tour's owner, `422` not a notes file |
| `GET /api/owners` | Staff | The owner accounts and their tours |
| `POST /api/owners` with `{"email", "client", "apartment", "name"?}` | Staff | Makes the account if needed and gives it the tour. `{"created", "password", "visitor_url", "owner_url", "owner"}`; `password` is shown this once and is `null` when the account already existed |
| `POST /api/owners/{id}/password` | Staff | A new password for that owner |
| `DELETE /api/owners/{id}/tours/{client}/{apartment}` | Staff | Takes one tour away from the owner |
| `DELETE /api/owners/{id}` | Staff | Removes the account |

## Opening it to the internet

On the office network the server speaks plain http. That is acceptable inside
the office and nowhere else: over plain http a password can be read by anyone
on the same network path. Before owners or visitors use it from outside:

- Put it behind https. Either give `serve` a certificate (`--ssl-keyfile`,
  `--ssl-certfile`), or run it behind a tunnel or reverse proxy that provides
  https and forwards to `http://127.0.0.1:8080`. When a proxy on the same
  computer forwards the visitor's address and `X-Forwarded-Proto: https`, the
  session cookie is marked Secure by itself.
- None of this has been set up or tested here.

## Tests

```bash
cd server
```

```bash
python -m pytest tests -q
```

```bash
python tests/browser/run.py
```

The browser run needs Node with Playwright and its Chromium. Add
`--tour <a built tour folder>` to show a full tour instead of the small one
it builds, and `--keep` to keep the screenshots.

## Not built

- Deleting a job or a tour from the pages. Delete its folders in `jobs/` and
  `tours/` by hand; once both are gone it leaves the Jobs list.
- Staff accounts from the pages. They are made on the command line.
- Email. The server never sends any: staff copy the owner's links and
  password from the Owners page and send them themselves.
- "Forgot my password". Staff make a new one on the Owners page.
- A public list of tours. `viewer/tours.html` and `index.json` are not used
  by the server; the Jobs page is the list, and it needs a sign-in.
- Running as a Windows service, and starting with the computer.
