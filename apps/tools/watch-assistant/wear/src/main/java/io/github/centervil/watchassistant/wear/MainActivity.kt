package io.github.centervil.watchassistant.wear

import android.Manifest
import android.app.Activity
import android.content.ComponentName
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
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
import io.github.centervil.watchassistant.core.ActionIntentParser
import io.github.centervil.watchassistant.core.ArcMode
import io.github.centervil.watchassistant.core.AssistantEvents
import io.github.centervil.watchassistant.core.AssistantProtocol
import io.github.centervil.watchassistant.core.AssistantRequest
import io.github.centervil.watchassistant.core.AssistantUiState
import io.github.centervil.watchassistant.core.CommandRouter
import io.github.centervil.watchassistant.core.ErrorCodes
import io.github.centervil.watchassistant.core.FillerFilter
import io.github.centervil.watchassistant.core.ListenLatencyMetrics
import io.github.centervil.watchassistant.core.LocalInfoFormatter
import io.github.centervil.watchassistant.core.ReplyTextFormatter
import io.github.centervil.watchassistant.core.RouteDecision
import io.github.centervil.watchassistant.core.StopwatchAction
import io.github.centervil.watchassistant.core.StopwatchFormatter
import io.github.centervil.watchassistant.core.StopwatchState
import io.github.centervil.watchassistant.core.TimerCountdown
import io.github.centervil.watchassistant.core.TransportResult
import io.github.centervil.watchassistant.core.SilencePolicy
import io.github.centervil.watchassistant.core.UtteranceAccumulator
import io.github.centervil.watchassistant.core.WearUiPolicy
import io.github.centervil.watchassistant.wear.debug.DebugUtterance
import io.github.centervil.watchassistant.wear.logging.EventLogger
import io.github.centervil.watchassistant.wear.logging.WearSettings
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
import java.util.Calendar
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
    private lateinit var stopwatchRoot: View
    private lateinit var flashlightRoot: View
    private lateinit var clockView: TextView
    private lateinit var centerView: TextView
    private lateinit var hintView: TextView
    private lateinit var retryButton: PillButton
    private lateinit var timerRingView: TimerRingView
    private lateinit var timerCloseButton: PillButton
    private lateinit var timerRepeatButton: PillButton
    private lateinit var stopwatchTimeView: TextView
    private lateinit var stopwatchStatusView: TextView
    private lateinit var stopwatchToggleButton: PillButton
    private lateinit var stopwatchResetButton: PillButton

    private var currentUiState = AssistantUiState.IDLE
    private var timerScreenVisible = false
    private var stopwatchScreenVisible = false
    private var flashlightScreenVisible = false
    private var savedScreenBrightness: Float? = null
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
    private var autoFinishRunnable: Runnable? = null
    private var speechTimeoutRunnable: Runnable? = null
    private val utteranceAccumulator = UtteranceAccumulator()
    private var listenSessionStartedAt = 0L
    private var lastSpeechActivityAt = 0L
    private var readySignaled = false
    private var speechInProgress = false
    private var recognizerBusyRetries = 0
    private var finalizeRunnable: Runnable? = null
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

    private val stopwatchTicker = object : Runnable {
        override fun run() {
            if (!stopwatchScreenVisible) return
            val state = settings.loadStopwatch()
            renderStopwatchState(state)
            if (state.running && activityResumed) {
                mainHandler.postDelayed(this, STOPWATCH_TICK_MILLIS)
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
            onStatus = {},
        )
        val debugUiApplied = DebugUtterance.applyUiDirective(intent, logger) { state, text, seconds ->
            applyDebugUi(state, text, seconds)
        }
        if (debugUiApplied) return
        if (handleTimerFiredIntent(intent)) return
        clearSuppressedQueueReplies(intent)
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
        cancelAutoFinish()
        listeningActive = false
        logger.log(
            AssistantEvents.APP_START,
            meta = mapOf("source" to source, "relaunch" to "true"),
        )
        UpdateScheduler.enqueuePeriodic(applicationContext, logger)
        updateManager.checkOnLaunch(
            trigger = "relaunch",
            onStatus = {},
        )
        val debugUiApplied = DebugUtterance.applyUiDirective(intent, logger) { state, text, seconds ->
            applyDebugUi(state, text, seconds)
        }
        if (debugUiApplied) return
        if (handleTimerFiredIntent(intent)) return
        hideOverlayScreens()
        clearSuppressedQueueReplies(intent)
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
        mainHandler.removeCallbacks(clockTicker)
        mainHandler.post(clockTicker)
        if (timerScreenVisible) startTimerTicker()
        if (stopwatchScreenVisible) {
            renderStopwatchState(settings.loadStopwatch())
            startStopwatchTicker()
        }
        settings.clearPendingQueueReply()
    }

    override fun onPause() {
        activityResumed = false
        mainHandler.removeCallbacks(clockTicker)
        stopTimerTicker()
        stopStopwatchTicker()
        restoreBrightnessIfNeeded()
        arcView.onHostPause()
        super.onPause()
    }

    override fun onDestroy() {
        super.onDestroy()
        cancelPendingBackend()
        cancelAutoFinish()
        stopTimerTicker()
        stopStopwatchTicker()
        restoreBrightnessIfNeeded()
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
                handleMicrophonePermissionResult(
                    grantResults.isNotEmpty() &&
                        grantResults[0] == PackageManager.PERMISSION_GRANTED,
                )
            }
            REQUEST_LAUNCH_PERMISSIONS -> {
                val notificationIndex = permissions.indexOf(Manifest.permission.POST_NOTIFICATIONS)
                if (notificationIndex >= 0) {
                    logNotificationPermissionResult(
                        grantResults.getOrNull(notificationIndex) ==
                            PackageManager.PERMISSION_GRANTED,
                    )
                }
                handleMicrophonePermissionResult(
                    checkSelfPermission(Manifest.permission.RECORD_AUDIO) ==
                        PackageManager.PERMISSION_GRANTED,
                )
            }
            REQUEST_POST_NOTIFICATIONS -> {
                logNotificationPermissionResult(
                    grantResults.isNotEmpty() &&
                        grantResults[0] == PackageManager.PERMISSION_GRANTED,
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
        stopwatchRoot = buildStopwatchScreen()
        flashlightRoot = buildFlashlightScreen()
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
        root.addView(
            stopwatchRoot,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ),
        )
        root.addView(
            flashlightRoot,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ),
        )
        timerRoot.visibility = View.GONE
        stopwatchRoot.visibility = View.GONE
        flashlightRoot.visibility = View.GONE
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

    private fun buildStopwatchScreen(): View {
        val root = RoundInsetLinearLayout(this, dp(10)).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.BLACK)
        }
        stopwatchTimeView = TextView(this).apply {
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 30f)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            fontFeatureSettings = "tnum"
            includeFontPadding = false
            gravity = Gravity.CENTER
            maxLines = 1
        }
        stopwatchStatusView = TextView(this).apply {
            setTextColor(Color.parseColor("#90A4AE"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            includeFontPadding = false
            gravity = Gravity.CENTER
            maxLines = 1
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                topMargin = dp(2)
            }
        }
        stopwatchToggleButton = PillButton(this, "停止").apply {
            setOnClickListener { onStopwatchToggleClicked() }
        }
        stopwatchResetButton = PillButton(this, "リセット").apply {
            setOnClickListener { onStopwatchResetClicked() }
        }
        val buttonRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                topMargin = dp(8)
            }
        }
        val buttonHeight = dp(WearUiPolicy.STOPWATCH_BUTTON_HEIGHT_DP)
        buttonRow.addView(
            stopwatchToggleButton,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, buttonHeight),
        )
        buttonRow.addView(
            stopwatchResetButton,
            LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                buttonHeight,
            ).apply {
                marginStart = dp(WearUiPolicy.STOPWATCH_BUTTON_GAP_DP)
            },
        )
        root.addView(stopwatchTimeView)
        root.addView(stopwatchStatusView)
        root.addView(buttonRow)
        return root
    }

    private fun buildFlashlightScreen(): View {
        val root = FrameLayout(this).apply {
            setBackgroundColor(Color.WHITE)
            isClickable = true
            isFocusable = true
            setOnClickListener { closeFlashlightScreen() }
        }
        val label = TextView(this).apply {
            text = "タップで終了"
            setTextColor(Color.parseColor("#757575"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            gravity = Gravity.CENTER
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL,
            ).apply {
                bottomMargin = dp(24)
            }
        }
        root.addView(label)
        return root
    }

    private fun setUiState(state: AssistantUiState) {
        currentUiState = state
        if (!timerScreenVisible && !stopwatchScreenVisible && !flashlightScreenVisible) {
            arcView.setState(state)
        }
    }

    private fun hideOverlayScreens() {
        timerScreenVisible = false
        stopwatchScreenVisible = false
        flashlightScreenVisible = false
        stopTimerTicker()
        stopStopwatchTicker()
        restoreBrightnessIfNeeded()
        timerRoot.visibility = View.GONE
        stopwatchRoot.visibility = View.GONE
        flashlightRoot.visibility = View.GONE
        mainRoot.visibility = View.VISIBLE
        arcView.setState(currentUiState)
    }

    private fun hideTimerScreen() {
        hideOverlayScreens()
    }

    private fun showTimerScreen(durationSeconds: Int, alreadyCompleted: Boolean = false) {
        cancelAutoFinish()
        stopwatchScreenVisible = false
        flashlightScreenVisible = false
        stopStopwatchTicker()
        restoreBrightnessIfNeeded()
        stopwatchRoot.visibility = View.GONE
        flashlightRoot.visibility = View.GONE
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

    private fun showStopwatchScreen(state: StopwatchState) {
        cancelAutoFinish()
        timerScreenVisible = false
        flashlightScreenVisible = false
        stopTimerTicker()
        restoreBrightnessIfNeeded()
        timerRoot.visibility = View.GONE
        flashlightRoot.visibility = View.GONE
        stopwatchScreenVisible = true
        mainRoot.visibility = View.GONE
        stopwatchRoot.visibility = View.VISIBLE
        arcView.setMode(ArcMode.HIDDEN)
        renderStopwatchState(state)
        if (state.running) {
            startStopwatchTicker()
        } else {
            stopStopwatchTicker()
        }
    }

    private fun renderStopwatchState(state: StopwatchState) {
        val elapsed = state.elapsedMillis(SystemClock.elapsedRealtime())
        stopwatchTimeView.text = StopwatchFormatter.formatDisplay(elapsed)
        stopwatchStatusView.text = when {
            state.running -> "計測中"
            elapsed > 0L -> "停止中"
            else -> "待機中"
        }
        stopwatchToggleButton.text = when {
            state.running -> "停止"
            elapsed > 0L -> "再開"
            else -> "開始"
        }
    }

    private fun startStopwatchTicker() {
        mainHandler.removeCallbacks(stopwatchTicker)
        if (!stopwatchScreenVisible || !activityResumed) return
        stopwatchTicker.run()
    }

    private fun stopStopwatchTicker() {
        mainHandler.removeCallbacks(stopwatchTicker)
    }

    private fun onStopwatchToggleClicked() {
        val now = SystemClock.elapsedRealtime()
        val current = settings.loadStopwatch(now)
        val next = if (current.running) current.stop(now) else current.start(now)
        settings.saveStopwatch(next, now)
        logger.log(
            AssistantEvents.STOPWATCH_ACTION,
            meta = mapOf(
                "action" to if (next.running) "start" else "stop",
                "elapsedMs" to next.elapsedMillis(now).toString(),
                "input" to "button",
            ),
        )
        Haptics.vibrate(this, 80L)
        showStopwatchScreen(next)
    }

    private fun onStopwatchResetClicked() {
        val now = SystemClock.elapsedRealtime()
        val next = settings.loadStopwatch(now).reset()
        settings.saveStopwatch(next, now)
        logger.log(
            AssistantEvents.STOPWATCH_ACTION,
            meta = mapOf("action" to "reset", "elapsedMs" to "0", "input" to "button"),
        )
        Haptics.vibrate(this, 80L)
        showStopwatchScreen(next)
    }

    private fun showFlashlightScreen() {
        cancelAutoFinish()
        timerScreenVisible = false
        stopwatchScreenVisible = false
        stopTimerTicker()
        stopStopwatchTicker()
        timerRoot.visibility = View.GONE
        stopwatchRoot.visibility = View.GONE
        mainRoot.visibility = View.GONE
        flashlightScreenVisible = true
        flashlightRoot.visibility = View.VISIBLE
        arcView.setMode(ArcMode.HIDDEN)
        try {
            val attrs = window.attributes
            if (savedScreenBrightness == null) {
                savedScreenBrightness = attrs.screenBrightness
            }
            attrs.screenBrightness = 1.0f
            window.attributes = attrs
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } catch (_: Throwable) {
        }
        Haptics.vibrate(this, 80L)
        logger.log(
            AssistantEvents.FLASHLIGHT_OPEN,
            meta = mapOf("input" to activeInputSource),
        )
    }

    private fun closeFlashlightScreen() {
        flashlightScreenVisible = false
        restoreBrightnessIfNeeded()
        logger.log(AssistantEvents.FLASHLIGHT_CLOSE)
        finish()
    }

    private fun restoreBrightnessIfNeeded() {
        val saved = savedScreenBrightness ?: return
        savedScreenBrightness = null
        try {
            val attrs = window.attributes
            attrs.screenBrightness = saved
            window.attributes = attrs
        } catch (_: Throwable) {
        }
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
            "stopwatch" -> showStopwatchScreen(settings.loadStopwatch())
            "flashlight" -> showFlashlightScreen()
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

    private fun clearSuppressedQueueReplies(intent: Intent?) {
        val pending = settings.pendingQueueReply
        if (pending.isNotEmpty()) {
            settings.clearPendingQueueReply()
            logger.log(
                AssistantEvents.BACKEND_REPLY_SUPPRESSED,
                meta = mapOf("surface" to "pending_cleared", "replyLen" to pending.length.toString()),
            )
        }
        val extra = intent?.getStringExtra(EXTRA_QUEUE_REPLY)
        if (!extra.isNullOrBlank()) {
            intent.removeExtra(EXTRA_QUEUE_REPLY)
            intent.removeExtra(EXTRA_QUEUE_REPLY_ID)
            logger.log(
                AssistantEvents.BACKEND_REPLY_SUPPRESSED,
                meta = mapOf("surface" to "intent_cleared", "replyLen" to extra.length.toString()),
            )
        }
    }

    private fun ensurePermissionThenStart() {
        retryButton.visibility = View.GONE
        val missingPermissions = mutableListOf<String>()
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            missingPermissions.add(Manifest.permission.RECORD_AUDIO)
            permissionReadyAt = 0L
            setUiState(AssistantUiState.ERROR)
            centerView.text = "マイク権限が必要です"
            hintView.text = "音声認識のために許可してください"
        }
        if (needsNotificationPermission()) {
            missingPermissions.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (missingPermissions.isNotEmpty()) {
            requestPermissions(missingPermissions.toTypedArray(), REQUEST_LAUNCH_PERMISSIONS)
            return
        }
        permissionReadyAt = launchStartedAt
        startListening()
    }

    private fun handleMicrophonePermissionResult(granted: Boolean) {
        if (granted) {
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

    private fun logNotificationPermissionResult(granted: Boolean) {
        logger.log(
            "notification_permission_result",
            meta = mapOf("granted" to granted.toString()),
        )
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

    private fun needsNotificationPermission(): Boolean =
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED

    private fun requestNotificationPermissionIfNeeded() {
        if (needsNotificationPermission()) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_POST_NOTIFICATIONS)
        }
    }

    private fun startListening() {
        cancelAutoFinish()
        cancelFinalize()
        hideOverlayScreens()
        utteranceAccumulator.reset()
        listenSessionStartedAt = SystemClock.elapsedRealtime()
        lastSpeechActivityAt = listenSessionStartedAt
        readySignaled = false
        speechInProgress = false
        recognizerBusyRetries = 0
        retryButton.visibility = View.GONE
        centerView.text = ""
        hintView.text = "聞き取り準備中…"
        setUiState(AssistantUiState.PREPARING)
        speechEndedAt = null
        recognizedAt = 0L
        activeInputSource = "speech"
        cancelPendingBackend()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        startRecognizer(firstStart = true)
    }

    /** 認識サービスを開始する。沈黙許容の継続時は firstStart=false で聞き直す。 */
    private fun startRecognizer(firstStart: Boolean) {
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
        if (!firstStart) {
            try {
                speechRecognizer?.startListening(recognizeIntent())
            } catch (t: Throwable) {
                listeningActive = false
                onSpeechFailure("start_error", t.javaClass.simpleName)
            }
            return
        }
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
        try {
            speechRecognizer?.startListening(recognizeIntent())
        } catch (t: Throwable) {
            listeningActive = false
            onSpeechFailure("start_error", t.javaClass.simpleName)
        }
    }

    private fun recognizeIntent(): Intent =
        Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ja-JP")
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "ja-JP")
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            // ヒントに過ぎない。沈黙許容の本体は SilencePolicy でこちら側が測る。
            putExtra(
                RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS,
                SilencePolicy.TOLERANCE_MILLIS,
            )
            putExtra(
                RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS,
                SilencePolicy.TOLERANCE_MILLIS,
            )
            putExtra(
                RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS,
                SilencePolicy.TOLERANCE_MILLIS,
            )
        }

    private fun cancelFinalize() {
        finalizeRunnable?.let { mainHandler.removeCallbacks(it) }
        finalizeRunnable = null
    }

    private fun hasMeaningfulText(): Boolean {
        val text = utteranceAccumulator.currentText
        return text.isNotEmpty() && !FillerFilter.isFillerOnly(text)
    }

    /**
     * 認識サービスが区切った。沈黙5秒をこちら側で測り、
     * その間は聞き直して続きを拾い、沈黙が満ちて初めて送信する。
     */
    private fun onRecognizerSegmentEnded() {
        val now = SystemClock.elapsedRealtime()
        val meaningful = hasMeaningfulText()
        speechInProgress = false
        // 区切りを確定し、次の区切りの発話が前区切りとの接頭辞比較で落ちないようにする。
        utteranceAccumulator.beginNewSegment()
        if (!SilencePolicy.shouldContinue(now, listenSessionStartedAt, lastSpeechActivityAt, meaningful)) {
            finalizeUtterance()
            return
        }
        cancelFinalize()
        if (meaningful) {
            val remaining = SilencePolicy.remainingSilenceMillis(now, lastSpeechActivityAt)
            val runnable = Runnable { finalizeUtterance() }
            finalizeRunnable = runnable
            mainHandler.postDelayed(runnable, remaining)
        }
        startRecognizer(firstStart = false)
    }

    private fun finalizeUtterance() {
        cancelFinalize()
        if (speechInProgress) {
            // 話している最中に切らない。少し待って再判定する。
            val runnable = Runnable { finalizeUtterance() }
            finalizeRunnable = runnable
            mainHandler.postDelayed(runnable, 1_000L)
            return
        }
        if (!listeningActive && !hasMeaningfulText()) return
        listeningActive = false
        try {
            speechRecognizer?.cancel()
        } catch (_: Throwable) {
        }
        val accumulated = utteranceAccumulator.currentText
        if (accumulated.isEmpty() || FillerFilter.isFillerOnly(accumulated)) {
            onSpeechFailure("empty_result", "empty_or_filler")
            return
        }
        beginRouting(accumulated, "speech", logSpeechResult = true)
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
            // 話せる瞬間の合図: 緑のアークへの変化に加え、短い振動で知らせる。
            if (!readySignaled) {
                readySignaled = true
                Haptics.vibrate(this@MainActivity, 40L)
            }
            setUiState(AssistantUiState.LISTENING)
            logger.log(
                AssistantEvents.LISTEN_READY,
                latencyMs = (now - launchStartedAt).coerceAtLeast(0),
            )
        }

        override fun onBeginningOfSpeech() {
            if (!listeningActive) return
            speechInProgress = true
            recognizerBusyRetries = 0
            lastSpeechActivityAt = SystemClock.elapsedRealtime()
            cancelFinalize()
            hintView.text = "聞き取り中…"
        }

        override fun onRmsChanged(rmsdB: Float) {}

        override fun onBufferReceived(buffer: ByteArray?) {}

        override fun onEndOfSpeech() {
            if (!listeningActive) return
            speechInProgress = false
            speechEndedAt = SystemClock.elapsedRealtime()
            lastSpeechActivityAt = speechEndedAt!!
            hintView.text = "聞き取り中…"
            logger.log(AssistantEvents.SPEECH_END)
        }

        override fun onError(error: Int) {
            if (!listeningActive) return
            if (error == SpeechRecognizer.ERROR_NO_MATCH ||
                error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT
            ) {
                // 無音・フィラーで区切られただけ。沈黙許容の間は聞き続ける。
                onRecognizerSegmentEnded()
                return
            }
            if ((error == SpeechRecognizer.ERROR_RECOGNIZER_BUSY ||
                    error == SpeechRecognizer.ERROR_CLIENT) && recognizerBusyRetries < 3
            ) {
                // 区切り直後の再起動競合。発話を捨てず、作り直して聞き直す。
                recognizerBusyRetries++
                logger.log(
                    AssistantEvents.LISTEN_ERROR,
                    meta = mapOf(
                        "code" to if (error == SpeechRecognizer.ERROR_RECOGNIZER_BUSY) {
                            "ERROR_RECOGNIZER_BUSY_RETRY"
                        } else {
                            "ERROR_CLIENT_RETRY"
                        },
                        "retry" to recognizerBusyRetries.toString(),
                    ),
                )
                resetRecognizer()
                onRecognizerSegmentEnded()
                return
            }
            listeningActive = false
            cancelFinalize()
            onSpeechError(error)
        }

        override fun onResults(results: Bundle?) {
            if (!listeningActive) return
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
            val accumulated = utteranceAccumulator.onFinal(text)
            if (accumulated.isNotEmpty()) {
                centerView.text = accumulated
            }
            // 即送信しない。沈黙5秒を測ってから送信し、その間は続きを拾う。
            onRecognizerSegmentEnded()
        }

        override fun onPartialResults(partialResults: Bundle?) {
            if (!listeningActive) return
            val partial = partialResults
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                .orEmpty()
            if (partial.isNotEmpty()) {
                lastSpeechActivityAt = SystemClock.elapsedRealtime()
                cancelFinalize()
                val accumulated = utteranceAccumulator.onPartial(partial)
                centerView.text = accumulated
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
        val stopwatchState = settings.loadStopwatch()
        val decision = CommandRouter.route(text, stopwatchActive = stopwatchState.isActive)
        val routeName = routeNameFor(decision)
        logger.log(
            AssistantEvents.ROUTE,
            meta = mapOf("route" to routeName, "text" to text, "input" to inputSource),
        )
        executeDecision(decision)
    }

    private fun routeNameFor(decision: RouteDecision): String = when (decision) {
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

    private fun executeDecision(decision: RouteDecision) {
        when (decision) {
            is RouteDecision.SetTimer -> handleTimer(decision)
            is RouteDecision.SetAlarm -> handleAlarm(decision)
            is RouteDecision.Stopwatch -> handleStopwatch(decision.action)
            RouteDecision.QueryTime -> handleQueryTime()
            RouteDecision.QueryDate -> handleQueryDate()
            RouteDecision.QueryBattery -> handleQueryBattery()
            RouteDecision.OpenFlashlight -> showFlashlightScreen()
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

    private fun handleStopwatch(action: StopwatchAction) {
        val now = SystemClock.elapsedRealtime()
        val current = settings.loadStopwatch(now)
        val latency = (now - recognizedAt).coerceAtLeast(0)
        if (action == StopwatchAction.START || action == StopwatchAction.RESUME) {
            if (timerLauncher.launchStopwatchApp()) {
                logger.log(
                    AssistantEvents.STOPWATCH_ACTION,
                    latencyMs = latency,
                    meta = mapOf(
                        "action" to action.name.lowercase(),
                        "mode" to "samsung_native",
                        "input" to activeInputSource,
                    ),
                )
                speaker.speak("ストップウォッチを開始")
                Haptics.vibrate(this, 80L)
                clearKeepScreenFlag()
                finish()
                return
            }
        }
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
            latencyMs = latency,
            meta = mapOf(
                "action" to action.name.lowercase(),
                "running" to next.running.toString(),
                "elapsedMs" to elapsed.toString(),
                "input" to activeInputSource,
            ),
        )
        speaker.speak(spoken)
        Haptics.vibrate(this, 80L)
        logger.log(
            AssistantEvents.RESPONSE_SPOKEN,
            meta = mapOf("input" to activeInputSource),
        )
        clearKeepScreenFlag()
        showStopwatchScreen(next)
    }

    private fun handleQueryTime() {
        val cal = Calendar.getInstance()
        val msg = LocalInfoFormatter.formatTime(
            cal.get(Calendar.HOUR_OF_DAY),
            cal.get(Calendar.MINUTE),
        )
        val latency = (SystemClock.elapsedRealtime() - recognizedAt).coerceAtLeast(0)
        logger.log(
            AssistantEvents.LOCAL_INFO_SHOWN,
            latencyMs = latency,
            meta = mapOf("kind" to "time", "input" to activeInputSource),
        )
        finishWithReply(msg, statusText = "現在時刻", state = AssistantUiState.RESULT)
    }

    private fun handleQueryDate() {
        val cal = Calendar.getInstance()
        val msg = LocalInfoFormatter.formatDate(
            cal.get(Calendar.MONTH) + 1,
            cal.get(Calendar.DAY_OF_MONTH),
            cal.get(Calendar.DAY_OF_WEEK),
        )
        val latency = (SystemClock.elapsedRealtime() - recognizedAt).coerceAtLeast(0)
        logger.log(
            AssistantEvents.LOCAL_INFO_SHOWN,
            latencyMs = latency,
            meta = mapOf("kind" to "date", "input" to activeInputSource),
        )
        finishWithReply(msg, statusText = "今日の日付", state = AssistantUiState.RESULT)
    }

    private fun handleQueryBattery() {
        val batteryIntent = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = batteryIntent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = batteryIntent?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        val percent = if (level >= 0 && scale > 0) {
            (level * 100) / scale
        } else {
            val bm = getSystemService(BatteryManager::class.java)
            bm?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
        }
        val status = batteryIntent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val isCharging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
            status == BatteryManager.BATTERY_STATUS_FULL
        val msg = LocalInfoFormatter.formatBattery(percent, isCharging)
        val latency = (SystemClock.elapsedRealtime() - recognizedAt).coerceAtLeast(0)
        logger.log(
            AssistantEvents.LOCAL_INFO_SHOWN,
            latencyMs = latency,
            meta = mapOf("kind" to "battery", "level" to percent.toString(), "input" to activeInputSource),
        )
        finishWithReply(msg, statusText = "電池残量", state = AssistantUiState.RESULT)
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
                // 純正タイマーへ直接切り替える。自作の結果画面は出さず即座に閉じる。
                Haptics.vibrate(this)
                clearKeepScreenFlag()
                finish()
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
            // 純正アラームへ直接切り替える。自作画面は残さない。
            Haptics.vibrate(this)
            clearKeepScreenFlag()
            finish()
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
                        val actionDecision = if (response.ok && response.actionType != null) {
                            ActionIntentParser.parse(
                                response.actionType,
                                response.actionSeconds,
                                response.actionHour,
                                response.actionMinute,
                                response.actionStopwatch,
                            )
                        } else {
                            null
                        }
                        if (actionDecision != null) {
                            logger.log(
                                AssistantEvents.ACTION_INTENT_EXECUTED,
                                latencyMs = roundTripMs,
                                meta = mapOf(
                                    "requestId" to id,
                                    "input" to inputSource,
                                    "actionType" to response.actionType.orEmpty(),
                                    "route" to routeNameFor(actionDecision),
                                ),
                            )
                            executeDecision(actionDecision)
                            return@runOnUiThread
                        }
                        if (response.ok && response.actionType != null) {
                            logger.log(
                                AssistantEvents.ACTION_INTENT_REJECTED,
                                latencyMs = roundTripMs,
                                meta = mapOf(
                                    "requestId" to id,
                                    "input" to inputSource,
                                    "actionType" to response.actionType.orEmpty(),
                                ),
                            )
                            acknowledgeThrowIn(statusText = "記録しました")
                            return@runOnUiThread
                        }
                        if (response.ok) {
                            logger.log(
                                AssistantEvents.BACKEND_RESPONSE,
                                latencyMs = roundTripMs,
                                meta = buildMap<String, String> {
                                    put("requestId", id)
                                    put("input", inputSource)
                                    put(
                                        "backendLatencyMs",
                                        (response.backendLatencyMillis ?: -1).toString(),
                                    )
                                    response.serverTime?.let { put("serverTime", it) }
                                    put("dispatched", response.dispatched.toString())
                                    response.queueId?.let { put("queueId", it) }
                                    put("suppressed", "true")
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
                            logger.log(
                                AssistantEvents.BACKEND_REPLY_SUPPRESSED,
                                meta = mapOf(
                                    "requestId" to id,
                                    "replyLen" to (response.text?.length ?: 0).toString(),
                                    "dispatched" to response.dispatched.toString(),
                                ),
                            )
                            acknowledgeThrowIn(
                                statusText = if (response.dispatched) "記録しました" else "受け付けました",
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

    private fun acknowledgeThrowIn(statusText: String) {
        setUiState(AssistantUiState.RESULT)
        centerView.text = "受け付けました"
        hintView.text = statusText
        retryButton.visibility = View.GONE
        Haptics.vibrate(this, 100L)
        clearKeepScreenFlag()
        scheduleAutoFinish(THROW_IN_AUTO_FINISH_MILLIS)
    }

    private fun scheduleAutoFinish(delayMillis: Long) {
        cancelAutoFinish()
        val runnable = Runnable {
            autoFinishRunnable = null
            if (!isFinishing && !isDestroyed && !timerScreenVisible && !stopwatchScreenVisible && !flashlightScreenVisible) {
                finish()
            }
        }
        autoFinishRunnable = runnable
        mainHandler.postDelayed(runnable, delayMillis)
    }

    private fun cancelAutoFinish() {
        autoFinishRunnable?.let { mainHandler.removeCallbacks(it) }
        autoFinishRunnable = null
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
        private const val REQUEST_LAUNCH_PERMISSIONS = 1003
        private const val TIMER_TICK_MILLIS = 250L
        private const val STOPWATCH_TICK_MILLIS = 100L
        private const val THROW_IN_AUTO_FINISH_MILLIS = 2200L
    }
}
