package com.mantistours.field.platform

import android.content.Context
import android.os.SystemClock
import android.provider.Settings
import com.mantistours.field.core.time.Clock

/**
 * The phone's two clocks.
 *
 *  - The calendar clock (`System.currentTimeMillis`) is what people read, but the phone
 *    corrects it from the network now and then, so it can jump.
 *  - The steady clock (`SystemClock.elapsedRealtime`) counts from the moment the phone was
 *    switched on, also while it sleeps, and never jumps. Intervals are measured with it.
 *
 * The steady clock starts again at zero when the phone restarts, so every reading also
 * carries the phone's restart counter: two readings compare only when it is the same.
 */
class AndroidClock(context: Context) : Clock {
    private val boot: String = try {
        Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT).toString()
    } catch (_: Exception) {
        // Not readable on this phone: fall back to the time it was switched on, to the nearest minute.
        "t" + ((System.currentTimeMillis() - SystemClock.elapsedRealtime()) / 60_000)
    }

    override fun wallMillis(): Long = System.currentTimeMillis()

    override fun monoMillis(): Long = SystemClock.elapsedRealtime()

    override fun bootId(): String = boot

    override fun sleep(millis: Long) {
        if (millis > 0) Thread.sleep(millis)
    }
}
