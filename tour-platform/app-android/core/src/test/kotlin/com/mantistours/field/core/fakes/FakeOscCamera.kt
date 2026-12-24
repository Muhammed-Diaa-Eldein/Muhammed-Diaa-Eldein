package com.mantistours.field.core.fakes

import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpServer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import java.net.InetSocketAddress
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Base64
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

/**
 * A camera that answers the way Insta360's OSC documentation says the real one does:
 * same paths, same JSON, same error codes, the documentation's own example values.
 * It is only as true as that documentation; see docs/camera-osc.md.
 */
class FakeOscCamera : AutoCloseable {
    class Seen(val method: String, val path: String, val headers: Map<String, String>, val body: String)

    private val server: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    private val pool = Executors.newCachedThreadPool()
    val baseUrl: String get() = "http://127.0.0.1:${server.address.port}"

    val seen = CopyOnWriteArrayList<Seen>()
    private val inFlight = AtomicInteger(0)
    private val counted = ThreadLocal<Boolean>()
    var thinkMs = 10L
    @Volatile var overlapped = false

    // --- what kind of camera this is ---
    var model = "Insta360 X5"
    var infoBody: String? = null
    var requireXsrfHeader = true
    var hdrSupport: List<String>? = listOf("off", "hdr")
    var stitchingSupport: List<String>? = listOf("none", "ondevice")
    var unknownOptions = mutableSetOf<String>()
    var refuseOptions = mutableSetOf<String>()
    val options = LinkedHashMap<String, JsonElement>().apply {
        put("captureMode", JsonPrimitive("video"))
        put("hdr", JsonPrimitive("off"))
        put("photoStitching", JsonPrimitive("none"))
        put("exposureDelay", JsonPrimitive(0))
        put("exposureDelaySupport", buildJsonArray { listOf(0, 3, 5, 10, 15, 0).forEach { add(JsonPrimitive(it)) } })
        put("totalSpace", JsonPrimitive(128_000_000_000L))
        put("remainingSpace", JsonPrimitive(64_000_000_000L))
        put("_batteryCapacity", buildJsonObject { put("powerType", 1); put("powerLevel", 83) })
        put("_sysTimestamp", JsonPrimitive(60427274L))
    }
    var cardState = "pass"
    var batteryLevel = 0.83
    var cameraClock: () -> LocalDateTime = { LocalDateTime.of(2026, 12, 24, 10, 15, 0) }
    var clockSettable = false
    var clockSetOption = "_dateTime"

    // --- how it behaves when asked for a photo ---
    var pollsBeforeDone = 2
    var failTakeOnce: String? = null         // an OSC error code for the next takePicture only
    var failTakeAlways: String? = null
    var requirePhotoMode = false             // answer disabledCommand unless captureMode is image
    var omitFileUrl = false
    var saveNothing = false
    var hdrBracket = false                   // three files per shot, as unstitched HDR does
    var dropNextStatus = 0                   // close the connection on this many status requests
    var dropNextTake = false
    var neverFinish = false
    var photoBytes: ByteArray = ByteArray(300_000) { (it * 31 % 251).toByte() }
    var fileEnding = "jpg"
    var thumbnail: ByteArray = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 1, 2, 3, 0xFF.toByte(), 0xD9.toByte())

    // --- how it serves files ---
    var supportsRange = true
    var cutDownloadAfter: Int? = null        // send only this many bytes of the next download, then hang up
    var downloads = AtomicInteger(0)

    class StoredFile(val name: String, val bytes: ByteArray, val time: LocalDateTime)

    val files = CopyOnWriteArrayList<StoredFile>()
    private val counter = AtomicInteger(0)
    private val commandCounter = AtomicInteger(1995)
    private class Pending(var pollsLeft: Int, val names: List<String>)
    private val pending = HashMap<String, Pending>()
    val takeRequests = AtomicInteger(0)

    init {
        server.createContext("/") { exchange -> handle(exchange) }
        server.executor = pool
        server.start()
    }

    override fun close() {
        server.stop(0)
        pool.shutdownNow()
    }

    fun requests(path: String): List<Seen> = seen.filter { it.path == path }

    fun commands(name: String): List<JsonObject> =
        requests("/osc/commands/execute").map { Json.parseToJsonElement(it.body).jsonObject }.filter { it["name"]?.jsonPrimitive?.content == name }

    fun addFile(time: LocalDateTime = cameraClock(), ending: String = fileEnding): StoredFile {
        val n = counter.incrementAndGet()
        val name = "IMG_" + NAME.format(time) + "_00_" + String.format("%03d", n) + "." + ending
        return StoredFile(name, photoBytes, time).also { files.add(it) }
    }

    private fun urlOf(name: String) = "$baseUrl/DCIM/Camera01/$name"

    // ------------------------------------------------------------------

    private fun handle(exchange: HttpExchange) {
        val command = exchange.requestURI.path.startsWith("/osc")
        counted.set(command)
        if (command && inFlight.incrementAndGet() > 1) overlapped = true
        try {
            if (command) Thread.sleep(thinkMs)   // the camera takes a moment; an impatient second request would overlap
            val body = exchange.requestBody.readBytes().toString(Charsets.UTF_8)
            val headers = exchange.requestHeaders.entries.associate { it.key.lowercase() to it.value.joinToString(",") }
            val path = exchange.requestURI.path
            seen.add(Seen(exchange.requestMethod, path, headers, body))
            if (path.startsWith("/osc") && requireXsrfHeader && headers["x-xsrf-protected"] != "1") {
                return reply(exchange, 403, """{"error":{"code":"forbidden","message":"X-XSRF-Protected missing"}}""")
            }
            when {
                path == "/osc/info" && exchange.requestMethod == "GET" -> reply(exchange, 200, infoBody ?: info())
                path == "/osc/state" && exchange.requestMethod == "POST" -> reply(exchange, 200, state())
                path == "/osc/commands/execute" && exchange.requestMethod == "POST" -> execute(exchange, Json.parseToJsonElement(body).jsonObject)
                path == "/osc/commands/status" && exchange.requestMethod == "POST" -> status(exchange, Json.parseToJsonElement(body).jsonObject)
                path.startsWith("/DCIM/") && exchange.requestMethod == "GET" -> download(exchange, path.substringAfterLast('/'))
                else -> reply(exchange, 404, """{"error":{"code":"unknownCommand","message":"no such path"}}""")
            }
        } catch (e: Exception) {
            runCatching { exchange.close() }
        } finally {
            leave()
        }
    }

    /** The request stops counting as "in progress" just before its answer leaves. */
    private fun leave() {
        if (counted.get() == true) {
            counted.set(false)
            inFlight.decrementAndGet()
        }
    }

    // The documentation's example, with the model changed.
    private fun info() = """
        {"manufacturer":"Arashi Vision","model":"$model","serialNumber":"IXE3619AYS76P6","firmwareVersion":"v1.18.43",
         "supportUrl":"https://www.insta360.com/product/insta360-one2/","endpoints":{"httpPort":80,"httpUpdatesPort":80},
         "gps":false,"gyro":true,"uptime":48,
         "api":["/osc/info","/osc/state","/osc/checkForUpdates","/osc/commands/execute","/osc/commands/status"],
         "apiLevel":[2],"_sensorModuleType":"4K","_vendorVersion":"v1.1_build1"}
    """.trimIndent()

    private fun state() =
        """{"fingerprint":"FPR_52923","state":{"_cardState":"$cardState","batteryLevel":$batteryLevel,"storageUri":"$baseUrl/DCIM/Camera01/"}}"""

    private fun error(name: String, code: String, message: String) =
        """{"name":"$name","state":"error","error":{"code":"$code","message":"$message"}}"""

    private fun execute(exchange: HttpExchange, command: JsonObject) {
        val name = command["name"]!!.jsonPrimitive.content
        val parameters = command["parameters"] as? JsonObject
        when (name) {
            "camera.getOptions" -> {
                val names = parameters!!["optionNames"]!!.jsonArray.map { it.jsonPrimitive.content }
                val bad = names.firstOrNull { it in unknownOptions }
                // The stray space after the code is in the documentation's own example.
                if (bad != null) return reply(exchange, 200, error(name, "invalidParameterName ", "parameter is not supported."))
                val current = HashMap(options)
                hdrSupport?.let { current["hdrSupport"] = JsonArray(it.map(::JsonPrimitive)) }
                stitchingSupport?.let { current["photoStitchingSupport"] = JsonArray(it.map(::JsonPrimitive)) }
                current["_dateTime"] = JsonPrimitive(OPTION.format(cameraClock()))
                val picked = JsonObject(names.filter { it in current }.associateWith { current[it]!! })
                reply(exchange, 200, buildJsonObject {
                    put("name", name); put("state", "done")
                    put("results", buildJsonObject { put("options", picked) })
                }.toString())
            }

            "camera.setOptions" -> {
                val wanted = parameters!!["options"]!!.jsonObject
                val bad = wanted.keys.firstOrNull {
                    it in refuseOptions || it in unknownOptions ||
                        (it == "photoStitching" && stitchingSupport == null) ||
                        ((it == "_dateTime" || it == "dateTimeZone") && !(clockSettable && it == clockSetOption))
                }
                if (bad != null) {
                    return reply(exchange, 400, """{"error":{"code":"invalidParameterName","message":"Parameter options contains unsupported option $bad."}}""")
                }
                for ((key, value) in wanted) {
                    if (key == "_dateTime" || key == "dateTimeZone") {
                        val text = value.jsonPrimitive.content.take(19)
                        val set = LocalDateTime.parse(text, OPTION)
                        cameraClock = { set }
                    } else {
                        options[key] = value
                    }
                }
                reply(exchange, 200, """{"name":"camera.setOptions","state":"done"}""")
            }

            "camera.takePicture" -> {
                takeRequests.incrementAndGet()
                if (dropNextTake) {
                    dropNextTake = false
                    return exchange.close()
                }
                failTakeAlways?.let { return reply(exchange, 200, error(name, it, "refused")) }
                failTakeOnce?.let {
                    failTakeOnce = null
                    val message = if (it == "unactivated") "Please activate your camera in insta360 official app." else "Currently camera is not working in image mode"
                    return reply(exchange, 200, error(name, it, message))
                }
                if (requirePhotoMode && options["captureMode"]?.jsonPrimitive?.content != "image") {
                    return reply(exchange, 200, error(name, "disabledCommand", "Currently camera is not working in image mode"))
                }
                val id = String.format("%06d", commandCounter.incrementAndGet())
                val time = cameraClock()
                val names = if (saveNothing) emptyList() else if (hdrBracket) (1..3).map { addFile(time).name } else listOf(addFile(time).name)
                synchronized(pending) { pending[id] = Pending(pollsBeforeDone, names) }
                if (pollsBeforeDone == 0 && !neverFinish) return reply(exchange, 200, done(id))
                reply(exchange, 200, """{"name":"camera.takePicture","state":"inProgress","id":"$id","progress":{"completion":0}}""")
            }

            "camera.listFiles" -> {
                val count = parameters!!["entryCount"]!!.jsonPrimitive.content.toInt()
                val newest = files.reversed().take(count)
                reply(exchange, 200, buildJsonObject {
                    put("name", name); put("state", "done")
                    put("results", buildJsonObject {
                        put("entries", buildJsonArray {
                            for (f in newest) add(buildJsonObject {
                                put("name", f.name)
                                put("fileUrl", urlOf(f.name))
                                put("_localFileUrl", "/DCIM/Camera01/${f.name}")
                                put("size", f.bytes.size)
                                put("width", 6080); put("height", 3040)
                                put("dateTimeZone", OPTION.format(f.time) + "+02:00")
                                put("_thumbnailSize", thumbnail.size)
                                put("isProcessed", true)
                                put("previewUrl", "")
                                put("thumbnail", Base64.getEncoder().encodeToString(thumbnail) + "\n")
                            })
                        })
                        put("totalEntries", files.size)
                    })
                }.toString())
            }

            "camera.delete" -> {
                val urls = parameters!!["fileUrls"]!!.jsonArray.map { it.jsonPrimitive.content }
                val missing = urls.firstOrNull { url -> files.none { urlOf(it.name) == url } }
                if (missing != null) return reply(exchange, 400, """{"error":{"code":"invalidParameterValue","message":"Parameter $missing doesn't exist."}}""")
                files.removeAll { urlOf(it.name) in urls }
                reply(exchange, 200, """{"name":"camera.delete","results":{"fileUrls":[]},"state":"done"}""")
            }

            else -> reply(exchange, 400, """{"error":{"code":"unknownCommand","message":"$name"}}""")
        }
    }

    private fun done(id: String): String {
        val names = synchronized(pending) { pending[id]!!.names }
        if (omitFileUrl) return """{"name":"camera.takePicture","state":"done","results":{}}"""
        return buildJsonObject {
            put("name", "camera.takePicture"); put("state", "done")
            put("results", buildJsonObject {
                put("_fileGroup", buildJsonArray { names.forEach { add(JsonPrimitive(urlOf(it))) } })
                put("_localFileGroup", buildJsonArray { names.forEach { add(JsonPrimitive("/DCIM/Camera01/$it")) } })
                put("fileUrl", urlOf(names.first()))
            })
        }.toString()
    }

    private fun status(exchange: HttpExchange, body: JsonObject) {
        if (dropNextStatus > 0) {
            dropNextStatus--
            return exchange.close()
        }
        val id = body["id"]!!.jsonPrimitive.content
        val p = synchronized(pending) { pending[id] } ?: return reply(exchange, 400, """{"error":{"code":"invalidParameterValue","message":"no such id"}}""")
        if (neverFinish || --p.pollsLeft > 0) {
            return reply(exchange, 200, """{"name":"camera.takePicture","state":"inProgress","id":"$id","progress":{"completion":0.5}}""")
        }
        reply(exchange, 200, done(id))
    }

    private fun download(exchange: HttpExchange, name: String) {
        downloads.incrementAndGet()
        val file = files.firstOrNull { it.name == name } ?: return reply(exchange, 404, "")
        val range = exchange.requestHeaders.getFirst("Range")?.takeIf { supportsRange }
        val start = range?.let { Regex("""bytes=(\d+)-""").find(it)?.groupValues?.get(1)?.toInt() } ?: 0
        if (start > file.bytes.size) return reply(exchange, 416, "")
        val length = file.bytes.size - start
        if (range != null) exchange.responseHeaders.add("Content-Range", "bytes $start-${file.bytes.size - 1}/${file.bytes.size}")
        exchange.sendResponseHeaders(if (range != null) 206 else 200, if (length == 0) -1 else length.toLong())
        val cut = cutDownloadAfter
        cutDownloadAfter = null
        val out = exchange.responseBody
        if (cut != null && cut < length) {
            out.write(file.bytes, start, cut)
            out.flush()
            exchange.close()     // hangs up before the stated length
            return
        }
        out.write(file.bytes, start, length)
        out.close()
    }

    private fun reply(exchange: HttpExchange, code: Int, body: String) {
        val bytes = body.toByteArray(Charsets.UTF_8)
        leave()
        exchange.responseHeaders.add("Content-Type", "application/json")
        exchange.sendResponseHeaders(code, if (bytes.isEmpty()) -1 else bytes.size.toLong())
        if (bytes.isNotEmpty()) exchange.responseBody.write(bytes)
        exchange.close()
    }

    companion object {
        val OPTION: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy:MM:dd HH:mm:ss")
        val NAME: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyyMMdd_HHmmss")
    }
}
