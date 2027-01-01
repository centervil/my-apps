package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Test

class TailnetControlProtocolTest {
    @Test
    fun testProtocolActions() {
        assertEquals("io.github.centervil.watchassistant.action.TAILNET_ON_REQUEST", TailnetControlProtocol.ACTION_TAILNET_ON_REQUEST)
        assertEquals("io.github.centervil.watchassistant.action.TAILNET_RESTORE_REQUEST", TailnetControlProtocol.ACTION_TAILNET_RESTORE_REQUEST)
        assertEquals("com.tailscale.ipn", TailnetControlProtocol.TAILSCALE_PACKAGE)
    }
}
