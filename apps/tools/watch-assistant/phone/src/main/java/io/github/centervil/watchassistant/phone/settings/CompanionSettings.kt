package io.github.centervil.watchassistant.phone.settings

import android.content.Context
import android.os.SystemClock
import io.github.centervil.watchassistant.core.BackendEndpoint
import io.github.centervil.watchassistant.core.ProvisioningPolicy
import io.github.centervil.watchassistant.core.StopwatchRecovery
import io.github.centervil.watchassistant.core.StopwatchState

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

    var decisionBaseUrl: String
        get() = prefs.getString(KEY_DECISION_URL, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_DECISION_URL, value).apply()
        }

    var decisionToken: String
        get() = prefs.getString(KEY_DECISION_TOKEN, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_DECISION_TOKEN, value).apply()
        }

    fun saveDecision(decisionBaseUrl: String, decisionToken: String) {
        prefs.edit()
            .putString(KEY_DECISION_URL, decisionBaseUrl)
            .putString(KEY_DECISION_TOKEN, decisionToken)
            .apply()
    }

    fun isDecisionConfigured(): Boolean =
        ProvisioningPolicy.isDecisionConfigured(decisionBaseUrl, decisionToken)

    var lastUpdateSuccessMillis: Long
        get() = prefs.getLong(KEY_LAST_UPDATE_SUCCESS, 0L)
        set(value) {
            prefs.edit().putLong(KEY_LAST_UPDATE_SUCCESS, value).apply()
        }

    var lastUpdateFailureMillis: Long
        get() = prefs.getLong(KEY_LAST_UPDATE_FAILURE, 0L)
        set(value) {
            prefs.edit().putLong(KEY_LAST_UPDATE_FAILURE, value).apply()
        }

    var updatePermissionPrompted: Boolean
        get() = prefs.getBoolean(KEY_UPDATE_PERMISSION_PROMPTED, false)
        set(value) {
            prefs.edit().putBoolean(KEY_UPDATE_PERMISSION_PROMPTED, value).apply()
        }

    var lastWearVersionName: String
        get() = prefs.getString(KEY_LAST_WEAR_VERSION_NAME, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_LAST_WEAR_VERSION_NAME, value).apply()
        }

    var lastWearVersionCode: Long
        get() = prefs.getLong(KEY_LAST_WEAR_VERSION_CODE, 0L)
        set(value) {
            prefs.edit().putLong(KEY_LAST_WEAR_VERSION_CODE, value).apply()
        }

    var updateStatus: String
        get() = prefs.getString(KEY_UPDATE_STATUS, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_UPDATE_STATUS, value).apply()
        }

    var provisioningCode: String?
        get() = prefs.getString(KEY_PROVISIONING_CODE, null)
        set(value) {
            prefs.edit().putString(KEY_PROVISIONING_CODE, value).apply()
        }

    var provisioningIssuedAtMillis: Long
        get() = prefs.getLong(KEY_PROVISIONING_ISSUED_AT, 0L)
        set(value) {
            prefs.edit().putLong(KEY_PROVISIONING_ISSUED_AT, value).apply()
        }

    var provisioningFailedAttempts: Int
        get() = prefs.getInt(KEY_PROVISIONING_FAILED_ATTEMPTS, 0)
        set(value) {
            prefs.edit().putInt(KEY_PROVISIONING_FAILED_ATTEMPTS, value).apply()
        }

    var provisioningLocked: Boolean
        get() = prefs.getBoolean(KEY_PROVISIONING_LOCKED, false)
        set(value) {
            prefs.edit().putBoolean(KEY_PROVISIONING_LOCKED, value).apply()
        }

    fun save(backendUrl: String, apiToken: String) {
        prefs.edit()
            .putString(KEY_BACKEND_URL, backendUrl)
            .putString(KEY_API_TOKEN, apiToken)
            .apply()
    }

    fun saveProvisioningState(
        code: String?,
        issuedAtMillis: Long,
        failedAttempts: Int,
        locked: Boolean,
    ) {
        prefs.edit()
            .putString(KEY_PROVISIONING_CODE, code)
            .putLong(KEY_PROVISIONING_ISSUED_AT, issuedAtMillis)
            .putInt(KEY_PROVISIONING_FAILED_ATTEMPTS, failedAttempts)
            .putBoolean(KEY_PROVISIONING_LOCKED, locked)
            .apply()
    }

    fun normalizedBackendUrl(): String = BackendEndpoint.normalizeBaseUrl(backendUrl).orEmpty()

    fun isConfigured(): Boolean = ProvisioningPolicy.isConfigured(backendUrl)

    fun loadStopwatch(
        nowElapsedMillis: Long = SystemClock.elapsedRealtime(),
        nowWallMillis: Long = System.currentTimeMillis(),
    ): StopwatchState {
        val (state, recovered) = StopwatchRecovery.loadOrRecover(
            running = prefs.getBoolean(KEY_SW_RUNNING, false),
            accumulatedMillis = prefs.getLong(KEY_SW_ACCUMULATED_MS, 0L),
            startedAtElapsedMillis = prefs.getLong(KEY_SW_STARTED_AT_ELAPSED_MS, 0L),
            savedBootWallMillis = prefs.getLong(KEY_SW_BOOT_WALL_MS, 0L),
            savedStartedWallMillis = prefs.getLong(KEY_SW_STARTED_WALL_MS, 0L),
            nowElapsedMillis = nowElapsedMillis,
            nowWallMillis = nowWallMillis,
        )
        if (recovered) {
            saveStopwatch(state, nowElapsedMillis, nowWallMillis)
        }
        return state
    }

    fun saveStopwatch(
        state: StopwatchState,
        nowElapsedMillis: Long = SystemClock.elapsedRealtime(),
        nowWallMillis: Long = System.currentTimeMillis(),
    ) {
        val bootWallMs = nowWallMillis - nowElapsedMillis
        val startedWallMs = if (state.running) {
            nowWallMillis - (nowElapsedMillis - state.startedAtElapsedMillis).coerceAtLeast(0L)
        } else {
            0L
        }
        prefs.edit()
            .putBoolean(KEY_SW_RUNNING, state.running)
            .putLong(KEY_SW_ACCUMULATED_MS, state.accumulatedMillis.coerceAtLeast(0L))
            .putLong(KEY_SW_STARTED_AT_ELAPSED_MS, state.startedAtElapsedMillis)
            .putLong(KEY_SW_BOOT_WALL_MS, bootWallMs)
            .putLong(KEY_SW_STARTED_WALL_MS, startedWallMs)
            .apply()
    }

    companion object {
        private const val PREFS_NAME = "companion_settings"
        private const val KEY_BACKEND_URL = "backend_url"
        private const val KEY_API_TOKEN = "api_token"
        private const val KEY_DECISION_URL = "decision_url"
        private const val KEY_DECISION_TOKEN = "decision_token"
        private const val KEY_LAST_UPDATE_SUCCESS = "last_update_success_ms"
        private const val KEY_LAST_UPDATE_FAILURE = "last_update_failure_ms"
        private const val KEY_UPDATE_PERMISSION_PROMPTED = "update_permission_prompted"
        private const val KEY_UPDATE_STATUS = "update_status"
        private const val KEY_LAST_WEAR_VERSION_NAME = "last_wear_version_name"
        private const val KEY_LAST_WEAR_VERSION_CODE = "last_wear_version_code"
        private const val KEY_PROVISIONING_CODE = "provisioning_code"
        private const val KEY_PROVISIONING_ISSUED_AT = "provisioning_issued_at_ms"
        private const val KEY_PROVISIONING_FAILED_ATTEMPTS = "provisioning_failed_attempts"
        private const val KEY_PROVISIONING_LOCKED = "provisioning_locked"
        private const val KEY_SW_RUNNING = "sw_running"
        private const val KEY_SW_ACCUMULATED_MS = "sw_accumulated_ms"
        private const val KEY_SW_STARTED_AT_ELAPSED_MS = "sw_started_at_elapsed_ms"
        private const val KEY_SW_BOOT_WALL_MS = "sw_boot_wall_ms"
        private const val KEY_SW_STARTED_WALL_MS = "sw_started_wall_ms"
    }
}
