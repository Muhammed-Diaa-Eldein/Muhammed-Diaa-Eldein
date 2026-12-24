package com.mantistours.field.core

import com.mantistours.field.core.fakes.FakeOfficeServer
import com.mantistours.field.core.fakes.FakeOfficeServer.SizeIn
import com.mantistours.field.core.fakes.ManualClock
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.CancelledException
import com.mantistours.field.core.upload.FileSource
import com.mantistours.field.core.upload.OfficeApi
import com.mantistours.field.core.upload.OfficeException
import com.mantistours.field.core.upload.OfficeProblem
import com.mantistours.field.core.upload.ResumableUploader
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.io.RandomAccessFile
import java.util.Random

class UploadTest {
    @TempDir
    lateinit var dir: File
    private lateinit var server: FakeOfficeServer
    private lateinit var api: OfficeApi
    private val http = OkHttpClient()
    private val clock = ManualClock()
    private val client = "Nile Homes"
    private val apartment = "Tower B - 12"

    @BeforeEach
    fun start() {
        server = FakeOfficeServer(File(dir, "office"))
        api = OfficeApi(server.baseUrl.toHttpUrl(), http)
        api.login(server.email, server.password)
        api.createJob(client, apartment, "Sample flat")
    }

    @AfterEach
    fun stop() {
        server.close()
        http.dispatcher.executorService.shutdown()
        http.connectionPool.evictAll()
    }

    private fun file(name: String, size: Int, seed: Long = 7): File {
        val f = File(dir, "phone/$name")
        f.parentFile.mkdirs()
        val bytes = ByteArray(size)
        Random(seed).nextBytes(bytes)
        f.writeBytes(bytes)
        return f
    }

    private fun uploader(chunk: Int = 64 * 1024, patience: Int = 6) = ResumableUploader(api, clock, chunk, patience)

    private fun assertArrived(local: File, path: String) {
        val remote = server.stored(client, apartment, path)
        assertEquals(local.length(), remote.length(), "size at the office")
        assertEquals(FakeOfficeServer.sha256(local), FakeOfficeServer.sha256(remote), "content at the office")
        assertTrue(server.isComplete(client, apartment, path), "the office checked the checksum")
    }

    // ------------------------------------------------------------------ sign in and jobs

    @Test
    fun `login sends email and password and every later call carries the token`() {
        val login = server.seen.first { it.path == "/api/login" }
        assertNull(login.headers["authorization"])
        assertEquals("tok-123", api.token)
        api.jobs()
        assertEquals("Bearer tok-123", server.seen.last().headers["authorization"])
    }

    @Test
    fun `a wrong password is told apart from a server problem`() {
        val fresh = OfficeApi(server.baseUrl.toHttpUrl(), http)
        val e = assertThrows(OfficeException::class.java) { fresh.login(server.email, "nope") }
        assertEquals(OfficeProblem.WRONG_LOGIN, e.problem)
        assertNull(fresh.token)
    }

    @Test
    fun `a login answer with role is read`() {
        val session = OfficeApi(server.baseUrl.toHttpUrl(), http).login(server.email, server.password)
        assertEquals("tok-123", session.token)
        assertEquals("field", session.role)
    }

    @Test
    fun `jobs are listed whether the server sends a plain list or wraps it`() {
        assertEquals(listOf("Nile Homes" to "Tower B - 12"), api.jobs().map { it.client to it.apartment })
        assertEquals("Sample flat", api.jobs().single().title)
        server.jobsWrapped = true
        assertEquals(1, api.jobs().size)
    }

    @Test
    fun `making a job that is already there is not an error`() {
        assertFalse(api.createJob(client, apartment, null))
        assertTrue(api.createJob(client, "Tower C - 3", null))
        assertEquals(2, server.jobs.size)
    }

    @Test
    fun `an expired sign in is reported as such and not retried`() {
        api.token = "old"
        val e = assertThrows(OfficeException::class.java) { api.jobs() }
        assertEquals(OfficeProblem.SIGNED_OUT, e.problem)
    }

    @Test
    fun `a server that is not there is reported as not reachable`() {
        server.close()
        val e = assertThrows(OfficeException::class.java) { api.jobs() }
        assertEquals(OfficeProblem.NOT_REACHABLE, e.problem)
        assertFalse(api.reachable())
    }

    @Test
    fun `reachable is true even before signing in`() {
        assertTrue(OfficeApi(server.baseUrl.toHttpUrl(), http).reachable())
    }

    @Test
    fun `typed addresses become proper addresses`() {
        assertEquals("https://office.mantis.example/", OfficeApi.parseAddress(" office.mantis.example ").toString())
        assertEquals("https://office.mantis.example/", OfficeApi.parseAddress("https://office.mantis.example/api/").toString())
        assertEquals("http://192.168.1.20:8000/", OfficeApi.parseAddress("192.168.1.20:8000").toString())
        assertEquals("http://localhost:8000/", OfficeApi.parseAddress("localhost:8000/").toString())
        assertEquals("https://example.com/tours/", OfficeApi.parseAddress("example.com/tours/api").toString().let { if (it.endsWith("/")) it else "$it/" })
        assertNull(OfficeApi.parseAddress(""))
        assertNull(OfficeApi.parseAddress("not an address"))
        assertNull(OfficeApi.parseAddress("ftp://example.com"))
    }

    // ------------------------------------------------------------------ sending one file

    @Test
    fun `a file goes up in pieces and the last piece carries the checksum`() {
        val local = file("IMG_1.jpg", 200_000)
        val progress = ArrayList<Long>()
        val receipt = uploader().upload(client, apartment, FileSource("photos/IMG_1.jpg", local), { sent, _ -> progress += sent })

        assertArrived(local, "photos/IMG_1.jpg")
        assertEquals(FakeOfficeServer.sha256(local), receipt.sha256)
        assertEquals(0L, receipt.resumedFrom)
        assertEquals(200_000L, receipt.sent)

        val puts = server.putsFor("/files/photos/IMG_1.jpg")
        assertEquals(listOf("offset=0", "offset=65536", "offset=131072", "offset=196608"), puts.map { it.query })
        assertEquals(listOf(65536L, 65536L, 65536L, 3392L), puts.map { it.bodyBytes })
        for (put in puts.dropLast(1)) {
            assertNull(put.headers["upload-complete"])
            assertNull(put.headers["upload-sha256"])
        }
        assertEquals("1", puts.last().headers["upload-complete"])
        assertEquals(FakeOfficeServer.sha256(local), puts.last().headers["upload-sha256"])
        assertEquals("HEAD", server.seen.first { it.path.endsWith("IMG_1.jpg") }.method)
        assertEquals(200_000L, progress.last())
        assertEquals(progress.sorted(), progress)
    }

    @Test
    fun `a file that fits in one piece is complete in one request`() {
        val local = file("job.json", 900)
        uploader().upload(client, apartment, FileSource("job.json", local))
        assertArrived(local, "job.json")
        assertEquals(1, server.putsFor("/files/job.json").size)
    }

    @Test
    fun `an empty file is sent and marked complete`() {
        val local = file("marks.txt", 0)
        uploader().upload(client, apartment, FileSource("marks.txt", local))
        assertArrived(local, "marks.txt")
        val put = server.putsFor("/files/marks.txt").single()
        assertEquals("1", put.headers["upload-complete"])
        assertEquals("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", put.headers["upload-sha256"])
    }

    @Test
    fun `arabic names and folders are encoded and arrive as typed`() {
        val arabicClient = "شركة النيل"
        val arabicApartment = "برج ب - شقة ١٢"
        api.createJob(arabicClient, arabicApartment, "شقة للبيع")
        val local = file("x.jpg", 5000)
        uploader().upload(arabicClient, arabicApartment, FileSource("photos/IMG 20261224_101500 (1).jpg", local))
        val remote = server.stored(arabicClient, arabicApartment, "photos/IMG 20261224_101500 (1).jpg")
        assertEquals(5000L, remote.length())
        val put = server.seen.last { it.method == "PUT" }
        assertTrue(put.rawPath.matches(Regex("[\\x21-\\x7E]+")), "the address on the wire is plain ASCII: ${put.rawPath}")
        assertTrue(put.rawPath.contains("/photos/IMG%2020261224_101500%20(1).jpg"))
    }

    // ------------------------------------------------------------------ resume

    @Test
    fun `a dropped connection in the middle of a piece is resumed from what the office kept`() {
        val local = file("cloud.laz", 500_000)
        server.hangUpAfterBytes = 20_000          // during the first piece
        val receipt = uploader().upload(client, apartment, FileSource("cloud.laz", local))

        assertArrived(local, "cloud.laz")
        val puts = server.putsFor("/files/cloud.laz")
        assertEquals("offset=0", puts[0].query)
        assertEquals(20_000L, puts[0].bodyBytes)
        // Continued from the office's count, not from the start. (The HTTP library may repeat the broken
        // request once by itself; the office answers that with 409 and its count.)
        assertEquals("offset=20000", puts.first { it.query != "offset=0" }.query)
        assertEquals(500_000L - 20_000L, receipt.sent)
    }

    @Test
    fun `a lost answer does not make the phone send the piece again`() {
        val local = file("cloud.laz", 300_000)
        server.loseNextAnswer = true              // the first piece is stored, the answer never arrives
        uploader().upload(client, apartment, FileSource("cloud.laz", local))
        assertArrived(local, "cloud.laz")
        val offsets = server.putsFor("/files/cloud.laz").map { it.query }
        // OkHttp may repeat the first request once by itself; the office answers 409 and the phone moves on.
        assertEquals("offset=65536", offsets.first { it != "offset=0" })
        assertEquals(300_000L, server.stored(client, apartment, "cloud.laz").length())
    }

    @Test
    fun `losing the answer to the last piece still ends complete`() {
        val local = file("IMG_9.jpg", 100_000)
        server.loseAnswerToLastPiece = true
        val receipt = uploader().upload(client, apartment, FileSource("photos/IMG_9.jpg", local))
        assertArrived(local, "photos/IMG_9.jpg")
        assertEquals(FakeOfficeServer.sha256(local), receipt.sha256)
        // The phone asked again and confirmed with an empty last piece instead of sending the data twice.
        val last = server.putsFor("IMG_9.jpg").last()
        assertEquals("offset=100000", last.query)
        assertEquals(0L, last.bodyBytes)
    }

    @Test
    fun `stopping and starting the app again continues from the byte the office has`() {
        val local = file("cloud.laz", 1_000_000)
        val cancel = Cancel()
        assertThrows(CancelledException::class.java) {
            uploader().upload(client, apartment, FileSource("cloud.laz", local), { sent, _ -> if (sent >= 400_000) cancel.cancel() }, cancel)
        }
        val have = server.stored(client, apartment, "cloud.laz").length()
        assertTrue(have in 1 until 1_000_000, "part of the file is at the office: $have")
        assertFalse(server.isComplete(client, apartment, "cloud.laz"))

        // A new uploader, as after the phone was restarted: nothing remembered but the file itself.
        val api2 = OfficeApi(server.baseUrl.toHttpUrl(), http, api.token)
        val receipt = ResumableUploader(api2, clock, 64 * 1024).upload(client, apartment, FileSource("cloud.laz", local))
        // (The office may still have been writing the last piece when "have" was read, so it can only be more.)
        assertTrue(receipt.resumedFrom >= have)
        assertEquals(1_000_000L, receipt.resumedFrom + receipt.sent)
        assertArrived(local, "cloud.laz")
    }

    @Test
    fun `the office's count wins wherever the 409 carries it`() {
        server.headOmitsOffset = true          // so the phone starts at 0 without knowing better
        for (where in listOf(SizeIn.JSON_BODY, SizeIn.HEADER, SizeIn.PLAIN_BODY)) {
            server.sizeIn = where
            val name = "f-${where.name}.bin"
            val local = file(name, 150_000, seed = where.ordinal.toLong())
            val remote = server.stored(client, apartment, name)
            remote.parentFile.mkdirs()
            remote.writeBytes(local.readBytes().copyOf(70_000))    // the office already has the first 70 000 bytes

            val receipt = uploader().upload(client, apartment, FileSource(name, local))
            assertArrived(local, name)
            assertEquals(80_000L, receipt.sent, where.name)
            val puts = server.putsFor(name)
            assertEquals("offset=0", puts[0].query, where.name)
            assertEquals("offset=70000", puts[1].query, where.name)
        }
    }

    @Test
    fun `a 409 without a number makes the phone ask how much the office has`() {
        server.sizeIn = SizeIn.NOWHERE
        val local = file("cloud.ply", 300_000)
        val remote = server.stored(client, apartment, "cloud.ply")
        remote.parentFile.mkdirs()
        remote.writeBytes(local.readBytes().copyOf(70_000))
        server.headLiesOnce = 0                // the first answer is out of date
        val receipt = uploader().upload(client, apartment, FileSource("cloud.ply", local))
        assertArrived(local, "cloud.ply")
        assertEquals(230_000L, receipt.sent)
        assertEquals(2, server.seen.count { it.method == "HEAD" && it.path.endsWith("cloud.ply") })
    }

    @Test
    fun `a server that never says how much it has ends in an error instead of looping`() {
        server.sizeIn = SizeIn.NOWHERE
        server.headOmitsOffset = true
        val local = file("cloud.ply", 300_000)
        val remote = server.stored(client, apartment, "cloud.ply")
        remote.parentFile.mkdirs()
        remote.writeBytes(local.readBytes().copyOf(70_000))
        val e = assertThrows(OfficeException::class.java) { uploader().upload(client, apartment, FileSource("cloud.ply", local)) }
        assertEquals(OfficeProblem.REFUSED, e.problem)
        assertEquals(70_000L, remote.length())
    }

    @Test
    fun `a busy server is tried again with growing pauses`() {
        val local = file("IMG_2.jpg", 100_000)
        server.busyAnswers.addAll(listOf(503, 503, 429))
        uploader().upload(client, apartment, FileSource("photos/IMG_2.jpg", local))
        assertArrived(local, "photos/IMG_2.jpg")
        assertEquals((1 + 2 + 5) * 1000L, clock.sleeps.sum())
    }

    @Test
    fun `a server that stays down makes the upload give up for now`() {
        val local = file("IMG_3.jpg", 200_000)
        server.close()
        val e = assertThrows(OfficeException::class.java) { uploader(patience = 2).upload(client, apartment, FileSource("photos/IMG_3.jpg", local)) }
        assertEquals(OfficeProblem.NOT_REACHABLE, e.problem)
        assertTrue(e.problem.temporary)
        assertEquals((1 + 2) * 1000L, clock.sleeps.sum())
    }

    @Test
    fun `an expired sign in during upload stops at once`() {
        val local = file("IMG_4.jpg", 300_000)
        server.expireTokenAfterPuts = 2
        val e = assertThrows(OfficeException::class.java) { uploader().upload(client, apartment, FileSource("photos/IMG_4.jpg", local)) }
        assertEquals(OfficeProblem.SIGNED_OUT, e.problem)
        assertTrue(clock.sleeps.isEmpty(), "no waiting and retrying with a dead sign-in")
        // What arrived stays, to be continued after signing in again.
        server.expireTokenAfterPuts = null
        uploader().upload(client, apartment, FileSource("photos/IMG_4.jpg", local))
        assertArrived(local, "photos/IMG_4.jpg")
    }

    @Test
    fun `a piece the office finds too large is halved`() {
        val local = file("IMG_5.jpg", 400_000)
        server.maxChunk = 100_000
        ResumableUploader(api, clock, 256 * 1024).upload(client, apartment, FileSource("photos/IMG_5.jpg", local))
        assertArrived(local, "photos/IMG_5.jpg")
        assertTrue(server.putsFor("IMG_5.jpg").filter { it.bodyBytes > 0 }.all { it.bodyBytes <= 100_000 })
    }

    @Test
    fun `uploading into a job that does not exist says so`() {
        val local = file("IMG_6.jpg", 1000)
        val e = assertThrows(OfficeException::class.java) { uploader().upload(client, "No such flat", FileSource("photos/IMG_6.jpg", local)) }
        assertEquals(OfficeProblem.NOT_FOUND, e.problem)
    }

    // ------------------------------------------------------------------ checksum

    @Test
    fun `a piece damaged on the way is caught by the checksum and the file is sent again`() {
        val local = file("IMG_7.jpg", 200_000)
        server.corruptNextPiece = true
        val receipt = uploader().upload(client, apartment, FileSource("photos/IMG_7.jpg", local))
        assertArrived(local, "photos/IMG_7.jpg")
        assertEquals(196_608L + 200_000L, receipt.sent)       // three pieces the first time, then all of it again
    }

    @Test
    fun `a file that keeps failing its checksum ends in a clear error`() {
        val local = file("IMG_8.jpg", 50_000)
        server.corruptEveryPiece = true
        val e = assertThrows(OfficeException::class.java) { uploader().upload(client, apartment, FileSource("photos/IMG_8.jpg", local)) }
        assertEquals(OfficeProblem.CHECKSUM, e.problem)
        assertFalse(server.isComplete(client, apartment, "photos/IMG_8.jpg"))
        assertEquals(3, server.putsFor("IMG_8.jpg").size)         // tried, and tried again twice
    }

    @Test
    fun `other content of the same size under the same name is noticed`() {
        val local = file("IMG_8b.jpg", 50_000)
        server.discardOnBadChecksum = false
        val remote = server.stored(client, apartment, "photos/IMG_8b.jpg")
        remote.parentFile.mkdirs()
        remote.writeBytes(ByteArray(50_000) { 1 })
        val e = assertThrows(OfficeException::class.java) { uploader().upload(client, apartment, FileSource("photos/IMG_8b.jpg", local)) }
        assertEquals(OfficeProblem.DIFFERENT_FILE, e.problem)
        assertEquals(50_000L, remote.length())
    }

    @Test
    fun `a changed file replaces the old one when the office allows starting over`() {
        server.restartAtZeroAllowed = true
        val old = file("job.json", 3000, seed = 1)
        uploader().upload(client, apartment, FileSource("job.json", old))
        val new = file("job.json", 2000, seed = 2)            // shorter than what the office has
        uploader().upload(client, apartment, FileSource("job.json", new))
        assertArrived(new, "job.json")

        val same = file("job.json", 2000, seed = 3)           // same size, other content
        uploader().upload(client, apartment, FileSource("job.json", same))
        assertArrived(same, "job.json")

        val longer = file("job.json", 5000, seed = 4)         // longer: the tail would be appended to the wrong start
        uploader().upload(client, apartment, FileSource("job.json", longer))
        assertArrived(longer, "job.json")
    }

    @Test
    fun `a changed file is refused cleanly when the office does not allow starting over`() {
        val old = file("job.json", 3000, seed = 1)
        uploader().upload(client, apartment, FileSource("job.json", old))
        val new = file("job.json", 2000, seed = 2)
        val e = assertThrows(OfficeException::class.java) { uploader().upload(client, apartment, FileSource("job.json", new)) }
        assertEquals(OfficeProblem.DIFFERENT_FILE, e.problem)
        // The office's copy is untouched.
        assertEquals(3000L, server.stored(client, apartment, "job.json").length())
    }

    @Test
    fun `a file the office already has complete is not sent again`() {
        server.headSaysComplete = true
        val local = file("IMG_10.jpg", 150_000)
        uploader().upload(client, apartment, FileSource("photos/IMG_10.jpg", local))
        val putsBefore = server.puts.get()
        val receipt = uploader().upload(client, apartment, FileSource("photos/IMG_10.jpg", local))
        assertEquals(putsBefore, server.puts.get())
        assertEquals(0L, receipt.sent)
        assertEquals(FakeOfficeServer.sha256(local), receipt.sha256)
    }

    @Test
    fun `without a complete mark the phone re-confirms with an empty last piece`() {
        val local = file("IMG_11.jpg", 150_000)
        uploader().upload(client, apartment, FileSource("photos/IMG_11.jpg", local))
        val receipt = uploader().upload(client, apartment, FileSource("photos/IMG_11.jpg", local))
        assertEquals(0L, receipt.sent)
        val last = server.putsFor("IMG_11.jpg").last()
        assertEquals("offset=150000", last.query)
        assertEquals(0L, last.bodyBytes)
        assertEquals("1", last.headers["upload-complete"])
    }

    // ------------------------------------------------------------------ cancel and size

    @Test
    fun `cancel stops promptly`() {
        val local = file("cloud.las", 2_000_000)
        val cancel = Cancel()
        var calls = 0
        assertThrows(CancelledException::class.java) {
            uploader().upload(client, apartment, FileSource("cloud.las", local), { _, _ -> if (++calls == 3) cancel.cancel() }, cancel)
        }
        assertTrue(server.stored(client, apartment, "cloud.las").length() < 2_000_000)
    }

    @Test
    fun `a file several times larger than the memory limit is streamed`() {
        // The tests run with a 96 MB memory limit (see build.gradle.kts). This file is 320 MB.
        val size = 320L * 1024 * 1024
        val local = File(dir, "phone/big-cloud.laz")
        local.parentFile.mkdirs()
        RandomAccessFile(local, "rw").use { raf ->
            val block = ByteArray(1024 * 1024)
            val random = Random(11)
            var written = 0L
            while (written < size) {
                random.nextBytes(block)
                raf.write(block)
                written += block.size
            }
        }
        assertTrue(size > Runtime.getRuntime().maxMemory() * 2, "the file must be much larger than memory for this test to mean anything")
        server.hangUpAfterBytes = 3_000_000       // and survive an interruption on the way
        val receipt = ResumableUploader(api, clock, ResumableUploader.DEFAULT_CHUNK).upload(client, apartment, FileSource("cloud.laz", local))
        assertEquals(size, server.stored(client, apartment, "cloud.laz").length())
        assertEquals(FakeOfficeServer.sha256(local), receipt.sha256)
        assertTrue(server.isComplete(client, apartment, "cloud.laz"))
        assertEquals(size - 3_000_000, receipt.sent)
    }

    @Test
    fun `received bytes equal sent bytes after every kind of trouble at once`() {
        val local = file("mix.bin", 900_000)
        server.sizeIn = SizeIn.HEADER
        server.hangUpAfterBytes = 10_000
        server.busyAnswers.add(503)
        var lost = false
        var hungUp = false
        uploader().upload(client, apartment, FileSource("mix.bin", local), { sent, _ ->
            if (!lost && sent > 250_000) {
                lost = true
                server.loseNextAnswer = true
            }
            if (!hungUp && sent > 600_000) {
                hungUp = true
                server.hangUpAfterBytes = 5_000
            }
        })
        assertArrived(local, "mix.bin")
        assertArrayEquals(local.readBytes(), server.stored(client, apartment, "mix.bin").readBytes())
    }
}
