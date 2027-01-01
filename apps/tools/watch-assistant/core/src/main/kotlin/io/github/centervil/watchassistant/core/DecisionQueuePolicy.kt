package io.github.centervil.watchassistant.core

import java.util.Base64
import java.util.Calendar

data class DecisionQueueItem(
    val requestId: String,
    val source: String, // "watch" | "earbuds"
    val text: String,
    val utteredAtEpochMs: Long,
    val attempts: Int = 0,
    val nextAttemptAtEpochMs: Long = 0,
    val deadlineEpochMs: Long = utteredAtEpochMs + DecisionQueuePolicy.DEADLINE_MILLIS,
)

enum class DecisionResultAction {
    EXECUTE_ACTION,
    DISPATCH_MUSE,
    RECORD_ONLY,
    RETRY,
    EXPIRED_OR_FAILED,
}

data class DecisionProcessedResult(
    val action: DecisionResultAction,
    val routeDecision: RouteDecision? = null,
    val reason: String? = null,
    /** Elapsed to seed a self stopwatch display when delayed start applies. */
    val stopwatchElapsedMillis: Long = 0L,
)

/**
 * Stage-3 delayed decision policy. The decision service contract is
 * POST /v1/decide {"profile":"voice_action","text":...} ->
 * {"choice":..., "confidence":...} (apps/infra/decision-service).
 * Nothing is dispatched to Muse until a decision completes; expiry or
 * non-retryable errors record and notify instead of dispatching.
 */
object DecisionQueuePolicy {
    const val DEADLINE_MILLIS = 10L * 60L * 1000L
    const val CONFIDENCE_THRESHOLD = 0.80
    const val STALE_QUERY_MILLIS = 60_000L
    /** Delayed stopwatch start at/above this uses the self display with elapsed seeded. */
    const val STOPWATCH_SELF_DISPLAY_DELAY_MILLIS = 5_000L
    const val MAX_ITEMS = 5
    const val RETRY_BASE_MILLIS = 15_000L
    const val RETRY_MAX_MILLIS = 120_000L

    fun retryDelayMillis(failedAttempts: Int): Long {
        var delay = RETRY_BASE_MILLIS
        repeat(failedAttempts.coerceAtLeast(1) - 1) {
            if (delay >= RETRY_MAX_MILLIS) return RETRY_MAX_MILLIS
            delay *= 2
        }
        return delay.coerceAtMost(RETRY_MAX_MILLIS)
    }

    fun enqueue(
        items: List<DecisionQueueItem>,
        item: DecisionQueueItem,
    ): List<DecisionQueueItem> {
        if (item.requestId.isBlank() || item.text.isBlank()) return items
        if (items.any { it.requestId == item.requestId }) return items
        val next = items + item
        return if (next.size <= MAX_ITEMS) next else next.drop(next.size - MAX_ITEMS)
    }

    fun due(items: List<DecisionQueueItem>, nowEpochMs: Long): List<DecisionQueueItem> =
        items.filter { it.nextAttemptAtEpochMs <= nowEpochMs && nowEpochMs <= it.deadlineEpochMs }

    fun expired(items: List<DecisionQueueItem>, nowEpochMs: Long): List<DecisionQueueItem> =
        items.filter { nowEpochMs > it.deadlineEpochMs }

    fun remove(items: List<DecisionQueueItem>, requestId: String): List<DecisionQueueItem> =
        items.filterNot { it.requestId == requestId }

    fun onRetry(
        items: List<DecisionQueueItem>,
        requestId: String,
        nowEpochMs: Long,
    ): List<DecisionQueueItem> = items.map { item ->
        if (item.requestId != requestId) {
            item
        } else {
            val attempts = item.attempts + 1
            item.copy(
                attempts = attempts,
                nextAttemptAtEpochMs = minOf(
                    nowEpochMs + retryDelayMillis(attempts),
                    item.deadlineEpochMs,
                ),
            )
        }
    }

    /**
     * Maps one decision attempt outcome. [responseCode] 0 means a network
     * failure before any HTTP response. Time correction is applied here:
     * timer remaining is reduced by the delay, a passed alarm records,
     * stale queries (>60s) record, delayed stopwatch start seeds elapsed.
     */
    fun processDecisionOutcome(
        responseCode: Int,
        response: DecisionResponse?,
        item: DecisionQueueItem,
        nowEpochMs: Long,
    ): DecisionProcessedResult {
        if (nowEpochMs > item.deadlineEpochMs) {
            return DecisionProcessedResult(
                DecisionResultAction.EXPIRED_OR_FAILED,
                reason = "deadline_exceeded",
            )
        }
        if (responseCode == 401 || responseCode == 403 || responseCode == 400 || responseCode == 413) {
            return DecisionProcessedResult(
                DecisionResultAction.RECORD_ONLY,
                reason = "client_error_$responseCode",
            )
        }
        if (responseCode != 200 || response == null) {
            // 429 / 5xx / network: retry inside the deadline; expiry is
            // handled by the deadline check above on later ticks.
            return DecisionProcessedResult(
                DecisionResultAction.RETRY,
                reason = if (responseCode == 0) "network" else "http_$responseCode",
            )
        }
        if (response.choice == "other" || response.confidence < CONFIDENCE_THRESHOLD) {
            return DecisionProcessedResult(
                DecisionResultAction.DISPATCH_MUSE,
                routeDecision = RouteDecision.AskBackend(item.text),
                reason = if (response.choice == "other") "choice_other" else "low_confidence",
            )
        }
        val route = DecisionParser.parseDecision(response.choice, response.confidence, item.text)
        if (route is RouteDecision.LocalError) {
            return DecisionProcessedResult(DecisionResultAction.RECORD_ONLY, reason = "parse_failed")
        }
        if (route is RouteDecision.AskBackend) {
            return DecisionProcessedResult(
                DecisionResultAction.DISPATCH_MUSE,
                routeDecision = route,
                reason = "unknown_choice",
            )
        }
        return applyTimeCorrection(route, item.utteredAtEpochMs, nowEpochMs)
    }

    fun applyTimeCorrection(
        route: RouteDecision,
        utteredAtEpochMs: Long,
        nowEpochMs: Long,
    ): DecisionProcessedResult {
        val delayMs = (nowEpochMs - utteredAtEpochMs).coerceAtLeast(0L)
        return when (route) {
            is RouteDecision.SetTimer -> {
                val remainingMs = route.durationSeconds * 1000L - delayMs
                if (remainingMs <= 0L) {
                    DecisionProcessedResult(
                        DecisionResultAction.RECORD_ONLY,
                        reason = "timer_already_elapsed",
                    )
                } else {
                    val remainingSeconds = ((remainingMs + 999L) / 1000L).toInt()
                    DecisionProcessedResult(
                        DecisionResultAction.EXECUTE_ACTION,
                        routeDecision = RouteDecision.SetTimer(
                            remainingSeconds,
                            ReplyTextFormatter.timerStarted(route.durationSeconds),
                        ),
                    )
                }
            }
            is RouteDecision.SetAlarm -> {
                if (alarmAlreadyPassed(route.hour, route.minute, utteredAtEpochMs, nowEpochMs)) {
                    DecisionProcessedResult(
                        DecisionResultAction.RECORD_ONLY,
                        reason = "alarm_time_passed",
                    )
                } else {
                    DecisionProcessedResult(DecisionResultAction.EXECUTE_ACTION, routeDecision = route)
                }
            }
            is RouteDecision.Stopwatch -> DecisionProcessedResult(
                DecisionResultAction.EXECUTE_ACTION,
                routeDecision = route,
                stopwatchElapsedMillis =
                    if (route.action == StopwatchAction.START &&
                        delayMs >= STOPWATCH_SELF_DISPLAY_DELAY_MILLIS
                    ) {
                        delayMs
                    } else {
                        0L
                    },
            )
            RouteDecision.QueryTime,
            RouteDecision.QueryDate,
            RouteDecision.QueryBattery,
            RouteDecision.OpenFlashlight -> {
                if (delayMs > STALE_QUERY_MILLIS) {
                    DecisionProcessedResult(
                        DecisionResultAction.RECORD_ONLY,
                        reason = "stale_query",
                    )
                } else {
                    DecisionProcessedResult(DecisionResultAction.EXECUTE_ACTION, routeDecision = route)
                }
            }
            else -> DecisionProcessedResult(DecisionResultAction.EXECUTE_ACTION, routeDecision = route)
        }
    }

    /**
     * The intended occurrence is the first h:m strictly after the utterance
     * (normal alarm semantics); if that instant is already past at decision
     * time, the alarm must not fire late.
     */
    fun alarmAlreadyPassed(
        hour: Int,
        minute: Int,
        utteredAtEpochMs: Long,
        nowEpochMs: Long,
    ): Boolean {
        val candidate = Calendar.getInstance().apply {
            timeInMillis = utteredAtEpochMs
            set(Calendar.HOUR_OF_DAY, hour)
            set(Calendar.MINUTE, minute)
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
        }
        if (candidate.timeInMillis <= utteredAtEpochMs) {
            candidate.add(Calendar.DAY_OF_YEAR, 1)
        }
        return candidate.timeInMillis <= nowEpochMs
    }
}

object DecisionQueueCodec {
    private const val VERSION = "v1"
    private const val FIELD_COUNT = 8

    fun encode(items: List<DecisionQueueItem>): String =
        items.joinToString("\n") { item ->
            listOf(
                VERSION,
                enc(item.requestId),
                enc(item.source),
                enc(item.text),
                item.utteredAtEpochMs.toString(),
                item.attempts.toString(),
                item.nextAttemptAtEpochMs.toString(),
                item.deadlineEpochMs.toString(),
            ).joinToString("\t")
        }

    fun decode(raw: String): List<DecisionQueueItem> {
        if (raw.isBlank()) return emptyList()
        return raw.lines().mapNotNull { line ->
            if (line.isBlank()) return@mapNotNull null
            val parts = line.split('\t')
            if (parts.size != FIELD_COUNT || parts[0] != VERSION) return@mapNotNull null
            try {
                val id = dec(parts[1])
                val text = dec(parts[3])
                if (id.isEmpty() || text.isEmpty()) return@mapNotNull null
                DecisionQueueItem(
                    requestId = id,
                    source = dec(parts[2]),
                    text = text,
                    utteredAtEpochMs = parts[4].toLong(),
                    attempts = parts[5].toIntOrNull() ?: 0,
                    nextAttemptAtEpochMs = parts[6].toLong(),
                    deadlineEpochMs = parts[7].toLong(),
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
