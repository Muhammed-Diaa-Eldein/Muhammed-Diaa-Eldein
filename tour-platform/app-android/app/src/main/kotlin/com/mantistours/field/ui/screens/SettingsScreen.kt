package com.mantistours.field.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mantistours.field.BuildConfig
import com.mantistours.field.R
import com.mantistours.field.core.job.MarksBase
import com.mantistours.field.mantis
import com.mantistours.field.state.AppViewModel
import com.mantistours.field.state.Screen
import com.mantistours.field.ui.parts.Panel
import com.mantistours.field.ui.parts.PanelTitle
import com.mantistours.field.ui.parts.Quiet
import com.mantistours.field.ui.parts.QuietButton
import com.mantistours.field.ui.parts.TopBar
import com.mantistours.field.ui.parts.TouchTarget
import com.mantistours.field.ui.theme.Brand

@Composable
fun SettingsScreen(app: AppViewModel, onLanguageChanged: () -> Unit) {
    val settings = LocalContext.current.mantis.settings
    val account by app.account.collectAsStateWithLifecycle()

    // Read once, then kept in step by hand: these are plain stored values.
    var language by remember { mutableStateOf(settings.language) }
    var countdown by remember { mutableIntStateOf(settings.countdownSeconds) }
    var hdr by remember { mutableStateOf(settings.hdr) }
    var marks by remember { mutableStateOf(settings.marksBase) }
    var cameraAddress by remember { mutableStateOf(settings.cameraAddress) }

    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
        TopBar(stringResource(R.string.settings), onBack = { app.back() })
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Panel {
                PanelTitle(stringResource(R.string.settings_language))
                for ((value, label) in listOf("system" to R.string.lang_system, "ar" to R.string.lang_ar, "en" to R.string.lang_en)) {
                    Choice(stringResource(label), selected = language == value) {
                        if (language != value) {
                            language = value
                            settings.language = value
                            onLanguageChanged()
                        }
                    }
                }
            }

            Panel {
                PanelTitle(stringResource(R.string.settings_countdown))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    for (seconds in listOf(0, 3, 5, 10)) {
                        FilterChip(
                            selected = countdown == seconds,
                            onClick = { countdown = seconds; settings.countdownSeconds = seconds },
                            label = { Text(seconds.toString(), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(horizontal = 8.dp)) },
                            modifier = Modifier.heightIn(min = 52.dp),
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = Brand.Mantis,
                                selectedLabelColor = Brand.Ink,
                                labelColor = Brand.Leaf,
                            ),
                        )
                    }
                }
                Row(Modifier.fillMaxWidth().heightIn(min = TouchTarget), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f).padding(end = 12.dp)) {
                        Text(stringResource(R.string.settings_hdr), style = MaterialTheme.typography.bodyLarge)
                        Quiet(stringResource(R.string.settings_hdr_text))
                    }
                    Switch(checked = hdr, onCheckedChange = { hdr = it; settings.hdr = it })
                }
            }

            Panel {
                PanelTitle(stringResource(R.string.settings_account))
                if (account.signedIn) {
                    Text(stringResource(R.string.signed_in_as, account.email), style = MaterialTheme.typography.bodyLarge)
                    Quiet(account.server)
                    QuietButton(stringResource(R.string.sign_out), onClick = { app.signOut() })
                } else {
                    Quiet(stringResource(R.string.signed_out))
                    QuietButton(stringResource(R.string.sign_in), onClick = { app.open(Screen.SignIn) })
                }
            }

            Panel {
                PanelTitle(stringResource(R.string.settings_office_only))
                Text(stringResource(R.string.settings_marks), style = MaterialTheme.typography.bodyLarge)
                Quiet(stringResource(R.string.settings_marks_text))
                for ((value, label) in listOf(
                    MarksBase.OFF to R.string.marks_off,
                    MarksBase.SINCE_SCAN_START to R.string.marks_since_start,
                    MarksBase.PHONE_CLOCK to R.string.marks_phone_clock,
                )) {
                    Choice(stringResource(label), selected = marks == value) {
                        marks = value
                        settings.marksBase = value
                    }
                }
                OutlinedTextField(
                    value = cameraAddress,
                    onValueChange = { cameraAddress = it; settings.cameraAddress = it },
                    label = { Text(stringResource(R.string.settings_camera_address)) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, autoCorrectEnabled = false),
                    modifier = Modifier.fillMaxWidth(),
                )
                QuietButton(stringResource(R.string.settings_clock_card), onClick = { app.open(Screen.ClockCard) })
            }

            Quiet(stringResource(R.string.settings_version, BuildConfig.VERSION_NAME), Modifier.padding(vertical = 8.dp))
        }
    }
}

/** One of several answers, as a full-width row that is easy to hit. */
@Composable
private fun Choice(text: String, selected: Boolean, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = TouchTarget).selectable(selected = selected, role = Role.RadioButton, onClick = onClick),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected = selected, onClick = null)
        Text(text, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(start = 12.dp))
    }
}
