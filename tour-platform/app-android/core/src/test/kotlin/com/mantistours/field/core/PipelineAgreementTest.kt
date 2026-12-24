package com.mantistours.field.core

import com.mantistours.field.core.camera.DemoCamera
import com.mantistours.field.core.camera.StillSettings
import com.mantistours.field.core.capture.CaptureSession
import com.mantistours.field.core.fakes.ManualClock
import com.mantistours.field.core.job.JobFolder
import com.mantistours.field.core.job.JobStore
import com.mantistours.field.core.job.MarksBase
import com.mantistours.field.core.job.MarksFile
import com.mantistours.field.core.job.MarksSetting
import com.mantistours.field.core.time.CameraTime
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.time.ZoneId
import java.util.Locale
import java.util.concurrent.TimeUnit

/**
 * Checks the files the app writes against the office pipeline itself: the real Python
 * functions in `pipeline/mantis_tour/photos.py` are run on them. Skipped (and reported as
 * skipped) when python3 with numpy is not installed.
 */
class PipelineAgreementTest {
    @TempDir
    lateinit var dir: File
    private val cairo = ZoneId.of("Africa/Cairo")

    private fun python(vararg args: String): JsonElement {
        val pipeline = File(System.getProperty("mantis.pipeline") ?: "../../pipeline")
        assumeTrue(File(pipeline, "mantis_tour/photos.py").isFile, "the pipeline folder was not found at $pipeline")
        val script = File(dir, "pipeline_check.py")
        script.writeBytes(javaClass.getResourceAsStream("/pipeline_check.py")!!.readBytes())
        val process = try {
            ProcessBuilder(listOf("python3", script.path, pipeline.path) + args).redirectErrorStream(false).start()
        } catch (e: java.io.IOException) {
            assumeTrue(false, "python3 is not installed")
            throw e
        }
        val out = process.inputStream.bufferedReader().readText()
        val err = process.errorStream.bufferedReader().readText()
        assertTrue(process.waitFor(120, TimeUnit.SECONDS), "python did not finish")
        assumeTrue(!err.contains("ModuleNotFoundError"), "python is missing a module the pipeline needs: $err")
        assertEquals(0, process.exitValue(), "python failed: $err")
        return Json.parseToJsonElement(out)
    }

    private fun doubles(e: JsonElement) = e.jsonArray.map { it.jsonPrimitive.content.toDouble() }

    // ------------------------------------------------------------------ small rules

    @Test
    fun `the phone reads photo file names exactly as the pipeline does`() {
        val names = listOf(
            "IMG_20180101_051113_00_042.jpg",
            "IMG_20261224_101500_00_001.insp",
            "IMG_20240229_235959_00_007.jpg",      // leap day
            "IMG_20230229_120000_00_001.jpg",      // not a date
            "IMG_20261224_246000_00_001.jpg",      // not a time
            "IMG_20261224_101560_00_001.jpg",      // second 60
            "holiday.jpg",
            "VID_20180106_172302_10_005.mp4",
            "x_99991231_235959.jpg",
            "photo 20261224_1015.jpg",
            "IMG_00000101_000000_00_001.jpg",
        )
        val list = File(dir, "names.json")
        list.writeText(Json.encodeToString(JsonArray.serializer(), JsonArray(names.map(::JsonPrimitive))))
        val theirs = python("name_times", list.path).jsonArray.map { if (it is JsonNull) null else it.jsonPrimitive.content.toDouble() }
        val ours = names.map { CameraTime.pipelineSeconds(it) }
        assertEquals(theirs, ours)
        assertEquals(1514783473.0, ours[0])
    }

    @Test
    fun `the phone's marks reader agrees with the pipeline's on awkward files`() {
        val text = listOf(
            "# comment",
            "",
            "12.5 1 IMG_1.jpg 2026-12-24T08:15:00Z Kitchen, 2 windows",
            "   30.250\t2\tIMG_2.jpg",
            "7,3,IMG_0.jpg",
            "not-a-number 4",
            "1e2 5 scientific",
            "#99 ignored",
            "-3.5 negative",
        ).joinToString("\n")
        val file = File(dir, "marks.txt")
        file.writeText(text)
        assertEquals(doubles(python("read_marks", file.path)), MarksFile.parseLikePipeline(text))
    }

    // ------------------------------------------------------------------ a whole pretend job

    private class Visit(val walkSeconds: Int, val standSeconds: Int, val label: String?, val photo: Boolean = true)

    private class Field(val job: JobFolder, val clock: ManualClock, val session: CaptureSession, val scanStartWallMs: Long)

    /**
     * Plays a morning in the field on a hand-driven clock: the operator starts the scanner,
     * taps "started" in the app, carries the tripod from stop to stop and takes a photo five
     * seconds after putting it down. At the same time the "scanner" writes its path, on its
     * own clock, which reads [scannerAtStart] when the scan starts.
     */
    private fun play(visits: List<Visit>, marks: MarksSetting, scannerAtStart: Double, tapDelayMs: Long = 0): Field {
        val clock = ManualClock()
        val job = JobStore(File(dir, "jobs")).create("Nile Homes", "Tower B - 12", "Sample flat", clock, "test", "phone")
        job.update { it.copy(marks = marks) }
        // The camera's clock is 37 s ahead of the phone and set to Cairo time.
        val session = CaptureSession(job, DemoCamera(clock, cairo, clockAheadSeconds = 37), clock) { cairo }
        session.connect(StillSettings())

        clock.advance(20_000)
        val scanStartWall = clock.wallMillis()
        val scanStartMono = clock.monoMillis()
        clock.advance(tapDelayMs)                 // the operator is a little late with the tap
        session.markScanStart()

        val path = StringBuilder("# timestamp tx ty tz qx qy qz qw\n")
        var x = 0.0
        var written = 0L                          // milliseconds of path written so far
        fun writeUntil(monoMs: Long, moving: Boolean) {
            val until = monoMs - scanStartMono
            while (written <= until) {
                if (moving) x += 0.1               // 1 m/s at 10 poses a second
                path.append(String.format(Locale.ROOT, "%.3f %.3f 0.000 1.200 0 0 0 1\n", scannerAtStart + written / 1000.0, x))
                written += 100
            }
        }
        for (visit in visits) {
            clock.advance(visit.walkSeconds * 1000L)
            writeUntil(clock.monoMillis(), moving = true)
            val standFrom = clock.monoMillis()
            if (visit.photo) {
                clock.advance(5_000)              // countdown, operator steps away
                session.takeStop(visit.label.orEmpty())
            }
            val left = visit.standSeconds * 1000L - (clock.monoMillis() - standFrom)
            if (left > 0) clock.advance(left)
            writeUntil(clock.monoMillis(), moving = false)
        }
        clock.advance(5_000)
        writeUntil(clock.monoMillis(), moving = true)
        File(job.dir, "trajectory.txt").writeText(path.toString())
        assertTrue(session.pullPhotos().failed.isEmpty())
        return Field(job, clock, session, scanStartWall)
    }

    private val visits = listOf(
        Visit(12, 14, "Entrance"),
        Visit(9, 16, "Living room"),
        Visit(21, 13, null),
        Visit(7, 9, null, photo = false),          // a pause without a photo (a door, a phone call)
        Visit(15, 18, "غرفة النوم"),
        Visit(11, 12, "Kitchen, with window"),
        Visit(26, 15, "Bathroom"),
    )
    private val expectedStops = listOf(0, 1, 2, 4, 5, 6)     // which scanner stop each photo belongs to

    private fun pairs(result: JsonObject): List<Int?> =
        result["pairs"]!!.jsonArray.map { it.jsonArray[1].let { s -> if (s is JsonNull) null else s.jsonPrimitive.content.toInt() } }

    @Test
    fun `the pipeline finds the right stop for every photo by time and reads the room names`() {
        val field = play(visits, MarksSetting(MarksBase.OFF), scannerAtStart = 0.0)
        assertFalse(field.job.marksFile.exists())
        val out = python("match", field.job.dir.path, field.job.log.hints.clockOffsetIfScanStartsAtZero.toString()).jsonObject

        assertEquals(7, out["stops"]!!.jsonArray.size)
        assertEquals(expectedStops, pairs(out["time"]!!.jsonObject))
        assertEquals(listOf(3), out["time"]!!.jsonObject["unused"]!!.jsonArray.map { it.jsonPrimitive.content.toInt() })

        // The hint the phone writes is the same offset the pipeline works out by itself, to within the camera's whole seconds.
        val auto = out["time"]!!.jsonObject["offset"]!!.jsonPrimitive.content.toDouble()
        val hint = field.job.log.hints.clockOffsetIfScanStartsAtZero
        assertNotNull(hint)
        // (The pipeline aims at the middle of each stop, the photo is taken five seconds into it: hence a few seconds.)
        assertEquals(auto, hint!!, 4.5)
        assertEquals(expectedStops, pairs(out["time_hint"]!!.jsonObject))

        // One photo per stop is not true here (there was a pause), so matching by order must refuse rather than guess.
        assertTrue(out["order"]!!.jsonObject.containsKey("error"))

        assertEquals(listOf("Entrance", "Living room", "Stop 3", "غرفة النوم", "Kitchen, with window", "Bathroom"), out["labels"]!!.jsonArray.map { it.jsonPrimitive.content })
        assertEquals("Sample flat", out["title"]!!.jsonPrimitive.content)
        assertEquals("Nile Homes", out["client"]!!.jsonPrimitive.content)
    }

    @Test
    fun `by order works when there is exactly one photo per stop`() {
        val field = play(visits.filter { it.photo }, MarksSetting(MarksBase.OFF), scannerAtStart = 0.0)
        val out = python("match", field.job.dir.path, "none").jsonObject
        assertEquals(listOf(0, 1, 2, 3, 4, 5), pairs(out["order"]!!.jsonObject))
        assertEquals(listOf(0, 1, 2, 3, 4, 5), pairs(out["time"]!!.jsonObject))
    }

    @Test
    fun `marks counted from the scanner start are accepted when the scan path starts at zero`() {
        val field = play(visits, MarksSetting(MarksBase.SINCE_SCAN_START), scannerAtStart = 0.0, tapDelayMs = 800)
        val text = field.job.marksFile.readText()
        val out = python("match", field.job.dir.path, "none").jsonObject

        // The pipeline reads one mark per photo, the same numbers the phone's own reader sees ...
        assertEquals(MarksFile.parseLikePipeline(text), doubles(out["marks_read"]!!))
        assertEquals(6, doubles(out["marks_read"]!!).size)
        // ... and they put every photo on the right stop, although the tap was 0.8 s late.
        assertEquals(expectedStops, pairs(out["marks"]!!.jsonObject))
        assertTrue(text.lines().first().startsWith("#"))
        assertTrue(text.contains("Kitchen, with window"))      // a comma in a room name does no harm
    }

    @Test
    fun `marks follow the steady clock when the phone corrects its calendar clock mid job`() {
        // Same morning, but after the third stop the phone gets the right time from the network and jumps 90 s.
        val field = playWithJump(visits, 90_000L)
        assertFalse(field.job.log.hints.phoneRestarted)
        val out = python("match", field.job.dir.path, "none").jsonObject
        assertEquals(expectedStops, pairs(out["marks"]!!.jsonObject))
    }

    private fun playWithJump(visits: List<Visit>, jumpMs: Long): Field {
        // Reuses play() by splitting the morning: the jump is applied through a clock that jumps on its fourth photo.
        val field = play(visits.take(3), MarksSetting(MarksBase.SINCE_SCAN_START), scannerAtStart = 0.0)
        // Continue the same job on the same clock after a calendar-clock jump.
        field.clock.jumpWall(jumpMs)
        val start = field.job.log.scanStart!!
        val path = StringBuilder(File(field.job.dir, "trajectory.txt").readText())
        var x = 1000.0
        var written = ((field.clock.monoMillis() - start.monoMs) / 100) * 100 + 100
        fun writeUntil(moving: Boolean) {
            val until = field.clock.monoMillis() - start.monoMs
            while (written <= until) {
                if (moving) x += 0.1
                path.append(String.format(Locale.ROOT, "%.3f %.3f 0.000 1.200 0 0 0 1\n", written / 1000.0, x))
                written += 100
            }
        }
        for (visit in visits.drop(3)) {
            field.clock.advance(visit.walkSeconds * 1000L)
            writeUntil(true)
            val standFrom = field.clock.monoMillis()
            if (visit.photo) {
                field.clock.advance(5_000)
                field.session.takeStop(visit.label.orEmpty())
            }
            val left = visit.standSeconds * 1000L - (field.clock.monoMillis() - standFrom)
            if (left > 0) field.clock.advance(left)
            writeUntil(false)
        }
        field.clock.advance(5_000)
        writeUntil(true)
        File(field.job.dir, "trajectory.txt").writeText(path.toString())
        assertTrue(field.session.pullPhotos().failed.isEmpty())
        return field
    }

    @Test
    fun `marks on the phone clock are accepted when the scanner stamps calendar time`() {
        // A scanner whose path is stamped in seconds since 1970 and whose clock is 3.2 s ahead of the phone.
        val probe = ManualClock()
        val scanStartUnix = (probe.wallMillis() + 20_000) / 1000.0
        val field = play(visits, MarksSetting(MarksBase.PHONE_CLOCK, scannerMinusPhone = 3.2), scannerAtStart = scanStartUnix + 3.2)
        val out = python("match", field.job.dir.path, "none").jsonObject
        assertEquals(expectedStops, pairs(out["marks"]!!.jsonObject))
        assertEquals(expectedStops, pairs(out["time"]!!.jsonObject))
    }

    @Test
    fun `marks in the wrong time base are refused loudly by the pipeline and never matched wrongly`() {
        // The phone counts from the scanner start, but this scanner stamps calendar time.
        val field = play(visits, MarksSetting(MarksBase.SINCE_SCAN_START), scannerAtStart = 1_798_100_020.0)
        val out = python("match", field.job.dir.path, "none").jsonObject
        assertTrue(out["marks"]!!.jsonObject.containsKey("error"))
        // Matching by time still works on the very same job.
        assertEquals(expectedStops, pairs(out["time"]!!.jsonObject))
    }

    @Test
    fun `without the scanner start tap no marks file is written`() {
        val clock = ManualClock()
        val job = JobStore(File(dir, "jobs2")).create("C", "A", "", clock, "t", "p")
        job.update { it.copy(marks = MarksSetting(MarksBase.SINCE_SCAN_START)) }
        val session = CaptureSession(job, DemoCamera(clock, cairo), clock) { cairo }
        session.connect(StillSettings())
        session.takeStop("A")
        assertFalse(job.marksFile.exists())
        session.markScanStart()
        assertTrue(job.marksFile.exists())
        job.update { it.copy(marks = MarksSetting(MarksBase.OFF)) }
        assertFalse(job.marksFile.exists())
    }

    @Test
    fun `a room name can never be mistaken for a mark`() {
        val clock = ManualClock()
        val job = JobStore(File(dir, "jobs3")).create("C", "A", "", clock, "t", "p")
        job.update { it.copy(marks = MarksSetting(MarksBase.SINCE_SCAN_START)) }
        val session = CaptureSession(job, DemoCamera(clock, cairo), clock) { cairo }
        session.connect(StillSettings())
        session.markScanStart()
        clock.advance(10_000)
        // Line breaks of every kind, a leading number, a hash.
        session.takeStop("2 beds\n77 chairs\u2028 88\u0085 99 \r\n# 5")
        clock.advance(10_000)
        session.takeStop("3,5")
        val read = doubles(python("read_marks", job.marksFile.path))
        assertEquals(2, read.size)
        assertEquals(10.0, read[0], 0.01)
        assertEquals(MarksFile.parseLikePipeline(job.marksFile.readText()), read)
    }
}
