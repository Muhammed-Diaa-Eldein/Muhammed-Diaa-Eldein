package com.mantistours.field.state

import android.content.Context
import com.mantistours.field.R
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/** "1.4 GB", "31 MB", "12 KB": short, with Western digits in both languages. */
fun formatBytes(context: Context, bytes: Long): String {
    val kb = 1024.0
    val mb = kb * 1024
    val gb = mb * 1024
    return when {
        bytes >= gb -> context.getString(R.string.unit_gb, String.format(Locale.ROOT, "%.1f", bytes / gb))
        bytes >= 10 * mb -> context.getString(R.string.unit_mb, String.format(Locale.ROOT, "%.0f", bytes / mb))
        bytes >= mb -> context.getString(R.string.unit_mb, String.format(Locale.ROOT, "%.1f", bytes / mb))
        else -> context.getString(R.string.unit_kb, String.format(Locale.ROOT, "%.0f", bytes / kb))
    }
}

private val CLOCK: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm:ss", Locale.ROOT)
private val DAY: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd  HH:mm", Locale.ROOT)

/** The time of day on the phone's clock, e.g. 10:15:02. */
fun clockTime(wallMs: Long): String = CLOCK.format(Instant.ofEpochMilli(wallMs).atZone(ZoneId.systemDefault()))

/** Day and time of an ISO instant such as 2026-12-24T08:15:00Z, in the phone's time zone. */
fun dayAndTime(isoUtc: String): String = try {
    DAY.format(Instant.parse(isoUtc).atZone(ZoneId.systemDefault()))
} catch (_: Exception) {
    isoUtc
}

/** "about 2 h", "about 3 min": how far off a clock is, in words short enough for a warning. */
fun roughDuration(seconds: Double): String {
    val s = kotlin.math.abs(seconds)
    return when {
        s >= 36 * 3600 -> String.format(Locale.ROOT, "%.0f d", s / 86400)
        s >= 5400 -> String.format(Locale.ROOT, "%.0f h", s / 3600)
        else -> String.format(Locale.ROOT, "%.0f min", s / 60)
    }
}
