package com.mantistours.field.core

import com.mantistours.field.core.camera.CameraException
import com.mantistours.field.core.camera.CameraProblem
import com.mantistours.field.core.camera.CardState
import com.mantistours.field.core.camera.SetupNote
import com.mantistours.field.core.camera.StillSettings
import com.mantistours.field.core.camera.osc.OscCamera
import com.mantistours.field.core.fakes.FakeOscCamera
import com.mantistours.field.core.fakes.ManualClock
import com.mantistours.field.core.net.HttpDownload
import kotlinx.serialization.json.JsonPrimitive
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
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.util.concurrent.CountDownLatch
import kotlin.concurrent.thread

class OscCameraTest {
    private val fake = FakeOscCamera()
    private val http = OkHttpClient()
    private val clock = ManualClock()
    private fun camera(pollMs: Long = 1000, timeoutMs: Long = 120_000) = OscCamera(fake.baseUrl, http, clock, pollMs, timeoutMs)

    @AfterEach
    fun stop() {
        fake.close()
        http.dispatcher.executorService.shutdown()
        http.connectionPool.evictAll()
    }

    @Test
    fun `connect reads who the camera is and sends the headers the documentation requires`() {
        val identity = camera().connect()
        assertEquals("Arashi Vision", identity.manufacturer)
        assertEquals("Insta360 X5", identity.model)
        assertEquals("IXE3619AYS76P6", identity.serialNumber)
        assertEquals("v1.18.43", identity.firmwareVersion)
        assertEquals(listOf(2), identity.apiLevels)

        val request = fake.requests("/osc/info").single()
        assertEquals("GET", request.method)
        assertEquals("1", request.headers["x-xsrf-protected"])
        assertEquals("application/json", request.headers["accept"])
    }

    @Test
    fun `every command carries the json content type and the xsrf header`() {
        val cam = camera()
        cam.status()
        cam.prepareStills(StillSettings())
        for (request in fake.seen.filter { it.method == "POST" }) {
            assertEquals("1", request.headers["x-xsrf-protected"], request.path)
            assertEquals("application/json", request.headers["accept"], request.path)
            assertEquals("application/json;charset=utf-8", request.headers["content-type"]?.replace(" ", "")?.lowercase(), request.path)
            assertNotNull(request.headers["content-length"], request.path)
        }
    }

    @Test
    fun `something that is not a camera is recognised`() {
        fake.infoBody = "<html>router login</html>"
        val e = assertThrows(CameraException::class.java) { camera().connect() }
        assertEquals(CameraProblem.NOT_A_CAMERA, e.problem)
    }

    @Test
    fun `no camera on the network is reported as not reachable`() {
        fake.close()
        val e = assertThrows(CameraException::class.java) { camera().connect() }
        assertEquals(CameraProblem.NOT_REACHABLE, e.problem)
    }

    @Test
    fun `info is asked at most once a second`() {
        val cam = camera()
        cam.connect()
        cam.connect()
        assertEquals(listOf(1000L), clock.sleeps.toList())
    }

    @Test
    fun `status reads battery card and free space`() {
        val status = camera().status()
        assertEquals(83, status.batteryPercent)
        assertEquals(true, status.charging)
        assertEquals(CardState.OK, status.card)
        assertEquals(128_000_000_000L, status.totalBytes)
        assertEquals(64_000_000_000L, status.freeBytes)
        assertEquals("POST", fake.requests("/osc/state").single().method)
    }

    @Test
    fun `status falls back to the standard battery level and understands card problems`() {
        fake.unknownOptions += listOf("_batteryCapacity", "totalSpace", "remainingSpace")
        fake.batteryLevel = 0.41
        fake.cardState = "noSpace"
        val status = camera().status()
        assertEquals(41, status.batteryPercent)
        assertNull(status.charging)
        assertEquals(CardState.FULL, status.card)
        assertNull(status.totalBytes)
        assertNull(status.freeBytes)
    }

    @Test
    fun `take photo asks once then polls about once a second until done`() {
        fake.options["captureMode"] = JsonPrimitive("image")
        fake.pollsBeforeDone = 3
        val progress = ArrayList<Double>()
        val before = clock.stamp()
        val shot = camera().takePhoto({ progress += it })

        assertEquals(1, fake.takeRequests.get())
        assertEquals(3, shot.polls)
        assertEquals(3, fake.requests("/osc/commands/status").size)
        // "id" is the only thing sent when asking for progress, exactly as documented.
        assertEquals("""{"id":"${shot.commandId}"}""", fake.requests("/osc/commands/status").first().body)
        assertEquals(listOf(1000L, 1000L, 1000L), clock.sleeps.toList())
        assertEquals(listOf(0.0, 0.5, 0.5, 1.0), progress)

        val file = fake.files.single()
        assertEquals("${fake.baseUrl}/DCIM/Camera01/${file.name}", shot.primaryUrl)
        assertEquals(listOf(shot.primaryUrl), shot.urls)
        assertFalse(shot.modeFixed)

        // The three moments are in order and on both clocks.
        assertEquals(before.monoMs, shot.requested.monoMs)
        assertTrue(shot.accepted.monoMs >= shot.requested.monoMs)
        assertEquals(shot.requested.monoMs + 3000, shot.done.monoMs)
        assertEquals(shot.requested.wallMs + 3000, shot.done.wallMs)
        assertEquals("boot-1", shot.requested.boot)
    }

    @Test
    fun `a camera that answers done straight away needs no polling`() {
        fake.pollsBeforeDone = 0
        val shot = camera().takePhoto()
        assertEquals(0, shot.polls)
        assertTrue(fake.requests("/osc/commands/status").isEmpty())
        assertEquals(shot.primaryUrl, shot.urls.single())
    }

    @Test
    fun `a camera in video mode is put in photo mode and asked once more`() {
        fake.requirePhotoMode = true      // answers "disabledCommand" while captureMode is "video"
        val shot = camera().takePhoto()
        assertTrue(shot.modeFixed)
        assertEquals(2, fake.takeRequests.get())
        assertEquals("image", fake.options["captureMode"]!!.jsonPrimitive.content)
        assertEquals(1, fake.files.size)
    }

    @Test
    fun `a camera that was never activated says so`() {
        fake.failTakeOnce = "unactivated"
        val e = assertThrows(CameraException::class.java) { camera().takePhoto() }
        assertEquals(CameraProblem.NOT_ACTIVATED, e.problem)
        assertEquals("unactivated", e.code)
        assertEquals(1, fake.takeRequests.get())
    }

    @Test
    fun `a camera that stays in the wrong mode is reported as not ready`() {
        fake.failTakeAlways = "disabledCommand"
        val e = assertThrows(CameraException::class.java) { camera().takePhoto() }
        assertEquals(CameraProblem.NOT_READY, e.problem)
        assertEquals(2, fake.takeRequests.get())
    }

    @Test
    fun `take picture is never sent twice when the connection breaks`() {
        fake.dropNextTake = true
        val e = assertThrows(CameraException::class.java) { camera().takePhoto() }
        assertEquals(CameraProblem.NOT_REACHABLE, e.problem)
        assertEquals(1, fake.takeRequests.get())
    }

    @Test
    fun `one lost answer while waiting does not lose the photo`() {
        fake.pollsBeforeDone = 2
        fake.dropNextStatus = 2
        val shot = camera().takePhoto()
        assertEquals(1, fake.files.size)
        assertEquals(fake.files.single().name, OscCamera.fileNameOf(shot.primaryUrl))
    }

    @Test
    fun `a camera that never finishes gives up after the time limit`() {
        fake.neverFinish = true
        val e = assertThrows(CameraException::class.java) { camera(timeoutMs = 5_000).takePhoto() }
        assertEquals(CameraProblem.TOOK_TOO_LONG, e.problem)
        assertEquals(5, fake.requests("/osc/commands/status").size)
    }

    @Test
    fun `when the camera does not say where the photo is the newest file on the card is used`() {
        val cam = camera()
        fake.addFile(LocalDateTime.of(2026, 12, 24, 9, 0, 0))     // an older photo already on the card
        cam.prepareStills(StillSettings())
        fake.omitFileUrl = true
        val shot = cam.takePhoto()
        assertEquals(2, fake.files.size)
        assertEquals(fake.files.last().name, OscCamera.fileNameOf(shot.primaryUrl))
    }

    @Test
    fun `no address and no new file is an error and never an older photo`() {
        val cam = camera()
        fake.addFile(LocalDateTime.of(2026, 12, 24, 9, 0, 0))
        cam.prepareStills(StillSettings())
        fake.omitFileUrl = true
        fake.saveNothing = true           // reports "done" but nothing new is on the card
        val e = assertThrows(CameraException::class.java) { cam.takePhoto() }
        assertEquals(CameraProblem.UNEXPECTED_ANSWER, e.problem)
    }

    @Test
    fun `unstitched hdr returns every file of the shot`() {
        fake.hdrBracket = true
        val shot = camera().takePhoto()
        assertEquals(3, shot.urls.size)
        assertEquals(shot.urls.first(), shot.primaryUrl)
    }

    @Test
    fun `requests never overlap even when two threads use the camera`() {
        val cam = camera(pollMs = 1)
        val start = CountDownLatch(1)
        val threads = (1..4).map {
            thread {
                start.await()
                repeat(3) { cam.status() }
            }
        } + thread {
            start.await()
            cam.takePhoto()
        }
        start.countDown()
        threads.forEach { it.join() }
        assertFalse(fake.overlapped, "the camera was sent a command before it answered the previous one")
        assertEquals(1, fake.files.size)
    }

    @Test
    fun `prepare sets photo mode in camera stitching and hdr when the camera offers them`() {
        val setup = camera().prepareStills(StillSettings(hdr = true, stitchInCamera = true))
        assertEquals("image", setup.captureMode)
        assertEquals("ondevice", setup.stitching)
        assertEquals("hdr", setup.hdr)
        assertTrue(setup.notes.isEmpty())
        val sent = fake.commands("camera.setOptions").single()["parameters"]!!.jsonObject["options"]!!.jsonObject
        assertEquals(setOf("captureMode", "photoStitching", "hdr"), sent.keys)
    }

    @Test
    fun `hdr stays off by default`() {
        fake.options["hdr"] = JsonPrimitive("hdr")
        val setup = camera().prepareStills(StillSettings())
        assertEquals("off", setup.hdr)
    }

    @Test
    fun `without in camera stitching the option is not sent and hdr is refused with a note`() {
        fake.stitchingSupport = null
        fake.unknownOptions += listOf("photoStitching", "photoStitchingSupport")
        val setup = camera().prepareStills(StillSettings(hdr = true))
        assertEquals("image", setup.captureMode)
        assertEquals("off", setup.hdr)
        assertNull(setup.stitching)
        assertEquals(setOf(SetupNote.STITCHING_NOT_OFFERED, SetupNote.HDR_NEEDS_STITCHING), setup.notes)
        for (command in fake.commands("camera.setOptions")) {
            assertFalse("photoStitching" in command["parameters"]!!.jsonObject["options"]!!.jsonObject.keys)
        }
    }

    @Test
    fun `a stitching list with only none is reported`() {
        fake.stitchingSupport = listOf("none")
        val setup = camera().prepareStills(StillSettings())
        assertEquals("none", setup.stitching)
        assertTrue(SetupNote.STITCHING_NOT_OFFERED in setup.notes)
    }

    @Test
    fun `the camera's own self timer is switched off`() {
        fake.options["exposureDelay"] = JsonPrimitive(3)
        val setup = camera().prepareStills(StillSettings())
        assertEquals(0, setup.selfTimerSeconds)
        assertFalse(SetupNote.SELF_TIMER_ON in setup.notes)
    }

    @Test
    fun `a self timer that cannot be switched off is reported`() {
        fake.options["exposureDelay"] = JsonPrimitive(3)
        fake.refuseOptions += "exposureDelay"
        val setup = camera().prepareStills(StillSettings())
        assertEquals(3, setup.selfTimerSeconds)
        assertTrue(SetupNote.SELF_TIMER_ON in setup.notes)
        assertEquals("image", setup.captureMode)      // the other settings still went through, one by one
        assertEquals("ondevice", setup.stitching)
    }

    @Test
    fun `list files gives names sizes times and decodes the preview picture`() {
        fake.addFile(LocalDateTime.of(2026, 12, 24, 9, 0, 0))
        fake.addFile(LocalDateTime.of(2026, 12, 24, 9, 1, 0))
        val list = camera().recentPhotos(5)
        assertEquals(2, list.size)
        assertEquals("IMG_20261224_090100_00_002.jpg", list[0].name)      // newest first
        assertEquals(300_000L, list[0].size)
        assertEquals(6080, list[0].width)
        assertEquals("2026:12:24 09:01:00+02:00", list[0].dateTimeZone)
        assertArrayEquals(fake.thumbnail, list[0].thumbnail)              // base64 with a trailing line break, as documented

        val sent = fake.commands("camera.listFiles").single()["parameters"]!!.jsonObject
        assertEquals("image", sent["fileType"]!!.jsonPrimitive.content)
        assertEquals("5", sent["entryCount"]!!.jsonPrimitive.content)
        assertEquals("100", sent["maxThumbSize"]!!.jsonPrimitive.content)
    }

    @Test
    fun `download copies the file whole`(@TempDir dir: File) {
        val file = fake.addFile()
        val target = File(dir, "photos/${file.name}")
        val sizes = ArrayList<Pair<Long, Long>>()
        val size = camera().download("${fake.baseUrl}/DCIM/Camera01/${file.name}", target, { a, b -> sizes += a to b })
        assertEquals(300_000L, size)
        assertArrayEquals(file.bytes, target.readBytes())
        assertFalse(HttpDownload.partFile(target).exists())
        assertEquals(300_000L to 300_000L, sizes.last())
    }

    @Test
    fun `an interrupted download continues where it stopped`(@TempDir dir: File) {
        val file = fake.addFile()
        val url = "${fake.baseUrl}/DCIM/Camera01/${file.name}"
        val target = File(dir, file.name)
        fake.cutDownloadAfter = 100_000
        assertThrows(CameraException::class.java) { camera().download(url, target) }
        assertFalse(target.exists(), "a half-copied photo must never carry the final name")
        assertEquals(100_000L, HttpDownload.partFile(target).length())

        camera().download(url, target)
        assertArrayEquals(file.bytes, target.readBytes())
        val second = fake.seen.last { it.path.startsWith("/DCIM/") }
        assertEquals("bytes=100000-", second.headers["range"])
    }

    @Test
    fun `a camera that cannot continue a download sends it again from the start`(@TempDir dir: File) {
        val file = fake.addFile()
        val url = "${fake.baseUrl}/DCIM/Camera01/${file.name}"
        val target = File(dir, file.name)
        fake.cutDownloadAfter = 100_000
        assertThrows(CameraException::class.java) { camera().download(url, target) }
        fake.supportsRange = false
        camera().download(url, target)
        assertArrayEquals(file.bytes, target.readBytes())
    }

    @Test
    fun `delete sends the addresses`() {
        val file = fake.addFile()
        camera().delete(listOf("${fake.baseUrl}/DCIM/Camera01/${file.name}"))
        assertTrue(fake.files.isEmpty())
        val e = assertThrows(CameraException::class.java) { camera().delete(listOf("${fake.baseUrl}/DCIM/Camera01/none.jpg")) }
        assertEquals(CameraProblem.REFUSED, e.problem)
        assertEquals("invalidParameterValue", e.code)
    }

    @Test
    fun `the camera clock is read together with the phone clock`() {
        val reading = camera().readClock()
        assertEquals("2026:12:24 10:15:00", reading.dateTime)
        assertEquals(60427274L, reading.sysTimestampUs)
        assertTrue(reading.after.monoMs >= reading.before.monoMs)
    }

    @Test
    fun `a camera that will not tell its time is not an error`() {
        fake.unknownOptions += listOf("_dateTime", "_sysTimestamp")
        val reading = camera().readClock()
        assertNull(reading.dateTime)
        assertNull(reading.sysTimestampUs)
    }

    @Test
    fun `setting the clock is believed only after reading it back`() {
        val want = OffsetDateTime.of(2026, 12, 24, 12, 0, 0, 0, ZoneOffset.ofHours(2))
        // This camera refuses.
        var result = camera().trySetClock(want)
        assertFalse(result.accepted)
        assertTrue(result.detail!!.contains("invalidParameterName"))

        // This one takes the standard name instead of Insta360's.
        fake.clockSettable = true
        fake.clockSetOption = "dateTimeZone"
        result = camera().trySetClock(want)
        assertTrue(result.accepted)
        assertEquals("dateTimeZone", result.option)
        assertEquals("2026:12:24 12:00:00", camera().readClock().dateTime)
    }

    @Test
    fun `file names are taken from addresses`() {
        assertEquals("IMG_20180101_051113_00_042.jpg", OscCamera.fileNameOf("http://192.168.42.1:80/DCIM/Camera01/IMG_20180101_051113_00_042.jpg"))
        assertEquals("a b.jpg", OscCamera.fileNameOf("http://192.168.42.1/DCIM/a%20b.jpg?x=1"))
        assertEquals("IMG_1.insp", OscCamera.fileNameOf("/DCIM/Camera01/IMG_1.insp"))
    }
}
