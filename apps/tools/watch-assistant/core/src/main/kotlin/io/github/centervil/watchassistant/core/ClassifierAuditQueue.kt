package io.github.centervil.watchassistant.core

data class ClassifierAuditRecord(
    val requestId: String,
    val source: String,
    val text: String,
    val classifierLabel: String,
    val confidence: Double,
    val executedAction: String?, // executed action type or null / abstained
    val utteredAtEpochMs: Long,
    val followupWithin60s: Boolean = false,
)

object ClassifierAuditQueuePolicy {
    const val MAX_ITEMS = 500
    const val RETENTION_MILLIS = 30L * 24L * 60L * 60L * 1000L // 30 days
    const val FOLLOWUP_WINDOW_MILLIS = 60L * 1000L // 60 seconds

    fun addRecord(
        items: List<ClassifierAuditRecord>,
        record: ClassifierAuditRecord,
        now: Long,
    ): List<ClassifierAuditRecord> {
        val cleanId = record.requestId.trim()
        if (cleanId.isEmpty()) return items

        val updatedItems = if (items.isNotEmpty()) {
            val last = items.last()
            if (record.utteredAtEpochMs - last.utteredAtEpochMs <= FOLLOWUP_WINDOW_MILLIS) {
                items.dropLast(1) + last.copy(followupWithin60s = true)
            } else {
                items
            }
        } else {
            items
        }

        val filtered = updatedItems.filterNot { it.requestId == cleanId }
        val next = filtered + record
        return expireAndTrim(next, now)
    }

    fun expireAndTrim(items: List<ClassifierAuditRecord>, now: Long): List<ClassifierAuditRecord> {
        val notExpired = items.filter { now - it.utteredAtEpochMs < RETENTION_MILLIS }
        return if (notExpired.size <= MAX_ITEMS) {
            notExpired
        } else {
            notExpired.sortedBy { it.utteredAtEpochMs }.takeLast(MAX_ITEMS)
        }
    }
}

/** Classifier label for an executed route decision (audit record field). */
fun RouteDecision.auditActionLabel(): String = when (this) {
    is RouteDecision.SetTimer -> "timer"
    is RouteDecision.SetAlarm -> "alarm"
    is RouteDecision.Stopwatch -> "stopwatch"
    RouteDecision.QueryTime -> "time"
    RouteDecision.QueryDate -> "date"
    RouteDecision.QueryBattery -> "battery"
    RouteDecision.OpenFlashlight -> "flashlight"
    else -> "other"
}

object ClassifierAuditCodec {
    private const val VERSION = "v1"
    private const val FIELD_COUNT = 9

    fun encode(items: List<ClassifierAuditRecord>): String =
        items.joinToString("\n") { r ->
            listOf(
                VERSION, enc(r.requestId), enc(r.source), enc(r.text),
                enc(r.classifierLabel), r.confidence.toString(),
                enc(r.executedAction ?: ""), r.utteredAtEpochMs.toString(),
                if (r.followupWithin60s) "1" else "0",
            ).joinToString("\t")
        }

    fun decode(raw: String): List<ClassifierAuditRecord> {
        if (raw.isBlank()) return emptyList()
        return raw.lines().mapNotNull { line ->
            if (line.isBlank()) return@mapNotNull null
            val p = line.split('\t')
            if (p.size != FIELD_COUNT || p[0] != VERSION) return@mapNotNull null
            try {
                val id = dec(p[1]); val text = dec(p[3])
                if (id.isEmpty() || text.isEmpty()) return@mapNotNull null
                ClassifierAuditRecord(
                    requestId = id, source = dec(p[2]), text = text,
                    classifierLabel = dec(p[4]),
                    confidence = p[5].toDoubleOrNull() ?: return@mapNotNull null,
                    executedAction = dec(p[6]).ifEmpty { null },
                    utteredAtEpochMs = p[7].toLong(),
                    followupWithin60s = p[8] == "1",
                )
            } catch (_: Throwable) { null }
        }
    }

    private fun enc(v: String): String =
        java.util.Base64.getUrlEncoder().withoutPadding()
            .encodeToString(v.toByteArray(Charsets.UTF_8))

    private fun dec(v: String): String =
        if (v.isEmpty()) "" else String(java.util.Base64.getUrlDecoder().decode(v), Charsets.UTF_8)
}
