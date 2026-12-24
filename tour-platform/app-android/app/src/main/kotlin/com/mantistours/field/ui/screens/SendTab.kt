package com.mantistours.field.ui.screens

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.mantistours.field.R
import com.mantistours.field.core.job.ScannerFileKind
import com.mantistours.field.state.JobUi
import com.mantistours.field.state.JobViewModel
import com.mantistours.field.state.formatBytes
import com.mantistours.field.state.text
import com.mantistours.field.ui.parts.BigButton
import com.mantistours.field.ui.parts.Meter
import com.mantistours.field.ui.parts.Notice
import com.mantistours.field.ui.parts.Panel
import com.mantistours.field.ui.parts.PanelTitle
import com.mantistours.field.ui.parts.Quiet
import com.mantistours.field.ui.parts.QuietButton
import com.mantistours.field.ui.parts.Tone
import com.mantistours.field.ui.parts.TouchTarget
import com.mantistours.field.ui.theme.Brand
import com.mantistours.field.work.SendFile
import com.mantistours.field.work.SendPhase
import com.mantistours.field.work.SendState

/** Sending the job to the office, with one line per file. */
@Composable
fun SendTab(vm: JobViewModel, ui: JobUi, send: SendState?, onSignIn: () -> Unit, onFiles: () -> Unit) {
    val context = LocalContext.current
    var askNoScanner by remember { mutableStateOf(false) }

    val active = send?.phase == SendPhase.WAITING || send?.phase == SendPhase.CONNECTING || send?.phase == SendPhase.SENDING
    // While sending, the upload job knows best; otherwise what the phone has written down.
    val files: List<SendFile> = if (active && !send?.files.isNullOrEmpty()) send?.files.orEmpty() else ui.plan
    val total = files.sumOf { it.size }
    val sent = files.sumOf { if (it.done) it.size else it.sent }
    val left = files.count { !it.done }

    // Android 13 and newer ask before an app may show its progress notification. Sending works either way.
    val askNotifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { vm.startSending() }
    val start = {
        val needsAsking = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        if (needsAsking) askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS) else vm.startSending()
    }

    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "panel") {
            Panel {
                PanelTitle(stringResource(R.string.send_title))

                when {
                    active -> {
                        Text(
                            stringResource(
                                when (send?.phase) {
                                    SendPhase.WAITING -> R.string.send_state_waiting
                                    SendPhase.CONNECTING -> R.string.send_state_connecting
                                    else -> R.string.send_state_sending
                                },
                            ),
                            style = MaterialTheme.typography.bodyLarge,
                        )
                        Meter(if (total > 0) sent.toFloat() / total else 0f)
                        Quiet(stringResource(R.string.notif_progress, formatBytes(context, sent), formatBytes(context, total)))
                        QuietButton(stringResource(R.string.send_pause), onClick = { vm.pauseSending() })
                    }

                    files.isEmpty() -> Quiet(stringResource(R.string.send_no_photos))

                    left == 0 && ui.finishedUtc != null -> Notice(stringResource(R.string.send_state_done), Tone.GOOD)

                    else -> {
                        if (send?.phase == SendPhase.FAILED) {
                            Notice(send?.error?.text() ?: stringResource(R.string.send_state_failed), Tone.PROBLEM)
                        }
                        Quiet(stringResource(R.string.send_explain))
                        Text(
                            if (total - sent > 0) stringResource(R.string.send_total, formatBytes(context, total - sent)) else stringResource(R.string.send_nothing_left),
                            style = MaterialTheme.typography.titleMedium,
                        )
                        Row(Modifier.fillMaxWidth().heightIn(min = TouchTarget), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f).padding(end = 12.dp)) {
                                Text(stringResource(R.string.send_wifi_only), style = MaterialTheme.typography.bodyLarge)
                                Quiet(stringResource(R.string.send_wifi_only_note))
                            }
                            Switch(checked = ui.wifiOnly, onCheckedChange = { vm.setWifiOnly(it) })
                        }
                        when {
                            !ui.signedIn -> {
                                Notice(stringResource(R.string.send_need_signin), Tone.ATTENTION)
                                BigButton(stringResource(R.string.sign_in), onClick = onSignIn)
                            }

                            ui.toPull > 0 -> {
                                Notice(stringResource(R.string.send_photos_missing, ui.toPull), Tone.ATTENTION)
                                QuietButton(stringResource(R.string.tab_files), onClick = onFiles)
                            }

                            else -> BigButton(
                                stringResource(R.string.send_button),
                                onClick = {
                                    val hasPath = ui.attachments.any { it.kind == ScannerFileKind.TRAJECTORY }
                                    if (hasPath) start() else askNoScanner = true
                                },
                            )
                        }
                    }
                }
            }
        }

        items(files, key = { it.remotePath }) { file -> FileLine(file, current = active && send?.current == file.remotePath) }
    }

    if (askNoScanner) {
        Confirm(
            title = stringResource(R.string.send_no_scanner_title),
            text = stringResource(R.string.send_no_scanner_text),
            yes = stringResource(R.string.send_anyway),
            onYes = { askNoScanner = false; start() },
            onNo = { askNoScanner = false },
        )
    }
}

@Composable
private fun FileLine(file: SendFile, current: Boolean) {
    val context = LocalContext.current
    Column(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                file.remotePath,
                style = MaterialTheme.typography.bodyMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f).padding(end = 12.dp),
            )
            Text(
                when {
                    file.done -> stringResource(R.string.send_file_sent)
                    current -> stringResource(R.string.notif_progress, formatBytes(context, file.sent), formatBytes(context, file.size))
                    else -> formatBytes(context, file.size)
                },
                style = MaterialTheme.typography.bodySmall,
                color = if (file.done) Brand.Mantis else Brand.LeafDim,
            )
        }
        if (current && !file.done) Meter(if (file.size > 0) file.sent.toFloat() / file.size else 0f)
    }
}
