package io.github.centervil.watchassistant.core

data class RecognitionServiceSelection(
    val component: String?,
    val reason: String,
) {
    val usable: Boolean
        get() = component != null

    companion object {
        const val REASON_DEFAULT = "default"
        const val REASON_FALLBACK = "fallback"
        const val REASON_ONLY_SELF = "only_self"
        const val REASON_NONE = "none"
    }
}

object RecognitionServiceSelector {
    fun select(
        defaultComponent: String?,
        availableComponents: List<String>,
        selfComponents: Set<String>,
    ): RecognitionServiceSelection {
        val default = defaultComponent?.trim().orEmpty()
        val available = availableComponents.map { it.trim() }.filter { it.isNotEmpty() }
        val self = selfComponents.map { it.trim() }.filter { it.isNotEmpty() }.toSet()
        val defaultIsSelf = default.isNotEmpty() && default in self

        if (default.isNotEmpty() && !defaultIsSelf) {
            if (available.isEmpty() || default in available) {
                return RecognitionServiceSelection(
                    default,
                    RecognitionServiceSelection.REASON_DEFAULT,
                )
            }
            val others = available.filter { it !in self }.distinct().sorted()
            if (others.isNotEmpty()) {
                return RecognitionServiceSelection(
                    others.first(),
                    RecognitionServiceSelection.REASON_FALLBACK,
                )
            }
            return RecognitionServiceSelection(
                default,
                RecognitionServiceSelection.REASON_DEFAULT,
            )
        }

        val candidates = available.filter { it !in self }.distinct().sorted()
        if (candidates.isNotEmpty()) {
            return RecognitionServiceSelection(
                candidates.first(),
                RecognitionServiceSelection.REASON_FALLBACK,
            )
        }
        if (defaultIsSelf || available.any { it in self }) {
            return RecognitionServiceSelection(null, RecognitionServiceSelection.REASON_ONLY_SELF)
        }
        return RecognitionServiceSelection(null, RecognitionServiceSelection.REASON_NONE)
    }
}
