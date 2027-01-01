package io.github.centervil.watchassistant.phone.hub

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.os.SystemClock
import android.provider.AlarmClock
import com.google.android.gms.wearable.Wearable
import io.github.centervil.watchassistant.core.ActionIntentParser
import io.github.centervil.watchassistant.core.ChatOutcome
import io.github.centervil.watchassistant.core.CompanionEvents
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.core.DecisionProcessedResult
import io.github.centervil.watchassistant.core.DecisionQueueItem
import io.github.centervil.watchassistant.core.DecisionQueuePolicy
import io.github.centervil.watchassistant.core.DecisionResultAction
import io.github.centervil.watchassistant.core.MuseQueue
import io.github.centervil.watchassistant.core.OutboxPolicy
import io.github.centervil.watchassistant.core.OutboxRequest
import io.github.centervil.watchassistant.core.RouteDecision
import io.github.centervil.watchassistant.core.StopwatchAction
import io.github.centervil.watchassistant.core.LocalInfoFormatter
import io.github.centervil.watchassistant.core.StopwatchFormatter
import io.github.centervil.watchassistant.core.StopwatchState
import io.github.centervil.watchassistant.core.TailnetControlProtocol
import io.github.centervil.watchassistant.phone.backend.DecisionClient
import io.github.centervil.watchassistant.phone.backend.HttpBackendClient
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import org.json.JSONObject
import java.util.Calendar

/**
 * Stage-3 processing inside the hub tick: temporary tailnet activation
 * request, decision-service calls with retry to the 10-minute deadline,
 * then execute / dispatch / record. Nothing reaches /api/chat before a
 * decision completes. No Activity is started in the foreground; timer and
 * alarm use EXTRA_SKIP_UI, and expiry/record paths only notify.
 */
class DecisionQueueProcessor(
    context: Context,
    private val logger: EventLogger,
    private val store: CompanionHubStore,
    private val settings: CompanionSettings,
    private val deliverEarbudsReply: (DecisionQueueItem, String) -> Unit,
) {
    private val appContext = context.applicationContext
    private var tailnetRequested = false

    /** Returns next wakeup time for decision work, or null when idle. */
    fun process(): Long? {
        val now = System.currentTimeMillis()
        expire(now)
        var items = store.loadDecisionQueue()
        if (items.isEmpty()) {
            if (tailnetRequested) {
                tailnetRequested = false
                sendTailnetBroadcast(TailnetControlProtocol.ACTION_TAILNET_RESTORE_REQUEST)
                logger.log(CompanionEvents.TAILNET_RESTORE_REQUESTED)
            }
            return null
        }
        if (!tailnetRequested) {
            tailnetRequested = true
            sendTailnetBroadcast(TailnetControlProtocol.ACTION_TAILNET_ON_REQUEST)
            logger.log(
                CompanionEvents.TAILNET_ON_REQUESTED,
                meta = mapOf("queueCount" to items.size.toString()),
            )
        }
        for (item in DecisionQueuePolicy.due(items, now)) {
            processItem(item)
        }
        items = store.loadDecisionQueue()
        if (items.isEmpty()) {
            // Loop back through the empty branch on the next tick to restore.
            return System.currentTimeMillis()
        }
        return items.minOf { minOf(it.nextAttemptAtEpochMs, it.deadlineEpochMs + 1) }
    }

    private fun expire(now: Long) {
        val expired = DecisionQueuePolicy.expired(store.loadDecisionQueue(), now)
        for (item in expired) {
            store.updateDecisionQueue { DecisionQueuePolicy.remove(it, item.requestId) }
            logger.log(
                CompanionEvents.DECISION_EXPIRED,
                meta = mapOf(
                    "requestId" to item.requestId,
                    "source" to item.source,
                    "textLen" to item.text.length.toString(),
                    "attempts" to item.attempts.toString(),
                ),
            )
            notifyRecorded(item, "判定の期限（10分）を過ぎたため記録しました")
        }
    }

    private fun processItem(item: DecisionQueueItem) {
        val call = DecisionClient(settings.decisionBaseUrl, settings.decisionToken).decide(item.text)
        val now = System.currentTimeMillis()
        val result = DecisionQueuePolicy.processDecisionOutcome(
            responseCode = call.responseCode,
            response = call.response,
            item = item,
            nowEpochMs = now,
        )
        logger.log(
            CompanionEvents.DECISION_RESULT,
            latencyMs = call.latencyMillis,
            meta = mapOf(
                "requestId" to item.requestId,
                "source" to item.source,
                "httpStatus" to call.responseCode.toString(),
                "choice" to (call.response?.choice ?: ""),
                "action" to result.action.name.lowercase(),
                "reason" to (result.reason ?: ""),
                "attempt" to item.attempts.toString(),
            ),
        )
        when (result.action) {
            DecisionResultAction.RETRY -> {
                store.updateDecisionQueue {
                    DecisionQueuePolicy.onRetry(it, item.requestId, now)
                }
                logger.log(
                    CompanionEvents.DECISION_RETRY,
                    meta = mapOf(
                        "requestId" to item.requestId,
                        "reason" to (result.reason ?: ""),
                    ),
                )
                // Re-ask Tasker on each retry: the first broadcast may have
                // raced Tasker startup; its wasOn check makes repeats safe.
                sendTailnetBroadcast(TailnetControlProtocol.ACTION_TAILNET_ON_REQUEST)
            }
            DecisionResultAction.EXPIRED_OR_FAILED -> {
                store.updateDecisionQueue { DecisionQueuePolicy.remove(it, item.requestId) }
                logger.log(
                    CompanionEvents.DECISION_EXPIRED,
                    meta = mapOf(
                        "requestId" to item.requestId,
                        "reason" to (result.reason ?: ""),
                    ),
                )
                notifyRecorded(item, "判定の期限（10分）を過ぎたため記録しました")
            }
            DecisionResultAction.RECORD_ONLY -> {
                store.updateDecisionQueue { DecisionQueuePolicy.remove(it, item.requestId) }
                logger.log(
                    CompanionEvents.DECISION_RECORDED,
                    meta = mapOf(
                        "requestId" to item.requestId,
                        "source" to item.source,
                        "reason" to (result.reason ?: ""),
                        "textLen" to item.text.length.toString(),
                    ),
                )
                notifyRecorded(item, "判定結果を実行せず記録しました")
            }
            DecisionResultAction.EXECUTE_ACTION -> {
                store.updateDecisionQueue { DecisionQueuePolicy.remove(it, item.requestId) }
                val decision = result.routeDecision ?: return
                execute(item, decision, result)
            }
            DecisionResultAction.DISPATCH_MUSE -> {
                store.updateDecisionQueue { DecisionQueuePolicy.remove(it, item.requestId) }
                dispatch(item)
            }
        }
    }

    private fun execute(
        item: DecisionQueueItem,
        decision: RouteDecision,
        result: DecisionProcessedResult,
    ) {
        if (item.source == CompanionProtocol.SOURCE_WATCH) {
            sendWatchAction(item, decision, result.stopwatchElapsedMillis)
            return
        }
        val reply = executeOnPhone(decision, result.stopwatchElapsedMillis)
        if (reply != null) {
            deliverEarbudsReply(item, reply)
        }
    }

    private fun executeOnPhone(decision: RouteDecision, stopwatchElapsedMillis: Long): String? =
        when (decision) {
            is RouteDecision.SetTimer -> {
                val ok = launchClockIntent(
                    Intent(AlarmClock.ACTION_SET_TIMER).apply {
                        putExtra(AlarmClock.EXTRA_LENGTH, decision.durationSeconds)
                        putExtra(AlarmClock.EXTRA_SKIP_UI, true)
                        putExtra(AlarmClock.EXTRA_MESSAGE, "タイマー")
                    },
                )
                if (ok) decision.confirmation else "タイマーを設定できませんでした"
            }
            is RouteDecision.SetAlarm -> {
                val ok = launchClockIntent(
                    Intent(AlarmClock.ACTION_SET_ALARM).apply {
                        putExtra(AlarmClock.EXTRA_HOUR, decision.hour)
                        putExtra(AlarmClock.EXTRA_MINUTES, decision.minute)
                        putExtra(AlarmClock.EXTRA_SKIP_UI, true)
                        putExtra(AlarmClock.EXTRA_MESSAGE, "アラーム")
                    },
                )
                if (ok) decision.confirmation else "アラームを設定できませんでした"
            }
            is RouteDecision.Stopwatch -> executeStopwatch(decision.action, stopwatchElapsedMillis)
            RouteDecision.QueryTime -> {
                val cal = Calendar.getInstance()
                LocalInfoFormatter.formatTime(
                    cal.get(Calendar.HOUR_OF_DAY),
                    cal.get(Calendar.MINUTE),
                )
            }
            RouteDecision.QueryDate -> {
                val cal = Calendar.getInstance()
                LocalInfoFormatter.formatDate(
                    cal.get(Calendar.MONTH) + 1,
                    cal.get(Calendar.DAY_OF_MONTH),
                    cal.get(Calendar.DAY_OF_WEEK),
                )
            }
            RouteDecision.QueryBattery -> batteryReply()
            RouteDecision.OpenFlashlight -> "スマホの画面ライトは対象外です"
            else -> null
        }

    private fun launchClockIntent(intent: Intent): Boolean = try {
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        appContext.startActivity(intent)
        true
    } catch (t: Throwable) {
        logger.log(
            CompanionEvents.DECISION_RECORDED,
            meta = mapOf("reason" to "clock_launch_failed", "error" to t.javaClass.simpleName),
        )
        false
    }

    private fun executeStopwatch(action: StopwatchAction, seedElapsedMillis: Long): String {
        val now = SystemClock.elapsedRealtime()
        val current = settings.loadStopwatch(now)
        val next = when (action) {
            StopwatchAction.START ->
                if (seedElapsedMillis > 0L && !current.running) {
                    // Delayed start: self display seeded with elapsed time,
                    // since the Samsung stopwatch cannot inherit it.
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
        val elapsed = next.elapsedMillis(now)
        return when (action) {
            StopwatchAction.START, StopwatchAction.RESUME ->
                "ストップウォッチを開始（経過 ${StopwatchFormatter.formatSpokenDuration(elapsed)}）"
            StopwatchAction.STOP -> "${StopwatchFormatter.formatSpokenDuration(elapsed)}で停止"
            StopwatchAction.RESET -> "ストップウォッチをリセット"
            StopwatchAction.STATUS -> "経過は${StopwatchFormatter.formatSpokenDuration(elapsed)}です"
        }
    }

    private fun batteryReply(): String {
        val manager = appContext.getSystemService(android.os.BatteryManager::class.java)
        val level = manager?.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
        val charging = manager?.isCharging == true
        return LocalInfoFormatter.formatBattery(level, charging)
    }

    private fun sendWatchAction(
        item: DecisionQueueItem,
        decision: RouteDecision,
        stopwatchElapsedMillis: Long,
    ) {
        val payload = ActionIntentParser.toPayload(decision)
        val reply = when (decision) {
            is RouteDecision.SetTimer -> decision.confirmation
            is RouteDecision.SetAlarm -> decision.confirmation
            else -> ""
        }
        val body = JSONObject().apply {
            put("queue_id", item.requestId)
            put("source", item.source)
            put("reply", reply)
            if (payload != null) {
                put(
                    "action",
                    JSONObject().apply {
                        put("type", payload.type)
                        payload.seconds?.let { put("seconds", it) }
                        payload.hour?.let { put("hour", it) }
                        payload.minute?.let { put("minute", it) }
                        payload.command?.let { put("command", it) }
                        if (stopwatchElapsedMillis > 0L) {
                            put("elapsedMillis", stopwatchElapsedMillis)
                        }
                    },
                )
            }
        }.toString().toByteArray(Charsets.UTF_8)
        try {
            Wearable.getNodeClient(appContext).connectedNodes.addOnCompleteListener { task ->
                val nodes = if (task.isSuccessful) task.result else emptyList()
                val node = nodes.firstOrNull()
                if (node == null) {
                    logger.log(
                        CompanionEvents.DECISION_RECORDED,
                        meta = mapOf("requestId" to item.requestId, "reason" to "watch_not_connected"),
                    )
                    notifyRecorded(item, "ウォッチへ実行指示を送れなかったため記録しました")
                    return@addOnCompleteListener
                }
                Wearable.getMessageClient(appContext)
                    .sendMessage(node.id, CompanionProtocol.PATH_QUEUE_REPLY, body)
                    .addOnCompleteListener { sendTask ->
                        logger.log(
                            CompanionEvents.DECISION_RESULT,
                            meta = mapOf(
                                "requestId" to item.requestId,
                                "watchActionSent" to sendTask.isSuccessful.toString(),
                            ),
                        )
                    }
            }
        } catch (t: Throwable) {
            logger.log(
                CompanionEvents.DECISION_RECORDED,
                meta = mapOf(
                    "requestId" to item.requestId,
                    "reason" to "watch_send_failed",
                    "error" to t.javaClass.simpleName,
                ),
            )
        }
    }

    private fun dispatch(item: DecisionQueueItem) {
        val result = HttpBackendClient(settings.backendUrl, settings.apiToken)
            .postChat(item.source, item.text)
        val now = System.currentTimeMillis()
        when (val outcome = result.outcome) {
            is ChatOutcome.SelfAnswer -> {
                logger.log(
                    CompanionEvents.CHAT_SELF_ANSWER,
                    latencyMs = result.latencyMillis,
                    meta = mapOf("requestId" to item.requestId, "source" to item.source),
                )
                if (item.source == CompanionProtocol.SOURCE_EARBUDS) {
                    deliverEarbudsReply(item, outcome.reply)
                }
            }
            is ChatOutcome.Dispatched -> {
                logger.log(
                    CompanionEvents.CHAT_DISPATCHED,
                    latencyMs = result.latencyMillis,
                    meta = mapOf(
                        "requestId" to item.requestId,
                        "source" to item.source,
                        "queueId" to outcome.queueId,
                    ),
                )
                store.updateQueue { items ->
                    MuseQueue.addDispatched(items, outcome.queueId, item.source, now)
                }
            }
            is ChatOutcome.LocalAction -> {
                logger.log(
                    CompanionEvents.CHAT_ACTION,
                    latencyMs = result.latencyMillis,
                    meta = mapOf("requestId" to item.requestId, "source" to item.source),
                )
                execute(item, outcome.decision, DecisionProcessedResult(DecisionResultAction.EXECUTE_ACTION))
            }
            is ChatOutcome.RejectedAction -> {
                logger.log(
                    CompanionEvents.CHAT_ACTION_REJECTED,
                    latencyMs = result.latencyMillis,
                    meta = mapOf("requestId" to item.requestId, "source" to item.source),
                )
                if (item.source == CompanionProtocol.SOURCE_EARBUDS &&
                    outcome.fallbackReply.isNotBlank()
                ) {
                    deliverEarbudsReply(item, outcome.fallbackReply)
                }
            }
            is ChatOutcome.Failure -> {
                logger.log(
                    CompanionEvents.CHAT_FAILED,
                    latencyMs = result.latencyMillis,
                    meta = mapOf(
                        "requestId" to item.requestId,
                        "source" to item.source,
                        "errorCode" to outcome.errorCode,
                        "retryable" to outcome.retryable.toString(),
                    ),
                )
                if (outcome.retryable) {
                    store.updateOutbox { items ->
                        OutboxPolicy.enqueue(
                            items = items,
                            request = OutboxRequest(
                                requestId = item.requestId,
                                source = item.source,
                                text = item.text,
                                createdAtMillis = now,
                                nextAttemptAtMillis = now,
                            ),
                            now = now,
                        ).items
                    }
                } else {
                    notifyRecorded(item, "投げ込みに失敗したため記録しました")
                }
            }
        }
    }

    private fun sendTailnetBroadcast(action: String) {
        try {
            appContext.sendBroadcast(Intent(action).setPackage(TASKER_PACKAGE))
        } catch (t: Throwable) {
            logger.log(
                CompanionEvents.DECISION_RECORDED,
                meta = mapOf("reason" to "tailnet_broadcast_failed", "error" to t.javaClass.simpleName),
            )
        }
    }

    private fun notifyRecorded(item: DecisionQueueItem, message: String) {
        try {
            val manager = appContext.getSystemService(NotificationManager::class.java) ?: return
            manager.createNotificationChannel(
                NotificationChannel(
                    RECORD_CHANNEL_ID,
                    "判定できなかった発話の記録",
                    NotificationManager.IMPORTANCE_DEFAULT,
                ).apply {
                    description = "判定待ちが期限超過・実行不可で記録されたときの通知"
                },
            )
            val notification = Notification.Builder(appContext, RECORD_CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Watch Assistant")
                .setContentText("$message（${item.text.length}文字）")
                .setAutoCancel(true)
                .build()
            manager.notify(RECORD_NOTIFICATION_ID_BASE + (item.requestId.hashCode() and 0x3FF), notification)
        } catch (t: Throwable) {
            logger.log(
                CompanionEvents.DECISION_RECORDED,
                meta = mapOf("reason" to "notify_failed", "error" to t.javaClass.simpleName),
            )
        }
    }

    companion object {
        private const val TASKER_PACKAGE = "net.dinglisch.android.taskerm"
        private const val RECORD_CHANNEL_ID = "decision_record"
        private const val RECORD_NOTIFICATION_ID_BASE = 3000
    }
}
