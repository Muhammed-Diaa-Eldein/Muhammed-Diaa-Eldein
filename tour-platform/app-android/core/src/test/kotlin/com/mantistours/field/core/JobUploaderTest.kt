package com.mantistours.field.core

import com.mantistours.field.core.camera.DemoCamera
import com.mantistours.field.core.camera.StillSettings
import com.mantistours.field.core.capture.CaptureSession
import com.mantistours.field.core.fakes.FakeOfficeServer
import com.mantistours.field.core.fakes.ManualClock
import com.mantistours.field.core.job.JobFolder
import com.mantistours.field.core.job.JobStore
import com.mantistours.field.core.job.MarksBase
import com.mantistours.field.core.job.MarksSetting
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.CancelledException
import com.mantistours.field.core.upload.FileSource
import com.mantistours.field.core.upload.JobUploader
import com.mantistours.field.core.upload.OfficeApi
import com.mantistours.field.core.upload.OfficeException
import com.mantistours.field.core.upload.PlannedFile
import com.mantistours.field.core.upload.ResumableUploader
import com.mantistours.field.core.upload.UploadWatcher
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.time.ZoneId

class JobUploaderTest {
    @TempDir
    lateinit var dir: File
    private lateinit var server: FakeOfficeServer
    private lateinit var api: OfficeApi
    private lateinit var job: JobFolder
    private val http = OkHttpClient()
    private val clock = ManualClock()

    @BeforeEach
    fun start() {
        server = FakeOfficeServer(File(dir, "office"))
        server.restartAtZeroAllowed = true
        api = OfficeApi(server.baseUrl.toHttpUrl(), http)
        api.login(server.email, server.password)

        job = JobStore(File(dir, "jobs")).create("Nile Homes", "Tower B - 12", "Sample flat", clock, "test", "phone")
        job.update { it.copy(marks = MarksSetting(MarksBase.SINCE_SCAN_START)) }
        val session = CaptureSession(job, DemoCamera(clock, ZoneId.of("Africa/Cairo")), clock)
        session.connect(StillSettings())
        session.markScanStart()
        for (room in listOf("Kitchen", "Hall", "Bedroom")) {
            clock.advance(20_000)
            session.takeStop(room)
        }
        session.pullPhotos()
    }

    @AfterEach
    fun stop() {
        server.close()
        http.dispatcher.executorService.shutdown()
        http.connectionPool.evictAll()
    }

    private fun uploader() = JobUploader(api, ResumableUploader(api, clock, 64 * 1024, patience = 2), clock)

    private fun scannerFile(name: String, size: Int): File = File(dir, "scanner/$name").apply {
        parentFile.mkdirs()
        writeBytes(ByteArray(size) { (it % 97).toByte() })
    }

    private class Recorder : UploadWatcher {
        var plan: List<PlannedFile> = emptyList()
        val started = ArrayList<String>()
        val done = ArrayList<String>()
        var finished = 0
        override fun planned(files: List<PlannedFile>) { plan = files }
        override fun fileStarted(remotePath: String, size: Long) { started += remotePath }
        override fun fileDone(remotePath: String, size: Long) { done += remotePath }
        override fun finished() { finished++ }
    }

    @Test
    fun `a job goes up small files first then photos then the point cloud and is finished once`() {
        val extra = listOf(
            FileSource("cloud.laz", scannerFile("scan_0001.laz", 20_000_000)),
            FileSource("trajectory.txt", scannerFile("traj.txt", 40_000)),
        )
        val watcher = Recorder()
        val report = uploader().send(job, extra, watcher)

        val photos = job.photosDir.list()!!.sorted().map { "photos/$it" }
        assertEquals(listOf("job.json", "capture.json", "marks.txt", "trajectory.txt") + photos + "cloud.laz", watcher.started)
        assertEquals(watcher.started, watcher.done)
        assertEquals(watcher.started, watcher.plan.map { it.remotePath })
        assertTrue(watcher.plan.none { it.alreadySent })
        assertEquals(8, report.filesSent)
        assertTrue(report.finished)
        assertEquals(1, watcher.finished)

        assertEquals(listOf(Triple("Nile Homes", "Tower B - 12", "Sample flat")), server.jobs.toList())
        assertEquals(listOf("Nile Homes/Tower B - 12"), server.finished.toList())
        for (path in watcher.started) assertTrue(server.isComplete("Nile Homes", "Tower B - 12", path), path)
        // The office's folder now has the shape the pipeline expects.
        val office = File(dir, "office/Nile Homes/Tower B - 12")
        assertEquals(setOf("job.json", "capture.json", "marks.txt", "trajectory.txt", "cloud.laz", "photos"), office.list()!!.toSet())
        assertEquals(job.captureFile.readText(), File(office, "capture.json").readText())
        // The phone's own notes and previews stay on the phone.
        assertFalse(File(office, "phone.json").exists())
        assertFalse(File(office, ".thumbs").exists())
        assertNotNull(job.phoneState().finishedUtc)
    }

    @Test
    fun `running it again sends nothing and does not finish twice`() {
        uploader().send(job)
        val puts = server.puts.get()
        val watcher = Recorder()
        val report = uploader().send(job, watcher = watcher)
        assertEquals(0, report.filesSent)
        assertEquals(6, report.filesAlreadyThere)
        assertFalse(report.finished)
        assertEquals(puts, server.puts.get())
        assertEquals(1, server.finished.size)
        assertTrue(watcher.plan.all { it.alreadySent })
    }

    @Test
    fun `an upload stopped half way continues with the files and bytes that are missing`() {
        val cloud = FileSource("cloud.laz", scannerFile("scan.laz", 3_000_000))
        val cancel = Cancel()
        val first = object : UploadWatcher {
            override fun fileProgress(remotePath: String, sent: Long, size: Long) {
                if (remotePath == "cloud.laz" && sent > 1_000_000) cancel.cancel()
            }
        }
        assertThrows(CancelledException::class.java) { uploader().send(job, listOf(cloud), first, cancel) }
        assertTrue(server.finished.isEmpty())
        assertNull(job.phoneState().finishedUtc)
        val partial = server.stored("Nile Homes", "Tower B - 12", "cloud.laz").length()
        assertTrue(partial in 1 until 3_000_000)

        val watcher = Recorder()
        val report = uploader().send(job, listOf(cloud), watcher)
        assertEquals(listOf("cloud.laz"), watcher.started)          // everything else was already confirmed
        assertEquals(1, report.filesSent)
        assertTrue(report.bytesSent in 1..(3_000_000L - partial))
        assertTrue(report.finished)
        assertTrue(server.isComplete("Nile Homes", "Tower B - 12", "cloud.laz"))
    }

    @Test
    fun `a room name changed after sending is sent again and the office is told again`() {
        uploader().send(job)
        clock.advance(5_000)
        val stop = job.log.keptStops().first()
        job.update { log -> log.copy(stops = log.stops.map { if (it.id == stop.id) it.copy(label = "Guest room") else it }) }
        // Make sure the change is visible even on a file system that keeps whole seconds.
        job.jobFile.setLastModified(job.jobFile.lastModified() + 2000)
        job.captureFile.setLastModified(job.captureFile.lastModified() + 2000)

        val watcher = Recorder()
        val report = uploader().send(job, watcher = watcher)
        // marks.txt repeats the room names for people reading it, so it changed too.
        assertEquals(listOf("job.json", "capture.json", "marks.txt"), watcher.started)
        assertTrue(report.finished)
        assertEquals(2, server.finished.size)
        assertTrue(File(dir, "office/Nile Homes/Tower B - 12/job.json").readText().contains("Guest room"))
    }

    @Test
    fun `a file added later goes up without resending the rest`() {
        uploader().send(job)
        val watcher = Recorder()
        uploader().send(job, listOf(FileSource("trajectory.txt", scannerFile("t.txt", 5000))), watcher)
        assertEquals(listOf("trajectory.txt"), watcher.started)
        assertEquals(2, server.finished.size)
    }

    @Test
    fun `sending without finishing leaves the job open`() {
        val report = uploader().send(job, finish = false)
        assertFalse(report.finished)
        assertTrue(server.finished.isEmpty())
        assertTrue(uploader().send(job).finished)        // finished later, with nothing new to send
        assertEquals(1, server.finished.size)
    }

    @Test
    fun `another server starts from nothing`() {
        uploader().send(job)
        FakeOfficeServer(File(dir, "office2")).use { other ->
            val api2 = OfficeApi(other.baseUrl.toHttpUrl(), http)
            api2.login(other.email, other.password)
            val watcher = Recorder()
            JobUploader(api2, ResumableUploader(api2, clock, 64 * 1024), clock).send(job, watcher = watcher)
            assertEquals(6, watcher.started.size)
            assertEquals(1, other.finished.size)
        }
    }

    @Test
    fun `a server that goes away mid job leaves a clear error and what was sent stays sent`() {
        val watcher = object : UploadWatcher {
            override fun fileDone(remotePath: String, size: Long) {
                if (remotePath == "capture.json") server.close()
            }
        }
        assertThrows(OfficeException::class.java) { uploader().send(job, watcher = watcher) }
        assertEquals(setOf("job.json", "capture.json"), job.phoneState().uploaded.keys)
        assertNull(job.phoneState().finishedUtc)
    }

    @Test
    fun `a file picked by hand replaces a file of the same name and unfinished copies are never sent`() {
        File(job.photosDir, "IMG_x.jpg.part").writeText("half")
        File(job.dir, "capture.json.tmp").writeText("half")
        val plan = JobUploader.plan(job, listOf(FileSource("marks.txt", scannerFile("m.txt", 10))))
        assertEquals(1, plan.count { it.remotePath == "marks.txt" })
        assertEquals(10L, plan.single { it.remotePath == "marks.txt" }.length)
        assertTrue(plan.none { it.remotePath.endsWith(".part") || it.remotePath.endsWith(".tmp") || it.remotePath.contains("phone.json") || it.remotePath.contains(".thumbs") })
    }
}
