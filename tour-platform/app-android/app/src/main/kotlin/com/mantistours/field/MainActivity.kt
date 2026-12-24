package com.mantistours.field

import android.content.Context
import android.graphics.Color
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import com.mantistours.field.platform.AppSettings
import com.mantistours.field.platform.Locales
import com.mantistours.field.ui.AppRoot
import com.mantistours.field.ui.theme.MantisTheme

class MainActivity : ComponentActivity() {
    override fun attachBaseContext(newBase: Context) {
        // The language chosen in Settings (or the phone's), with right-to-left layout for Arabic.
        super.attachBaseContext(Locales.wrap(newBase, AppSettings(newBase).language))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        // The app is dark whatever the phone's own theme: keep the status bar icons light.
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        super.onCreate(savedInstanceState)
        setContent {
            MantisTheme {
                AppRoot(onLanguageChanged = { recreate() })
            }
        }
    }
}
