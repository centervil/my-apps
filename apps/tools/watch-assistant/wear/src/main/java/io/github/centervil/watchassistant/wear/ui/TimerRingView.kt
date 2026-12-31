package io.github.centervil.watchassistant.wear.ui

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.util.TypedValue
import android.view.View
import io.github.centervil.watchassistant.core.TimerCountdown
import kotlin.math.min

class TimerRingView(context: Context) : View(context) {
    private val ringRect = RectF()
    private val trackPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        color = Color.parseColor("#263238")
    }
    private val progressPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        color = Color.parseColor("#4FC3F7")
    }
    private val timePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }
    private val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#90A4AE")
        textAlign = Paint.Align.CENTER
    }

    private var remainingSeconds = 0
    private var totalSeconds = 0

    fun update(remainingSeconds: Int, totalSeconds: Int) {
        if (this.remainingSeconds == remainingSeconds && this.totalSeconds == totalSeconds) return
        this.remainingSeconds = remainingSeconds.coerceAtLeast(0)
        this.totalSeconds = totalSeconds.coerceAtLeast(0)
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val size = min(width, height).toFloat()
        if (size <= 0f) return
        val stroke = dp(8).toFloat()
        val radius = size / 2f - stroke / 2f - dp(1).toFloat()
        val cx = width / 2f
        val cy = height / 2f
        ringRect.set(cx - radius, cy - radius, cx + radius, cy + radius)

        trackPaint.strokeWidth = stroke
        progressPaint.strokeWidth = stroke
        canvas.drawCircle(cx, cy, radius, trackPaint)

        val fraction = TimerCountdown.progressFraction(totalSeconds, remainingSeconds)
        progressPaint.color = if (remainingSeconds > 0) {
            Color.parseColor("#4FC3F7")
        } else {
            Color.parseColor("#81C784")
        }
        if (fraction > 0f) {
            canvas.drawArc(ringRect, -90f, 360f * fraction, false, progressPaint)
        }

        timePaint.textSize = sp(26f)
        labelPaint.textSize = sp(11f)
        val timeText = TimerCountdown.formatClock(remainingSeconds)
        val timeBaseline = cy + timePaint.textSize * 0.30f
        canvas.drawText(timeText, cx, timeBaseline, timePaint)
        val label = if (remainingSeconds > 0) "残り ${remainingSeconds}秒" else "完了"
        canvas.drawText(label, cx, timeBaseline + sp(15f), labelPaint)
    }

    private fun dp(value: Int): Int =
        (value * resources.displayMetrics.density).toInt().coerceAtLeast(1)

    private fun sp(value: Float): Float =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, value, resources.displayMetrics)
}
