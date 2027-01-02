package io.github.centervil.watchassistant.phone.hub

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.update.UpdateScheduler

class CompanionBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val logger = EventLogger(context)
        logger.log("boot_received")
        UpdateScheduler.enqueuePeriodic(context, logger)
        UpdateScheduler.enqueueImmediate(context, logger)
        CompanionHubService.startIfNeeded(context)
    }
}
