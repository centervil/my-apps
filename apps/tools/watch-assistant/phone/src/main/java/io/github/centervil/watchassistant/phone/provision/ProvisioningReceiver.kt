package io.github.centervil.watchassistant.phone.provision

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.centervil.watchassistant.phone.logging.EventLogger

class ProvisioningReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action != ACTION_PROVISION) return
        val logger = EventLogger(context)
        ProvisioningManager(context, logger).handleIntent(intent)
    }

    companion object {
        const val ACTION_PROVISION =
            "io.github.centervil.watchassistant.action.PROVISION"
    }
}
