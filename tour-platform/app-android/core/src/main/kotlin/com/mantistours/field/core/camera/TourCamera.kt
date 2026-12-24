package com.mantistours.field.core.camera

import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.Stamp
import java.io.File
import java.time.OffsetDateTime

/**
 * Everything the app needs from a 360 camera.
 *
 * Today there is one real implementation, [com.mantistours.field.core.camera.osc.OscCamera],
 * which speaks Insta360's Open Spherical Camera HTTP protocol over the camera's own Wi-Fi,
 * and [DemoCamera] for practising without a camera. When the company receives Insta360's
 * native Camera SDK, a third class implementing this interface is all that has to be
 * written: nothing above this interface knows which one it is talking to.
 *
 * All calls block and must be made off the main thread. A camera object is used by one
 * thread at a time; implementations still guard against overlapping requests, because the
 * camera must never be sent a command before it has answered the previous one.
 */
interface TourCamera {
    /** Short name of the implementation, written into the capture record: `osc`, `demo`. */
    val driver: String

    /** Says hello to the camera and returns who it is. Fails when it is not there. */
    fun connect(): CameraIdentity

    /** Battery, memory card and free space. */
    fun status(): CameraStatus

    /**
     * Puts the camera in photo mode with the wanted settings, as far as it supports them,
     * and reports what it really ended up with.
     */
    fun prepareStills(want: StillSettings): StillSetup

    /**
     * Takes one 360 photo and waits until the camera has saved it.
     * [onProgress] receives 0.0 to 1.0 while the camera works.
     */
    fun takePhoto(onProgress: (Double) -> Unit = {}, cancel: Cancel = Cancel.none()): Shot

    /** The newest photos on the card, newest first, with small preview pictures when asked. */
    fun recentPhotos(count: Int, withThumbnails: Boolean = true): List<CameraFile>

    /**
     * Copies one file from the camera to [target]. A copy that was interrupted earlier is
     * continued when the camera allows it. Returns the size of the finished file.
     * [onProgress] receives (bytes so far, total bytes or -1 when unknown).
     */
    fun download(url: String, target: File, onProgress: (Long, Long) -> Unit = { _, _ -> }, cancel: Cancel = Cancel.none()): Long

    /** Removes files from the camera's card. */
    fun delete(urls: List<String>)

    /** Reads the camera's own clock, together with the phone's clock at that moment. */
    fun readClock(): CameraClock

    /**
     * Tries to set the camera's clock. Cameras are free to refuse; nothing in the app
     * depends on this succeeding.
     */
    fun trySetClock(to: OffsetDateTime): ClockSetResult

    /** Lets go of the camera. Safe to call more than once. */
    fun close() {}
}

data class CameraIdentity(
    val manufacturer: String,
    val model: String,
    val serialNumber: String,
    val firmwareVersion: String,
    val apiLevels: List<Int> = emptyList(),
)

enum class CardState { OK, NO_CARD, FULL, BAD_FORMAT, WRITE_PROTECTED, OTHER_ERROR, UNKNOWN }

data class CameraStatus(
    /** 0 to 100, or null when the camera did not say. */
    val batteryPercent: Int?,
    val charging: Boolean?,
    val card: CardState,
    val totalBytes: Long?,
    val freeBytes: Long?,
    val storageUri: String? = null,
)

data class StillSettings(
    /** Ask for an HDR photo. Only switched on when the camera merges the exposures itself. */
    val hdr: Boolean = false,
    /** Ask the camera to stitch the two lenses into one finished 360 picture. */
    val stitchInCamera: Boolean = true,
)

/** Things the operator or the office should know about how the camera is set. */
enum class SetupNote {
    /** The camera does not offer in-camera stitching: the photos must be stitched at the office. */
    STITCHING_NOT_OFFERED,

    /** HDR was asked for but the camera does not offer it. */
    HDR_NOT_OFFERED,

    /** HDR was left off, because without in-camera stitching it produces several files per stop. */
    HDR_NEEDS_STITCHING,

    /** The camera's own self-timer is on and could not be switched off; photos are taken later than recorded. */
    SELF_TIMER_ON,

    /** The camera refused the settings; it stays as it was set by hand. */
    SETTINGS_REFUSED,
}

data class StillSetup(
    val captureMode: String?,
    val hdr: String?,
    val stitching: String?,
    val selfTimerSeconds: Int?,
    val notes: Set<SetupNote>,
)

/** One finished photo, with the phone's clocks read at each step. */
data class Shot(
    /** Address of the picture the tour will use. */
    val primaryUrl: String,
    /** Every file the camera made for this shot (more than one for unstitched HDR). */
    val urls: List<String>,
    val commandId: String?,
    /** Just before the phone asked the camera to shoot. */
    val requested: Stamp,
    /** When the camera's first answer arrived. */
    val accepted: Stamp,
    /** When the camera reported the photo saved. */
    val done: Stamp,
    /** How many times the camera was asked "are you done?". */
    val polls: Int,
    /** True when the camera first refused because it was not in photo mode, and the app fixed that. */
    val modeFixed: Boolean = false,
)

class CameraFile(
    val name: String,
    val url: String,
    val size: Long?,
    val width: Int?,
    val height: Int?,
    /** The camera's time for the file, as it sent it: `2018:01:06 18:02:14+08:00`. */
    val dateTimeZone: String?,
    /** A small JPEG, or null. */
    val thumbnail: ByteArray?,
)

/** A reading of the camera's clock, bracketed by two readings of the phone's. */
data class CameraClock(
    val before: Stamp,
    val after: Stamp,
    /** `YYYY:MM:DD HH:MM:SS` on the camera's clock, as the camera sent it. Null when it would not say. */
    val dateTime: String?,
    /** The camera's `_sysTimestamp` in microseconds, as sent. Its starting point is not documented. */
    val sysTimestampUs: Long?,
)

data class ClockSetResult(
    val accepted: Boolean,
    /** Which option the camera accepted, when it did. */
    val option: String? = null,
    /** Camera clock minus the wanted time, read back afterwards, in seconds. */
    val readBackErrorSeconds: Double? = null,
    val detail: String? = null,
)

/** What went wrong, in terms the screen can explain. */
enum class CameraProblem {
    /** No answer: wrong Wi-Fi, camera off or asleep. */
    NOT_REACHABLE,

    /** Something answered, but not like a 360 camera. */
    NOT_A_CAMERA,

    /** The camera has never been activated in Insta360's own app. */
    NOT_ACTIVATED,

    /** The camera is busy or in the wrong mode and would not take the photo. */
    NOT_READY,

    NO_CARD,
    CARD_FULL,

    /** The camera started but never said it finished. */
    TOOK_TOO_LONG,

    /** The camera answered in a way this app does not understand. */
    UNEXPECTED_ANSWER,

    /** The camera said no; [CameraException.code] has its reason. */
    REFUSED,
}

class CameraException(
    val problem: CameraProblem,
    message: String,
    /** The camera's own error code, e.g. `disabledCommand`. */
    val code: String? = null,
    cause: Throwable? = null,
) : Exception(message, cause)
