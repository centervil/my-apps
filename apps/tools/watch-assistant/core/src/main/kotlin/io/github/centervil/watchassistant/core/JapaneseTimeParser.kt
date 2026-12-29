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
    private val durationRegex = Regex("($numberPattern)\\s*(時間|分|秒)")
    private val alarmRegex = Regex("($numberPattern)\\s*時(?!間)(?:\\s*($numberPattern)\\s*分)?")

    data class AlarmTime(val hour: Int, val minute: Int)

    fun normalize(input: String): String {
        val builder = StringBuilder(input.length)
        for (ch in input) {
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
            val unitSeconds = when (match.groupValues[2]) {
                "時間" -> 3600
                "分" -> 60
                "秒" -> 1
                else -> return null
            }
            val added = number.toLong() * unitSeconds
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
            val hour = parseNumber(match.groupValues[1]) ?: continue
            val minuteText = match.groupValues[2]
            val minute = if (minuteText.isEmpty()) 0 else (parseNumber(minuteText) ?: continue)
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
