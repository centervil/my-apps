package io.github.centervil.watchassistant.wear.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.RectF
import android.view.View
import android.view.animation.LinearInterpolator
import io.github.centervil.watchassistant.core.ArcMode
import io.github.centervil.watchassistant.core.ArcStateMapper
import io.github.centervil.watchassistant.core.WearUiPolicy

class ArcView(context: Context) : View(context) {
    private val arcRect = RectF()
    private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val arcPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }

    private var mode = ArcMode.HIDDEN
    private var preparingPhase = 0f
    private var listeningPhase = 0f
    private var processingAngle = 0f
    private var preparingAnimator: ValueAnimator? = null
    private var listeningAnimator: ValueAnimator? = null
    private var processingAnimator: ValueAnimator? = null
    private var hostPaused = false

    fun setMode(newMode: ArcMode) {
        if (mode == newMode) return
        mode = newMode
        stopAnimators()
        invalidate()
        if (newMode.animated) startIfAllowed()
    }

    fun setState(state: io.github.centervil.watchassistant.core.AssistantUiState) {
        setMode(ArcStateMapper.map(state))
    }

    fun onHostPause() {
        hostPaused = true
        stopAnimators()
    }

    fun onHostResume() {
        hostPaused = false
        if (mode.animated) startIfAllowed()
    }

    fun stopAnimation() {
        hostPaused = true
        stopAnimators()
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (mode.animated) startIfAllowed()
    }

    override fun onDetachedFromWindow() {
        stopAnimators()
        super.onDetachedFromWindow()
    }

    override fun onWindowVisibilityChanged(visibility: Int) {
        super.onWindowVisibilityChanged(visibility)
        if (visibility == VISIBLE) {
            if (mode.animated) startIfAllowed()
        } else {
            stopAnimators()
        }
    }

    override fun onVisibilityChanged(changedView: View, visibility: Int) {
        super.onVisibilityChanged(changedView, visibility)
        if (visibility == VISIBLE) {
            if (mode.animated) startIfAllowed()
        } else {
            stopAnimators()
        }
    }

    private fun startIfAllowed() {
        if (hostPaused || !isAttachedToWindow || windowVisibility != VISIBLE || visibility != VISIBLE) return
        when (mode) {
            ArcMode.PREPARING -> startPreparingAnimator()
            ArcMode.LISTENING -> startListeningAnimator()
            ArcMode.PROCESSING -> startProcessingAnimator()
            ArcMode.STATIC_WEAK, ArcMode.HIDDEN -> Unit
        }
    }

    private fun startPreparingAnimator() {
        if (preparingAnimator != null) return
        stopOtherAnimatorsExcept(preparingAnimator)
        preparingAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = PREPARING_DURATION_MS
            repeatMode = ValueAnimator.RESTART
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener {
                preparingPhase = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    private fun startListeningAnimator() {
        if (listeningAnimator != null) return
        stopOtherAnimatorsExcept(listeningAnimator)
        listeningAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = LISTENING_DURATION_MS
            repeatMode = ValueAnimator.REVERSE
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener {
                listeningPhase = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    private fun startProcessingAnimator() {
        if (processingAnimator != null) return
        stopOtherAnimatorsExcept(processingAnimator)
        processingAnimator = ValueAnimator.ofFloat(0f, 360f).apply {
            duration = PROCESSING_DURATION_MS
            repeatMode = ValueAnimator.RESTART
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener {
                processingAngle = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    private fun stopOtherAnimatorsExcept(keep: ValueAnimator?) {
        if (keep != preparingAnimator) { preparingAnimator?.cancel(); preparingAnimator = null }
        if (keep != listeningAnimator) { listeningAnimator?.cancel(); listeningAnimator = null }
        if (keep != processingAnimator) { processingAnimator?.cancel(); processingAnimator = null }
    }

    private fun stopAnimators() {
        preparingAnimator?.cancel()
        preparingAnimator = null
        listeningAnimator?.cancel()
        listeningAnimator = null
        processingAnimator?.cancel()
        processingAnimator = null
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (mode == ArcMode.HIDDEN) return
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return
        val stroke = dp(WearUiPolicy.ARC_STROKE_WIDTH_DP).toFloat()
        val inset = stroke / 2f + dp(2).toFloat()
        arcRect.set(inset, inset, w - inset, h - inset)

        val color: Int
        val startAngle: Float
        val sweep: Float
        val alpha: Int
        when (mode) {
            ArcMode.PREPARING -> {
                // 「今は聞いていない」: 灰色の破線がゆっくり回るだけ。
                // 聞き取り中の緑の太い実線とは色・形・動きの全てが違う。
                sweep = 300f
                startAngle = preparingPhase * 360f
                alpha = 110
                color = PREPARING_COLOR
            }
            ArcMode.LISTENING -> {
                sweep = WearUiPolicy.ARC_SWEEP_MIN_DEGREES +
                    (WearUiPolicy.ARC_SWEEP_MAX_DEGREES - WearUiPolicy.ARC_SWEEP_MIN_DEGREES) * listeningPhase
                startAngle = 90f - sweep / 2f
                alpha = (120f + 135f * listeningPhase).toInt().coerceIn(0, 255)
                color = LISTENING_COLOR
            }
            ArcMode.PROCESSING -> {
                sweep = WearUiPolicy.ARC_PROCESSING_SWEEP_DEGREES
                startAngle = processingAngle
                alpha = 235
                color = PROCESSING_COLOR
            }
            ArcMode.STATIC_WEAK -> {
                sweep = 170f
                startAngle = 90f - sweep / 2f
                alpha = 48
                color = STATIC_COLOR
            }
            ArcMode.HIDDEN -> return
        }

        val preparing = mode == ArcMode.PREPARING
        arcPaint.strokeWidth = if (preparing) stroke * 0.45f else stroke
        arcPaint.pathEffect = if (preparing) {
            DashPathEffect(floatArrayOf(dp(6).toFloat(), dp(10).toFloat()), 0f)
        } else {
            null
        }
        arcPaint.color = Color.argb(alpha, Color.red(color), Color.green(color), Color.blue(color))
        if (!preparing) {
            glowPaint.strokeWidth = stroke * 2.2f
            glowPaint.color = Color.argb((alpha * 0.22f).toInt(), Color.red(color), Color.green(color), Color.blue(color))
            canvas.drawArc(arcRect, startAngle, sweep, false, glowPaint)
        }
        canvas.drawArc(arcRect, startAngle, sweep, false, arcPaint)
    }

    private fun dp(value: Int): Int =
        (value * resources.displayMetrics.density).toInt().coerceAtLeast(1)

    companion object {
        private const val PREPARING_COLOR = 0xFF757575.toInt()
        private const val LISTENING_COLOR = 0xFF00E676.toInt()
        private const val PROCESSING_COLOR = 0xFFFFB74D.toInt()
        private const val STATIC_COLOR = 0xFFB0BEC5.toInt()
        private const val PREPARING_DURATION_MS = 2400L
        private const val LISTENING_DURATION_MS = 950L
        private const val PROCESSING_DURATION_MS = 1100L
    }
}
