package io.github.centervil.watchassistant.wear.logging

import android.content.Context
import com.google.android.gms.wearable.Wearable
import io.github.centervil.watchassistant.core.AssistantProtocol
import org.json.JSONObject

object LogUploader {
    fun uploadRecentLogs(context: Context) {
        val appContext = context.applicationContext
        val logger = EventLogger(appContext)
        val recentLogs = logger.readRecent(50)
        if (recentLogs.isEmpty()) return

        val payload = JSONObject().apply {
            put("timestamp", System.currentTimeMillis())
            put("logs", org.json.JSONArray(recentLogs))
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
