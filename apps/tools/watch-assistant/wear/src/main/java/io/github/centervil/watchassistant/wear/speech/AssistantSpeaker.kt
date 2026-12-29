package io.github.centervil.watchassistant.wear.speech

import android.content.Context
import android.speech.tts.TextToSpeech
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.wear.logging.EventLogger
import java.util.Locale

class AssistantSpeaker(context: Context, private val logger: EventLogger) {
    private var ready = false
    private var failed = false
    private var pendingText: String? = null
    private var engine: TextToSpeech? = null

    init {
        engine = TextToSpeech(context.applicationContext) { status ->
            if (status == TextToSpeech.SUCCESS) {
                val result = engine?.setLanguage(Locale.JAPANESE)
                if (result == TextToSpeech.LANG_MISSING_DATA || result == TextToSpeech.LANG_NOT_SUPPORTED) {
                    failed = true
                    logger.log(AssistantEvents.TTS_UNAVAILABLE, meta = mapOf("reason" to "lang_unsupported"))
                } else {
                    ready = true
                    pendingText?.let { text ->
                        pendingText = null
                        speakNow(text)
                    }
                }
            } else {
                failed = true
                logger.log(AssistantEvents.TTS_UNAVAILABLE, meta = mapOf("reason" to "init_$status"))
            }
        }
    }

    fun speak(text: String) {
        if (text.isBlank()) return
        if (ready) {
            speakNow(text)
        } else {
            pendingText = text
            if (failed) {
                logger.log(AssistantEvents.TTS_UNAVAILABLE, meta = mapOf("reason" to "not_ready"))
            }
        }
    }

    private fun speakNow(text: String) {
        try {
            engine?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "assistant-${System.currentTimeMillis()}")
        } catch (_: Throwable) {
            logger.log(AssistantEvents.TTS_UNAVAILABLE, meta = mapOf("reason" to "speak_error"))
        }
    }

    fun shutdown() {
        try {
            engine?.stop()
            engine?.shutdown()
        } catch (_: Throwable) {
        }
        engine = null
        ready = false
    }
}
