package io.github.centervil.watchassistant.core

import java.util.Locale
import kotlin.math.abs

data class StopwatchState(
    val running: Boolean = false,
    val accumulatedMillis: Long = 0L,
    val startedAtElapsedMillis: Long = 0L,
) {
    val isActive: Boolean
        get() = running || accumulatedMillis > 0L

    fun elapsedMillis(nowElapsedMillis: Long): Long {
        val base = accumulatedMillis.coerceAtLeast(0L)
        if (!running) return base
        val delta = (nowElapsedMillis - startedAtElapsedMillis).coerceAtLeast(0L)
        return base + delta
    }

    fun start(nowElapsedMillis: Long): StopwatchState {
        if (running) return this
        return copy(
            running = true,
            accumulatedMillis = accumulatedMillis.coerceAtLeast(0L),
            startedAtElapsedMillis = nowElapsedMillis,
        )
    }

    fun resume(nowElapsedMillis: Long): StopwatchState = start(nowElapsedMillis)

    fun stop(nowElapsedMillis: Long): StopwatchState {
        if (!running) return this
        return StopwatchState(
            running = false,
            accumulatedMillis = elapsedMillis(nowElapsedMillis),
            startedAtElapsedMillis = 0L,
        )
    }

    fun reset(): StopwatchState = StopwatchState()
}

object StopwatchRecovery {
    private const val REBOOT_DRIFT_THRESHOLD_MILLIS = 5_000L

    fun loadOrRecover(
        running: Boolean,
        accumulatedMillis: Long,
        startedAtElapsedMillis: Long,
        savedBootWallMillis: Long,
        savedStartedWallMillis: Long,
        nowElapsedMillis: Long,
        nowWallMillis: Long,
    ): Pair<StopwatchState, Boolean> {
        val safeAccumulated = accumulatedMillis.coerceAtLeast(0L)
        if (!running) {
            return StopwatchState(running = false, accumulatedMillis = safeAccumulated, startedAtElapsedMillis = 0L) to false
        }
        val currentBootWallMillis = nowWallMillis - nowElapsedMillis
        val rebooted = savedBootWallMillis > 0L && abs(currentBootWallMillis - savedBootWallMillis) > REBOOT_DRIFT_THRESHOLD_MILLIS
        if (!rebooted && nowElapsedMillis >= startedAtElapsedMillis) {
            return StopwatchState(running = true, accumulatedMillis = safeAccumulated, startedAtElapsedMillis = startedAtElapsedMillis) to false
        }
        val wallDelta = if (savedStartedWallMillis > 0L) (nowWallMillis - savedStartedWallMillis).coerceAtLeast(0L) else 0L
        val recovered = StopwatchState(
            running = true,
            accumulatedMillis = safeAccumulated + wallDelta,
            startedAtElapsedMillis = nowElapsedMillis,
        )
        return recovered to true
    }
}

data class ActionPayload(
    val type: String,
    val seconds: Int? = null,
    val hour: Int? = null,
    val minute: Int? = null,
    val command: String? = null,
)

object StopwatchFormatter {
    fun formatDisplay(elapsedMillis: Long): String {
        val safe = elapsedMillis.coerceAtLeast(0L)
        val totalSeconds = safe / 1000L
        val tenths = (safe % 1000L) / 100L
        val hours = totalSeconds / 3600L
        val minutes = (totalSeconds % 3600L) / 60L
        val seconds = totalSeconds % 60L
        return if (hours > 0L) {
            String.format(Locale.US, "%d:%02d:%02d", hours, minutes, seconds)
        } else {
            String.format(Locale.US, "%d:%02d.%d", minutes, seconds, tenths)
        }
    }

    fun formatSpokenDuration(elapsedMillis: Long): String {
        val safe = elapsedMillis.coerceAtLeast(0L)
        val totalSeconds = safe / 1000L
        val tenths = (safe % 1000L) / 100L
        val hours = totalSeconds / 3600L
        val minutes = (totalSeconds % 3600L) / 60L
        val seconds = totalSeconds % 60L
        if (hours == 0L && minutes == 0L) {
            return if (totalSeconds < 10L && tenths > 0L) {
                "${totalSeconds}.${tenths}秒"
            } else {
                "${totalSeconds}秒"
            }
        }
        val parts = mutableListOf<String>()
        if (hours > 0L) parts += "${hours}時間"
        if (minutes > 0L) parts += "${minutes}分"
        if (seconds > 0L || parts.isEmpty()) parts += "${seconds}秒"
        return parts.joinToString("")
    }
}

object LocalInfoFormatter {
    private val DAY_OF_WEEK_JA = mapOf(
        1 to "日曜日",
        2 to "月曜日",
        3 to "火曜日",
        4 to "水曜日",
        5 to "木曜日",
        6 to "金曜日",
        7 to "土曜日",
    )

    fun formatTime(hour: Int, minute: Int): String =
        if (minute == 0) "${hour}時ちょうどです" else "${hour}時${minute}分です"

    fun formatDate(month: Int, dayOfMonth: Int, calendarDayOfWeek: Int): String {
        val weekday = DAY_OF_WEEK_JA[calendarDayOfWeek].orEmpty()
        return if (weekday.isNotEmpty()) {
            "${month}月${dayOfMonth}日 ${weekday}です"
        } else {
            "${month}月${dayOfMonth}日です"
        }
    }

    fun formatBattery(levelPercent: Int, isCharging: Boolean): String {
        if (levelPercent !in 0..100) {
            return "電池残量を取得できませんでした"
        }
        return if (isCharging) {
            "電池残量は${levelPercent}%（充電中）です"
        } else {
            "電池残量は${levelPercent}%です"
        }
    }
}

object ActionIntentParser {
    private const val MAX_TIMER_SECONDS = 24 * 60 * 60

    fun parse(
        actionType: String?,
        seconds: Int? = null,
        hour: Int? = null,
        minute: Int? = null,
        stopwatchAction: String? = null,
    ): RouteDecision? {
        val type = actionType?.trim()?.lowercase().orEmpty()
        if (type.isEmpty()) return null
        return when (type) {
            "set_timer" -> {
                val sec = seconds ?: return null
                if (sec !in 1..MAX_TIMER_SECONDS) return null
                RouteDecision.SetTimer(sec, ReplyTextFormatter.timerStarted(sec))
            }
            "set_alarm" -> {
                val h = hour ?: return null
                val m = minute ?: 0
                if (h !in 0..23 || m !in 0..59) return null
                RouteDecision.SetAlarm(h, m, ReplyTextFormatter.alarmSet(h, m))
            }
            "stopwatch" -> {
                val op = when (stopwatchAction?.trim()?.lowercase()) {
                    "start" -> StopwatchAction.START
                    "stop" -> StopwatchAction.STOP
                    "resume" -> StopwatchAction.RESUME
                    "reset" -> StopwatchAction.RESET
                    "status" -> StopwatchAction.STATUS
                    else -> return null
                }
                RouteDecision.Stopwatch(op)
            }
            "query_time" -> RouteDecision.QueryTime
            "query_date" -> RouteDecision.QueryDate
            "query_battery" -> RouteDecision.QueryBattery
            "open_flashlight" -> RouteDecision.OpenFlashlight
            else -> null
        }
    }

    fun toPayload(decision: RouteDecision): ActionPayload? = when (decision) {
        is RouteDecision.SetTimer -> ActionPayload(type = "set_timer", seconds = decision.durationSeconds)
        is RouteDecision.SetAlarm -> ActionPayload(type = "set_alarm", hour = decision.hour, minute = decision.minute)
        is RouteDecision.Stopwatch -> ActionPayload(type = "stopwatch", command = decision.action.name.lowercase())
        RouteDecision.QueryTime -> ActionPayload(type = "query_time")
        RouteDecision.QueryDate -> ActionPayload(type = "query_date")
        RouteDecision.QueryBattery -> ActionPayload(type = "query_battery")
        RouteDecision.OpenFlashlight -> ActionPayload(type = "open_flashlight")
        is RouteDecision.AskBackend, is RouteDecision.LocalError, RouteDecision.Empty -> null
    }
}
