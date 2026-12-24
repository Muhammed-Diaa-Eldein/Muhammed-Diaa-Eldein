package com.mantistours.field.core.upload

import com.mantistours.field.core.job.JobFolder
import com.mantistours.field.core.job.MarksFile
import com.mantistours.field.core.job.UploadedFile
import com.mantistours.field.core.time.CameraTime
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.Clock
import java.io.File

/** What the screen is told while a job is being sent. Calls arrive on the uploading thread. */
interface UploadWatcher {
    /** Before anything is sent: the full list, and for each file whether the office already has it. */
    fun planned(files: List<PlannedFile>) {}

    fun fileStarted(remotePath: String, size: Long) {}

    fun fileProgress(remotePath: String, sent: Long, size: Long) {}

    fun fileDone(remotePath: String, size: Long) {}

    /** The office has been told that the phone has sent what it has. */
    fun finished() {}

    /** The office's sentence about what it still needs before the tour can be built. */
    fun waitingFor(what: String) {}
}

class PlannedFile(val remotePath: String, val size: Long, val alreadySent: Boolean)

class SendReport(
    val filesSent: Int,
    val filesAlreadyThere: Int,
    val bytesSent: Long,
    val finished: Boolean,
    /** True when the office was asked to build the tour, which happens only when the scan path went up from this phone. */
    val buildAsked: Boolean = false,
    /** What the office says it still needs before the tour can be built, when it said. */
    val waitingFor: String? = null,
)

/**
 * Sends a whole job: makes it at the office, sends every file that is not there yet, and
 * says "finished". It can be stopped at any moment and run again; files the office has
 * confirmed are remembered in the job's `phone.json` and not sent twice, and a file that
 * was cut off continues from the byte the office last received.
 */
class JobUploader(
    private val api: OfficeApi,
    private val uploader: ResumableUploader,
    private val clock: Clock,
) {
    fun send(
        job: JobFolder,
        extra: List<UploadSource> = emptyList(),
        watcher: UploadWatcher = object : UploadWatcher {},
        cancel: Cancel = Cancel.none(),
        finish: Boolean = true,
    ): SendReport {
        val server = api.baseUrl.toString()
        // Notes about another server say nothing about this one.
        var state = job.updatePhoneState { if (it.server == server) it else it.copy(server = server, uploaded = emptyMap(), finishedUtc = null) }
        val sources = plan(job, extra)
        fun isSent(source: UploadSource): Boolean {
            val done = state.uploaded[source.remotePath] ?: return false
            return done.fingerprint == source.fingerprint && done.size == source.length
        }
        watcher.planned(sources.map { PlannedFile(it.remotePath, it.length, isSent(it)) })

        val log = job.log
        api.createJob(log.client, log.apartment, log.title.ifBlank { null })

        var sent = 0
        var skipped = 0
        var bytes = 0L
        for (source in sources) {
            cancel.throwIfCancelled()
            val size = source.length
            if (isSent(source)) {
                skipped++
                continue
            }
            watcher.fileStarted(source.remotePath, size)
            val fingerprint = source.fingerprint
            val receipt = uploader.upload(log.client, log.apartment, source, { done, total -> watcher.fileProgress(source.remotePath, done, total) }, cancel)
            state = job.updatePhoneState {
                it.copy(
                    uploaded = it.uploaded + (source.remotePath to UploadedFile(size, fingerprint, receipt.sha256, CameraTime.isoUtc(clock.wallMillis()))),
                    // Something new went up after the office was told "finished": it has to be told again.
                    finishedUtc = null,
                )
            }
            watcher.fileDone(source.remotePath, size)
            sent++
            bytes += receipt.sent
        }

        var finished = false
        var buildAsked = false
        var waitingFor: String? = null
        if (finish && (sent > 0 || state.finishedUtc == null)) {
            cancel.throwIfCancelled()
            // The office builds when it is told "finish". The phone says that only when the scan
            // path went up from here; photos alone are announced as "sent", and the computer that
            // later uploads the scanner's files says "finish".
            buildAsked = sources.any { it.remotePath.lowercase() in SCAN_PATH_NAMES }
            waitingFor = if (buildAsked) api.finish(log.client, log.apartment) else api.sent(log.client, log.apartment)
            job.updatePhoneState { it.copy(finishedUtc = CameraTime.isoUtc(clock.wallMillis())) }
            watcher.finished()
            waitingFor?.let { watcher.waitingFor(it) }
            finished = true
        }
        return SendReport(sent, skipped, bytes, finished, buildAsked && waitingFor == null, waitingFor)
    }

    companion object {
        /**
         * The files of a job in the order they are sent: the small text files first (so the
         * office knows what is coming), then the photos, and the big point cloud last.
         */
        fun plan(job: JobFolder, extra: List<UploadSource> = emptyList()): List<UploadSource> {
            val list = ArrayList<UploadSource>()
            fun add(name: String) {
                val file = job.file(name)
                if (file.isFile) list += FileSource(name, file)
            }
            add(JobFolder.JOB_JSON)
            add(JobFolder.CAPTURE_JSON)
            add(MarksFile.NAME)
            val (clouds, others) = extra.partition { it.remotePath.startsWith("cloud.") }
            val (small, large) = others.partition { it.length <= SMALL_FILE }
            list += small.sortedBy { it.remotePath }
            for (folder in listOf(JobFolder.PHOTOS, JobFolder.PHOTOS_RAW, JobFolder.EXTRA)) {
                list += filesIn(File(job.dir, folder)).map { FileSource(folder + "/" + it.name, it) }
            }
            list += large.sortedBy { it.length }
            list += clouds.sortedBy { it.length }
            // A file picked by hand replaces one of the same name from the folder.
            val names = HashSet<String>()
            return list.asReversed().filter { names.add(it.remotePath) }.asReversed()
        }

        private const val SMALL_FILE = 16L * 1024 * 1024

        /** The names the office accepts for the scanner's path file. */
        val SCAN_PATH_NAMES = setOf("trajectory.txt", "trajectory.tum", "traj.txt", "poses.txt")

        private fun filesIn(folder: File): List<File> =
            folder.listFiles().orEmpty()
                .filter { it.isFile && !it.name.startsWith(".") && !it.name.endsWith(".part") && !it.name.endsWith(".tmp") }
                .sortedBy { it.name }
    }
}
