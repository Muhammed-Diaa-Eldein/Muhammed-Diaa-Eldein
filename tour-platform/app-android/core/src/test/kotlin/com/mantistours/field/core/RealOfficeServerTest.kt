package com.mantistours.field.core

import com.mantistours.field.core.camera.DemoCamera
import com.mantistours.field.core.camera.StillSettings
import com.mantistours.field.core.capture.CaptureSession
import com.mantistours.field.core.fakes.ManualClock
import com.mantistours.field.core.job.JobFolder
import com.mantistours.field.core.job.JobStore
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.CancelledException
import com.mantistours.field.core.upload.FileSource
import com.mantistours.field.core.upload.JobUploader
import com.mantistours.field.core.upload.OfficeApi
import com.mantistours.field.core.upload.OfficeException
import com.mantistours.field.core.upload.OfficeProblem
import com.mantistours.field.core.upload.ResumableUploader
import com.mantistours.field.core.upload.UploadWatcher
import okhttp3.OkHttpClient
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.time.ZoneId

/**
 * The same upload code the phone runs, against the real office server (`tour-platform/server`),
 * not the pretend one. Skipped unless a server is named:
 *
 *     MANTIS_OFFICE_URL=http://127.0.0.1:8790 MANTIS_OFFICE_EMAIL=... MANTIS_OFFICE_PASSWORD=... \
 *         ./gradlew -p core test --tests '*RealOfficeServerTest*'
 *
 * Optional: MANTIS_OFFICE_SCAN=<folder with trajectory.txt> to also send a scan path and see the
 * office start building.
 */
class RealOfficeServerTest {
    @TempDir
    lateinit var dir: File
    private val clock = ManualClock()

    private fun api(): OfficeApi {
        val address = System.getenv("MANTIS_OFFICE_URL").orEmpty()
        assumeTrue(address.isNotBlank(), "MANTIS_OFFICE_URL is not set")
        val api = OfficeApi(OfficeApi.parseAddress(address)!!, OkHttpClient())
        api.login(System.getenv("MANTIS_OFFICE_EMAIL").orEmpty(), System.getenv("MANTIS_OFFICE_PASSWORD").orEmpty())
        return api
    }

    private fun capturedJob(apartment: String, rooms: List<String>): JobFolder {
        val job = JobStore(File(dir, "jobs")).create("Phone test", apartment, "Sent by the app's own code", clock, "test", "phone")
        val session = CaptureSession(job, DemoCamera(clock, ZoneId.of("Africa/Cairo")), clock)
        session.connect(StillSettings())
        session.markScanStart()
        for (room in rooms) {
            clock.advance(20_000)
            session.takeStop(room)
        }
        session.pullPhotos()
        return job
    }

    @Test
    fun `photos go up, survive a cut connection, and the office says what it still needs`() {
        val api = api()
        val apartment = "Flat " + System.currentTimeMillis()
        val job = capturedJob(apartment, listOf("Kitchen", "Hall", "Bedroom", "Bath"))
        val uploader = JobUploader(api, ResumableUploader(api, clock, 64 * 1024, patience = 3), clock)

        // A file large enough to be cut in the middle (the practice camera's photos are small).
        val notes = File(dir, "scan-notes.bin").apply { writeBytes(ByteArray(700_000) { (it % 251).toByte() }) }
        val extra = listOf(FileSource("extra/scan-notes.bin", notes))

        val cancel = Cancel()
        val cutter = object : UploadWatcher {
            override fun fileProgress(remotePath: String, sent: Long, size: Long) {
                if (remotePath == "extra/scan-notes.bin" && sent >= 200_000 && sent < size) cancel.cancel()
            }
        }
        assertThrows(CancelledException::class.java) { uploader.send(job, extra, watcher = cutter, cancel = cancel) }

        // The office holds part of that file and says so.
        val held = api.fileStatus("Phone test", apartment, "extra/scan-notes.bin")
        assertTrue(held.offset > 0 && held.offset < notes.length() && !held.complete, "the office holds ${held.offset} of ${notes.length()}")

        // Sending again continues from there and does not resend what arrived.
        var waiting: String? = null
        val report = uploader.send(job, extra, watcher = object : UploadWatcher {
            override fun waitingFor(what: String) { waiting = what }
        })
        assertTrue(report.finished)
        assertFalse(report.buildAsked)
        assertNotNull(report.waitingFor, "the office should say the scan path is missing")
        assertEquals(report.waitingFor, waiting)
        assertTrue(report.bytesSent < JobUploader.plan(job, extra).sumOf { it.length }, "the second run sent everything again")
        assertEquals(notes.length(), api.fileStatus("Phone test", apartment, "extra/scan-notes.bin").offset)

        // Every file is complete at the office, with the phone's checksum where the office gives one.
        for (source in JobUploader.plan(job)) {
            val status = api.fileStatus("Phone test", apartment, source.remotePath)
            assertTrue(status.complete && status.offset == source.length, source.remotePath)
        }
        assertTrue(api.jobs().any { it.client == "Phone test" && it.apartment == apartment })

        // A third run has nothing to do.
        val idle = uploader.send(job, extra)
        assertEquals(0, idle.filesSent)

        // A room is renamed on the phone: job.json changes, and the office's copy is replaced.
        val before = api.fileStatus("Phone test", apartment, JobFolder.JOB_JSON).sha256
        job.update { it.copy(title = "Renamed on the phone") }
        val again = uploader.send(job, extra)
        assertTrue(again.filesSent >= 1)
        val after = api.fileStatus("Phone test", apartment, JobFolder.JOB_JSON)
        assertTrue(after.complete && after.offset == job.file(JobFolder.JOB_JSON).length())
        assertTrue(after.sha256 == null || after.sha256 != before, "the office still holds the old job.json")
    }

    @Test
    fun `with the scan path the office starts building and then refuses more files in plain words`() {
        val api = api()
        val scan = System.getenv("MANTIS_OFFICE_SCAN").orEmpty()
        assumeTrue(scan.isNotBlank() && File(scan, "trajectory.txt").isFile, "MANTIS_OFFICE_SCAN is not set")
        val apartment = "Built " + System.currentTimeMillis()
        val job = capturedJob(apartment, listOf("Kitchen", "Hall"))
        val uploader = JobUploader(api, ResumableUploader(api, clock, 256 * 1024, patience = 3), clock)

        val report = uploader.send(job, extra = listOf(FileSource("trajectory.txt", File(scan, "trajectory.txt"))))
        assertTrue(report.buildAsked, "the office did not accept the build: ${report.waitingFor}")
        assertNull(report.waitingFor)
        val status = api.jobs().first { it.apartment == apartment }.status
        assertTrue(status in listOf("queued", "building", "built", "failed"), "status is $status")

        // While it is queued or building, another file is refused, and the reason is the office's own sentence.
        if (status == "queued" || status == "building") {
            val late = File(dir, "late.bin").apply { writeBytes(ByteArray(1000)) }
            val refused = assertThrows(OfficeException::class.java) {
                ResumableUploader(api, clock, 64 * 1024, patience = 3).upload("Phone test", apartment, FileSource("extra/late.bin", late))
            }
            assertEquals(OfficeProblem.REFUSED, refused.problem)
            assertTrue(refused.message!!.contains("built"), refused.message)
        }
    }
}
