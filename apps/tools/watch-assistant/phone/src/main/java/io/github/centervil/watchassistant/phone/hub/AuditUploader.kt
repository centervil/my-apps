package io.github.centervil.watchassistant.phone.hub

import android.content.Context
import io.github.centervil.watchassistant.phone.backend.HttpBackendClient
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import java.util.concurrent.atomic.AtomicBoolean

/** Background-only upload of classifier audit records (#346). No UI. */
object AuditUploader {
    private val running = AtomicBoolean(false)

    fun tryUpload(context: Context, store: CompanionHubStore, settings: CompanionSettings) {
        if (!settings.isConfigured()) return
        if (!running.compareAndSet(false, true)) return
        Thread {
            try {
                val records = store.loadAuditQueue()
                if (records.isEmpty()) return@Thread
                val client = HttpBackendClient(settings.normalizedBackendUrl(), settings.apiToken)
                if (client.postClassifierAudit(records)) {
                    val sent = records.map { it.requestId }.toSet()
                    store.updateAuditQueue { items -> items.filterNot { it.requestId in sent } }
                }
            } catch (_: Throwable) {
                // Keep queue; next utterance retries.
            } finally {
                running.set(false)
            }
        }.apply { isDaemon = true; name = "classifier-audit-upload" }.start()
    }
}
