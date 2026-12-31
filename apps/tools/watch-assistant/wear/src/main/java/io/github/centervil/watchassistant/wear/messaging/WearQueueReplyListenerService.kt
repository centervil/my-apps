package io.github.centervil.watchassistant.wear.messaging

import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.logging.WearSettings
import org.json.JSONObject

class WearQueueReplyListenerService : WearableListenerService() {
    override fun onMessageReceived(messageEvent: MessageEvent) {
        if (messageEvent.path != CompanionProtocol.PATH_QUEUE_REPLY) return
        val raw = String(messageEvent.data, Charsets.UTF_8)
        val obj = try {
            JSONObject(raw)
        } catch (_: Throwable) {
            return
        }
        val queueId = obj.optString("queue_id", "")
        val source = obj.optString("source", "")
        val reply = obj.optString("reply", "").trim()
        WearSettings(applicationContext).clearPendingQueueReply()
        EventLogger(applicationContext).log(
            AssistantEvents.QUEUE_REPLY_RECEIVED,
            meta = mapOf(
                "queueId" to queueId,
                "source" to source,
                "length" to reply.length.toString(),
                "suppressed" to "true",
            ),
        )
    }
}
