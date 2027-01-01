package io.github.centervil.watchassistant.core

data class DecisionQueueItem(
    val requestId: String,
    val source: String, // "watch" | "earbuds"
    val text: String,
    val utteredAtEpochMs: Long,
    val attempts: Int = 0,
    val nextAttemptAtEpochMs: Long = 0,
    val deadlineEpochMs: Long = utteredAtEpochMs + 10 * 60 * 1000L, // 10 minutes deadline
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
)

object DecisionQueuePolicy {
    fun processDecisionOutcome(
        responseCode: Int,
        response: DecisionResponse?,
        item: DecisionQueueItem,
        nowEpochMs: Long,
    ): DecisionProcessedResult {
        if (nowEpochMs > item.deadlineEpochMs) {
            return DecisionProcessedResult(DecisionResultAction.EXPIRED_OR_FAILED, reason = "deadline_exceeded")
        }

        if (responseCode in 400..499) {
            if (responseCode == 401 || responseCode == 403 || responseCode == 400 || responseCode == 413) {
                return DecisionProcessedResult(DecisionResultAction.RECORD_ONLY, reason = "client_error_$responseCode")
            }
        }

        if (responseCode == 429 || responseCode in 502..504 || responseCode == 500 || response == null) {
            if (item.attempts >= 5) {
                return DecisionProcessedResult(DecisionResultAction.EXPIRED_OR_FAILED, reason = "max_attempts_exceeded")
            }
            return DecisionProcessedResult(DecisionResultAction.RETRY)
        }

        if (responseCode == 200 && response != null) {
            val choice = response.choice
            val confidence = response.confidence
            if (choice == "other" || confidence < 0.80) {
                return DecisionProcessedResult(DecisionResultAction.DISPATCH_MUSE, routeDecision = RouteDecision.AskBackend(item.text))
            }
            val route = DecisionParser.parseDecision(choice, confidence, item.text)
            if (route is RouteDecision.LocalError) {
                return DecisionProcessedResult(DecisionResultAction.RECORD_ONLY, reason = "parse_failed")
            }
            if (route is RouteDecision.AskBackend) {
                return DecisionProcessedResult(DecisionResultAction.DISPATCH_MUSE, routeDecision = route)
            }
            // Time sensitive correction check
            if (isTimeSensitiveExpired(route, item.utteredAtEpochMs, nowEpochMs)) {
                return DecisionProcessedResult(DecisionResultAction.RECORD_ONLY, reason = "time_sensitive_expired")
            }
            return DecisionProcessedResult(DecisionResultAction.EXECUTE_ACTION, routeDecision = route)
        }

        return DecisionProcessedResult(DecisionResultAction.EXPIRED_OR_FAILED, reason = "unknown_outcome")
    }

    private fun isTimeSensitiveExpired(route: RouteDecision, utteredAt: Long, now: Long): Boolean {
        val deltaMs = now - utteredAt
        if (deltaMs > 60_000L) {
            // For queries or stopwatch/timers with >60s latency, check sensibility
            when (route) {
                is RouteDecision.QueryTime,
                is RouteDecision.QueryDate,
                is RouteDecision.QueryBattery,
                is RouteDecision.OpenFlashlight -> return true // >60s delay query is stale
                is RouteDecision.SetTimer -> {
                    if (route.durationSeconds * 1000L <= deltaMs) return true
                }
                is RouteDecision.SetAlarm -> {
                    // if alarm time already passed
                    return false // handled by alarm manager if in past
                }
                else -> {}
            }
        }
        return false
    }
}
