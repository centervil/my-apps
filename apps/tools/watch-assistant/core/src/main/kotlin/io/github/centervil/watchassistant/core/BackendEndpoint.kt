package io.github.centervil.watchassistant.core

import java.net.URLEncoder

object BackendEndpoint {
    fun normalizeBaseUrl(raw: String): String? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        if (trimmed.any { it.isWhitespace() }) return null
        if ('<' in trimmed || '>' in trimmed) return null
        val lower = trimmed.lowercase()
        if (!lower.startsWith("http://") && !lower.startsWith("https://")) return null
        val afterScheme = trimmed.substringAfter("://")
        val hostPart = afterScheme
            .substringBefore('/')
            .substringBefore('?')
            .substringBefore('#')
        if (hostPart.isEmpty()) return null
        if (hostPart.startsWith(":")) return null
        return trimmed.trimEnd('/')
    }

    fun chatUrl(baseUrl: String): String =
        normalizeBaseUrl(baseUrl)?.let { "$it${CompanionProtocol.PATH_CHAT}" } ?: ""

    fun queueItemUrl(baseUrl: String, queueId: String): String {
        val base = normalizeBaseUrl(baseUrl) ?: return ""
        val id = queueId.trim()
        if (id.isEmpty()) return ""
        val encoded = URLEncoder.encode(id, Charsets.UTF_8.name())
        return "$base${CompanionProtocol.PATH_QUEUE_ITEM}?id=$encoded"
    }

    fun queueAckUrl(baseUrl: String): String =
        normalizeBaseUrl(baseUrl)?.let { "$it${CompanionProtocol.PATH_QUEUE_ACK}" } ?: ""

    fun classifierAuditUrl(baseUrl: String): String =
        normalizeBaseUrl(baseUrl)?.let { "$it${CompanionProtocol.PATH_CLASSIFIER_AUDIT}" } ?: ""

    fun versionReportUrl(baseUrl: String): String =
        normalizeBaseUrl(baseUrl)?.let { "$it${CompanionProtocol.PATH_VERSION_REPORT_API}" } ?: ""
}
