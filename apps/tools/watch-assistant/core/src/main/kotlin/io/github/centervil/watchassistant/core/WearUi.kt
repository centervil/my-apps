package io.github.centervil.watchassistant.core

enum class AssistantUiState {
    PREPARING,
    IDLE,
    LISTENING,
    PROCESSING,
    RESULT,
    ERROR,
}

enum class ArcMode(val animated: Boolean) {
    HIDDEN(false),
    PREPARING(true),
    STATIC_WEAK(false),
    LISTENING(true),
    PROCESSING(true),
}

object ArcStateMapper {
    fun map(state: AssistantUiState): ArcMode = when (state) {
        AssistantUiState.PREPARING -> ArcMode.PREPARING
        AssistantUiState.LISTENING -> ArcMode.LISTENING
        AssistantUiState.PROCESSING -> ArcMode.PROCESSING
        AssistantUiState.IDLE,
        AssistantUiState.RESULT,
        AssistantUiState.ERROR,
        -> ArcMode.STATIC_WEAK
    }
}

object TimerCountdown {
    fun remainingSeconds(endTimeMillis: Long, nowMillis: Long): Int {
        val diff = endTimeMillis - nowMillis
        if (diff <= 0L) return 0
        return ((diff + 999L) / 1000L).toInt()
    }

    fun progressFraction(totalSeconds: Int, remainingSeconds: Int): Float {
        if (totalSeconds <= 0) return 0f
        return (remainingSeconds.toFloat() / totalSeconds.toFloat()).coerceIn(0f, 1f)
    }

    fun formatClock(totalSeconds: Int): String {
        val safe = totalSeconds.coerceAtLeast(0)
        val hours = safe / 3600
        val minutes = (safe % 3600) / 60
        val seconds = safe % 60
        return if (hours > 0) {
            String.format(java.util.Locale.US, "%d:%02d:%02d", hours, minutes, seconds)
        } else {
            String.format(java.util.Locale.US, "%d:%02d", minutes, seconds)
        }
    }
}

object WearUiPolicy {
    const val MIN_TOUCH_TARGET_DP = 48
    const val PRIMARY_BUTTON_HEIGHT_DP = 48
    const val PILL_BUTTON_TEXT_SIZE_SP = 14f
    const val PILL_BUTTON_HORIZONTAL_PADDING_DP = 8
    const val TIMER_BUTTON_HEIGHT_DP = 48
    const val TIMER_BUTTON_GAP_DP = 6
    const val TIMER_BUTTON_TOP_MARGIN_DP = 2
    const val TIMER_RING_SIZE_DP = 96
    const val STOPWATCH_BUTTON_HEIGHT_DP = 48
    const val STOPWATCH_BUTTON_GAP_DP = 6
    const val ARC_STROKE_WIDTH_DP = 10
    const val ARC_SWEEP_MIN_DEGREES = 80f
    const val ARC_SWEEP_MAX_DEGREES = 230f
    const val ARC_PROCESSING_SWEEP_DEGREES = 110f

    fun isValidTouchTarget(sizeDp: Int): Boolean = sizeDp >= MIN_TOUCH_TARGET_DP

    fun pillButtonWidthDp(labelChars: Int): Float =
        labelChars * PILL_BUTTON_TEXT_SIZE_SP + 2f * PILL_BUTTON_HORIZONTAL_PADDING_DP
}
