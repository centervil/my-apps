package io.github.centervil.watchassistant.wear

import android.Manifest
import android.app.Activity
import android.content.ComponentName
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import io.github.centervil.watchassistant.core.ArcMode
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.AssistantRequest
import io.github.centervil.watchassistant.core.AssistantUiState
import io.github.centervil.watchassistant.core.CommandRouter
import io.github.centervil.watchassistant.core.ErrorCodes
import io.github.centervil.watchassistant.core.ListenLatencyMetrics
import io.github.centervil.watchassistant.core.ReplyTextFormatter
import io.github.centervil.watchassistant.core.RouteDecision
import io.github.centervil.watchassistant.core.TimerCountdown
import io.github.centervil.watchassistant.core.TransportResult
import io.github.centervil.watchassistant.core.WearUiPolicy
import io.github.centervil.watchassistant.wear.debug.DebugUtterance
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.logging.WearSettings
import io.github.centervil.watchassistant.wear.messaging.QueueReplyBridge
import io.github.centervil.watchassistant.wear.messaging.WearDataLayerTransport
import io.github.centervil.watchassistant.wear.recognition.RecognitionServiceResolver
import io.github.centervil.watchassistant.wear.speech.AssistantSpeaker
import io.github.centervil.watchassistant.wear.timer.TimerLaunchResult
import io.github.centervil.watchassistant.wear.timer.TimerLauncher
import io.github.centervil.watchassistant.wear.ui.ArcView
import io.github.centervil.watchassistant.wear.ui.PillButton
import io.github.centervil.watchassistant.wear.ui.TimerRingView
import io.github.centervil.watchassistant.wear.update.UpdateManager
import io.github.centervil.watchassistant.wear.update.UpdateScheduler
import io.github.centervil.watchassistant.wear.util.Haptics
import io.github.centervil.watchassistant.wear.util.RoundInsetLinearLayout
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

class MainActivity : Activity() {
    private lateinit var logger: EventLogger
    private lateinit var settings: WearSettings
    private lateinit var speaker: AssistantSpeaker
    private lateinit var transport: WearDataLayerTransport
    private lateinit var timerLauncher: TimerLauncher
    private lateinit var updateManager: UpdateManager

    private lateinit var arcView: ArcView
    private lateinit var mainRoot: View
    private lateinit var timerRoot: View
    private lateinit var clockView: TextView
    private lateinit var centerView: TextView
    private lateinit var hintView: TextView
    private lateinit var retryButton: PillButton
    private lateinit var timerRingView: TimerRingView
    private lateinit var timerCloseButton: PillButton
    private lateinit var timerRepeatButton: PillButton

    private var currentUiState = AssistantUiState.IDLE
    private var timerScreenVisible = false
    private var activityResumed = false
    private var timerDurationSeconds = 0
    private var timerTotalSeconds = 0
    private var timerEndElapsedMillis = 0L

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
    private var source = "launcher"
    private val mainHandler = Handler(Looper.getMainLooper())

    private val clockTicker = object : Runnable {
        override fun run() {
            clockView.text = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())
            val now = System.currentTimeMillis()
            val delay = (60_000L - (now % 60_000L)).coerceAtLeast(1_000L)
            mainHandler.postDelayed(this, delay)
        }
    }

    private val timerTicker = object : Runnable {
        override fun run() {
            if (!timerScreenVisible) return
            val remaining = TimerCountdown.remainingSeconds(
                timerEndElapsedMillis,
                SystemClock.elapsedRealtime(),
            )
            timerRingView.update(remaining, timerTotalSeconds)
            if (remaining > 0 && activityResumed) {
                mainHandler.postDelayed(this, TIMER_TICK_MILLIS)
            }
        }
    }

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
        UpdateScheduler.enqueuePeriodic(applicationContext, logger)
        buildUi()
        logger.log(AssistantEvents.APP_START, meta = mapOf("source" to source))
        updateManager.checkOnLaunch(
            trigger = "launch",
            onUpdateAvailable = {},
            onStatus = {},
        )
        val debugUiApplied = DebugUtterance.applyUiDirective(intent, logger) { state, text, seconds ->
            applyDebugUi(state, text, seconds)
        }
        if (debugUiApplied) return
        if (handleTimerFiredIntent(intent)) return
        val injected = DebugUtterance.injectIfPresent(intent, logger) { text, inputSource ->
            handleInjectedUtterance(text, inputSource)
        }
        if (injected) return
        if (handleQueueReplyIntent(intent) || consumePendingQueueReply()) return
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
        UpdateScheduler.enqueuePeriodic(applicationContext, logger)
        updateManager.checkOnLaunch(
            trigger = "relaunch",
            onUpdateAvailable = {},
            onStatus = {},
        )
        val debugUiApplied = DebugUtterance.applyUiDirective(intent, logger) { state, text, seconds ->
            applyDebugUi(state, text, seconds)
        }
        if (debugUiApplied) return
        if (handleTimerFiredIntent(intent)) return
        hideTimerScreen()
        if (handleQueueReplyIntent(intent) || consumePendingQueueReply()) return
        val injected = DebugUtterance.injectIfPresent(intent, logger) { text, inputSource ->
            handleInjectedUtterance(text, inputSource)
        }
        if (injected) return
        ensurePermissionThenStart()
    }

    override fun onResume() {
        super.onResume()
        activityResumed = true
        arcView.onHostResume()
        QueueReplyBridge.setActiveListener { reply, queueId ->
            runOnUiThread {
                if (activityResumed && !isFinishing && !isDestroyed) {
                    showQueueReply(reply, queueId, "foreground")
                }
            }
        }
        mainHandler.removeCallbacks(clockTicker)
        mainHandler.post(clockTicker)
        if (timerScreenVisible) startTimerTicker()
        if (consumePendingQueueReply()) return
    }

    override fun onPause() {
        activityResumed = false
        QueueReplyBridge.setActiveListener(null)
        mainHandler.removeCallbacks(clockTicker)
        stopTimerTicker()
        arcView.onHostPause()
        super.onPause()
    }

    override fun onDestroy() {
        super.onDestroy()
        QueueReplyBridge.setActiveListener(null)
        cancelPendingBackend()
        stopTimerTicker()
        mainHandler.removeCallbacks(clockTicker)
        resetRecognizer()
        arcView.stopAnimation()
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
                    setUiState(AssistantUiState.ERROR)
                    centerView.text = "マイク権限が拒否されました"
                    hintView.text = "設定で許可してください"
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
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        arcView = ArcView(this)
        root.addView(
            arcView,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ),
        )
        mainRoot = buildMainScreen()
        timerRoot = buildTimerScreen()
        root.addView(
            mainRoot,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ),
        )
        root.addView(
            timerRoot,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ),
        )
        timerRoot.visibility = View.GONE
        setContentView(root)
        setUiState(AssistantUiState.IDLE)
    }

    private fun buildMainScreen(): View {
        val root = RoundInsetLinearLayout(this, dp(12)).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
        }
        clockView = TextView(this).apply {
            setTextColor(Color.parseColor("#B0BEC5"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            includeFontPadding = false
            gravity = Gravity.CENTER
            maxLines = 1
        }
        val iconView = ImageView(this).apply {
            setImageResource(R.drawable.ic_launcher)
            alpha = 0.9f
            layoutParams = LinearLayout.LayoutParams(dp(22), dp(22)).apply {
                topMargin = dp(2)
            }
        }
        centerView = TextView(this).apply {
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            includeFontPadding = false
            maxLines = 3
            ellipsize = TextUtils.TruncateAt.END
            setAutoSizeTextTypeUniformWithConfiguration(
                14,
                24,
                1,
                TypedValue.COMPLEX_UNIT_SP,
            )
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f,
            )
        }
        hintView = TextView(this).apply {
            setTextColor(Color.parseColor("#90A4AE"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            includeFontPadding = false
            gravity = Gravity.CENTER
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }
        retryButton = PillButton(this, "もう一度").apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                dp(WearUiPolicy.PRIMARY_BUTTON_HEIGHT_DP),
            ).apply {
                topMargin = dp(4)
            }
            setOnClickListener { onRetryClicked() }
        }
        root.addView(clockView)
        root.addView(iconView)
        root.addView(centerView)
        root.addView(hintView)
        root.addView(retryButton)
        return root
    }

    private fun buildTimerScreen(): View {
        val root = RoundInsetLinearLayout(this, dp(10)).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.BLACK)
        }
        timerRingView = TimerRingView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                dp(WearUiPolicy.TIMER_RING_SIZE_DP),
                dp(WearUiPolicy.TIMER_RING_SIZE_DP),
            )
        }
        timerCloseButton = PillButton(this, "閉じる").apply {
            setOnClickListener { closeTimerScreen() }
        }
        timerRepeatButton = PillButton(this, "もう一度").apply {
            setOnClickListener { repeatTimer() }
        }
        val buttonRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                topMargin = dp(WearUiPolicy.TIMER_BUTTON_TOP_MARGIN_DP)
            }
        }
        val buttonHeight = dp(WearUiPolicy.TIMER_BUTTON_HEIGHT_DP)
        buttonRow.addView(
            timerCloseButton,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, buttonHeight),
        )
        buttonRow.addView(
            timerRepeatButton,
            LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                buttonHeight,
            ).apply {
                marginStart = dp(WearUiPolicy.TIMER_BUTTON_GAP_DP)
            },
        )
        root.addView(timerRingView)
        root.addView(buttonRow)
        return root
    }

    private fun setUiState(state: AssistantUiState) {
        currentUiState = state
        if (!timerScreenVisible) {
            arcView.setState(state)
        }
    }

    private fun hideTimerScreen() {
        timerScreenVisible = false
        stopTimerTicker()
        timerRoot.visibility = View.GONE
        mainRoot.visibility = View.VISIBLE
        arcView.setState(currentUiState)
    }

    private fun showTimerScreen(durationSeconds: Int, alreadyCompleted: Boolean = false) {
        timerDurationSeconds = durationSeconds.coerceAtLeast(0)
        timerTotalSeconds = timerDurationSeconds
        timerScreenVisible = true
        mainRoot.visibility = View.GONE
        timerRoot.visibility = View.VISIBLE
        arcView.setMode(ArcMode.HIDDEN)
        val now = SystemClock.elapsedRealtime()
        timerEndElapsedMillis = if (alreadyCompleted) {
            now
        } else {
            now + timerDurationSeconds * 1000L
        }
        val remaining = TimerCountdown.remainingSeconds(timerEndElapsedMillis, SystemClock.elapsedRealtime())
        timerRingView.update(remaining, timerTotalSeconds)
        startTimerTicker()
    }

    private fun startTimerTicker() {
        mainHandler.removeCallbacks(timerTicker)
        if (!timerScreenVisible || !activityResumed) return
        timerTicker.run()
    }

    private fun stopTimerTicker() {
        mainHandler.removeCallbacks(timerTicker)
    }

    private fun closeTimerScreen() {
        stopTimerTicker()
        timerScreenVisible = false
        finish()
    }

    private fun repeatTimer() {
        val duration = timerDurationSeconds
        if (duration <= 0) return
        val result = timerLauncher.startTimer(duration)
        val mode = if (result == TimerLaunchResult.SystemTimer) "system" else "fallback"
        logger.log(
            AssistantEvents.TIMER_SET,
            latencyMs = 0L,
            meta = mapOf(
                "seconds" to duration.toString(),
                "mode" to mode,
                "input" to "timer_repeat",
            ),
        )
        if (result == TimerLaunchResult.FallbackTimer) {
            requestNotificationPermissionIfNeeded()
        }
        Haptics.vibrate(this, 120L)
        showTimerScreen(duration)
    }

    private fun applyDebugUi(state: String, text: String, timerSeconds: Int) {
        listeningActive = false
        cancelPendingBackend()
        when (state.lowercase()) {
            "timer" -> showTimerScreen(if (timerSeconds > 0) timerSeconds else 180)
            "listening", "partial" -> {
                hideTimerScreen()
                retryButton.visibility = View.GONE
                centerView.text = text
                hintView.text = "聞き取り中…"
                setUiState(AssistantUiState.LISTENING)
            }
            "processing" -> {
                hideTimerScreen()
                retryButton.visibility = View.GONE
                centerView.text = text
                hintView.text = "処理中…"
                setUiState(AssistantUiState.PROCESSING)
            }
            "result" -> {
                hideTimerScreen()
                centerView.text = text.ifBlank { "3分タイマーを開始" }
                hintView.text = "完了"
                retryButton.text = "もう一度"
                retryButton.visibility = View.VISIBLE
                setUiState(AssistantUiState.RESULT)
            }
            "error" -> {
                hideTimerScreen()
                centerView.text = text.ifBlank { "聞き取れませんでした" }
                hintView.text = "エラー"
                retryButton.text = "もう一度"
                retryButton.visibility = View.VISIBLE
                setUiState(AssistantUiState.ERROR)
            }
        }
    }

    private fun handleTimerFiredIntent(intent: Intent?): Boolean {
        if (intent?.getBooleanExtra("timer_fired", false) != true) return false
        val seconds = intent.getIntExtra("duration_seconds", 0)
        val msg = "${ReplyTextFormatter.durationText(seconds)}のタイマーが終了しました"
        centerView.text = msg
        hintView.text = "タイマー完了"
        retryButton.text = "もう一度"
        retryButton.visibility = View.VISIBLE
        setUiState(AssistantUiState.RESULT)
        speaker.speak(msg)
        Haptics.vibrate(this, 1200L)
        showTimerScreen(seconds, alreadyCompleted = true)
        return true
    }

    private fun handleQueueReplyIntent(intent: Intent?): Boolean {
        val reply = intent?.getStringExtra(EXTRA_QUEUE_REPLY)?.trim().orEmpty()
        if (reply.isEmpty()) return false
        val queueId = intent?.getStringExtra(EXTRA_QUEUE_REPLY_ID).orEmpty()
        settings.clearPendingQueueReply()
        showQueueReply(reply, queueId, "intent")
        return true
    }

    private fun consumePendingQueueReply(): Boolean {
        val reply = settings.pendingQueueReply.trim()
        if (reply.isEmpty()) return false
        val queueId = settings.pendingQueueReplyId
        settings.clearPendingQueueReply()
        showQueueReply(reply, queueId, "pending")
        return true
    }

    private fun showQueueReply(reply: String, queueId: String, surface: String) {
        cancelPendingBackend()
        listeningActive = false
        retryButton.visibility = View.GONE
        resetRecognizer()
        hideTimerScreen()
        logger.log(
            AssistantEvents.QUEUE_REPLY_RECEIVED,
            meta = mapOf(
                "queueId" to queueId,
                "length" to reply.length.toString(),
                "surface" to surface,
            ),
        )
        finishWithReply(
            reply,
            statusText = "Museから返答",
            state = AssistantUiState.RESULT,
        )
    }

    private fun ensurePermissionThenStart() {
        retryButton.visibility = View.GONE
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            permissionReadyAt = 0L
            setUiState(AssistantUiState.ERROR)
            centerView.text = "マイク権限が必要です"
            hintView.text = "音声認識のために許可してください"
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
        centerView.text = ""
        hintView.text = ""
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
        hideTimerScreen()
        retryButton.visibility = View.GONE
        centerView.text = ""
        hintView.text = "聞き取り中…"
        setUiState(AssistantUiState.LISTENING)
        speechEndedAt = null
        recognizedAt = 0L
        activeInputSource = "speech"
        cancelPendingBackend()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        val selection = RecognitionServiceResolver.resolve(this)
        val componentName = selection.component?.let { ComponentName.unflattenFromString(it) }
        if (componentName == null) {
            setUiState(AssistantUiState.ERROR)
            centerView.text = "音声認識を利用できません"
            hintView.text = "認識サービスが見つかりません"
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
        setUiState(AssistantUiState.ERROR)
        centerView.text = "聞き取れませんでした"
        hintView.text = "もう一度話してください"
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
        clearKeepScreenFlag()

        if (error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
            resetRecognizer()
            setUiState(AssistantUiState.ERROR)
            centerView.text = "マイク権限がありません"
            hintView.text = "マイク権限を許可してください"
            retryButton.text = "権限を許可"
            retryButton.visibility = View.VISIBLE
            return
        }
        if (error == SpeechRecognizer.ERROR_RECOGNIZER_BUSY || error == SpeechRecognizer.ERROR_CLIENT) {
            resetRecognizer()
        }
        setUiState(AssistantUiState.ERROR)
        hintView.text = "聞き取れませんでした"
        centerView.text = when (error) {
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
            hintView.text = "どうぞ話してください"
            logger.log(
                AssistantEvents.LISTEN_READY,
                latencyMs = (now - launchStartedAt).coerceAtLeast(0),
            )
        }

        override fun onBeginningOfSpeech() {
            if (!listeningActive) return
            hintView.text = "聞き取り中…"
        }

        override fun onRmsChanged(rmsdB: Float) {}

        override fun onBufferReceived(buffer: ByteArray?) {}

        override fun onEndOfSpeech() {
            if (!listeningActive) return
            speechEndedAt = SystemClock.elapsedRealtime()
            hintView.text = "認識中…"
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
                centerView.text = partial
                hintView.text = "聞き取り中…"
                if (currentUiState != AssistantUiState.LISTENING) {
                    setUiState(AssistantUiState.LISTENING)
                }
            }
        }

        override fun onEvent(eventType: Int, params: Bundle?) {}
    }

    private fun beginRouting(text: String, inputSource: String, logSpeechResult: Boolean) {
        recognizedAt = SystemClock.elapsedRealtime()
        activeInputSource = inputSource
        setUiState(AssistantUiState.PROCESSING)
        centerView.text = text
        hintView.text = "処理中…"
        retryButton.visibility = View.GONE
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
            is RouteDecision.LocalError -> finishWithReply(
                decision.message,
                statusText = "エラー",
                state = AssistantUiState.ERROR,
            )
            RouteDecision.Empty -> {
                setUiState(AssistantUiState.ERROR)
                centerView.text = "聞き取れませんでした"
                hintView.text = "もう一度話してください"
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
                setUiState(AssistantUiState.RESULT)
                centerView.text = decision.confirmation
                hintView.text = "タイマー開始"
                retryButton.visibility = View.GONE
                speaker.speak(decision.confirmation)
                Haptics.vibrate(this)
                logger.log(
                    AssistantEvents.RESPONSE_SPOKEN,
                    meta = mapOf("input" to activeInputSource),
                )
                clearKeepScreenFlag()
                showTimerScreen(decision.durationSeconds)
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
                val msg = "内蔵タイマー (${ReplyTextFormatter.durationText(decision.durationSeconds)}) を開始しました"
                setUiState(AssistantUiState.RESULT)
                centerView.text = msg
                hintView.text = "アシスタント内蔵タイマーで開始"
                retryButton.visibility = View.GONE
                speaker.speak(msg)
                Haptics.vibrate(this, 120L)
                logger.log(
                    AssistantEvents.RESPONSE_SPOKEN,
                    meta = mapOf("input" to activeInputSource),
                )
                requestNotificationPermissionIfNeeded()
                clearKeepScreenFlag()
                showTimerScreen(decision.durationSeconds)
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
            finishWithReply(
                decision.confirmation,
                statusText = "アラーム設定",
                state = AssistantUiState.RESULT,
            )
        } else {
            logger.log(
                AssistantEvents.ALARM_SET,
                latencyMs = latency,
                meta = mapOf("result" to "failed", "input" to activeInputSource),
            )
            finishWithReply(
                "アラームを設定できませんでした",
                statusText = "エラー",
                state = AssistantUiState.ERROR,
            )
        }
    }

    private fun sendToBackend(text: String) {
        val id = UUID.randomUUID().toString()
        val inputSource = activeInputSource
        pendingRequestId = id
        setUiState(AssistantUiState.PROCESSING)
        hintView.text = "送信中…"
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
                    message = "応答がありません",
                    statusText = "タイムアウト",
                    state = AssistantUiState.ERROR,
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
                                    put("dispatched", response.dispatched.toString())
                                    response.queueId?.let { put("queueId", it) }
                                },
                            )
                            if (response.dispatched) {
                                logger.log(
                                    AssistantEvents.BACKEND_DISPATCHED,
                                    meta = mapOf(
                                        "requestId" to id,
                                        "input" to inputSource,
                                        "queueId" to response.queueId.orEmpty(),
                                    ),
                                )
                            }
                            finishWithReply(
                                replyText,
                                statusText = "返答を受信",
                                state = AssistantUiState.RESULT,
                            )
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
                            finishWithReply(
                                "エラー: $message",
                                statusText = "エラー",
                                state = AssistantUiState.ERROR,
                            )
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
                        finishWithReply(
                            "エラー: ${result.message}",
                            statusText = "エラー",
                            state = AssistantUiState.ERROR,
                        )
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
        state: AssistantUiState = AssistantUiState.RESULT,
    ) {
        setUiState(state)
        centerView.text = message
        hintView.text = statusText
        speaker.speak(message)
        Haptics.vibrate(this)
        logger.log(
            AssistantEvents.RESPONSE_SPOKEN,
            meta = mapOf("input" to activeInputSource),
        )
        retryButton.text = "もう一度"
        retryButton.visibility = View.VISIBLE
        clearKeepScreenFlag()
    }

    private fun clearKeepScreenFlag() {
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
        const val ACTION_QUEUE_REPLY =
            "io.github.centervil.watchassistant.action.QUEUE_REPLY"
        const val EXTRA_QUEUE_REPLY = "queue_reply_text"
        const val EXTRA_QUEUE_REPLY_ID = "queue_reply_id"
        private const val REQUEST_RECORD_AUDIO = 1001
        private const val REQUEST_POST_NOTIFICATIONS = 1002
        private const val TIMER_TICK_MILLIS = 250L
    }
}
