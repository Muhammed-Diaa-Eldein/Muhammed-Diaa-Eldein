package com.mantistours.field.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mantistours.field.R
import com.mantistours.field.state.AppViewModel
import com.mantistours.field.state.UiText
import com.mantistours.field.state.text
import com.mantistours.field.ui.parts.BigButton
import com.mantistours.field.ui.parts.Notice
import com.mantistours.field.ui.parts.Quiet
import com.mantistours.field.ui.parts.QuietButton
import com.mantistours.field.ui.parts.Tone
import com.mantistours.field.ui.parts.TopBar

@Composable
fun NewJobScreen(app: AppViewModel) {
    val ui by app.newJob.collectAsStateWithLifecycle()
    var client by rememberSaveable { mutableStateOf("") }
    var apartment by rememberSaveable { mutableStateOf("") }
    var title by rememberSaveable { mutableStateOf("") }
    val words = KeyboardOptions(capitalization = KeyboardCapitalization.Words, imeAction = ImeAction.Next)

    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
        TopBar(stringResource(R.string.newjob_title), onBack = { app.back() })
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            OutlinedTextField(
                value = client,
                onValueChange = { client = it },
                label = { Text(stringResource(R.string.newjob_client)) },
                placeholder = { Text(stringResource(R.string.newjob_client_hint)) },
                isError = ui.clientError != null,
                supportingText = errorLine(ui.clientError),
                singleLine = true,
                keyboardOptions = words,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = apartment,
                onValueChange = { apartment = it },
                label = { Text(stringResource(R.string.newjob_apartment)) },
                placeholder = { Text(stringResource(R.string.newjob_apartment_hint)) },
                isError = ui.apartmentError != null,
                supportingText = errorLine(ui.apartmentError),
                singleLine = true,
                keyboardOptions = words,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = title,
                onValueChange = { title = it },
                label = { Text(stringResource(R.string.newjob_tour_title)) },
                singleLine = true,
                keyboardOptions = words.copy(imeAction = ImeAction.Done),
                modifier = Modifier.fillMaxWidth(),
            )
            Quiet(stringResource(R.string.newjob_note))

            ui.failure?.let { Notice(it.text(), Tone.PROBLEM) }

            val existing = ui.existingDir
            if (existing != null) {
                QuietButton(stringResource(R.string.newjob_open_existing), onClick = { app.openExisting(existing) })
            }
            BigButton(stringResource(R.string.newjob_create), onClick = { app.createJob(client, apartment, title) })
        }
    }
}

/** The line under a field that says what is wrong with it; nothing when all is well. */
private fun errorLine(error: UiText?): (@Composable () -> Unit)? {
    if (error == null) return null
    return { Text(error.text()) }
}
