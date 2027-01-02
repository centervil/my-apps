package io.github.centervil.watchassistant.phone.hub

import android.content.Context
import io.github.centervil.watchassistant.core.ClassifierAuditQueuePolicy
import io.github.centervil.watchassistant.core.ClassifierAuditRecord
import io.github.centervil.watchassistant.core.CompanionEvents
import io.github.centervil.watchassistant.core.auditActionLabel
import io.github.centervil.watchassistant.phone.backend.HttpBackendClient
import io.github.centervil.watchassistant.core.DecisionQueueItem
import io.github.centervil.watchassistant.core.DecisionQueuePolicy
import io.github.centervil.watchassistant.core.RouteDecision
import io.github.centervil.watchassistant.core.SmallClassifier
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.settings.CompanionSettings

sealed interface ThreeStageOutcome {
    /** Stage 2 executed locally; caller delivers the action. */
    data class Executed(val decision: RouteDecision) : ThreeStageOutcome

    /** Abstained into the decision queue; hub owns decide/execute/dispatch. */
    data object Queued : ThreeStageOutcome

    /** Decision service not provisioned yet: legacy direct /api/chat. */
    data object Legacy : ThreeStageOutcome
}

/**
 * Stages 2-3 entry for utterances the rule router sent to AskBackend.
 * The classifier never dispatches by itself; abstentions wait in the
 * persistent decision queue and reach Muse only after a decision.
 */
object ThreeStageGate {
    fun enter(
        context: Context,
        logger: EventLogger,
        store: CompanionHubStore,
        settings: CompanionSettings,
        requestId: String,
        source: String,
        text: String,
        utteredAtEpochMs: Long = System.currentTimeMillis(),
    ): ThreeStageOutcome {
        val classified = SmallClassifier.classify(text)
        val executable = SmallClassifier.executableDecision(text)
        // Improvement-loop record (#346): input + classifier output + action.
        // Background only; upload failure keeps the local queue for retry.
        store.updateAuditQueue { items ->
            ClassifierAuditQueuePolicy.addRecord(
                items,
                ClassifierAuditRecord(
                    requestId = requestId, source = source, text = text,
                    classifierLabel = classified.label, confidence = classified.confidence,
                    executedAction = executable?.auditActionLabel(),
                    utteredAtEpochMs = utteredAtEpochMs,
                ),
                System.currentTimeMillis(),
            )
        }
        AuditUploader.tryUpload(context, store, settings)
        if (executable != null) {
            logger.log(
                CompanionEvents.CLASSIFIER_EXECUTED,
                meta = mapOf(
                    "requestId" to requestId,
                    "source" to source,
                    "label" to classified.label,
                    "confidence" to "%.3f".format(classified.confidence),
                ),
            )
            return ThreeStageOutcome.Executed(executable)
        }
        logger.log(
            CompanionEvents.CLASSIFIER_ABSTAINED,
            meta = mapOf(
                "requestId" to requestId,
                "source" to source,
                "label" to classified.label,
                "confidence" to "%.3f".format(classified.confidence),
            ),
        )
        if (!settings.isDecisionConfigured()) {
            logger.log(
                CompanionEvents.DECISION_NOT_CONFIGURED,
                meta = mapOf("requestId" to requestId, "source" to source),
            )
            return ThreeStageOutcome.Legacy
        }
        store.updateDecisionQueue { items ->
            DecisionQueuePolicy.enqueue(
                items,
                DecisionQueueItem(
                    requestId = requestId,
                    source = source,
                    text = text,
                    utteredAtEpochMs = utteredAtEpochMs,
                    nextAttemptAtEpochMs = utteredAtEpochMs,
                ),
            )
        }
        logger.log(
            CompanionEvents.DECISION_QUEUED,
            meta = mapOf(
                "requestId" to requestId,
                "source" to source,
                "textLen" to text.length.toString(),
            ),
        )
        CompanionHubService.start(context.applicationContext)
        return ThreeStageOutcome.Queued
    }
}
