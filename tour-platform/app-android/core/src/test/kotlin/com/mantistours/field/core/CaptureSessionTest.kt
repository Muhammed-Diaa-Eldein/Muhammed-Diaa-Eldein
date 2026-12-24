package com.mantistours.field.core

import com.mantistours.field.core.camera.CameraException
import com.mantistours.field.core.camera.DemoCamera
import com.mantistours.field.core.camera.StillSettings
import com.mantistours.field.core.camera.osc.OscCamera
import com.mantistours.field.core.capture.CaptureSession
import com.mantistours.field.core.fakes.FakeOscCamera
import com.mantistours.field.core.fakes.ManualClock
import com.mantistours.field.core.job.CaptureLog
import com.mantistours.field.core.job.JobFolder
import com.mantistours.field.core.job.JobStore
import com.mantistours.field.core.job.StopStatus
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.time.LocalDateTime
import java.time.ZoneId

class CaptureSessionTest {
    @TempDir
    lateinit var dir: File
    private val fake = FakeOscCamera()
    private val http = OkHttpClient()
    private val clock = ManualClock()
    private val cairo = ZoneId.of("Africa/Cairo")

    @AfterEach
    fun stop() {
        fake.close()
        http.dispatcher.executorService.shutdown()
        http.connectionPool.evictAll()
    }

    private fun job(): JobFolder = JobStore(File(dir, "jobs")).create("Nile Homes", "Tower B - 12", "Sample flat", clock, "test 1.0", "Test phone")

    private fun oscSession(job: JobFolder = job()): CaptureSession {
        // The fake camera's clock follows the test clock, 37 seconds ahead and in Cairo local time.
        fake.cameraClock = { LocalDateTime.ofInstant(java.time.Instant.ofEpochMilli(clock.wallMillis() + 37_000), cairo) }
        return CaptureSession(job, OscCamera(fake.baseUrl, http, clock), clock) { cairo }
    }

    @Test
    fun `connecting notes the camera its settings and the clock difference in the job`() {
        val session = oscSession()
        val connected = session.connect(StillSettings())
        assertEquals("Insta360 X5", connected.identity.model)
        assertEquals(83, connected.status.batteryPercent)

        val log = JobFolder.open(session.job.dir).log
        assertEquals("osc", log.camera!!.driver)
        assertEquals("Insta360 X5", log.camera!!.model)
        assertEquals("image", log.camera!!.captureMode)
        assertEquals("ondevice", log.camera!!.stitching)

        val check = log.clockChecks.single()
        // 37 s ahead plus the Cairo offset (the camera's digits are read as UTC, as the pipeline does).
        val cairoOffset = cairo.rules.getOffset(java.time.Instant.ofEpochMilli(clock.wallMillis())).totalSeconds
        assertEquals(37.0 + cairoOffset, check.cameraMinusPhone!!, 1.01)
        assertTrue(check.uncertainty!! >= 0.5)
        assertEquals(check.cameraMinusPhone, log.hints.cameraMinusPhone)
    }

    @Test
    fun `each stop records the three moments the camera file and its order`() {
        val session = oscSession()
        session.connect(StillSettings())
        clock.advance(60_000)
        val first = session.takeStop("Kitchen")
        clock.advance(45_000)
        val second = session.takeStop()

        assertEquals(1, first.id)
        assertEquals(2, second.id)
        assertEquals("Kitchen", first.label)
        assertEquals("", second.label)
        assertEquals(first.requested.wallMs + 2000 + 45_000, second.requested.wallMs)   // 2 polls, then the walk
        assertTrue(first.requested.monoMs <= first.accepted.monoMs && first.accepted.monoMs <= first.done.monoMs)
        assertEquals(java.time.Instant.ofEpochMilli(first.requested.wallMs).toString(), first.requestedUtc)
        assertEquals(cairo.rules.getOffset(java.time.Instant.ofEpochMilli(first.requested.wallMs)).totalSeconds, first.utcOffsetSeconds)

        // The file name comes from the camera's own clock, and the pipeline's number is read from it.
        assertTrue(first.fileName.matches(Regex("""IMG_\d{8}_\d{6}_00_001\.jpg""")), first.fileName)
        assertNotNull(first.pipelineCameraTime)
        assertEquals(47.0, second.pipelineCameraTime!! - first.pipelineCameraTime!!, 1.0)

        // Filled in from the camera's file list right after the shot.
        assertEquals(300_000L, first.cameraBytes)
        assertEquals(6080, first.width)
        assertTrue(first.cameraDateTimeZone!!.endsWith("+02:00"))
        assertArrayEquals(fake.thumbnail, session.job.file(first.thumb!!).readBytes())

        val reread = JobFolder.open(session.job.dir).log
        assertEquals(listOf(1, 2), reread.keptStops().map { it.id })
        assertEquals(3, reread.nextStopId)
        assertEquals(2, reread.hints.photos)
    }

    @Test
    fun `the stop is saved even when the preview cannot be fetched`() {
        val session = oscSession()
        session.connect(StillSettings())
        fake.unknownOptions += "nothing"
        fake.thumbnail = ByteArray(0)
        val stop = session.takeStop("Hall")
        assertNull(stop.thumb)
        assertEquals(1, JobFolder.open(session.job.dir).log.keptStops().size)
    }

    @Test
    fun `a failed photo adds no stop`() {
        val session = oscSession()
        session.connect(StillSettings())
        fake.failTakeAlways = "unactivated"
        assertThrows(CameraException::class.java) { session.takeStop("Hall") }
        assertTrue(session.job.log.stops.isEmpty())
        assertEquals(1, session.job.log.nextStopId)
    }

    @Test
    fun `retake replaces the stop keeps its room name and leaves a trace`() {
        val session = oscSession()
        session.connect(StillSettings())
        val first = session.takeStop("Living room")
        clock.advance(10_000)
        val again = session.takeStop(replaces = first.id)

        val log = session.job.log
        assertEquals(listOf(StopStatus.RETAKEN, StopStatus.KEPT), log.stops.map { it.status })
        assertEquals("Living room", again.label)
        assertEquals(listOf(again.id), log.keptStops().map { it.id })
        // job.json names the new photo only.
        val labels = Json.parseToJsonElement(session.job.jobFile.readText()).jsonObject["labels"]!!.jsonObject
        assertEquals(setOf(again.fileName), labels.keys)
    }

    @Test
    fun `delete takes the stop out of the tour but not out of the record`() {
        val session = oscSession()
        session.connect(StillSettings())
        val a = session.takeStop("A")
        clock.advance(10_000)
        val b = session.takeStop("B")
        session.deleteStop(b.id)
        assertEquals(listOf(a.id), session.job.log.keptStops().map { it.id })
        assertEquals(2, session.job.log.stops.size)
        assertEquals(1, fake.files.count { it.name == b.fileName })      // still on the camera
    }

    @Test
    fun `job json carries title client and a room name per photo`() {
        val session = oscSession()
        session.connect(StillSettings())
        val a = session.takeStop("Kitchen")
        clock.advance(10_000)
        val b = session.takeStop()
        clock.advance(10_000)
        val c = session.takeStop()
        session.setLabel(c.id, "  غرفة النوم  ")

        val json = Json.parseToJsonElement(session.job.jobFile.readText()).jsonObject
        assertEquals("Sample flat", json["title"]!!.jsonPrimitive.content)
        assertEquals("Nile Homes", json["client"]!!.jsonPrimitive.content)
        val labels = json["labels"]!!.jsonObject
        assertEquals("Kitchen", labels[a.fileName]!!.jsonPrimitive.content)
        assertEquals("غرفة النوم", labels[c.fileName]!!.jsonPrimitive.content)
        assertFalse(b.fileName in labels.keys)        // no note: the pipeline will call it "Stop 2"
        assertEquals(setOf("title", "client", "labels"), json.keys)
    }

    @Test
    fun `photos are copied into the photos folder and checked`() {
        val session = oscSession()
        session.connect(StillSettings())
        val a = session.takeStop("A")
        clock.advance(10_000)
        val b = session.takeStop("B")
        clock.advance(10_000)
        val gone = session.takeStop("C")
        session.deleteStop(gone.id)

        assertEquals(2, session.stopsToPull().size)
        val seen = ArrayList<String>()
        val report = session.pullPhotos({ seen += "${it.photo}/${it.photos} ${it.fileName}" })
        assertEquals(2, report.copied)
        assertTrue(report.failed.isEmpty())
        assertEquals(setOf(a.fileName, b.fileName), session.job.photosDir.list()!!.toSet())
        assertArrayEquals(fake.photoBytes, File(session.job.photosDir, a.fileName).readBytes())
        assertTrue(seen.first().startsWith("1/2 "))

        val log = JobFolder.open(session.job.dir).log
        val stop = log.keptStops().first()
        assertEquals("photos/${a.fileName}", stop.localPath)
        assertEquals(300_000L, stop.localBytes)
        assertEquals(CaptureSession.sha256(File(session.job.photosDir, a.fileName)), stop.sha256)

        // Running it again copies nothing.
        val downloads = fake.downloads.get()
        val again = session.pullPhotos()
        assertEquals(0, again.copied)
        assertEquals(2, again.alreadyThere)
        assertEquals(downloads, fake.downloads.get())
    }

    @Test
    fun `a copy cut off by the camera is finished on the next try`() {
        val session = oscSession()
        session.connect(StillSettings())
        val a = session.takeStop("A")
        fake.cutDownloadAfter = 120_000
        val report = session.pullPhotos()
        assertEquals(1, report.copied)
        assertArrayEquals(fake.photoBytes, File(session.job.photosDir, a.fileName).readBytes())
        assertEquals("bytes=120000-", fake.seen.last { it.path.startsWith("/DCIM/") }.headers["range"])
    }

    @Test
    fun `a photo that cannot be copied is reported and the others still come`() {
        val session = oscSession()
        session.connect(StillSettings())
        val a = session.takeStop("A")
        clock.advance(10_000)
        val b = session.takeStop("B")
        fake.files.removeIf { it.name == a.fileName }      // gone from the card
        val report = session.pullPhotos()
        assertEquals(1, report.copied)
        assertEquals(a.id, report.failed.single().first.id)
        assertTrue(File(session.job.photosDir, b.fileName).isFile)
        assertEquals(1, session.stopsToPull().size)
    }

    @Test
    fun `photos the camera did not stitch go to their own folder and keep their room names`() {
        fake.fileEnding = "insp"
        fake.stitchingSupport = listOf("none")
        val session = oscSession()
        val connected = session.connect(StillSettings())
        assertTrue(connected.setup.notes.isNotEmpty())
        val a = session.takeStop("Kitchen")
        session.pullPhotos()
        assertTrue(File(session.job.rawDir, a.fileName).isFile)
        assertFalse(session.job.photosDir.exists())
        // Listed without the ending, so the name still fits once the office has stitched it to .jpg.
        val labels = Json.parseToJsonElement(session.job.jobFile.readText()).jsonObject["labels"]!!.jsonObject
        assertEquals(setOf(a.fileName.removeSuffix(".insp")), labels.keys)
        assertEquals(listOf("STITCHING_NOT_OFFERED"), session.job.log.camera!!.notes)
    }

    @Test
    fun `extra files of an unstitched hdr shot go to the extra folder`() {
        fake.hdrBracket = true
        val session = oscSession()
        session.connect(StillSettings())
        val a = session.takeStop("A")
        assertEquals(2, a.otherUrls.size)
        session.pullPhotos()
        assertEquals(1, session.job.photosDir.list()!!.size)
        assertEquals(2, session.job.extraDir.list()!!.size)
    }

    @Test
    fun `the practice camera goes through the same steps as a real one`() {
        val job = job()
        val session = CaptureSession(job, DemoCamera(clock, cairo, clockAheadSeconds = 12), clock) { cairo }
        val connected = session.connect(StillSettings())
        assertEquals("Practice camera", connected.identity.model)
        session.markScanStart()
        clock.advance(30_000)
        val a = session.takeStop("Kitchen")
        clock.advance(30_000)
        val b = session.takeStop("Hall")
        assertEquals("demo", a.driver)
        assertTrue(a.fileName.endsWith("_00_001.jpg"))
        assertNotNull(a.thumb)
        val report = session.pullPhotos()
        assertEquals(2, report.copied)
        // A real JPEG, twice as wide as high, like a stitched 360 photo.
        val bytes = File(job.photosDir, b.fileName).readBytes()
        assertEquals(0xFF.toByte(), bytes[0])
        assertEquals(0xD8.toByte(), bytes[1])
        assertEquals(12.0 + cairo.rules.getOffset(java.time.Instant.ofEpochMilli(clock.wallMillis())).totalSeconds, job.log.hints.cameraMinusPhone!!, 1.01)
    }

    @Test
    fun `the record survives closing and reopening and refuses a newer format`() {
        val session = oscSession()
        session.connect(StillSettings())
        session.markScanStart()
        session.takeStop("A")
        val text = session.job.captureFile.readText()
        val reopened = JobFolder.open(session.job.dir)
        assertEquals(session.job.log, reopened.log)
        assertEquals(CaptureLog.FORMAT, Json.parseToJsonElement(text).jsonObject["format"]!!.jsonPrimitive.content)

        session.job.captureFile.writeText(text.replace("\"version\": 1", "\"version\": 99"))
        assertThrows(java.io.IOException::class.java) { JobFolder.open(session.job.dir) }
    }

    @Test
    fun `jobs are listed and a job cannot be made twice`() {
        val store = JobStore(File(dir, "jobs"))
        store.create("Nile Homes", "Flat 1", "", clock, "t", "p")
        clock.advance(1000)
        store.create("  شركة   النيل ", "شقة 3", "", clock, "t", "p")
        assertThrows(java.io.IOException::class.java) { store.create("Nile Homes", "Flat 1", "", clock, "t", "p") }
        assertThrows(java.io.IOException::class.java) { store.create("  ", "Flat 1", "", clock, "t", "p") }
        val list = store.list()
        assertEquals(listOf("شركة النيل" to "شقة 3", "Nile Homes" to "Flat 1"), list.map { it.client to it.apartment })
        assertTrue(store.exists("Nile Homes", "Flat 1"))
        assertTrue(File(dir, "jobs/Nile Homes/Flat 1/capture.json").isFile)
        assertTrue(File(dir, "jobs/Nile Homes/Flat 1/job.json").isFile)
        assertFalse(File(dir, "jobs/Nile Homes/Flat 1/marks.txt").exists())
    }
}
