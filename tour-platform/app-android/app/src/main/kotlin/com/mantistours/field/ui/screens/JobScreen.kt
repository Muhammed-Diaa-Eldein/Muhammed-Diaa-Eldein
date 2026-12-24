package com.mantistours.field.ui.screens

import android.app.Application
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.mantistours.field.R
import com.mantistours.field.state.AppViewModel
import com.mantistours.field.state.CameraPhase
import com.mantistours.field.state.JobViewModel
import com.mantistours.field.state.Screen
import com.mantistours.field.state.ShotUi
import com.mantistours.field.state.text
import com.mantistours.field.ui.parts.Notice
import com.mantistours.field.ui.parts.QuietButton
import com.mantistours.field.ui.parts.Tone
import com.mantistours.field.ui.parts.TopBar
import com.mantistours.field.ui.theme.Brand

/** One job, in three steps along the bottom: take the photos, collect the files, send. */
@Composable
fun JobScreen(app: AppViewModel, dir: String) {
    val application = LocalContext.current.applicationContext as Application
    val vm: JobViewModel = viewModel(key = "job:$dir", factory = JobViewModel.Factory(application, dir))
    val ui by vm.ui.collectAsStateWithLifecycle()
    val send by vm.send.collectAsStateWithLifecycle()
    var tab by rememberSaveable(dir) { mutableIntStateOf(0) }

    LaunchedEffect(dir) { vm.refresh() }

    // The screen stays lit while the camera is connected: the next photo is one tap away.
    val view = LocalView.current
    val keepOn = ui.camera.phase == CameraPhase.ON || ui.pull.running
    DisposableEffect(view, keepOn) {
        view.keepScreenOn = keepOn
        onDispose { view.keepScreenOn = false }
    }

    // While a photo is on its way, Back stops the countdown instead of leaving the job.
    BackHandler(enabled = ui.shot != ShotUi.Idle) { vm.cancelCountdown() }

    Box(Modifier.fillMaxSize()) {
        Scaffold(
            containerColor = Brand.Ink,
            topBar = { TopBar(title = ui.apartment, subtitle = ui.client, onBack = { app.back() }) },
            bottomBar = {
                NavigationBar(containerColor = Brand.Bottle) {
                    val colors = NavigationBarItemDefaults.colors(
                        selectedIconColor = Brand.Ink,
                        selectedTextColor = Brand.Mantis,
                        indicatorColor = Brand.Mantis,
                        unselectedIconColor = Brand.LeafDim,
                        unselectedTextColor = Brand.LeafDim,
                    )
                    val steps = listOf(
                        R.drawable.ic_camera to R.string.tab_photos,
                        R.drawable.ic_folder to R.string.tab_files,
                        R.drawable.ic_upload to R.string.tab_send,
                    )
                    steps.forEachIndexed { index, (icon, label) ->
                        NavigationBarItem(
                            selected = tab == index,
                            onClick = { tab = index },
                            icon = { Icon(painterResource(icon), contentDescription = null) },
                            label = { Text(stringResource(label), style = MaterialTheme.typography.labelMedium) },
                            colors = colors,
                        )
                    }
                }
            },
        ) { inner ->
            Box(Modifier.fillMaxSize().padding(inner)) {
                val broken = ui.broken
                when {
                    broken != null -> Notice(broken.text(), Tone.PROBLEM, Modifier.padding(20.dp))
                    !ui.loaded -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Brand.Mantis)
                    tab == 0 -> CaptureTab(vm, ui)
                    tab == 1 -> FilesTab(vm, ui)
                    else -> SendTab(vm, ui, send, onSignIn = { app.open(Screen.SignIn) }, onFiles = { tab = 1 })
                }
            }
        }

        // Over everything while a photo is on its way, so nothing else can be tapped by accident.
        when (val shot = ui.shot) {
            is ShotUi.Countdown -> ShotCover {
                Text(shot.secondsLeft.toString(), style = MaterialTheme.typography.displayLarge, color = Brand.Mantis)
                Text(stringResource(R.string.shoot_countdown), style = MaterialTheme.typography.titleLarge, textAlign = TextAlign.Center)
                QuietButton(stringResource(R.string.cancel), onClick = { vm.cancelCountdown() }, modifier = Modifier.widthIn(max = 280.dp))
            }
            is ShotUi.Taking -> ShotCover {
                CircularProgressIndicator(Modifier.size(72.dp), color = Brand.Mantis, strokeWidth = 6.dp)
                Text(stringResource(R.string.shoot_working), style = MaterialTheme.typography.titleLarge, textAlign = TextAlign.Center)
            }
            is ShotUi.Idle -> Unit
        }
    }
}

@Composable
private fun ShotCover(content: @Composable () -> Unit) {
    Column(
        Modifier
            .fillMaxSize()
            .background(Brand.Ink.copy(alpha = 0.96f))
            // Swallows taps, so that what is underneath cannot be pressed.
            .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null, onClick = {})
            .safeDrawingPadding()
            .padding(32.dp),
        verticalArrangement = Arrangement.spacedBy(28.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        content()
    }
}
