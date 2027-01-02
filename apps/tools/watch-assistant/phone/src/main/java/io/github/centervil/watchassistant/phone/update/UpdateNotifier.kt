package io.github.centervil.watchassistant.phone.update

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.UpdateNotificationPolicy
import io.github.centervil.watchassistant.phone.MainActivity
import io.github.centervil.watchassistant.phone.logging.EventLogger

/**
 * All update-related notifications in one place. Background
 * startActivity is not used for install confirmation (Android blocks
 * it silently); the user taps the notification instead. When the
 * notification permission is missing the miss is logged explicitly,
 * because notify() would otherwise fail without any trace (#298).
 */
object UpdateNotifier {
    private const val CHANNEL_ID = "companion_update_action"
    private const val PERMISSION_NOTIFICATION_ID = 4002
    private const val CONFIRM_NOTIFICATION_ID = 4003
    private const val FAILED_NOTIFICATION_ID = 4004
    private const val REQUEST_PERMISSION = 22
    private const val REQUEST_CONFIRM = 23
    private const val REQUEST_FAILED = 24

    fun notifyPermissionRequired(
        context: Context,
        logger: EventLogger,
        settingsIntent: Intent,
    ): Boolean = show(
        context = context,
        logger = logger,
        kind = "permission_required",
        notificationId = PERMISSION_NOTIFICATION_ID,
        requestCode = REQUEST_PERMISSION,
        title = "更新の許可が必要です",
        text = "「不明なアプリのインストール」を許可すると自動更新されます",
        tapIntent = settingsIntent,
    )

    fun notifyInstallConfirm(
        context: Context,
        logger: EventLogger,
        confirmIntent: Intent,
    ): Boolean = show(
        context = context,
        logger = logger,
        kind = "install_confirm",
        notificationId = CONFIRM_NOTIFICATION_ID,
        requestCode = REQUEST_CONFIRM,
        title = "更新の確認が必要です",
        text = "タップしてインストールを確認してください",
        tapIntent = confirmIntent,
        ongoing = true,
    )

    fun notifyInstallFailed(context: Context, logger: EventLogger): Boolean {
        val intent = Intent(context, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        }
        return show(
            context = context,
            logger = logger,
            kind = "install_failed",
            notificationId = FAILED_NOTIFICATION_ID,
            requestCode = REQUEST_FAILED,
            title = "更新に失敗しました",
            text = "タップして更新状態を確認してください",
            tapIntent = intent,
        )
    }

    fun cancelConfirmNotification(context: Context) {
        try {
            val manager =
                context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            manager.cancel(CONFIRM_NOTIFICATION_ID)
        } catch (_: Throwable) {
        }
    }

    fun cancelInstallNotifications(context: Context) {
        try {
            val manager =
                context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            manager.cancel(CONFIRM_NOTIFICATION_ID)
            manager.cancel(FAILED_NOTIFICATION_ID)
        } catch (_: Throwable) {
        }
    }

    private fun show(
        context: Context,
        logger: EventLogger,
        kind: String,
        notificationId: Int,
        requestCode: Int,
        title: String,
        text: String,
        tapIntent: Intent,
        ongoing: Boolean = false,
    ): Boolean {
        val granted = Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED
        if (UpdateNotificationPolicy.decide(Build.VERSION.SDK_INT, granted) ==
            UpdateNotificationPolicy.Decision.LOG_ONLY
        ) {
            logger.log(
                AssistantEvents.UPDATE_NOTIFICATION,
                meta = mapOf("kind" to kind, "result" to "notification_permission_missing"),
            )
            return false
        }
        return try {
            val manager =
                context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            var channelImportance = NotificationManager.IMPORTANCE_DEFAULT
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                // Action-required notifications (confirm / permission
                // / failed) get their own high-importance channel.
                // The previous default channel could sit at
                // importance NONE (observed on the phone via dumpsys),
                // making the install confirmation invisible while
                // notify() still reported success (#298).
                manager.createNotificationChannel(
                    NotificationChannel(
                        CHANNEL_ID,
                        "更新の確認",
                        NotificationManager.IMPORTANCE_HIGH,
                    ),
                )
                channelImportance =
                    manager.getNotificationChannel(CHANNEL_ID)?.importance
                        ?: NotificationManager.IMPORTANCE_NONE
                if (channelImportance == NotificationManager.IMPORTANCE_NONE) {
                    logger.log(
                        AssistantEvents.UPDATE_NOTIFICATION,
                        meta = mapOf(
                            "kind" to kind,
                            "result" to "channel_blocked",
                            "channelImportance" to channelImportance.toString(),
                        ),
                    )
                    return false
                }
            }
            val pendingIntent = PendingIntent.getActivity(
                context,
                requestCode,
                tapIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            val notification = Notification.Builder(context, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(title)
                .setContentText(text)
                .setContentIntent(pendingIntent)
                .setCategory(Notification.CATEGORY_STATUS)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setOngoing(ongoing)
                .setAutoCancel(!ongoing)
                .build()
            manager.notify(notificationId, notification)
            logger.log(
                AssistantEvents.UPDATE_NOTIFICATION,
                meta = mapOf(
                    "kind" to kind,
                    "result" to "shown",
                    "channelImportance" to channelImportance.toString(),
                ),
            )
            true
        } catch (t: Throwable) {
            logger.log(
                AssistantEvents.UPDATE_NOTIFICATION,
                meta = mapOf(
                    "kind" to kind,
                    "result" to "notify_error",
                    "error" to t.javaClass.simpleName,
                ),
            )
            false
        }
    }
}
