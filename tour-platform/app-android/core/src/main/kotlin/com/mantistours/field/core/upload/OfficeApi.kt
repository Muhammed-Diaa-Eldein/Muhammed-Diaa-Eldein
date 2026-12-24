package com.mantistours.field.core.upload

import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.CancelledException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okio.BufferedSink
import java.io.IOException
import java.util.concurrent.TimeUnit

/** What kind of trouble the office server reported, in terms the screen can explain. */
enum class OfficeProblem(val temporary: Boolean) {
    /** No answer: no internet, wrong address, server down. Worth trying again. */
    NOT_REACHABLE(true),

    /** The server is there but busy or failing right now. Worth trying again. */
    BUSY(true),

    /** Wrong e-mail or password. */
    WRONG_LOGIN(false),

    /** The sign-in is no longer valid; sign in again. */
    SIGNED_OUT(false),

    /** This account may not do that. */
    NOT_ALLOWED(false),

    /** The job or file is not on the server. */
    NOT_FOUND(false),

    /** The office already holds a different file under this name and would not take a new one. */
    DIFFERENT_FILE(false),

    /** The office received the file but its checksum did not match what the phone sent. */
    CHECKSUM(false),

    /** The server said no for another reason. */
    REFUSED(false),

    /** The server answered in a way this app does not understand. */
    UNEXPECTED_ANSWER(false),
}

class OfficeException(
    val problem: OfficeProblem,
    message: String,
    val httpCode: Int? = null,
    cause: Throwable? = null,
) : Exception(message, cause)

class Session(val token: String, val role: String)

class RemoteJob(val client: String, val apartment: String, val title: String, val status: String?)

/** What the office holds of one file. */
class FileStatus(val offset: Long, val complete: Boolean, val sha256: String?)

sealed class ChunkAnswer {
    /** Stored. [serverOffset] is the size the server says it now has, when it said. */
    class Stored(val serverOffset: Long?) : ChunkAnswer()

    /** The server has a different amount than the phone thought. [current] is what it has, when it said. */
    class WrongOffset(val current: Long?, val detail: String = "") : ChunkAnswer()

    /** The piece was too big for the server. */
    object TooLarge : ChunkAnswer()

    /** The server would not take this piece. On the last piece this usually means the checksum did not match. */
    class Rejected(val httpCode: Int, val detail: String) : ChunkAnswer()
}

/**
 * The office server, exactly as agreed (`docs/server-contract.md`):
 *
 * ```
 * POST /api/login                                   {"email","password"} -> {"token","role"}
 * GET  /api/jobs
 * POST /api/jobs                                    {"client","apartment","title"?}
 * HEAD /api/jobs/{client}/{apartment}/files/{path}  -> Upload-Offset: <bytes stored>
 * PUT  /api/jobs/{client}/{apartment}/files/{path}?offset=N    body = next piece
 *          409 with the current size when N is wrong
 *          the last piece carries Upload-Complete: 1 and Upload-Sha256
 * DELETE /api/jobs/{client}/{apartment}/files/{path}             removes a file, so a changed one can be sent
 * POST /api/jobs/{client}/{apartment}/sent     the phone has sent what it has; answers what is still missing
 * POST /api/jobs/{client}/{apartment}/finish   everything is there: build the tour (409 says what is missing)
 * ```
 *
 * Every call after login sends `Authorization: Bearer <token>`. [http] must already be
 * tied to a network that reaches the office.
 */
class OfficeApi(
    val baseUrl: HttpUrl,
    http: OkHttpClient,
    @Volatile var token: String? = null,
) {
    private val http: OkHttpClient = http.newBuilder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .build()

    fun login(email: String, password: String): Session {
        val body = buildJsonObject {
            put("email", email.trim())
            put("password", password)
        }
        val request = Request.Builder().url(url("login")).post(body.toString().toRequestBody(JSON_TYPE)).build()
        return exchange(request, signedIn = false) { response, text ->
            if (response.code == 401 || response.code == 403) {
                throw OfficeException(OfficeProblem.WRONG_LOGIN, "The e-mail or the password is not right.", response.code)
            }
            ensureOk(response, text)
            val json = parseObject(text)
            val token = json?.text("token")
            if (token.isNullOrBlank()) throw OfficeException(OfficeProblem.UNEXPECTED_ANSWER, "The server did not send a sign-in token.", response.code)
            this.token = token
            Session(token, json.text("role").orEmpty())
        }
    }

    /** True when the server answers at all on this network, signed in or not. */
    fun reachable(): Boolean = try {
        val request = Request.Builder().url(url("jobs")).get().build()
        http.newBuilder().connectTimeout(6, TimeUnit.SECONDS).readTimeout(8, TimeUnit.SECONDS).build()
            .newCall(authorised(request)).execute().use { true }
    } catch (_: IOException) {
        false
    }

    fun jobs(): List<RemoteJob> {
        val request = Request.Builder().url(url("jobs")).get().build()
        return exchange(request) { response, text ->
            ensureOk(response, text)
            val root = try {
                Json.parseToJsonElement(text)
            } catch (_: Exception) {
                throw OfficeException(OfficeProblem.UNEXPECTED_ANSWER, "The list of jobs could not be read.", response.code)
            }
            // A plain list, or a list wrapped as {"jobs": [...]}.
            val list = root as? JsonArray
                ?: (root as? JsonObject)?.let { (it["jobs"] ?: it["items"] ?: it["data"]) as? JsonArray }
                ?: throw OfficeException(OfficeProblem.UNEXPECTED_ANSWER, "The list of jobs could not be read.", response.code)
            list.mapNotNull { it as? JsonObject }.mapNotNull { job ->
                val client = job.text("client") ?: return@mapNotNull null
                val apartment = job.text("apartment") ?: return@mapNotNull null
                RemoteJob(client, apartment, job.text("title").orEmpty(), job.text("status") ?: job.text("state"))
            }
        }
    }

    /** Makes the job at the office. Returns false when it was already there, which is fine. */
    fun createJob(client: String, apartment: String, title: String?): Boolean {
        val body = buildJsonObject {
            put("client", client)
            put("apartment", apartment)
            if (!title.isNullOrBlank()) put("title", title)
        }
        val request = Request.Builder().url(url("jobs")).post(body.toString().toRequestBody(JSON_TYPE)).build()
        return exchange(request) { response, text ->
            if (response.code == 409) return@exchange false
            ensureOk(response, text)
            true
        }
    }

    /** How much of a file the office already has. A file it has never seen counts as 0 bytes. */
    fun fileStatus(client: String, apartment: String, path: String): FileStatus {
        val request = Request.Builder().url(fileUrl(client, apartment, path, null)).head().build()
        return exchange(request) { response, text ->
            if (response.code == 404) return@exchange FileStatus(0, false, null)
            ensureOk(response, text)
            FileStatus(
                // Without the header the phone starts at 0; if that is wrong the server's 409 says where to continue.
                offset = response.header(UPLOAD_OFFSET)?.trim()?.toLongOrNull() ?: 0L,
                complete = response.header(UPLOAD_COMPLETE)?.trim() == "1",
                sha256 = response.header(UPLOAD_SHA256)?.trim()?.lowercase()?.takeIf { it.isNotEmpty() },
            )
        }
    }

    /**
     * Sends bytes `[0, length)` of [data] as the piece that starts at [offset].
     * [sha256OfWholeFile] is given with the last piece only, and marks the file complete.
     */
    fun putChunk(
        client: String,
        apartment: String,
        path: String,
        offset: Long,
        data: ByteArray,
        length: Int,
        sha256OfWholeFile: String?,
        onWritten: (Int) -> Unit = {},
        cancel: Cancel = Cancel.none(),
    ): ChunkAnswer {
        val request = Request.Builder()
            .url(fileUrl(client, apartment, path, offset))
            .put(ChunkBody(data, length, onWritten))
            .apply {
                if (sha256OfWholeFile != null) {
                    header(UPLOAD_COMPLETE, "1")
                    header(UPLOAD_SHA256, sha256OfWholeFile)
                }
            }
            .build()
        return exchange(request, cancel = cancel) { response, text ->
            when {
                response.isSuccessful -> ChunkAnswer.Stored(sizeIn(response, text))
                response.code == 409 -> ChunkAnswer.WrongOffset(sizeIn(response, text), detail(text))
                response.code == 413 -> ChunkAnswer.TooLarge
                response.code in listOf(400, 412, 415, 416, 422) -> ChunkAnswer.Rejected(response.code, detail(text))
                else -> {
                    ensureOk(response, text)
                    ChunkAnswer.Rejected(response.code, detail(text))
                }
            }
        }
    }

    /**
     * Removes the office's copy of a file, finished or not, so that a changed one can be sent
     * from the start. False when there was nothing to remove or the server has no such call.
     */
    fun deleteFile(client: String, apartment: String, path: String): Boolean {
        val request = Request.Builder().url(fileUrl(client, apartment, path, null)).delete().build()
        return exchange(request) { response, text ->
            if (response.code == 404 || response.code == 405 || response.code == 501) return@exchange false
            ensureOk(response, text)
            true
        }
    }

    /**
     * Tells the office that the phone has sent what it has. Nothing is built by this: the
     * scanner's files usually reach the office later, from a computer. Returns what the office
     * says is still missing before the tour can be built, or null when nothing is.
     */
    fun sent(client: String, apartment: String): String? {
        val url = jobUrl(client, apartment).addPathSegment("sent").build()
        val request = Request.Builder().url(url).post(ByteArray(0).toRequestBody(null)).build()
        return exchange(request) { response, text ->
            if (response.code == 404 || response.code == 405) return@exchange null     // a server without this call
            ensureOk(response, text)
            parseObject(text)?.text("waiting_for")?.takeIf { it.isNotBlank() }
        }
    }

    /**
     * Tells the office that every file of the job is there, which starts the build. Returns
     * null when the build was accepted, or the office's sentence about what is still missing.
     */
    fun finish(client: String, apartment: String): String? {
        val url = jobUrl(client, apartment).addPathSegment("finish").build()
        val request = Request.Builder().url(url).post(ByteArray(0).toRequestBody(null)).build()
        return exchange(request) { response, text ->
            if (response.code == 409) return@exchange detail(text).ifEmpty { "The office is still waiting for files." }
            ensureOk(response, text)
            null
        }
    }

    // ------------------------------------------------------------------

    private fun url(vararg segments: String): HttpUrl =
        baseUrl.newBuilder().addPathSegment("api").apply { segments.forEach { addPathSegment(it) } }.build()

    private fun jobUrl(client: String, apartment: String): HttpUrl.Builder =
        baseUrl.newBuilder().addPathSegment("api").addPathSegment("jobs").addPathSegment(client).addPathSegment(apartment)

    private fun fileUrl(client: String, apartment: String, path: String, offset: Long?): HttpUrl {
        val builder = jobUrl(client, apartment).addPathSegment("files")
        // The path keeps its folders; every name in it is encoded by itself, so Arabic and spaces are safe.
        for (segment in path.split('/')) if (segment.isNotEmpty()) builder.addPathSegment(segment)
        if (offset != null) builder.addQueryParameter("offset", offset.toString())
        return builder.build()
    }

    private fun authorised(request: Request): Request {
        val t = token ?: return request
        return request.newBuilder().header("Authorization", "Bearer $t").build()
    }

    private fun <T> exchange(request: Request, signedIn: Boolean = true, cancel: Cancel = Cancel.none(), read: (Response, String) -> T): T {
        cancel.throwIfCancelled()
        val call = http.newCall(if (signedIn) authorised(request) else request)
        val unhook = cancel.onCancel { call.cancel() }
        try {
            call.execute().use { response ->
                val text = if (request.method == "HEAD") "" else response.body?.string().orEmpty()
                return read(response, text)
            }
        } catch (e: IOException) {
            if (cancel.isCancelled) throw CancelledException()
            throw OfficeException(OfficeProblem.NOT_REACHABLE, "The office server did not answer (${e.message ?: e.javaClass.simpleName}).", cause = e)
        } finally {
            unhook()
        }
    }

    private fun ensureOk(response: Response, text: String) {
        if (response.isSuccessful) return
        val code = response.code
        val problem = when {
            code == 401 -> OfficeProblem.SIGNED_OUT
            code == 403 -> OfficeProblem.NOT_ALLOWED
            code == 404 -> OfficeProblem.NOT_FOUND
            code == 408 || code == 425 || code == 429 || code >= 500 -> OfficeProblem.BUSY
            else -> OfficeProblem.REFUSED
        }
        val said = detail(text)
        throw OfficeException(problem, "The office server answered $code" + (if (said.isEmpty()) "." else ": $said"), code)
    }

    /** The size the server reports: the Upload-Offset header, or a number in the body. */
    private fun sizeIn(response: Response, text: String): Long? {
        response.header(UPLOAD_OFFSET)?.trim()?.toLongOrNull()?.let { return it }
        text.trim().toLongOrNull()?.let { return it }
        val json = parseObject(text) ?: return null
        for (name in listOf("offset", "size", "current", "stored", "upload_offset", "uploadOffset", "received")) {
            json.text(name)?.toLongOrNull()?.let { return it }
        }
        return null
    }

    private fun detail(text: String): String {
        val json = parseObject(text)
        val said = json?.let { it.text("detail") ?: it.text("error") ?: it.text("message") }
        return (said ?: text).trim().take(200)
    }

    private fun parseObject(text: String): JsonObject? = try {
        Json.parseToJsonElement(text) as? JsonObject
    } catch (_: Exception) {
        null
    }

    private fun JsonObject.text(name: String): String? {
        val value: JsonElement = this[name] ?: return null
        return (value as? JsonPrimitive)?.takeIf { it !is JsonNull }?.content
    }

    /** A piece of a file. It can be written more than once, so a retry by the HTTP library is harmless. */
    private class ChunkBody(private val data: ByteArray, private val length: Int, private val onWritten: (Int) -> Unit) : RequestBody() {
        override fun contentType(): MediaType = OCTET_TYPE
        override fun contentLength(): Long = length.toLong()
        override fun writeTo(sink: BufferedSink) {
            var at = 0
            while (at < length) {
                val n = minOf(STEP, length - at)
                sink.write(data, at, n)
                at += n
                // Push each step to the network before counting it, so the progress bar follows the real upload.
                sink.flush()
                onWritten(at)
            }
        }
    }

    companion object {
        const val UPLOAD_OFFSET = "Upload-Offset"
        const val UPLOAD_COMPLETE = "Upload-Complete"
        const val UPLOAD_SHA256 = "Upload-Sha256"
        private const val STEP = 64 * 1024
        private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
        private val OCTET_TYPE = "application/octet-stream".toMediaType()

        /**
         * Turns what a person types into the server's address. `office.example.com` becomes
         * `https://office.example.com`; a bare number address such as `192.168.1.20:8000`
         * is taken as a computer on the local network and gets `http://`. A trailing `/api`
         * is dropped, because the app adds it.
         */
        fun parseAddress(typed: String): HttpUrl? {
            var s = typed.trim().trimEnd('/')
            if (s.isEmpty() || s.any { it.isWhitespace() }) return null
            if (!s.contains("://")) {
                val host = s.substringBefore('/').substringBefore(':')
                val local = host == "localhost" || Regex("""\d{1,3}(\.\d{1,3}){3}""").matches(host)
                s = (if (local) "http://" else "https://") + s
            }
            if (s.endsWith("/api")) s = s.removeSuffix("/api")
            val url = s.toHttpUrlOrNull() ?: return null
            if (url.scheme != "http" && url.scheme != "https") return null
            return url.newBuilder().query(null).fragment(null).build()
        }
    }
}
