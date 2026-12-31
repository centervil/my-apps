package io.github.centervil.watchassistant.core

enum class AssistSessionTarget(val logValue: String) {
    WEAR("wear"),
    PHONE("phone"),
}

enum class AssistSessionCleanup(val logValue: String) {
    FINISH("finish"),
    HIDE("hide"),
}

enum class AssistLaunchOutcome {
    LAUNCHED,
    FAILED,
}

data class AssistNewSessionDecision(
    val shouldLaunchActivity: Boolean,
    val shouldDisableUiOnCreate: Boolean,
)

data class AssistShowDecision(
    val shouldLaunchActivity: Boolean,
)

interface AssistSessionActions {
    fun disableUi()
    fun logShow(showFlags: Int, showCount: Int)
    fun launchActivity()
    fun logLaunchSuccess(showCount: Int)
    fun logLaunchFailure(reason: String, showCount: Int)
    fun finishSession()
    fun hideSession()
}

object AssistSessionPolicy {
    fun onNewSession(): AssistNewSessionDecision = AssistNewSessionDecision(
        shouldLaunchActivity = false,
        shouldDisableUiOnCreate = true,
    )

    fun onShow(
        showCount: Int,
        alreadyFinished: Boolean = false,
    ): AssistShowDecision = AssistShowDecision(
        shouldLaunchActivity = true,
    )

    fun cleanupAfterLaunch(
        outcome: AssistLaunchOutcome,
        finishSupported: Boolean = true,
    ): AssistSessionCleanup = if (finishSupported) {
        AssistSessionCleanup.FINISH
    } else {
        AssistSessionCleanup.HIDE
    }

    fun showMeta(
        target: AssistSessionTarget,
        showFlags: Int,
        hasArgs: Boolean,
        showCount: Int,
    ): Map<String, String> = mapOf(
        "target" to target.logValue,
        "showFlags" to showFlags.toString(),
        "hasArgs" to hasArgs.toString(),
        "showCount" to showCount.toString(),
    )

    fun launchSuccessMeta(
        target: AssistSessionTarget,
        action: String,
        showCount: Int,
    ): Map<String, String> = mapOf(
        "target" to target.logValue,
        "action" to action,
        "showCount" to showCount.toString(),
    )

    fun launchFailureMeta(
        target: AssistSessionTarget,
        reason: String,
        showCount: Int,
    ): Map<String, String> = mapOf(
        "target" to target.logValue,
        "reason" to reason.ifBlank { "unknown" },
        "showCount" to showCount.toString(),
    )
}

class AssistSessionHandler(
    private val actions: AssistSessionActions,
) {
    var showCount: Int = 0
        private set

    var finished: Boolean = false
        private set

    fun onCreate() {
        val decision = AssistSessionPolicy.onNewSession()
        if (decision.shouldDisableUiOnCreate) {
            actions.disableUi()
        }
    }

    fun onShow(showFlags: Int) {
        showCount += 1
        val currentCount = showCount
        actions.logShow(showFlags = showFlags, showCount = currentCount)
        val decision = AssistSessionPolicy.onShow(
            showCount = currentCount,
            alreadyFinished = finished,
        )
        var outcome = AssistLaunchOutcome.FAILED
        if (decision.shouldLaunchActivity) {
            try {
                actions.launchActivity()
                outcome = AssistLaunchOutcome.LAUNCHED
                actions.logLaunchSuccess(showCount = currentCount)
            } catch (t: Throwable) {
                val reason = t.javaClass.simpleName.ifBlank { "Throwable" }
                actions.logLaunchFailure(reason = reason, showCount = currentCount)
            }
        }
        when (AssistSessionPolicy.cleanupAfterLaunch(outcome, finishSupported = true)) {
            AssistSessionCleanup.FINISH -> {
                try {
                    actions.finishSession()
                    finished = true
                } catch (_: Throwable) {
                    try {
                        actions.hideSession()
                    } catch (_: Throwable) {
                    }
                }
            }
            AssistSessionCleanup.HIDE -> {
                try {
                    actions.hideSession()
                } catch (_: Throwable) {
                }
            }
        }
    }
}
