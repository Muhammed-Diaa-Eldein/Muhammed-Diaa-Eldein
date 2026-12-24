package com.mantistours.field.core.capture

import com.mantistours.field.core.camera.CameraClock
import com.mantistours.field.core.camera.CameraException
import com.mantistours.field.core.camera.CameraIdentity
import com.mantistours.field.core.camera.CameraStatus
import com.mantistours.field.core.camera.StillSettings
import com.mantistours.field.core.camera.StillSetup
import com.mantistours.field.core.camera.TourCamera
import com.mantistours.field.core.camera.osc.OscCamera
import com.mantistours.field.core.job.CameraRecord
import com.mantistours.field.core.job.ClockCheck
import com.mantistours.field.core.job.JobFolder
import com.mantistours.field.core.job.StopRecord
import com.mantistours.field.core.job.StopStatus
import com.mantistours.field.core.net.Hex
import com.mantistours.field.core.time.CameraTime
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.Clock
import com.mantistours.field.core.time.Stamp
import java.io.File
import java.io.FileInputStream
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset

/**
 * The work of the capture and files screens, free of any screen: connect, take a photo
 * for a stop and write down exactly when, retake, delete, and copy the photos to the phone.
 *
 * Calls block; make them from a background thread, one at a time.
 */
class CaptureSession(
    val job: JobFolder,
    private val camera: TourCamera,
    private val clock: Clock,
    private val zone: () -> ZoneId = { ZoneId.systemDefault() },
) {
    class Connected(val identity: CameraIdentity, val setup: StillSetup, val status: CameraStatus, val clock: ClockCheck?)

    /** Finds the camera, sets it for photos, compares the clocks, and notes all of it in the job. */
    fun connect(settings: StillSettings): Connected {
        val identity = camera.connect()
        val setup = camera.prepareStills(settings)
        val status = camera.status()
        val check = checkClock()
        job.update {
            it.copy(
                camera = CameraRecord(
                    driver = camera.driver,
                    manufacturer = identity.manufacturer,
                    model = identity.model,
                    serialNumber = identity.serialNumber,
                    firmwareVersion = identity.firmwareVersion,
                    captureMode = setup.captureMode,
                    hdr = setup.hdr,
                    stitching = setup.stitching,
                    selfTimerSeconds = setup.selfTimerSeconds,
                    notes = setup.notes.map { n -> n.name }.sorted(),
                ),
            )
        }
        return Connected(identity, setup, status, check)
    }

    fun status(): CameraStatus = camera.status()

    /** Notes the moment the operator says the scanner started. Tapping again replaces the earlier moment. */
    fun markScanStart(): Stamp {
        val now = clock.stamp()
        job.update { it.copy(scanStart = now) }
        return now
    }

    /**
     * Compares the camera's clock with the phone's and adds the result to the job.
     * Returns null when the camera would not tell its time; that is not an error.
     */
    fun checkClock(): ClockCheck? {
        val reading = try {
            camera.readClock()
        } catch (_: CameraException) {
            return null
        }
        val check = toCheck(reading)
        // Keep the record small on long jobs: the first reading and the latest twenty.
        job.update {
            val all = it.clockChecks + check
            it.copy(clockChecks = if (all.size > 21) listOf(all.first()) + all.takeLast(20) else all)
        }
        return check
    }

    /**
     * Takes the photo for a stop.
     *
     * With [replaces] set to an earlier stop's id (the operator pressed "retake"), that stop
     * is marked as taken again and the new photo takes its place and its room name.
     *
     * The stop is saved the moment the camera reports the photo done. Everything after that
     * (preview picture, clock check) is a bonus that cannot lose the stop if it fails.
     */
    fun takeStop(label: String = "", replaces: Int? = null, onProgress: (Double) -> Unit = {}, cancel: Cancel = Cancel.none()): StopRecord {
        val shot = camera.takePhoto(onProgress, cancel)
        val name = OscCamera.fileNameOf(shot.primaryUrl)
        var stop: StopRecord? = null
        job.update { log ->
            val old = replaces?.let { id -> log.stops.firstOrNull { it.id == id } }
            val record = StopRecord(
                id = log.nextStopId,
                label = label.trim().ifEmpty { old?.label.orEmpty() },
                requested = shot.requested,
                accepted = shot.accepted,
                done = shot.done,
                requestedUtc = CameraTime.isoUtc(shot.requested.wallMs),
                utcOffsetSeconds = zone().rules.getOffset(Instant.ofEpochMilli(shot.requested.wallMs)).totalSeconds,
                driver = camera.driver,
                commandId = shot.commandId,
                fileName = name,
                fileUrl = shot.primaryUrl,
                otherUrls = shot.urls.filter { it != shot.primaryUrl },
                pipelineCameraTime = CameraTime.pipelineSeconds(name),
                modeFixed = shot.modeFixed,
            )
            stop = record
            log.copy(
                stops = log.stops.map { if (old != null && it.id == old.id) it.copy(status = StopStatus.RETAKEN) else it } + record,
                nextStopId = log.nextStopId + 1,
            )
        }
        val saved = stop!!
        return runCatching { addPreview(saved) }.getOrDefault(saved)
    }

    /** Takes a stop out of the tour. Its photo stays on the camera and its record stays in capture.json. */
    fun deleteStop(id: Int) {
        job.update { log -> log.copy(stops = log.stops.map { if (it.id == id) it.copy(status = StopStatus.DELETED) else it }) }
    }

    fun setLabel(id: Int, label: String) {
        job.update { log -> log.copy(stops = log.stops.map { if (it.id == id) it.copy(label = label.trim()) else it }) }
    }

    class PullProgress(val photo: Int, val photos: Int, val fileName: String, val bytes: Long, val totalBytes: Long)

    class PullReport(val copied: Int, val alreadyThere: Int, val failed: List<Pair<StopRecord, String>>)

    /** The stops whose photo is not on the phone yet. */
    fun stopsToPull(): List<StopRecord> = job.log.keptStops().filter { !isCopied(it) }

    /**
     * Copies the photos of all kept stops from the camera into the job folder. Safe to run
     * again: photos already copied are skipped, half-copied ones are continued.
     */
    fun pullPhotos(onProgress: (PullProgress) -> Unit = {}, cancel: Cancel = Cancel.none(), attempts: Int = 3): PullReport {
        val todo = stopsToPull()
        val already = job.log.keptStops().size - todo.size
        val failed = ArrayList<Pair<StopRecord, String>>()
        var copied = 0
        todo.forEachIndexed { index, stop ->
            cancel.throwIfCancelled()
            val relative = job.localPathFor(stop.fileName)
            val target = job.file(relative)
            var problem: String? = null
            for (attempt in 1..attempts) {
                try {
                    camera.download(stop.fileUrl, target, { bytes, total ->
                        onProgress(PullProgress(index + 1, todo.size, stop.fileName, bytes, total))
                    }, cancel)
                    problem = null
                    break
                } catch (e: CameraException) {
                    problem = e.message ?: e.problem.name
                    if (attempt < attempts) clock.sleep(1000L * attempt)
                }
            }
            if (problem != null) {
                failed += stop to problem
                return@forEachIndexed
            }
            for (url in stop.otherUrls) {
                // Extra files of the same shot (unstitched HDR frames). Nice to have; never a reason to fail the stop.
                runCatching { camera.download(url, File(job.extraDir, OscCamera.fileNameOf(url)), { _, _ -> }, cancel) }
            }
            val bytes = target.length()
            val sha = sha256(target)
            job.update { log ->
                log.copy(stops = log.stops.map { if (it.id == stop.id) it.copy(localPath = relative, localBytes = bytes, sha256 = sha) else it })
            }
            copied++
        }
        return PullReport(copied, already, failed)
    }

    // ------------------------------------------------------------------

    private fun isCopied(stop: StopRecord): Boolean {
        val path = stop.localPath ?: return false
        val file = job.file(path)
        return file.isFile && (stop.localBytes == null || file.length() == stop.localBytes)
    }

    /** Asks the camera for its newest files to get the stop's small picture, size and the camera's own time. */
    private fun addPreview(stop: StopRecord): StopRecord {
        val entry = camera.recentPhotos(3, withThumbnails = true).firstOrNull { it.name == stop.fileName } ?: return stop
        var thumb: String? = null
        val bytes = entry.thumbnail
        if (bytes != null) {
            val file = File(job.thumbsDir, "stop-${stop.id}.jpg")
            file.parentFile?.mkdirs()
            file.writeBytes(bytes)
            thumb = JobFolder.THUMBS + "/" + file.name
        }
        var updated = stop
        job.update { log ->
            log.copy(stops = log.stops.map {
                if (it.id != stop.id) it else it.copy(
                    thumb = thumb,
                    cameraBytes = entry.size,
                    width = entry.width,
                    height = entry.height,
                    cameraDateTimeZone = entry.dateTimeZone,
                ).also { changed -> updated = changed }
            })
        }
        return updated
    }

    companion object {
        /** Turns a reading of the camera's clock into the numbers kept in the job. */
        fun toCheck(reading: CameraClock): ClockCheck {
            val camera = CameraTime.parseOption(reading.dateTime)
            val middle = (reading.before.wallMs + reading.after.wallMs) / 2.0 / 1000.0
            val roundTrip = (reading.after.monoMs - reading.before.monoMs) / 1000.0
            return ClockCheck(
                before = reading.before,
                after = reading.after,
                cameraDateTime = reading.dateTime,
                cameraSysTimestampUs = reading.sysTimestampUs,
                // The camera shows whole seconds: "16:05:41" is anywhere from 41.0 to 41.999, so add half a second.
                cameraMinusPhone = camera?.let { it.toEpochSecond(ZoneOffset.UTC) + 0.5 - middle },
                uncertainty = camera?.let { 0.5 + roundTrip / 2 },
            )
        }

        fun sha256(file: File): String {
            val digest = Hex.sha256()
            FileInputStream(file).use { input -> Hex.update(digest, input, Long.MAX_VALUE) }
            return Hex.of(digest.digest())
        }
    }
}
