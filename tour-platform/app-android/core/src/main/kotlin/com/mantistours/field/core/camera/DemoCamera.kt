package com.mantistours.field.core.camera

import com.mantistours.field.core.time.CameraTime
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.Clock
import com.mantistours.field.core.time.JvmClock
import java.io.File
import java.io.FileOutputStream
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.util.Locale

/**
 * A pretend camera, for learning the app and for trying a whole job (photos, files,
 * upload) with no camera in the room. It behaves like the real one from the app's point
 * of view: photos take a moment, get camera-style file names from the camera's own clock,
 * and can be listed and copied. Every picture is the same small placeholder.
 *
 * [clockAheadSeconds] makes the pretend camera's clock differ from the phone's, as a real
 * camera's does.
 */
class DemoCamera(
    private val clock: Clock = JvmClock,
    private val zone: ZoneId = ZoneId.systemDefault(),
    private val clockAheadSeconds: Long = 0,
    private val shutterMs: Long = 1500,
) : TourCamera {

    override val driver: String = "demo"

    private class Entry(val name: String, val url: String, val time: OffsetDateTime)

    private val entries = ArrayList<Entry>()
    private var counter = 0
    private var battery = 96
    private var clockShiftSeconds = clockAheadSeconds
    private val picture: ByteArray by lazy {
        DemoCamera::class.java.getResourceAsStream("practice.jpg")?.use { it.readBytes() }
            ?: error("The practice picture is missing from the app.")
    }

    override fun connect(): CameraIdentity =
        CameraIdentity("Mantis Tours", "Practice camera", "PRACTICE", "1.0", listOf(2))

    @Synchronized
    override fun status(): CameraStatus =
        CameraStatus(batteryPercent = battery, charging = false, card = CardState.OK, totalBytes = TOTAL, freeBytes = TOTAL - entries.size * PHOTO_BYTES)

    override fun prepareStills(want: StillSettings): StillSetup =
        StillSetup(captureMode = "image", hdr = if (want.hdr) "hdr" else "off", stitching = "ondevice", selfTimerSeconds = 0, notes = emptySet())

    override fun takePhoto(onProgress: (Double) -> Unit, cancel: Cancel): Shot {
        cancel.throwIfCancelled()
        val requested = clock.stamp()
        val accepted = clock.stamp()
        val steps = 5
        for (i in 1..steps) {
            clock.sleep(shutterMs / steps)
            onProgress(i / steps.toDouble())
        }
        val done = clock.stamp()
        val entry = synchronized(this) {
            counter++
            if (battery > 5) battery--
            val time = cameraNow(requested.wallMs)
            val name = String.format(Locale.ROOT, "%s_00_%03d.jpg", CameraTime.fileStem(time.toLocalDateTime()), counter)
            Entry(name, "$PREFIX$name", time).also { entries.add(it) }
        }
        return Shot(entry.url, listOf(entry.url), commandId = counter.toString(), requested = requested, accepted = accepted, done = done, polls = steps)
    }

    @Synchronized
    override fun recentPhotos(count: Int, withThumbnails: Boolean): List<CameraFile> =
        entries.asReversed().take(count).map {
            CameraFile(it.name, it.url, picture.size.toLong(), 1024, 512, CameraTime.formatWithZone(it.time), if (withThumbnails) picture else null)
        }

    override fun download(url: String, target: File, onProgress: (Long, Long) -> Unit, cancel: Cancel): Long {
        val known = synchronized(this) { entries.any { it.url == url } }
        if (!known) throw CameraException(CameraProblem.REFUSED, "The practice camera has no file $url")
        cancel.throwIfCancelled()
        target.parentFile?.mkdirs()
        FileOutputStream(target).use { it.write(picture) }
        onProgress(picture.size.toLong(), picture.size.toLong())
        return picture.size.toLong()
    }

    @Synchronized
    override fun delete(urls: List<String>) {
        entries.removeAll { it.url in urls }
    }

    override fun readClock(): CameraClock {
        val before = clock.stamp()
        val now = cameraNow(before.wallMs)
        return CameraClock(before, clock.stamp(), CameraTime.formatOption(now.toLocalDateTime()), sysTimestampUs = before.monoMs * 1000)
    }

    @Synchronized
    override fun trySetClock(to: OffsetDateTime): ClockSetResult {
        val phoneLocal = LocalDateTime.ofInstant(Instant.ofEpochMilli(clock.wallMillis()), zone)
        clockShiftSeconds = to.toLocalDateTime().toEpochSecond(ZoneOffset.UTC) - phoneLocal.toEpochSecond(ZoneOffset.UTC)
        return ClockSetResult(accepted = true, option = "demo", readBackErrorSeconds = 0.0)
    }

    private fun cameraNow(wallMs: Long): OffsetDateTime =
        Instant.ofEpochMilli(wallMs).plusSeconds(clockShiftSeconds).atZone(zone).toOffsetDateTime()

    companion object {
        const val PREFIX = "demo://camera/DCIM/Camera01/"
        private const val TOTAL = 64L * 1024 * 1024 * 1024
        private const val PHOTO_BYTES = 30L * 1024 * 1024
    }
}
