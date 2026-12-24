package com.mantistours.field.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mantistours.field.R
import com.mantistours.field.state.AppViewModel
import com.mantistours.field.state.text
import com.mantistours.field.ui.parts.BigButton
import com.mantistours.field.ui.parts.Notice
import com.mantistours.field.ui.parts.Quiet
import com.mantistours.field.ui.parts.Tone
import com.mantistours.field.ui.parts.TopBar
import com.mantistours.field.ui.parts.TouchTarget
import com.mantistours.field.ui.theme.Brand

@Composable
fun SignInScreen(app: AppViewModel, canGoBack: Boolean) {
    val account by app.account.collectAsStateWithLifecycle()
    val ui by app.signIn.collectAsStateWithLifecycle()

    var server by rememberSaveable { mutableStateOf(account.server) }
    var email by rememberSaveable { mutableStateOf(account.email) }
    var password by rememberSaveable { mutableStateOf("") }
    var remember by rememberSaveable { mutableStateOf(true) }
    val submit = { app.signIn(server, email, password, remember) }

    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
        if (canGoBack) TopBar(stringResource(R.string.signin_title), onBack = { app.back() })
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            if (!canGoBack) {
                Spacer(Modifier.height(24.dp))
                Text(stringResource(R.string.app_name), style = MaterialTheme.typography.labelMedium, color = Brand.Mantis)
                Text(stringResource(R.string.signin_title), style = MaterialTheme.typography.headlineMedium)
            }
            Quiet(stringResource(R.string.signin_intro))

            OutlinedTextField(
                value = server,
                onValueChange = { server = it },
                label = { Text(stringResource(R.string.signin_server)) },
                placeholder = { Text(stringResource(R.string.signin_server_hint)) },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next, autoCorrectEnabled = false),
                modifier = Modifier.fillMaxWidth(),
            )
            if (server.trim().startsWith("http://")) Notice(stringResource(R.string.signin_warn_http), Tone.ATTENTION)

            OutlinedTextField(
                value = email,
                onValueChange = { email = it },
                label = { Text(stringResource(R.string.signin_email)) },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Next, autoCorrectEnabled = false),
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = password,
                onValueChange = { password = it },
                label = { Text(stringResource(R.string.signin_password)) },
                singleLine = true,
                visualTransformation = PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { submit() }),
                modifier = Modifier.fillMaxWidth(),
            )

            Row(Modifier.fillMaxWidth().heightIn(min = TouchTarget), verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(R.string.signin_remember), Modifier.weight(1f).padding(end = 12.dp), style = MaterialTheme.typography.bodyLarge)
                Switch(checked = remember, onCheckedChange = { remember = it })
            }

            ui.error?.let { Notice(it.text(), Tone.PROBLEM) }

            BigButton(
                text = stringResource(if (ui.busy) R.string.signin_working else R.string.signin_button),
                onClick = submit,
                enabled = !ui.busy,
            )

            if (!account.signedIn) {
                TextButton(onClick = { app.skipSignIn() }, modifier = Modifier.fillMaxWidth().heightIn(min = TouchTarget)) {
                    Text(stringResource(R.string.signin_skip), style = MaterialTheme.typography.labelLarge, color = Brand.Leaf)
                }
                Quiet(stringResource(R.string.signin_skip_note))
            }
        }
    }
}
