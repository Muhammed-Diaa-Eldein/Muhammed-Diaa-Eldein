package com.mantistours.field.state

import android.app.Application
import android.content.Intent
import android.media.AudioManager
import android.media.ToneGenerator
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import androidx.work.WorkInfo
import androidx.work.WorkManager
import com.mantistours.field.MantisApp
import com.mantistours.field.R
import com.mantistours.field.core.camera.CameraStatus
import com.mantistours.field.core.camera.SetupNote
import com.mantistours.field.core.camera.StillSettings
import com.mantistours.field.core.camera.TourCamera
import com.mantistours.field.core.capture.CaptureSession
import com.mantistours.field.core.job.Attachment
import com.mantistours.field.core.job.JobFolder
import com.mantistours.field.core.job.ScannerFileKind
import com.mantistours.field.core.job.StopRecord
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.CancelledException
import com.mantistours.field.core.time.Stamp
import com.mantistours.field.core.upload.JobUploader
import com.mantistours.field.platform.NetworkRouter
import com.mantistours.field.platform.UriSource
import com.mantistours.field.work.SendBus
import com.mantistours.field.work.SendFile
import com.mantistours.field.work.SendPhase
import com.mantistours.field.work.SendState
import com.mantistours.field.work.SendWorker
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException

enum class CameraPhase { OFF, CONNECTING, ON }

data class CameraUi(
    val phase: CameraPhase = CameraPhase.OFF,
    val practice: Boolean = false,
    val model: String = "",
    val status: CameraStatus? = null,
    val notes: Set<SetupNote> = emptySet(),
    /** How far the camera's clock is from the phone's, when it is far enough to mention. */
    val clockOffSeconds: Double? = null,
    val error: UiText? = null,
)

sealed class ShotUi {
    data object Idle : ShotUi()
    data class Countdown(val secondsLeft: Int) : ShotUi()
    data object Taking : ShotUi()
}

data class PullUi(
    val running: Boolean = false,
    val photo: Int = 0,
    val photos: Int = 0,
    val fraction: Float = 0f,
    val failed: Int = 0,
)

data class JobUi(
    val loaded: Boolean = false,
    val broken: UiText? = null,
    val client: String = "",
    val apartment: String = "",
    val title: String = "",
    /** The stops that are part of the tour, newest first. */
    val stops: List<StopRecord> = emptyList(),
    val scanStart: Stamp? = null,
    val camera: CameraUi = CameraUi(),
    val shot: ShotUi = ShotUi.Idle,
    val shotError: UiText? = null,
    val pull: PullUi = PullUi(),
    /** Photos taken but not yet copied to the phone. */
    val toPull: Int = 0,
    val attachments: List<Attachment> = emptyList(),
    /** Picked files (by where they are) that the phone can no longer open. */
    val unreadable: Set<String> = emptySet(),
    /** Everything that goes to the office, with what has already arrived. */
    val plan: List<SendFile> = emptyList(),
    val finishedUtc: String? = null,
    val signedIn: Boolean = false,
    val wifiOnly: Boolean = false,
)

/** One job: taking the photos, collecting the files, sending them. */
class JobViewModel(application: Application, private val dir: String) : AndroidViewModel(application) {
    private val app = application as MantisApp
    private val link = app.cameraLink

    // One conversation with the camera at a time, in the order it was asked for.
    private val cameraLane = Dispatchers.IO.limitedParallelism(1)

    private var job: JobFolder? = null
    private var session: CaptureSession? = null
    private var sessionCamera: TourCamera? = null
    private var shotJob: Job? = null
    private var pullCancel: Cancel? = null
    private val tone: ToneGenerator? = try {
        ToneGenerator(AudioManager.STREAM_NOTIFICATION, 90)
    } catch (_: RuntimeException) {
        null                                              // no sound on this phone right now; not worth failing for
    }

    /** The job's folder on the phone. */
    val jobDir: String get() = dir

    private val state = MutableStateFlow(JobUi(signedIn = app.settings.token != null, wifiOnly = app.settings.wifiOnly))
    val ui: StateFlow<JobUi> get() = state

    /** How sending is going; null when nothing is being sent and nothing was. */
    val send: StateFlow<SendState?> = combine(
        SendBus.states.map { it[dir] },
        WorkManager.getInstance(app).getWorkInfosForUniqueWorkFlow(SendWorker.workName(dir)),
    ) { live, records ->
        live ?: when (records.firstOrNull()?.state) {
            WorkInfo.State.ENQUEUED, WorkInfo.State.BLOCKED -> SendState(SendPhase.WAITING)
            WorkInfo.State.RUNNING -> SendState(SendPhase.SENDING)
            WorkInfo.State.FAILED -> SendState(
                SendPhase.FAILED,
                error = records.first().outputData.getString(SendWorker.KEY_ERROR)?.let { UiText(R.string.plain, it) },
            )
            else -> null
        }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), null)

    init {
        viewModelScope.launch {
            val opened = withContext(Dispatchers.IO) {
                try {
                    JobFolder.open(File(dir))
                } catch (e: IOException) {
                    e
                }
            }
            if (opened is JobFolder) {
                job = opened
                publish()
                refreshPlan()
                // The camera may still be connected from before (another job, or the phone was turned).
                if (link.camera != null) connect(practice = link.practice, reuse = true)
            } else {
                state.update { it.copy(loaded = true, broken = UiText(R.string.err_file_unreadable, (opened as? IOException)?.message.orEmpty())) }
            }
        }
        viewModelScope.launch {
            var last: SendPhase? = null
            send.collect { now ->
                // When sending ends (either way), read again what has arrived.
                if (now?.phase != last && (now?.phase == SendPhase.DONE || now?.phase == SendPhase.FAILED)) refreshPlan()
                last = now?.phase
            }
        }
    }

    /** Copies what is on disk into what the screen shows. */
    private fun publish() {
        val folder = job ?: return
        val log = folder.log
        val kept = log.keptStops()
        state.update {
            it.copy(
                loaded = true,
                client = log.client,
                apartment = log.apartment,
                title = log.title,
                stops = kept.asReversed(),
                scanStart = log.scanStart,
                toPull = kept.count { stop -> stop.localPath == null },
                signedIn = app.settings.token != null,
            )
        }
    }

    /** Called when the screen comes back (for example after signing in, or from another job). */
    fun refresh() {
        if (job == null) return
        publish()
        refreshPlan()
        val current = link.camera
        if (current == null) {
            // The camera was let go elsewhere.
            if (session != null) {
                session = null
                sessionCamera = null
                state.update { it.copy(camera = CameraUi()) }
            }
        } else if (current !== sessionCamera && state.value.camera.phase != CameraPhase.CONNECTING) {
            connect(practice = link.practice, reuse = true)
        }
    }

    // ---------------------------------------------------------------- camera

    fun connect(practice: Boolean, joined: NetworkRouter.Lease? = null, reuse: Boolean = false) {
        val folder = job ?: return
        if (state.value.camera.phase == CameraPhase.CONNECTING) return
        state.update { it.copy(camera = it.camera.copy(phase = CameraPhase.CONNECTING, error = null), shotError = null) }
        viewModelScope.launch {
            val outcome: Any = withContext(cameraLane) {
                try {
                    val camera = link.camera.takeIf { reuse } ?: if (practice) link.openPractice() else link.openReal(joined)
                    val made = CaptureSession(folder, camera, app.clock)
                    val connected = made.connect(StillSettings(hdr = app.settings.hdr))
                    session = made
                    sessionCamera = camera
                    connected
                } catch (e: Exception) {
                    session = null
                    sessionCamera = null
                    link.close()
                    e
                }
            }
            if (outcome is CaptureSession.Connected) {
                val off = outcome.clock?.cameraMinusPhone?.let { seconds ->
                    // The camera shows local time and the app reads it as if it were UTC, so a
                    // difference of a whole time zone is normal. Mention only what is left over.
                    val zone = java.util.TimeZone.getDefault().getOffset(System.currentTimeMillis()) / 1000.0
                    (seconds - zone).takeIf { kotlin.math.abs(it) > 20 * 60 }
                }
                state.update {
                    it.copy(
                        camera = CameraUi(
                            phase = CameraPhase.ON,
                            practice = link.practice,
                            model = outcome.identity.model,
                            status = outcome.status,
                            notes = outcome.setup.notes,
                            clockOffSeconds = off,
                        ),
                    )
                }
                publish()
            } else {
                state.update { it.copy(camera = CameraUi(error = cameraMessage(outcome as Throwable))) }
            }
        }
    }

    /** Asks the phone to join the camera's Wi-Fi (Android 10+), then connects. */
    fun joinAndConnect(namePrefix: String, password: String) {
        if (state.value.camera.phase == CameraPhase.CONNECTING) return
        app.settings.cameraWifiPrefix = namePrefix.trim()
        state.update { it.copy(camera = it.camera.copy(phase = CameraPhase.CONNECTING, error = null)) }
        viewModelScope.launch {
            val lease = withContext(Dispatchers.IO) { app.router.joinCameraWifi(namePrefix.trim(), password) }
            state.update { it.copy(camera = it.camera.copy(phase = CameraPhase.OFF)) }
            if (lease == null) {
                state.update { it.copy(camera = CameraUi(error = UiText(R.string.cam_join_failed))) }
            } else {
                connect(practice = false, joined = lease)
            }
        }
    }

    fun disconnect() {
        shotJob?.cancel()
        pullCancel?.cancel()
        session = null
        sessionCamera = null
        viewModelScope.launch {
            withContext(cameraLane) { link.close() }
            state.update { it.copy(camera = CameraUi(), shot = ShotUi.Idle) }
        }
    }

    /** Asks the camera for battery and free space again. */
    fun refreshCamera() {
        val live = session ?: return
        viewModelScope.launch {
            val outcome: Any = withContext(cameraLane) {
                try {
                    live.status()
                } catch (e: Exception) {
                    e
                }
            }
            if (outcome is CameraStatus) {
                state.update { it.copy(camera = it.camera.copy(status = outcome, error = null)) }
            } else {
                // The camera went away (switched off, out of range, the phone changed Wi-Fi).
                session = null
                sessionCamera = null
                withContext(cameraLane) { link.close() }
                state.update { it.copy(camera = CameraUi(error = cameraMessage(outcome as Throwable))) }
            }
        }
    }

    // ---------------------------------------------------------------- photos

    fun markScanStart() {
        val folder = job ?: return
        val live = session
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                // Stamped here, on the phone; no need for the camera to be connected.
                if (live != null) {
                    live.markScanStart()
                } else {
                    val now = app.clock.stamp()
                    folder.update { it.copy(scanStart = now) }
                }
            }
            publish()
        }
    }

    /** Counts down, then takes the photo. [replaces] is the stop to retake, if any. */
    fun shoot(replaces: Int? = null) {
        val live = session ?: return
        if (state.value.shot != ShotUi.Idle || state.value.pull.running) return
        state.update { it.copy(shotError = null) }
        shotJob = viewModelScope.launch {
            try {
                for (left in app.settings.countdownSeconds downTo 1) {
                    state.update { it.copy(shot = ShotUi.Countdown(left)) }
                    beep(short = true)
                    delay(1000)
                }
                state.update { it.copy(shot = ShotUi.Taking) }
                beep(short = false)
                // From here on the photo is not interrupted: the camera may already be exposing.
                val outcome: Any = withContext(cameraLane) {
                    try {
                        val stop = live.takeStop(replaces = replaces)
                        // Battery and space change with every photo; a failure here must not spoil the stop.
                        val status = try {
                            live.status()
                        } catch (_: Exception) {
                            null
                        }
                        stop to status
                    } catch (e: Exception) {
                        e
                    }
                }
                if (outcome is Throwable) {
                    state.update { it.copy(shotError = cameraMessage(outcome)) }
                } else {
                    val status = (outcome as Pair<*, *>).second as? CameraStatus
                    beep(short = false)
                    if (status != null) state.update { it.copy(camera = it.camera.copy(status = status)) }
                    publish()
                    refreshPlan()
                }
            } finally {
                state.update { it.copy(shot = ShotUi.Idle) }
            }
        }
    }

    /** Stops the countdown. Has no effect once the camera has been told to take the photo. */
    fun cancelCountdown() {
        if (state.value.shot is ShotUi.Countdown) shotJob?.cancel()
    }

    fun setLabel(stopId: Int, label: String) = edit { it.setLabel(stopId, label) }

    fun deleteStop(stopId: Int) = edit { it.deleteStop(stopId) }

    private fun edit(change: (CaptureSession) -> Unit) {
        val folder = job ?: return
        // Notes and removals work without a camera: a session on the practice camera does nothing but write.
        val writer = session ?: CaptureSession(folder, com.mantistours.field.core.camera.DemoCamera(app.clock), app.clock)
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                try {
                    change(writer)
                } catch (_: IOException) {
                    // The disk refused; the screen shows what is really stored.
                }
            }
            publish()
            refreshPlan()
        }
    }

    private fun beep(short: Boolean) {
        try {
            tone?.startTone(if (short) ToneGenerator.TONE_PROP_BEEP else ToneGenerator.TONE_PROP_ACK, if (short) 120 else 250)
        } catch (_: RuntimeException) {
            // Sound is a nicety.
        }
    }

    // ---------------------------------------------------------------- files

    /** Copies the photos that are still on the camera to the phone. */
    fun pullPhotos() {
        val live = session ?: return
        if (state.value.pull.running || state.value.shot != ShotUi.Idle) return
        val cancel = Cancel()
        pullCancel = cancel
        state.update { it.copy(pull = PullUi(running = true, photos = it.toPull)) }
        viewModelScope.launch {
            val failed = withContext(cameraLane) {
                try {
                    live.pullPhotos(
                        onProgress = { p ->
                            val part = if (p.totalBytes > 0) p.bytes.toFloat() / p.totalBytes else 0f
                            state.update {
                                it.copy(pull = PullUi(true, p.photo, p.photos, ((p.photo - 1) + part) / p.photos.coerceAtLeast(1)))
                            }
                        },
                        cancel = cancel,
                    ).failed.size
                } catch (_: CancelledException) {
                    0
                } catch (_: Exception) {
                    -1
                }
            }
            publish()
            state.update { it.copy(pull = PullUi(failed = if (failed < 0) it.toPull else failed)) }
            refreshPlan()
        }
    }

    fun stopPulling() {
        pullCancel?.cancel()
    }

    /** Adds files picked with the phone's file picker. They are read where they are, not copied. */
    fun addFiles(uris: List<Uri>) {
        val folder = job ?: return
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                for (uri in uris) {
                    try {
                        // Keep the right to read this file after the app is closed and opened again.
                        app.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    } catch (_: SecurityException) {
                        // This provider gives access only for now; sending still works while the app stays open.
                    }
                    val facts = UriSource.describe(app, uri) ?: continue
                    val name = facts.name.ifBlank { uri.lastPathSegment.orEmpty().substringAfterLast('/') }.ifBlank { "file" }
                    val kind = ScannerFileKind.guess(name) ?: ScannerFileKind.OTHER
                    put(folder, Attachment(kind.remotePath(name), uri.toString(), name, facts.size.coerceAtLeast(0), kind))
                }
            }
            publishFiles()
        }
    }

    fun setKind(attachment: Attachment, kind: ScannerFileKind) {
        val folder = job ?: return
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                folder.updatePhoneState { it.copy(attachments = it.attachments.filter { a -> a.source != attachment.source }) }
                put(folder, attachment.copy(kind = kind, remotePath = kind.remotePath(attachment.displayName)))
            }
            publishFiles()
        }
    }

    fun removeFile(attachment: Attachment) {
        val folder = job ?: return
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                folder.updatePhoneState { it.copy(attachments = it.attachments.filter { a -> a.source != attachment.source }) }
                try {
                    app.contentResolver.releasePersistableUriPermission(Uri.parse(attachment.source), Intent.FLAG_GRANT_READ_URI_PERMISSION)
                } catch (_: SecurityException) {
                    // It was never kept.
                }
            }
            publishFiles()
        }
    }

    /** One file per name at the office: a new path, cloud or rig file takes the place of the old one. */
    private fun put(folder: JobFolder, attachment: Attachment) {
        folder.updatePhoneState { old ->
            old.copy(attachments = old.attachments.filter { it.remotePath != attachment.remotePath && it.source != attachment.source } + attachment)
        }
    }

    private suspend fun publishFiles() {
        refreshPlanNow()
    }

    private fun refreshPlan() {
        viewModelScope.launch { refreshPlanNow() }
    }

    private suspend fun refreshPlanNow() {
        val folder = job ?: return
        val (phone, lines, gone) = withContext(Dispatchers.IO) {
            val phone = folder.phoneState()
            val gone = phone.attachments.filter { UriSource.describe(app, Uri.parse(it.source)) == null }.map { it.source }.toSet()
            val lines = try {
                JobUploader.plan(folder, SendWorker.pickedFiles(app, folder)).map { source ->
                    val size = source.length
                    val record = phone.uploaded[source.remotePath]
                    val sent = record != null && record.size == size && record.fingerprint == source.fingerprint
                    SendFile(source.remotePath, size, if (sent) size else 0, sent)
                }
            } catch (_: Exception) {
                emptyList()
            }
            Triple(phone, lines, gone)
        }
        state.update {
            it.copy(
                attachments = phone.attachments,
                unreadable = gone,
                plan = lines,
                finishedUtc = phone.finishedUtc,
                signedIn = app.settings.token != null,
            )
        }
    }

    // ---------------------------------------------------------------- send

    fun setWifiOnly(on: Boolean) {
        app.settings.wifiOnly = on
        state.update { it.copy(wifiOnly = on) }
    }

    fun startSending() {
        if (app.settings.token == null) return
        SendWorker.start(app, dir, app.settings.wifiOnly)
    }

    fun pauseSending() {
        SendWorker.stop(app, dir)
        refreshPlan()
    }

    override fun onCleared() {
        // The camera stays connected (CameraLink keeps it) so that turning the phone or
        // stepping back to the list does not drop it. A copy in progress is stopped: it
        // continues from the same byte next time.
        pullCancel?.cancel()
        tone?.release()
    }

    class Factory(private val application: Application, private val dir: String) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T = JobViewModel(application, dir) as T
    }
}
