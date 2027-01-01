package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DecisionProvisioningTest {
    private val now = 1_000_000L
    private val state = ProvisioningPolicy.newState(now, code = "ABCD2345EFGH")

    @Test
    fun needsCodeUntilBothConfigured() {
        assertTrue(ProvisioningPolicy.needsCode("", "", ""))
        assertTrue(ProvisioningPolicy.needsCode("http://host:8787", "", ""))
        assertTrue(ProvisioningPolicy.needsCode("", "http://host:8318", "token"))
        assertFalse(ProvisioningPolicy.needsCode("http://host:8787", "http://host:8318", "token"))
    }

    @Test
    fun acceptsDecisionOnAlreadyConfiguredBackend() {
        val result = ProvisioningPolicy.evaluateDecision(
            state = state,
            configuredBackendUrl = "http://host:8787",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = null,
            suppliedDecisionUrl = "http://host:8318/",
            suppliedDecisionToken = "token-value",
            nowMillis = now + 1_000L,
        )
        assertEquals(ProvisioningDecision.ACCEPTED, result.decision)
        assertEquals("http://host:8318", result.normalizedDecisionUrl)
        assertEquals("token-value", result.decisionToken)
        assertNull(result.normalizedBackendUrl)
    }

    @Test
    fun rejectsBackendRetargetThroughDecisionPath() {
        val result = ProvisioningPolicy.evaluateDecision(
            state = state,
            configuredBackendUrl = "http://host:8787",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://other:8787",
            suppliedDecisionUrl = "http://host:8318",
            suppliedDecisionToken = "token-value",
            nowMillis = now + 1_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_ALREADY_CONFIGURED, result.decision)
    }

    @Test
    fun rejectsWrongCodeAndMissingToken() {
        val wrong = ProvisioningPolicy.evaluateDecision(
            state, "http://host:8787", "WRONGCODE123", null,
            "http://host:8318", "token-value", now + 1_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_INVALID_CODE, wrong.decision)
        val noToken = ProvisioningPolicy.evaluateDecision(
            state, "http://host:8787", "ABCD2345EFGH", null,
            "http://host:8318", "", now + 1_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_INVALID_URL, noToken.decision)
    }
}
