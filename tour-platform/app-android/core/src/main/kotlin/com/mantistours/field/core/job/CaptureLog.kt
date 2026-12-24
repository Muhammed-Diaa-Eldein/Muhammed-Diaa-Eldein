package com.mantistours.field.core.job

import com.mantistours.field.core.time.Stamp
import kotlinx.serialization.Serializable

/**
 * Everything the phone knows about one job, saved as `capture.json` in the job folder and
 * sent to the office with the photos. The layout is described in `docs/job-folder.md`.
 */
@Serializable
data class CaptureLog(
    val format: String = FORMAT,
    val version: Int = VERSION,
    val client: String,
    val apartment: String,
    val title: String = "",
    val createdUtc: String,
    /** App name and version that wrote the file. */
    val app: String = "",
    /** Phone make and model. */
    val phone: String = "",
    val camera: CameraRecord? = null,
    /** When the operator tapped "I started the scanner", if they did. */
    val scanStart: Stamp? = null,
    val marks: MarksSetting = MarksSetting(),
    val clockChecks: List<ClockCheck> = emptyList(),
    val stops: List<StopRecord> = emptyList(),
    val nextStopId: Int = 1,
    /** Numbers worked out from the record, to save the office the arithmetic. Rewritten on every save. */
    val hints: Hints = Hints(),
) {
    /** The stops that count, in the order they were taken. */
    fun keptStops(): List<StopRecord> = stops.filter { it.status == StopStatus.KEPT }.sortedBy { it.id }

    companion object {
        const val FORMAT = "mantis-capture"
        const val VERSION = 1
    }
}

@Serializable
data class CameraRecord(
    /** `osc`, `demo`, later the native SDK. */
    val driver: String,
    val manufacturer: String = "",
    val model: String = "",
    val serialNumber: String = "",
    val firmwareVersion: String = "",
    val captureMode: String? = null,
    val hdr: String? = null,
    val stitching: String? = null,
    val selfTimerSeconds: Int? = null,
    val notes: List<String> = emptyList(),
)

enum class StopStatus {
    /** Part of the tour. */
    KEPT,

    /** Taken again; the newer photo replaces it. */
    RETAKEN,

    /** Removed by the operator. */
    DELETED,
}

@Serializable
data class StopRecord(
    /** Counts up through the job and is never reused, so it also gives the order. */
    val id: Int,
    val status: StopStatus = StopStatus.KEPT,
    /** The operator's note for the stop, usually the room. */
    val label: String = "",

    // --- the phone's clocks ---
    /** Just before the phone asked the camera to shoot. */
    val requested: Stamp,
    /** When the camera's first answer arrived. */
    val accepted: Stamp,
    /** When the camera reported the photo saved. */
    val done: Stamp,
    /** [requested] as text, for people: `2026-12-24T08:15:00.123Z`. */
    val requestedUtc: String,
    /** The phone's time zone at that moment, seconds east of UTC. */
    val utcOffsetSeconds: Int,

    // --- the camera's side ---
    val driver: String,
    val commandId: String? = null,
    /** The photo's name on the camera. Its date and time come from the camera's clock. */
    val fileName: String,
    val fileUrl: String,
    /** Other files the camera made for the same shot. */
    val otherUrls: List<String> = emptyList(),
    /** The camera's own time for the file, as it sent it. */
    val cameraDateTimeZone: String? = null,
    /** The number the office pipeline reads from [fileName] as "camera time". */
    val pipelineCameraTime: Double? = null,
    val width: Int? = null,
    val height: Int? = null,
    val cameraBytes: Long? = null,
    val modeFixed: Boolean = false,

    // --- the copy on the phone ---
    /** Where the photo is inside the job folder, once copied from the camera. */
    val localPath: String? = null,
    val localBytes: Long? = null,
    val sha256: String? = null,
    /** Small preview inside the job folder (not uploaded). */
    val thumb: String? = null,
)

/** One comparison of the camera's clock with the phone's. */
@Serializable
data class ClockCheck(
    val before: Stamp,
    val after: Stamp,
    /** `YYYY:MM:DD HH:MM:SS` exactly as the camera sent it. */
    val cameraDateTime: String? = null,
    val cameraSysTimestampUs: Long? = null,
    /**
     * Camera clock minus phone clock in seconds, where the camera's digits are read as UTC
     * (the way the office pipeline reads file names). It therefore includes the time zone:
     * a camera set to Cairo time shows about +7200 or +10800 here.
     */
    val cameraMinusPhone: Double? = null,
    /** How far off [cameraMinusPhone] can be: the camera only tells whole seconds, plus the time the question took. */
    val uncertainty: Double? = null,
)

/** Whether and how `marks.txt` is written. See `docs/clocks.md`. */
@Serializable
data class MarksSetting(
    val base: MarksBase = MarksBase.OFF,
    /** For [MarksBase.SINCE_SCAN_START]: what the scanner's clock read when the scan started. */
    val scannerAtStart: Double = 0.0,
    /** For [MarksBase.PHONE_CLOCK]: scanner clock minus phone clock, in seconds. */
    val scannerMinusPhone: Double = 0.0,
)

enum class MarksBase {
    /** No marks.txt. The office matches photos by time or by order. */
    OFF,

    /** Seconds since the operator tapped "I started the scanner". */
    SINCE_SCAN_START,

    /** The phone's calendar clock, as seconds since 1970 UTC. */
    PHONE_CLOCK,
}

@Serializable
data class Hints(
    val photos: Int = 0,
    /** Median of the clock checks. */
    val cameraMinusPhone: Double? = null,
    /**
     * A value for the pipeline's `--clock-offset` (scanner time = camera time + offset),
     * right only if the scan path's time starts at 0 at the moment the operator tapped
     * "I started the scanner". Good to a few seconds; meant for choosing between
     * candidates when the pipeline says the photo times fit in more than one way.
     */
    val clockOffsetIfScanStartsAtZero: Double? = null,
    /** True when some intervals had to fall back to the calendar clock because the phone restarted. */
    val phoneRestarted: Boolean = false,
)
