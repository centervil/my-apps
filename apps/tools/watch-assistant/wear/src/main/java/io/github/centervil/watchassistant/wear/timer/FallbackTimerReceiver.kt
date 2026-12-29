package io.github.centervil.watchassistant.wear.timer

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.ReplyTextFormatter
import io.github.centervil.watchassistant.wear.MainActivity
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.util.Haptics

class FallbackTimerReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val logger = EventLogger(context)
        val durationSeconds = intent.getIntExtra(EXTRA_DURATION_SECONDS, 0)
        logger.log(
            AssistantEvents.TIMER_FIRED,
            meta = mapOf("seconds" to durationSeconds.toString(), "source" to "fallback"),
        )
        Haptics.vibrate(context, 1200L)
        showNotification(context, durationSeconds)
    }

    private fun showNotification(context: Context, durationSeconds: Int) {
        try {
            val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val channelId = CHANNEL_ID
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                manager.createNotificationChannel(
                    NotificationChannel(channelId, "タイマー完了", NotificationManager.IMPORTANCE_HIGH).apply {
                        description = "内蔵タイマーの発火通知"
                        enableVibration(true)
                    },
                )
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ) {
                return
            }
            val launchIntent = Intent(context, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                putExtra("timer_fired", true)
                putExtra(EXTRA_DURATION_SECONDS, durationSeconds)
            }
            val pendingIntent = PendingIntent.getActivity(
                context,
                10,
                launchIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            val notification = Notification.Builder(context, channelId)
                .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
                .setContentTitle("タイマー完了")
                .setContentText("${ReplyTextFormatter.durationText(durationSeconds)}が経過しました")
                .setContentIntent(pendingIntent)
                .setFullScreenIntent(pendingIntent, true)
                .setAutoCancel(true)
                .setCategory(Notification.CATEGORY_ALARM)
                .build()
            manager.notify(NOTIFICATION_ID, notification)
        } catch (_: Throwable) {
        }
    }

    companion object {
        const val EXTRA_DURATION_SECONDS = "duration_seconds"
        const val REQUEST_CODE = 2001
        private const val CHANNEL_ID = "assistant_timer"
        private const val NOTIFICATION_ID = 2001
    }
}
