package com.mantistours.field.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.mantistours.field.state.AppViewModel
import com.mantistours.field.state.Screen
import com.mantistours.field.ui.screens.ClockCardScreen
import com.mantistours.field.ui.screens.JobScreen
import com.mantistours.field.ui.screens.JobsScreen
import com.mantistours.field.ui.screens.NewJobScreen
import com.mantistours.field.ui.screens.SettingsScreen
import com.mantistours.field.ui.screens.SignInScreen
import com.mantistours.field.ui.theme.Brand

/** Shows the screen the person is on. Back goes to the one before. */
@Composable
fun AppRoot(onLanguageChanged: () -> Unit) {
    val app: AppViewModel = viewModel()
    val stack by app.screens.collectAsStateWithLifecycle()
    val screen = stack.last()

    BackHandler(enabled = stack.size > 1) { app.back() }

    Surface(Modifier.fillMaxSize(), color = Brand.Ink, contentColor = Brand.Leaf) {
        when (screen) {
            is Screen.SignIn -> SignInScreen(app, canGoBack = stack.size > 1)
            is Screen.Jobs -> JobsScreen(app)
            is Screen.NewJob -> NewJobScreen(app)
            is Screen.Job -> JobScreen(app, screen.dir)
            is Screen.Settings -> SettingsScreen(app, onLanguageChanged)
            is Screen.ClockCard -> ClockCardScreen(app)
        }
    }
}
