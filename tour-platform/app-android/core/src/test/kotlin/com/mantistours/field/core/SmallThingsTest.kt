package com.mantistours.field.core

import com.mantistours.field.core.fakes.ManualClock
import com.mantistours.field.core.job.Names
import com.mantistours.field.core.job.ScannerFileKind
import com.mantistours.field.core.net.Hex
import com.mantistours.field.core.time.CameraTime
import com.mantistours.field.core.time.Cancel
import com.mantistours.field.core.time.CancelledException
import com.mantistours.field.core.time.secondsBetween
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.util.Locale

class SmallThingsTest {
    @Test
    fun `names keep what was typed minus what a folder cannot hold`() {
        assertEquals("Nile Homes", Names.clean("  Nile   Homes "))
        assertEquals("شركة النيل", Names.clean("شركة\u200F النيل"))             // invisible direction mark removed
        assertEquals("A B C D", Names.clean("A/B\\C:D"))
        assertEquals("Tower B - 12", Names.clean("Tower B - 12."))
        assertEquals("", Names.clean(".."))
        assertEquals("", Names.clean(" . "))
        assertEquals("con_", Names.clean("con"))                       // a name Windows refuses for a folder
        assertEquals("برج ب - شقة ١٢", Names.clean("برج ب - شقة ١٢"))
        // Two ways of typing the same letter are stored the same way.
        assertEquals(Names.clean("Caf\u00E9"), Names.clean("Cafe\u0301"))
        assertEquals(Names.Problem.EMPTY, Names.problem("///"))
        assertEquals(Names.Problem.TOO_LONG, Names.problem("x".repeat(81)))
        assertNull(Names.problem("Flat 3"))
    }

    @Test
    fun `camera times are read and written in the camera's formats`() {
        assertEquals(LocalDateTime.of(2023, 3, 23, 16, 5, 41), CameraTime.parseOption("2023:03:23 16:05:41"))
        assertEquals(LocalDateTime.of(2018, 1, 6, 18, 2, 14), CameraTime.parseOption("2018:01:06 18:02:14+08:00"))
        assertEquals(ZoneOffset.ofHours(8), CameraTime.parseWithZone("2018:01:06 18:02:14+08:00")!!.offset)
        assertNull(CameraTime.parseOption("yesterday"))
        assertNull(CameraTime.parseOption(null))
        assertEquals("2026:12:24 10:15:00", CameraTime.formatOption(LocalDateTime.of(2026, 12, 24, 10, 15, 0)))
        assertEquals("2026:12:24 10:15:00+02:00", CameraTime.formatWithZone(OffsetDateTime.of(2026, 12, 24, 10, 15, 0, 0, ZoneOffset.ofHours(2))))
        assertEquals("IMG_20261224_101500", CameraTime.fileStem(LocalDateTime.of(2026, 12, 24, 10, 15, 0)))
        assertEquals("2026-12-24T08:15:00.123Z", CameraTime.isoUtc(1798100100123L))
    }

    @Test
    fun `numbers written to files do not change with the phone's language`() {
        val before = Locale.getDefault()
        try {
            // Arabic (Egypt) writes digits as ٠١٢٣ by default. Files for the office must not.
            Locale.setDefault(Locale.forLanguageTag("ar-EG"))
            assertEquals("2026:12:24 10:15:00", CameraTime.formatOption(LocalDateTime.of(2026, 12, 24, 10, 15, 0)))
            assertEquals("IMG_20261224_101500", CameraTime.fileStem(LocalDateTime.of(2026, 12, 24, 10, 15, 0)))
            assertEquals("00ff10", Hex.of(byteArrayOf(0, -1, 16)))
            assertEquals(LocalDateTime.of(2026, 12, 24, 10, 15, 0), CameraTime.fromFileName("IMG_20261224_101500_00_001.jpg"))
        } finally {
            Locale.setDefault(before)
        }
    }

    @Test
    fun `intervals use the steady clock unless the phone was restarted`() {
        val clock = ManualClock()
        val a = clock.stamp()
        clock.advance(10_000)
        clock.jumpWall(3_600_000)                 // the phone corrects its calendar clock by an hour
        val b = clock.stamp()
        assertEquals(10.0, secondsBetween(a, b))
        clock.boot = "boot-2"                     // restarted: steady readings no longer compare
        val c = clock.stamp()
        assertEquals((c.wallMs - a.wallMs) / 1000.0, secondsBetween(a, c))
    }

    @Test
    fun `scanner files are recognised by name and given the names the pipeline looks for`() {
        assertEquals(ScannerFileKind.CLOUD, ScannerFileKind.guess("Scan_2026-12-24.LAZ"))
        assertEquals(ScannerFileKind.CLOUD, ScannerFileKind.guess("room.ply"))
        assertEquals(ScannerFileKind.TRAJECTORY, ScannerFileKind.guess("trajectory.txt"))
        assertEquals(ScannerFileKind.TRAJECTORY, ScannerFileKind.guess("lidar_poses.csv"))
        assertEquals(ScannerFileKind.RIG, ScannerFileKind.guess("rig.json"))
        assertEquals(ScannerFileKind.SCANNER_MARKS, ScannerFileKind.guess("controlpoint.txt"))
        assertNull(ScannerFileKind.guess("notes.txt"))

        assertEquals("cloud.laz", ScannerFileKind.CLOUD.remotePath("Scan_2026-12-24.LAZ"))
        assertEquals("cloud.ply", ScannerFileKind.CLOUD.remotePath("scan.bin"))
        assertEquals("trajectory.txt", ScannerFileKind.TRAJECTORY.remotePath("lidar_poses.csv"))
        assertEquals("rig.json", ScannerFileKind.RIG.remotePath("my rig.json"))
        assertEquals("controlpoint.txt", ScannerFileKind.SCANNER_MARKS.remotePath("cp.txt"))
        assertEquals("extra/site notes.pdf", ScannerFileKind.OTHER.remotePath("site/notes.pdf"))
    }

    @Test
    fun `cancel runs its hooks and stops work`() {
        val cancel = Cancel()
        var hooked = 0
        val unhook = cancel.onCancel { hooked++ }
        unhook()
        cancel.onCancel { hooked += 10 }
        cancel.throwIfCancelled()
        cancel.cancel()
        assertEquals(10, hooked)
        assertTrue(cancel.isCancelled)
        assertThrows(CancelledException::class.java) { cancel.throwIfCancelled() }
        var late = false
        cancel.onCancel { late = true }
        assertTrue(late)
    }
}
