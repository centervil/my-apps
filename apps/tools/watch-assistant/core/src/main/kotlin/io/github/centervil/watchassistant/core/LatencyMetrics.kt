package io.github.centervil.watchassistant.core

data class ListenStartLatency(
    val totalMs: Long,
    val permissionWaitMs: Long,
    val excludingPermissionMs: Long,
)

object ListenLatencyMetrics {
    fun listenStart(
        now: Long,
        launchStartedAt: Long,
        permissionReadyAt: Long,
    ): ListenStartLatency {
        val total = (now - launchStartedAt).coerceAtLeast(0L)
        val permissionWait = (permissionReadyAt - launchStartedAt).coerceIn(0L, total)
        return ListenStartLatency(
            totalMs = total,
            permissionWaitMs = permissionWait,
            excludingPermissionMs = total - permissionWait,
        )
    }
}
