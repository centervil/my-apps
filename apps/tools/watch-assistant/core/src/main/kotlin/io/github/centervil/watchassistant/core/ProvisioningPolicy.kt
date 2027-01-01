package io.github.centervil.watchassistant.core

import java.security.MessageDigest
import java.security.SecureRandom

data class ProvisioningState(
    val code: String?,
    val issuedAtMillis: Long,
    val failedAttempts: Int,
    val locked: Boolean,
)

enum class ProvisioningDecision {
    ACCEPTED,
    REJECTED_ALREADY_CONFIGURED,
    REJECTED_LOCKED,
    REJECTED_EXPIRED,
    REJECTED_MISSING_CODE,
    REJECTED_INVALID_CODE,
    REJECTED_INVALID_URL,
}

data class ProvisioningResult(
    val decision: ProvisioningDecision,
    val nextState: ProvisioningState,
    val normalizedBackendUrl: String? = null,
    val normalizedDecisionUrl: String? = null,
    val decisionToken: String? = null,
)

object ProvisioningPolicy {
    const val CODE_LENGTH = 12
    const val CODE_TTL_MILLIS = 10L * 60 * 1000
    const val MAX_FAILED_ATTEMPTS = 5
    const val CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

    private val random = SecureRandom()

    fun isConfigured(backendUrl: String): Boolean =
        BackendEndpoint.normalizeBaseUrl(backendUrl) != null

    fun isDecisionConfigured(decisionUrl: String, decisionToken: String): Boolean =
        BackendEndpoint.normalizeBaseUrl(decisionUrl) != null && decisionToken.isNotBlank()

    /** A provisioning code is issued while either endpoint is unconfigured. */
    fun needsCode(
        backendUrl: String,
        decisionUrl: String,
        decisionToken: String,
    ): Boolean = !isConfigured(backendUrl) || !isDecisionConfigured(decisionUrl, decisionToken)

    fun generateCode(): String {
        val builder = StringBuilder(CODE_LENGTH)
        repeat(CODE_LENGTH) {
            builder.append(CODE_ALPHABET[random.nextInt(CODE_ALPHABET.length)])
        }
        return builder.toString()
    }

    fun newState(nowMillis: Long, code: String = generateCode()): ProvisioningState =
        ProvisioningState(
            code = code,
            issuedAtMillis = nowMillis,
            failedAttempts = 0,
            locked = false,
        )

    fun isCodeValid(state: ProvisioningState, nowMillis: Long): Boolean {
        val code = state.code ?: return false
        if (code.isBlank()) return false
        if (state.locked) return false
        if (nowMillis < state.issuedAtMillis) return false
        return nowMillis - state.issuedAtMillis <= CODE_TTL_MILLIS
    }

    fun evaluate(
        state: ProvisioningState,
        configuredBackendUrl: String,
        suppliedCode: String?,
        suppliedBackendUrl: String?,
        nowMillis: Long,
    ): ProvisioningResult {
        if (isConfigured(configuredBackendUrl)) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_ALREADY_CONFIGURED,
                nextState = state,
            )
        }
        if (state.locked) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_LOCKED,
                nextState = state,
            )
        }
        if (!isCodeValid(state, nowMillis)) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_EXPIRED,
                nextState = state.copy(code = null, issuedAtMillis = 0L, failedAttempts = 0),
            )
        }
        val expectedCode = state.code.orEmpty()
        val supplied = suppliedCode.orEmpty().trim()
        if (supplied.isEmpty()) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_MISSING_CODE,
                nextState = state,
            )
        }
        val codeMatches = MessageDigest.isEqual(
            expectedCode.toByteArray(Charsets.UTF_8),
            supplied.toByteArray(Charsets.UTF_8),
        )
        if (!codeMatches) {
            val attempts = state.failedAttempts + 1
            if (attempts >= MAX_FAILED_ATTEMPTS) {
                return ProvisioningResult(
                    decision = ProvisioningDecision.REJECTED_LOCKED,
                    nextState = ProvisioningState(
                        code = null,
                        issuedAtMillis = 0L,
                        failedAttempts = 0,
                        locked = true,
                    ),
                )
            }
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_INVALID_CODE,
                nextState = state.copy(failedAttempts = attempts),
            )
        }
        val normalizedUrl = BackendEndpoint.normalizeBaseUrl(suppliedBackendUrl.orEmpty())
        if (normalizedUrl == null) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_INVALID_URL,
                nextState = state,
            )
        }
        return ProvisioningResult(
            decision = ProvisioningDecision.ACCEPTED,
            nextState = ProvisioningState(
                code = null,
                issuedAtMillis = 0L,
                failedAttempts = 0,
                locked = false,
            ),
            normalizedBackendUrl = normalizedUrl,
        )
    }

    /**
     * Accepts decision-service settings (URL + per-caller token) under the
     * same one-time code rules, including on devices whose backend URL is
     * already configured. A supplied backend URL that differs from the
     * configured one is rejected so this path cannot retarget the backend.
     */
    fun evaluateDecision(
        state: ProvisioningState,
        configuredBackendUrl: String,
        suppliedCode: String?,
        suppliedBackendUrl: String?,
        suppliedDecisionUrl: String?,
        suppliedDecisionToken: String?,
        nowMillis: Long,
    ): ProvisioningResult {
        if (isConfigured(configuredBackendUrl) && !suppliedBackendUrl.isNullOrBlank()) {
            val supplied = BackendEndpoint.normalizeBaseUrl(suppliedBackendUrl)
            val configured = BackendEndpoint.normalizeBaseUrl(configuredBackendUrl)
            if (supplied != configured) {
                return ProvisioningResult(
                    decision = ProvisioningDecision.REJECTED_ALREADY_CONFIGURED,
                    nextState = state,
                )
            }
        }
        if (state.locked) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_LOCKED,
                nextState = state,
            )
        }
        if (!isCodeValid(state, nowMillis)) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_EXPIRED,
                nextState = state.copy(code = null, issuedAtMillis = 0L, failedAttempts = 0),
            )
        }
        val supplied = suppliedCode.orEmpty().trim()
        if (supplied.isEmpty()) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_MISSING_CODE,
                nextState = state,
            )
        }
        val codeMatches = MessageDigest.isEqual(
            state.code.orEmpty().toByteArray(Charsets.UTF_8),
            supplied.toByteArray(Charsets.UTF_8),
        )
        if (!codeMatches) {
            val attempts = state.failedAttempts + 1
            if (attempts >= MAX_FAILED_ATTEMPTS) {
                return ProvisioningResult(
                    decision = ProvisioningDecision.REJECTED_LOCKED,
                    nextState = ProvisioningState(
                        code = null,
                        issuedAtMillis = 0L,
                        failedAttempts = 0,
                        locked = true,
                    ),
                )
            }
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_INVALID_CODE,
                nextState = state.copy(failedAttempts = attempts),
            )
        }
        val normalizedDecisionUrl = BackendEndpoint.normalizeBaseUrl(suppliedDecisionUrl.orEmpty())
        val token = suppliedDecisionToken.orEmpty().trim()
        if (normalizedDecisionUrl == null || token.isEmpty()) {
            return ProvisioningResult(
                decision = ProvisioningDecision.REJECTED_INVALID_URL,
                nextState = state,
            )
        }
        val normalizedBackendUrl = if (isConfigured(configuredBackendUrl)) {
            null
        } else {
            suppliedBackendUrl?.takeIf { it.isNotBlank() }
                ?.let { BackendEndpoint.normalizeBaseUrl(it) }
        }
        return ProvisioningResult(
            decision = ProvisioningDecision.ACCEPTED,
            nextState = ProvisioningState(
                code = null,
                issuedAtMillis = 0L,
                failedAttempts = 0,
                locked = false,
            ),
            normalizedBackendUrl = normalizedBackendUrl,
            normalizedDecisionUrl = normalizedDecisionUrl,
            decisionToken = token,
        )
    }
}
