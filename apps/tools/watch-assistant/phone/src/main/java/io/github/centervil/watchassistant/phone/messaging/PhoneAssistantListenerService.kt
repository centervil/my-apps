package io.github.centervil.watchassistant.phone.messaging

import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.BackendResult
import io.github.centervil.watchassistant.core.ErrorCodes
import io.github.centervil.watchassistant.phone.backend.HttpBackendClient
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.provision.ProvisioningManager
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import io.github.centervil.watchassistant.phone.update.UpdateManager
import org.json.JSONObject
import java.util.concurrent.Executors

class PhoneAssistantListenerService : WearableListenerService() {
    private val executor = Executors.newSingleThreadExecutor()
    private lateinit var updateManager: UpdateManager

    override fun onCreate() {
        super.onCreate()
        val logger = EventLogger(applicationContext)
        ProvisioningManager(applicationContext, logger).ensureCode()
        updateManager = UpdateManager(applicationContext, logger)
        updateManager.checkOnLaunch(trigger = "service")
    }

    override fun onMessageReceived(messageEvent: MessageEvent) {
        if (messageEvent.path == AssistantProtocol.PATH_LOG_UPLOAD) {
            handleLogUpload(messageEvent.data)
            return
        }
        if (messageEvent.path != AssistantProtocol.PATH_REQUEST) return
        val raw = String(messageEvent.data, Charsets.UTF_8)
        val request = try {
            JSONObject(raw)
        } catch (_: Throwable) {
            return
        }
        val id = request.optString("id", "")
        val text = request.optString("text", "")
        if (id.isEmpty() || text.isEmpty()) return
        val sourceNodeId = messageEvent.sourceNodeId
        executor.execute {
            val result = handleRequest(id, text)
            val response = JSONObject().apply {
                put("id", id)
                put("ok", result.ok)
                if (result.text != null) put("text", result.text)
                if (result.error != null) put("error", result.error)
                if (result.errorCode != null) put("errorCode", result.errorCode)
                put("backendLatencyMs", result.latencyMillis)
                if (result.serverTime != null) put("serverTime", result.serverTime)
            }.toString().toByteArray(Charsets.UTF_8)
            try {
                Wearable.getMessageClient(applicationContext)
                    .sendMessage(sourceNodeId, AssistantProtocol.PATH_RESPONSE, response)
            } catch (_: Throwable) {
            }
        }
    }

    override fun onDestroy() {
        updateManager.shutdown()
        executor.shutdown()
        super.onDestroy()
    }

    private fun handleLogUpload(data: ByteArray) {
        executor.execute {
            try {
                val raw = String(data, Charsets.UTF_8)
                val obj = JSONObject(raw)
                val logsDir = java.io.File(applicationContext.filesDir, "watch_logs")
                if (!logsDir.exists()) logsDir.mkdirs()
                val logFile = java.io.File(logsDir, "received_watch.log")
                logFile.appendText("--- Upload at ${obj.optLong("timestamp")} ---\n", Charsets.UTF_8)
                val arr = obj.optJSONArray("logs")
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        logFile.appendText(arr.getString(i) + "\n", Charsets.UTF_8)
                    }
                }
            } catch (_: Throwable) {
            }
        }
    }

    private fun handleRequest(id: String, text: String): BackendResult {
        val settings = CompanionSettings(applicationContext)
        if (!settings.isConfigured()) {
            return BackendResult(
                ok = false,
                text = null,
                error = "スマホ側のバックエンドURLが未設定です",
                errorCode = ErrorCodes.NOT_CONFIGURED,
                latencyMillis = 0L,
                serverTime = null,
            )
        }
        return HttpBackendClient(settings.backendUrl, settings.apiToken).postText(id, text)
    }
}
