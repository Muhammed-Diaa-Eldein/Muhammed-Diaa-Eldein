package com.mantistours.field

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.os.Build
import com.mantistours.field.core.job.JobStore
import com.mantistours.field.platform.AndroidClock
import com.mantistours.field.platform.AppSettings
import com.mantistours.field.platform.Locales
import com.mantistours.field.platform.NetworkRouter
import com.mantistours.field.state.CameraLink
import java.io.File

/** The few long-lived things every screen and the upload job share. */
class MantisApp : Application() {
    lateinit var settings: AppSettings
        private set
    lateinit var clock: AndroidClock
        private set
    lateinit var store: JobStore
        private set
    lateinit var router: NetworkRouter
        private set
    lateinit var cameraLink: CameraLink
        private set

    /** Written into every job, so the office can tell which app version made it. */
    val appLabel: String get() = "Mantis Field " + BuildConfig.VERSION_NAME + " (Android " + Build.VERSION.RELEASE + ")"

    val phoneLabel: String get() = (Build.MANUFACTURER + " " + Build.MODEL).trim()

    override fun onCreate() {
        super.onCreate()
        settings = AppSettings(this)
        clock = AndroidClock(this)
        // The phone's shared storage for this app: large enough for photos, reachable by cable
        // (Android/data/com.mantistours.field/files/jobs) if an upload ever has to be done by hand.
        store = JobStore(File(getExternalFilesDir(null) ?: filesDir, "jobs"))
        router = NetworkRouter(this)
        cameraLink = CameraLink(this)
        makeNotificationChannel()
    }

    /** This app's texts in the language chosen in Settings (for notifications, which have no screen). */
    fun localized(): Context = Locales.wrap(this, settings.language)

    private fun makeNotificationChannel() {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val channel = NotificationChannel(CHANNEL_SEND, localized().getString(R.string.notif_channel), NotificationManager.IMPORTANCE_LOW)
        channel.setShowBadge(false)
        manager.createNotificationChannel(channel)
    }

    companion object {
        const val CHANNEL_SEND = "send"
    }
}

val Context.mantis: MantisApp get() = applicationContext as MantisApp
