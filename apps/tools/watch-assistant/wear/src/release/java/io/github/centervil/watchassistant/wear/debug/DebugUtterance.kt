package io.github.centervil.watchassistant.wear.debug

import android.content.Intent
import io.github.centervil.watchassistant.wear.logging.EventLogger

internal object DebugUtterance {
    fun injectIfPresent(
        intent: Intent?,
        logger: EventLogger,
        onInjected: (text: String, inputSource: String) -> Unit,
    ): Boolean = false

    fun applyUiDirective(
        intent: Intent?,
        logger: EventLogger,
        onDirective: (state: String, text: String, timerSeconds: Int) -> Unit,
    ): Boolean = false
}
