package io.github.centervil.watchassistant.core

import kotlin.math.ceil
import kotlin.math.min

object RoundScreenInsets {
    const val ROUND_INSET_FACTOR = 0.146467

    fun insetPx(widthPx: Int, heightPx: Int, isRound: Boolean): Int {
        if (!isRound || widthPx <= 0 || heightPx <= 0) return 0
        return ceil(min(widthPx, heightPx).toDouble() * ROUND_INSET_FACTOR).toInt()
    }
}
