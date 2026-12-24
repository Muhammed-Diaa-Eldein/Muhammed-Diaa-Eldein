package com.mantistours.field.ui.screens

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.mantistours.field.R
import com.mantistours.field.core.job.Attachment
import com.mantistours.field.core.job.ScannerFileKind
import com.mantistours.field.state.CameraPhase
import com.mantistours.field.state.JobUi
import com.mantistours.field.state.JobViewModel
import com.mantistours.field.state.formatBytes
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

/** Getting everything onto the phone: the photos from the camera, the scanner's files from wherever they are. */
@Composable
fun FilesTab(vm: JobViewModel, ui: JobUi) {
    val context = LocalContext.current
    var choosing by remember { mutableStateOf<Attachment?>(null) }
    // The phone's own file picker: it also shows USB sticks, SD cards and cloud drives.
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isNotEmpty()) vm.addFiles(uris)
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Panel {
            PanelTitle(stringResource(R.string.files_photos_title))
            val total = ui.stops.size
            val here = total - ui.toPull
            when {
                total == 0 -> Quiet(stringResource(R.string.files_photos_none))
                ui.toPull == 0 -> Notice(stringResource(R.string.files_photos_all, total), Tone.GOOD)
                else -> Text(stringResource(R.string.files_photos_some, here, total), style = MaterialTheme.typography.bodyLarge)
            }
            if (ui.pull.running) {
                Meter(ui.pull.fraction)
                Text(stringResource(R.string.files_pulling, ui.pull.photo.coerceAtLeast(1), ui.pull.photos.coerceAtLeast(1)), style = MaterialTheme.typography.bodyLarge)
                Quiet(stringResource(R.string.files_pull_keep_open))
                QuietButton(stringResource(R.string.files_pull_stop), onClick = { vm.stopPulling() })
            } else if (ui.toPull > 0) {
                if (ui.pull.failed > 0) Notice(stringResource(R.string.files_pull_failed, ui.pull.failed), Tone.PROBLEM)
                val connected = ui.camera.phase == CameraPhase.ON
                BigButton(stringResource(R.string.files_pull), onClick = { vm.pullPhotos() }, enabled = connected)
                if (!connected) Quiet(stringResource(R.string.files_pull_need_camera))
            }
        }

        Panel {
            PanelTitle(stringResource(R.string.files_scanner_title))
            Quiet(stringResource(R.string.files_scanner_text))
            if (ui.attachments.isEmpty()) {
                Quiet(stringResource(R.string.files_none))
            }
            ui.attachments.forEachIndexed { index, file ->
                if (index > 0) HorizontalDivider(color = Brand.Line)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(file.displayName, style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Quiet(formatBytes(context, file.size) + "  ·  " + stringResource(R.string.files_sent_as, file.remotePath))
                        if (file.source in ui.unreadable) Notice(stringResource(R.string.files_unreadable), Tone.PROBLEM)
                        TextButton(onClick = { choosing = file }, modifier = Modifier.heightIn(min = 48.dp)) {
                            Text(stringResource(kindName(file.kind)), color = Brand.Mantis)
                        }
                    }
                    IconButton(onClick = { vm.removeFile(file) }, modifier = Modifier.size(TouchTarget)) {
                        Icon(Icons.Filled.Delete, contentDescription = stringResource(R.string.remove), tint = Brand.LeafDim)
                    }
                }
            }
            QuietButton(stringResource(R.string.files_add), onClick = { picker.launch(arrayOf("*/*")) })
        }
    }

    choosing?.let { file ->
        AlertDialog(
            onDismissRequest = { choosing = null },
            containerColor = Brand.Bottle,
            title = { Text(stringResource(R.string.files_kind_title)) },
            text = {
                Column {
                    for (kind in ScannerFileKind.entries) {
                        Row(
                            Modifier
                                .fillMaxWidth()
                                .heightIn(min = 56.dp)
                                .selectable(selected = kind == file.kind, role = Role.RadioButton, onClick = { vm.setKind(file, kind); choosing = null }),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RadioButton(selected = kind == file.kind, onClick = null)
                            Text(stringResource(kindName(kind)), style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(start = 12.dp))
                        }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { choosing = null }) { Text(stringResource(R.string.close)) } },
        )
    }
}

private fun kindName(kind: ScannerFileKind): Int = when (kind) {
    ScannerFileKind.TRAJECTORY -> R.string.kind_trajectory
    ScannerFileKind.CLOUD -> R.string.kind_cloud
    ScannerFileKind.RIG -> R.string.kind_rig
    ScannerFileKind.SCANNER_MARKS -> R.string.kind_marks
    ScannerFileKind.OTHER -> R.string.kind_other
}
