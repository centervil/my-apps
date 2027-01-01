package io.github.centervil.watchassistant.phone.hub

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import androidx.core.content.ContextCompat
import io.github.centervil.watchassistant.core.ActionIntentParser
import io.github.centervil.watchassistant.core.ChatOutcome
import io.github.centervil.watchassistant.core.CompanionEvents
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.core.MuseQueue
import io.github.centervil.watchassistant.core.OutboxPolicy
import io.github.centervil.watchassistant.core.QueuedReply
import io.github.centervil.watchassistant.phone.backend.HttpBackendClient
import io.github.centervil.watchassistant.phone.backend.QueueAckResult
import io.github.centervil.watchassistant.phone.backend.QueuePollResult
import io.github.centervil.watchassistant.phone.debug.DebugHooks
import io.github.centervil.watchassistant.phone.delivery.ReplyDeliveryManager
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.provision.ProvisioningManager
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

class CompanionHubService : Service() {
    private lateinit var logger: EventLogger
    private lateinit var store: CompanionHubStore
    private lateinit var settings: CompanionSettings
    private lateinit var deliveryManager: ReplyDeliveryManager
    private lateinit var decisionProcessor: DecisionQueueProcessor
    private lateinit var executor: ScheduledExecutorService

    @Volatile
    private var destroyed = false
    private val scheduleLock = Any()
    private var scheduledFuture: ScheduledFuture<*>? = null
    private var scheduledAtWallMillis: Long = Long.MAX_VALUE
    private val activeLock = Any()
    private var activeDeliveryId: String? = null

    override fun onCreate() {
        super.onCreate()
        logger = EventLogger(applicationContext)
        store = CompanionHubStore(applicationContext)
        settings = CompanionSettings(applicationContext)
        deliveryManager = ReplyDeliveryManager(applicationContext, logger)
        decisionProcessor = DecisionQueueProcessor(
            applicationContext,
            logger,
            store,
            settings,
        ) { item, reply -> deliverDecisionReply(item, reply) }
        executor = Executors.newSingleThreadScheduledExecutor()
        createOngoingChannel()
        ProvisioningManager(applicationContext, logger).ensureCode()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ensureForeground()
        scheduleTick(0L)
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        destroyed = true
        synchronized(scheduleLock) {
            scheduledFuture?.cancel(false)
            scheduledFuture = null
        }
        executor.shutdownNow()
        deliveryManager.shutdown()
        super.onDestroy()
    }

    private fun ensureForeground() {
        val notification = Notification.Builder(applicationContext, ONGOING_CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Watch Assistant")
            .setContentText("Museの返答を処理中")
            .setOngoing(true)
            .build()
        startForeground(
            ONGOING_NOTIFICATION_ID,
            notification,
            ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
        )
    }

    private fun createOngoingChannel() {
        val manager = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            ONGOING_CHANNEL_ID,
            "返答待ちの処理",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Museの返答待ち・再送処理中の通知"
        }
        manager.createNotificationChannel(channel)
    }

    private fun scheduleTick(delayMillis: Long) {
        if (destroyed) return
        synchronized(scheduleLock) {
            if (destroyed) return
            val delay = delayMillis.coerceAtLeast(0L)
            val target = System.currentTimeMillis() + delay
            val existing = scheduledFuture
            if (existing != null && !existing.isDone && scheduledAtWallMillis <= target) {
                return
            }
            existing?.cancel(false)
            scheduledAtWallMillis = target
            scheduledFuture = executor.schedule(
                {
                    synchronized(scheduleLock) { scheduledFuture = null }
                    tick()
                },
                delay,
                TimeUnit.MILLISECONDS,
            )
        }
    }

    private fun tick() {
        if (destroyed) return
        var now = System.currentTimeMillis()
        var decisionWake: Long? = null
        try {
            expireWork(now)
            decisionWake = decisionProcessor.process()
            processOutbox()
            processPolls()
            startDeliveryIfNeeded()
            processAcks()
        } catch (t: Throwable) {
            logger.log(
                "hub_tick_failed",
                meta = mapOf("error" to t.javaClass.simpleName),
            )
        }
        now = System.currentTimeMillis()
        val queue = store.loadQueue()
        val outbox = store.loadOutbox()
        val activeId = synchronized(activeLock) { activeDeliveryId }
        if (deliveryManager.isActive() || activeId != null) {
            return
        }
        val effectiveQueue = queue
        val nextWake = listOfNotNull(
            MuseQueue.nextWakeupAt(effectiveQueue),
            outbox.minOfOrNull { it.nextAttemptAtMillis },
            decisionWake,
            store.loadDecisionQueue().minOfOrNull {
                minOf(it.nextAttemptAtEpochMs, it.deadlineEpochMs + 1)
            },
        ).minOrNull()
        if (nextWake != null) {
            scheduleTick((nextWake - now).coerceAtLeast(0L))
            return
        }
        logger.log(
            CompanionEvents.HUB_IDLE,
            meta = mapOf(
                "queueCount" to queue.size.toString(),
                "outboxCount" to outbox.size.toString(),
                "decisionQueueCount" to store.loadDecisionQueue().size.toString(),
            ),
        )
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun expireWork(now: Long) {
        store.updateQueue { items ->
            val result = MuseQueue.expire(items, now)
            for (item in result.expired) {
                logger.log(
                    CompanionEvents.QUEUE_POLL_EXPIRED,
                    meta = mapOf(
                        "queueId" to item.id,
                        "source" to item.source,
                        "status" to item.status.name,
                    ),
                )
            }
            for (item in result.ackExpired) {
                logger.log(
                    CompanionEvents.QUEUE_ACK_EXPIRED,
                    meta = mapOf(
                        "queueId" to item.id,
                        "source" to item.source,
                        "ackAttempts" to item.ackAttempts.toString(),
                    ),
                )
            }
            result.remaining
        }
        store.updateOutbox { items ->
            val result = OutboxPolicy.expire(items, now)
            for (item in result.dropped) {
                logger.log(
                    CompanionEvents.OUTBOX_DROPPED,
                    meta = mapOf(
                        "requestId" to item.requestId,
                        "source" to item.source,
                        "reason" to "expired",
                    ),
                )
            }
            result.items
        }
    }

    private fun processOutbox() {
        var guard = 0
        while (guard < 10 && !destroyed) {
            guard += 1
            if (deliveryManager.isActive() || synchronized(activeLock) { activeDeliveryId != null }) {
                return
            }
            val now = System.currentTimeMillis()
            val due = store.loadOutbox().firstOrNull { it.nextAttemptAtMillis <= now } ?: return
            val client = currentClient()
            logger.log(
                CompanionEvents.CHAT_SEND,
                meta = mapOf(
                    "requestId" to due.requestId,
                    "source" to due.source,
                    "textLen" to due.text.length.toString(),
                    "retry" to (due.attempts > 0).toString(),
                    "attempt" to due.attempts.toString(),
                ),
            )
            val result = client.postChat(due.source, due.text)
            val latency = result.latencyMillis
            when (val outcome = result.outcome) {
                is ChatOutcome.SelfAnswer -> {
                    logger.log(
                        CompanionEvents.CHAT_SELF_ANSWER,
                        latencyMs = latency,
                        meta = mapOf(
                            "requestId" to due.requestId,
                            "source" to due.source,
                            "replyLen" to outcome.reply.length.toString(),
                        ),
                    )
                    store.updateOutbox { items -> OutboxPolicy.remove(items, due.requestId) }
                    deliverDirectReply(due, outcome.reply)
                }
                is ChatOutcome.Dispatched -> {
                    logger.log(
                        CompanionEvents.CHAT_DISPATCHED,
                        latencyMs = latency,
                        meta = mapOf(
                            "requestId" to due.requestId,
                            "source" to due.source,
                            "queueId" to outcome.queueId,
                            "replyLen" to outcome.reply.length.toString(),
                        ),
                    )
                    store.updateOutbox { items -> OutboxPolicy.remove(items, due.requestId) }
                    store.updateQueue { items ->
                        MuseQueue.addDispatched(items, outcome.queueId, due.source, System.currentTimeMillis())
                    }
                    logger.log(
                        CompanionEvents.QUEUE_PERSISTED,
                        meta = mapOf("queueId" to outcome.queueId, "source" to due.source),
                    )
                }
                is ChatOutcome.LocalAction -> {
                    val actionType = ActionIntentParser.toPayload(outcome.decision)?.type ?: "unknown"
                    logger.log(
                        CompanionEvents.CHAT_ACTION,
                        latencyMs = latency,
                        meta = mapOf(
                            "requestId" to due.requestId,
                            "source" to due.source,
                            "actionType" to actionType,
                            "outbox" to "true",
                        ),
                    )
                    store.updateOutbox { items -> OutboxPolicy.remove(items, due.requestId) }
                    if (due.source == CompanionProtocol.SOURCE_EARBUDS && outcome.reply.isNotBlank()) {
                        deliverDirectReply(due, outcome.reply)
                    }
                }
                is ChatOutcome.RejectedAction -> {
                    logger.log(
                        CompanionEvents.CHAT_ACTION_REJECTED,
                        latencyMs = latency,
                        meta = mapOf(
                            "requestId" to due.requestId,
                            "source" to due.source,
                            "actionType" to (outcome.rawActionType ?: ""),
                            "outbox" to "true",
                        ),
                    )
                    store.updateOutbox { items -> OutboxPolicy.remove(items, due.requestId) }
                    if (due.source == CompanionProtocol.SOURCE_EARBUDS && outcome.fallbackReply.isNotBlank()) {
                        deliverDirectReply(due, outcome.fallbackReply)
                    }
                }
                is ChatOutcome.Failure -> {
                    logger.log(
                        CompanionEvents.CHAT_FAILED,
                        latencyMs = latency,
                        meta = mapOf(
                            "requestId" to due.requestId,
                            "source" to due.source,
                            "errorCode" to outcome.errorCode,
                            "retryable" to outcome.retryable.toString(),
                        ),
                    )
                    val failNow = System.currentTimeMillis()
                    var droppedReason: String? = null
                    var scheduledAttempt = 0
                    var nextAttempt = 0L
                    store.updateOutbox { items ->
                        val failure = OutboxPolicy.onFailure(
                            items = items,
                            requestId = due.requestId,
                            errorCode = outcome.errorCode,
                            safeToRetry = outcome.retryable,
                            now = failNow,
                        )
                        droppedReason = failure.droppedReason
                        val updated = failure.items.firstOrNull { it.requestId == due.requestId }
                        if (updated != null) {
                            scheduledAttempt = updated.attempts
                            nextAttempt = updated.nextAttemptAtMillis
                        }
                        failure.items
                    }
                    if (droppedReason != null) {
                        logger.log(
                            CompanionEvents.OUTBOX_DROPPED,
                            meta = mapOf(
                                "requestId" to due.requestId,
                                "source" to due.source,
                                "reason" to droppedReason.orEmpty(),
                            ),
                        )
                    } else {
                        logger.log(
                            CompanionEvents.OUTBOX_RETRY,
                            meta = mapOf(
                                "requestId" to due.requestId,
                                "source" to due.source,
                                "attempt" to scheduledAttempt.toString(),
                                "nextAttemptInMs" to (nextAttempt - failNow).coerceAtLeast(0L).toString(),
                            ),
                        )
                    }
                }
            }
        }
    }

    private fun deliverDirectReply(due: io.github.centervil.watchassistant.core.OutboxRequest, reply: String) {
        val now = System.currentTimeMillis()
        val synthetic = QueuedReply(
            id = "direct-${due.requestId}",
            source = due.source,
            status = io.github.centervil.watchassistant.core.QueueStatus.DELIVERED,
            reply = reply,
            dispatchedAtMillis = due.createdAtMillis,
            deliveredAtMillis = now,
        )
        synchronized(activeLock) { activeDeliveryId = synthetic.id }
        deliveryManager.deliver(
            synthetic,
            forceHeadset = DebugHooks.consumeForcedHeadset(),
        ) { result ->
            logger.log(
                CompanionEvents.REPLY_DELIVERY_DONE,
                meta = mapOf(
                    "queueId" to synthetic.id,
                    "source" to synthetic.source,
                    "result" to result,
                    "direct" to "true",
                ),
            )
            synchronized(activeLock) {
                if (activeDeliveryId == synthetic.id) activeDeliveryId = null
            }
            scheduleTick(0L)
        }
    }

    private fun deliverDecisionReply(
        item: io.github.centervil.watchassistant.core.DecisionQueueItem,
        reply: String,
    ) {
        val now = System.currentTimeMillis()
        val synthetic = QueuedReply(
            id = "decision-${item.requestId}",
            source = item.source,
            status = io.github.centervil.watchassistant.core.QueueStatus.DELIVERED,
            reply = reply,
            dispatchedAtMillis = item.utteredAtEpochMs,
            deliveredAtMillis = now,
        )
        synchronized(activeLock) { activeDeliveryId = synthetic.id }
        deliveryManager.deliver(
            synthetic,
            forceHeadset = DebugHooks.consumeForcedHeadset(),
        ) { result ->
            logger.log(
                CompanionEvents.REPLY_DELIVERY_DONE,
                meta = mapOf(
                    "queueId" to synthetic.id,
                    "source" to synthetic.source,
                    "result" to result,
                    "decision" to "true",
                ),
            )
            synchronized(activeLock) {
                if (activeDeliveryId == synthetic.id) activeDeliveryId = null
            }
            scheduleTick(0L)
        }
    }

    private fun processPolls() {
        val now = System.currentTimeMillis()
        val due = MuseQueue.dueForPoll(store.loadQueue(), now)
        for (item in due) {
            if (destroyed) return
            val client = currentClient()
            val result = client.pollQueueItem(item.id)
            val pollNow = System.currentTimeMillis()
            when (result) {
                is QueuePollResult.Pending -> {
                    logger.log(
                        CompanionEvents.QUEUE_POLL,
                        meta = mapOf("queueId" to item.id, "source" to item.source, "status" to "pending"),
                    )
                    store.updateQueue { items ->
                        MuseQueue.onPollPending(items, item.id, answered = false, reply = "", now = pollNow)
                    }
                }
                is QueuePollResult.Answered -> {
                    logger.log(
                        CompanionEvents.QUEUE_POLL,
                        meta = mapOf("queueId" to item.id, "source" to item.source, "status" to "answered"),
                    )
                    logger.log(
                        CompanionEvents.QUEUE_ANSWERED,
                        meta = mapOf(
                            "queueId" to item.id,
                            "source" to (result.source ?: item.source),
                            "replyLen" to result.reply.length.toString(),
                        ),
                    )
                    store.updateQueue { items ->
                        MuseQueue.onPollPending(items, item.id, answered = true, reply = result.reply, now = pollNow)
                    }
                }
                is QueuePollResult.Failure -> {
                    logger.log(
                        CompanionEvents.QUEUE_POLL_FAILED,
                        meta = mapOf(
                            "queueId" to item.id,
                            "source" to item.source,
                            "errorCode" to result.errorCode,
                            "httpStatus" to (result.httpStatus?.toString() ?: ""),
                        ),
                    )
                    store.updateQueue { items ->
                        MuseQueue.onPollFailure(items, item.id, pollNow)
                    }
                }
            }
        }
    }

    private fun startDeliveryIfNeeded() {
        if (deliveryManager.isActive()) return
        if (synchronized(activeLock) { activeDeliveryId != null }) return
        val now = System.currentTimeMillis()
        var toDeliver: QueuedReply? = null
        store.updateQueue { items ->
            val item = MuseQueue.dueForDelivery(items).firstOrNull()
            if (item == null) {
                items
            } else {
                val marked = MuseQueue.markDelivered(items, item.id, now)
                toDeliver = marked.firstOrNull { it.id == item.id }
                marked
            }
        }
        val delivery = toDeliver ?: return
        logger.log(
            CompanionEvents.QUEUE_DELIVERED,
            meta = mapOf(
                "queueId" to delivery.id,
                "source" to delivery.source,
                "status" to "delivering",
            ),
        )
        synchronized(activeLock) { activeDeliveryId = delivery.id }
        deliveryManager.deliver(
            delivery,
            forceHeadset = DebugHooks.consumeForcedHeadset(),
        ) { result ->
            logger.log(
                CompanionEvents.REPLY_DELIVERY_DONE,
                meta = mapOf(
                    "queueId" to delivery.id,
                    "source" to delivery.source,
                    "result" to result,
                ),
            )
            synchronized(activeLock) {
                if (activeDeliveryId == delivery.id) activeDeliveryId = null
            }
            scheduleTick(0L)
        }
    }

    private fun processAcks() {
        val now = System.currentTimeMillis()
        val activeId = synchronized(activeLock) { activeDeliveryId }
        val due = MuseQueue.dueForAck(store.loadQueue(), now).filterNot { it.id == activeId }
        for (item in due) {
            if (destroyed) return
            val client = currentClient()
            when (val result = client.ackQueue(item.id)) {
                is QueueAckResult.Success -> {
                    logger.log(
                        CompanionEvents.QUEUE_ACK,
                        meta = mapOf(
                            "queueId" to item.id,
                            "source" to item.source,
                            "alreadyAcked" to result.alreadyAcked.toString(),
                        ),
                    )
                    store.updateQueue { items -> MuseQueue.onAckSuccess(items, item.id) }
                }
                is QueueAckResult.Failure -> {
                    val ackNow = System.currentTimeMillis()
                    var attempts = item.ackAttempts + 1
                    store.updateQueue { items ->
                        val updated = MuseQueue.onAckFailure(items, item.id, ackNow)
                        attempts = updated.firstOrNull { it.id == item.id }?.ackAttempts ?: attempts
                        updated
                    }
                    logger.log(
                        CompanionEvents.QUEUE_ACK_FAILED,
                        meta = mapOf(
                            "queueId" to item.id,
                            "source" to item.source,
                            "attempt" to attempts.toString(),
                            "errorCode" to result.errorCode,
                        ),
                    )
                }
            }
        }
    }

    private fun currentClient(): HttpBackendClient =
        HttpBackendClient(settings.backendUrl, settings.apiToken)

    companion object {
        private const val ONGOING_CHANNEL_ID = "companion_hub_ongoing"
        private const val ONGOING_NOTIFICATION_ID = 2000

        fun start(context: Context): Boolean {
            val appContext = context.applicationContext
            val logger = EventLogger(appContext)
            return try {
                val intent = Intent(appContext, CompanionHubService::class.java)
                ContextCompat.startForegroundService(appContext, intent)
                logger.log(CompanionEvents.HUB_START)
                true
            } catch (t: Throwable) {
                logger.log(
                    CompanionEvents.HUB_START_FAILED,
                    meta = mapOf("error" to t.javaClass.simpleName),
                )
                false
            }
        }

        fun startIfNeeded(context: Context): Boolean {
            val store = CompanionHubStore(context.applicationContext)
            if (!store.hasPendingWork()) return false
            return start(context)
        }
    }
}
