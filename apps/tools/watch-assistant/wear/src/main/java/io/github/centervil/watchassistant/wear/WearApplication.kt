package io.github.centervil.watchassistant.wear

import android.app.Application
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.update.UpdateScheduler

/**
 * Registers the periodic update check on every process start, whichever
 * entry point (activity, tile, complication, boot, package replaced)
 * created the process. Registration used to depend on MainActivity
 * only, so a watch app that was never opened after install never
 * checked for updates at all (#298).
 */
class WearApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        UpdateScheduler.enqueuePeriodic(this, EventLogger(this))
    }
}
