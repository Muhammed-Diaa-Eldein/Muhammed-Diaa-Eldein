package com.mantistours.field.core.net

import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.CancelledException
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.file.Files
import java.nio.file.StandardCopyOption

/** Copies a file over HTTP straight to disk, continuing an earlier unfinished copy when the server allows it. */
object HttpDownload {
    private const val BUFFER = 64 * 1024

    /** Where an unfinished copy of [target] is kept. */
    fun partFile(target: File): File = File(target.parentFile, target.name + ".part")

    /**
     * Downloads [url] to [target] and returns the file's size.
     *
     * Bytes are written to `<name>.part` and the file is renamed only when it is complete,
     * so a file with the final name is always whole. If a `.part` file is already there, the
     * server is asked for the rest only (`Range`); a server that ignores this simply sends
     * everything again.
     */
    fun fetch(
        http: OkHttpClient,
        url: HttpUrl,
        target: File,
        headers: Map<String, String> = emptyMap(),
        onProgress: (Long, Long) -> Unit = { _, _ -> },
        cancel: Cancel = Cancel.none(),
    ): Long {
        target.parentFile?.mkdirs()
        val part = partFile(target)
        fetchInto(http, url, part, headers, onProgress, cancel, allowRestart = true)
        Files.move(part.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
        return target.length()
    }

    private fun fetchInto(
        http: OkHttpClient,
        url: HttpUrl,
        part: File,
        headers: Map<String, String>,
        onProgress: (Long, Long) -> Unit,
        cancel: Cancel,
        allowRestart: Boolean,
    ) {
        cancel.throwIfCancelled()
        val have = if (part.exists()) part.length() else 0L
        val request = Request.Builder().url(url).apply {
            for ((name, value) in headers) header(name, value)
            if (have > 0) header("Range", "bytes=$have-")
        }.build()
        val call = http.newCall(request)
        val unhook = cancel.onCancel { call.cancel() }
        try {
            call.execute().use { response ->
                if (response.code == 416 && have > 0 && allowRestart) {
                    // The server has nothing after what is on disk. That copy cannot be trusted: start over.
                    part.delete()
                    return fetchInto(http, url, part, headers, onProgress, cancel, allowRestart = false)
                }
                if (!response.isSuccessful) throw IOException("The file could not be fetched (HTTP ${response.code})")
                val resumed = response.code == 206 && have > 0 && rangeStart(response) == have
                if (response.code == 206 && !resumed) throw IOException("The server sent a different part of the file than was asked for")
                val start = if (resumed) have else 0L
                val body = response.body ?: throw IOException("The server sent no file")
                val remaining = body.contentLength()
                val total = rangeTotal(response) ?: if (remaining >= 0) start + remaining else -1L
                var written = start
                onProgress(written, total)
                FileOutputStream(part, resumed).use { out ->
                    val input = body.byteStream()
                    val buffer = ByteArray(BUFFER)
                    while (true) {
                        if (cancel.isCancelled) throw CancelledException()
                        val n = input.read(buffer)
                        if (n < 0) break
                        out.write(buffer, 0, n)
                        written += n
                        onProgress(written, total)
                    }
                    out.fd.sync()
                }
                if (total >= 0 && written != total) throw IOException("The copy stopped early ($written of $total bytes)")
            }
        } catch (e: IOException) {
            if (cancel.isCancelled) throw CancelledException()
            throw e
        } finally {
            unhook()
        }
    }

    // Content-Range: bytes 1000-1999/2000
    private val CONTENT_RANGE = Regex("""bytes\s+(\d+)-(\d+)/(\d+|\*)""")

    private fun rangeStart(response: Response): Long? =
        response.header("Content-Range")?.let { CONTENT_RANGE.find(it) }?.groupValues?.get(1)?.toLongOrNull()

    private fun rangeTotal(response: Response): Long? =
        response.header("Content-Range")?.let { CONTENT_RANGE.find(it) }?.groupValues?.get(3)?.toLongOrNull()
}
