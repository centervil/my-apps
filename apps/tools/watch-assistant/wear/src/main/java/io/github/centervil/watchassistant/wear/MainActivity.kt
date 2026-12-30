package io.github.centervil.watchassistant.wear

import android.Manifest
import android.app.Activity
import android.content.ComponentName
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.AssistantRequest
import io.github.centervil.watchassistant.core.CommandRouter
import io.github.centervil.watchassistant.core.ErrorCodes
import io.github.centervil.watchassistant.core.ListenLatencyMetrics
import io.github.centervil.watchassistant.core.ReplyTextFormatter
import io.github.centervil.watchassistant.core.RouteDecision
import io.github.centervil.watchassistant.core.TransportResult
import io.github.centervil.watchassistant.wear.debug.DebugUtterance
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.logging.WearSettings
import io.github.centervil.watchassistant.wear.messaging.WearDataLayerTransport
import io.github.centervil.watchassistant.wear.recognition.RecognitionServiceResolver
import io.github.centervil.watchassistant.wear.speech.AssistantSpeaker
import io.github.centervil.watchassistant.wear.timer.TimerLaunchResult
import io.github.centervil.watchassistant.wear.timer.TimerLauncher
import io.github.centervil.watchassistant.wear.update.AvailableUpdate
import io.github.centervil.watchassistant.wear.update.UpdateManager
import io.github.centervil.watchassistant.wear.util.Haptics
import io.github.centervil.watchassistant.wear.util.RoundInsetLinearLayout
import java.util.UUID

class MainActivity : Activity() {
    private lateinit var logger: EventLogger
    private lateinit var settings: WearSettings
    private lateinit var speaker: AssistantSpeaker
    private lateinit var transport: WearDataLayerTransport
    private lateinit var timerLauncher: TimerLauncher
    private lateinit var updateManager: UpdateManager

    private lateinit var statusView: TextView
    private lateinit var partialView: TextView
    private lateinit var responseView: TextView
    private lateinit var retryButton: Button
    private lateinit var updateButton: Button
    private lateinit var logsButton: Button

    private var speechRecognizer: SpeechRecognizer? = null
    private var recognizerComponent: String? = null
    private var listeningActive = false
    private var launchStartedAt = 0L
    private var permissionReadyAt = 0L
    private var listeningStartRequestedAt = 0L
    private var speechEndedAt: Long? = null
    private var recognizedAt = 0L
    private var activeInputSource = "speech"
    private var pendingRequestId: String? = null
    private var pendingTimeout: Runnable? = null
    private var pendingUpdate: AvailableUpdate? = null
    private var source = "launcher"
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        launchStartedAt = SystemClock.elapsedRealtime()
        source = mapSource(intent?.action)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        logger = EventLogger(this)
        settings = WearSettings(this)
        speaker = AssistantSpeaker(this, logger)
        transport = WearDataLayerTransport(applicationContext)
        timerLauncher = TimerLauncher(applicationContext, logger)
        updateManager = UpdateManager(applicationContext, logger)
        buildUi()
        logger.log(AssistantEvents.APP_START, meta = mapOf("source" to source))
        handleTimerFiredIntent(intent)
        updateManager.checkOnLaunch(
            trigger = "launch",
            onUpdateAvailable = { update ->
                if (isFinishing || isDestroyed) return@checkOnLaunch
                pendingUpdate = update
                updateButton.text = "更新 v${update.versionName}"
                updateButton.visibility = View.VISIBLE
            },
            onStatus = { message ->
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    if (pendingUpdate != null) {
                        updateButton.text = message
                        updateButton.visibility = View.VISIBLE
                    }
                }
            },
        )
        val injected = DebugUtterance.injectIfPresent(intent, logger) { text, inputSource ->
            handleInjectedUtterance(text, inputSource)
        }
        if (injected) return
        ensurePermissionThenStart()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        source = mapSource(intent.action)
        launchStartedAt = SystemClock.elapsedRealtime()
        cancelPendingBackend()
        listeningActive = false
        logger.log(
            AssistantEvents.APP_START,
            meta = mapOf("source" to source, "relaunch" to "true"),
        )
        handleTimerFiredIntent(intent)
        val injected = DebugUtterance.injectIfPresent(intent, logger) { text, inputSource ->
            handleInjectedUtterance(text, inputSource)
        }
        if (injected) return
        ensurePermissionThenStart()
    }

    private fun handleTimerFiredIntent(intent: Intent?) {
        if (intent?.getBooleanExtra("timer_fired", false) == true) {
            val seconds = intent.getIntExtra("duration_seconds", 0)
            statusView.text = "タイマー完了"
            val msg = "${ReplyTextFormatter.durationText(seconds)}のタイマーが終了しました"
            responseView.text = msg
            speaker.speak(msg)
            Haptics.vibrate(this, 1200L)
            retryButton.text = "もう一度"
            retryButton.visibility = View.VISIBLE
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        cancelPendingBackend()
        resetRecognizer()
        speaker.shutdown()
        updateManager.shutdown()
        mainHandler.removeCallbacksAndMessages(null)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        when (requestCode) {
            REQUEST_RECORD_AUDIO -> {
                if (grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                    permissionReadyAt = SystemClock.elapsedRealtime()
                    startListening()
                } else {
                    statusView.text = "マイク権限が拒否されました"
                    responseView.text = "設定でこのアプリのマイク権限を許可してから再試行してください"
                    retryButton.text = "権限を許可"
                    retryButton.visibility = View.VISIBLE
                    logger.log("permission_denied", meta = mapOf("permission" to "RECORD_AUDIO"))
                }
            }
            REQUEST_POST_NOTIFICATIONS -> {
                logger.log(
                    "notification_permission_result",
                    meta = mapOf(
                        "granted" to (
                            grantResults.isNotEmpty() &&
                                grantResults[0] == PackageManager.PERMISSION_GRANTED
                            ).toString(),
                    ),
                )
            }
        }
    }

    private fun buildUi() {
        val root = RoundInsetLinearLayout(this, dp(12)).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
        }
        statusView = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 14f
            text = "準備中…"
        }
        partialView = TextView(this).apply {
            setTextColor(Color.parseColor("#B0BEC5"))
            textSize = 16f
        }
        responseView = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 18f
        }
        val textContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(statusView)
            addView(partialView)
            addView(responseView)
        }
        val scroll = ScrollView(this).apply {
            addView(textContainer)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        retryButton = Button(this).apply {
            text = "もう一度"
            textSize = 12f
            minWidth = 0
            minimumWidth = 0
            minHeight = 0
            minimumHeight = 0
            setPadding(4, 8, 4, 8)
            visibility = View.GONE
            setOnClickListener { onRetryClicked() }
        }
        updateButton = Button(this).apply {
            text = "更新"
            textSize = 12f
            minWidth = 0
            minimumWidth = 0
            minHeight = 0
            minimumHeight = 0
            setPadding(4, 8, 4, 8)
            visibility = View.GONE
            setOnClickListener {
                val update = pendingUpdate ?: return@setOnClickListener
                updateButton.isEnabled = false
                updateManager.downloadAndInstall(update, automatic = false) { message ->
                    runOnUiThread {
                        updateButton.text = message
                        updateButton.isEnabled = true
                    }
                }
            }
        }
        logsButton = Button(this).apply {
            text = "ログ"
            textSize = 12f
            minWidth = 0
            minimumWidth = 0
            minHeight = 0
            minimumHeight = 0
            setPadding(4, 8, 4, 8)
            setOnClickListener {
                startActivity(Intent(this@MainActivity, LogsActivity::class.java))
            }
        }
        val buttonRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        buttonRow.addView(
            retryButton,
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f),
        )
        buttonRow.addView(
            updateButton,
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f),
        )
        buttonRow.addView(
            logsButton,
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f),
        )
        root.addView(scroll)
        root.addView(buttonRow)
        setContentView(root)
    }

    private fun ensurePermissionThenStart() {
        retryButton.visibility = View.GONE
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            permissionReadyAt = 0L
            statusView.text = "マイク権限が必要です"
            responseView.text = "音声認識のためにマイク権限を許可してください"
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST_RECORD_AUDIO)
            return
        }
        permissionReadyAt = launchStartedAt
        startListening()
    }

    private fun onRetryClicked() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            permissionReadyAt = SystemClock.elapsedRealtime()
            startListening()
        } else {
            openAppSettings()
        }
    }

    private fun handleInjectedUtterance(text: String, inputSource: String) {
        listeningActive = false
        cancelPendingBackend()
        retryButton.visibility = View.GONE
        partialView.text = ""
        responseView.text = ""
        beginRouting(text, inputSource, logSpeechResult = false)
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private fun openAppSettings() {
        try {
            val intent = Intent(
                Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.parse("package:$packageName"),
            ).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(intent)
        } catch (_: Throwable) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST_RECORD_AUDIO)
        }
    }

    private fun requestNotificationPermissionIfNeeded() {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_POST_NOTIFICATIONS)
        }
    }

    private fun startListening() {
        retryButton.visibility = View.GONE
        partialView.text = ""
        responseView.text = ""
        statusView.text = "聞き取り中…"
        speechEndedAt = null
        recognizedAt = 0L
        activeInputSource = "speech"
        cancelPendingBackend()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        val selection = RecognitionServiceResolver.resolve(this)
        val componentName = selection.component?.let { ComponentName.unflattenFromString(it) }
        if (componentName == null) {
            statusView.text = "音声認識を利用できません"
            responseView.text = "端末の音声認識サービスが見つかりませんでした"
            retryButton.text = "再試行"
            retryButton.visibility = View.VISIBLE
            logger.log(
                AssistantEvents.SPEECH_UNAVAILABLE,
                meta = mapOf("reason" to selection.reason),
            )
            return
        }
        if (speechRecognizer != null && recognizerComponent != selection.component) {
            resetRecognizer()
        }
        if (speechRecognizer == null) {
            speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this, componentName).also {
                it.setRecognitionListener(recognitionListener)
            }
            recognizerComponent = selection.component
        }
        listeningActive = true
        listeningStartRequestedAt = SystemClock.elapsedRealtime()
        val readyAt = if (permissionReadyAt > 0L) permissionReadyAt else launchStartedAt
        val latency = ListenLatencyMetrics.listenStart(
            now = listeningStartRequestedAt,
            launchStartedAt = launchStartedAt,
            permissionReadyAt = readyAt,
        )
        logger.log(
            AssistantEvents.LISTEN_START,
            latencyMs = latency.totalMs,
            meta = mapOf(
                "measure" to "launch_to_listen_start",
                "includesPermissionWait" to (latency.permissionWaitMs > 0L).toString(),
                "permissionWaitMs" to latency.permissionWaitMs.toString(),
                "recognizer" to (selection.component ?: "none"),
                "recognizerReason" to selection.reason,
            ),
        )
        logger.log(
            AssistantEvents.LISTEN_START_AFTER_PERMISSION,
            latencyMs = latency.excludingPermissionMs,
            meta = mapOf(
                "measure" to "permission_ready_to_listen_start",
                "recognizer" to (selection.component ?: "none"),
                "recognizerReason" to selection.reason,
            ),
        )
        val recognizeIntent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ja-JP")
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "ja-JP")
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        }
        try {
            speechRecognizer?.startListening(recognizeIntent)
        } catch (t: Throwable) {
            listeningActive = false
            onSpeechFailure("start_error", t.javaClass.simpleName)
        }
    }

    private fun resetRecognizer() {
        try {
            speechRecognizer?.destroy()
        } catch (_: Throwable) {
        }
        speechRecognizer = null
        recognizerComponent = null
    }

    private fun onSpeechFailure(reason: String, detail: String) {
        listeningActive = false
        logger.log(
            AssistantEvents.LISTEN_ERROR,
            meta = mapOf("reason" to reason, "detail" to detail),
        )
        statusView.text = "聞き取れませんでした"
        responseView.text = "もう一度話してください"
        retryButton.text = "もう一度"
        retryButton.visibility = View.VISIBLE
    }

    private fun onSpeechError(error: Int) {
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
        logger.log(AssistantEvents.LISTEN_ERROR, meta = mapOf("code" to name))

        try {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } catch (_: Throwable) {
        }

        if (error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
            resetRecognizer()
            statusView.text = "マイク権限がありません"
            responseView.text = "マイク権限を許可してください"
            retryButton.text = "権限を許可"
            retryButton.visibility = View.VISIBLE
            return
        }
        if (error == SpeechRecognizer.ERROR_RECOGNIZER_BUSY || error == SpeechRecognizer.ERROR_CLIENT) {
            resetRecognizer()
        }
        statusView.text = "聞き取れませんでした"
        responseView.text = when (error) {
            SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "もう一度話してください"
            SpeechRecognizer.ERROR_NETWORK,
            SpeechRecognizer.ERROR_NETWORK_TIMEOUT,
            SpeechRecognizer.ERROR_SERVER -> "音声認識のネットワークエラー ($name)"
            else -> "音声認識エラー ($name)"
        }
        retryButton.text = "もう一度"
        retryButton.visibility = View.VISIBLE
    }

    private val recognitionListener = object : RecognitionListener {
        override fun onReadyForSpeech(params: Bundle?) {
            if (!listeningActive) return
            val now = SystemClock.elapsedRealtime()
            statusView.text = "どうぞ話してください"
            logger.log(
                AssistantEvents.LISTEN_READY,
                latencyMs = (now - launchStartedAt).coerceAtLeast(0),
            )
        }

        override fun onBeginningOfSpeech() {
            if (!listeningActive) return
            statusView.text = "聞き取り中…"
        }

        override fun onRmsChanged(rmsdB: Float) {}

        override fun onBufferReceived(buffer: ByteArray?) {}

        override fun onEndOfSpeech() {
            if (!listeningActive) return
            speechEndedAt = SystemClock.elapsedRealtime()
            statusView.text = "認識中…"
            logger.log(AssistantEvents.SPEECH_END)
        }

        override fun onError(error: Int) {
            if (!listeningActive) return
            listeningActive = false
            onSpeechError(error)
        }

        override fun onResults(results: Bundle?) {
            if (!listeningActive) return
            listeningActive = false
            val now = SystemClock.elapsedRealtime()
            speechEndedAt?.let { ended ->
                logger.log(
                    AssistantEvents.SPEECH_END_TO_RESULT,
                    latencyMs = (now - ended).coerceAtLeast(0),
                )
            }
            val text = results
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                ?.trim()
                .orEmpty()
            if (text.isEmpty()) {
                onSpeechFailure("empty_result", "empty")
                return
            }
            beginRouting(text, "speech", logSpeechResult = true)
        }

        override fun onPartialResults(partialResults: Bundle?) {
            if (!listeningActive) return
            val partial = partialResults
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                .orEmpty()
            if (partial.isNotEmpty()) {
                partialView.text = partial
                statusView.text = "聞き取り中…"
            }
        }

        override fun onEvent(eventType: Int, params: Bundle?) {}
    }

    private fun beginRouting(text: String, inputSource: String, logSpeechResult: Boolean) {
        recognizedAt = SystemClock.elapsedRealtime()
        activeInputSource = inputSource
        statusView.text = "認識しました"
        partialView.text = text
        if (logSpeechResult) {
            logger.log(
                AssistantEvents.SPEECH_RESULT,
                meta = mapOf(
                    "text" to text,
                    "length" to text.length.toString(),
                    "input" to inputSource,
                ),
            )
        }
        routeRecognizedText(text, inputSource)
    }

    private fun routeRecognizedText(text: String, inputSource: String) {
        val decision = CommandRouter.route(text)
        val routeName = when (decision) {
            is RouteDecision.SetTimer -> "timer"
            is RouteDecision.SetAlarm -> "alarm"
            is RouteDecision.AskBackend -> "backend"
            is RouteDecision.LocalError -> "local_error"
            RouteDecision.Empty -> "empty"
        }
        logger.log(
            AssistantEvents.ROUTE,
            meta = mapOf("route" to routeName, "text" to text, "input" to inputSource),
        )
        when (decision) {
            is RouteDecision.SetTimer -> handleTimer(decision)
            is RouteDecision.SetAlarm -> handleAlarm(decision)
            is RouteDecision.AskBackend -> sendToBackend(decision.text)
            is RouteDecision.LocalError -> finishWithReply(decision.message)
            RouteDecision.Empty -> {
                statusView.text = "聞き取れませんでした"
                retryButton.text = "もう一度"
                retryButton.visibility = View.VISIBLE
            }
        }
    }

    private fun handleTimer(decision: RouteDecision.SetTimer) {
        val result = timerLauncher.startTimer(decision.durationSeconds)
        val latency = (SystemClock.elapsedRealtime() - recognizedAt).coerceAtLeast(0)
        when (result) {
            TimerLaunchResult.SystemTimer -> {
                logger.log(
                    AssistantEvents.TIMER_SET,
                    latencyMs = latency,
                    meta = mapOf(
                        "seconds" to decision.durationSeconds.toString(),
                        "mode" to "system",
                        "input" to activeInputSource,
                    ),
                )
                finishWithReply(decision.confirmation)
            }
            TimerLaunchResult.FallbackTimer -> {
                logger.log(
                    AssistantEvents.TIMER_SET,
                    latencyMs = latency,
                    meta = mapOf(
                        "seconds" to decision.durationSeconds.toString(),
                        "mode" to "fallback",
                        "input" to activeInputSource,
                    ),
                )
                statusView.text = "アシスタント内蔵タイマーで開始"
                responseView.text =
                    "内蔵タイマー (${ReplyTextFormatter.durationText(decision.durationSeconds)}) を開始しました"
                speaker.speak(responseView.text.toString())
                Haptics.vibrate(this, 120L)
                retryButton.text = "もう一度"
                retryButton.visibility = View.VISIBLE
                requestNotificationPermissionIfNeeded()
            }
        }
    }

    private fun handleAlarm(decision: RouteDecision.SetAlarm) {
        val ok = timerLauncher.startAlarm(decision.hour, decision.minute)
        val latency = (SystemClock.elapsedRealtime() - recognizedAt).coerceAtLeast(0)
        if (ok) {
            logger.log(
                AssistantEvents.ALARM_SET,
                latencyMs = latency,
                meta = mapOf(
                    "hour" to decision.hour.toString(),
                    "minute" to decision.minute.toString(),
                    "input" to activeInputSource,
                ),
            )
            finishWithReply(decision.confirmation)
        } else {
            logger.log(
                AssistantEvents.ALARM_SET,
                latencyMs = latency,
                meta = mapOf("result" to "failed", "input" to activeInputSource),
            )
            finishWithReply("アラームを設定できませんでした", statusText = "エラー")
        }
    }

    private fun sendToBackend(text: String) {
        val id = UUID.randomUUID().toString()
        val inputSource = activeInputSource
        pendingRequestId = id
        statusView.text = "スマホへ送信中…"
        retryButton.visibility = View.GONE
        val sentAt = SystemClock.elapsedRealtime()
        logger.log(
            AssistantEvents.BACKEND_SEND,
            meta = mapOf("requestId" to id, "text" to text, "input" to inputSource),
        )
        val timeoutRunnable = Runnable {
            if (pendingRequestId == id) {
                pendingRequestId = null
                pendingTimeout = null
                transport.cancel(id)
                val elapsed = (SystemClock.elapsedRealtime() - sentAt).coerceAtLeast(0)
                logger.log(
                    AssistantEvents.BACKEND_TIMEOUT,
                    latencyMs = elapsed,
                    meta = mapOf("requestId" to id, "input" to inputSource),
                )
                finishWithReply(
                    message = "タイムアウトしました。スマホまたはバックエンドから応答がありません",
                    statusText = "タイムアウト",
                )
            }
        }
        pendingTimeout = timeoutRunnable
        mainHandler.postDelayed(timeoutRunnable, AssistantProtocol.REQUEST_TIMEOUT_MILLIS)

        transport.send(AssistantRequest(id, text, System.currentTimeMillis())) { result ->
            runOnUiThread {
                if (pendingRequestId != id) return@runOnUiThread
                pendingRequestId = null
                pendingTimeout?.let { mainHandler.removeCallbacks(it) }
                pendingTimeout = null
                val roundTripMs = (SystemClock.elapsedRealtime() - sentAt).coerceAtLeast(0)
                when (result) {
                    is TransportResult.Success -> {
                        val response = result.response
                        val replyText = if (response.ok) {
                            response.text?.takeIf { it.isNotBlank() }
                        } else {
                            null
                        }
                        if (replyText != null) {
                            logger.log(
                                AssistantEvents.BACKEND_RESPONSE,
                                latencyMs = roundTripMs,
                                meta = buildMap {
                                    put("requestId", id)
                                    put("input", inputSource)
                                    put(
                                        "backendLatencyMs",
                                        (response.backendLatencyMillis ?: -1).toString(),
                                    )
                                    response.serverTime?.let { put("serverTime", it) }
                                },
                            )
                            responseView.text = replyText
                            finishWithReply(replyText, statusText = "返答を受信")
                        } else {
                            val code = response.errorCode ?: ErrorCodes.BAD_RESPONSE
                            val message = response.error ?: "バックエンドからエラーが返されました"
                            logger.log(
                                AssistantEvents.BACKEND_ERROR,
                                latencyMs = roundTripMs,
                                meta = mapOf(
                                    "requestId" to id,
                                    "input" to inputSource,
                                    "code" to code,
                                    "error" to message,
                                ),
                            )
                            finishWithReply("エラー: $message", statusText = "エラー")
                        }
                    }
                    is TransportResult.Failure -> {
                        logger.log(
                            AssistantEvents.BACKEND_ERROR,
                            latencyMs = roundTripMs,
                            meta = mapOf(
                                "requestId" to id,
                                "input" to inputSource,
                                "code" to result.errorCode,
                                "error" to result.message,
                            ),
                        )
                        finishWithReply("エラー: ${result.message}", statusText = "エラー")
                    }
                }
            }
        }
    }

    private fun cancelPendingBackend() {
        pendingRequestId?.let { transport.cancel(it) }
        pendingRequestId = null
        pendingTimeout?.let { mainHandler.removeCallbacks(it) }
        pendingTimeout = null
    }

    private fun finishWithReply(
        message: String,
        statusText: String = "完了",
    ) {
        statusView.text = statusText
        responseView.text = message
        speaker.speak(message)
        Haptics.vibrate(this)
        logger.log(
            AssistantEvents.RESPONSE_SPOKEN,
            meta = mapOf("input" to activeInputSource),
        )
        retryButton.text = "もう一度"
        retryButton.visibility = View.VISIBLE
        try {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } catch (_: Throwable) {
        }
    }

    private fun mapSource(action: String?): String = when (action) {
        Intent.ACTION_ASSIST -> "assist"
        "android.intent.action.VOICE_COMMAND" -> "voice_command"
        ACTION_START_LISTENING -> "tile_or_complication"
        else -> "launcher"
    }

    companion object {
        const val ACTION_START_LISTENING =
            "io.github.centervil.watchassistant.action.START_LISTENING"
        private const val REQUEST_RECORD_AUDIO = 1001
        private const val REQUEST_POST_NOTIFICATIONS = 1002
    }
}
