package io.github.centervil.watchassistant.core

object BackendEndpoint {
    fun normalizeBaseUrl(raw: String): String? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        if (trimmed.any { it.isWhitespace() }) return null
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

    fun requestUrl(baseUrl: String): String {
        return normalizeBaseUrl(baseUrl)?.let { "$it${AssistantProtocol.PATH_REQUEST}" } ?: ""
    }
}
