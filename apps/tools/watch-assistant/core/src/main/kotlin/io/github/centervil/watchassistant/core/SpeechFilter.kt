package io.github.centervil.watchassistant.core

object FillerFilter {
    private val FILLER_WORDS = setOf(
        "えー", "ええ", "えーと", "えっと", "えーっと", "えーとー",
        "あの", "あのー", "あのお", "あのね",
        "あー", "ああ", "あーあ",
        "ん", "んー", "んーと",
        "うー", "うーん", "うーんと",
        "その", "そのー",
        "まあ", "まぁ", "まぁー",
        "え", "あ", "お",
    )

    private val STRIP_CHARS_REGEX = Regex("[\\s、。,.!！?？…・]+")

    fun isFillerOnly(text: String): Boolean {
        val trimmed = text.trim()
        if (trimmed.isEmpty()) return true
        val cleaned = trimmed.replace(STRIP_CHARS_REGEX, " ").trim()
        if (cleaned.isEmpty()) return true
        val words = cleaned.split(" ").filter { it.isNotEmpty() }
        if (words.isEmpty()) return true
        return words.all { it in FILLER_WORDS || it.matches(Regex("^[あえいうおんー]+$")) }
    }
}

class UtteranceAccumulator {
    private val committedSegments = mutableListOf<String>()
    private var lastSegment = ""

    val currentText: String
        get() {
            val list = if (lastSegment.isNotEmpty()) committedSegments + lastSegment else committedSegments
            return list.joinToString(" ").trim()
        }

    fun onPartial(text: String): String {
        val trimmed = text.trim()
        if (trimmed.isEmpty()) return currentText
        if (lastSegment.isEmpty()) {
            lastSegment = trimmed
        } else if (trimmed.startsWith(lastSegment)) {
            lastSegment = trimmed
        } else if (lastSegment.startsWith(trimmed)) {
            // Keep longer segment
        } else {
            committedSegments.add(lastSegment)
            lastSegment = trimmed
        }
        return currentText
    }

    fun onFinal(text: String): String {
        val trimmed = text.trim()
        if (trimmed.isNotEmpty()) {
            if (lastSegment.isNotEmpty() && trimmed.startsWith(lastSegment)) {
                lastSegment = trimmed
            } else if (lastSegment.isNotEmpty() && !lastSegment.startsWith(trimmed)) {
                committedSegments.add(lastSegment)
                lastSegment = trimmed
            } else if (lastSegment.isEmpty()) {
                lastSegment = trimmed
            }
        }
        return currentText
    }

    fun reset() {
        committedSegments.clear()
        lastSegment = ""
    }
}
