package io.github.centervil.watchassistant.phone.update

import android.content.Context
import androidx.work.Worker
import androidx.work.WorkerParameters
import io.github.centervil.watchassistant.core.UpdateCheckOutcome
import io.github.centervil.watchassistant.core.UpdatePolicy
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.settings.CompanionSettings

class UpdateCheckWorker(
    appContext: Context,
    workerParams: WorkerParameters,
) : Worker(appContext, workerParams) {

    override fun doWork(): Result {
        val logger = EventLogger(applicationContext)
        val updateManager = UpdateManager(applicationContext, logger)
        return try {
            val outcome = updateManager.runCheckSynchronous(
                trigger = "periodic_worker",
                isForeground = false,
            )
            when (outcome) {
                UpdateCheckOutcome.FAILED -> Result.retry()
                UpdateCheckOutcome.SKIPPED_THROTTLED -> {
                    val settings = CompanionSettings(applicationContext)
                    val remaining = UpdatePolicy.remainingFailureRetryDelayMillis(
                        nowMillis = System.currentTimeMillis(),
                        lastSuccessMillis = settings.lastUpdateSuccessMillis,
                        lastFailureMillis = settings.lastUpdateFailureMillis,
                    )
                    if (remaining != null) {
                        UpdateScheduler.enqueueRetry(applicationContext, remaining, logger)
                    }
                    Result.success()
                }
                else -> Result.success()
            }
        } catch (t: Throwable) {
            logger.log(
                "update_worker_failed",
                meta = mapOf("error" to t.javaClass.simpleName),
            )
            Result.retry()
        } finally {
            updateManager.shutdown()
        }
    }
}
