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
        } else if (commonPrefixLength(lastSegment, trimmed) >= 2) {
            // 同じ区切り内の言い直し・修正。旧部分結果を残すと重複するので置き換える。
            lastSegment = trimmed
        } else {
            committedSegments.add(lastSegment)
            lastSegment = trimmed
        }
        return currentText
    }

    fun onFinal(text: String): String {
        val trimmed = text.trim()
        if (trimmed.isNotEmpty()) {
            if (lastSegment.isEmpty() || trimmed.startsWith(lastSegment) ||
                commonPrefixLength(lastSegment, trimmed) >= 2
            ) {
                lastSegment = trimmed
            } else if (!lastSegment.startsWith(trimmed)) {
                committedSegments.add(lastSegment)
                lastSegment = trimmed
            }
            // 区切り確定。次の区切りの部分結果と接頭辞比較しないよう確定側へ移す。
            // これをしないと、次区切りの短い発話が前区切りの接頭辞として捨てられる。
            committedSegments.add(lastSegment)
            lastSegment = ""
        }
        return currentText
    }

    /** 認識サービスが区切った（無音エラー等）時に現在の部分結果を確定する。 */
    fun beginNewSegment() {
        if (lastSegment.isNotEmpty()) {
            committedSegments.add(lastSegment)
            lastSegment = ""
        }
    }

    private fun commonPrefixLength(a: String, b: String): Int {
        val max = minOf(a.length, b.length)
        var i = 0
        while (i < max && a[i] == b[i]) i++
        return i
    }

    fun reset() {
        committedSegments.clear()
        lastSegment = ""
    }
}

/**
 * 沈黙許容の判定。認識サービスの無音タイムアウト任せにせず、
 * こちら側で「最後の発話活動から5秒の沈黙」を測ってから送信する。
 */
object SilencePolicy {
    const val TOLERANCE_MILLIS = 5_000L
    const val MAX_SESSION_MILLIS = 60_000L

    /** 意味のある発話があり、最後の活動から許容沈黙を超えたら送信してよい。 */
    fun shouldFinalize(nowMillis: Long, lastActivityMillis: Long, hasMeaningfulText: Boolean): Boolean =
        hasMeaningfulText && nowMillis - lastActivityMillis >= TOLERANCE_MILLIS

    /** 認識サービスが区切った時、聞き直して続きを拾うべきか。 */
    fun shouldContinue(
        nowMillis: Long,
        sessionStartedMillis: Long,
        lastActivityMillis: Long,
        hasMeaningfulText: Boolean,
    ): Boolean {
        if (nowMillis - sessionStartedMillis >= MAX_SESSION_MILLIS) return false
        return !shouldFinalize(nowMillis, lastActivityMillis, hasMeaningfulText)
    }

    /** 送信までの残り沈黙時間。 */
    fun remainingSilenceMillis(nowMillis: Long, lastActivityMillis: Long): Long =
        (TOLERANCE_MILLIS - (nowMillis - lastActivityMillis)).coerceAtLeast(0L)
}
