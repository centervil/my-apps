package io.github.centervil.watchassistant.phone.update

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.phone.logging.EventLogger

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
                    try {
                        context.startActivity(confirmIntent)
                        logger.log(
                            AssistantEvents.UPDATE_INSTALL_RESULT,
                            meta = mapOf("status" to "pending_user_action_confirmed_launched"),
                        )
                    } catch (_: Throwable) {
                        logger.log(
                            AssistantEvents.UPDATE_INSTALL_RESULT,
                            meta = mapOf("status" to "confirm_launch_failed"),
                        )
                    }
                } else {
                    logger.log(
                        AssistantEvents.UPDATE_INSTALL_RESULT,
                        meta = mapOf("status" to "pending_user_action_without_intent"),
                    )
                }
            }
            PackageInstaller.STATUS_SUCCESS -> {
                logger.log(
                    AssistantEvents.UPDATE_INSTALL_RESULT,
                    meta = mapOf("status" to "success"),
                )
            }
            else -> {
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
