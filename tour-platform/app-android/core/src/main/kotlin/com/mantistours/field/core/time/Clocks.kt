package com.mantistours.field.core.time

import kotlinx.serialization.Serializable

/**
 * One instant, read from two clocks of the phone at the same moment.
 *
 * [wallMs] is the phone's calendar clock (milliseconds since 1970-01-01 UTC). It is the
 * one people recognise, but the phone corrects it now and then (from the mobile network
 * or the internet), so two wall readings can be further apart or closer together than
 * the real time that passed.
 *
 * [monoMs] only counts forward at a steady rate since the phone was switched on. It says
 * nothing about the date, but the difference between two readings is always right, as
 * long as the phone was not restarted in between ([boot] tells).
 */
@Serializable
data class Stamp(
    val wallMs: Long,
    val monoMs: Long,
    val boot: String = "",
)

/** The phone's clocks. The app supplies the Android ones; tests supply a hand-driven one. */
interface Clock {
    fun wallMillis(): Long
    fun monoMillis(): Long

    /** Changes when the phone restarts, so that monotonic readings are never compared across a restart. */
    fun bootId(): String = ""

    fun sleep(millis: Long)

    fun stamp(): Stamp = Stamp(wallMillis(), monoMillis(), bootId())
}

/** Clocks of a plain JVM. On Android use the app's own clock, which keeps counting while the phone sleeps. */
object JvmClock : Clock {
    override fun wallMillis(): Long = System.currentTimeMillis()
    override fun monoMillis(): Long = System.nanoTime() / 1_000_000L
    override fun sleep(millis: Long) {
        if (millis > 0) Thread.sleep(millis)
    }
}

/** Seconds from [from] to [to], using the steady clock when both readings come from the same boot. */
fun secondsBetween(from: Stamp, to: Stamp): Double =
    if (from.boot == to.boot) (to.monoMs - from.monoMs) / 1000.0 else (to.wallMs - from.wallMs) / 1000.0

/** True when the steady clock could be used for [secondsBetween]. */
fun sameBoot(a: Stamp, b: Stamp): Boolean = a.boot == b.boot

/** A way to stop long work from another thread. */
class Cancel {
    @Volatile
    private var cancelled = false
    private val hooks = java.util.concurrent.CopyOnWriteArrayList<() -> Unit>()

    val isCancelled: Boolean get() = cancelled

    fun cancel() {
        cancelled = true
        for (hook in hooks) runCatching { hook() }
    }

    /** Runs [hook] when cancelled (at once, if it already is). Returns a handle that removes it. */
    fun onCancel(hook: () -> Unit): () -> Unit {
        hooks.add(hook)
        if (cancelled) runCatching { hook() }
        return { hooks.remove(hook) }
    }

    fun throwIfCancelled() {
        if (cancelled) throw CancelledException()
    }

    companion object {
        /** A token nobody will ever cancel. */
        fun none(): Cancel = Cancel()
    }
}

class CancelledException : RuntimeException("Stopped")
