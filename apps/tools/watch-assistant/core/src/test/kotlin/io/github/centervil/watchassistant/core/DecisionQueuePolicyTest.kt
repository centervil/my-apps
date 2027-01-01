package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Calendar

class DecisionQueuePolicyTest {
    private fun item(
        text: String = "3分タイマー",
        utteredAt: Long = 1_000L,
        deadline: Long = 601_000L,
    ) = DecisionQueueItem(
        requestId = "req-1",
        source = "watch",
        text = text,
        utteredAtEpochMs = utteredAt,
        deadlineEpochMs = deadline,
    )

    @Test
    fun deadlineExceededRecordsWithoutDispatch() {
        val res = DecisionQueuePolicy.processDecisionOutcome(
            200,
            DecisionResponse(choice = "set_timer", confidence = 0.95),
            item(deadline = 2_000L),
            2_500L,
        )
        assertEquals(DecisionResultAction.EXPIRED_OR_FAILED, res.action)
        assertEquals("deadline_exceeded", res.reason)
    }

    @Test
    fun clientErrorsRecordWithoutRetry() {
        for (code in listOf(400, 401, 403, 413)) {
            val res = DecisionQueuePolicy.processDecisionOutcome(code, null, item(), 2_000L)
            assertEquals(DecisionResultAction.RECORD_ONLY, res.action)
            assertEquals("client_error_$code", res.reason)
        }
    }

    @Test
    fun transientErrorsRetry() {
        for (code in listOf(0, 429, 500, 502, 503, 504)) {
            val res = DecisionQueuePolicy.processDecisionOutcome(code, null, item(), 2_000L)
            assertEquals("code=$code", DecisionResultAction.RETRY, res.action)
        }
    }

    @Test
    fun otherAndLowConfidenceDispatch() {
        val other = DecisionQueuePolicy.processDecisionOutcome(
            200, DecisionResponse(choice = "other", confidence = 0.99), item(), 2_000L,
        )
        assertEquals(DecisionResultAction.DISPATCH_MUSE, other.action)
        val low = DecisionQueuePolicy.processDecisionOutcome(
            200, DecisionResponse(choice = "set_timer", confidence = 0.79), item(), 2_000L,
        )
        assertEquals(DecisionResultAction.DISPATCH_MUSE, low.action)
    }

    @Test
    fun unparsableActionRecords() {
        val res = DecisionQueuePolicy.processDecisionOutcome(
            200,
            DecisionResponse(choice = "set_timer", confidence = 0.95),
            item(text = "タイマーかけて"),
            2_000L,
        )
        assertEquals(DecisionResultAction.RECORD_ONLY, res.action)
        assertEquals("parse_failed", res.reason)
    }

    @Test
    fun timerRemainingIsCorrectedByDelay() {
        val res = DecisionQueuePolicy.processDecisionOutcome(
            200,
            DecisionResponse(choice = "set_timer", confidence = 0.95),
            item(utteredAt = 0L),
            60_000L,
        )
        assertEquals(DecisionResultAction.EXECUTE_ACTION, res.action)
        val decision = res.routeDecision as RouteDecision.SetTimer
        assertEquals(120, decision.durationSeconds)
    }

    @Test
    fun timerAlreadyElapsedRecords() {
        val res = DecisionQueuePolicy.processDecisionOutcome(
            200,
            DecisionResponse(choice = "set_timer", confidence = 0.95),
            item(text = "1分タイマー", utteredAt = 0L),
            61_000L,
        )
        assertEquals(DecisionResultAction.RECORD_ONLY, res.action)
        assertEquals("timer_already_elapsed", res.reason)
    }

    @Test
    fun staleQueryRecords() {
        val res = DecisionQueuePolicy.processDecisionOutcome(
            200,
            DecisionResponse(choice = "query_time", confidence = 0.95),
            item(text = "今何時", utteredAt = 0L),
            61_000L,
        )
        assertEquals(DecisionResultAction.RECORD_ONLY, res.action)
        assertEquals("stale_query", res.reason)
    }

    @Test
    fun delayedStopwatchStartSeedsElapsed() {
        val res = DecisionQueuePolicy.processDecisionOutcome(
            200,
            DecisionResponse(choice = "stopwatch_start", confidence = 0.95),
            item(text = "タイム計って", utteredAt = 0L),
            30_000L,
        )
        assertEquals(DecisionResultAction.EXECUTE_ACTION, res.action)
        assertEquals(30_000L, res.stopwatchElapsedMillis)
    }

    @Test
    fun alarmPassedDuringDecisionRecords() {
        val uttered = Calendar.getInstance().apply {
            set(2027, Calendar.JANUARY, 2, 6, 59, 0)
            set(Calendar.MILLISECOND, 0)
        }.timeInMillis
        val decided = uttered + 2 * 60_000L // 07:01, alarm was 07:00
        val res = DecisionQueuePolicy.processDecisionOutcome(
            200,
            DecisionResponse(choice = "set_alarm", confidence = 0.95),
            item(text = "7時に起こして", utteredAt = uttered, deadline = uttered + 600_000L),
            decided,
        )
        assertEquals(DecisionResultAction.RECORD_ONLY, res.action)
        assertEquals("alarm_time_passed", res.reason)
    }

    @Test
    fun alarmForTomorrowStillExecutes() {
        val uttered = Calendar.getInstance().apply {
            set(2027, Calendar.JANUARY, 2, 23, 0, 0)
            set(Calendar.MILLISECOND, 0)
        }.timeInMillis
        val res = DecisionQueuePolicy.processDecisionOutcome(
            200,
            DecisionResponse(choice = "set_alarm", confidence = 0.95),
            item(text = "7時に起こして", utteredAt = uttered, deadline = uttered + 600_000L),
            uttered + 60_000L,
        )
        assertEquals(DecisionResultAction.EXECUTE_ACTION, res.action)
    }

    @Test
    fun backoffIsBoundedAndDeadlineCapped() {
        assertEquals(15_000L, DecisionQueuePolicy.retryDelayMillis(1))
        assertEquals(30_000L, DecisionQueuePolicy.retryDelayMillis(2))
        assertEquals(120_000L, DecisionQueuePolicy.retryDelayMillis(10))
        val retried = DecisionQueuePolicy.onRetry(listOf(item()), "req-1", 600_000L)
        assertTrue(retried[0].nextAttemptAtEpochMs <= 601_000L)
        assertEquals(1, retried[0].attempts)
    }

    @Test
    fun codecRoundTrip() {
        val items = listOf(
            item(),
            item(text = "明日の天気は", utteredAt = 5_000L).copy(requestId = "req-2", attempts = 2),
        )
        assertEquals(items, DecisionQueueCodec.decode(DecisionQueueCodec.encode(items)))
        assertEquals(emptyList<DecisionQueueItem>(), DecisionQueueCodec.decode(""))
        assertEquals(emptyList<DecisionQueueItem>(), DecisionQueueCodec.decode("garbage"))
    }
}
