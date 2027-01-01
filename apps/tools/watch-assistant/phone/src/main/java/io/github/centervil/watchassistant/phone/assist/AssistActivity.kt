package io.github.centervil.watchassistant.phone.assist

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.provider.AlarmClock
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import io.github.centervil.watchassistant.core.ActionIntentParser
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.AudioOutputKind
import io.github.centervil.watchassistant.core.AudioRoutePolicy
import io.github.centervil.watchassistant.core.ChatOutcome
import io.github.centervil.watchassistant.core.CommandRouter
import io.github.centervil.watchassistant.core.CompanionEvents
import io.github.centervil.watchassistant.core.CompanionProtocol
import io.github.centervil.watchassistant.core.ErrorCodes
import io.github.centervil.watchassistant.core.LocalInfoFormatter
import io.github.centervil.watchassistant.core.MuseQueue
import io.github.centervil.watchassistant.core.OutboxPolicy
import io.github.centervil.watchassistant.core.OutboxRequest
import io.github.centervil.watchassistant.core.ReplyTextChunker
import io.github.centervil.watchassistant.core.RouteDecision
import io.github.centervil.watchassistant.core.StopwatchAction
import io.github.centervil.watchassistant.core.StopwatchFormatter
import io.github.centervil.watchassistant.phone.backend.HttpBackendClient
import io.github.centervil.watchassistant.phone.hub.CompanionHubService
import io.github.centervil.watchassistant.phone.hub.CompanionHubStore
import io.github.centervil.watchassistant.phone.hub.ThreeStageGate
import io.github.centervil.watchassistant.phone.hub.ThreeStageOutcome
import io.github.centervil.watchassistant.phone.logging.EventLogger
import io.github.centervil.watchassistant.phone.settings.CompanionSettings
import java.util.Calendar
import java.util.Locale
import java.util.UUID
import java.util.concurrent.Executors

class AssistActivity : Activity() {
    private lateinit var logger: EventLogger
    private lateinit var settings: CompanionSettings
    private lateinit var store: CompanionHubStore
    private lateinit var statusView: TextView
    private lateinit var resultView: TextView

    private val mainHandler = Handler(Looper.getMainLooper())
    private val executor = Executors.newSingleThreadExecutor()
    private var speechRecognizer: SpeechRecognizer? = null
    private var listening = false
    private var busy = false
    private var replied = false
    private var destroyed = false
    private var finishRunnable: Runnable? = null

    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var ttsFailed = false
    private val ttsCallbacks = mutableListOf<(Boolean) -> Unit>()
    private var ttsSpeaking = false
    private var ttsLastUtteranceId: String? = null
    private var ttsWatchdog: Runnable? = null

    private var focusRequested = false
    private var focusAcquired = false
    private var focusRequest: AudioFocusRequest? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        destroyed = false
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setShowWhenLocked(true)
        setTurnScreenOn(true)
        window.setBackgroundDrawable(ColorDrawable(Color.BLACK))
        logger = EventLogger(applicationContext)
        settings = CompanionSettings(applicationContext)
        store = CompanionHubStore(applicationContext)
        buildUi()
        when {
            intent?.action == Intent.ACTION_ASSIST -> Unit
            else -> Unit
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            statusView.text = "マイク権限が必要です"
            resultView.text = "音声アシスタントを使うために許可してください"
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST_RECORD_AUDIO)
        } else {
            startListening()
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        resetSessionForRelaunch()
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            statusView.text = "マイク権限が必要です"
            resultView.text = "音声アシスタントを使うために許可してください"
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST_RECORD_AUDIO)
        } else {
            startListening()
        }
    }

    private fun resetSessionForRelaunch() {
        finishRunnable?.let { mainHandler.removeCallbacks(it) }
        finishRunnable = null
        ttsWatchdog?.let { mainHandler.removeCallbacks(it) }
        ttsWatchdog = null
        ttsSpeaking = false
        try {
            tts?.stop()
        } catch (_: Throwable) {
        }
        releaseFocusIfHeld()
        try {
            speechRecognizer?.destroy()
        } catch (_: Throwable) {
        }
        speechRecognizer = null
        listening = false
        busy = false
        replied = false
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQUEST_RECORD_AUDIO) return
        if (grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            startListening()
        } else {
            logger.log(CompanionEvents.ASSIST_FAILED, meta = mapOf("reason" to "permission_denied"))
            reply("マイク権限が拒否されました", isError = true, logMode = "screen")
        }
    }

    override fun onDestroy() {
        destroyed = true
        mainHandler.removeCallbacksAndMessages(null)
        finishRunnable?.let { mainHandler.removeCallbacks(it) }
        ttsWatchdog?.let { mainHandler.removeCallbacks(it) }
        executor.shutdownNow()
        listening = false
        try {
            speechRecognizer?.destroy()
        } catch (_: Throwable) {
        }
        speechRecognizer = null
        val callbacks = ttsCallbacks.toList()
        ttsCallbacks.clear()
        for (callback in callbacks) callback(false)
        try {
            tts?.stop()
            tts?.shutdown()
        } catch (_: Throwable) {
        }
        tts = null
        releaseFocusIfHeld()
        super.onDestroy()
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.BLACK)
            setPadding(64, 64, 64, 64)
        }
        val title = TextView(this).apply {
            text = "Watch Assistant"
            setTextColor(Color.parseColor("#90A4AE"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
            gravity = Gravity.CENTER
        }
        statusView = TextView(this).apply {
            text = "起動中…"
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 24f)
            gravity = Gravity.CENTER
        }
        resultView = TextView(this).apply {
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 20f)
            gravity = Gravity.CENTER
            maxLines = 8
            ellipsize = TextUtils.TruncateAt.END
        }
        root.addView(title)
        root.addView(statusView)
        root.addView(resultView)
        setContentView(root)
    }

    private fun startListening() {
        if (listening || busy || replied || destroyed) return
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            logger.log(CompanionEvents.ASSIST_FAILED, meta = mapOf("reason" to "recognizer_unavailable"))
            reply("音声認識を利用できません", isError = true, logMode = "screen")
            return
        }
        statusView.text = "聞き取り中…"
        resultView.text = ""
        speechRecognizer?.let {
            try {
                it.destroy()
            } catch (_: Throwable) {
            }
        }
        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this).also {
            it.setRecognitionListener(recognitionListener)
        }
        listening = true
        logger.log(CompanionEvents.ASSIST_LISTEN_START, meta = mapOf("input" to "speech"))
        val recognizeIntent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ja-JP")
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "ja-JP")
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 5000L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 5000L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS, 5000L)
        }
        try {
            speechRecognizer?.startListening(recognizeIntent)
        } catch (t: Throwable) {
            listening = false
            logger.log(
                CompanionEvents.ASSIST_FAILED,
                meta = mapOf("reason" to "start_error", "error" to t.javaClass.simpleName),
            )
            reply("音声認識を開始できませんでした", isError = true, logMode = "screen")
        }
    }

    private val recognitionListener = object : RecognitionListener {
        override fun onReadyForSpeech(params: Bundle?) {
            if (!listening) return
            statusView.text = "どうぞ話してください"
        }

        override fun onBeginningOfSpeech() {
            if (!listening) return
            statusView.text = "聞き取り中…"
        }

        override fun onRmsChanged(rmsdB: Float) = Unit

        override fun onBufferReceived(buffer: ByteArray?) = Unit

        override fun onEndOfSpeech() {
            if (!listening) return
            statusView.text = "認識中…"
        }

        override fun onError(error: Int) {
            if (!listening) return
            listening = false
            val name = when (error) {
                SpeechRecognizer.ERROR_AUDIO -> "ERROR_AUDIO"
                SpeechRecognizer.ERROR_CLIENT -> "ERROR_CLIENT"
                SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "ERROR_INSUFFICIENT_PERMISSIONS"
                SpeechRecognizer.ERROR_NETWORK -> "ERROR_NETWORK"
                SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "ERROR_NETWORK_TIMEOUT"
                SpeechRecognizer.ERROR_NO_MATCH -> "ERROR_NO_MATCH"
                SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "ERROR_RECOGNIZER_BUSY"
                SpeechRecognizer.ERROR_SERVER -> "ERROR_SERVER"
                SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "ERROR_SPEECH_TIMEOUT"
                else -> "ERROR_$error"
            }
            logger.log(
                CompanionEvents.ASSIST_FAILED,
                meta = mapOf("reason" to "speech_error", "code" to name),
            )
            if (error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
                reply("マイク権限がありません", isError = true, logMode = "screen")
            } else {
                reply("聞き取れませんでした", isError = true, logMode = "screen")
            }
        }

        override fun onResults(results: Bundle?) {
            if (!listening) return
            listening = false
            val text = results
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                ?.trim()
                .orEmpty()
            if (text.isEmpty()) {
                logger.log(CompanionEvents.ASSIST_FAILED, meta = mapOf("reason" to "empty_result"))
                reply("聞き取れませんでした", isError = true, logMode = "screen")
                return
            }
            handleUtterance(text)
        }

        override fun onPartialResults(partialResults: Bundle?) {
            if (!listening) return
            val partial = partialResults
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                .orEmpty()
            if (partial.isNotEmpty()) {
                resultView.text = partial
            }
        }

        override fun onEvent(eventType: Int, params: Bundle?) = Unit
    }

    private fun handleUtterance(text: String) {
        logger.log(
            CompanionEvents.ASSIST_RESULT,
            meta = mapOf("textLen" to text.length.toString(), "input" to "speech"),
        )
        val stopwatchState = settings.loadStopwatch()
        val decision = CommandRouter.route(text, stopwatchActive = stopwatchState.isActive)
        val routeName = when (decision) {
            is RouteDecision.SetTimer -> "timer"
            is RouteDecision.SetAlarm -> "alarm"
            is RouteDecision.Stopwatch -> "stopwatch"
            RouteDecision.QueryTime -> "time"
            RouteDecision.QueryDate -> "date"
            RouteDecision.QueryBattery -> "battery"
            RouteDecision.OpenFlashlight -> "flashlight"
            is RouteDecision.AskBackend -> "backend"
            is RouteDecision.LocalError -> "local_error"
            RouteDecision.Empty -> "empty"
        }
        logger.log(
            CompanionEvents.ASSIST_ROUTE,
            meta = mapOf("route" to routeName, "input" to "earbuds"),
        )
        executeDecision(decision)
    }

    private fun executeDecision(decision: RouteDecision) {
        when (decision) {
            is RouteDecision.SetTimer -> handleTimer(decision)
            is RouteDecision.SetAlarm -> handleAlarm(decision)
            is RouteDecision.Stopwatch -> handleStopwatch(decision.action)
            RouteDecision.QueryTime -> handleQueryTime()
            RouteDecision.QueryDate -> handleQueryDate()
            RouteDecision.QueryBattery -> handleQueryBattery()
            RouteDecision.OpenFlashlight -> reply("スマホの画面ライトは対象外です", isError = true, logMode = null)
            is RouteDecision.AskBackend -> sendToBackend(decision.text)
            is RouteDecision.LocalError -> reply(decision.message, isError = true, logMode = null)
            RouteDecision.Empty -> {
                logger.log(CompanionEvents.ASSIST_FAILED, meta = mapOf("reason" to "empty_route"))
                reply("聞き取れませんでした", isError = true, logMode = null)
            }
        }
    }

    private fun handleStopwatch(action: StopwatchAction) {
        val now = android.os.SystemClock.elapsedRealtime()
        val current = settings.loadStopwatch(now)
        val next = when (action) {
            StopwatchAction.START, StopwatchAction.RESUME -> current.start(now)
            StopwatchAction.STOP -> current.stop(now)
            StopwatchAction.RESET -> current.reset()
            StopwatchAction.STATUS -> current
        }
        if (action != StopwatchAction.STATUS) {
            settings.saveStopwatch(next, now)
        }
        val elapsed = next.elapsedMillis(now)
        val spoken = when (action) {
            StopwatchAction.START -> if (current.running) {
                "計測中 ${StopwatchFormatter.formatSpokenDuration(elapsed)}"
            } else if (current.accumulatedMillis > 0L) {
                "ストップウォッチを再開"
            } else {
                "ストップウォッチを開始"
            }
            StopwatchAction.RESUME -> if (current.running) {
                "計測中 ${StopwatchFormatter.formatSpokenDuration(elapsed)}"
            } else {
                "ストップウォッチを再開"
            }
            StopwatchAction.STOP -> if (current.running) {
                "${StopwatchFormatter.formatSpokenDuration(elapsed)}で停止"
            } else {
                "停止中です ${StopwatchFormatter.formatSpokenDuration(elapsed)}"
            }
            StopwatchAction.RESET -> "ストップウォッチをリセット"
            StopwatchAction.STATUS -> "経過は${StopwatchFormatter.formatSpokenDuration(elapsed)}です"
        }
        logger.log(
            AssistantEvents.STOPWATCH_ACTION,
            meta = mapOf(
                "action" to action.name.lowercase(),
                "running" to next.running.toString(),
                "elapsedMs" to elapsed.toString(),
                "input" to "earbuds",
            ),
        )
        reply(spoken, isError = false, logMode = null)
    }

    private fun handleQueryTime() {
        val cal = Calendar.getInstance()
        val msg = LocalInfoFormatter.formatTime(
            cal.get(Calendar.HOUR_OF_DAY),
            cal.get(Calendar.MINUTE),
        )
        logger.log(
            AssistantEvents.LOCAL_INFO_SHOWN,
            meta = mapOf("kind" to "time", "input" to "earbuds"),
        )
        reply(msg, isError = false, logMode = null)
    }

    private fun handleQueryDate() {
        val cal = Calendar.getInstance()
        val msg = LocalInfoFormatter.formatDate(
            cal.get(Calendar.MONTH) + 1,
            cal.get(Calendar.DAY_OF_MONTH),
            cal.get(Calendar.DAY_OF_WEEK),
        )
        logger.log(
            AssistantEvents.LOCAL_INFO_SHOWN,
            meta = mapOf("kind" to "date", "input" to "earbuds"),
        )
        reply(msg, isError = false, logMode = null)
    }

    private fun handleQueryBattery() {
        val batteryIntent = registerReceiver(null, android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = batteryIntent?.getIntExtra(android.os.BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = batteryIntent?.getIntExtra(android.os.BatteryManager.EXTRA_SCALE, -1) ?: -1
        val percent = if (level >= 0 && scale > 0) {
            (level * 100) / scale
        } else {
            val bm = getSystemService(android.os.BatteryManager::class.java)
            bm?.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
        }
        val status = batteryIntent?.getIntExtra(android.os.BatteryManager.EXTRA_STATUS, -1) ?: -1
        val isCharging = status == android.os.BatteryManager.BATTERY_STATUS_CHARGING ||
            status == android.os.BatteryManager.BATTERY_STATUS_FULL
        val msg = LocalInfoFormatter.formatBattery(percent, isCharging)
        logger.log(
            AssistantEvents.LOCAL_INFO_SHOWN,
            meta = mapOf("kind" to "battery", "level" to percent.toString(), "input" to "earbuds"),
        )
        reply(msg, isError = false, logMode = null)
    }

    private fun handleTimer(decision: RouteDecision.SetTimer) {
        statusView.text = "タイマー設定中…"
        val intent = Intent(AlarmClock.ACTION_SET_TIMER).apply {
            putExtra(AlarmClock.EXTRA_LENGTH, decision.durationSeconds)
            putExtra(AlarmClock.EXTRA_SKIP_UI, true)
            putExtra(AlarmClock.EXTRA_MESSAGE, "タイマー")
        }
        val ok = try {
            startActivity(intent)
            true
        } catch (t: Throwable) {
            logger.log(
                CompanionEvents.ASSIST_FAILED,
                meta = mapOf("reason" to "timer_launch", "error" to t.javaClass.simpleName),
            )
            false
        }
        if (ok) {
            logger.log(
                AssistantEvents.TIMER_SET,
                meta = mapOf(
                    "seconds" to decision.durationSeconds.toString(),
                    "mode" to "alarm_clock",
                    "input" to "earbuds",
                ),
            )
            reply(decision.confirmation, isError = false, logMode = null)
        } else {
            reply("タイマーを設定できませんでした", isError = true, logMode = null)
        }
    }

    private fun handleAlarm(decision: RouteDecision.SetAlarm) {
        statusView.text = "アラーム設定中…"
        val intent = Intent(AlarmClock.ACTION_SET_ALARM).apply {
            putExtra(AlarmClock.EXTRA_HOUR, decision.hour)
            putExtra(AlarmClock.EXTRA_MINUTES, decision.minute)
            putExtra(AlarmClock.EXTRA_SKIP_UI, true)
            putExtra(AlarmClock.EXTRA_MESSAGE, "アラーム")
        }
        val ok = try {
            startActivity(intent)
            true
        } catch (t: Throwable) {
            logger.log(
                CompanionEvents.ASSIST_FAILED,
                meta = mapOf("reason" to "alarm_launch", "error" to t.javaClass.simpleName),
            )
            false
        }
        if (ok) {
            logger.log(
                AssistantEvents.ALARM_SET,
                meta = mapOf(
                    "hour" to decision.hour.toString(),
                    "minute" to decision.minute.toString(),
                    "input" to "earbuds",
                ),
            )
            reply(decision.confirmation, isError = false, logMode = null)
        } else {
            reply("アラームを設定できませんでした", isError = true, logMode = null)
        }
    }

    private fun sendToBackend(text: String) {
        if (busy || replied) return
        busy = true
        statusView.text = "問い合わせ中…"
        resultView.text = ""
        val requestId = UUID.randomUUID().toString()
        logger.log(
            CompanionEvents.CHAT_SEND,
            meta = mapOf(
                "requestId" to requestId,
                "source" to CompanionProtocol.SOURCE_EARBUDS,
                "textLen" to text.length.toString(),
            ),
        )
        if (!settings.isConfigured()) {
            val failedAt = System.currentTimeMillis()
            logger.log(
                CompanionEvents.CHAT_FAILED,
                latencyMs = 0L,
                meta = mapOf(
                    "requestId" to requestId,
                    "source" to CompanionProtocol.SOURCE_EARBUDS,
                    "errorCode" to ErrorCodes.NOT_CONFIGURED,
                    "retryable" to "false",
                ),
            )
            reply("スマホ側のバックエンドURLが未設定です", isError = true, logMode = null)
            return
        }
        when (val stage = ThreeStageGate.enter(
            applicationContext, logger, store, settings, requestId,
            CompanionProtocol.SOURCE_EARBUDS, text,
        )) {
            is ThreeStageOutcome.Executed -> {
                busy = false
                executeDecision(stage.decision)
                return
            }
            ThreeStageOutcome.Queued -> {
                reply("判定しています。結果はあとでお知らせします", isError = false, logMode = null)
                return
            }
            ThreeStageOutcome.Legacy -> Unit
        }
        val baseUrl = settings.backendUrl
        val apiToken = settings.apiToken
        executor.execute {
            val result = HttpBackendClient(baseUrl, apiToken)
                .postChat(CompanionProtocol.SOURCE_EARBUDS, text)
            mainHandler.post {
                if (destroyed || isFinishing || isDestroyed) return@post
                handleChatResult(requestId, text, result)
            }
        }
    }

    private fun handleChatResult(
        requestId: String,
        text: String,
        result: io.github.centervil.watchassistant.phone.backend.ChatCallResult,
    ) {
        val latency = result.latencyMillis
        when (val outcome = result.outcome) {
            is ChatOutcome.SelfAnswer -> {
                logger.log(
                    CompanionEvents.CHAT_SELF_ANSWER,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to requestId,
                        "source" to CompanionProtocol.SOURCE_EARBUDS,
                        "replyLen" to outcome.reply.length.toString(),
                    ),
                )
                reply(outcome.reply, isError = false, logMode = null)
            }
            is ChatOutcome.LocalAction -> {
                logger.log(
                    CompanionEvents.CHAT_ACTION,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to requestId,
                        "source" to CompanionProtocol.SOURCE_EARBUDS,
                        "actionType" to (ActionIntentParser.toPayload(outcome.decision)?.type ?: "unknown"),
                    ),
                )
                executeDecision(outcome.decision)
            }
            is ChatOutcome.RejectedAction -> {
                logger.log(
                    CompanionEvents.CHAT_ACTION_REJECTED,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to requestId,
                        "source" to CompanionProtocol.SOURCE_EARBUDS,
                        "actionType" to (outcome.rawActionType ?: ""),
                    ),
                )
                reply(outcome.fallbackReply, isError = false, logMode = null)
            }
            is ChatOutcome.Dispatched -> {
                logger.log(
                    CompanionEvents.CHAT_DISPATCHED,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to requestId,
                        "source" to CompanionProtocol.SOURCE_EARBUDS,
                        "queueId" to outcome.queueId,
                        "replyLen" to outcome.reply.length.toString(),
                    ),
                )
                val now = System.currentTimeMillis()
                store.updateQueue { items ->
                    MuseQueue.addDispatched(
                        items,
                        outcome.queueId,
                        CompanionProtocol.SOURCE_EARBUDS,
                        now,
                    )
                }
                logger.log(
                    CompanionEvents.QUEUE_PERSISTED,
                    meta = mapOf(
                        "queueId" to outcome.queueId,
                        "source" to CompanionProtocol.SOURCE_EARBUDS,
                    ),
                )
                CompanionHubService.start(applicationContext)
                reply(outcome.reply, isError = false, logMode = null)
            }
            is ChatOutcome.Failure -> {
                logger.log(
                    CompanionEvents.CHAT_FAILED,
                    latencyMs = latency,
                    meta = mapOf(
                        "requestId" to requestId,
                        "source" to CompanionProtocol.SOURCE_EARBUDS,
                        "errorCode" to outcome.errorCode,
                        "retryable" to outcome.retryable.toString(),
                    ),
                )
                if (outcome.retryable) {
                    val now = System.currentTimeMillis()
                    var evicted: OutboxRequest? = null
                    store.updateOutbox { items ->
                        val enqueued = OutboxPolicy.enqueue(
                            items = items,
                            request = OutboxRequest(
                                requestId = requestId,
                                source = CompanionProtocol.SOURCE_EARBUDS,
                                text = text,
                                createdAtMillis = now,
                                nextAttemptAtMillis = now,
                            ),
                            now = now,
                        )
                        evicted = enqueued.evicted
                        enqueued.items
                    }
                    if (evicted != null) {
                        logger.log(
                            CompanionEvents.OUTBOX_DROPPED,
                            meta = mapOf(
                                "requestId" to evicted?.requestId.orEmpty(),
                                "source" to CompanionProtocol.SOURCE_EARBUDS,
                                "reason" to "queue_full",
                            ),
                        )
                    }
                    logger.log(
                        CompanionEvents.OUTBOX_ENQUEUED,
                        meta = mapOf(
                            "requestId" to requestId,
                            "source" to CompanionProtocol.SOURCE_EARBUDS,
                        ),
                    )
                    CompanionHubService.start(applicationContext)
                    reply("届きませんでした。あとで再送します", isError = true, logMode = null)
                } else {
                    reply(outcome.message, isError = true, logMode = null)
                }
            }
        }
    }

    private fun reply(message: String, isError: Boolean, logMode: String?) {
        if (replied || destroyed) return
        replied = true
        busy = false
        listening = false
        statusView.text = if (isError) "エラー" else "完了"
        resultView.text = message
        vibrateShort()
        if (detectHeadsetConnected()) {
            speakToHeadsetThenFinish(message)
        } else {
            logger.log(
                CompanionEvents.ASSIST_REPLY,
                meta = mapOf(
                    "mode" to (logMode ?: "screen"),
                    "replyLen" to message.length.toString(),
                    "isError" to isError.toString(),
                ),
            )
            scheduleFinish(1800L)
        }
    }

    private fun speakToHeadsetThenFinish(message: String) {
        if (!requestFocus()) {
            logger.log(
                CompanionEvents.ASSIST_REPLY,
                meta = mapOf(
                    "mode" to "headset_focus_denied",
                    "replyLen" to message.length.toString(),
                ),
            )
            scheduleFinish(1200L)
            return
        }
        ensureTts { ready ->
            if (destroyed || isFinishing || isDestroyed) return@ensureTts
            if (!ready) {
                logger.log(
                    CompanionEvents.ASSIST_REPLY,
                    meta = mapOf(
                        "mode" to "headset_tts_unavailable",
                        "replyLen" to message.length.toString(),
                    ),
                )
                releaseFocusIfHeld()
                scheduleFinish(1200L)
                return@ensureTts
            }
            val chunks = ReplyTextChunker.split(message)
            if (chunks.isEmpty()) {
                releaseFocusIfHeld()
                scheduleFinish(600L)
                return@ensureTts
            }
            logger.log(
                CompanionEvents.ASSIST_REPLY,
                meta = mapOf(
                    "mode" to "headset_tts",
                    "chunks" to chunks.size.toString(),
                    "replyLen" to message.length.toString(),
                ),
            )
            val prefix = "assist-"
            ttsLastUtteranceId = "$prefix${chunks.lastIndex}"
            ttsSpeaking = true
            val engine = tts ?: run {
                ttsSpeaking = false
                releaseFocusIfHeld()
                scheduleFinish(800L)
                return@ensureTts
            }
            for ((index, chunk) in chunks.withIndex()) {
                if (!ttsSpeaking || destroyed) return@ensureTts
                val mode = if (index == 0) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD
                val result = engine.speak(chunk, mode, null, "$prefix$index")
                if (result == TextToSpeech.ERROR) {
                    onAssistTtsFailure("speak_error")
                    return@ensureTts
                }
            }
            val watchdog = Runnable {
                if (ttsSpeaking && !destroyed) {
                    ttsSpeaking = false
                    try {
                        tts?.stop()
                    } catch (_: Throwable) {
                    }
                    onAssistTtsFailure("timeout")
                }
            }
            ttsWatchdog = watchdog
            mainHandler.postDelayed(watchdog, 30_000L)
        }
    }

    private fun onAssistTtsFailure(reason: String) {
        ttsSpeaking = false
        ttsWatchdog?.let { mainHandler.removeCallbacks(it) }
        logger.log(
            CompanionEvents.REPLY_TTS_INTERRUPTED,
            meta = mapOf("queueId" to "assist", "reason" to reason),
        )
        try {
            tts?.stop()
        } catch (_: Throwable) {
        }
        releaseFocusIfHeld()
        scheduleFinish(500L)
    }

    private fun ensureTts(onReady: (Boolean) -> Unit) {
        if (ttsReady) {
            onReady(true)
            return
        }
        if (ttsFailed) {
            onReady(false)
            return
        }
        ttsCallbacks += onReady
        if (tts != null) return
        tts = TextToSpeech(applicationContext) { status ->
            mainHandler.post {
                if (destroyed) {
                    notifyTtsReady(false)
                    return@post
                }
                val engine = tts
                if (status != TextToSpeech.SUCCESS || engine == null) {
                    ttsFailed = true
                    notifyTtsReady(false)
                    return@post
                }
                val langResult = engine.setLanguage(Locale.JAPANESE)
                if (langResult == TextToSpeech.LANG_MISSING_DATA ||
                    langResult == TextToSpeech.LANG_NOT_SUPPORTED
                ) {
                    ttsFailed = true
                    notifyTtsReady(false)
                    return@post
                }
                engine.setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build(),
                )
                engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) = Unit

                    override fun onDone(utteranceId: String?) {
                        mainHandler.post { handleAssistTtsDone(utteranceId) }
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        mainHandler.post { onAssistTtsFailure("tts_error") }
                    }

                    override fun onError(utteranceId: String?, errorCode: Int) {
                        mainHandler.post { onAssistTtsFailure("tts_error") }
                    }

                    override fun onStop(utteranceId: String?, interrupted: Boolean) = Unit
                })
                ttsReady = true
                notifyTtsReady(true)
            }
        }
    }

    private fun notifyTtsReady(ready: Boolean) {
        val callbacks = ttsCallbacks.toList()
        ttsCallbacks.clear()
        for (callback in callbacks) callback(ready)
    }

    private fun handleAssistTtsDone(utteranceId: String?) {
        if (destroyed || !ttsSpeaking) return
        if (utteranceId != ttsLastUtteranceId) return
        ttsSpeaking = false
        ttsWatchdog?.let { mainHandler.removeCallbacks(it) }
        releaseFocusIfHeld()
        finishNow()
    }

    private fun requestFocus(): Boolean {
        val attributes = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ASSISTANT)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
            .build()
        val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
            .setAudioAttributes(attributes)
            .setAcceptsDelayedFocusGain(false)
            .setWillPauseWhenDucked(false)
            .setOnAudioFocusChangeListener { change ->
                mainHandler.post { handleAssistFocusChange(change) }
            }
            .build()
        val audioManager = getSystemService(AudioManager::class.java)
        val result = try {
            audioManager.requestAudioFocus(request)
        } catch (_: Throwable) {
            AudioManager.AUDIOFOCUS_REQUEST_FAILED
        }
        focusRequested = true
        focusRequest = request
        if (result == AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
            focusAcquired = true
            logger.log(
                CompanionEvents.REPLY_FOCUS_ACQUIRED,
                meta = mapOf("queueId" to "assist", "usage" to "assistant"),
            )
            return true
        }
        logger.log(
            CompanionEvents.REPLY_FOCUS_DENIED,
            meta = mapOf("queueId" to "assist", "result" to result.toString()),
        )
        return false
    }

    private fun handleAssistFocusChange(change: Int) {
        if (destroyed) return
        if (change == AudioManager.AUDIOFOCUS_LOSS ||
            change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT ||
            change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK
        ) {
            focusAcquired = false
            if (ttsSpeaking) {
                onAssistTtsFailure("focus_loss")
            }
        }
    }

    private fun releaseFocusIfHeld() {
        if (!focusRequested) return
        val request = focusRequest
        val hadFocus = focusAcquired
        focusRequested = false
        focusAcquired = false
        focusRequest = null
        try {
            request?.let { getSystemService(AudioManager::class.java).abandonAudioFocusRequest(it) }
        } catch (_: Throwable) {
        }
        logger.log(
            CompanionEvents.REPLY_FOCUS_RELEASED,
            meta = mapOf("queueId" to "assist", "hadFocus" to hadFocus.toString()),
        )
    }

    private fun scheduleFinish(delayMillis: Long) {
        finishRunnable?.let { mainHandler.removeCallbacks(it) }
        val runnable = Runnable { finishNow() }
        finishRunnable = runnable
        mainHandler.postDelayed(runnable, delayMillis)
    }

    private fun finishNow() {
        finishRunnable?.let { mainHandler.removeCallbacks(it) }
        finishRunnable = null
        releaseFocusIfHeld()
        if (destroyed || isFinishing || isDestroyed) return
        finish()
    }

    private fun detectHeadsetConnected(): Boolean {
        val audioManager = getSystemService(AudioManager::class.java)
        val kinds = try {
            audioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS).map { device ->
                when (device.type) {
                    AudioDeviceInfo.TYPE_BLUETOOTH_A2DP -> AudioOutputKind.BLUETOOTH_A2DP
                    AudioDeviceInfo.TYPE_BLUETOOTH_SCO -> AudioOutputKind.BLUETOOTH_SCO
                    AudioDeviceInfo.TYPE_WIRED_HEADSET,
                    AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
                    -> AudioOutputKind.WIRED_HEADSET
                    AudioDeviceInfo.TYPE_USB_HEADSET -> AudioOutputKind.USB_HEADSET
                    AudioDeviceInfo.TYPE_BUILTIN_SPEAKER -> AudioOutputKind.BUILTIN_SPEAKER
                    AudioDeviceInfo.TYPE_BUILTIN_EARPIECE -> AudioOutputKind.BUILTIN_EARPIECE
                    else -> AudioOutputKind.OTHER
                }
            }
        } catch (_: Throwable) {
            emptyList()
        }
        return AudioRoutePolicy.isHeadsetConnected(kinds)
    }

    private fun vibrateShort() {
        try {
            val vibrator = getSystemService(Vibrator::class.java)
            vibrator.vibrate(VibrationEffect.createOneShot(80L, VibrationEffect.DEFAULT_AMPLITUDE))
        } catch (_: Throwable) {
        }
    }

    companion object {
        private const val REQUEST_RECORD_AUDIO = 2001
    }
}
