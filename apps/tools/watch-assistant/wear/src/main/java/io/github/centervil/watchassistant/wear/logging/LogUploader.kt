package io.github.centervil.watchassistant.wear.logging

import android.content.Context
import com.google.android.gms.wearable.Wearable
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.UpdateLogForwardPolicy
import org.json.JSONObject

object LogUploader {
    /**
     * Sends only the recent `update_*` lines. The phone deduplicates
     * the resent window and re-logs new lines, so the install
     * result (status/message) is readable from the phone (#298).
     */
    fun uploadUpdateLogs(context: Context) {
        val appContext = context.applicationContext
        val logger = EventLogger(appContext)
        val updateLines = logger.readRecent(200)
            .filter { UpdateLogForwardPolicy.isUpdateLine(it) }
            .takeLast(50)
        if (updateLines.isEmpty()) return
        send(appContext, updateLines)
    }

    fun uploadRecentLogs(context: Context) {
        val appContext = context.applicationContext
        val logger = EventLogger(appContext)
        val recentLogs = logger.readRecent(50)
        if (recentLogs.isEmpty()) return
        send(appContext, recentLogs)
    }

    private fun send(appContext: Context, lines: List<String>) {
        val payload = JSONObject().apply {
            put("timestamp", System.currentTimeMillis())
            put("logs", org.json.JSONArray(lines))
        }.toString().toByteArray(Charsets.UTF_8)

        try {
            Wearable.getNodeClient(appContext).connectedNodes.addOnSuccessListener { nodes ->
                val nearby = nodes.filter { it.isNearby }
                val targetNodes = nearby.ifEmpty { nodes }
                val node = targetNodes.firstOrNull() ?: return@addOnSuccessListener
                Wearable.getMessageClient(appContext).sendMessage(node.id, AssistantProtocol.PATH_LOG_UPLOAD, payload)
            }
        } catch (_: Throwable) {
        }
    }
}
