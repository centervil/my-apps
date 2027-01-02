package io.github.centervil.watchassistant.wear.logging

import android.content.Context
import android.util.Log
import io.github.centervil.watchassistant.core.UpdateLogForwardPolicy
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class EventLogger(context: Context) {
    private val appContext = context.applicationContext
    private val logDir = File(appContext.filesDir, "logs")
    private val logFile = File(logDir, "assistant.log")
    private val backupFile = File(logDir, "assistant.log.1")
    private val settings = WearSettings(appContext)

    var transcriptEnabled: Boolean
        get() = settings.logTranscripts
        set(value) {
            settings.logTranscripts = value
        }

    fun log(event: String, latencyMs: Long? = null, meta: Map<String, String> = emptyMap()) {
        val payload = JSONObject()
        payload.put("time", timestamp())
        payload.put("event", event)
        if (latencyMs != null && latencyMs >= 0) {
            payload.put("latencyMs", latencyMs)
        }
        val allowTranscript = transcriptEnabled
        for ((key, value) in meta) {
            if (key.lowercase() in SENSITIVE_KEYS) continue
            if (key == "text" && !allowTranscript) continue
            payload.put(key, value)
        }
        val line = payload.toString()
        Log.d(TAG, line)
        synchronized(LOCK) {
            try {
                if (!logDir.exists()) logDir.mkdirs()
                if (logFile.exists() && logFile.length() > MAX_BYTES) {
                    if (backupFile.exists()) backupFile.delete()
                    logFile.renameTo(backupFile)
                }
                logFile.appendText(line + "\n", Charsets.UTF_8)
            } catch (t: Throwable) {
                Log.w(TAG, "failed to write event log", t)
            }
        }
        try {
            // Update events are forwarded as they happen so the
            // install failure reason is observable from the phone
            // instead of only in this watch-local log (#298).
            if (UpdateLogForwardPolicy.isUpdateEvent(event)) {
                LogUploader.uploadUpdateLogs(appContext)
            } else if (UpdateLogForwardPolicy.shouldUpload(event)) {
                LogUploader.uploadRecentLogs(appContext)
            }
        } catch (_: Throwable) {
        }
    }

    fun readRecent(maxLines: Int = 200): List<String> {
        synchronized(LOCK) {
            val lines = mutableListOf<String>()
            try {
                if (backupFile.exists()) lines += backupFile.readLines(Charsets.UTF_8)
                if (logFile.exists()) lines += logFile.readLines(Charsets.UTF_8)
            } catch (t: Throwable) {
                Log.w(TAG, "failed to read event log", t)
            }
            return if (lines.size > maxLines) lines.takeLast(maxLines) else lines
        }
    }

    private fun timestamp(): String =
        SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSXXX", Locale.US).format(Date())

    companion object {
        private const val TAG = "WatchAssistantLog"
        private const val MAX_BYTES = 256L * 1024L
        private val LOCK = Any()
        private val SENSITIVE_KEYS = setOf(
            "code",
            "provisioning_code",
            "backend_url",
            "url",
            "api_token",
            "token",
        )
    }
}
