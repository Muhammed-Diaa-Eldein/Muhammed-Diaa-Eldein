package com.mantistours.field.platform

import android.content.Context
import android.content.res.Configuration
import java.util.Locale

/**
 * The app's language: the phone's, or English or Arabic chosen in Settings.
 *
 * Arabic is shown right-to-left with Western digits (0-9), which is how numbers are
 * written in Egypt, and how the camera and the office write them.
 */
object Locales {
    fun wrap(base: Context, language: String): Context {
        val system = base.resources.configuration.locales[0]
        val locale = when (language) {
            "en" -> Locale.forLanguageTag("en")
            "ar" -> Locale.forLanguageTag("ar-EG-u-nu-latn")
            else -> if (system.language == "ar") {
                Locale.forLanguageTag("ar-" + system.country.ifEmpty { "EG" } + "-u-nu-latn")
            } else {
                return base
            }
        }
        Locale.setDefault(locale)
        val config = Configuration(base.resources.configuration)
        config.setLocale(locale)
        config.setLayoutDirection(locale)
        return base.createConfigurationContext(config)
    }
}
