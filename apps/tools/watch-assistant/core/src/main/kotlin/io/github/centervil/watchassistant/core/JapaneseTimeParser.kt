package io.github.centervil.watchassistant.core

object JapaneseTimeParser {
    private val fullWidthDigits = mapOf(
        '０' to '0', '１' to '1', '２' to '2', '３' to '3', '４' to '4',
        '５' to '5', '６' to '6', '７' to '7', '８' to '8', '９' to '9',
    )

    private val kanjiDigits = mapOf(
        '〇' to 0, '零' to 0,
        '一' to 1, '二' to 2, '三' to 3, '四' to 4,
        '五' to 5, '六' to 6, '七' to 7, '八' to 8, '九' to 9,
    )

    private const val MAX_TIMER_SECONDS = 24 * 60 * 60
    private const val MAX_KANJI_NUMBER = 999

    private val numberPattern = "(?:[0-9]+|[〇零一二三四五六七八九十百]+)"
    private val durationRegex = Regex("($numberPattern)\\s*(時間|分|秒)(半)?")
    private val alarmRegex = Regex("(午前|午後|朝|昼|夕方|夜)?\\s*($numberPattern)\\s*時(?!間)(?:\\s*(半|($numberPattern)\\s*分))?")

    data class AlarmTime(val hour: Int, val minute: Int)

    fun normalize(input: String): String {
        // Apply NFKC normalization equivalent to Python's unicodedata.normalize("NFKC", text)
        val nfkc = java.text.Normalizer.normalize(input, java.text.Normalizer.Form.NFKC)
        val builder = StringBuilder(nfkc.length)
        for (ch in nfkc) {
            builder.append(fullWidthDigits[ch] ?: if (ch == '　') ' ' else ch)
        }
        return builder.toString()
    }

    fun parseDurationSeconds(raw: String): Int? {
        val normalized = normalize(raw)
        var total = 0
        var matched = false
        for (match in durationRegex.findAll(normalized)) {
            val number = parseNumber(match.groupValues[1]) ?: return null
            if (number <= 0) return null
            val unit = match.groupValues[2]
            val unitSeconds = when (unit) {
                "時間" -> 3600
                "分" -> 60
                "秒" -> 1
                else -> return null
            }
            val halfSeconds = if (match.groupValues[3] == "半" && (unit == "時間" || unit == "分")) {
                unitSeconds / 2
            } else {
                0
            }
            val added = number.toLong() * unitSeconds + halfSeconds
            if (added > MAX_TIMER_SECONDS) return null
            total = (total.toLong() + added).let {
                if (it > MAX_TIMER_SECONDS) return null
                it.toInt()
            }
            matched = true
        }
        return if (matched && total > 0) total else null
    }

    fun parseAlarmTime(raw: String): AlarmTime? {
        val normalized = normalize(raw)
        for (match in alarmRegex.findAll(normalized)) {
            val period = match.groupValues[1]
            val rawHour = parseNumber(match.groupValues[2]) ?: continue
            val minOrHalf = match.groupValues[3]
            val minNumberText = match.groupValues[4]
            val minute = when {
                minOrHalf.isEmpty() -> 0
                minOrHalf == "半" -> 30
                else -> parseNumber(minNumberText) ?: continue
            }
            val hour = when (period) {
                "午後", "夕方", "夜" -> if (rawHour in 1..11) rawHour + 12 else rawHour
                "午前" -> if (rawHour == 12) 0 else rawHour
                else -> rawHour
            }
            if (hour in 0..23 && minute in 0..59) {
                return AlarmTime(hour, minute)
            }
        }
        return null
    }

    private fun parseNumber(token: String): Int? {
        if (token.isEmpty()) return null
        if (token.all { it in '0'..'9' }) {
            return token.toLongOrNull()
                ?.takeIf { it in 0..MAX_TIMER_SECONDS }
                ?.toInt()
        }

        var total = 0
        var section = 0
        var current: Int? = null
        for (ch in token) {
            when {
                ch in kanjiDigits -> {
                    if (current != null) return null
                    current = kanjiDigits.getValue(ch)
                }
                ch == '十' -> {
                    val value = current ?: 1
                    if (value <= 0) return null
                    section += value * 10
                    current = null
                }
                ch == '百' -> {
                    val value = current ?: 1
                    if (value <= 0) return null
                    total += value * 100
                    current = null
                }
                else -> return null
            }
        }
        val result = total + section + (current ?: 0)
        return if (result in 0..MAX_KANJI_NUMBER) result else null
    }
}
