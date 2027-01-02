package io.github.centervil.watchassistant.phone.update

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.phone.logging.EventLogger
import java.util.concurrent.TimeUnit

object UpdateScheduler {
    const val UNIQUE_WORK_NAME = "periodic_update_check"
    const val RETRY_WORK_NAME = "update_retry_check"
    const val IMMEDIATE_WORK_NAME = "immediate_update_check"

    fun enqueuePeriodic(context: Context, logger: EventLogger? = null) {
        try {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = PeriodicWorkRequestBuilder<UpdateCheckWorker>(1, TimeUnit.HOURS)
                .setConstraints(constraints)
                .setBackoffCriteria(
                    BackoffPolicy.EXPONENTIAL,
                    AssistantProtocol.UPDATE_FAILURE_RETRY_INTERVAL_MILLIS,
                    TimeUnit.MILLISECONDS,
                )
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
                UNIQUE_WORK_NAME,
                ExistingPeriodicWorkPolicy.UPDATE,
                request,
            )
        } catch (t: Throwable) {
            logger?.log(
                "update_scheduler_failed",
                meta = mapOf("error" to t.javaClass.simpleName),
            )
        }
    }

    /** One immediate check (boot / package replaced). The check itself
     *  still respects the throttle in UpdateManager. */
    fun enqueueImmediate(context: Context, logger: EventLogger? = null) {
        try {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = OneTimeWorkRequestBuilder<UpdateCheckWorker>()
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
                IMMEDIATE_WORK_NAME,
                ExistingWorkPolicy.KEEP,
                request,
            )
        } catch (t: Throwable) {
            logger?.log(
                "update_immediate_schedule_failed",
                meta = mapOf("error" to t.javaClass.simpleName),
            )
        }
    }

    fun enqueueRetry(
        context: Context,
        delayMillis: Long = AssistantProtocol.UPDATE_FAILURE_RETRY_INTERVAL_MILLIS,
        logger: EventLogger? = null,
    ) {
        try {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = OneTimeWorkRequestBuilder<UpdateCheckWorker>()
                .setConstraints(constraints)
                .setInitialDelay(delayMillis.coerceAtLeast(1_000L), TimeUnit.MILLISECONDS)
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
                RETRY_WORK_NAME,
                ExistingWorkPolicy.KEEP,
                request,
            )
        } catch (t: Throwable) {
            logger?.log(
                "update_retry_schedule_failed",
                meta = mapOf("error" to t.javaClass.simpleName),
            )
        }
    }
}
