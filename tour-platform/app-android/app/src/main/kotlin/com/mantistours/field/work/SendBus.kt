package com.mantistours.field.work

import com.mantistours.field.state.UiText
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update

enum class SendPhase { WAITING, CONNECTING, SENDING, DONE, FAILED }

/** One line of the list on the Send screen. */
data class SendFile(val remotePath: String, val size: Long, val sent: Long, val done: Boolean)

/** How far sending a job has got. */
data class SendState(
    val phase: SendPhase,
    val files: List<SendFile> = emptyList(),
    val current: String? = null,
    val error: UiText? = null,
) {
    val totalBytes: Long get() = files.sumOf { it.size }
    val sentBytes: Long get() = files.sumOf { if (it.done) it.size else it.sent }
}

/**
 * Where the upload job tells the screen how far it has got. It lives only while the app
 * is in memory; after that the screen falls back to what the phone has written down
 * (phone.json in the job folder) and to WorkManager's own record of the job.
 */
object SendBus {
    private val all = MutableStateFlow<Map<String, SendState>>(emptyMap())
    val states: StateFlow<Map<String, SendState>> get() = all

    fun put(jobDir: String, state: SendState) = all.update { it + (jobDir to state) }

    fun change(jobDir: String, change: (SendState) -> SendState) = all.update { map ->
        val old = map[jobDir] ?: return@update map
        map + (jobDir to change(old))
    }

    fun clear(jobDir: String) = all.update { it - jobDir }
}
