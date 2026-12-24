package com.mantistours.field.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mantistours.field.R
import com.mantistours.field.core.job.JobStore
import com.mantistours.field.state.AppViewModel
import com.mantistours.field.state.JobsUi
import com.mantistours.field.state.Screen
import com.mantistours.field.state.dayAndTime
import com.mantistours.field.ui.parts.BigButton
import com.mantistours.field.ui.parts.Quiet
import com.mantistours.field.ui.parts.TopBar
import com.mantistours.field.ui.parts.TouchTarget
import com.mantistours.field.ui.theme.Brand

@Composable
fun JobsScreen(app: AppViewModel) {
    val ui by app.jobs.collectAsStateWithLifecycle()
    val account by app.account.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { app.refreshJobs() }

    Scaffold(
        containerColor = Brand.Ink,
        topBar = {
            TopBar(
                title = stringResource(R.string.jobs_title),
                onBack = null,
                subtitle = if (account.signedIn) stringResource(R.string.signed_in_as, account.email) else stringResource(R.string.signed_out),
                actions = {
                    IconButton(onClick = { app.open(Screen.Settings) }, modifier = Modifier.size(TouchTarget)) {
                        Icon(Icons.Filled.Settings, contentDescription = stringResource(R.string.settings))
                    }
                },
            )
        },
        // The main button sits at the bottom, under the thumb.
        bottomBar = {
            Box(Modifier.fillMaxWidth().background(Brand.Ink).navigationBarsPadding().padding(horizontal = 20.dp, vertical = 12.dp)) {
                BigButton(stringResource(R.string.jobs_new), onClick = { app.open(Screen.NewJob) })
            }
        },
    ) { inner ->
        if (!ui.loading && ui.onPhone.isEmpty() && ui.atOffice.isNullOrEmpty()) {
            Column(
                Modifier.fillMaxSize().padding(inner).padding(32.dp),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(stringResource(R.string.jobs_empty_title), style = MaterialTheme.typography.titleLarge)
                Spacer(Modifier.size(8.dp))
                Quiet(stringResource(R.string.jobs_empty_text))
            }
        } else {
            JobList(app, ui, inner)
        }
    }
}

@Composable
private fun JobList(app: AppViewModel, ui: JobsUi, inner: PaddingValues) {
    LazyColumn(
        Modifier.fillMaxSize().padding(inner),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (ui.onPhone.isNotEmpty()) {
            item(key = "head-phone") { SectionHead(stringResource(R.string.jobs_on_phone)) }
            items(ui.onPhone, key = { it.dir.path }) { job ->
                JobCard(job, onClick = { app.open(Screen.Job(job.dir.path)) })
            }
        }
        val office = ui.atOffice
        if (!office.isNullOrEmpty()) {
            item(key = "head-office") { SectionHead(stringResource(R.string.jobs_at_office)) }
            items(office, key = { "office:" + it.client + "/" + it.apartment }) { job ->
                Surface(Modifier.fillMaxWidth(), shape = MaterialTheme.shapes.large, color = Brand.Bottle) {
                    Column(Modifier.padding(18.dp)) {
                        Text(job.apartment, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Quiet(listOfNotNull(job.client, job.status?.takeIf { it.isNotBlank() }).joinToString("  ·  "))
                    }
                }
            }
        } else if (ui.officeFailed) {
            item(key = "office-failed") { Quiet(stringResource(R.string.jobs_office_unavailable)) }
        }
    }
}

@Composable
private fun SectionHead(text: String) {
    Text(text, style = MaterialTheme.typography.labelMedium, color = Brand.LeafDim, modifier = Modifier.padding(top = 8.dp))
}

@Composable
private fun JobCard(job: JobStore.Summary, onClick: () -> Unit) {
    Surface(
        onClick = onClick,
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.large,
        color = Brand.Bottle,
    ) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(job.apartment, style = MaterialTheme.typography.titleLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Quiet(job.client + "  ·  " + dayAndTime(job.createdUtc))
            Row(verticalAlignment = Alignment.CenterVertically) {
                val waiting = job.photos - job.copied
                val (dot, state) = when {
                    waiting > 0 -> Brand.Amber to stringResource(R.string.job_state_on_camera, waiting)
                    job.finishedUtc != null -> Brand.Mantis to stringResource(R.string.job_state_sent)
                    else -> Brand.LeafDim to stringResource(R.string.job_state_not_sent)
                }
                Text(stringResource(R.string.job_photos, job.photos), style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.width(14.dp))
                Box(Modifier.size(9.dp).background(dot, CircleShape))
                Spacer(Modifier.width(8.dp))
                Text(state, style = MaterialTheme.typography.bodyMedium, color = Brand.LeafDim)
            }
        }
    }
}
