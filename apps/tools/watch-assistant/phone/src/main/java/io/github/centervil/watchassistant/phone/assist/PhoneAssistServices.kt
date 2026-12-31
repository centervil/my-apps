package io.github.centervil.watchassistant.phone.assist

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.RemoteException
import android.service.voice.VoiceInteractionService
import android.service.voice.VoiceInteractionSession
import android.service.voice.VoiceInteractionSessionService
import android.speech.RecognitionService
import android.speech.SpeechRecognizer
import io.github.centervil.watchassistant.core.AssistSessionActions
import io.github.centervil.watchassistant.core.AssistSessionHandler
import io.github.centervil.watchassistant.core.AssistSessionPolicy
import io.github.centervil.watchassistant.core.AssistSessionTarget
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.phone.logging.EventLogger

class PhoneAssistantVoiceInteractionService : VoiceInteractionService() {
    override fun onReady() {
        super.onReady()
    }
}

class PhoneAssistantSessionService : VoiceInteractionSessionService() {
    override fun onNewSession(args: Bundle?): VoiceInteractionSession {
        AssistSessionPolicy.onNewSession()
        return PhoneAssistantSession(this)
    }
}

class PhoneAssistantSession(context: Context) : VoiceInteractionSession(context) {
    private val appContext = context.applicationContext
    private val logger by lazy { EventLogger(appContext) }
    private var lastArgsPresent = false
    private val handler = AssistSessionHandler(
        object : AssistSessionActions {
            override fun disableUi() {
                setUiEnabled(false)
            }

            override fun logShow(showFlags: Int, showCount: Int) {
                logger.log(
                    AssistantEvents.ASSIST_SESSION_SHOW,
                    meta = AssistSessionPolicy.showMeta(
                        target = AssistSessionTarget.PHONE,
                        showFlags = showFlags,
                        hasArgs = lastArgsPresent,
                        showCount = showCount,
                    ),
                )
            }

            override fun launchActivity() {
                val intent = Intent(appContext, AssistActivity::class.java).apply {
                    action = Intent.ACTION_ASSIST
                    addFlags(
                        Intent.FLAG_ACTIVITY_NEW_TASK or
                            Intent.FLAG_ACTIVITY_CLEAR_TOP or
                            Intent.FLAG_ACTIVITY_SINGLE_TOP,
                    )
                }
                appContext.startActivity(intent)
            }

            override fun logLaunchSuccess(showCount: Int) {
                logger.log(
                    AssistantEvents.ASSIST_LAUNCH,
                    meta = AssistSessionPolicy.launchSuccessMeta(
                        target = AssistSessionTarget.PHONE,
                        action = Intent.ACTION_ASSIST,
                        showCount = showCount,
                    ),
                )
            }

            override fun logLaunchFailure(reason: String, showCount: Int) {
                logger.log(
                    AssistantEvents.ASSIST_LAUNCH_FAILED,
                    meta = AssistSessionPolicy.launchFailureMeta(
                        target = AssistSessionTarget.PHONE,
                        reason = reason,
                        showCount = showCount,
                    ),
                )
            }

            override fun finishSession() {
                finish()
            }

            override fun hideSession() {
                hide()
            }
        },
    )

    override fun onCreate() {
        super.onCreate()
        handler.onCreate()
    }

    override fun onShow(args: Bundle?, showFlags: Int) {
        super.onShow(args, showFlags)
        lastArgsPresent = args != null
        handler.onShow(showFlags)
    }
}

class PhoneAssistantRecognitionService : RecognitionService() {
    override fun onStartListening(recognizerIntent: Intent, listener: Callback) {
        try {
            listener.error(SpeechRecognizer.ERROR_SPEECH_TIMEOUT)
        } catch (_: RemoteException) {
        }
    }

    override fun onStopListening(listener: Callback) {
        try {
            listener.error(SpeechRecognizer.ERROR_NO_MATCH)
        } catch (_: RemoteException) {
        }
    }

    override fun onCancel(listener: Callback) {
        try {
            listener.error(SpeechRecognizer.ERROR_CLIENT)
        } catch (_: RemoteException) {
        }
    }
}
