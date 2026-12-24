package com.mantistours.field.core.fakes

import com.mantistours.field.core.time.Clock
import java.util.concurrent.atomic.AtomicLong

/** A clock the test moves by hand. `sleep` returns at once and moves both clocks forward. */
class ManualClock(wallMs: Long = 1_798_100_000_000L, monoMs: Long = 50_000L, var boot: String = "boot-1") : Clock {
    private val wall = AtomicLong(wallMs)
    private val mono = AtomicLong(monoMs)
    val sleeps = java.util.concurrent.CopyOnWriteArrayList<Long>()

    override fun wallMillis(): Long = wall.get()
    override fun monoMillis(): Long = mono.get()
    override fun bootId(): String = boot

    override fun sleep(millis: Long) {
        sleeps.add(millis)
        advance(millis)
    }

    fun advance(millis: Long) {
        wall.addAndGet(millis)
        mono.addAndGet(millis)
    }

    /** The phone corrects its calendar clock; the steady clock is not touched. */
    fun jumpWall(millis: Long) {
        wall.addAndGet(millis)
    }
}
