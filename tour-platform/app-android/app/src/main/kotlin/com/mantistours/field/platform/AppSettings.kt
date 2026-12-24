package com.mantistours.field.platform

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.mantistours.field.core.camera.osc.OscCamera
import com.mantistours.field.core.job.MarksBase
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * What the phone remembers between runs. The password is never kept: only the sign-in
 * token the office gave, locked with a key that stays inside the phone's key store.
 */
class AppSettings(context: Context) {
    private val prefs: SharedPreferences = context.getSharedPreferences("mantis", Context.MODE_PRIVATE)
    private val box = SecretBox()

    var serverAddress: String
        get() = prefs.getString("server", "").orEmpty()
        set(value) = prefs.edit().putString("server", value).apply()

    var email: String
        get() = prefs.getString("email", "").orEmpty()
        set(value) = prefs.edit().putString("email", value).apply()

    var role: String
        get() = prefs.getString("role", "").orEmpty()
        set(value) = prefs.edit().putString("role", value).apply()

    /** Whether the token is kept after the app is closed. */
    var remember: Boolean
        get() = prefs.getBoolean("remember", true)
        set(value) = prefs.edit().putBoolean("remember", value).apply()

    // Kept in memory for this run; written to disk (locked) only when "remember" is on.
    @Volatile
    private var tokenInMemory: String? = null

    var token: String?
        get() = tokenInMemory ?: prefs.getString("token", null)?.let { box.open(it) }?.also { tokenInMemory = it }
        set(value) {
            tokenInMemory = value
            val locked = if (value != null && remember) box.lock(value) else null
            // commit(): the upload job may read this from disk right after sign-in.
            if (locked != null) prefs.edit().putString("token", locked).commit() else prefs.edit().remove("token").commit()
        }

    /** "system", "en" or "ar". */
    var language: String
        get() = prefs.getString("language", "system").orEmpty()
        set(value) {
            // commit(): the screen is rebuilt right after this and must read the new value.
            prefs.edit().putString("language", value).commit()
        }

    var countdownSeconds: Int
        get() = prefs.getInt("countdown", 5)
        set(value) = prefs.edit().putInt("countdown", value).apply()

    var hdr: Boolean
        get() = prefs.getBoolean("hdr", false)
        set(value) = prefs.edit().putBoolean("hdr", value).apply()

    var wifiOnly: Boolean
        get() = prefs.getBoolean("wifiOnly", false)
        set(value) = prefs.edit().putBoolean("wifiOnly", value).apply()

    /** Off unless the office asks for it: see docs/clocks.md. */
    var marksBase: MarksBase
        get() = try {
            MarksBase.valueOf(prefs.getString("marks", MarksBase.OFF.name).orEmpty())
        } catch (_: IllegalArgumentException) {
            MarksBase.OFF
        }
        set(value) = prefs.edit().putString("marks", value.name).apply()

    var cameraAddress: String
        get() = prefs.getString("camera", OscCamera.DEFAULT_BASE_URL).orEmpty().ifBlank { OscCamera.DEFAULT_BASE_URL }
        set(value) = prefs.edit().putString("camera", value.trim()).apply()

    var cameraWifiPrefix: String
        get() = prefs.getString("cameraWifi", "").orEmpty()
        set(value) = prefs.edit().putString("cameraWifi", value).apply()

    /** True once the person has either signed in or chosen to take photos first. */
    var welcomed: Boolean
        get() = prefs.getBoolean("welcomed", false)
        set(value) = prefs.edit().putBoolean("welcomed", value).apply()
}

/** Locks short texts with an AES key that never leaves the Android key store. */
private class SecretBox {
    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    /** Null when the phone's key store refuses: the text is then simply not kept. */
    fun lock(text: String): String? = try {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val secret = cipher.doFinal(text.toByteArray(Charsets.UTF_8))
        Base64.encodeToString(cipher.iv, Base64.NO_WRAP) + ":" + Base64.encodeToString(secret, Base64.NO_WRAP)
    } catch (_: Exception) {
        null
    }

    fun open(locked: String): String? = try {
        val parts = locked.split(":", limit = 2).map { Base64.decode(it, Base64.NO_WRAP) }
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, parts[0]))
        String(cipher.doFinal(parts[1]), Charsets.UTF_8)
    } catch (_: Exception) {
        null
    }

    private companion object {
        const val ALIAS = "mantis.office.token"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
    }
}
