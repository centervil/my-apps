package io.github.centervil.watchassistant.wear.logging

import android.content.Context
import android.os.SystemClock
import io.github.centervil.watchassistant.core.StopwatchRecovery
import io.github.centervil.watchassistant.core.StopwatchState

class WearSettings(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var logTranscripts: Boolean
        get() = prefs.getBoolean(KEY_LOG_TRANSCRIPTS, false)
        set(value) {
            prefs.edit().putBoolean(KEY_LOG_TRANSCRIPTS, value).apply()
        }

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

    var pendingQueueReply: String
        get() = prefs.getString(KEY_PENDING_QUEUE_REPLY, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_PENDING_QUEUE_REPLY, value).apply()
        }

    var pendingQueueReplyId: String
        get() = prefs.getString(KEY_PENDING_QUEUE_REPLY_ID, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_PENDING_QUEUE_REPLY_ID, value).apply()
        }

    fun clearPendingQueueReply() {
        prefs.edit()
            .remove(KEY_PENDING_QUEUE_REPLY)
            .remove(KEY_PENDING_QUEUE_REPLY_ID)
            .apply()
    }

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
        const val PREFS_NAME = "assistant_settings"
        private const val KEY_LOG_TRANSCRIPTS = "log_transcripts"
        private const val KEY_LAST_UPDATE_SUCCESS = "last_update_success_ms"
        private const val KEY_LAST_UPDATE_FAILURE = "last_update_failure_ms"
        private const val KEY_UPDATE_PERMISSION_PROMPTED = "update_permission_prompted"
        private const val KEY_PENDING_QUEUE_REPLY = "pending_queue_reply"
        private const val KEY_PENDING_QUEUE_REPLY_ID = "pending_queue_reply_id"
        private const val KEY_SW_RUNNING = "sw_running"
        private const val KEY_SW_ACCUMULATED_MS = "sw_accumulated_ms"
        private const val KEY_SW_STARTED_AT_ELAPSED_MS = "sw_started_at_elapsed_ms"
        private const val KEY_SW_BOOT_WALL_MS = "sw_boot_wall_ms"
        private const val KEY_SW_STARTED_WALL_MS = "sw_started_wall_ms"
    }
}
