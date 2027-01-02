package io.github.centervil.watchassistant.phone.hub

import android.content.Context
import io.github.centervil.watchassistant.core.ClassifierAuditCodec
import io.github.centervil.watchassistant.core.ClassifierAuditRecord
import io.github.centervil.watchassistant.core.DecisionQueueCodec
import io.github.centervil.watchassistant.core.DecisionQueueItem
import io.github.centervil.watchassistant.core.MuseQueueCodec
import io.github.centervil.watchassistant.core.OutboxCodec
import io.github.centervil.watchassistant.core.OutboxRequest
import io.github.centervil.watchassistant.core.QueuedReply
import io.github.centervil.watchassistant.core.RecentRequestIds

class CompanionHubStore(context: Context) {
    private val prefs = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun loadQueue(): List<QueuedReply> = synchronized(LOCK) {
        MuseQueueCodec.decode(prefs.getString(KEY_QUEUE, "").orEmpty())
    }

    fun updateQueue(transform: (List<QueuedReply>) -> List<QueuedReply>): List<QueuedReply> =
        synchronized(LOCK) {
            val before = MuseQueueCodec.decode(prefs.getString(KEY_QUEUE, "").orEmpty())
            val after = transform(before)
            if (after != before) {
                prefs.edit().putString(KEY_QUEUE, MuseQueueCodec.encode(after)).commit()
            }
            after
        }

    fun loadOutbox(): List<OutboxRequest> = synchronized(LOCK) {
        OutboxCodec.decode(prefs.getString(KEY_OUTBOX, "").orEmpty())
    }

    fun updateOutbox(transform: (List<OutboxRequest>) -> List<OutboxRequest>): List<OutboxRequest> =
        synchronized(LOCK) {
            val before = OutboxCodec.decode(prefs.getString(KEY_OUTBOX, "").orEmpty())
            val after = transform(before)
            if (after != before) {
                prefs.edit().putString(KEY_OUTBOX, OutboxCodec.encode(after)).commit()
            }
            after
        }

    fun loadDecisionQueue(): List<DecisionQueueItem> = synchronized(LOCK) {
        DecisionQueueCodec.decode(prefs.getString(KEY_DECISION_QUEUE, "").orEmpty())
    }

    fun updateDecisionQueue(
        transform: (List<DecisionQueueItem>) -> List<DecisionQueueItem>,
    ): List<DecisionQueueItem> = synchronized(LOCK) {
        val before = DecisionQueueCodec.decode(prefs.getString(KEY_DECISION_QUEUE, "").orEmpty())
        val after = transform(before)
        if (after != before) {
            prefs.edit().putString(KEY_DECISION_QUEUE, DecisionQueueCodec.encode(after)).commit()
        }
        after
    }

    fun loadAuditQueue(): List<ClassifierAuditRecord> = synchronized(LOCK) {
        ClassifierAuditCodec.decode(prefs.getString(KEY_AUDIT_QUEUE, "").orEmpty())
    }

    fun updateAuditQueue(
        transform: (List<ClassifierAuditRecord>) -> List<ClassifierAuditRecord>,
    ): List<ClassifierAuditRecord> = synchronized(LOCK) {
        val before = ClassifierAuditCodec.decode(prefs.getString(KEY_AUDIT_QUEUE, "").orEmpty())
        val after = transform(before)
        if (after != before) {
            prefs.edit().putString(KEY_AUDIT_QUEUE, ClassifierAuditCodec.encode(after)).commit()
        }
        after
    }

    fun recentRequestIds(): List<String> = synchronized(LOCK) {
        prefs.getString(KEY_RECENT_IDS, "").orEmpty().lines().filter { it.isNotBlank() }
    }

    fun recordRequestId(id: String): List<String> = synchronized(LOCK) {
        val before = prefs.getString(KEY_RECENT_IDS, "").orEmpty().lines().filter { it.isNotBlank() }
        val after = RecentRequestIds.add(before, id)
        if (after != before) {
            prefs.edit().putString(KEY_RECENT_IDS, after.joinToString("\n")).commit()
        }
        after
    }

    fun hasPendingWork(): Boolean =
        loadQueue().isNotEmpty() || loadOutbox().isNotEmpty() || loadDecisionQueue().isNotEmpty()

    companion object {
        private const val PREFS_NAME = "companion_hub"
        private const val KEY_QUEUE = "queue"
        private const val KEY_OUTBOX = "outbox"
        private const val KEY_DECISION_QUEUE = "decision_queue"
        private const val KEY_RECENT_IDS = "recent_request_ids"
        private const val KEY_AUDIT_QUEUE = "classifier_audit_queue"
        private val LOCK = Any()
    }
}
