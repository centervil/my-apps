package io.github.centervil.watchassistant.wear.update

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.centervil.watchassistant.wear.logging.EventLogger

/**
 * Wear had no BOOT_COMPLETED receiver, so a watch reboot never resumed
 * update checks unless the app was opened manually (#298).
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val logger = EventLogger(context)
        logger.log("boot_received")
        UpdateScheduler.enqueuePeriodic(context, logger)
        UpdateScheduler.enqueueImmediate(context, logger)
        VersionReporter.reportWear(context, logger, trigger = "boot")
    }
}
