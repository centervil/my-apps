package io.github.centervil.watchassistant.wear.update

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.wear.logging.EventLogger

/**
 * Runs right after this package is replaced by an update. Re-registers
 * the periodic update check, kicks an immediate check, and reports the
 * new version to the phone as reach proof (#298).
 */
class PackageReplacedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        val logger = EventLogger(context)
        logger.log(AssistantEvents.UPDATE_PACKAGE_REPLACED)
        UpdateScheduler.enqueuePeriodic(context, logger)
        UpdateScheduler.enqueueImmediate(context, logger)
        VersionReporter.reportWear(context, logger, trigger = "package_replaced")
    }
}
