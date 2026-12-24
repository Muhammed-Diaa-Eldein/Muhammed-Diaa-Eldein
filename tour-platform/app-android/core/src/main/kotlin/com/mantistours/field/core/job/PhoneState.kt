package com.mantistours.field.core.job

import kotlinx.serialization.Serializable

/** The phone's own notes about a job. Saved as `phone.json`; never sent to the office. */
@Serializable
data class PhoneState(
    /** The scanner's files the operator picked. They stay where they are; only their address is kept. */
    val attachments: List<Attachment> = emptyList(),
    /** Files the office has confirmed, by their path in the job. */
    val uploaded: Map<String, UploadedFile> = emptyMap(),
    /** The office server these notes are about. A different server starts from nothing. */
    val server: String? = null,
    /** When the office was told the job is complete. */
    val finishedUtc: String? = null,
)

@Serializable
data class Attachment(
    /** Name in the job folder at the office: `trajectory.txt`, `cloud.laz` ... */
    val remotePath: String,
    /** Where the file is on the phone: a `content://` address from the file picker, or a file path. */
    val source: String,
    /** The file's own name, shown on screen. */
    val displayName: String,
    val size: Long,
    val kind: ScannerFileKind,
)

@Serializable
data class UploadedFile(
    val size: Long,
    /** What the file looked like when it was sent; a changed file is sent again. */
    val fingerprint: String,
    val sha256: String? = null,
    val doneUtc: String,
)

/** What a file from the scanner is, which decides its name in the job folder. */
enum class ScannerFileKind {
    /** The scanner's path. */
    TRAJECTORY,

    /** The point cloud. */
    CLOUD,

    /** Where the camera sits on the scanner. */
    RIG,

    /** The scanner's own record of button presses. */
    SCANNER_MARKS,

    /** Anything else worth sending along. */
    OTHER;

    /** The name the office pipeline looks for. */
    fun remotePath(originalName: String): String {
        val ending = originalName.substringAfterLast('.', "").lowercase()
        return when (this) {
            TRAJECTORY -> "trajectory.txt"
            CLOUD -> "cloud." + (if (ending in CLOUD_ENDINGS) ending else "ply")
            RIG -> "rig.json"
            SCANNER_MARKS -> "controlpoint.txt"
            OTHER -> JobFolder.EXTRA + "/" + Names.clean(originalName).ifEmpty { "file" }
        }
    }

    companion object {
        val CLOUD_ENDINGS = setOf("ply", "las", "laz", "xyz")

        /** A first guess from the file's name; the operator can change it. Null when the name gives no clue. */
        fun guess(fileName: String): ScannerFileKind? {
            val name = fileName.lowercase()
            val ending = name.substringAfterLast('.', "")
            return when {
                ending in CLOUD_ENDINGS -> CLOUD
                ending == "json" && "rig" in name -> RIG
                "traj" in name || "pose" in name || "path" in name || ending == "tum" -> TRAJECTORY
                "control" in name || "mark" in name -> SCANNER_MARKS
                else -> null
            }
        }
    }
}
