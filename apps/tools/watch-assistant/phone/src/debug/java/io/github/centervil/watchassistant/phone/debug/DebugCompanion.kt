package io.github.centervil.watchassistant.phone.debug

object DebugHooks {
    @Volatile
    private var forcedHeadset: Boolean? = null

    fun setForcedHeadset(value: Boolean?) {
        forcedHeadset = value
    }

    fun consumeForcedHeadset(): Boolean? {
        val value = forcedHeadset
        forcedHeadset = null
        return value
    }
}
