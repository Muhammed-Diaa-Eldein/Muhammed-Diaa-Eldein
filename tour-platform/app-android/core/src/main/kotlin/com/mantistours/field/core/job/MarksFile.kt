package com.mantistours.field.core.job

import com.mantistours.field.core.time.CameraTime
import com.mantistours.field.core.time.sameBoot
import com.mantistours.field.core.time.secondsBetween
import java.util.Locale

/**
 * Writes `marks.txt` for the office pipeline and reads it back the way the pipeline does.
 *
 * The pipeline's reader (`read_marks` in `pipeline/mantis_tour/photos.py`) takes the first
 * number on every line that is not empty and does not start with `#`, after turning
 * commas into spaces, and skips lines whose first word is not a number. So each line here
 * starts with the time, and everything after it is for people.
 *
 * The pipeline expects that time on the scanner's clock, which the phone cannot read. What
 * the phone can do is described by [MarksSetting]; `docs/clocks.md` explains when each
 * choice is right.
 */
object MarksFile {
    const val NAME = "marks.txt"

    /** The text of marks.txt, or null when no marks should be written for this job. */
    fun render(log: CaptureLog): String? {
        val stops = log.keptStops()
        val times: List<Double> = when (log.marks.base) {
            MarksBase.OFF -> return null
            MarksBase.SINCE_SCAN_START -> {
                val start = log.scanStart ?: return null
                stops.map { log.marks.scannerAtStart + secondsBetween(start, it.requested) }
            }
            MarksBase.PHONE_CLOCK -> stops.map { it.requested.wallMs / 1000.0 + log.marks.scannerMinusPhone }
        }
        val sb = StringBuilder()
        sb.append("# Mantis Tours field app: one line per photo stop.\n")
        sb.append("# The first number on each line is the moment the phone asked the camera to shoot,\n")
        when (log.marks.base) {
            MarksBase.SINCE_SCAN_START -> {
                sb.append("# in seconds since the operator tapped \"I started the scanner\" on the phone")
                if (log.marks.scannerAtStart != 0.0) sb.append(", plus ").append(number(log.marks.scannerAtStart))
                sb.append(".\n")
                val start = log.scanStart!!
                sb.append("# Scanner started (phone clock): ").append(CameraTime.isoUtc(start.wallMs)).append("\n")
                if (stops.any { !sameBoot(start, it.requested) }) {
                    sb.append("# Warning: the phone was restarted during the job, so some lines use the calendar clock.\n")
                }
            }
            MarksBase.PHONE_CLOCK -> {
                sb.append("# on the phone's clock, in seconds since 1970-01-01 UTC")
                if (log.marks.scannerMinusPhone != 0.0) sb.append(", plus ").append(number(log.marks.scannerMinusPhone))
                sb.append(".\n")
            }
            MarksBase.OFF -> Unit
        }
        sb.append("# seconds  stop  photo  phone-time-utc  note\n")
        stops.forEachIndexed { index, stop ->
            sb.append(number(times[index]))
                .append(' ').append(index + 1)
                .append(' ').append(oneLine(stop.fileName))
                .append(' ').append(stop.requestedUtc)
            val note = oneLine(stop.label)
            if (note.isNotEmpty()) sb.append(' ').append(note)
            sb.append('\n')
        }
        return sb.toString()
    }

    /**
     * The same rules as the pipeline's `read_marks`, for checking a file on the phone.
     * (The tests also hand the file to the real Python function.)
     */
    fun parseLikePipeline(text: String): List<Double> {
        val marks = ArrayList<Double>()
        for (raw in text.lines()) {
            val line = raw.trim()
            if (line.isEmpty() || line.startsWith("#")) continue
            val first = line.replace(",", " ").split(Regex("\\s+")).firstOrNull() ?: continue
            first.toDoubleOrNull()?.let { marks.add(it) }
        }
        return marks.sorted()
    }

    // Python's splitlines() also breaks a line at these rarer characters. A note must never start a new line,
    // or a room called "2 beds" could be read as a mark.
    private val LINE_BREAKS = Regex("[\\u0000-\\u001F\\u007F\\u0085\\u2028\\u2029]+")

    private fun oneLine(text: String): String = LINE_BREAKS.replace(text, " ").trim()

    private fun number(value: Double): String = String.format(Locale.ROOT, "%.3f", value)
}
