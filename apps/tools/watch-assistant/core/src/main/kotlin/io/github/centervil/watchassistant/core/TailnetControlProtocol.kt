package io.github.centervil.watchassistant.core

/**
 * Broadcast contract with the phone's Tasker tasks for temporary tailnet
 * activation while decision-queue items are pending. The companion only
 * sends these broadcasts; Tasker owns the wasOn check and the Tailscale
 * CONNECT_VPN / DISCONNECT_VPN automation intents, and must only
 * disconnect a session it connected itself. Setup procedure and XML
 * example: docs/issues/343/design.md.
 */
object TailnetControlProtocol {
    const val ACTION_TAILNET_ON_REQUEST =
        "io.github.centervil.watchassistant.action.TAILNET_ON_REQUEST"
    const val ACTION_TAILNET_RESTORE_REQUEST =
        "io.github.centervil.watchassistant.action.TAILNET_RESTORE_REQUEST"
    const val TAILSCALE_PACKAGE = "com.tailscale.ipn"
    const val TAILSCALE_CONNECT_ACTIVITY = "com.tailscale.ipn.AutomationActivity"
    const val ACTION_CONNECT_VPN = "com.tailscale.ipn.CONNECT_VPN"
    const val ACTION_DISCONNECT_VPN = "com.tailscale.ipn.DISCONNECT_VPN"
}
