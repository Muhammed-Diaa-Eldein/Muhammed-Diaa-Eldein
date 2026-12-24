package com.mantistours.field.core.upload

import com.mantistours.field.core.net.Hex
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.Clock
import com.mantistours.field.core.time.JvmClock
import java.io.IOException
import java.io.InputStream
import java.security.MessageDigest

class UploadReceipt(
    val remotePath: String,
    val size: Long,
    /** Checksum of the whole file. Null only when the office already had the file and it was not read again. */
    val sha256: String?,
    /** How much the office already had when this run began. */
    val resumedFrom: Long,
    /** Bytes sent in this run. */
    val sent: Long,
)

/**
 * Sends one file in pieces and can always pick up where it stopped.
 *
 * Before sending anything it asks the office how many bytes it already holds, and
 * continues from there. If the connection drops, it waits a little, asks again and goes
 * on; if the office says the phone is wrong about the position (409), the office's number
 * wins. The last piece carries a SHA-256 checksum of the whole file, so the office can
 * tell that what arrived is what left the phone.
 *
 * Memory: one buffer of [chunkBytes] (4 MB by default), whatever the size of the file.
 */
class ResumableUploader(
    private val api: OfficeApi,
    private val clock: Clock = JvmClock,
    chunkBytes: Int = DEFAULT_CHUNK,
    /** Failures in a row, with nothing getting through in between, before giving up for now. */
    private val patience: Int = 6,
) {
    private val firstChunk = chunkBytes.coerceIn(MIN_CHUNK, MAX_CHUNK)

    fun upload(
        client: String,
        apartment: String,
        source: UploadSource,
        onProgress: (sent: Long, total: Long) -> Unit = { _, _ -> },
        cancel: Cancel = Cancel.none(),
    ): UploadReceipt {
        val path = source.remotePath
        val size = source.length
        var chunk = firstChunk
        val buffer = ByteArray(minOf(chunk.toLong(), maxOf(size, 1L)).toInt())
        val reader = Reader(source)
        var digest: MessageDigest = Hex.sha256()
        var hashed = 0L                 // digest covers bytes [0, hashed)

        var offset = UNKNOWN            // where the next piece starts; UNKNOWN = ask the office
        var fromZero = false            // the office's copy is not ours: try to start it over
        var cleared = false             // the office has been asked to remove its copy for this fresh start
        var refusedAt = UNKNOWN         // a piece starting here got a "no" that named no size
        var refusedWhy = ""
        var freshStarts = 0
        var resumedFrom = UNKNOWN
        var sent = 0L
        var stalls = 0

        try {
            while (true) {
                cancel.throwIfCancelled()
                try {
                    if (fromZero) {
                        if (!cleared) {
                            // The office never overwrites a file in place: its copy is removed first.
                            // A server without that call answers "no", and the piece at 0 is tried anyway.
                            api.deleteFile(client, apartment, path)
                            cleared = true
                        }
                        offset = 0
                    } else if (offset == UNKNOWN) {
                        val status = api.fileStatus(client, apartment, path)
                        offset = status.offset
                        if (resumedFrom == UNKNOWN) resumedFrom = offset
                        if (refusedAt == offset && !status.complete) {
                            // The office refused a piece that started exactly where it says the file ends,
                            // so the refusal was not about the place (the job is being built, for example).
                            // Its own sentence is the useful thing to show.
                            throw OfficeException(OfficeProblem.REFUSED, "The office would not take $path" + (if (refusedWhy.isEmpty()) "." else ": $refusedWhy"), 409)
                        }
                        refusedAt = UNKNOWN
                        if (offset == size && status.complete) {
                            // The office says it has the whole file, checked. If it also says which checksum,
                            // compare with the phone's copy; otherwise take its word.
                            val theirs = status.sha256
                            val ours = if (theirs == null) null else Hex.sha256().let { d ->
                                Hex.update(d, reader.at(0), size)
                                reader.close()
                                Hex.of(d.digest())
                            }
                            if (theirs == ours) {
                                onProgress(size, size)
                                return UploadReceipt(path, size, ours, resumedFrom, sent)
                            }
                            offset = UNKNOWN
                            if (++freshStarts > MAX_FRESH_STARTS) throw differentFile(path)
                            fromZero = true
                            cleared = false
                            continue
                        }
                        if (offset > size || (status.complete && offset != size)) {
                            // More than the whole file, or a finished file of another size: the office
                            // holds something else under this name (an older job.json, for example).
                            offset = UNKNOWN
                            if (++freshStarts > MAX_FRESH_STARTS) throw differentFile(path)
                            fromZero = true
                            cleared = false
                            continue
                        }
                    }

                    // Bring the checksum to exactly the bytes the office holds.
                    if (offset < hashed) {
                        digest = Hex.sha256()
                        hashed = 0
                    }
                    if (offset > hashed) {
                        val got = Hex.update(digest, reader.at(hashed), offset - hashed)
                        if (got != offset - hashed) throw IOException("The file ${source.remotePath} is shorter than it was.")
                        reader.moved(got)
                        hashed = offset
                    }

                    val n = minOf(chunk.toLong(), buffer.size.toLong(), size - offset).toInt()
                    readFully(reader.at(offset), buffer, n)
                    reader.moved(n.toLong())
                    val last = offset + n == size
                    val after = digest.clone() as MessageDigest
                    after.update(buffer, 0, n)
                    val sha = if (last) Hex.of((after.clone() as MessageDigest).digest()) else null

                    val start = offset
                    onProgress(start, size)
                    when (val answer = api.putChunk(client, apartment, path, start, buffer, n, sha, { w -> onProgress(start + w, size) }, cancel)) {
                        is ChunkAnswer.Stored -> {
                            digest = after
                            hashed = start + n
                            offset = start + n
                            sent += n
                            stalls = 0
                            fromZero = false
                            onProgress(offset, size)
                            if (last) return UploadReceipt(path, size, sha, maxOf(resumedFrom, 0), sent)
                            // If the office counts differently, its number wins.
                            if (answer.serverOffset != null && answer.serverOffset != offset) offset = UNKNOWN
                        }

                        is ChunkAnswer.WrongOffset -> {
                            if (fromZero) throw differentFile(path)   // it will not let its copy be replaced
                            val current = answer.current
                            if (current == null) {
                                // No size in the answer: the phone asks. If the office then holds exactly
                                // what the phone thought, the "no" was about something else.
                                refusedAt = start
                                refusedWhy = answer.detail
                            }
                            if (++stalls > patience) throw OfficeException(OfficeProblem.REFUSED, "The office and the phone could not agree on how much of $path has arrived.", 409)
                            if (current != null && current > size) {
                                if (++freshStarts > MAX_FRESH_STARTS) throw differentFile(path)
                                fromZero = true
                                cleared = false
                            } else {
                                offset = current ?: UNKNOWN
                            }
                        }

                        ChunkAnswer.TooLarge -> {
                            if (chunk <= MIN_CHUNK) throw OfficeException(OfficeProblem.REFUSED, "The office will not take pieces even of ${MIN_CHUNK / 1024} KB.", 413)
                            chunk = maxOf(MIN_CHUNK, chunk / 2)
                        }

                        is ChunkAnswer.Rejected -> {
                            if (!last) throw OfficeException(OfficeProblem.REFUSED, "The office would not take $path: ${answer.detail}", answer.httpCode)
                            // The whole file is there but the office says it is not the same as ours.
                            // Something else was stored under this name, or a piece was damaged: send it all again.
                            if (++freshStarts > MAX_FRESH_STARTS) {
                                throw OfficeException(OfficeProblem.CHECKSUM, "The office received $path but it did not match the phone's copy: ${answer.detail}", answer.httpCode)
                            }
                            val status = api.fileStatus(client, apartment, path)
                            if (status.offset == 0L) offset = 0 else { fromZero = true; cleared = false }
                        }
                    }
                } catch (e: OfficeException) {
                    if (!e.problem.temporary || ++stalls > patience) throw e
                    reader.close()
                    pause(BACKOFF_SECONDS[minOf(stalls, BACKOFF_SECONDS.size) - 1], cancel)
                    if (!fromZero) offset = UNKNOWN
                }
            }
        } finally {
            reader.close()
        }
    }

    private fun differentFile(path: String) = OfficeException(
        OfficeProblem.DIFFERENT_FILE,
        "The office already has a different file called $path and would not replace it.",
        409,
    )

    private fun pause(seconds: Int, cancel: Cancel) {
        var left = seconds * 1000L
        while (left > 0) {
            cancel.throwIfCancelled()
            val step = minOf(250L, left)
            clock.sleep(step)
            left -= step
        }
    }

    private fun readFully(input: InputStream, buffer: ByteArray, count: Int) {
        var at = 0
        while (at < count) {
            val n = input.read(buffer, at, count - at)
            if (n < 0) throw IOException("The file ended before its stated size.")
            at += n
        }
    }

    /** Keeps the file open between pieces, and reopens it only when reading has to jump. */
    private class Reader(private val source: UploadSource) {
        private var stream: InputStream? = null
        private var position = 0L

        fun at(offset: Long): InputStream {
            val open = stream
            if (open != null && position == offset) return open
            close()
            return source.open(offset).also {
                stream = it
                position = offset
            }
        }

        fun moved(bytes: Long) {
            position += bytes
        }

        fun close() {
            runCatching { stream?.close() }
            stream = null
        }
    }

    companion object {
        const val DEFAULT_CHUNK = 4 * 1024 * 1024
        const val MIN_CHUNK = 64 * 1024
        const val MAX_CHUNK = 32 * 1024 * 1024
        private const val UNKNOWN = -1L
        private const val MAX_FRESH_STARTS = 2
        private val BACKOFF_SECONDS = intArrayOf(1, 2, 5, 10, 20, 30)
    }
}
