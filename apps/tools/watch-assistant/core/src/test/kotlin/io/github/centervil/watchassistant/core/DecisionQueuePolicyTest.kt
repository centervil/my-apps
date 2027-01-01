package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Test

class DecisionQueuePolicyTest {
    @Test
    fun testDeadlineExceeded() {
        val item = DecisionQueueItem(
            requestId = "req-1",
            source = "watch",
            text = "3分タイマー",
            utteredAtEpochMs = 1000L,
            deadlineEpochMs = 2000L,
        )
        val res = DecisionQueuePolicy.processDecisionOutcome(200, DecisionResponse(choice = "set_timer", confidence = 0.95), item, 2500L)
        assertEquals(DecisionResultAction.EXPIRED_OR_FAILED, res.action)
        assertEquals("deadline_exceeded", res.reason)
    }

    @Test
    fun testClientError401() {
        val item = DecisionQueueItem(
            requestId = "req-2",
            source = "watch",
            text = "3分タイマー",
            utteredAtEpochMs = 1000L,
            deadlineEpochMs = 600_000L,
        )
        val res = DecisionQueuePolicy.processDecisionOutcome(401, null, item, 2000L)
        assertEquals(DecisionResultAction.RECORD_ONLY, res.action)
        assertEquals("client_error_401", res.reason)
    }

    @Test
    fun testSuccessfulDecision() {
        val item = DecisionQueueItem(
            requestId = "req-3",
            source = "watch",
            text = "3分タイマー",
            utteredAtEpochMs = 1000L,
            deadlineEpochMs = 600_000L,
        )
        val res = DecisionQueuePolicy.processDecisionOutcome(200, DecisionResponse(choice = "set_timer", confidence = 0.95), item, 1500L)
        assertEquals(DecisionResultAction.EXECUTE_ACTION, res.action)
    }
}
