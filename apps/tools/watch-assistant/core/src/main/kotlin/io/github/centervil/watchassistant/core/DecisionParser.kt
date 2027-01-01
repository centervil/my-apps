package io.github.centervil.watchassistant.core

data class DecisionRequest(
    val profile: String = "voice_action",
    val text: String,
)

data class DecisionResponse(
    val profile: String = "voice_action",
    val choice: String,
    val confidence: Double,
    val probabilities: Map<String, Double>? = null,
    val elapsedMs: Long = 0,
    val error: String? = null,
)

object DecisionParser {
    fun parseDecision(choice: String, confidence: Double, text: String): RouteDecision {
        if (confidence < 0.80 || choice == "other") {
            return RouteDecision.AskBackend(text)
        }
        return when (choice) {
            "set_timer" -> {
                val secs = JapaneseTimeParser.parseDurationSeconds(text)
                if (secs != null) RouteDecision.SetTimer(secs, ReplyTextFormatter.timerStarted(secs))
                else RouteDecision.LocalError("タイマーの時間を認識できませんでした")
            }
            "set_alarm" -> {
                val time = JapaneseTimeParser.parseAlarmTime(text)
                if (time != null) RouteDecision.SetAlarm(time.hour, time.minute, ReplyTextFormatter.alarmSet(time.hour, time.minute))
                else RouteDecision.LocalError("アラームの時刻を認識できませんでした")
            }
            "stopwatch_start" -> RouteDecision.Stopwatch(StopwatchAction.START)
            "stopwatch_stop" -> RouteDecision.Stopwatch(StopwatchAction.STOP)
            "stopwatch_resume" -> RouteDecision.Stopwatch(StopwatchAction.RESUME)
            "stopwatch_reset" -> RouteDecision.Stopwatch(StopwatchAction.RESET)
            "stopwatch_status" -> RouteDecision.Stopwatch(StopwatchAction.STATUS)
            "query_time" -> RouteDecision.QueryTime
            "query_date" -> RouteDecision.QueryDate
            "query_battery" -> RouteDecision.QueryBattery
            "open_flashlight" -> RouteDecision.OpenFlashlight
            else -> RouteDecision.AskBackend(text)
        }
    }
}
