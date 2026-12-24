package com.mantistours.field.work

import android.app.Notification
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.mantistours.field.MainActivity
import com.mantistours.field.MantisApp
import com.mantistours.field.R
import com.mantistours.field.core.job.JobFolder
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.CancelledException
import com.mantistours.field.core.upload.JobUploader
import com.mantistours.field.core.upload.OfficeApi
import com.mantistours.field.core.upload.OfficeException
import com.mantistours.field.core.upload.OfficeProblem
import com.mantistours.field.core.upload.PlannedFile
import com.mantistours.field.core.upload.ResumableUploader
import com.mantistours.field.core.upload.UploadSource
import com.mantistours.field.core.upload.UploadWatcher
import com.mantistours.field.mantis
import com.mantistours.field.platform.UriSource
import com.mantistours.field.state.UiText
import com.mantistours.field.state.formatBytes
import com.mantistours.field.state.officeMessage
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * Sends one job to the office. Runs as a foreground job with a notification, so it goes on
 * with the screen off and the app closed, and Android starts it again by itself after a
 * dropped connection or a restart of the phone. Whatever happens, it continues from the
 * bytes the office already has.
 */
class SendWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    private val app: MantisApp = context.mantis
    private val texts: Context by lazy { app.localized() }
    private val jobDir: String = inputData.getString(KEY_DIR).orEmpty()
    private var lastNotice = 0L

    override suspend fun getForegroundInfo(): ForegroundInfo = foreground(texts.getString(R.string.notif_waiting), 0, 0)

    override suspend fun doWork(): Result {
        val settings = app.settings
        val job = try {
            JobFolder.open(File(jobDir))
        } catch (e: IOException) {
            return fail(officeMessage(e))
        }
        val token = settings.token
        val office = OfficeApi.parseAddress(settings.serverAddress)
        if (token == null || office == null) return fail(UiText(R.string.send_need_signin))

        try {
            setForeground(foreground(texts.getString(R.string.notif_waiting), 0, 0))
        } catch (_: IllegalStateException) {
            // Android did not allow a foreground job right now (the app is in the background on
            // a recent version). The upload still runs; it only has less protection.
        }

        SendBus.put(jobDir, SendState(SendPhase.CONNECTING, files = SendBus.states.value[jobDir]?.files.orEmpty()))
        val cancel = Cancel()
        return try {
            coroutineScope {
                // When Android (or the Pause button) stops this job, stop the request in flight too.
                val watchdog = launch {
                    try {
                        awaitCancellation()
                    } finally {
                        cancel.cancel()
                    }
                }
                try {
                    withContext(Dispatchers.IO) { send(job, office, token, settings.wifiOnly, cancel) }
                } finally {
                    watchdog.cancel()
                }
            }
        } catch (e: CancellationException) {
            SendBus.clear(jobDir)
            throw e
        }
    }

    private fun send(job: JobFolder, office: okhttp3.HttpUrl, token: String, wifiOnly: Boolean, cancel: Cancel): Result {
        val route = app.router.routeToOffice(office, wifiOnly) ?: return waitAndRetry()
        var current = ""
        try {
            route.use {
                val api = OfficeApi(office, route.http, token)
                val uploader = JobUploader(api, ResumableUploader(api, app.clock), app.clock)
                val watcher = object : UploadWatcher {
                    override fun planned(files: List<PlannedFile>) {
                        SendBus.put(jobDir, SendState(SendPhase.SENDING, files.map { SendFile(it.remotePath, it.size, 0, it.alreadySent) }))
                    }

                    override fun fileStarted(remotePath: String, size: Long) {
                        current = remotePath
                        SendBus.change(jobDir) { it.copy(current = remotePath) }
                        notice(force = true)
                    }

                    override fun fileProgress(remotePath: String, sent: Long, size: Long) {
                        SendBus.change(jobDir) { state ->
                            state.copy(files = state.files.map { if (it.remotePath == remotePath) it.copy(sent = sent) else it })
                        }
                        notice(force = false)
                    }

                    override fun fileDone(remotePath: String, size: Long) {
                        SendBus.change(jobDir) { state ->
                            state.copy(files = state.files.map { if (it.remotePath == remotePath) it.copy(sent = size, done = true) else it })
                        }
                    }
                }
                uploader.send(job, pickedFiles(app, job), watcher, cancel)
            }
            SendBus.change(jobDir) { it.copy(phase = SendPhase.DONE, current = null, error = null) }
            return Result.success()
        } catch (e: CancelledException) {
            SendBus.clear(jobDir)
            return Result.failure()                       // stopped on purpose; Android ignores this result
        } catch (e: OfficeException) {
            if (e.problem.temporary) return waitAndRetry()
            if (e.problem == OfficeProblem.SIGNED_OUT) app.settings.token = null
            return fail(officeMessage(e, current))
        } catch (e: IOException) {
            return fail(officeMessage(e, current))
        }
    }

    private fun waitAndRetry(): Result {
        SendBus.change(jobDir) { it.copy(phase = SendPhase.WAITING, current = null) }
        return Result.retry()
    }

    private fun fail(message: UiText): Result {
        val old = SendBus.states.value[jobDir]
        SendBus.put(jobDir, SendState(SendPhase.FAILED, files = old?.files.orEmpty(), error = message))
        return Result.failure(workDataOf(KEY_ERROR to message.resolve(texts)))
    }

    /** Refreshes the notification, at most once a second. */
    private fun notice(force: Boolean) {
        val now = SystemClock.elapsedRealtime()
        if (!force && now - lastNotice < 1000) return
        lastNotice = now
        val state = SendBus.states.value[jobDir] ?: return
        val line = texts.getString(R.string.notif_progress, formatBytes(texts, state.sentBytes), formatBytes(texts, state.totalBytes))
        try {
            setForegroundAsync(foreground(line, state.sentBytes, state.totalBytes))
        } catch (_: IllegalStateException) {
            // See doWork(): not allowed right now, the upload goes on regardless.
        }
    }

    private fun foreground(line: String, sent: Long, total: Long): ForegroundInfo {
        val name = File(jobDir).let { (it.parentFile?.name.orEmpty() + " / " + it.name).trim(' ', '/') }
        val open = PendingIntent.getActivity(
            applicationContext, 0,
            Intent(applicationContext, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val notification: Notification = NotificationCompat.Builder(applicationContext, MantisApp.CHANNEL_SEND)
            .setSmallIcon(R.drawable.ic_stat_transfer)
            .setContentTitle(texts.getString(R.string.notif_title, name))
            .setContentText(line)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(open)
            .setProgress(1000, if (total > 0) (sent * 1000 / total).toInt() else 0, total <= 0)
            .build()
        val id = NOTIFICATION_BASE + (jobDir.hashCode() and 0xFFFF)
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ForegroundInfo(id, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            ForegroundInfo(id, notification)
        }
    }

    companion object {
        const val KEY_DIR = "dir"
        const val KEY_ERROR = "error"
        private const val NOTIFICATION_BASE = 4100

        fun workName(jobDir: String): String = "send:$jobDir"

        /** Starts (or keeps) sending this job. Android waits for a connection by itself. */
        fun start(context: Context, jobDir: String, wifiOnly: Boolean) {
            val request = OneTimeWorkRequestBuilder<SendWorker>()
                .setInputData(workDataOf(KEY_DIR to jobDir))
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(if (wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED)
                        .build(),
                )
                .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS)
                .build()
            SendBus.put(jobDir, SendState(SendPhase.WAITING))
            WorkManager.getInstance(context).enqueueUniqueWork(workName(jobDir), ExistingWorkPolicy.REPLACE, request)
        }

        fun stop(context: Context, jobDir: String) {
            WorkManager.getInstance(context).cancelUniqueWork(workName(jobDir))
            SendBus.clear(jobDir)
        }

        /** The scanner files the operator added on the Files step, read where they lie. */
        fun pickedFiles(context: Context, job: JobFolder): List<UploadSource> =
            job.phoneState().attachments.map { UriSource(context.applicationContext, it.remotePath, Uri.parse(it.source), it.size) }
    }
}
