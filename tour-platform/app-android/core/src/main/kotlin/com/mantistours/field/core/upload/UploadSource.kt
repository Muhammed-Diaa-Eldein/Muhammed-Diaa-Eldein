package com.mantistours.field.core.upload

import java.io.File
import java.io.FileInputStream
import java.io.IOException
import java.io.InputStream

/**
 * One file to send. The uploader reads it in pieces and never holds more than one piece
 * in memory, so a multi-gigabyte point cloud is no different from a small text file.
 */
interface UploadSource {
    /** Where the file goes inside the job at the office: `photos/IMG_....jpg`, `cloud.laz`. */
    val remotePath: String

    /** Size in bytes. */
    val length: Long

    /** Changes when the file's content may have changed (size and time of last change). */
    val fingerprint: String

    /** Opens the file positioned at byte [offset]. The caller closes the stream. */
    fun open(offset: Long): InputStream
}

class FileSource(override val remotePath: String, val file: File) : UploadSource {
    override val length: Long get() = file.length()
    override val fingerprint: String get() = "${file.length()}:${file.lastModified()}"

    override fun open(offset: Long): InputStream {
        val input = FileInputStream(file)
        try {
            if (offset > 0) input.channel.position(offset)
        } catch (e: IOException) {
            input.close()
            throw e
        }
        return input
    }
}
