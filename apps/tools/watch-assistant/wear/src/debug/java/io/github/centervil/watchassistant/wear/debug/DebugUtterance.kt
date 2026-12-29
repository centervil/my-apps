package io.github.centervil.watchassistant.wear.debug

import android.content.Intent
import io.github.centervil.watchassistant.wear.logging.EventLogger

internal object DebugUtterance {
    const val EXTRA_UTTERANCE = "io.github.centervil.watchassistant.DEBUG_UTTERANCE"
    const val INPUT_SOURCE = "debug_inject"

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
}
