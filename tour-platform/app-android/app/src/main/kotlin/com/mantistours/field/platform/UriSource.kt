package com.mantistours.field.platform

import android.content.Context
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import com.mantistours.field.core.upload.UploadSource
import java.io.FileNotFoundException
import java.io.IOException
import java.io.InputStream

/**
 * A file the operator picked with the phone's file picker (a point cloud can be several
 * gigabytes, so it is read where it lies and never copied into the app).
 */
class UriSource(
    private val context: Context,
    override val remotePath: String,
    private val uri: Uri,
    private val sizeWhenPicked: Long,
) : UploadSource {

    private val facts: Facts by lazy { describe(context, uri) ?: Facts("", sizeWhenPicked, 0) }

    override val length: Long get() = if (facts.size >= 0) facts.size else sizeWhenPicked

    override val fingerprint: String get() = "$length:${facts.modified}:$uri"

    override fun open(offset: Long): InputStream {
        val descriptor = try {
            context.contentResolver.openFileDescriptor(uri, "r")
        } catch (e: FileNotFoundException) {
            throw IOException("The file is no longer there: $remotePath", e)
        } catch (e: SecurityException) {
            throw IOException("The phone may no longer read this file: $remotePath", e)
        } ?: throw IOException("The file could not be opened: $remotePath")
        val input = ParcelFileDescriptor.AutoCloseInputStream(descriptor)
        try {
            if (offset > 0) {
                try {
                    input.channel.position(offset)          // a real file: jump straight there
                } catch (_: IOException) {
                    var left = offset                        // a stream: read past the start
                    val scratch = ByteArray(64 * 1024)
                    while (left > 0) {
                        val n = input.read(scratch, 0, minOf(left, scratch.size.toLong()).toInt())
                        if (n < 0) throw IOException("The file is shorter than it was: $remotePath")
                        left -= n
                    }
                }
            }
            return input
        } catch (e: IOException) {
            input.close()
            throw e
        }
    }

    class Facts(val name: String, val size: Long, val modified: Long)

    companion object {
        /** Name, size and last change of a picked file; null when it cannot be read any more. */
        fun describe(context: Context, uri: Uri): Facts? {
            try {
                context.contentResolver.query(uri, null, null, null, null)?.use { cursor ->
                    if (!cursor.moveToFirst()) return null
                    val nameAt = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    val sizeAt = cursor.getColumnIndex(OpenableColumns.SIZE)
                    val changedAt = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
                    return Facts(
                        name = if (nameAt >= 0 && !cursor.isNull(nameAt)) cursor.getString(nameAt) else "",
                        size = if (sizeAt >= 0 && !cursor.isNull(sizeAt)) cursor.getLong(sizeAt) else -1,
                        modified = if (changedAt >= 0 && !cursor.isNull(changedAt)) cursor.getLong(changedAt) else 0,
                    )
                }
            } catch (_: Exception) {
                // Fall through: the file cannot be read any more.
            }
            return null
        }
    }
}
