package io.github.centervil.watchassistant.core

sealed interface RouteDecision {
    data class SetTimer(val durationSeconds: Int, val confirmation: String) : RouteDecision
    data class SetAlarm(val hour: Int, val minute: Int, val confirmation: String) : RouteDecision
    data class AskBackend(val text: String) : RouteDecision
    data class LocalError(val message: String) : RouteDecision
    data object Empty : RouteDecision
}

object ReplyTextFormatter {
    fun durationText(totalSeconds: Int): String {
        val hours = totalSeconds / 3600
        val minutes = (totalSeconds % 3600) / 60
        val seconds = totalSeconds % 60
        val parts = mutableListOf<String>()
        if (hours > 0) parts += "${hours}時間"
        if (minutes > 0) parts += "${minutes}分"
        if (seconds > 0) parts += "${seconds}秒"
        return if (parts.isEmpty()) "0秒" else parts.joinToString("")
    }

    fun timerStarted(totalSeconds: Int): String =
        "${durationText(totalSeconds)}タイマーを開始"

    fun timerStartedFallback(totalSeconds: Int): String =
        "${durationText(totalSeconds)}タイマーを内蔵タイマーで開始"

    fun alarmSet(hour: Int, minute: Int): String =
        if (minute == 0) "${hour}時にアラームを設定" else "${hour}時${minute}分にアラームを設定"
}

object CommandRouter {
    private const val TIMER_KEYWORD = "タイマ"
    private const val ALARM_KEYWORD = "アラーム"

    fun route(rawText: String): RouteDecision {
        val text = rawText.trim()
        if (text.isEmpty()) return RouteDecision.Empty

        val normalized = JapaneseTimeParser.normalize(text)
        if (normalized.contains(TIMER_KEYWORD)) {
            val seconds = JapaneseTimeParser.parseDurationSeconds(text)
                ?: return RouteDecision.LocalError("タイマーの時間を認識できませんでした")
            return RouteDecision.SetTimer(seconds, ReplyTextFormatter.timerStarted(seconds))
        }
        if (normalized.contains(ALARM_KEYWORD)) {
            val time = JapaneseTimeParser.parseAlarmTime(text)
                ?: return RouteDecision.LocalError("アラームの時刻を認識できませんでした")
            return RouteDecision.SetAlarm(time.hour, time.minute, ReplyTextFormatter.alarmSet(time.hour, time.minute))
        }
        return RouteDecision.AskBackend(text)
    }
}
