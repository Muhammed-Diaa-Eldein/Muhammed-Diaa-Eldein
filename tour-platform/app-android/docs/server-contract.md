# The office server, as the app uses it

The app follows the agreed interface exactly. This file lists it, then says what the
app does at each point where the agreement leaves room, and what it would like the
server to do. The fake server used in the tests
(`core/src/test/.../fakes/FakeOfficeServer.kt`) can be switched between the possible
behaviours, and the upload passes with each of them.

## The agreed interface

| | |
|---|---|
| `POST /api/login` with `{"email","password"}` | answers `{"token","role"}`; every later request carries `Authorization: Bearer <token>` |
| `GET /api/jobs` | the jobs |
| `POST /api/jobs` with `{"client","apartment","title"?}` | makes a job |
| `HEAD /api/jobs/{client}/{apartment}/files/{path}` | header `Upload-Offset: <bytes stored>` |
| `PUT /api/jobs/{client}/{apartment}/files/{path}?offset=N` | raw body = the next piece; `409` with the current size when `N` is wrong; the last piece carries `Upload-Complete: 1` and `Upload-Sha256` |
| `DELETE /api/jobs/{client}/{apartment}/files/{path}` | removes a file, so a changed one can be sent |
| `POST /api/jobs/{client}/{apartment}/sent` | the phone has sent what it has; nothing is built |
| `POST /api/jobs/{client}/{apartment}/finish` | every file is there: build the tour |

`{client}`, `{apartment}` and each part of `{path}` are percent-encoded UTF-8 (Arabic
names are common). `{path}` keeps its slashes: `photos/IMG_...jpg`.

## How the app uploads a file

1. `HEAD` to learn how much the office already has.
2. `PUT` pieces of 4 MB from that byte on. A file is read piece by piece and never held
   in memory (tested with a 320 MB file in a 96 MB process).
3. The last piece carries `Upload-Complete: 1` and `Upload-Sha256` (hex SHA-256 of the
   whole file). For a file the office already has completely in size but has not been
   told is complete, the app sends an empty last piece.
4. After any failure it asks again where the office is (`HEAD`) and continues from
   there. On `409` the office's number wins. Waiting between tries: 1, 2, 5, 10, 20,
   30 seconds; after six failures in a row with nothing getting through it stops and
   lets Android start it again later.
5. Each finished file is noted on the phone (`phone.json`), so a later run does not
   even ask about it unless the file changed.

Order: `job.json`, `capture.json`, `marks.txt` (if any), small scanner files, the
photos, then the large files, the point cloud last. Then `sent`, or `finish` when the
scan path was among the files.

## What the office server really answers

These were open points while the app and the server were written apart. They are settled
now, and `RealOfficeServerTest` runs the phone's upload code against the real server
(`tour-platform/server`) to keep it so. The app still tolerates the other variants, which
the pretend server in the tests can be switched to.

| Point | The server | The app |
|---|---|---|
| Wrong `offset` | `409`, with the size it holds in the `Upload-Offset` header and as `offset` in the JSON body | Continues from that size. |
| `HEAD` for a file it has never seen | `200`, `Upload-Offset: 0`, `Upload-Complete: 0` | Starts at 0. |
| `HEAD` for a finished file | `Upload-Complete: 1`, and `Upload-Sha256` when the file is 64 MB or smaller | Compares the checksum with its own file; without one it trusts size + "complete". |
| Checksum of the last piece does not match | `422`; the stored bytes are removed, so `HEAD` says 0 | Sends the file again from the start, twice at most. |
| A finished file that changed on the phone (`job.json` after a room was renamed) | Never overwritten in place: `PUT ?offset=0` gets `409`. `DELETE .../files/{path}` removes it. | Sees another size or checksum, sends `DELETE`, then the file from 0. |
| Largest piece | Any size up to the server's file limit | 4 MB; halves on `413`. |
| `POST /api/jobs` for a job that exists | `200` with the job | Goes on. |
| `GET /api/jobs` | A plain list; each job has `client`, `apartment`, `title`, `status` | Reads that. |
| The phone has sent what it has | `POST .../sent`: builds nothing, closes no unfinished upload, answers the job plus `waiting_for` (a sentence, or null) | Called after sending when the scan path was **not** among the files. |
| Everything is there | `POST .../finish`: queues the build; `409` with a sentence when the scan path or the photos are missing | Called only when the scan path went up from the phone. |
| Files for a job that is queued or being built | `409` with a sentence and no size | Stops and shows the office's sentence. |
| Sign-in lifetime | Signed token; `401` when it is no longer valid | Stops, asks to sign in again, then continues where it stopped. |

Why two calls: the scanner's files usually reach the office later, from a computer. If the
phone's "I am done" started the build, a point cloud still being uploaded from that
computer would be cut short.

## Networks

While taking photos the phone is on the camera's Wi-Fi, which has no internet. Uploads
therefore never use "the current network": the app looks at every network the phone
has, asks the office a small question on each, and ties the upload to the first one
that answers, preferring Wi-Fi with internet over mobile data. "Wait for Wi-Fi" keeps
it off networks that cost money. An address typed as a bare number such as
`192.168.1.20:8000` is taken as a computer in the office and spoken to with `http`;
anything else gets `https`.
