package io.github.centervil.watchassistant.phone.provision

import android.content.Context
import android.util.Log
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.ProvisioningDecision
import io.github.centervil.watchassistant.core.ProvisioningPolicy
import io.github.centervil.watchassistant.core.ProvisioningState
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.settings.CompanionSettings

class ProvisioningManager(
    context: Context,
    private val logger: EventLogger,
) {
    private val appContext = context.applicationContext
    private val settings = CompanionSettings(appContext)

    fun ensureCode(nowMillis: Long = System.currentTimeMillis()) {
        if (!ProvisioningPolicy.needsCode(
                settings.backendUrl,
                settings.decisionBaseUrl,
                settings.decisionToken,
            )
        ) {
            if (settings.provisioningCode != null || settings.provisioningLocked) {
                settings.saveProvisioningState(null, 0L, 0, false)
            }
            return
        }
        val state = loadState()
        if (state.locked) return
        val active = if (ProvisioningPolicy.isCodeValid(state, nowMillis)) {
            state
        } else {
            val fresh = ProvisioningPolicy.newState(nowMillis)
            persist(fresh)
            logger.log(
                AssistantEvents.PROVISIONING_CODE_ISSUED,
                meta = mapOf(
                    "ttlSeconds" to (ProvisioningPolicy.CODE_TTL_MILLIS / 1000L).toString(),
                    "maxAttempts" to ProvisioningPolicy.MAX_FAILED_ATTEMPTS.toString(),
                ),
            )
            fresh
        }
        Log.i(TAG, "provisioning_code=${active.code} ttl_seconds=${ProvisioningPolicy.CODE_TTL_MILLIS / 1000L}")
    }

    fun handleIntent(intent: android.content.Intent?) {
        val suppliedCode = intent?.getStringExtra(EXTRA_CODE)
        val suppliedUrl = intent?.getStringExtra(EXTRA_BACKEND_URL)
        val suppliedDecisionUrl = intent?.getStringExtra(EXTRA_DECISION_URL)
        val suppliedDecisionToken = intent?.getStringExtra(EXTRA_DECISION_TOKEN)
        val result = if (!suppliedDecisionUrl.isNullOrBlank() || !suppliedDecisionToken.isNullOrBlank()) {
            ProvisioningPolicy.evaluateDecision(
                state = loadState(),
                configuredBackendUrl = settings.backendUrl,
                suppliedCode = suppliedCode,
                suppliedBackendUrl = suppliedUrl,
                suppliedDecisionUrl = suppliedDecisionUrl,
                suppliedDecisionToken = suppliedDecisionToken,
                nowMillis = System.currentTimeMillis(),
            )
        } else {
            ProvisioningPolicy.evaluate(
                state = loadState(),
                configuredBackendUrl = settings.backendUrl,
                suppliedCode = suppliedCode,
                suppliedBackendUrl = suppliedUrl,
                nowMillis = System.currentTimeMillis(),
            )
        }
        persist(result.nextState)
        if (result.decision == ProvisioningDecision.ACCEPTED) {
            result.normalizedBackendUrl?.let { settings.save(it, settings.apiToken) }
            val decisionUrl = result.normalizedDecisionUrl
            val decisionToken = result.decisionToken
            if (decisionUrl != null && decisionToken != null) {
                settings.saveDecision(decisionUrl, decisionToken)
            }
        }
        val status = result.decision.name.lowercase()
        logger.log(AssistantEvents.PROVISIONING_RESULT, meta = mapOf("status" to status))
        Log.i(TAG, "provisioning_result=$status")
    }

    private fun loadState(): ProvisioningState =
        ProvisioningState(
            code = settings.provisioningCode,
            issuedAtMillis = settings.provisioningIssuedAtMillis,
            failedAttempts = settings.provisioningFailedAttempts,
            locked = settings.provisioningLocked,
        )

    private fun persist(state: ProvisioningState) {
        settings.saveProvisioningState(
            code = state.code,
            issuedAtMillis = state.issuedAtMillis,
            failedAttempts = state.failedAttempts,
            locked = state.locked,
        )
    }

    companion object {
        const val TAG = "WatchAssistantProvisioning"
        const val EXTRA_CODE = "code"
        const val EXTRA_BACKEND_URL = "backend_url"
        const val EXTRA_DECISION_URL = "decision_url"
        const val EXTRA_DECISION_TOKEN = "decision_token"
    }
}
