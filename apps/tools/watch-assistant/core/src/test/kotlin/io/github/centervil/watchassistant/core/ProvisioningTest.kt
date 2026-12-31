package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProvisioningPolicyTest {
    private val issuedAt = 1_000_000L
    private val active = ProvisioningState(
        code = "ABCD2345EFGH",
        issuedAtMillis = issuedAt,
        failedAttempts = 0,
        locked = false,
    )

    @Test
    fun acceptsValidCodeAndUrlOnlyWhenUnconfigured() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = " http://100.64.0.10:8787/ ",
            nowMillis = issuedAt + 60_000L,
        )
        assertEquals(ProvisioningDecision.ACCEPTED, result.decision)
        assertEquals("http://100.64.0.10:8787", result.normalizedBackendUrl)
        assertNull(result.nextState.code)
        assertEquals(0, result.nextState.failedAttempts)
    }

    @Test
    fun rejectsWhenAlreadyConfiguredEvenWithCorrectCode() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "http://100.64.0.10:8787",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://100.64.0.99:8787",
            nowMillis = issuedAt + 60_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_ALREADY_CONFIGURED, result.decision)
        assertNull(result.normalizedBackendUrl)
        assertEquals(active, result.nextState)
    }

    @Test
    fun rejectsMissingCodeWithoutConsumingAttempt() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "",
            suppliedCode = "",
            suppliedBackendUrl = "http://100.64.0.10:8787",
            nowMillis = issuedAt + 60_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_MISSING_CODE, result.decision)
        assertEquals(active, result.nextState)
    }

    @Test
    fun rejectsExpiredCodeAndClearsIt() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://100.64.0.10:8787",
            nowMillis = issuedAt + ProvisioningPolicy.CODE_TTL_MILLIS + 1L,
        )
        assertEquals(ProvisioningDecision.REJECTED_EXPIRED, result.decision)
        assertNull(result.nextState.code)
        assertNull(result.normalizedBackendUrl)
    }

    @Test
    fun rejectsClockRollbackAsExpired() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://100.64.0.10:8787",
            nowMillis = issuedAt - 1L,
        )
        assertEquals(ProvisioningDecision.REJECTED_EXPIRED, result.decision)
        assertNull(result.nextState.code)
    }

    @Test
    fun wrongCodeCountsAttemptsAndLocksAfterMaxFailures() {
        var state = active
        for (attempt in 1 until ProvisioningPolicy.MAX_FAILED_ATTEMPTS) {
            val result = ProvisioningPolicy.evaluate(
                state = state,
                configuredBackendUrl = "",
                suppliedCode = "WRONGCODE234",
                suppliedBackendUrl = "http://100.64.0.10:8787",
                nowMillis = issuedAt + 60_000L,
            )
            assertEquals(ProvisioningDecision.REJECTED_INVALID_CODE, result.decision)
            assertEquals(attempt, result.nextState.failedAttempts)
            assertNotNull(result.nextState.code)
            state = result.nextState
        }
        val locked = ProvisioningPolicy.evaluate(
            state = state,
            configuredBackendUrl = "",
            suppliedCode = "WRONGCODE234",
            suppliedBackendUrl = "http://100.64.0.10:8787",
            nowMillis = issuedAt + 60_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_LOCKED, locked.decision)
        assertTrue(locked.nextState.locked)
        assertNull(locked.nextState.code)

        val afterLock = ProvisioningPolicy.evaluate(
            state = locked.nextState,
            configuredBackendUrl = "",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://100.64.0.10:8787",
            nowMillis = issuedAt + 60_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_LOCKED, afterLock.decision)
    }

    @Test
    fun invalidUrlDoesNotConsumeValidCode() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "ftp://example.invalid",
            nowMillis = issuedAt + 60_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_INVALID_URL, result.decision)
        assertEquals("ABCD2345EFGH", result.nextState.code)
        assertEquals(0, result.nextState.failedAttempts)
        assertNull(result.normalizedBackendUrl)
    }

    @Test
    fun acceptsIssueAtExactTtlBoundary() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://100.64.0.10:8787",
            nowMillis = issuedAt + ProvisioningPolicy.CODE_TTL_MILLIS,
        )
        assertEquals(ProvisioningDecision.ACCEPTED, result.decision)
    }

    @Test
    fun stateWithoutCodeIsExpiredOrInvalidWithoutLock() {
        val empty = ProvisioningState(null, 0L, 0, false)
        val result = ProvisioningPolicy.evaluate(
            state = empty,
            configuredBackendUrl = "",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://100.64.0.10:8787",
            nowMillis = issuedAt,
        )
        assertEquals(ProvisioningDecision.REJECTED_EXPIRED, result.decision)
        assertFalse(result.nextState.locked)
    }

    @Test
    fun generatesReadableHighEntropyCodes() {
        val first = ProvisioningPolicy.generateCode()
        val second = ProvisioningPolicy.generateCode()
        assertEquals(ProvisioningPolicy.CODE_LENGTH, first.length)
        assertTrue(first.all { it in ProvisioningPolicy.CODE_ALPHABET })
        assertEquals(ProvisioningPolicy.CODE_LENGTH, second.length)
        assertNotEquals(first, second)
    }

    @Test
    fun isConfiguredRequiresNormalizableBackendUrlAndRejectsPlaceholder() {
        assertFalse(ProvisioningPolicy.isConfigured(""))
        assertFalse(ProvisioningPolicy.isConfigured("   "))
        assertFalse(ProvisioningPolicy.isConfigured("http://<Tailscale上のホスト>:8787"))
        assertFalse(ProvisioningPolicy.isConfigured("http://<tailscale-host>:8787"))
        assertFalse(ProvisioningPolicy.isConfigured("not-a-url"))
        assertTrue(ProvisioningPolicy.isConfigured("http://100.64.0.10:8787"))
        assertTrue(ProvisioningPolicy.isConfigured("https://example.invalid/"))
    }

    @Test
    fun acceptsProvisioningWhenSavedBackendUrlIsPlaceholder() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "http://<Tailscale上のホスト>:8787",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://100.64.0.10:8787/",
            nowMillis = issuedAt + 60_000L,
        )
        assertEquals(ProvisioningDecision.ACCEPTED, result.decision)
        assertEquals("http://100.64.0.10:8787", result.normalizedBackendUrl)
    }

    @Test
    fun rejectsPlaceholderUrlSuppliedDuringProvisioningWithoutConsumingCode() {
        val result = ProvisioningPolicy.evaluate(
            state = active,
            configuredBackendUrl = "",
            suppliedCode = "ABCD2345EFGH",
            suppliedBackendUrl = "http://<tailscale-host>:8787",
            nowMillis = issuedAt + 60_000L,
        )
        assertEquals(ProvisioningDecision.REJECTED_INVALID_URL, result.decision)
        assertEquals("ABCD2345EFGH", result.nextState.code)
        assertNull(result.normalizedBackendUrl)
    }
}
