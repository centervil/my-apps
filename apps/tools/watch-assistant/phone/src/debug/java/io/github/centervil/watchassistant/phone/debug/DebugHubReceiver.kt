package io.github.centervil.watchassistant.phone.debug

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.centervil.watchassistant.core.MuseQueue
import io.github.centervil.watchassistant.phone.delivery.ReplyDeliveryManager
import io.github.centervil.watchassistant.phone.hub.CompanionHubService
import io.github.centervil.watchassistant.phone.hub.CompanionHubStore
import io.github.centervil.watchassistant.phone.logging.EventLogger

class DebugHubReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val logger = EventLogger(context)
        when (intent.action) {
            ACTION_INJECT -> {
                val reply = intent.getStringExtra(EXTRA_REPLY)
                    ?.takeIf { it.isNotBlank() }
                    ?: "Museからのデバッグ返答です。"
                val source = intent.getStringExtra(EXTRA_SOURCE)
                    ?.takeIf { it.isNotBlank() }
                    ?: "watch"
                val forceHeadset = parseForceHeadset(intent)
                DebugHooks.setForcedHeadset(forceHeadset)
                val now = System.currentTimeMillis()
                val queueId = "debug-$now"
                val store = CompanionHubStore(context)
                store.updateQueue { items ->
                    MuseQueue.addAnswered(items, queueId, source, reply, now)
                }
                logger.log(
                    "debug_reply_injected",
                    meta = mapOf(
                        "queueId" to queueId,
                        "source" to source,
                        "replyLen" to reply.length.toString(),
                        "forceHeadset" to (forceHeadset?.toString() ?: "auto"),
                    ),
                )
                CompanionHubService.start(context)
            }
            ACTION_STOP -> {
                logger.log("debug_stop_requested")
                ReplyDeliveryManager.stopActive()
            }
        }
    }

    private fun parseForceHeadset(intent: Intent): Boolean? {
        if (!intent.hasExtra(EXTRA_FORCE_HEADSET)) return null
        val extras = intent.extras ?: return null
        @Suppress("DEPRECATION")
        val raw = extras.get(EXTRA_FORCE_HEADSET)
        return when (raw) {
            is Boolean -> raw
            is String -> when (raw.trim().lowercase()) {
                "true", "1", "headset", "yes" -> true
                "false", "0", "none", "no" -> false
                else -> null
            }
            else -> null
        }
    }

    companion object {
        const val ACTION_INJECT = "io.github.centervil.watchassistant.DEBUG_INJECT_REPLY"
        const val ACTION_STOP = "io.github.centervil.watchassistant.DEBUG_STOP_REPLY"
        const val EXTRA_REPLY = "reply"
        const val EXTRA_FORCE_HEADSET = "force_headset"
        const val EXTRA_SOURCE = "source"
    }
}
