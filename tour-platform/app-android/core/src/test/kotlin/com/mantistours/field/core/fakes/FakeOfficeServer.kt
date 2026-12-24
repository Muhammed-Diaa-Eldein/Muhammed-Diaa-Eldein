package com.mantistours.field.core.fakes

import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpServer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import java.io.FileOutputStream
import java.net.InetSocketAddress
import java.security.MessageDigest
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

/**
 * The office server as agreed in docs/server-contract.md, with switches for the points the
 * agreement leaves open (where the 409 carries the size, whether an unknown file answers
 * 404 or "0 bytes") and for making trouble on purpose: hanging up in the middle of a
 * piece, losing an answer, being busy.
 *
 * Files are written straight to disk, so tests can send files far larger than memory.
 */
class FakeOfficeServer(private val store: File) : AutoCloseable {
    enum class SizeIn { JSON_BODY, HEADER, PLAIN_BODY, NOWHERE }

    class Seen(val method: String, val path: String, val rawPath: String, val query: String?, val headers: Map<String, String>, val bodyBytes: Long)

    private val server: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    private val pool = Executors.newCachedThreadPool()
    val baseUrl: String get() = "http://127.0.0.1:${server.address.port}"
    val seen = CopyOnWriteArrayList<Seen>()

    // --- accounts and jobs ---
    var email = "field@mantis.example"
    var password = "correct horse"
    var token = "tok-123"
    var role = "field"
    val jobs = CopyOnWriteArrayList<Triple<String, String, String>>()
    val finished = CopyOnWriteArrayList<String>()      // told "sent" or "finish"
    val builds = CopyOnWriteArrayList<String>()        // told "finish", which builds the tour
    var jobsWrapped = false
    var requireJobForFiles = true

    // --- points the agreement leaves open ---
    var sizeIn = SizeIn.JSON_BODY
    var unknownFileIs404 = true
    var headSaysComplete = false          // also send Upload-Complete: 1 (and the checksum) for finished files
    var restartAtZeroAllowed = false      // PUT ?offset=0 on a file that has bytes starts it over
    var discardOnBadChecksum = true
    var maxChunk = Int.MAX_VALUE
    var headOmitsOffset = false           // HEAD answers 200 but without the Upload-Offset header

    // --- trouble on purpose ---
    var hangUpAfterBytes: Int? = null     // read this much of the next piece, keep it, then hang up
    var loseNextAnswer = false            // store the next piece completely, then hang up without answering
    val busyAnswers = ArrayDeque<Int>()   // answer these codes to the next file requests instead of working
    var corruptNextPiece = false          // flip a byte of the next piece on its way to disk
    var corruptEveryPiece = false
    var loseAnswerToLastPiece = false     // store and check the completing piece, then hang up without answering
    var headLiesOnce: Long? = null        // the next HEAD reports this size instead of the real one
    var expireTokenAfterPuts: Int? = null

    private val complete = ConcurrentHashMap<String, String>()   // path -> sha256
    val puts = AtomicInteger(0)
    val heads = AtomicInteger(0)

    init {
        server.createContext("/") { exchange ->
            try {
                handle(exchange)
            } catch (e: Exception) {
                runCatching { exchange.close() }
            }
        }
        server.executor = pool
        server.start()
    }

    override fun close() {
        server.stop(0)
        pool.shutdownNow()
    }

    fun stored(client: String, apartment: String, path: String): File = File(store, "$client/$apartment/$path")

    fun isComplete(client: String, apartment: String, path: String): Boolean = complete.containsKey("$client/$apartment/$path")

    fun putsFor(pathEnding: String): List<Seen> = seen.filter { it.method == "PUT" && it.path.endsWith(pathEnding) }

    // ------------------------------------------------------------------

    private fun handle(exchange: HttpExchange) {
        val path = exchange.requestURI.path
        val headers = exchange.requestHeaders.entries.associate { it.key.lowercase() to it.value.joinToString(",") }
        val method = exchange.requestMethod
        fun note(bytes: Long) = seen.add(Seen(method, path, exchange.requestURI.rawPath, exchange.requestURI.rawQuery, headers, bytes))

        if (path == "/api/login" && method == "POST") {
            val body = exchange.requestBody.readBytes()
            note(body.size.toLong())
            val json = Json.parseToJsonElement(body.toString(Charsets.UTF_8)).jsonObject
            return if (json["email"]?.jsonPrimitive?.content == email && json["password"]?.jsonPrimitive?.content == password) {
                reply(exchange, 200, """{"token":"$token","role":"$role"}""")
            } else {
                reply(exchange, 401, """{"detail":"Wrong e-mail or password"}""")
            }
        }
        if (headers["authorization"] != "Bearer $token") {
            exchange.requestBody.readBytes()
            note(0)
            return reply(exchange, 401, """{"detail":"Not signed in"}""")
        }
        val parts = path.removePrefix("/api/jobs").trim('/').split('/').filter { it.isNotEmpty() }
        when {
            path == "/api/jobs" && method == "GET" -> {
                note(0)
                val list = jobs.joinToString(",") { """{"client":${q(it.first)},"apartment":${q(it.second)},"title":${q(it.third)},"status":"uploading"}""" }
                reply(exchange, 200, if (jobsWrapped) """{"jobs":[$list]}""" else "[$list]")
            }

            path == "/api/jobs" && method == "POST" -> {
                val body = exchange.requestBody.readBytes()
                note(body.size.toLong())
                val json = Json.parseToJsonElement(body.toString(Charsets.UTF_8)).jsonObject
                val client = json["client"]!!.jsonPrimitive.content
                val apartment = json["apartment"]!!.jsonPrimitive.content
                if (jobs.any { it.first == client && it.second == apartment }) return reply(exchange, 409, """{"detail":"Job exists"}""")
                jobs.add(Triple(client, apartment, json["title"]?.jsonPrimitive?.content.orEmpty()))
                reply(exchange, 201, """{"client":${q(client)},"apartment":${q(apartment)}}""")
            }

            parts.size == 3 && (parts[2] == "finish" || parts[2] == "sent") && method == "POST" -> {
                note(exchange.requestBody.readBytes().size.toLong())
                if (jobs.none { it.first == parts[0] && it.second == parts[1] }) return reply(exchange, 404, """{"detail":"No such job"}""")
                finished.add("${parts[0]}/${parts[1]}")
                if (parts[2] == "finish") {
                    builds.add("${parts[0]}/${parts[1]}")
                    reply(exchange, 200, """{"status":"queued"}""")
                } else {
                    reply(exchange, 200, """{"status":"uploading","waiting_for":"the scan path file is missing"}""")
                }
            }

            parts.size >= 4 && parts[2] == "files" -> {
                val client = parts[0]
                val apartment = parts[1]
                val rel = parts.drop(3).joinToString("/")
                val key = "$client/$apartment/$rel"
                if (requireJobForFiles && jobs.none { it.first == client && it.second == apartment }) {
                    exchange.requestBody.readBytes()
                    note(0)
                    return reply(exchange, 404, """{"detail":"No such job"}""")
                }
                val file = stored(client, apartment, rel)
                when (method) {
                    "HEAD" -> {
                        note(0)
                        heads.incrementAndGet()
                        busyAnswers.removeFirstOrNull()?.let { return reply(exchange, it, "") }
                        if (!file.exists() && unknownFileIs404) return reply(exchange, 404, "")
                        val lie = headLiesOnce
                        headLiesOnce = null
                        if (!headOmitsOffset) exchange.responseHeaders.add("Upload-Offset", (lie ?: file.length()).toString())
                        if (headSaysComplete && complete.containsKey(key)) {
                            exchange.responseHeaders.add("Upload-Complete", "1")
                            exchange.responseHeaders.add("Upload-Sha256", complete[key])
                        }
                        reply(exchange, 200, "")
                    }

                    "PUT" -> put(exchange, key, file, ::note)
                    else -> reply(exchange, 405, "")
                }
            }

            else -> {
                exchange.requestBody.readBytes()
                note(0)
                reply(exchange, 404, """{"detail":"Not found"}""")
            }
        }
    }

    private fun put(exchange: HttpExchange, key: String, file: File, note: (Long) -> Unit) {
        val count = puts.incrementAndGet()
        expireTokenAfterPuts?.let { if (count > it) { exchange.requestBody.readBytes(); note(0); return reply(exchange, 401, """{"detail":"Token expired"}""") } }
        busyAnswers.removeFirstOrNull()?.let {
            exchange.requestBody.readBytes()
            note(0)
            return reply(exchange, it, """{"detail":"Busy"}""")
        }
        val offset = Regex("""(?:^|&)offset=(\d+)""").find(exchange.requestURI.rawQuery.orEmpty())?.groupValues?.get(1)?.toLong()
        val declared = exchange.requestHeaders.getFirst("Content-Length")?.toLongOrNull() ?: -1
        val have = if (file.exists()) file.length() else 0L
        if (offset == null) {
            exchange.requestBody.readBytes(); note(0)
            return reply(exchange, 400, """{"detail":"offset is required"}""")
        }
        if (declared > maxChunk) {
            exchange.requestBody.readBytes(); note(0)
            return reply(exchange, 413, """{"detail":"Piece too large"}""")
        }
        val restart = offset == 0L && have > 0 && restartAtZeroAllowed
        if (offset != have && !restart) {
            exchange.requestBody.readBytes(); note(0)
            return when (sizeIn) {
                SizeIn.JSON_BODY -> reply(exchange, 409, """{"detail":"Wrong offset","offset":$have}""")
                SizeIn.PLAIN_BODY -> reply(exchange, 409, "$have")
                SizeIn.HEADER -> { exchange.responseHeaders.add("Upload-Offset", "$have"); reply(exchange, 409, "") }
                SizeIn.NOWHERE -> reply(exchange, 409, """{"detail":"Wrong offset"}""")
            }
        }
        file.parentFile.mkdirs()
        if (restart) {
            file.delete()
            complete.remove(key)
        }
        val hangUp = hangUpAfterBytes
        hangUpAfterBytes = null
        var received = 0L
        FileOutputStream(file, true).use { out ->
            val input = exchange.requestBody
            val buffer = ByteArray(32 * 1024)
            while (true) {
                val want = if (hangUp != null) minOf(buffer.size.toLong(), hangUp - received).toInt() else buffer.size
                if (want <= 0) break
                val n = input.read(buffer, 0, want)
                if (n < 0) break
                if ((corruptNextPiece || corruptEveryPiece) && n > 0 && received == 0L) {
                    corruptNextPiece = false
                    buffer[0] = (buffer[0] + 1).toByte()
                }
                out.write(buffer, 0, n)
                received += n
            }
        }
        note(received)
        if (hangUp != null) return exchange.close()          // the bytes read so far stay stored
        if (loseNextAnswer) {
            loseNextAnswer = false
            if (exchange.requestHeaders.getFirst("Upload-Complete") == "1") complete[key] = sha256(file)
            return exchange.close()
        }
        if (exchange.requestHeaders.getFirst("Upload-Complete") == "1") {
            val theirs = exchange.requestHeaders.getFirst("Upload-Sha256").orEmpty().lowercase()
            val ours = sha256(file)
            if (theirs != ours) {
                if (discardOnBadChecksum) file.delete()
                return reply(exchange, 422, """{"detail":"Checksum mismatch"}""")
            }
            complete[key] = ours
            if (loseAnswerToLastPiece) {
                loseAnswerToLastPiece = false
                return exchange.close()
            }
        }
        exchange.responseHeaders.add("Upload-Offset", file.length().toString())
        reply(exchange, 200, """{"offset":${file.length()}}""")
    }

    private fun reply(exchange: HttpExchange, code: Int, body: String) {
        val bytes = body.toByteArray(Charsets.UTF_8)
        if (bytes.isNotEmpty()) exchange.responseHeaders.add("Content-Type", "application/json")
        val head = exchange.requestMethod == "HEAD"
        exchange.sendResponseHeaders(code, if (bytes.isEmpty() || head) -1 else bytes.size.toLong())
        if (bytes.isNotEmpty() && !head) exchange.responseBody.write(bytes)
        exchange.close()
    }

    private fun q(text: String) = "\"" + text.replace("\\", "\\\\").replace("\"", "\\\"") + "\""

    companion object {
        fun sha256(file: File): String {
            val digest = MessageDigest.getInstance("SHA-256")
            file.inputStream().use { input ->
                val buffer = ByteArray(64 * 1024)
                while (true) {
                    val n = input.read(buffer)
                    if (n < 0) break
                    digest.update(buffer, 0, n)
                }
            }
            return digest.digest().joinToString("") { "%02x".format(it) }
        }
    }
}
