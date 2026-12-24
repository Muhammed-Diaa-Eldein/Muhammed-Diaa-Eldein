package com.mantistours.field.core.job

import java.text.Normalizer

/**
 * Client and apartment names become folder names on the phone and on the office computer,
 * and part of the upload address. They are kept as the person typed them (Arabic and
 * English both work), minus the few things a folder name cannot hold.
 */
object Names {
    const val MAX_LENGTH = 80

    enum class Problem { EMPTY, TOO_LONG }

    private val FORBIDDEN = Regex("""[/\\:*?"<>|\u0000-\u001F\u007F]""")

    // Invisible direction marks that Arabic keyboards and copy-paste can leave in the text.
    // Two names that look the same on screen must be the same folder.
    private val INVISIBLE = Regex("[\u200B-\u200F\u202A-\u202E\u2066-\u2069\uFEFF]")
    private val SPACES = Regex("""\s+""")

    // Names Windows will not accept for a folder, whatever the letter case.
    private val WINDOWS_RESERVED = setOf("CON", "PRN", "AUX", "NUL") +
        (1..9).map { "COM$it" } + (1..9).map { "LPT$it" }

    /** The name as it will be stored. An empty result means the text held nothing usable. */
    fun clean(text: String): String {
        var s = Normalizer.normalize(text, Normalizer.Form.NFC)
        s = INVISIBLE.replace(s, "")
        s = FORBIDDEN.replace(s, " ")
        s = SPACES.replace(s, " ").trim()
        // A folder name may not start or end with a dot or a space (Windows drops them silently).
        s = s.trim('.', ' ')
        if (s.uppercase() in WINDOWS_RESERVED) s += "_"
        return s
    }

    fun problem(text: String): Problem? {
        val s = clean(text)
        return when {
            s.isEmpty() -> Problem.EMPTY
            s.length > MAX_LENGTH -> Problem.TOO_LONG
            else -> null
        }
    }
}
