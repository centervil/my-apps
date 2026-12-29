package io.github.centervil.watchassistant.wear.util

import android.content.Context
import android.view.View
import android.view.WindowInsets
import android.widget.LinearLayout
import io.github.centervil.watchassistant.core.RoundScreenInsets

class RoundInsetLinearLayout(
    context: Context,
    private val basePaddingPx: Int,
) : LinearLayout(context) {
    private var barLeft = 0
    private var barTop = 0
    private var barRight = 0
    private var barBottom = 0

    init {
        updatePadding(
            resources.displayMetrics.widthPixels,
            resources.displayMetrics.heightPixels,
        )
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        requestApplyInsets()
    }

    override fun onApplyWindowInsets(insets: WindowInsets): WindowInsets {
        val bars = insets.getInsets(
            WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout(),
        )
        barLeft = bars.left
        barTop = bars.top
        barRight = bars.right
        barBottom = bars.bottom
        updatePadding(width, height)
        return super.onApplyWindowInsets(insets)
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val measuredW = if (MeasureSpec.getMode(widthMeasureSpec) != MeasureSpec.UNSPECIFIED) {
            MeasureSpec.getSize(widthMeasureSpec)
        } else {
            width
        }
        val measuredH = if (MeasureSpec.getMode(heightMeasureSpec) != MeasureSpec.UNSPECIFIED) {
            MeasureSpec.getSize(heightMeasureSpec)
        } else {
            height
        }
        updatePadding(measuredW, measuredH)
        super.onMeasure(widthMeasureSpec, heightMeasureSpec)
    }

    private fun updatePadding(widthPx: Int, heightPx: Int) {
        val w = if (widthPx > 0) widthPx else resources.displayMetrics.widthPixels
        val h = if (heightPx > 0) heightPx else resources.displayMetrics.heightPixels
        val edge = RoundScreenInsets.resolvePadding(
            widthPx = w,
            heightPx = h,
            isRound = resources.configuration.isScreenRound,
            basePaddingPx = basePaddingPx,
            systemLeft = barLeft,
            systemTop = barTop,
            systemRight = barRight,
            systemBottom = barBottom,
        )
        if (edge.left != paddingLeft ||
            edge.top != paddingTop ||
            edge.right != paddingRight ||
            edge.bottom != paddingBottom
        ) {
            setPadding(edge.left, edge.top, edge.right, edge.bottom)
        }
    }
}

fun View.applyRoundInsets(basePaddingPx: Int) {
    val roundScreen = resources.configuration.isScreenRound
    var barLeft = 0
    var barTop = 0
    var barRight = 0
    var barBottom = 0
    var appliedLeft = -1
    var appliedTop = -1
    var appliedRight = -1
    var appliedBottom = -1

    fun applyPadding(left: Int, top: Int, right: Int, bottom: Int) {
        if (left == appliedLeft && top == appliedTop && right == appliedRight && bottom == appliedBottom) {
            return
        }
        appliedLeft = left
        appliedTop = top
        appliedRight = right
        appliedBottom = bottom
        setPadding(left, top, right, bottom)
    }

    fun update(targetWidth: Int = width, targetHeight: Int = height) {
        val w = if (targetWidth > 0) targetWidth else resources.displayMetrics.widthPixels
        val h = if (targetHeight > 0) targetHeight else resources.displayMetrics.heightPixels
        val edge = RoundScreenInsets.resolvePadding(
            widthPx = w,
            heightPx = h,
            isRound = roundScreen,
            basePaddingPx = basePaddingPx,
            systemLeft = barLeft,
            systemTop = barTop,
            systemRight = barRight,
            systemBottom = barBottom,
        )
        applyPadding(edge.left, edge.top, edge.right, edge.bottom)
    }

    var pendingPost = false
    val postUpdate = Runnable {
        pendingPost = false
        update()
    }

    update()
    addOnLayoutChangeListener { _, left, top, right, bottom, _, _, _, _ ->
        val w = right - left
        val h = bottom - top
        if (w <= 0 || h <= 0) return@addOnLayoutChangeListener
        val expected = RoundScreenInsets.resolvePadding(
            widthPx = w,
            heightPx = h,
            isRound = roundScreen,
            basePaddingPx = basePaddingPx,
            systemLeft = barLeft,
            systemTop = barTop,
            systemRight = barRight,
            systemBottom = barBottom,
        )
        if (expected.left != appliedLeft ||
            expected.top != appliedTop ||
            expected.right != appliedRight ||
            expected.bottom != appliedBottom
        ) {
            if (!pendingPost) {
                pendingPost = true
                post(postUpdate)
            }
        }
    }
    setOnApplyWindowInsetsListener { _, insets ->
        val bars = insets.getInsets(
            WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout(),
        )
        barLeft = bars.left
        barTop = bars.top
        barRight = bars.right
        barBottom = bars.bottom
        update()
        insets
    }
    requestApplyInsets()
}
