package com.mantistours.field.core.camera.osc

import com.mantistours.field.core.camera.CameraClock
import com.mantistours.field.core.camera.CameraException
import com.mantistours.field.core.camera.CameraFile
import com.mantistours.field.core.camera.CameraIdentity
import com.mantistours.field.core.camera.CameraProblem
import com.mantistours.field.core.camera.CameraStatus
import com.mantistours.field.core.camera.CardState
import com.mantistours.field.core.camera.ClockSetResult
import com.mantistours.field.core.camera.SetupNote
import com.mantistours.field.core.camera.Shot
import com.mantistours.field.core.camera.StillSettings
import com.mantistours.field.core.camera.StillSetup
import com.mantistours.field.core.camera.TourCamera
import com.mantistours.field.core.net.HttpDownload
import com.mantistours.field.core.time.CameraTime
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.Clock
import com.mantistours.field.core.time.JvmClock
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.io.IOException
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.util.Base64
import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import kotlin.math.roundToInt

/**
 * An Insta360 camera driven over its Open Spherical Camera (OSC) HTTP interface.
 *
 * Written against Insta360's published documentation (see `docs/camera-osc.md` for the
 * exact pages and what each call below relies on). The phone must be on the camera's own
 * Wi-Fi; [http] must already be tied to that network.
 *
 * Rules taken from the documentation and kept here:
 *  - every request carries `X-XSRF-Protected: 1`, `Accept` and a JSON `Content-Type`;
 *  - the camera is never sent a command before it has answered the previous one;
 *  - `/osc/info` is asked at most once a second;
 *  - "are you done?" is asked about once a second.
 */
class OscCamera(
    baseUrl: String = DEFAULT_BASE_URL,
    http: OkHttpClient,
    private val clock: Clock = JvmClock,
    private val pollIntervalMs: Long = 1000,
    private val captureTimeoutMs: Long = 120_000,
) : TourCamera {

    override val driver: String = "osc"

    private val base: HttpUrl = baseUrl.trim().trimEnd('/').toHttpUrl()

    // A command must never be sent twice by accident: no silent retries (a repeated
    // takePicture would be a second photo).
    private val commands: OkHttpClient = http.newBuilder()
        .retryOnConnectionFailure(false)
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .writeTimeout(10, TimeUnit.SECONDS)
        .build()

    private val files: OkHttpClient = http.newBuilder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    private val lock = ReentrantLock()
    private val unsupportedOptions = HashSet<String>()
    private var lastInfoAt: Long? = null
    private var newestKnown: String? = null

    // ------------------------------------------------------------------ TourCamera

    override fun connect(): CameraIdentity = lock.withLock {
        val info = info()
        val manufacturer = info.text("manufacturer").orEmpty()
        val model = info.text("model").orEmpty()
        if (model.isEmpty() && manufacturer.isEmpty() && info["api"] == null) {
            throw CameraException(CameraProblem.NOT_A_CAMERA, "The device at ${base.host} answered, but not like a 360 camera.")
        }
        CameraIdentity(
            manufacturer = manufacturer,
            model = model,
            serialNumber = info.text("serialNumber").orEmpty(),
            firmwareVersion = info.text("firmwareVersion").orEmpty(),
            apiLevels = (info["apiLevel"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content?.toIntOrNull() }.orEmpty(),
        )
    }

    override fun status(): CameraStatus = lock.withLock {
        val state = (state()["state"] as? JsonObject) ?: JsonObject(emptyMap())
        val options = getOptions(listOf("totalSpace", "remainingSpace", "_batteryCapacity"))
        val capacity = options["_batteryCapacity"] as? JsonObject
        val percent = capacity?.number("powerLevel")?.roundToInt()
            ?: state.number("batteryLevel")?.let { (it * 100).roundToInt() }
        val total = options.number("totalSpace")?.toLong()?.takeIf { it > 0 }
        CameraStatus(
            batteryPercent = percent?.coerceIn(0, 100),
            charging = capacity?.number("powerType")?.let { it.roundToInt() == 1 },
            card = cardState(state.text("_cardState")),
            totalBytes = total,
            // The documentation's own example shows 0 for both numbers, so 0 of an unknown total means "not told".
            freeBytes = options.number("remainingSpace")?.toLong()?.takeIf { total != null },
            storageUri = state.text("storageUri"),
        )
    }

    override fun prepareStills(want: StillSettings): StillSetup = lock.withLock {
        val names = listOf(
            "captureMode", "hdr", "hdrSupport", "photoStitching", "photoStitchingSupport",
            "exposureDelay", "exposureDelaySupport",
        )
        val before = getOptions(names)
        val notes = HashSet<SetupNote>()

        val stitchChoices = before.strings("photoStitchingSupport")
        val canStitch = "ondevice" in stitchChoices
        val hdrChoices = before.strings("hdrSupport")
        val canHdr = "hdr" in hdrChoices

        val wanted = LinkedHashMap<String, JsonElement>()
        wanted["captureMode"] = JsonPrimitive("image")
        // The documentation says to send photoStitching only when the camera offers it.
        if (stitchChoices.isNotEmpty()) {
            val value = if (want.stitchInCamera && canStitch) "ondevice" else "none"
            if (value in stitchChoices) wanted["photoStitching"] = JsonPrimitive(value)
        }
        if (want.stitchInCamera && !canStitch) notes += SetupNote.STITCHING_NOT_OFFERED

        // Unstitched HDR gives three files per stop, which the tour cannot use: HDR only together with stitching.
        val hdrOn = want.hdr && canHdr && canStitch && want.stitchInCamera
        if (want.hdr && !canHdr) notes += SetupNote.HDR_NOT_OFFERED
        if (want.hdr && canHdr && !hdrOn) notes += SetupNote.HDR_NEEDS_STITCHING
        if (hdrOn) wanted["hdr"] = JsonPrimitive("hdr") else if ("off" in hdrChoices) wanted["hdr"] = JsonPrimitive("off")

        // The app counts down by itself. A self-timer in the camera would make every photo later than recorded.
        val delayNow = before.number("exposureDelay")
        val delayChoices = (before["exposureDelaySupport"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content?.toDoubleOrNull() }.orEmpty()
        if (delayNow != null && delayNow != 0.0 && 0.0 in delayChoices) wanted["exposureDelay"] = JsonPrimitive(0)

        if (!trySetOptions(wanted)) {
            // One unsupported option makes the camera refuse the whole list: send them one at a time.
            for ((name, value) in wanted) {
                if (!trySetOptions(mapOf(name to value)) && name == "captureMode") notes += SetupNote.SETTINGS_REFUSED
            }
        }

        val after = getOptions(listOf("captureMode", "hdr", "photoStitching", "exposureDelay"))
        val timer = after.number("exposureDelay")?.roundToInt()
        if (timer != null && timer != 0) notes += SetupNote.SELF_TIMER_ON
        newestKnown = runCatching { listFiles(1).firstOrNull()?.name }.getOrNull()
        StillSetup(
            captureMode = after.text("captureMode"),
            hdr = after.text("hdr"),
            stitching = after.text("photoStitching"),
            selfTimerSeconds = timer,
            notes = notes,
        )
    }

    /**
     * Takes one photo. Once the camera has been asked, this waits for it to finish and
     * cannot be cancelled: the camera would take the picture anyway, and the record of
     * when it was taken must not be lost.
     */
    override fun takePhoto(onProgress: (Double) -> Unit, cancel: Cancel): Shot = lock.withLock {
        cancel.throwIfCancelled()
        var modeFixed = false
        var requested = clock.stamp()
        var answer = execute("camera.takePicture", null, check = false)
        var accepted = clock.stamp()
        var error = errorOf(answer)
        if (error != null && error.code == "disabledCommand") {
            // Documented: happens in standby or video mode. Put the camera in photo mode and ask once more.
            trySetOptions(mapOf("captureMode" to JsonPrimitive("image")))
            modeFixed = true
            requested = clock.stamp()
            answer = execute("camera.takePicture", null, check = false)
            accepted = clock.stamp()
            error = errorOf(answer)
        }
        if (error != null) throw error.toException("camera.takePicture")

        val id = answer.text("id")
        var state = answer.text("state")
        var polls = 0
        var misses = 0
        val deadline = accepted.monoMs + captureTimeoutMs
        while (state == "inProgress") {
            if (id == null) throw unexpected("The camera started the photo but gave no number to ask about it.")
            (answer["progress"] as? JsonObject)?.number("completion")?.let { onProgress(it.coerceIn(0.0, 1.0)) }
            if (clock.monoMillis() >= deadline) {
                throw CameraException(CameraProblem.TOOK_TOO_LONG, "The camera did not finish the photo in ${captureTimeoutMs / 1000} seconds.")
            }
            clock.sleep(pollIntervalMs)
            try {
                answer = post("/osc/commands/status", buildJsonObject { put("id", id) })
                polls++
                misses = 0
            } catch (e: CameraException) {
                // One lost answer must not lose the photo. Give up only when the camera stays silent.
                if (e.problem != CameraProblem.NOT_REACHABLE || ++misses >= 4) throw e
                continue
            }
            errorOf(answer)?.let { throw it.toException("camera.takePicture") }
            state = answer.text("state")
        }
        val done = clock.stamp()
        if (state != "done") throw unexpected("The camera answered with state \"$state\".")
        onProgress(1.0)

        val results = answer["results"] as? JsonObject
        val group = results.strings("_fileGroup")
        var primary = results?.text("fileUrl")?.takeIf { it.isNotBlank() } ?: group.firstOrNull()
        if (primary == null) {
            // Seen in Insta360's own release notes for the X6: the photo is saved but no address comes back.
            // Look at the newest file on the card instead.
            val newest = runCatching { listFiles(1).firstOrNull() }.getOrNull()
            if (newest != null && newest.name != newestKnown) primary = newest.url
        }
        if (primary == null) throw unexpected("The camera took the photo but did not say where it saved it.")
        val urls = (if (group.isEmpty()) listOf(primary) else group).map { absolute(it) }
        val shot = Shot(
            primaryUrl = absolute(primary),
            urls = if (absolute(primary) in urls) urls else listOf(absolute(primary)) + urls,
            commandId = id,
            requested = requested,
            accepted = accepted,
            done = done,
            polls = polls,
            modeFixed = modeFixed,
        )
        newestKnown = fileNameOf(shot.primaryUrl)
        shot
    }

    override fun recentPhotos(count: Int, withThumbnails: Boolean): List<CameraFile> = lock.withLock {
        listFiles(count).map { if (withThumbnails) it else CameraFile(it.name, it.url, it.size, it.width, it.height, it.dateTimeZone, null) }
    }

    override fun download(url: String, target: File, onProgress: (Long, Long) -> Unit, cancel: Cancel): Long {
        try {
            return HttpDownload.fetch(files, absolute(url).toHttpUrl(), target, HEADERS_GET, onProgress, cancel)
        } catch (e: IOException) {
            throw CameraException(CameraProblem.NOT_REACHABLE, "The photo could not be copied from the camera: ${e.message}", cause = e)
        }
    }

    override fun delete(urls: List<String>) {
        if (urls.isEmpty()) return
        lock.withLock {
            execute("camera.delete", buildJsonObject { put("fileUrls", buildJsonArray { urls.forEach { add(JsonPrimitive(it)) } }) })
        }
    }

    override fun readClock(): CameraClock = lock.withLock {
        val before = clock.stamp()
        val options = getOptions(listOf("_dateTime", "_sysTimestamp"))
        val after = clock.stamp()
        CameraClock(
            before = before,
            after = after,
            dateTime = options.text("_dateTime"),
            sysTimestampUs = options.number("_sysTimestamp")?.toLong(),
        )
    }

    /**
     * Insta360's documentation lists `_dateTime` among the options that can be read and
     * says options can be "queried/set as needed", but shows no example of setting the
     * clock. So this tries, reads the clock back, and reports honestly what happened.
     * `dateTimeZone` is the name the general OSC standard uses for the same thing.
     */
    override fun trySetClock(to: OffsetDateTime): ClockSetResult = lock.withLock {
        val attempts = listOf(
            "_dateTime" to CameraTime.formatOption(to.toLocalDateTime()),
            "dateTimeZone" to CameraTime.formatWithZone(to),
        )
        var lastRefusal: String? = null
        for ((name, value) in attempts) {
            val sentAt = clock.monoMillis()
            val answer = try {
                execute("camera.setOptions", buildJsonObject { put("options", buildJsonObject { put(name, value) }) }, check = false)
            } catch (e: CameraException) {
                return ClockSetResult(false, detail = e.message)
            }
            val error = errorOf(answer)
            if (error != null) {
                lastRefusal = "${error.code}: ${error.message}"
                continue
            }
            // Accepted. Believe it only if the clock really reads the new time.
            val read = CameraTime.parseOption(getOptions(listOf("_dateTime")).text("_dateTime"))
            val elapsed = (clock.monoMillis() - sentAt) / 1000.0
            val error2 = read?.let { it.toEpochSecond(ZoneOffset.UTC) - to.toLocalDateTime().toEpochSecond(ZoneOffset.UTC) - elapsed }
            val believed = error2 != null && kotlin.math.abs(error2) <= 3.0
            return ClockSetResult(believed, option = name, readBackErrorSeconds = error2, detail = if (believed) null else "The camera accepted the request but its clock did not change.")
        }
        ClockSetResult(false, detail = lastRefusal)
    }

    // ------------------------------------------------------------------ protocol

    private fun info(): JsonObject {
        lastInfoAt?.let { last ->
            val wait = 1000 - (clock.monoMillis() - last)
            if (wait > 0) clock.sleep(wait)
        }
        val request = Request.Builder().url(base.resolve("/osc/info")!!).apply { HEADERS_GET.forEach { (k, v) -> header(k, v) } }.get().build()
        try {
            return send(request, CameraProblem.NOT_A_CAMERA)
        } finally {
            lastInfoAt = clock.monoMillis()
        }
    }

    private fun state(): JsonObject = try {
        post("/osc/state", null)
    } catch (e: CameraException) {
        // The OSC standard sends this request without a body. Should a camera insist on one, try once more with "{}".
        if (e.problem != CameraProblem.UNEXPECTED_ANSWER) throw e
        post("/osc/state", JsonObject(emptyMap()))
    }

    private fun listFiles(count: Int): List<CameraFile> {
        val answer = execute("camera.listFiles", buildJsonObject {
            put("fileType", "image")
            put("entryCount", count)
            put("maxThumbSize", THUMB_SIZE)
        })
        val entries = (answer["results"] as? JsonObject)?.get("entries") as? JsonArray ?: return emptyList()
        return entries.mapNotNull { it as? JsonObject }.mapNotNull { entry ->
            val url = entry.text("fileUrl")?.takeIf { it.isNotBlank() } ?: entry.text("_localFileUrl") ?: return@mapNotNull null
            CameraFile(
                name = entry.text("name")?.takeIf { it.isNotBlank() } ?: fileNameOf(url),
                url = absolute(url),
                size = entry.number("size")?.toLong(),
                width = entry.number("width")?.toInt(),
                height = entry.number("height")?.toInt(),
                dateTimeZone = entry.text("dateTimeZone"),
                thumbnail = entry.text("thumbnail")?.takeIf { it.isNotBlank() }?.let { text ->
                    runCatching { Base64.getMimeDecoder().decode(text) }.getOrNull()?.takeIf { it.isNotEmpty() }
                },
            )
        }
    }

    /** Reads options. Names this camera does not know are left out, and not asked for again. */
    private fun getOptions(names: List<String>): JsonObject {
        val ask = names.filter { it !in unsupportedOptions }
        if (ask.isEmpty()) return JsonObject(emptyMap())
        val answer = execute("camera.getOptions", optionNames(ask), check = false)
        if (errorOf(answer) == null) return options(answer)
        if (ask.size == 1) {
            unsupportedOptions += ask
            return JsonObject(emptyMap())
        }
        // The camera refuses the whole list when it does not know one name. Find out which.
        val found = LinkedHashMap<String, JsonElement>()
        for (name in ask) {
            val one = execute("camera.getOptions", optionNames(listOf(name)), check = false)
            if (errorOf(one) != null) unsupportedOptions += name else found.putAll(options(one))
        }
        return JsonObject(found)
    }

    private fun optionNames(names: List<String>): JsonObject =
        buildJsonObject { put("optionNames", buildJsonArray { names.forEach { add(JsonPrimitive(it)) } }) }

    private fun options(answer: JsonObject): JsonObject =
        ((answer["results"] as? JsonObject)?.get("options") as? JsonObject) ?: JsonObject(emptyMap())

    private fun trySetOptions(options: Map<String, JsonElement>): Boolean {
        if (options.isEmpty()) return true
        val answer = execute("camera.setOptions", buildJsonObject { put("options", JsonObject(options)) }, check = false)
        return errorOf(answer) == null
    }

    private fun execute(name: String, parameters: JsonObject?, check: Boolean = true): JsonObject {
        val answer = post("/osc/commands/execute", buildJsonObject {
            put("name", name)
            if (parameters != null) put("parameters", parameters)
        })
        if (check) errorOf(answer)?.let { throw it.toException(name) }
        return answer
    }

    private fun post(path: String, body: JsonObject?): JsonObject {
        val text = body?.toString().orEmpty()
        val request = Request.Builder()
            .url(base.resolve(path)!!)
            .header("Accept", "application/json")
            .header("X-XSRF-Protected", "1")
            .post(text.toRequestBody(JSON_TYPE))
            .build()
        return send(request, CameraProblem.UNEXPECTED_ANSWER)
    }

    private fun send(request: Request, ifNotJson: CameraProblem): JsonObject {
        val text: String
        val code: Int
        try {
            commands.newCall(request).execute().use { response ->
                code = response.code
                text = response.body?.string().orEmpty()
            }
        } catch (e: IOException) {
            throw CameraException(
                CameraProblem.NOT_REACHABLE,
                "No answer from the camera at ${base.host}. Check that the phone is on the camera's Wi-Fi and the camera is awake.",
                cause = e,
            )
        }
        val json = try {
            Json.parseToJsonElement(text) as? JsonObject
        } catch (_: SerializationException) {
            null
        } catch (_: IllegalArgumentException) {
            null
        }
        // An error can arrive with HTTP 200 or with HTTP 400; in both cases the JSON says what it is.
        if (json == null || (code !in 200..299 && errorOf(json) == null)) {
            throw CameraException(ifNotJson, "The camera answered ${request.url.encodedPath} in a way this app does not understand (HTTP $code).")
        }
        return json
    }

    private class OscError(val code: String, val message: String) {
        fun toException(command: String): CameraException {
            val problem = when (code) {
                "unactivated" -> CameraProblem.NOT_ACTIVATED
                "disabledCommand", "cameraInExclusiveUse" -> CameraProblem.NOT_READY
                else -> CameraProblem.REFUSED
            }
            return CameraException(problem, "$command: $message", code = code)
        }
    }

    private fun errorOf(answer: JsonObject): OscError? {
        val error = answer["error"] as? JsonObject
        if (error == null && answer.text("state") != "error") return null
        // The documentation's own example has a stray space after the code.
        return OscError(error?.text("code")?.trim().orEmpty(), error?.text("message")?.trim().orEmpty())
    }

    private fun unexpected(message: String) = CameraException(CameraProblem.UNEXPECTED_ANSWER, message)

    private fun absolute(url: String): String =
        if (url.startsWith("http://") || url.startsWith("https://")) url else (base.resolve(url)?.toString() ?: url)

    private fun cardState(text: String?): CardState = when (text?.trim()?.trimEnd(':')) {
        "pass" -> CardState.OK
        "noCard" -> CardState.NO_CARD
        "noSpace" -> CardState.FULL
        "invalidFormat" -> CardState.BAD_FORMAT
        "writeProtect" -> CardState.WRITE_PROTECTED
        "otherError" -> CardState.OTHER_ERROR
        else -> CardState.UNKNOWN
    }

    companion object {
        /** The camera's address when the phone is on the camera's own Wi-Fi. */
        const val DEFAULT_BASE_URL = "http://192.168.42.1"

        /** The preview size Insta360's documentation uses in its example. */
        const val THUMB_SIZE = 100

        private val JSON_TYPE = "application/json;charset=utf-8".toMediaType()
        private val HEADERS_GET = mapOf("Accept" to "application/json", "X-XSRF-Protected" to "1")

        /** `IMG_20180101_051113_00_042.jpg` from `http://192.168.42.1:80/DCIM/Camera01/IMG_20180101_051113_00_042.jpg`. */
        fun fileNameOf(url: String): String {
            val path = url.substringBefore('?').substringBefore('#').trimEnd('/')
            val last = path.substringAfterLast('/')
            return runCatching { java.net.URLDecoder.decode(last.replace("+", "%2B"), "UTF-8") }.getOrDefault(last)
        }
    }
}

// ---------------------------------------------------------------------- JSON helpers

private fun JsonObject.text(name: String): String? =
    (this[name] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.content

private fun JsonObject.number(name: String): Double? =
    (this[name] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.content?.toDoubleOrNull()

private fun JsonObject?.strings(name: String): List<String> =
    (this?.get(name) as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p !is JsonNull }?.content }.orEmpty()
