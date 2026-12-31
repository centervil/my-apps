package io.github.centervil.watchassistant.wear.messaging

import android.content.Context
import com.google.android.gms.wearable.Wearable
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.AssistantRequest
import io.github.centervil.watchassistant.core.AssistantResponse
import io.github.centervil.watchassistant.core.AssistantTransport
import io.github.centervil.watchassistant.core.ErrorCodes
import io.github.centervil.watchassistant.core.TransportResult
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap

object ResponseDispatcher {
    private val pending = ConcurrentHashMap<String, (TransportResult) -> Unit>()

    fun register(requestId: String, callback: (TransportResult) -> Unit) {
        pending[requestId] = callback
    }

    fun cancel(requestId: String) {
        pending.remove(requestId)
    }

    fun dispatch(json: String) {
        val response = parseResponse(json) ?: return
        val callback = pending.remove(response.id) ?: return
        callback(TransportResult.Success(response))
    }

    private fun parseResponse(json: String): AssistantResponse? {
        return try {
            val obj = JSONObject(json)
            val id = obj.optString("id", "")
            if (id.isEmpty()) return null
            val actionObj = obj.optJSONObject("action")
            val actionType = actionObj?.let { optNullableString(it, "type") }
                ?: optNullableString(obj, "actionType")
            AssistantResponse(
                id = id,
                ok = obj.optBoolean("ok", false),
                text = optNullableString(obj, "text"),
                error = optNullableString(obj, "error"),
                errorCode = optNullableString(obj, "errorCode"),
                backendLatencyMillis = if (obj.has("backendLatencyMs") && !obj.isNull("backendLatencyMs")) {
                    obj.optLong("backendLatencyMs")
                } else {
                    null
                },
                serverTime = optNullableString(obj, "serverTime"),
                dispatched = obj.optBoolean("dispatched", false),
                queueId = optNullableString(obj, "queue_id"),
                actionType = actionType,
                actionSeconds = optIntOrNull(actionObj, "seconds"),
                actionHour = optIntOrNull(actionObj, "hour"),
                actionMinute = optIntOrNull(actionObj, "minute"),
                actionStopwatch = actionObj?.let { optNullableString(it, "command") ?: optNullableString(it, "action") },
            )
        } catch (_: Throwable) {
            null
        }
    }

    private fun optIntOrNull(obj: JSONObject?, key: String): Int? {
        if (obj == null || !obj.has(key) || obj.isNull(key)) return null
        val value = obj.opt(key)
        return when (value) {
            is Number -> value.toInt()
            is String -> value.toIntOrNull()
            else -> null
        }
    }

    private fun optNullableString(obj: JSONObject, key: String): String? {
        if (!obj.has(key) || obj.isNull(key)) return null
        return obj.optString(key, "").takeIf { it.isNotEmpty() }
    }
}

class WearDataLayerTransport(context: Context) : AssistantTransport {
    private val appContext = context.applicationContext
    private val messageClient by lazy { Wearable.getMessageClient(appContext) }
    private val nodeClient by lazy { Wearable.getNodeClient(appContext) }

    override fun send(request: AssistantRequest, callback: (TransportResult) -> Unit) {
        ResponseDispatcher.register(request.id, callback)
        val payload = JSONObject().apply {
            put("id", request.id)
            put("text", request.text)
            put("clientSentAt", request.clientSentAtMillis)
        }.toString().toByteArray(Charsets.UTF_8)

        try {
            nodeClient.connectedNodes
                .addOnSuccessListener { nodes ->
                    val preferred = nodes.filter { it.isNearby }
                    val candidates = preferred.ifEmpty { nodes }
                    val node = candidates.firstOrNull()
                    if (node == null) {
                        ResponseDispatcher.cancel(request.id)
                        callback(TransportResult.Failure(ErrorCodes.NO_PHONE, "スマホと接続されていません"))
                        return@addOnSuccessListener
                    }
                    messageClient.sendMessage(node.id, AssistantProtocol.PATH_REQUEST, payload)
                        .addOnFailureListener { error ->
                            ResponseDispatcher.cancel(request.id)
                            val reason = error.message ?: error.javaClass.simpleName
                            callback(
                                TransportResult.Failure(
                                    ErrorCodes.SEND_FAILED,
                                    "スマホへ送信できませんでした: $reason",
                                ),
                            )
                        }
                }
                .addOnFailureListener { error ->
                    ResponseDispatcher.cancel(request.id)
                    val reason = error.message ?: error.javaClass.simpleName
                    callback(
                        TransportResult.Failure(
                            ErrorCodes.NO_PHONE,
                            "スマホの接続確認に失敗しました: $reason",
                        ),
                    )
                }
        } catch (t: Throwable) {
            ResponseDispatcher.cancel(request.id)
            callback(
                TransportResult.Failure(
                    ErrorCodes.SEND_FAILED,
                    "送信処理でエラー: ${t.javaClass.simpleName}",
                ),
            )
        }
    }

    override fun cancel(requestId: String) {
        ResponseDispatcher.cancel(requestId)
    }
}
