package io.github.centervil.watchassistant.wear.logging

import android.content.Context

class WearSettings(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var logTranscripts: Boolean
        get() = prefs.getBoolean(KEY_LOG_TRANSCRIPTS, false)
        set(value) {
            prefs.edit().putBoolean(KEY_LOG_TRANSCRIPTS, value).apply()
        }

    var lastUpdateCheckMillis: Long
        get() = prefs.getLong(KEY_LAST_UPDATE_CHECK, 0L)
        set(value) {
            prefs.edit().putLong(KEY_LAST_UPDATE_CHECK, value).apply()
        }

    companion object {
        const val PREFS_NAME = "assistant_settings"
        private const val KEY_LOG_TRANSCRIPTS = "log_transcripts"
        private const val KEY_LAST_UPDATE_CHECK = "last_update_check_ms"
    }
}
