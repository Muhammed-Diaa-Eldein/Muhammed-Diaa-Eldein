package com.mantistours.field.core.job

import com.mantistours.field.core.time.CameraTime
import com.mantistours.field.core.time.Clock
import java.io.File
import java.io.IOException

/** All jobs on the phone: `<root>/<client>/<apartment>/`, the same shape as the office's jobs folder. */
class JobStore(val root: File) {

    class Summary(
        val dir: File,
        val client: String,
        val apartment: String,
        val title: String,
        val createdUtc: String,
        val photos: Int,
        val copied: Int,
        val finishedUtc: String?,
    )

    fun dirFor(client: String, apartment: String): File =
        File(File(root, Names.clean(client)), Names.clean(apartment))

    fun exists(client: String, apartment: String): Boolean =
        File(dirFor(client, apartment), JobFolder.CAPTURE_JSON).exists()

    fun create(client: String, apartment: String, title: String, clock: Clock, app: String, phone: String): JobFolder {
        val c = Names.clean(client)
        val a = Names.clean(apartment)
        if (Names.problem(c) != null || Names.problem(a) != null) throw IOException("The client and the apartment both need a name.")
        return JobFolder.create(
            dirFor(c, a),
            CaptureLog(client = c, apartment = a, title = title.trim(), createdUtc = CameraTime.isoUtc(clock.wallMillis()), app = app, phone = phone),
        )
    }

    fun open(client: String, apartment: String): JobFolder = JobFolder.open(dirFor(client, apartment))

    /** Newest first. Folders that cannot be read are left out. */
    fun list(): List<Summary> {
        val found = ArrayList<Summary>()
        for (clientDir in root.listFiles().orEmpty()) {
            if (!clientDir.isDirectory) continue
            for (jobDir in clientDir.listFiles().orEmpty()) {
                if (!File(jobDir, JobFolder.CAPTURE_JSON).isFile) continue
                val job = try {
                    JobFolder.open(jobDir)
                } catch (_: IOException) {
                    continue
                }
                val kept = job.log.keptStops()
                found += Summary(
                    dir = jobDir,
                    client = job.log.client,
                    apartment = job.log.apartment,
                    title = job.log.title,
                    createdUtc = job.log.createdUtc,
                    photos = kept.size,
                    copied = kept.count { it.localPath != null },
                    finishedUtc = job.phoneState().finishedUtc,
                )
            }
        }
        return found.sortedByDescending { it.createdUtc }
    }
}
