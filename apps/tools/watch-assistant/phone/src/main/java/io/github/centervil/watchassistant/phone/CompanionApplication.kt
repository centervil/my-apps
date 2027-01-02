package io.github.centervil.watchassistant.phone

import android.app.Application
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.update.UpdateScheduler

/**
 * Registers the periodic update check on every process start, whichever
 * entry point (activity, listener service, boot, package replaced)
 * created the process. Registration used to depend on MainActivity or
 * BOOT_COMPLETED only, so a companion that was never opened after a
 * manual install never checked for updates at all (#298).
 */
class CompanionApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        UpdateScheduler.enqueuePeriodic(this, EventLogger(this))
    }
}
