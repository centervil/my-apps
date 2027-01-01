package io.github.centervil.watchassistant.core

data class ProvisioningDecisionState(
    val backendConfigured: Boolean,
    val decisionConfigured: Boolean,
)

object ProvisioningPolicyExt {
    fun canProvision(backendConfigured: Boolean, decisionConfigured: Boolean): Boolean {
        return !backendConfigured || !decisionConfigured
    }
}
