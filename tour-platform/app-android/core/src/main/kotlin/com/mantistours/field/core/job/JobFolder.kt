package com.mantistours.field.core.job

import com.mantistours.field.core.time.secondsBetween
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.file.Files
import java.nio.file.StandardCopyOption

/**
 * One job on the phone: a folder laid out the way the office pipeline expects it.
 *
 * ```
 * <client>/<apartment>/
 *     photos/            the 360 photos, under the camera's own file names
 *     photos_raw/        photos the camera did not stitch (they need stitching at the office)
 *     extra/             further files the camera made for a stop
 *     capture.json       the full record: every stop, all clock readings
 *     job.json           title, client and the room name of each photo
 *     marks.txt          only when switched on, see docs/clocks.md
 *     phone.json         the phone's own notes (what was uploaded): never sent
 *     .thumbs/           small previews: never sent
 * ```
 *
 * Every change goes through [update], which saves at once and replaces files whole, so a
 * crash or a flat battery never leaves a half-written record.
 */
class JobFolder private constructor(val dir: File, initial: CaptureLog) {

    @Volatile
    var log: CaptureLog = initial
        private set

    val photosDir: File get() = File(dir, PHOTOS)
    val rawDir: File get() = File(dir, PHOTOS_RAW)
    val extraDir: File get() = File(dir, EXTRA)
    val thumbsDir: File get() = File(dir, THUMBS)
    val captureFile: File get() = File(dir, CAPTURE_JSON)
    val jobFile: File get() = File(dir, JOB_JSON)
    val marksFile: File get() = File(dir, MarksFile.NAME)
    val phoneFile: File get() = File(dir, PHONE_JSON)

    /** Applies [change] to the record and saves capture.json, job.json and marks.txt. */
    @Synchronized
    fun update(change: (CaptureLog) -> CaptureLog): CaptureLog {
        val next = withHints(change(log))
        save(next)
        log = next
        return next
    }

    @Synchronized
    fun phoneState(): PhoneState =
        if (phoneFile.exists()) {
            try {
                JSON.decodeFromString<PhoneState>(phoneFile.readText(Charsets.UTF_8))
            } catch (_: Exception) {
                PhoneState()
            }
        } else {
            PhoneState()
        }

    @Synchronized
    fun updatePhoneState(change: (PhoneState) -> PhoneState): PhoneState {
        val next = change(phoneState())
        writeWhole(phoneFile, JSON.encodeToString(next))
        return next
    }

    /** Where a stop's photo belongs in the job folder, by its file type. */
    fun localPathFor(fileName: String): String =
        (if (isTourPhoto(fileName)) PHOTOS else PHOTOS_RAW) + "/" + fileName

    fun file(relativePath: String): File = File(dir, relativePath)

    private fun save(next: CaptureLog) {
        dir.mkdirs()
        writeWhole(captureFile, JSON.encodeToString(next))
        writeWhole(jobFile, JSON.encodeToString(jobJson(next)))
        val marks = MarksFile.render(next)
        if (marks == null) marksFile.delete() else writeWhole(marksFile, marks)
    }

    companion object {
        const val PHOTOS = "photos"
        const val PHOTOS_RAW = "photos_raw"
        const val EXTRA = "extra"
        const val THUMBS = ".thumbs"
        const val CAPTURE_JSON = "capture.json"
        const val JOB_JSON = "job.json"
        const val PHONE_JSON = "phone.json"

        val JSON: Json = Json {
            prettyPrint = true
            ignoreUnknownKeys = true
            encodeDefaults = true
        }

        /** The picture types the office pipeline builds a tour from. */
        fun isTourPhoto(fileName: String): Boolean =
            fileName.substringAfterLast('.', "").lowercase() in setOf("jpg", "jpeg", "png")

        fun create(dir: File, log: CaptureLog): JobFolder {
            if (File(dir, CAPTURE_JSON).exists()) throw IOException("This job already exists on the phone.")
            dir.mkdirs()
            if (!dir.isDirectory) throw IOException("The job folder could not be made: $dir")
            val job = JobFolder(dir, log)
            job.update { it }
            return job
        }

        fun open(dir: File): JobFolder {
            val file = File(dir, CAPTURE_JSON)
            val log = try {
                JSON.decodeFromString<CaptureLog>(file.readText(Charsets.UTF_8))
            } catch (e: Exception) {
                throw IOException("The record of this job could not be read (${file.name}): ${e.message}", e)
            }
            if (log.format != CaptureLog.FORMAT) throw IOException("${file.name} is not a job record.")
            if (log.version > CaptureLog.VERSION) throw IOException("This job was made by a newer version of the app.")
            return JobFolder(dir, log)
        }

        /**
         * `job.json` as the pipeline reads it: `title`, `client`, and `labels` with a room
         * name per photo. The pipeline looks a photo up by its full file name and then by
         * the name without its ending, so photos that still have to be stitched at the
         * office (and come back as .jpg) are listed without the ending.
         */
        fun jobJson(log: CaptureLog): JsonObject = buildJsonObject {
            put("title", log.title.ifBlank { log.apartment })
            put("client", log.client)
            put("labels", JsonObject(buildMap {
                for (stop in log.keptStops()) {
                    val label = stop.label.trim()
                    if (label.isEmpty()) continue
                    val key = if (isTourPhoto(stop.fileName)) stop.fileName else stop.fileName.substringBeforeLast('.')
                    put(key, JsonPrimitive(label))
                }
            }))
        }

        private fun withHints(log: CaptureLog): CaptureLog {
            val kept = log.keptStops()
            val checks = log.clockChecks.mapNotNull { it.cameraMinusPhone }.sorted()
            val start = log.scanStart
            val offsets = if (start == null) emptyList() else kept.mapNotNull { stop ->
                stop.pipelineCameraTime?.let { secondsBetween(start, stop.requested) - it }
            }.sorted()
            return log.copy(
                hints = Hints(
                    photos = kept.size,
                    cameraMinusPhone = median(checks),
                    clockOffsetIfScanStartsAtZero = median(offsets),
                    phoneRestarted = start != null && kept.any { it.requested.boot != start.boot },
                ),
            )
        }

        private fun median(sorted: List<Double>): Double? = when {
            sorted.isEmpty() -> null
            sorted.size % 2 == 1 -> sorted[sorted.size / 2]
            else -> (sorted[sorted.size / 2 - 1] + sorted[sorted.size / 2]) / 2
        }

        /**
         * Writes to a temporary file first and then swaps it in, so the old file survives a crash mid-write.
         * A file that already says the same is left alone, so that it does not look changed (and get sent again).
         */
        fun writeWhole(target: File, text: String) {
            val bytes = text.toByteArray(Charsets.UTF_8)
            if (target.isFile && target.length() == bytes.size.toLong() && target.readBytes().contentEquals(bytes)) return
            target.parentFile?.mkdirs()
            val tmp = File(target.parentFile, target.name + ".tmp")
            FileOutputStream(tmp).use { out ->
                out.write(bytes)
                out.fd.sync()
            }
            try {
                Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
            } catch (_: java.nio.file.AtomicMoveNotSupportedException) {
                Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
            }
        }
    }
}
