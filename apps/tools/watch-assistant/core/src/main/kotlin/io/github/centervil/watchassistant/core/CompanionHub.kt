package io.github.centervil.watchassistant.core

import java.util.Base64

object CompanionProtocol {
    const val PATH_CHAT = "/api/chat"
    const val PATH_QUEUE_ITEM = "/api/muse-queue/item"
    const val PATH_QUEUE_ACK = "/api/muse-queue/ack"
    const val PATH_CLASSIFIER_AUDIT = "/api/classifier-audit/records"
    const val PATH_VERSION_REPORT_API = "/api/watch-assistant/version"
    const val PATH_QUEUE_REPLY = "/assistant/queue_reply"
    const val SOURCE_WATCH = "watch"
    const val SOURCE_EARBUDS = "earbuds"

    const val HTTP_CONNECT_TIMEOUT_MILLIS = 1_500
    const val HTTP_READ_TIMEOUT_MILLIS = 4_000
    const val WATCH_RESPONSE_TIMEOUT_MILLIS = 7_000L

    const val POLL_INITIAL_INTERVAL_MILLIS = 15_000L
    const val POLL_SECOND_INTERVAL_MILLIS = 30_000L
    const val POLL_MAX_INTERVAL_MILLIS = 60_000L
    const val POLL_INITIAL_WINDOW_MILLIS = 60_000L
    const val POLL_SECOND_WINDOW_MILLIS = 300_000L
    const val POLL_DEADLINE_MILLIS = 2L * 60L * 60L * 1000L

    const val ACK_RETRY_BASE_MILLIS = 5_000L
    const val ACK_RETRY_MAX_MILLIS = 60_000L
    const val ACK_DEADLINE_MILLIS = 24L * 60L * 60L * 1000L

    const val REPLY_CHUNK_MAX_CHARS = 120

    const val OUTBOX_MAX_ITEMS = 5
    const val OUTBOX_MAX_ATTEMPTS = 5
    const val OUTBOX_DEADLINE_MILLIS = 10L * 60L * 1000L
    const val OUTBOX_RETRY_BASE_MILLIS = 30_000L
    const val OUTBOX_RETRY_MAX_MILLIS = 240_000L
    const val RECENT_REQUEST_IDS_MAX = 50
    const val QUEUE_MAX_ITEMS = 20
}

sealed interface ChatOutcome {
    data class SelfAnswer(val reply: String) : ChatOutcome
    data class Dispatched(val reply: String, val queueId: String) : ChatOutcome
    data class LocalAction(val decision: RouteDecision, val reply: String) : ChatOutcome
    data class RejectedAction(val rawActionType: String?, val fallbackReply: String) : ChatOutcome
    data class Failure(
        val errorCode: String,
        val message: String,
        val retryable: Boolean,
    ) : ChatOutcome
}

object ChatOutcomeClassifier {
    fun classify(
        httpStatus: Int,
        reply: String?,
        dispatched: Boolean,
        queueId: String?,
        error: String?,
        requestWritten: Boolean,
        hasAction: Boolean = false,
        actionDecision: RouteDecision? = null,
        rawActionType: String? = null,
    ): ChatOutcome {
        if (httpStatus in 200..299) {
            if (hasAction && !dispatched) {
                val safeReply = reply?.trim().orEmpty()
                return if (actionDecision != null) {
                    ChatOutcome.LocalAction(actionDecision, safeReply)
                } else {
                    ChatOutcome.RejectedAction(rawActionType, safeReply.ifEmpty { "受け付けました" })
                }
            }
            val text = reply?.trim().orEmpty()
            if (text.isEmpty()) {
                return ChatOutcome.Failure(
                    errorCode = ErrorCodes.BAD_RESPONSE,
                    message = error?.takeIf { it.isNotBlank() }
                        ?: "バックエンドの応答を解析できませんでした",
                    retryable = false,
                )
            }
            if (dispatched) {
                val id = queueId?.trim().orEmpty()
                if (id.isEmpty()) {
                    return ChatOutcome.Failure(
                        errorCode = ErrorCodes.BAD_RESPONSE,
                        message = "バックエンドの応答に queue_id がありません",
                        retryable = false,
                    )
                }
                return ChatOutcome.Dispatched(text, id)
            }
            return ChatOutcome.SelfAnswer(text)
        }
        return ChatOutcome.Failure(
            errorCode = ErrorCodes.HTTP_ERROR,
            message = error?.takeIf { it.isNotBlank() }
                ?: "バックエンドが HTTP $httpStatus を返しました",
            retryable = false,
        )
    }

    fun networkFailure(
        errorCode: String,
        message: String,
        requestWritten: Boolean,
    ): ChatOutcome.Failure {
        val safe = !requestWritten && errorCode in SAFE_RETRY_CODES
        return ChatOutcome.Failure(errorCode, message, retryable = safe)
    }

    private val SAFE_RETRY_CODES = setOf(
        ErrorCodes.UNREACHABLE,
        ErrorCodes.NETWORK_ERROR,
        ErrorCodes.TIMEOUT,
    )
}

object PollSchedule {
    fun intervalMillis(elapsedMillis: Long): Long = when {
        elapsedMillis < CompanionProtocol.POLL_INITIAL_WINDOW_MILLIS ->
            CompanionProtocol.POLL_INITIAL_INTERVAL_MILLIS
        elapsedMillis < CompanionProtocol.POLL_SECOND_WINDOW_MILLIS ->
            CompanionProtocol.POLL_SECOND_INTERVAL_MILLIS
        else -> CompanionProtocol.POLL_MAX_INTERVAL_MILLIS
    }

    fun isExpired(dispatchedAtMillis: Long, nowMillis: Long): Boolean =
        nowMillis - dispatchedAtMillis >= CompanionProtocol.POLL_DEADLINE_MILLIS

    fun nextPollAtMillis(dispatchedAtMillis: Long, nowMillis: Long): Long? {
        if (isExpired(dispatchedAtMillis, nowMillis)) return null
        val elapsed = (nowMillis - dispatchedAtMillis).coerceAtLeast(0L)
        val deadline = dispatchedAtMillis + CompanionProtocol.POLL_DEADLINE_MILLIS
        return (nowMillis + intervalMillis(elapsed)).coerceAtMost(deadline)
    }
}

object AckRetry {
    fun delayMillis(attempt: Int): Long {
        var delay = CompanionProtocol.ACK_RETRY_BASE_MILLIS
        repeat(attempt.coerceAtLeast(1) - 1) {
            if (delay >= CompanionProtocol.ACK_RETRY_MAX_MILLIS) {
                return CompanionProtocol.ACK_RETRY_MAX_MILLIS
            }
            delay *= 2
        }
        return delay.coerceAtMost(CompanionProtocol.ACK_RETRY_MAX_MILLIS)
    }
}

enum class QueueStatus {
    PENDING,
    ANSWERED,
    DELIVERED,
}

data class QueuedReply(
    val id: String,
    val source: String,
    val status: QueueStatus,
    val reply: String = "",
    val dispatchedAtMillis: Long,
    val nextPollAtMillis: Long? = null,
    val answeredAtMillis: Long? = null,
    val deliveredAtMillis: Long? = null,
    val ackAttempts: Int = 0,
    val nextAckAtMillis: Long? = null,
)

object MuseQueue {
    fun addDispatched(
        items: List<QueuedReply>,
        id: String,
        source: String,
        now: Long,
    ): List<QueuedReply> {
        val cleanId = id.trim()
        if (cleanId.isEmpty()) return items
        if (items.any { it.id == cleanId }) return items
        val cleanSource = source.trim().ifEmpty { CompanionProtocol.SOURCE_WATCH }
        val item = QueuedReply(
            id = cleanId,
            source = cleanSource,
            status = QueueStatus.PENDING,
            reply = "",
            dispatchedAtMillis = now,
            nextPollAtMillis = now + PollSchedule.intervalMillis(0L),
        )
        val next = items + item
        return if (next.size <= CompanionProtocol.QUEUE_MAX_ITEMS) {
            next
        } else {
            next.sortedBy { it.dispatchedAtMillis }.takeLast(CompanionProtocol.QUEUE_MAX_ITEMS)
        }
    }

    fun addAnswered(
        items: List<QueuedReply>,
        id: String,
        source: String,
        reply: String,
        now: Long,
    ): List<QueuedReply> {
        val seeded = addDispatched(items, id, source, now)
        val cleanReply = reply.trim()
        return seeded.map { item ->
            if (item.id == id.trim() && item.status == QueueStatus.PENDING && cleanReply.isNotEmpty()) {
                item.copy(
                    status = QueueStatus.ANSWERED,
                    reply = cleanReply,
                    answeredAtMillis = now,
                    nextPollAtMillis = null,
                )
            } else {
                item
            }
        }
    }

    fun onPollPending(
        items: List<QueuedReply>,
        id: String,
        answered: Boolean,
        reply: String,
        now: Long,
    ): List<QueuedReply> {
        val cleanReply = reply.trim()
        return items.map { item ->
            if (item.id != id || item.status != QueueStatus.PENDING) return@map item
            if (answered && cleanReply.isNotEmpty()) {
                item.copy(
                    status = QueueStatus.ANSWERED,
                    reply = cleanReply,
                    answeredAtMillis = now,
                    nextPollAtMillis = null,
                )
            } else {
                item.copy(
                    nextPollAtMillis = PollSchedule.nextPollAtMillis(item.dispatchedAtMillis, now),
                )
            }
        }
    }

    fun onPollFailure(items: List<QueuedReply>, id: String, now: Long): List<QueuedReply> =
        items.map { item ->
            if (item.id == id && item.status == QueueStatus.PENDING) {
                item.copy(
                    nextPollAtMillis = PollSchedule.nextPollAtMillis(item.dispatchedAtMillis, now),
                )
            } else {
                item
            }
        }

    fun markDelivered(items: List<QueuedReply>, id: String, now: Long): List<QueuedReply> =
        items.map { item ->
            if (item.id == id && item.status == QueueStatus.ANSWERED) {
                item.copy(
                    status = QueueStatus.DELIVERED,
                    deliveredAtMillis = now,
                    ackAttempts = 0,
                    nextAckAtMillis = now,
                )
            } else {
                item
            }
        }

    fun onAckSuccess(items: List<QueuedReply>, id: String): List<QueuedReply> =
        items.filterNot { it.id == id }

    fun onAckFailure(items: List<QueuedReply>, id: String, now: Long): List<QueuedReply> =
        items.map { item ->
            if (item.id == id && item.status == QueueStatus.DELIVERED) {
                val attempts = item.ackAttempts + 1
                item.copy(
                    ackAttempts = attempts,
                    nextAckAtMillis = now + AckRetry.delayMillis(attempts),
                )
            } else {
                item
            }
        }

    data class ExpiryResult(
        val remaining: List<QueuedReply>,
        val expired: List<QueuedReply>,
        val ackExpired: List<QueuedReply>,
    )

    fun expire(items: List<QueuedReply>, now: Long): ExpiryResult {
        val expired = items.filter {
            (it.status == QueueStatus.PENDING || it.status == QueueStatus.ANSWERED) &&
                PollSchedule.isExpired(it.dispatchedAtMillis, now)
        }
        val ackExpired = items.filter {
            it.status == QueueStatus.DELIVERED &&
                it.deliveredAtMillis != null &&
                now - it.deliveredAtMillis >= CompanionProtocol.ACK_DEADLINE_MILLIS
        }
        val removeIds = (expired + ackExpired).map { it.id }.toSet()
        return ExpiryResult(
            remaining = items.filterNot { it.id in removeIds },
            expired = expired,
            ackExpired = ackExpired,
        )
    }

    fun dueForDelivery(items: List<QueuedReply>): List<QueuedReply> =
        items.filter { it.status == QueueStatus.ANSWERED }

    fun dueForPoll(items: List<QueuedReply>, now: Long): List<QueuedReply> =
        items.filter {
            it.status == QueueStatus.PENDING &&
                (it.nextPollAtMillis == null || it.nextPollAtMillis <= now)
        }

    fun dueForAck(items: List<QueuedReply>, now: Long): List<QueuedReply> =
        items.filter {
            it.status == QueueStatus.DELIVERED &&
                (it.nextAckAtMillis == null || it.nextAckAtMillis <= now)
        }

    fun nextWakeupAt(items: List<QueuedReply>): Long? =
        items.flatMap { item ->
            when (item.status) {
                QueueStatus.ANSWERED -> listOf(Long.MIN_VALUE)
                QueueStatus.PENDING -> listOfNotNull(item.nextPollAtMillis)
                QueueStatus.DELIVERED -> listOfNotNull(item.nextAckAtMillis)
            }
        }.minOrNull()
}

object MuseQueueCodec {
    private const val VERSION = "v1"
    private const val FIELD_COUNT = 10

    fun encode(items: List<QueuedReply>): String =
        items.joinToString("\n") { item ->
            listOf(
                VERSION,
                enc(item.id),
                enc(item.source),
                item.status.name,
                enc(item.reply),
                item.dispatchedAtMillis.toString(),
                item.nextPollAtMillis?.toString().orEmpty(),
                item.answeredAtMillis?.toString().orEmpty(),
                item.deliveredAtMillis?.toString().orEmpty(),
                item.ackAttempts.toString(),
                item.nextAckAtMillis?.toString().orEmpty(),
            ).joinToString("\t")
        }.let { raw ->
            // FIELD_COUNT includes VERSION; keep the constant documented for format guard.
            if (raw.isEmpty()) "" else raw
        }

    fun decode(raw: String): List<QueuedReply> {
        if (raw.isBlank()) return emptyList()
        return raw.lines().mapNotNull { decodeLine(it) }
    }

    private fun decodeLine(line: String): QueuedReply? {
        if (line.isBlank()) return null
        val parts = line.split('\t')
        if (parts.size != FIELD_COUNT + 1) return null
        if (parts[0] != VERSION) return null
        return try {
            val id = dec(parts[1])
            val source = dec(parts[2])
            val status = QueueStatus.valueOf(parts[3])
            val reply = dec(parts[4])
            val dispatchedAt = parts[5].toLong()
            if (id.isEmpty() || source.isEmpty()) return null
            QueuedReply(
                id = id,
                source = source,
                status = status,
                reply = reply,
                dispatchedAtMillis = dispatchedAt,
                nextPollAtMillis = parts[6].toLongOrNull(),
                answeredAtMillis = parts[7].toLongOrNull(),
                deliveredAtMillis = parts[8].toLongOrNull(),
                ackAttempts = parts[9].toIntOrNull() ?: 0,
                nextAckAtMillis = parts[10].toLongOrNull(),
            )
        } catch (_: Throwable) {
            null
        }
    }

    private fun enc(value: String): String =
        Base64.getUrlEncoder().withoutPadding().encodeToString(value.toByteArray(Charsets.UTF_8))

    private fun dec(value: String): String =
        if (value.isEmpty()) "" else String(Base64.getUrlDecoder().decode(value), Charsets.UTF_8)
}

data class OutboxRequest(
    val requestId: String,
    val source: String,
    val text: String,
    val createdAtMillis: Long,
    val attempts: Int = 0,
    val nextAttemptAtMillis: Long,
    val lastErrorCode: String = "",
)

data class OutboxEnqueueResult(
    val items: List<OutboxRequest>,
    val evicted: OutboxRequest?,
)

data class OutboxFailureResult(
    val items: List<OutboxRequest>,
    val droppedReason: String?,
)

data class OutboxExpiryResult(
    val items: List<OutboxRequest>,
    val dropped: List<OutboxRequest>,
)

object OutboxPolicy {
    fun enqueue(
        items: List<OutboxRequest>,
        request: OutboxRequest,
        now: Long,
    ): OutboxEnqueueResult {
        if (request.requestId.isBlank() || request.text.isBlank()) {
            return OutboxEnqueueResult(items, null)
        }
        if (items.any { it.requestId == request.requestId }) {
            return OutboxEnqueueResult(items, null)
        }
        val normalized = request.copy(
            createdAtMillis = now,
            attempts = 0,
            nextAttemptAtMillis = now + retryDelayMillis(1),
            lastErrorCode = "",
        )
        val next = items + normalized
        val evicted = if (next.size > CompanionProtocol.OUTBOX_MAX_ITEMS) next.first() else null
        return OutboxEnqueueResult(
            items = if (evicted != null) next.drop(1) else next,
            evicted = evicted,
        )
    }

    fun due(items: List<OutboxRequest>, now: Long): List<OutboxRequest> =
        items.filter { it.nextAttemptAtMillis <= now }

    fun onFailure(
        items: List<OutboxRequest>,
        requestId: String,
        errorCode: String,
        safeToRetry: Boolean,
        now: Long,
    ): OutboxFailureResult {
        val target = items.firstOrNull { it.requestId == requestId }
            ?: return OutboxFailureResult(items, null)
        if (!safeToRetry) {
            return OutboxFailureResult(items.filterNot { it.requestId == requestId }, "not_safe_to_retry")
        }
        val attempts = target.attempts + 1
        if (attempts >= CompanionProtocol.OUTBOX_MAX_ATTEMPTS) {
            return OutboxFailureResult(items.filterNot { it.requestId == requestId }, "max_attempts")
        }
        if (now - target.createdAtMillis >= CompanionProtocol.OUTBOX_DEADLINE_MILLIS) {
            return OutboxFailureResult(items.filterNot { it.requestId == requestId }, "expired")
        }
        val delay = retryDelayMillis(attempts)
        val updated = target.copy(
            attempts = attempts,
            nextAttemptAtMillis = now + delay,
            lastErrorCode = errorCode,
        )
        return OutboxFailureResult(
            items = items.map { if (it.requestId == requestId) updated else it },
            droppedReason = null,
        )
    }

    fun remove(items: List<OutboxRequest>, requestId: String): List<OutboxRequest> =
        items.filterNot { it.requestId == requestId }

    fun expire(items: List<OutboxRequest>, now: Long): OutboxExpiryResult {
        val dropped = items.filter { now - it.createdAtMillis >= CompanionProtocol.OUTBOX_DEADLINE_MILLIS }
        val droppedIds = dropped.map { it.requestId }.toSet()
        return OutboxExpiryResult(
            items = items.filterNot { it.requestId in droppedIds },
            dropped = dropped,
        )
    }

    fun retryDelayMillis(failedAttempts: Int): Long {
        var delay = CompanionProtocol.OUTBOX_RETRY_BASE_MILLIS
        repeat(failedAttempts.coerceAtLeast(1) - 1) {
            if (delay >= CompanionProtocol.OUTBOX_RETRY_MAX_MILLIS) {
                return CompanionProtocol.OUTBOX_RETRY_MAX_MILLIS
            }
            delay *= 2
        }
        return delay.coerceAtMost(CompanionProtocol.OUTBOX_RETRY_MAX_MILLIS)
    }
}

object OutboxCodec {
    private const val VERSION = "v1"
    private const val FIELD_COUNT = 8

    fun encode(items: List<OutboxRequest>): String =
        items.joinToString("\n") { item ->
            listOf(
                VERSION,
                enc(item.requestId),
                enc(item.source),
                enc(item.text),
                item.createdAtMillis.toString(),
                item.attempts.toString(),
                item.nextAttemptAtMillis.toString(),
                enc(item.lastErrorCode),
            ).joinToString("\t")
        }

    fun decode(raw: String): List<OutboxRequest> {
        if (raw.isBlank()) return emptyList()
        return raw.lines().mapNotNull { line ->
            if (line.isBlank()) return@mapNotNull null
            val parts = line.split('\t')
            if (parts.size != FIELD_COUNT || parts[0] != VERSION) return@mapNotNull null
            try {
                val id = dec(parts[1])
                val text = dec(parts[3])
                if (id.isEmpty() || text.isEmpty()) return@mapNotNull null
                OutboxRequest(
                    requestId = id,
                    source = dec(parts[2]),
                    text = text,
                    createdAtMillis = parts[4].toLong(),
                    attempts = parts[5].toIntOrNull() ?: 0,
                    nextAttemptAtMillis = parts[6].toLong(),
                    lastErrorCode = dec(parts[7]),
                )
            } catch (_: Throwable) {
                null
            }
        }
    }

    private fun enc(value: String): String =
        Base64.getUrlEncoder().withoutPadding().encodeToString(value.toByteArray(Charsets.UTF_8))

    private fun dec(value: String): String =
        if (value.isEmpty()) "" else String(Base64.getUrlDecoder().decode(value), Charsets.UTF_8)
}

object RecentRequestIds {
    fun contains(ids: List<String>, id: String): Boolean = ids.contains(id)

    fun add(
        ids: List<String>,
        id: String,
        max: Int = CompanionProtocol.RECENT_REQUEST_IDS_MAX,
    ): List<String> {
        if (id.isBlank()) return ids
        val limit = max.coerceAtLeast(1)
        return (ids.filterNot { it == id } + id).takeLast(limit)
    }
}

enum class AudioOutputKind {
    BLUETOOTH_A2DP,
    BLUETOOTH_SCO,
    WIRED_HEADSET,
    USB_HEADSET,
    BUILTIN_SPEAKER,
    BUILTIN_EARPIECE,
    OTHER,
}

object AudioRoutePolicy {
    private val HEADSET_KINDS = setOf(
        AudioOutputKind.BLUETOOTH_A2DP,
        AudioOutputKind.BLUETOOTH_SCO,
        AudioOutputKind.WIRED_HEADSET,
        AudioOutputKind.USB_HEADSET,
    )

    fun isHeadsetConnected(devices: Collection<AudioOutputKind>): Boolean =
        devices.any { it in HEADSET_KINDS }
}

enum class DeliveryStep {
    REQUEST_TRANSIENT_FOCUS,
    POST_NOTIFICATION,
    SPEAK,
    RELEASE_FOCUS,
    SEND_WATCH_REPLY,
    ACK,
}

data class DeliveryPlan(
    val headsetConnected: Boolean,
    val useTts: Boolean,
    val requestFocus: Boolean,
    val notify: Boolean,
    val sendWatchReply: Boolean,
    val ack: Boolean,
    val steps: List<DeliveryStep>,
)

object DeliveryPolicy {
    fun plan(
        headsetConnected: Boolean,
        source: String = CompanionProtocol.SOURCE_EARBUDS,
    ): DeliveryPlan =
        if (source == CompanionProtocol.SOURCE_WATCH) {
            DeliveryPlan(
                headsetConnected = headsetConnected,
                useTts = false,
                requestFocus = false,
                notify = false,
                sendWatchReply = false,
                ack = true,
                steps = listOf(DeliveryStep.ACK),
            )
        } else if (headsetConnected) {
            DeliveryPlan(
                headsetConnected = true,
                useTts = true,
                requestFocus = true,
                notify = true,
                sendWatchReply = false,
                ack = true,
                steps = listOf(
                    DeliveryStep.REQUEST_TRANSIENT_FOCUS,
                    DeliveryStep.POST_NOTIFICATION,
                    DeliveryStep.SPEAK,
                    DeliveryStep.RELEASE_FOCUS,
                    DeliveryStep.ACK,
                ),
            )
        } else {
            DeliveryPlan(
                headsetConnected = false,
                useTts = false,
                requestFocus = false,
                notify = true,
                sendWatchReply = true,
                ack = true,
                steps = listOf(
                    DeliveryStep.POST_NOTIFICATION,
                    DeliveryStep.SEND_WATCH_REPLY,
                    DeliveryStep.ACK,
                ),
            )
        }
}

object ReplyTextChunker {
    fun split(
        text: String,
        maxChars: Int = CompanionProtocol.REPLY_CHUNK_MAX_CHARS,
    ): List<String> {
        val normalized = text.trim()
        if (normalized.isEmpty()) return emptyList()
        val limit = maxChars.coerceAtLeast(1)
        val sentences = mutableListOf<String>()
        val current = StringBuilder()
        for (ch in normalized) {
            current.append(ch)
            if (ch == '。' || ch == '！' || ch == '？' || ch == '!' || ch == '?' || ch == '\n') {
                val sentence = current.toString().trim()
                if (sentence.isNotEmpty()) sentences += sentence
                current.clear()
            }
        }
        val tail = current.toString().trim()
        if (tail.isNotEmpty()) sentences += tail

        val chunks = mutableListOf<String>()
        val builder = StringBuilder()
        fun flush() {
            val chunk = builder.toString().trim()
            if (chunk.isNotEmpty()) chunks += chunk
            builder.clear()
        }
        for (sentence in sentences) {
            if (sentence.length <= limit) {
                if (builder.isNotEmpty() && builder.length + sentence.length > limit) flush()
                builder.append(sentence)
            } else {
                flush()
                var rest = sentence
                while (rest.length > limit) {
                    chunks += rest.substring(0, limit)
                    rest = rest.substring(limit)
                }
                if (rest.isNotEmpty()) builder.append(rest)
            }
        }
        flush()
        return chunks
    }
}

object CompanionEvents {
    const val CHAT_SEND = "chat_send"
    const val CHAT_SELF_ANSWER = "chat_self_answer"
    const val CHAT_DISPATCHED = "chat_dispatched"
    const val CHAT_FAILED = "chat_failed"
    const val CHAT_RESPONSE_RECEIVED = "chat_response_received"
    const val QUEUE_PERSISTED = "queue_persisted"
    const val QUEUE_POLL = "queue_poll"
    const val QUEUE_PENDING = "queue_pending"
    const val QUEUE_ANSWERED = "queue_answered"
    const val QUEUE_POLL_FAILED = "queue_poll_failed"
    const val QUEUE_POLL_EXPIRED = "queue_poll_expired"
    const val QUEUE_ACK = "queue_ack"
    const val QUEUE_ACK_FAILED = "queue_ack_failed"
    const val QUEUE_ACK_EXPIRED = "queue_ack_expired"
    const val QUEUE_ACK_SKIPPED = "queue_ack_skipped"
    const val QUEUE_DELIVERED = "queue_delivered"
    const val OUTBOX_ENQUEUED = "outbox_enqueued"
    const val OUTBOX_RETRY = "outbox_retry"
    const val OUTBOX_DROPPED = "outbox_dropped"
    const val DUPLICATE_REQUEST = "duplicate_request"
    const val HUB_START = "hub_start"
    const val HUB_START_FAILED = "hub_start_failed"
    const val HUB_IDLE = "hub_idle"
    const val REPLY_DELIVERY_START = "reply_delivery_start"
    const val REPLY_FOCUS_ACQUIRED = "reply_focus_acquired"
    const val REPLY_FOCUS_RELEASED = "reply_focus_released"
    const val REPLY_FOCUS_DENIED = "reply_focus_denied"
    const val REPLY_NOTIFICATION_POSTED = "reply_notification_posted"
    const val REPLY_TTS_START = "reply_tts_start"
    const val REPLY_TTS_DONE = "reply_tts_done"
    const val REPLY_TTS_INTERRUPTED = "reply_tts_interrupted"
    const val REPLY_TTS_UNAVAILABLE = "reply_tts_unavailable"
    const val REPLY_DELIVERY_DONE = "reply_delivery_done"
    const val REPLY_WATCH_SENT = "reply_watch_sent"
    const val REPLY_WATCH_SEND_FAILED = "reply_watch_send_failed"
    const val ASSIST_LISTEN_START = "assist_listen_start"
    const val ASSIST_RESULT = "assist_result"
    const val ASSIST_ROUTE = "assist_route"
    const val ASSIST_REPLY = "assist_reply"
    const val ASSIST_FAILED = "assist_failed"
    const val CHAT_ACTION = "chat_action"
    const val CHAT_ACTION_REJECTED = "chat_action_rejected"
    const val REPLY_DELIVERY_SKIPPED = "reply_delivery_skipped"
    const val CLASSIFIER_EXECUTED = "classifier_executed"
    const val CLASSIFIER_ABSTAINED = "classifier_abstained"
    const val DECISION_QUEUED = "decision_queued"
    const val DECISION_RESULT = "decision_result"
    const val DECISION_RETRY = "decision_retry"
    const val DECISION_EXPIRED = "decision_expired"
    const val DECISION_RECORDED = "decision_recorded"
    const val DECISION_NOT_CONFIGURED = "decision_not_configured"
    const val TAILNET_ON_REQUESTED = "tailnet_on_requested"
    const val TAILNET_RESTORE_REQUESTED = "tailnet_restore_requested"
}
