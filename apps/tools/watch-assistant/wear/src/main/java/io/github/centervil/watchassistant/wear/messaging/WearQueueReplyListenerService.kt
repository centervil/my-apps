package io.github.centervil.watchassistant.wear.messaging

import android.content.Intent
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.wear.MainActivity
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.logging.WearSettings
import io.github.centervil.watchassistant.wear.util.Haptics
import org.json.JSONObject

object QueueReplyBridge {
    @Volatile
    private var activeListener: ((String, String) -> Unit)? = null

    fun setActiveListener(listener: ((String, String) -> Unit)?) {
        activeListener = listener
    }

    fun deliverIfActive(reply: String, queueId: String): Boolean {
        val listener = activeListener ?: return false
        listener(reply, queueId)
        return true
    }
}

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
        if (reply.isEmpty()) return
        val logger = EventLogger(applicationContext)
        logger.log(
            AssistantEvents.QUEUE_REPLY_RECEIVED,
            meta = mapOf(
                "queueId" to queueId,
                "source" to source,
                "length" to reply.length.toString(),
                "surface" to "background",
            ),
        )
        Haptics.vibrate(applicationContext, 400L)
        if (QueueReplyBridge.deliverIfActive(reply, queueId)) return
        val settings = WearSettings(applicationContext)
        settings.pendingQueueReply = reply
        settings.pendingQueueReplyId = queueId
        val launchIntent = Intent(applicationContext, MainActivity::class.java).apply {
            action = MainActivity.ACTION_QUEUE_REPLY
            addFlags(
                Intent.FLAG_ACTIVITY_NEW_TASK or
                    Intent.FLAG_ACTIVITY_CLEAR_TOP or
                    Intent.FLAG_ACTIVITY_SINGLE_TOP,
            )
            putExtra(MainActivity.EXTRA_QUEUE_REPLY, reply)
            putExtra(MainActivity.EXTRA_QUEUE_REPLY_ID, queueId)
        }
        try {
            startActivity(launchIntent)
        } catch (_: Throwable) {
        }
    }
}
