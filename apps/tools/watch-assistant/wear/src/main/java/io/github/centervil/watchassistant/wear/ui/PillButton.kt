package io.github.centervil.watchassistant.wear.ui

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.widget.TextView
import io.github.centervil.watchassistant.core.WearUiPolicy

class PillButton(context: Context, label: String = "") : TextView(context) {
    private val shape = GradientDrawable().apply {
        shape = GradientDrawable.RECTANGLE
        setColor(Color.parseColor("#2C2F36"))
    }

    init {
        text = label
        setTextColor(Color.WHITE)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, WearUiPolicy.PILL_BUTTON_TEXT_SIZE_SP)
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        includeFontPadding = false
        maxLines = 1
        ellipsize = TextUtils.TruncateAt.END
        gravity = Gravity.CENTER
        minWidth = dp(WearUiPolicy.MIN_TOUCH_TARGET_DP)
        minimumWidth = minWidth
        minHeight = dp(WearUiPolicy.MIN_TOUCH_TARGET_DP)
        minimumHeight = minHeight
        setPadding(
            dp(WearUiPolicy.PILL_BUTTON_HORIZONTAL_PADDING_DP),
            0,
            dp(WearUiPolicy.PILL_BUTTON_HORIZONTAL_PADDING_DP),
            0,
        )
        isClickable = true
        isFocusable = true
        background = RippleDrawable(
            ColorStateList.valueOf(Color.parseColor("#44FFFFFF")),
            shape,
            shape,
        )
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val minW = dp(WearUiPolicy.MIN_TOUCH_TARGET_DP)
        val minH = dp(WearUiPolicy.MIN_TOUCH_TARGET_DP)
        val widthSpec = ensureMinimum(widthMeasureSpec, minW)
        val heightSpec = ensureMinimum(heightMeasureSpec, minH)
        super.onMeasure(widthSpec, heightSpec)
        val measuredW = maxOf(measuredWidth, minW)
        val measuredH = maxOf(measuredHeight, minH)
        if (measuredW != measuredWidth || measuredH != measuredHeight) {
            setMeasuredDimension(measuredW, measuredH)
        }
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        shape.cornerRadius = h / 2f
    }

    private fun ensureMinimum(spec: Int, minimum: Int): Int {
        return when (MeasureSpec.getMode(spec)) {
            MeasureSpec.EXACTLY -> spec
            MeasureSpec.AT_MOST -> MeasureSpec.makeMeasureSpec(
                maxOf(minimum, MeasureSpec.getSize(spec)),
                MeasureSpec.AT_MOST,
            )
            else -> MeasureSpec.makeMeasureSpec(minimum, MeasureSpec.UNSPECIFIED)
        }
    }

    private fun dp(value: Int): Int =
        (value * resources.displayMetrics.density).toInt().coerceAtLeast(1)
}
