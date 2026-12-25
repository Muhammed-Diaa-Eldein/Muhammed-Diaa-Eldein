package com.mantistours.field.ui.screens

import android.content.Intent
import android.graphics.BitmapFactory
import android.provider.Settings
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.mantistours.field.R
import com.mantistours.field.core.camera.CameraStatus
import com.mantistours.field.core.camera.CardState
import com.mantistours.field.core.camera.SetupNote
import com.mantistours.field.core.job.StopRecord
import com.mantistours.field.mantis
import com.mantistours.field.state.CameraPhase
import com.mantistours.field.state.CameraUi
import com.mantistours.field.state.JobUi
import com.mantistours.field.state.JobViewModel
import com.mantistours.field.state.clockTime
import com.mantistours.field.state.formatBytes
import com.mantistours.field.state.roughDuration
import com.mantistours.field.state.text
import com.mantistours.field.ui.parts.BigButton
import com.mantistours.field.ui.parts.Notice
import com.mantistours.field.ui.parts.Panel
import com.mantistours.field.ui.parts.PanelTitle
import com.mantistours.field.ui.parts.Quiet
import com.mantistours.field.ui.parts.QuietButton
import com.mantistours.field.ui.parts.Tone
import com.mantistours.field.ui.parts.TouchTarget
import com.mantistours.field.ui.theme.Brand
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/**
 * The step used on site. The list scrolls; the two buttons that matter stay at the bottom
 * of the screen, where the thumb of the hand holding the phone reaches them.
 */
@Composable
fun CaptureTab(vm: JobViewModel, ui: JobUi) {
    var naming by remember { mutableStateOf<StopRecord?>(null) }
    var removing by remember { mutableStateOf<StopRecord?>(null) }
    var askRetake by remember { mutableStateOf(false) }
    var askScanAgain by remember { mutableStateOf(false) }
    val connected = ui.camera.phase == CameraPhase.ON

    Column(Modifier.fillMaxSize()) {
        LazyColumn(
            Modifier.weight(1f).fillMaxWidth(),
            contentPadding = PaddingValues(horizontal = 20.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            item(key = "camera") { CameraPanel(vm, ui.camera) }
            item(key = "scanner") {
                ScannerPanel(ui, onMark = { if (ui.scanStart == null) vm.markScanStart() else askScanAgain = true })
            }
            ui.shotError?.let { error ->
                item(key = "shot-error") { Notice(error.text(), Tone.PROBLEM) }
            }
            item(key = "stops-head") {
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(stringResource(R.string.stops_title), style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                    Text(ui.stops.size.toString(), style = MaterialTheme.typography.titleMedium, color = Brand.Mantis)
                }
            }
            if (ui.stops.isEmpty()) {
                item(key = "stops-empty") { Quiet(stringResource(R.string.stops_empty) + ". " + stringResource(R.string.shoot_one_per_stop)) }
            }
            itemsIndexed(ui.stops, key = { _, stop -> stop.id }) { index, stop ->
                StopRow(
                    number = ui.stops.size - index,
                    stop = stop,
                    thumb = stop.thumb?.let { File(vm.jobDir, it).path },
                    onName = { naming = stop },
                    // Only the newest stop can be removed: older ones are already tied to where the scanner stood.
                    onRemove = if (index == 0) ({ removing = stop }) else null,
                )
            }
        }

        if (connected) {
            Surface(color = Brand.Bottle, shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)) {
                Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        OutlinedButton(
                            onClick = { askRetake = true },
                            enabled = ui.stops.isNotEmpty() && !ui.pull.running,
                            modifier = Modifier.weight(0.36f).height(96.dp),
                            shape = MaterialTheme.shapes.large,
                            colors = ButtonDefaults.outlinedButtonColors(contentColor = Brand.Leaf),
                            contentPadding = PaddingValues(8.dp),
                        ) {
                            Text(stringResource(R.string.shoot_retake), style = MaterialTheme.typography.labelMedium, textAlign = TextAlign.Center)
                        }
                        Button(
                            onClick = { vm.shoot() },
                            enabled = !ui.pull.running,
                            modifier = Modifier.weight(0.64f).height(96.dp),
                            shape = MaterialTheme.shapes.large,
                            colors = ButtonDefaults.buttonColors(containerColor = Brand.Mantis, contentColor = Brand.Ink),
                        ) {
                            Text(stringResource(R.string.shoot_button), style = MaterialTheme.typography.headlineMedium, textAlign = TextAlign.Center)
                        }
                    }
                    Text(
                        stringResource(R.string.shoot_hint),
                        style = MaterialTheme.typography.bodySmall,
                        color = Brand.LeafDim,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }
        }
    }

    naming?.let { stop ->
        RoomNameDialog(
            number = ui.stops.size - ui.stops.indexOfFirst { it.id == stop.id }.coerceAtLeast(0),
            start = stop.label,
            onSave = { vm.setLabel(stop.id, it); naming = null },
            onDismiss = { naming = null },
        )
    }
    removing?.let { stop ->
        Confirm(
            title = stringResource(R.string.stop_delete_title),
            text = stringResource(R.string.stop_delete_text),
            yes = stringResource(R.string.remove),
            onYes = { vm.deleteStop(stop.id); removing = null },
            onNo = { removing = null },
        )
    }
    if (askRetake) {
        Confirm(
            title = stringResource(R.string.retake_title),
            text = stringResource(R.string.retake_text),
            yes = stringResource(R.string.retake_confirm),
            onYes = { askRetake = false; ui.stops.firstOrNull()?.let { vm.shoot(replaces = it.id) } },
            onNo = { askRetake = false },
        )
    }
    if (askScanAgain) {
        Confirm(
            title = stringResource(R.string.scan_again_title),
            text = stringResource(R.string.scan_again_text),
            yes = stringResource(R.string.ok),
            onYes = { askScanAgain = false; vm.markScanStart() },
            onNo = { askScanAgain = false },
        )
    }
}

// ---------------------------------------------------------------------------- camera

@Composable
private fun CameraPanel(vm: JobViewModel, camera: CameraUi) {
    val context = LocalContext.current
    var joining by remember { mutableStateOf(false) }

    when (camera.phase) {
        CameraPhase.CONNECTING -> Panel {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(28.dp), color = Brand.Mantis, strokeWidth = 3.dp)
                Spacer(Modifier.width(14.dp))
                Text(stringResource(R.string.cam_connecting), style = MaterialTheme.typography.bodyLarge)
            }
        }

        CameraPhase.OFF -> Panel {
            PanelTitle(stringResource(R.string.cam_off_title))
            camera.error?.let { Notice(it.text(), Tone.PROBLEM) }
            Text(stringResource(R.string.cam_steps), style = MaterialTheme.typography.bodyLarge)
            Quiet(stringResource(R.string.cam_no_internet_note))
            BigButton(stringResource(R.string.cam_connect), onClick = { vm.connect(practice = false) })
            QuietButton(
                stringResource(R.string.cam_open_wifi),
                onClick = {
                    try {
                        context.startActivity(Intent(Settings.ACTION_WIFI_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                    } catch (_: Exception) {
                        // No such screen on this phone; the person opens Wi-Fi from the phone's own settings.
                    }
                },
            )
            if (context.mantis.router.canJoinByName) {
                TextButton(onClick = { joining = true }, modifier = Modifier.fillMaxWidth().heightIn(min = TouchTarget)) {
                    Text(stringResource(R.string.cam_join_here), color = Brand.Leaf, textAlign = TextAlign.Center)
                }
            }
            TextButton(onClick = { vm.connect(practice = true) }, modifier = Modifier.fillMaxWidth().heightIn(min = TouchTarget)) {
                Text(stringResource(R.string.cam_practice), color = Brand.LeafDim, textAlign = TextAlign.Center)
            }
        }

        CameraPhase.ON -> Panel {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(10.dp).background(if (camera.practice) Brand.Amber else Brand.Mantis, CircleShape))
                Spacer(Modifier.width(10.dp))
                Text(
                    if (camera.practice) stringResource(R.string.cam_connected_practice) else stringResource(R.string.cam_connected, camera.model),
                    style = MaterialTheme.typography.titleMedium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
            }
            camera.status?.let { StatusLine(it) }
            if (camera.practice) Notice(stringResource(R.string.cam_practice_on), Tone.ATTENTION)
            camera.error?.let { Notice(it.text(), Tone.PROBLEM) }
            for (note in camera.notes) {
                val text = when (note) {
                    SetupNote.STITCHING_NOT_OFFERED -> R.string.note_stitching
                    SetupNote.HDR_NOT_OFFERED -> R.string.note_hdr_missing
                    SetupNote.HDR_NEEDS_STITCHING -> R.string.note_hdr_no_stitch
                    SetupNote.SELF_TIMER_ON -> R.string.note_selftimer
                    SetupNote.SETTINGS_REFUSED -> R.string.note_settings
                }
                Notice(stringResource(text), Tone.ATTENTION)
            }
            camera.clockOffSeconds?.let { Notice(stringResource(R.string.cam_clock_far, roughDuration(it)), Tone.ATTENTION) }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = { vm.refreshCamera() }, modifier = Modifier.weight(1f).heightIn(min = TouchTarget)) {
                    Text(stringResource(R.string.cam_refresh), color = Brand.Leaf)
                }
                TextButton(onClick = { vm.disconnect() }, modifier = Modifier.weight(1f).heightIn(min = TouchTarget)) {
                    Text(stringResource(R.string.cam_disconnect), color = Brand.LeafDim)
                }
            }
        }
    }

    if (joining) {
        JoinWifiDialog(
            startName = context.mantis.settings.cameraWifiPrefix,
            onJoin = { name, password -> joining = false; vm.joinAndConnect(name, password) },
            onDismiss = { joining = false },
        )
    }
}

@Composable
private fun StatusLine(status: CameraStatus) {
    val context = LocalContext.current
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        // One under the other: side by side they do not fit a narrow phone in Arabic.
        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
            status.batteryPercent?.let { percent ->
                val low = percent <= 15 && status.charging != true
                Text(
                    stringResource(if (status.charging == true) R.string.cam_battery_charging else R.string.cam_battery, percent),
                    style = MaterialTheme.typography.bodyLarge,
                    color = if (low) Brand.Amber else Brand.Leaf,
                )
            }
            status.freeBytes?.let { free ->
                Text(stringResource(R.string.cam_space, formatBytes(context, free)), style = MaterialTheme.typography.bodyLarge)
            }
        }
        val percent = status.batteryPercent
        if (percent != null && percent <= 15 && status.charging != true) Notice(stringResource(R.string.cam_battery_low), Tone.ATTENTION)
        when (status.card) {
            CardState.OK, CardState.UNKNOWN -> Unit
            CardState.NO_CARD -> Notice(stringResource(R.string.cam_card_missing), Tone.PROBLEM)
            CardState.FULL -> Notice(stringResource(R.string.cam_card_full), Tone.PROBLEM)
            CardState.BAD_FORMAT, CardState.WRITE_PROTECTED, CardState.OTHER_ERROR -> Notice(stringResource(R.string.cam_card_problem), Tone.PROBLEM)
        }
    }
}

@Composable
private fun JoinWifiDialog(startName: String, onJoin: (String, String) -> Unit, onDismiss: () -> Unit) {
    var name by rememberSaveable { mutableStateOf(startName) }
    var password by rememberSaveable { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Brand.Bottle,
        title = { Text(stringResource(R.string.cam_join_here)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Quiet(stringResource(R.string.cam_join_explain))
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text(stringResource(R.string.cam_join_name)) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, imeAction = ImeAction.Next),
                )
                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it },
                    label = { Text(stringResource(R.string.cam_join_password)) },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, imeAction = ImeAction.Done),
                )
            }
        },
        confirmButton = {
            TextButton(onClick = { onJoin(name, password) }, enabled = name.isNotBlank() && password.length >= 8) {
                Text(stringResource(R.string.cam_join_button))
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.cancel), color = Brand.LeafDim) } },
    )
}

// ---------------------------------------------------------------------------- scanner

@Composable
private fun ScannerPanel(ui: JobUi, onMark: () -> Unit) {
    val start = ui.scanStart
    if (start == null) {
        Panel {
            PanelTitle(stringResource(R.string.scan_title))
            Quiet(stringResource(R.string.scan_explain))
            QuietButton(stringResource(R.string.scan_button), onClick = onMark)
        }
    } else {
        Panel {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(10.dp).background(Brand.Mantis, CircleShape))
                Spacer(Modifier.width(10.dp))
                Text(stringResource(R.string.scan_done, clockTime(start.wallMs)), style = MaterialTheme.typography.bodyLarge)
            }
            TextButton(onClick = onMark, modifier = Modifier.fillMaxWidth().heightIn(min = TouchTarget)) {
                Text(stringResource(R.string.scan_again), color = Brand.LeafDim, textAlign = TextAlign.Center)
            }
        }
    }
}

// ---------------------------------------------------------------------------- stops

@Composable
private fun StopRow(number: Int, stop: StopRecord, thumb: String?, onName: () -> Unit, onRemove: (() -> Unit)?) {
    Surface(onClick = onName, modifier = Modifier.fillMaxWidth(), shape = MaterialTheme.shapes.large, color = Brand.Bottle) {
        Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Thumb(thumb, number)
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(stringResource(R.string.stop_n, number), style = MaterialTheme.typography.titleMedium)
                    Spacer(Modifier.width(10.dp))
                    Text(clockTime(stop.requested.wallMs), style = MaterialTheme.typography.bodyMedium, color = Brand.LeafDim)
                }
                if (stop.label.isBlank()) {
                    Text(stringResource(R.string.stop_room_add), style = MaterialTheme.typography.bodyLarge, color = Brand.Mantis)
                } else {
                    Text(stop.label, style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                Text(
                    stringResource(if (stop.localPath != null) R.string.stop_on_phone else R.string.stop_on_camera),
                    style = MaterialTheme.typography.bodySmall,
                    color = Brand.LeafDim,
                )
            }
            if (onRemove != null) {
                IconButton(onClick = onRemove, modifier = Modifier.size(TouchTarget)) {
                    Icon(Icons.Filled.Delete, contentDescription = stringResource(R.string.remove), tint = Brand.LeafDim)
                }
            }
        }
    }
}

/** The small picture the camera made of the photo; the stop's number until it is there. */
@Composable
private fun Thumb(path: String?, number: Int) {
    val image by produceState<ImageBitmap?>(initialValue = null, path) {
        value = if (path == null) null else withContext(Dispatchers.IO) {
            try {
                BitmapFactory.decodeFile(path)?.asImageBitmap()
            } catch (_: Exception) {
                null
            }
        }
    }
    val shape = RoundedCornerShape(14.dp)
    val shown = image
    if (shown != null) {
        Image(shown, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.width(96.dp).height(64.dp).clip(shape))
    } else {
        Box(Modifier.width(96.dp).height(64.dp).background(Brand.Moss, shape), contentAlignment = Alignment.Center) {
            Text(number.toString(), style = MaterialTheme.typography.titleLarge, color = Brand.LeafDim)
        }
    }
}

@Composable
private fun RoomNameDialog(number: Int, start: String, onSave: (String) -> Unit, onDismiss: () -> Unit) {
    var text by rememberSaveable(start) { mutableStateOf(start) }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Brand.Bottle,
        title = { Text(stringResource(R.string.stop_room_title, number)) },
        text = {
            OutlinedTextField(
                value = text,
                onValueChange = { text = it.take(60) },
                placeholder = { Text(stringResource(R.string.stop_room_hint)) },
                singleLine = true,
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { onSave(text) }),
            )
        },
        confirmButton = { TextButton(onClick = { onSave(text) }) { Text(stringResource(R.string.save)) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.cancel), color = Brand.LeafDim) } },
    )
}

/** A question with two answers. The safe answer is the quiet one. */
@Composable
fun Confirm(title: String, text: String, yes: String, onYes: () -> Unit, onNo: () -> Unit) {
    AlertDialog(
        onDismissRequest = onNo,
        containerColor = Brand.Bottle,
        title = { Text(title) },
        text = { Text(text, style = MaterialTheme.typography.bodyLarge) },
        confirmButton = { TextButton(onClick = onYes) { Text(yes) } },
        dismissButton = { TextButton(onClick = onNo) { Text(stringResource(R.string.cancel), color = Brand.LeafDim) } },
    )
}
