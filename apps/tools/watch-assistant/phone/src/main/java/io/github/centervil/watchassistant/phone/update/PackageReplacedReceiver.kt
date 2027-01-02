package io.github.centervil.watchassistant.phone.update

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.phone.logging.EventLogger

/**
 * Runs right after this package is replaced by an update. Re-registers
 * the periodic update check, kicks an immediate check, and reports the
 * new version as reach proof (#298). Without this, an updated build
 * that is never opened manually would never resume checking.
 */
class PackageReplacedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        val logger = EventLogger(context)
        logger.log(AssistantEvents.UPDATE_PACKAGE_REPLACED)
        UpdateScheduler.enqueuePeriodic(context, logger)
        UpdateScheduler.enqueueImmediate(context, logger)
        val pending = goAsync()
        Thread {
            try {
                VersionReporter.reportPhone(context, logger, trigger = "package_replaced")
            } finally {
                pending.finish()
            }
        }.apply { isDaemon = true; name = "version-report" }.start()
    }
}
