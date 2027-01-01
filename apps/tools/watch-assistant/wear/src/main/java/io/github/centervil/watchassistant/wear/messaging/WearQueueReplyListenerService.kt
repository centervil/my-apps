package io.github.centervil.watchassistant.wear.messaging

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.SystemClock
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import io.github.centervil.watchassistant.core.ActionIntentParser
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.core.RouteDecision
import io.github.centervil.watchassistant.core.StopwatchAction
import io.github.centervil.watchassistant.core.StopwatchState
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.logging.WearSettings
import io.github.centervil.watchassistant.wear.timer.TimerLauncher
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
        val settings = WearSettings(applicationContext)
        settings.clearPendingQueueReply()
        val logger = EventLogger(applicationContext)
        val actionObj = obj.optJSONObject("action")
        if (actionObj == null) {
            logger.log(
                AssistantEvents.QUEUE_REPLY_RECEIVED,
                meta = mapOf(
                    "queueId" to queueId,
                    "source" to source,
                    "length" to reply.length.toString(),
                    "suppressed" to "true",
                ),
            )
            return
        }
        // Delayed decision result: execute on the watch. Timer/alarm go
        // through the same Samsung clock path as immediate utterances.
        val decision = ActionIntentParser.parse(
            actionObj.optString("type", ""),
            if (actionObj.has("seconds")) actionObj.optInt("seconds") else null,
            if (actionObj.has("hour")) actionObj.optInt("hour") else null,
            if (actionObj.has("minute")) actionObj.optInt("minute") else null,
            actionObj.optString("command", ""),
        )
        val elapsedMillis = actionObj.optLong("elapsedMillis", 0L)
        val executed = when (decision) {
            is RouteDecision.SetTimer -> {
                TimerLauncher(applicationContext, logger).startTimer(decision.durationSeconds)
                true
            }
            is RouteDecision.SetAlarm ->
                TimerLauncher(applicationContext, logger).startAlarm(decision.hour, decision.minute)
            is RouteDecision.Stopwatch -> {
                executeStopwatch(settings, decision.action, elapsedMillis)
                true
            }
            else -> false
        }
        logger.log(
            AssistantEvents.QUEUE_REPLY_RECEIVED,
            meta = mapOf(
                "queueId" to queueId,
                "source" to source,
                "length" to reply.length.toString(),
                "delayedAction" to actionObj.optString("type", ""),
                "executed" to executed.toString(),
            ),
        )
        if (reply.isNotEmpty()) {
            notifyReply(reply)
        }
    }

    private fun executeStopwatch(
        settings: WearSettings,
        action: StopwatchAction,
        seedElapsedMillis: Long,
    ) {
        val now = SystemClock.elapsedRealtime()
        val current = settings.loadStopwatch(now)
        val next = when (action) {
            StopwatchAction.START ->
                if (seedElapsedMillis > 0L && !current.running) {
                    // Delayed start seeds elapsed in the self display; the
                    // Samsung stopwatch cannot inherit elapsed time.
                    StopwatchState(
                        running = true,
                        accumulatedMillis = seedElapsedMillis,
                        startedAtElapsedMillis = now,
                    )
                } else {
                    current.start(now)
                }
            StopwatchAction.RESUME -> current.start(now)
            StopwatchAction.STOP -> current.stop(now)
            StopwatchAction.RESET -> current.reset()
            StopwatchAction.STATUS -> current
        }
        if (action != StopwatchAction.STATUS) {
            settings.saveStopwatch(next, now)
        }
    }

    private fun notifyReply(reply: String) {
        try {
            val manager = getSystemService(NotificationManager::class.java) ?: return
            manager.createNotificationChannel(
                NotificationChannel(
                    CHANNEL_ID,
                    "判定結果",
                    NotificationManager.IMPORTANCE_DEFAULT,
                ),
            )
            val notification = Notification.Builder(applicationContext, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Watch Assistant")
                .setContentText(reply)
                .setAutoCancel(true)
                .build()
            manager.notify(NOTIFICATION_ID, notification)
        } catch (_: Throwable) {
            // Notification is best-effort; execution already happened.
        }
    }

    companion object {
        private const val CHANNEL_ID = "decision_result"
        private const val NOTIFICATION_ID = 4000
    }
}
