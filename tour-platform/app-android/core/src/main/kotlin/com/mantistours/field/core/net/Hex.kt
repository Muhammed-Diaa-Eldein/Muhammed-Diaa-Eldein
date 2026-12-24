package com.mantistours.field.core.net

import java.io.InputStream
import java.security.MessageDigest

object Hex {
    private val DIGITS = "0123456789abcdef".toCharArray()

    /** Lower-case hexadecimal, the same on every phone whatever its language. */
    fun of(bytes: ByteArray): String {
        val out = CharArray(bytes.size * 2)
        for (i in bytes.indices) {
            val v = bytes[i].toInt() and 0xFF
            out[i * 2] = DIGITS[v ushr 4]
            out[i * 2 + 1] = DIGITS[v and 0x0F]
        }
        return String(out)
    }

    fun sha256(): MessageDigest = MessageDigest.getInstance("SHA-256")

    /** Feeds exactly [count] bytes of [input] to [digest]. Returns how many were really there. */
    fun update(digest: MessageDigest, input: InputStream, count: Long, buffer: ByteArray = ByteArray(64 * 1024)): Long {
        var left = count
        while (left > 0) {
            val n = input.read(buffer, 0, minOf(buffer.size.toLong(), left).toInt())
            if (n < 0) break
            digest.update(buffer, 0, n)
            left -= n
        }
        return count - left
    }
}
