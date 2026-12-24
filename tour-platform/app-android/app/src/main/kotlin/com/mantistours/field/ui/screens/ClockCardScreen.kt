package com.mantistours.field.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.LocalView
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.mantistours.field.R
import com.mantistours.field.state.AppViewModel
import com.mantistours.field.ui.parts.TopBar
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

private val TIME: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm:ss", Locale.ROOT)
private val DATE: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd  XXX", Locale.ROOT)
private val UTC: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm:ss 'UTC'", Locale.ROOT)

/**
 * The phone's clock in large digits, to be photographed with the 360 camera. In the photo
 * the office can read the phone's time and compare it with the time the camera gave the
 * file: a check of the two clocks that needs nothing but a photo.
 */
@Composable
fun ClockCardScreen(app: AppViewModel) {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) withFrameMillis { now = System.currentTimeMillis() }
    }
    val view = LocalView.current
    DisposableEffect(view) {
        view.keepScreenOn = true
        onDispose { view.keepScreenOn = false }
    }

    val instant = Instant.ofEpochMilli(now)
    val local = instant.atZone(ZoneId.systemDefault())
    Column(Modifier.fillMaxSize().background(Color.Black).safeDrawingPadding()) {
        TopBar(stringResource(R.string.settings_clock_card), onBack = { app.back() })
        Column(
            Modifier.fillMaxSize().padding(20.dp),
            verticalArrangement = Arrangement.Center,
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            // Digits always run left to right, also on an Arabic screen.
            CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr) {
                Text(
                    TIME.format(local),
                    color = Color.White,
                    fontSize = 60.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace,
                    maxLines = 1,
                    softWrap = false,
                )
                Text(
                    "." + (now % 1000 / 100),
                    color = Color.White,
                    fontSize = 44.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace,
                )
                Text(DATE.format(local), color = Color.White, fontSize = 24.sp, fontFamily = FontFamily.Monospace, modifier = Modifier.padding(top = 16.dp))
                Text(UTC.format(instant.atOffset(ZoneOffset.UTC)), color = Color.White, fontSize = 24.sp, fontFamily = FontFamily.Monospace)
            }
            Text(
                stringResource(R.string.clockcard_text),
                style = MaterialTheme.typography.bodyMedium,
                color = Color(0xFFB3C1B0),
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(top = 32.dp),
            )
        }
    }
}
