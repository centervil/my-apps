package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DecisionParserTest {
    @Test
    fun testParseDecisionValid() {
        val decision = DecisionParser.parseDecision("set_timer", 0.95, "3分タイマーかけて")
        assertTrue(decision is RouteDecision.SetTimer)
        assertEquals(180, (decision as RouteDecision.SetTimer).durationSeconds)
    }

    @Test
    fun testParseDecisionLowConfidence() {
        val decision = DecisionParser.parseDecision("set_timer", 0.50, "3分タイマーかけて")
        assertTrue(decision is RouteDecision.AskBackend)
    }

    @Test
    fun testParseDecisionOther() {
        val decision = DecisionParser.parseDecision("other", 0.95, "何か教えて")
        assertTrue(decision is RouteDecision.AskBackend)
    }
}
