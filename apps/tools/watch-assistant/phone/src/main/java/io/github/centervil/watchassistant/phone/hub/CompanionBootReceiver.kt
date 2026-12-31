package io.github.centervil.watchassistant.phone.hub

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.centervil.watchassistant.phone.logging.EventLogger

class CompanionBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        EventLogger(context).log("boot_received")
        CompanionHubService.startIfNeeded(context)
    }
}
