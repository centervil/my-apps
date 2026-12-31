package io.github.centervil.watchassistant.wear.debug

import android.content.Intent
import io.github.centervil.watchassistant.wear.logging.EventLogger

internal object DebugUtterance {
    const val EXTRA_UTTERANCE = "io.github.centervil.watchassistant.DEBUG_UTTERANCE"
    const val INPUT_SOURCE = "debug_inject"
    private const val EXTRA_UI_STATE = "io.github.centervil.watchassistant.DEBUG_UI_STATE"
    private const val EXTRA_UI_TEXT = "io.github.centervil.watchassistant.DEBUG_UI_TEXT"
    private const val EXTRA_UI_TIMER_SECONDS = "io.github.centervil.watchassistant.DEBUG_UI_TIMER_SECONDS"

    fun injectIfPresent(
        intent: Intent?,
        logger: EventLogger,
        onInjected: (text: String, inputSource: String) -> Unit,
    ): Boolean {
        val raw = intent?.getStringExtra(EXTRA_UTTERANCE) ?: return false
        intent.removeExtra(EXTRA_UTTERANCE)
        val text = raw.trim()
        if (text.isEmpty()) {
            logger.log("debug_inject_ignored", meta = mapOf("reason" to "empty"))
            return false
        }
        logger.log(
            "debug_inject",
            meta = mapOf(
                "text" to text,
                "length" to text.length.toString(),
                "input" to INPUT_SOURCE,
            ),
        )
        onInjected(text, INPUT_SOURCE)
        return true
    }

    fun applyUiDirective(
        intent: Intent?,
        logger: EventLogger,
        onDirective: (state: String, text: String, timerSeconds: Int) -> Unit,
    ): Boolean {
        val state = intent?.getStringExtra(EXTRA_UI_STATE)?.trim().orEmpty()
        if (state.isEmpty()) return false
        intent?.removeExtra(EXTRA_UI_STATE)
        val text = intent?.getStringExtra(EXTRA_UI_TEXT).orEmpty()
        val timerSeconds = intent?.getIntExtra(EXTRA_UI_TIMER_SECONDS, 0) ?: 0
        intent?.removeExtra(EXTRA_UI_TEXT)
        intent?.removeExtra(EXTRA_UI_TIMER_SECONDS)
        logger.log(
            "debug_ui_state",
            meta = mapOf(
                "state" to state,
                "textLength" to text.length.toString(),
                "timerSeconds" to timerSeconds.toString(),
            ),
        )
        onDirective(state, text, timerSeconds)
        return true
    }
}
