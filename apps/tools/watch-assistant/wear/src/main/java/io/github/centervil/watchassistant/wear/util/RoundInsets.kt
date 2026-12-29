package io.github.centervil.watchassistant.wear.util

import android.view.View
import android.view.WindowInsets
import io.github.centervil.watchassistant.core.RoundScreenInsets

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

    fun update() {
        val roundInset = RoundScreenInsets.insetPx(width, height, roundScreen)
        applyPadding(
            maxOf(basePaddingPx, roundInset, barLeft),
            maxOf(basePaddingPx, roundInset, barTop),
            maxOf(basePaddingPx, roundInset, barRight),
            maxOf(basePaddingPx, roundInset, barBottom),
        )
    }

    addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> update() }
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
