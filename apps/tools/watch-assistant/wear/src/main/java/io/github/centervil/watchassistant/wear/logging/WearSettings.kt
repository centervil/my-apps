package io.github.centervil.watchassistant.wear.logging

import android.content.Context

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

    companion object {
        const val PREFS_NAME = "assistant_settings"
        private const val KEY_LOG_TRANSCRIPTS = "log_transcripts"
        private const val KEY_LAST_UPDATE_SUCCESS = "last_update_success_ms"
        private const val KEY_LAST_UPDATE_FAILURE = "last_update_failure_ms"
        private const val KEY_UPDATE_PERMISSION_PROMPTED = "update_permission_prompted"
        private const val KEY_PENDING_QUEUE_REPLY = "pending_queue_reply"
        private const val KEY_PENDING_QUEUE_REPLY_ID = "pending_queue_reply_id"
    }
}
