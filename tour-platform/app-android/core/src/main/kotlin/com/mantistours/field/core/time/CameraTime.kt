package com.mantistours.field.core.time

import java.time.DateTimeException
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException
import java.util.Locale

/**
 * The time formats of the camera and of the office pipeline.
 *
 * The camera writes its own clock into three places:
 *  - the photo's file name, `IMG_YYYYMMDD_HHMMSS_00_nnn.jpg` (whole seconds, no time zone);
 *  - the `_dateTime` option, `YYYY:MM:DD HH:MM:SS` (no time zone);
 *  - `dateTimeZone` in the file list, `YYYY:MM:DD HH:MM:SS+HH:MM`.
 *
 * The office pipeline (`pipeline/mantis_tour/photos.py`) reads the digits in the file
 * name as if they were UTC. That is deliberate: it only needs a clock that runs at the
 * right speed, and works out the constant difference to the scanner's clock by itself.
 */
object CameraTime {
    private val NAME_TIME = Regex("""(\d{8})_(\d{6})""")
    private val OPTION = DateTimeFormatter.ofPattern("yyyy:MM:dd HH:mm:ss", Locale.ROOT)
    private val OPTION_ZONE = DateTimeFormatter.ofPattern("yyyy:MM:dd HH:mm:ssxxx", Locale.ROOT)
    private val NAME = DateTimeFormatter.ofPattern("yyyyMMdd_HHmmss", Locale.ROOT)

    /** The date and time written in a photo's file name, or null when there is none. */
    fun fromFileName(name: String): LocalDateTime? {
        val m = NAME_TIME.find(name) ?: return null
        val d = m.groupValues[1]
        val t = m.groupValues[2]
        return try {
            val year = d.substring(0, 4).toInt()
            if (year < 1) return null
            LocalDateTime.of(
                year, d.substring(4, 6).toInt(), d.substring(6, 8).toInt(),
                t.substring(0, 2).toInt(), t.substring(2, 4).toInt(), t.substring(4, 6).toInt(),
            )
        } catch (_: DateTimeException) {
            null
        }
    }

    /**
     * The number the office pipeline will use as this photo's "camera time": the digits of
     * the file name read as UTC, in seconds since 1970. Mirrors `_time_from_name` in photos.py.
     */
    fun pipelineSeconds(name: String): Double? =
        fromFileName(name)?.toEpochSecond(ZoneOffset.UTC)?.toDouble()

    /** `2023:03:23 16:05:41` */
    fun parseOption(text: String?): LocalDateTime? {
        val s = text?.trim().orEmpty()
        if (s.isEmpty()) return null
        return try {
            LocalDateTime.parse(s, OPTION)
        } catch (_: DateTimeParseException) {
            parseWithZone(s)?.toLocalDateTime()
        }
    }

    /** `2018:01:06 18:02:14+08:00` */
    fun parseWithZone(text: String?): OffsetDateTime? {
        val s = text?.trim().orEmpty()
        if (s.isEmpty()) return null
        return try {
            OffsetDateTime.parse(s, OPTION_ZONE)
        } catch (_: DateTimeParseException) {
            null
        }
    }

    fun formatOption(time: LocalDateTime): String = OPTION.format(time)

    fun formatWithZone(time: OffsetDateTime): String = OPTION_ZONE.format(time)

    /** The stem the camera would give a photo taken at [time]: `IMG_20261224_101500`. */
    fun fileStem(time: LocalDateTime): String = "IMG_" + NAME.format(time)

    /** `2026-12-24T08:15:00.123Z` */
    fun isoUtc(wallMs: Long): String = Instant.ofEpochMilli(wallMs).toString()
}
