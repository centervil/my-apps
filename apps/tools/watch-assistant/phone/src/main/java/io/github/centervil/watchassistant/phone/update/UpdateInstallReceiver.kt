package io.github.centervil.watchassistant.phone.update

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.phone.logging.EventLogger

/**
 * PackageInstaller result callback. STATUS_PENDING_USER_ACTION is
 * surfaced as a tap-to-confirm notification: starting the confirm
 * activity directly from the background is silently blocked by
 * Android, which left updates stuck with no visible trace (#298).
 */
class UpdateInstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val logger = EventLogger(context)
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirmIntent: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(Intent.EXTRA_INTENT)
                }
                if (confirmIntent != null) {
                    confirmIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    val notified = UpdateNotifier.notifyInstallConfirm(context, logger, confirmIntent)
                    logger.log(
                        AssistantEvents.UPDATE_INSTALL_RESULT,
                        meta = mapOf(
                            "status" to if (notified) {
                                "pending_user_action_notified"
                            } else {
                                "pending_user_action_notification_unavailable"
                            },
                        ),
                    )
                } else {
                    logger.log(
                        AssistantEvents.UPDATE_INSTALL_RESULT,
                        meta = mapOf("status" to "pending_user_action_without_intent"),
                    )
                }
            }
            PackageInstaller.STATUS_SUCCESS -> {
                UpdateNotifier.cancelInstallNotifications(context)
                logger.log(
                    AssistantEvents.UPDATE_INSTALL_RESULT,
                    meta = mapOf("status" to "success"),
                )
            }
            else -> {
                UpdateNotifier.notifyInstallFailed(context, logger)
                logger.log(
                    AssistantEvents.UPDATE_INSTALL_RESULT,
                    meta = mapOf(
                        "status" to status.toString(),
                        "message" to (message ?: ""),
                    ),
                )
            }
        }
    }
}
