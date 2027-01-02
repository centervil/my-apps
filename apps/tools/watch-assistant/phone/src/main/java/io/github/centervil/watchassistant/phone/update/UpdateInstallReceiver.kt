package io.github.centervil.watchassistant.phone.update

import android.app.ActivityManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import android.os.Process
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.InstallResultPolicy
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.settings.CompanionSettings

/**
 * PackageInstaller result callback.
 *
 * USER_ACTION_NOT_REQUIRED is not honored when the running build was
 * installed manually (installerPackageName == null), so
 * STATUS_PENDING_USER_ACTION is the expected path, not an error:
 * the confirm UI must reach the user in one tap. If this app is in
 * the foreground (the user just invoked it) the confirm activity is
 * started directly; otherwise a high-importance ongoing
 * notification carries it. Starting it unconditionally from the
 * background is silently blocked by Android (#298).
 *
 * Every outcome is logged with the numeric status, its name, the
 * installer message and the session id. On the watch those
 * `update_*` lines are forwarded to the phone immediately, so the
 * failure reason is observable instead of dying in the watch-local
 * log. A failure also records the failure time and schedules the
 * retry check, and the failure notification tap re-runs a manual
 * (forced) check, so it never ends at "failed" with no route back.
 */
class UpdateInstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val logger = EventLogger(context)
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
        val sessionId = intent.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1)
        val baseMeta = mapOf(
            "status" to InstallResultPolicy.statusName(status),
            "statusCode" to status.toString(),
            "message" to (message ?: ""),
            "sessionId" to sessionId.toString(),
        )
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirmIntent: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(Intent.EXTRA_INTENT)
                }
                if (confirmIntent == null) {
                    logger.log(
                        AssistantEvents.UPDATE_INSTALL_RESULT,
                        meta = baseMeta + ("result" to "pending_user_action_without_intent"),
                    )
                    onInstallFailed(context, logger)
                    return
                }
                confirmIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                val directStarted = isAppForeground(context) && try {
                    context.startActivity(confirmIntent)
                    true
                } catch (_: Throwable) {
                    false
                }
                if (directStarted) {
                    logger.log(
                        AssistantEvents.UPDATE_INSTALL_RESULT,
                        meta = baseMeta + ("result" to "pending_user_action_direct_started"),
                    )
                    return
                }
                val notified = UpdateNotifier.notifyInstallConfirm(context, logger, confirmIntent)
                val result = if (notified) {
                    "pending_user_action_notified"
                } else {
                    "pending_user_action_notification_unavailable"
                }
                logger.log(
                    AssistantEvents.UPDATE_INSTALL_RESULT,
                    meta = baseMeta + ("result" to result),
                )
                if (!notified) {
                    // No visible confirm route: schedule a retry so a
                    // later check re-commits a session instead of the
                    // update silently expiring here.
                    scheduleRetry(context, logger)
                }
            }
            PackageInstaller.STATUS_SUCCESS -> {
                resetRetryStreak(context)
                UpdateNotifier.cancelInstallNotifications(context)
                logger.log(
                    AssistantEvents.UPDATE_INSTALL_RESULT,
                    meta = baseMeta + ("result" to "success"),
                )
            }
            else -> {
                UpdateNotifier.cancelConfirmNotification(context)
                logger.log(
                    AssistantEvents.UPDATE_INSTALL_RESULT,
                    meta = baseMeta + ("result" to "failed"),
                )
                onInstallFailed(context, logger)
            }
        }
    }

    private fun onInstallFailed(context: Context, logger: EventLogger) {
        CompanionSettings(context).lastUpdateFailureMillis = System.currentTimeMillis()
        UpdateNotifier.notifyInstallFailed(context, logger)
        scheduleRetry(context, logger)
    }

    /**
     * Bounded auto-retry: at most two scheduled retries per failure
     * streak, so a deterministic install failure cannot loop
     * re-downloading and re-notifying forever. A manual launch
     * (long-press / failure-notification tap) always re-checks
     * immediately regardless of this cap, and success resets it.
     */
    private fun scheduleRetry(context: Context, logger: EventLogger) {
        val prefs = context.getSharedPreferences("update_install_retry", Context.MODE_PRIVATE)
        val count = prefs.getInt("consecutive_failures", 0) + 1
        prefs.edit().putInt("consecutive_failures", count).apply()
        if (count <= 2) {
            UpdateScheduler.enqueueRetry(context.applicationContext, logger = logger)
        } else {
            logger.log(
                AssistantEvents.UPDATE_INSTALL_RESULT,
                meta = mapOf(
                    "status" to "retry_capped",
                    "result" to "manual_launch_required",
                ),
            )
        }
    }

    private fun resetRetryStreak(context: Context) {
        context.getSharedPreferences("update_install_retry", Context.MODE_PRIVATE)
            .edit().putInt("consecutive_failures", 0).apply()
    }

    private fun isAppForeground(context: Context): Boolean = try {
        val manager =
            context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        manager.runningAppProcesses?.any { process ->
            process.pid == Process.myPid() &&
                process.importance == ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND
        } == true
    } catch (_: Throwable) {
        false
    }
}
