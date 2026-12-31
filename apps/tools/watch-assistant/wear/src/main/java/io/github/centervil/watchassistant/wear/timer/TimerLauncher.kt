package io.github.centervil.watchassistant.wear.timer

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.AlarmClock
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.ReplyTextFormatter
import io.github.centervil.watchassistant.wear.logging.EventLogger

enum class TimerLaunchResult {
    SystemTimer,
    FallbackTimer,
}

class TimerLauncher(private val context: Context, private val logger: EventLogger) {
    fun startTimer(durationSeconds: Int): TimerLaunchResult {
        val intent = Intent(AlarmClock.ACTION_SET_TIMER).apply {
            putExtra(AlarmClock.EXTRA_LENGTH, durationSeconds)
            putExtra(AlarmClock.EXTRA_MESSAGE, "音声タイマー ${ReplyTextFormatter.durationText(durationSeconds)}")
            putExtra(AlarmClock.EXTRA_SKIP_UI, false)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        return try {
            if (intent.resolveActivity(context.packageManager) != null) {
                context.startActivity(intent)
                TimerLaunchResult.SystemTimer
            } else {
                scheduleFallback(durationSeconds, "activity_not_found")
                TimerLaunchResult.FallbackTimer
            }
        } catch (t: Throwable) {
            scheduleFallback(durationSeconds, t.javaClass.simpleName)
            TimerLaunchResult.FallbackTimer
        }
    }

    fun startAlarm(hour: Int, minute: Int): Boolean {
        val intent = Intent(AlarmClock.ACTION_SET_ALARM).apply {
            putExtra(AlarmClock.EXTRA_HOUR, hour)
            putExtra(AlarmClock.EXTRA_MINUTES, minute)
            putExtra(AlarmClock.EXTRA_SKIP_UI, false)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        return try {
            if (intent.resolveActivity(context.packageManager) == null) {
                false
            } else {
                context.startActivity(intent)
                true
            }
        } catch (_: Throwable) {
            false
        }
    }

    fun launchStopwatchApp(): Boolean {
        val samsungIntent = Intent().apply {
            component = ComponentName("com.sec.android.app.clockpackage", "com.sec.android.app.clockpackage.stopwatch.StopwatchActivity")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        return try {
            if (samsungIntent.resolveActivity(context.packageManager) != null) {
                context.startActivity(samsungIntent)
                true
            } else {
                val genericIntent = Intent("android.intent.action.SHOW_STOPWATCH").apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                if (genericIntent.resolveActivity(context.packageManager) != null) {
                    context.startActivity(genericIntent)
                    true
                } else {
                    false
                }
            }
        } catch (_: Throwable) {
            false
        }
    }

    private fun scheduleFallback(durationSeconds: Int, reason: String) {
        val triggerAtMillis = System.currentTimeMillis() + durationSeconds * 1000L
        val intent = Intent(context, FallbackTimerReceiver::class.java).apply {
            putExtra(FallbackTimerReceiver.EXTRA_DURATION_SECONDS, durationSeconds)
        }
        val pendingIntent = PendingIntent.getBroadcast(
            context,
            FallbackTimerReceiver.REQUEST_CODE,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val alarmManager = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        val canExact = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            alarmManager.canScheduleExactAlarms()
        } else {
            true
        }
        if (canExact) {
            alarmManager.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerAtMillis, pendingIntent)
            logger.log(
                AssistantEvents.TIMER_FALLBACK,
                meta = mapOf("mode" to "exact", "seconds" to durationSeconds.toString(), "reason" to reason),
            )
        } else {
            // schedule using setAlarmClock if possible or fallback with exact/inexact and alarmClock info
            val alarmClockInfo = AlarmManager.AlarmClockInfo(triggerAtMillis, pendingIntent)
            try {
                alarmManager.setAlarmClock(alarmClockInfo, pendingIntent)
                logger.log(
                    AssistantEvents.TIMER_FALLBACK,
                    meta = mapOf("mode" to "alarm_clock", "seconds" to durationSeconds.toString(), "reason" to reason),
                )
            } catch (_: Throwable) {
                alarmManager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerAtMillis, pendingIntent)
                logger.log(
                    AssistantEvents.TIMER_FALLBACK,
                    meta = mapOf("mode" to "inexact_fallback", "seconds" to durationSeconds.toString(), "reason" to reason),
                )
            }
        }
    }
}
