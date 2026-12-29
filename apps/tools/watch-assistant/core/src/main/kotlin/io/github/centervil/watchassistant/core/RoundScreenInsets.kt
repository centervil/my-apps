package io.github.centervil.watchassistant.core

import kotlin.math.ceil
import kotlin.math.min

data class EdgeInsets(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
)

object RoundScreenInsets {
    const val ROUND_INSET_FACTOR = 0.146467

    fun insetPx(widthPx: Int, heightPx: Int, isRound: Boolean): Int {
        if (!isRound || widthPx <= 0 || heightPx <= 0) return 0
        return ceil(min(widthPx, heightPx).toDouble() * ROUND_INSET_FACTOR).toInt()
    }

    fun resolvePadding(
        widthPx: Int,
        heightPx: Int,
        isRound: Boolean,
        basePaddingPx: Int,
        systemLeft: Int = 0,
        systemTop: Int = 0,
        systemRight: Int = 0,
        systemBottom: Int = 0,
    ): EdgeInsets {
        val roundInset = insetPx(widthPx, heightPx, isRound)
        return EdgeInsets(
            left = maxOf(basePaddingPx, roundInset, systemLeft),
            top = maxOf(basePaddingPx, roundInset, systemTop),
            right = maxOf(basePaddingPx, roundInset, systemRight),
            bottom = maxOf(basePaddingPx, roundInset, systemBottom),
        )
    }
}
