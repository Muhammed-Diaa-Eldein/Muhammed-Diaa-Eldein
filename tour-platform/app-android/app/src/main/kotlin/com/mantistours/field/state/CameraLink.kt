package com.mantistours.field.state

import com.mantistours.field.MantisApp
import com.mantistours.field.core.camera.CameraException
import com.mantistours.field.core.camera.CameraProblem
import com.mantistours.field.core.camera.DemoCamera
import com.mantistours.field.core.camera.TourCamera
import com.mantistours.field.core.camera.osc.OscCamera
import com.mantistours.field.platform.NetworkRouter
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

/**
 * The one camera the phone is talking to, kept while the app lives so that moving between
 * screens (or turning the phone) does not drop it.
 *
 * To use a different way of talking to the camera (for example Insta360's own SDK, once
 * it is available), write a class that implements [TourCamera] and create it in
 * [openReal]. Nothing else in the app needs to change.
 */
class CameraLink(private val app: MantisApp) {
    @Volatile
    var camera: TourCamera? = null
        private set

    @Volatile
    var practice: Boolean = false
        private set

    private var lease: NetworkRouter.Lease? = null
    private var http: OkHttpClient? = null

    /**
     * Ties a camera client to the Wi-Fi the phone is on (or to [joined], a Wi-Fi the phone
     * was just asked to join). Does not talk to the camera yet. Call from a background thread.
     */
    @Synchronized
    fun openReal(joined: NetworkRouter.Lease? = null): TourCamera {
        close()
        val wifi = joined ?: app.router.wifi()
            ?: throw CameraException(CameraProblem.NOT_REACHABLE, "The phone is not on any Wi-Fi", NO_WIFI)
        val client = app.router.clientOn(wifi.network).newBuilder()
            .connectTimeout(5, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .writeTimeout(10, TimeUnit.SECONDS)
            .build()
        val made = try {
            OscCamera(app.settings.cameraAddress, client, app.clock)
        } catch (e: IllegalArgumentException) {
            wifi.close()
            throw CameraException(CameraProblem.NOT_REACHABLE, "The camera address in Settings is not an address", cause = e)
        }
        lease = wifi
        http = client
        camera = made
        practice = false
        return made
    }

    /** A pretend camera, for learning the app at a desk. */
    @Synchronized
    fun openPractice(): TourCamera {
        close()
        val made = DemoCamera(app.clock)
        camera = made
        practice = true
        return made
    }

    @Synchronized
    fun close() {
        try {
            camera?.close()
        } catch (_: Exception) {
            // Nothing to do: it is being let go anyway.
        }
        camera = null
        practice = false
        http?.connectionPool?.evictAll()
        http = null
        lease?.close()
        lease = null
    }

    companion object {
        /** Marks "no Wi-Fi at all" apart from "Wi-Fi, but no camera answering". */
        const val NO_WIFI = "no-wifi"
    }
}
