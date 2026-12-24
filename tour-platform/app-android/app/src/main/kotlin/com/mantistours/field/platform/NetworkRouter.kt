package com.mantistours.field.platform

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiNetworkSpecifier
import android.os.Build
import android.os.PatternMatcher
import okhttp3.Dns
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import com.mantistours.field.core.upload.OfficeApi
import java.net.InetAddress
import java.net.UnknownHostException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

/**
 * Sends each request over the right network.
 *
 * While working, the phone is on two networks at once:
 *
 *  - the camera's own Wi-Fi, which has no internet. Android would rather not use such a
 *    network, so the app asks for it by name ("a Wi-Fi network, internet not needed") and
 *    ties every camera request to it;
 *  - mobile data (or a Wi-Fi with internet), which reaches the office. Every upload
 *    request is tied to whichever network the office actually answers on.
 *
 * Nothing here changes the phone's settings: other apps keep using the network they had.
 */
class NetworkRouter(context: Context) {
    private val manager = context.applicationContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    /** A network held for as long as it is needed. Always [close] it. */
    class Lease internal constructor(val network: Network, private val release: () -> Unit) : AutoCloseable {
        override fun close() = release()
    }

    private fun hold(request: NetworkRequest, waitMs: Long): Lease? {
        val found = AtomicReference<Network?>()
        val ready = CountDownLatch(1)
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                found.compareAndSet(null, network)
                ready.countDown()
            }

            override fun onUnavailable() {
                ready.countDown()
            }
        }
        try {
            manager.requestNetwork(request, callback)
        } catch (_: RuntimeException) {
            // Too many requests, or the permission was taken away.
            return null
        }
        val release = {
            try {
                manager.unregisterNetworkCallback(callback)
            } catch (_: RuntimeException) {
                // Already released.
            }
        }
        ready.await(waitMs, TimeUnit.MILLISECONDS)
        val network = found.get()
        if (network == null) {
            release()
            return null
        }
        return Lease(network, release)
    }

    /**
     * The Wi-Fi the phone is on, whether or not it has internet. Null when the phone is
     * not on any Wi-Fi. Holding the lease also tells Android to keep that Wi-Fi up.
     */
    fun wifi(waitMs: Long = 4000): Lease? {
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        return hold(request, waitMs)
    }

    /** True when the phone can be asked to join a Wi-Fi by name (Android 10 and newer). */
    val canJoinByName: Boolean get() = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q

    /**
     * Asks the phone to join the camera's Wi-Fi for this app only. The phone shows its own
     * confirmation. Mobile data stays the phone's main connection, which is exactly what is
     * wanted here. Null when the person says no or the Wi-Fi is not found.
     */
    fun joinCameraWifi(namePrefix: String, password: String, waitMs: Long = 45_000): Lease? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return null
        val specifier = try {
            WifiNetworkSpecifier.Builder()
                .setSsidPattern(PatternMatcher(namePrefix, PatternMatcher.PATTERN_PREFIX))
                .setWpa2Passphrase(password)
                .build()
        } catch (_: IllegalArgumentException) {
            return null                                   // e.g. a password shorter than 8 characters
        }
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .setNetworkSpecifier(specifier)
            .build()
        return hold(request, waitMs)
    }

    /** Mobile data, brought up next to Wi-Fi if needed. Null when there is none. */
    fun mobileData(waitMs: Long = 6000): Lease? {
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_CELLULAR)
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        return hold(request, waitMs)
    }

    /** An HTTP client whose every connection (and name lookup) goes over [network]. */
    fun clientOn(network: Network): OkHttpClient = OkHttpClient.Builder()
        .socketFactory(network.socketFactory)
        .dns(object : Dns {
            override fun lookup(hostname: String): List<InetAddress> = try {
                network.getAllByName(hostname).toList()
            } catch (e: NullPointerException) {
                throw UnknownHostException(hostname).apply { initCause(e) }
            }
        })
        .build()

    /** A way to the office: the client to use and what to give back afterwards. */
    class Route internal constructor(val http: OkHttpClient, val metered: Boolean, private val leases: List<Lease>) : AutoCloseable {
        override fun close() {
            leases.forEach { it.close() }
            http.connectionPool.evictAll()
        }
    }

    /**
     * Finds a network on which the office answers and returns a client tied to it.
     * Networks with working internet are tried first, free ones (Wi-Fi) before paid ones
     * (mobile data). With [wifiOnly], networks that cost money are not used at all.
     * Null when the office answers on none of them right now.
     */
    fun routeToOffice(office: HttpUrl, wifiOnly: Boolean): Route? {
        val leases = ArrayList<Lease>()
        // When Wi-Fi is the camera's, mobile data may be asleep: wake it for the upload.
        if (!wifiOnly) mobileData()?.let { leases += it }

        @Suppress("DEPRECATION")
        val candidates = (manager.allNetworks.toList() + leases.map { it.network }).distinct().mapNotNull { network ->
            val caps = manager.getNetworkCapabilities(network) ?: return@mapNotNull null
            val metered = !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
            if (wifiOnly && metered) return@mapNotNull null
            val validated = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
            Triple(network, metered, validated)
        }.sortedWith(compareBy({ !it.third }, { it.second }))

        for ((network, metered, _) in candidates) {
            val http = clientOn(network)
            if (OfficeApi(office, http).reachable()) return Route(http, metered, leases)
            http.connectionPool.evictAll()
        }
        leases.forEach { it.close() }
        return null
    }
}
