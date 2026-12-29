package io.github.centervil.watchassistant.phone.settings

import android.content.Context

class CompanionSettings(context: Context) {
    private val prefs = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var backendUrl: String
        get() = prefs.getString(KEY_BACKEND_URL, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_BACKEND_URL, value).apply()
        }

    var apiToken: String
        get() = prefs.getString(KEY_API_TOKEN, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_API_TOKEN, value).apply()
        }

    fun save(backendUrl: String, apiToken: String) {
        prefs.edit()
            .putString(KEY_BACKEND_URL, backendUrl)
            .putString(KEY_API_TOKEN, apiToken)
            .apply()
    }

    fun isConfigured(): Boolean = backendUrl.isNotBlank()

    companion object {
        private const val PREFS_NAME = "companion_settings"
        private const val KEY_BACKEND_URL = "backend_url"
        private const val KEY_API_TOKEN = "api_token"
    }
}
